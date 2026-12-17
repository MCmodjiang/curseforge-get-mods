from pathlib import Path
import hashlib
import json
import os
import shutil
import sys
import tempfile

import requests


ROOT_DIR = Path(__file__).resolve().parent

DATA_DIR = ROOT_DIR / "data"
INDEX_DIR = ROOT_DIR / "index"
INDEX_PATH = INDEX_DIR / "mods_index.json"

RELEASE_TAG = "mods-data"

GITHUB_REPOSITORY = os.getenv("GITHUB_REPOSITORY")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

API_BASE = "https://api.github.com"
CHUNK_SIZE = 8 * 1024 * 1024
ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024


SESSION = requests.Session()

SESSION.headers.update({
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
})

if GITHUB_TOKEN:
    SESSION.headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"


def get_release():
    """获取指定 Tag 对应的 Release。"""

    if not GITHUB_REPOSITORY:
        raise RuntimeError(
            "缺少 GITHUB_REPOSITORY 环境变量。"
        )

    url = (
        f"{API_BASE}/repos/{GITHUB_REPOSITORY}"
        f"/releases/tags/{RELEASE_TAG}"
    )

    response = SESSION.get(url, timeout=60)
    response.raise_for_status()

    release = response.json()

    if release.get("draft"):
        raise RuntimeError(
            "目标 Release 是 Draft，不能恢复。"
        )

    return release


def download_asset(asset, destination):
    """流式下载 Release asset。"""

    name = asset.get("name")

    if not name or Path(name).name != name:
        raise RuntimeError(
            f"非法 asset 文件名：{name}"
        )

    if name not in ("manifest.json", "mods_index.json"):
        if not (
            name.startswith("mods_")
            and name.endswith(".json")
        ):
            raise RuntimeError(
                f"不允许下载的文件：{name}"
            )

    expected_size = asset.get("size")

    if not isinstance(expected_size, int):
        raise RuntimeError(
            f"asset 大小无效：{name}"
        )

    if expected_size <= 0 or expected_size >= ASSET_MAX_BYTES:
        raise RuntimeError(
            f"asset 大小超出允许范围：{name}"
        )

    url = asset.get("browser_download_url")

    if not url:
        raise RuntimeError(
            f"缺少下载地址：{name}"
        )

    digest = hashlib.sha256()
    downloaded = 0

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    with SESSION.get(
        url,
        stream=True,
        timeout=(30, 300),
        headers={
            "Accept": "application/octet-stream"
        },
    ) as response:

        response.raise_for_status()

        with destination.open("wb") as file:
            for chunk in response.iter_content(CHUNK_SIZE):

                if not chunk:
                    continue

                downloaded += len(chunk)

                if downloaded > expected_size:
                    raise RuntimeError(
                        f"下载文件超过声明大小：{name}"
                    )

                file.write(chunk)
                digest.update(chunk)

    if downloaded != expected_size:
        raise RuntimeError(
            f"下载大小不一致：{name}，"
            f"预期 {expected_size}，实际 {downloaded}"
        )

    return digest.hexdigest()


def load_json(path):
    with path.open(
        "r",
        encoding="utf-8",
    ) as file:
        return json.load(file)


def verify_snapshot(directory):
    """根据 manifest 验证所有数据分片和索引。"""

    manifest_path = directory / "manifest.json"

    if not manifest_path.is_file():
        raise RuntimeError(
            "Release 缺少 manifest.json。"
        )

    manifest = load_json(manifest_path)

    assets = manifest.get("assets")

    if not isinstance(assets, list) or not assets:
        raise RuntimeError(
            "manifest 中没有有效的数据分片。"
        )

    total_count = 0
    seen_names = set()
    seen_ids = set()

    for item in assets:

        name = item.get("name")

        if not name or Path(name).name != name:
            raise RuntimeError(
                "manifest 中存在非法文件名。"
            )

        if name in seen_names:
            raise RuntimeError(
                f"manifest 中存在重复文件：{name}"
            )

        seen_names.add(name)

        file_path = directory / name

        if not file_path.is_file():
            raise RuntimeError(
                f"缺少数据分片：{name}"
            )

        size = file_path.stat().st_size

        if size != item.get("size"):
            raise RuntimeError(
                f"文件大小校验失败：{name}"
            )

        if size >= ASSET_MAX_BYTES:
            raise RuntimeError(
                f"分片超过 2 GiB：{name}"
            )

        digest = hashlib.sha256()

        with file_path.open("rb") as file:
            for chunk in iter(
                lambda: file.read(CHUNK_SIZE),
                b"",
            ):
                digest.update(chunk)

        if digest.hexdigest() != item.get("sha256"):
            raise RuntimeError(
                f"SHA-256 校验失败：{name}"
            )

        with file_path.open(
            "r",
            encoding="utf-8",
        ) as file:
            mods = json.load(file)

        if not isinstance(mods, list):
            raise RuntimeError(
                f"分片格式错误：{name}"
            )

        if len(mods) != item.get("count"):
            raise RuntimeError(
                f"记录数量校验失败：{name}"
            )

        for mod in mods:

            if (
                not isinstance(mod, dict)
                or mod.get("id") is None
            ):
                raise RuntimeError(
                    f"分片中存在无效 Mod 记录：{name}"
                )

            mod_id = str(mod["id"])

            if mod_id in seen_ids:
                raise RuntimeError(
                    f"发现重复 Mod ID：{mod_id}"
                )

            seen_ids.add(mod_id)

        total_count += len(mods)

    if total_count != manifest.get("total_mods"):
        raise RuntimeError(
            "总 Mod 数量与 manifest 不一致。"
        )

    index_path = directory / "mods_index.json"

    if not index_path.is_file():
        raise RuntimeError(
            "Release 缺少 mods_index.json。"
        )

    index = load_json(index_path)

    if not isinstance(index, dict):
        raise RuntimeError(
            "mods_index.json 格式错误。"
        )

    if len(index) != total_count:
        raise RuntimeError(
            "索引数量与 Mod 数据数量不一致。"
        )

    if set(index.keys()) != seen_ids:
        raise RuntimeError(
            "索引中的 Mod ID 与数据分片不一致。"
        )

    return manifest


