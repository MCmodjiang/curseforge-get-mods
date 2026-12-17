from pathlib import Path
import hashlib
import json
import os
import sys
import time

import requests


ROOT_DIR = Path(__file__).resolve().parent

RELEASE_DIR = ROOT_DIR / "work" / "release"

GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")
GITHUB_RUN_ID = os.getenv("GITHUB_RUN_ID", str(int(time.time())))

RELEASE_TAG = "mods-data"
STAGING_TAG = f"mods-data-staging-{GITHUB_RUN_ID}"

API_BASE = "https://api.github.com"
UPLOAD_BASE = "https://uploads.github.com"

CHUNK_SIZE = 8 * 1024 * 1024
ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024

SESSION = requests.Session()

SESSION.headers.update({
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
})

if GITHUB_TOKEN:
    SESSION.headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"


def check_environment():
    if not GITHUB_REPOSITORY:
        raise RuntimeError("缺少 GITHUB_REPOSITORY。")

    if not GITHUB_TOKEN:
        raise RuntimeError("缺少 GITHUB_TOKEN。")

    if "/" not in GITHUB_REPOSITORY:
        raise RuntimeError("GITHUB_REPOSITORY 格式错误。")


def api_url(path):
    return f"{API_BASE}/repos/{GITHUB_REPOSITORY}/{path}"


def calculate_sha256(path):
    digest = hashlib.sha256()

    with path.open("rb") as file:
        for chunk in iter(
            lambda: file.read(CHUNK_SIZE),
            b"",
        ):
            digest.update(chunk)

    return digest.hexdigest()


def load_json(path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def validate_release_directory():
    """验证待发布目录。"""

    manifest_path = RELEASE_DIR / "manifest.json"
    index_path = RELEASE_DIR / "mods_index.json"

    if not manifest_path.is_file():
        raise RuntimeError("缺少 manifest.json。")

    if not index_path.is_file():
        raise RuntimeError("缺少 mods_index.json。")

    manifest = load_json(manifest_path)
    assets = manifest.get("assets")

    if not isinstance(assets, list) or not assets:
        raise RuntimeError("manifest 中没有有效分片。")

    expected_names = {
        "manifest.json",
        "mods_index.json",
    }

    total_count = 0
    seen_ids = set()

    for item in assets:
        name = item.get("name")

        if (
            not name
            or Path(name).name != name
            or not name.startswith("mods_")
            or not name.endswith(".json")
        ):
            raise RuntimeError(f"非法分片文件名：{name}")

        if name in expected_names:
            raise RuntimeError(f"重复文件名：{name}")

        expected_names.add(name)

        path = RELEASE_DIR / name

        if not path.is_file():
            raise RuntimeError(f"缺少文件：{name}")

        size = path.stat().st_size

        if size != item.get("size"):
            raise RuntimeError(f"文件大小错误：{name}")

        if size <= 0 or size >= ASSET_MAX_BYTES:
            raise RuntimeError(f"文件大小超出限制：{name}")

        if calculate_sha256(path) != item.get("sha256"):
            raise RuntimeError(f"SHA-256 错误：{name}")

        data = load_json(path)

        if not isinstance(data, list):
            raise RuntimeError(f"分片格式错误：{name}")

        if len(data) != item.get("count"):
            raise RuntimeError(f"记录数量错误：{name}")

        for mod in data:
            if not isinstance(mod, dict) or mod.get("id") is None:
                raise RuntimeError(f"无效 Mod 记录：{name}")

            mod_id = str(mod["id"])

            if mod_id in seen_ids:
                raise RuntimeError(f"重复 Mod ID：{mod_id}")

            seen_ids.add(mod_id)

        total_count += len(data)

    if total_count != manifest.get("total_mods"):
        raise RuntimeError("总记录数与 manifest 不一致。")

    index = load_json(index_path)

    if not isinstance(index, dict):
        raise RuntimeError("索引格式错误。")

    if set(index.keys()) != seen_ids:
        raise RuntimeError("索引与数据分片不一致。")

    actual_files = {
        path.name
        for path in RELEASE_DIR.iterdir()
        if path.is_file()
    }

    if actual_files != expected_names:
        raise RuntimeError(
            "Release 目录存在多余文件或缺失文件。"
        )

    return manifest


def create_release(tag, name, draft=True):
    """创建 Release。"""

    payload = {
        "tag_name": tag,
        "name": name,
        "body": (
            "CurseForge Mod data snapshot. "
            "Generated automatically."
        ),
        "draft": draft,
        "prerelease": tag != RELEASE_TAG,
        "generate_release_notes": False,
    }

    response = SESSION.post(
        api_url("releases"),
        json=payload,
        timeout=60,
    )

    response.raise_for_status()

    return response.json()


def upload_asset(release, path):
    """上传一个 Release asset。"""

    size = path.stat().st_size

    if size <= 0 or size >= ASSET_MAX_BYTES:
        raise RuntimeError(
            f"文件大小不符合要求：{path.name}"
        )

    upload_url = release.get("upload_url", "").split("{")[0]

    if not upload_url:
        raise RuntimeError("Release 缺少上传地址。")

    url = f"{upload_url}?name={path.name}"

    with path.open("rb") as file:
        response = SESSION.post(
            url,
            headers={
                "Content-Type": "application/octet-stream",
                "Content-Length": str(size),
            },
            data=file,
            timeout=(30, 1800),
        )

    response.raise_for_status()

    result = response.json()

    if result.get("name") != path.name:
        raise RuntimeError(
            f"上传文件名称不一致：{path.name}"
        )

    if result.get("size") != size:
        raise RuntimeError(
            f"上传文件大小不一致：{path.name}"
        )

    return result


def get_release_by_id(release_id):
    response = SESSION.get(
        api_url(f"releases/{release_id}"),
        timeout=60,
    )

    response.raise_for_status()

    return response.json()


def verify_remote_release(release_id, manifest):
    """检查 GitHub 上的全部 assets。"""

    release = get_release_by_id(release_id)

    remote_assets = {
        asset["name"]: asset
        for asset in release.get("assets", [])
    }

    expected_names = {
        "manifest.json",
        "mods_index.json",
    }

    expected_names.update(
        item["name"] for item in manifest["assets"]
    )

    if set(remote_assets) != expected_names:
        raise RuntimeError(
            "GitHub Release 中的文件集合不完整。"
        )

    local_paths = {
        path.name: path
        for path in RELEASE_DIR.iterdir()
        if path.is_file()
    }

    for name in expected_names:
        remote = remote_assets[name]
        local = local_paths[name]

        if remote.get("size") != local.stat().st_size:
            raise RuntimeError(
                f"远程文件大小不一致：{name}"
            )

    return release


def get_release_by_tag(tag):
    response = SESSION.get(
        api_url(f"releases/tags/{tag}"),
        timeout=60,
    )

    if response.status_code == 404:
        return None

    response.raise_for_status()

    return response.json()


def delete_release(release_id):
    response = SESSION.delete(
        api_url(f"releases/{release_id}"),
        timeout=60,
    )

    response.raise_for_status()


def publish():
    check_environment()

    print("正在验证本地 Release 文件……")

    manifest = validate_release_directory()

    print("本地数据验证通过。")

    existing_staging = get_release_by_tag(STAGING_TAG)

    if existing_staging:
        raise RuntimeError(
            f"临时 Release Tag 已存在：{STAGING_TAG}。"
            "为避免覆盖，停止发布。"
        )

    print("正在创建临时 Release……")

    staging = create_release(
        STAGING_TAG,
        f"CurseForge data staging {GITHUB_RUN_ID}",
        draft=True,
    )

    staging_id = staging["id"]

    try:
        files = sorted(
            path
            for path in RELEASE_DIR.iterdir()
            if path.is_file()
        )

        for path in files:
            print(f"上传：{path.name}")
            upload_asset(staging, path)

        print("正在验证临时 Release……")

        verify_remote_release(
            staging_id,
            manifest,
        )

        print("临时 Release 文件验证通过。")

        # 不自动删除或替换正式 Release。
        # 必须先确认正式发布策略，再执行正式切换。

        print("临时 Release 已完成上传和验证。")
        print(f"临时 Tag：{STAGING_TAG}")
        print(f"临时 Release ID：{staging_id}")

        print(
            "正式 mods-data Release 尚未修改。"
            "旧快照仍然保留。"
        )

    except Exception:
        print(
            "临时 Release 上传或验证失败。"
            "正式 Release 未被修改。"
        )
        raise


def main():
    publish()


if __name__ == "__main__":
    try:
        main()

    except Exception as exc:
        print(
            f"Release 发布失败：{exc}",
            file=sys.stderr,
        )
        sys.exit(1)