def replace_local_data(staging_dir):
    """验证完成后替换本地数据，失败时尝试回滚。"""

    backup_dir = ROOT_DIR / "work" / "restore_backup"

    DATA_DIR.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    backup_dir.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    if backup_dir.exists():
        shutil.rmtree(backup_dir)

    had_old_data = DATA_DIR.exists()
    had_old_index = INDEX_PATH.exists()

    index_backup = backup_dir.parent / "restore_index_backup.json"

    if index_backup.exists():
        index_backup.unlink()

    if had_old_data:
        DATA_DIR.rename(backup_dir)

    if had_old_index:
        INDEX_PATH.rename(index_backup)

    try:
        staging_data = staging_dir / "data"
        staging_index = staging_dir / "mods_index.json"

        staging_data.rename(DATA_DIR)

        INDEX_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

        shutil.copy2(
            staging_index,
            INDEX_PATH,
        )

    except Exception:

        if DATA_DIR.exists():
            shutil.rmtree(DATA_DIR)

        if INDEX_PATH.exists():
            INDEX_PATH.unlink()

        if had_old_data and backup_dir.exists():
            backup_dir.rename(DATA_DIR)

        if had_old_index and index_backup.exists():
            index_backup.rename(INDEX_PATH)

        raise

    if backup_dir.exists():
        shutil.rmtree(backup_dir)

    if index_backup.exists():
        index_backup.unlink()


def main():

    print("正在查找 GitHub Release……")

    release = get_release()
    assets = release.get("assets", [])

    if not assets:
        raise RuntimeError(
            "Release 中没有任何 assets。"
        )

    asset_map = {}

    for asset in assets:

        name = asset.get("name")

        if not name or name in asset_map:
            raise RuntimeError(
                "Release 存在空名称或重复名称的 asset。"
            )

        asset_map[name] = asset

    required_files = {
        "manifest.json",
        "mods_index.json",
    }

    if not required_files.issubset(asset_map):
        raise RuntimeError(
            "Release 缺少 manifest.json 或 mods_index.json。"
        )

    with tempfile.TemporaryDirectory(
        prefix="curseforge-restore-",
        dir=ROOT_DIR,
    ) as temporary:

        staging_dir = Path(temporary)
        data_staging = staging_dir / "data"

        data_staging.mkdir()

        print("正在下载 manifest……")

        download_asset(
            asset_map["manifest.json"],
            data_staging / "manifest.json",
        )

        manifest = load_json(
            data_staging / "manifest.json"
        )

        manifest_assets = manifest.get("assets")

        if (
            not isinstance(manifest_assets, list)
            or not manifest_assets
        ):
            raise RuntimeError(
                "Release manifest 的 assets 无效。"
            )

        shard_names = []

        for item in manifest_assets:

            name = item.get("name")

            if (
                not name
                or Path(name).name != name
                or not name.startswith("mods_")
                or not name.endswith(".json")
            ):
                raise RuntimeError(
                    "manifest 包含非法分片文件名。"
                )

            if name in shard_names:
                raise RuntimeError(
                    f"manifest 存在重复分片：{name}"
                )

            shard_names.append(name)

        missing = [
            name for name in shard_names
            if name not in asset_map
        ]

        if missing:
            raise RuntimeError(
                f"Release 缺少必要文件：{missing}"
            )

        print(
            f"准备恢复 {len(shard_names)} 个数据分片。"
        )

        for name in shard_names:

            print(f"下载：{name}")

            download_asset(
                asset_map[name],
                data_staging / name,
            )

        print("正在下载索引……")

        download_asset(
            asset_map["mods_index.json"],
            staging_dir / "mods_index.json",
        )

        verify_snapshot(data_staging)

        print(
            "Release 数据校验通过，开始恢复本地目录。"
        )

        replace_local_data(staging_dir)

    print("旧 Release 数据恢复完成。")


if __name__ == "__main__":

    try:
        main()

    except Exception as exc:

        print(
            f"恢复失败：{exc}",
            file=sys.stderr,
        )

        sys.exit(1)