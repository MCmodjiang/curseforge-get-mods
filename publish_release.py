
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

ROOT_DIR = Path(__file__).resolve().parent
RELEASE_DIR = ROOT_DIR / "work" / "release"
PUBLISH_DIR = ROOT_DIR / "work" / "publish"
STATE_DIR = ROOT_DIR / "state"
PROGRESS_FILE = STATE_DIR / "progress.json"

GITHUB_API = "https://api.github.com"
RELEASE_TAG = "mods-data"

REQUEST_TIMEOUT = (15, 120)
ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_environment() -> tuple[str, str]:
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")

    if not repository or "/" not in repository:
        raise RuntimeError("缺少有效的 GITHUB_REPOSITORY。")

    if not token:
        raise RuntimeError("缺少 GITHUB_TOKEN。")

    return repository, token


def github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def api_request(
    method: str,
    url: str,
    token: str,
    **kwargs: Any,
) -> requests.Response:
    response = requests.request(
        method,
        url,
        headers=github_headers(token),
        timeout=REQUEST_TIMEOUT,
        **kwargs,
    )

    response.raise_for_status()
    return response


def make_version() -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    run_attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")

    # 只允许安全字符进入资产名称。
    safe_run_id = re.sub(r"[^A-Za-z0-9_-]", "_", run_id)
    safe_attempt = re.sub(r"[^A-Za-z0-9_-]", "_", run_attempt)

    return f"{timestamp}-{safe_run_id}-{safe_attempt}"


def load_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        value = json.load(file)

    if not isinstance(value, dict):
        raise RuntimeError(f"JSON 根节点不是对象：{path.name}")

    return value


def save_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = path.with_name(path.name + ".tmp")

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(
            value,
            file,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        )
        file.write("\n")
        file.flush()
        os.fsync(file.fileno())

    temporary_path.replace(path)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()

    with path.open("rb") as file:
        while True:
            block = file.read(1024 * 1024)
            if not block:
                break
            digest.update(block)

    return digest.hexdigest()


def verify_local_asset(path: Path) -> int:
    if not path.is_file():
        raise RuntimeError(f"待发布文件不存在：{path}")

    size = path.stat().st_size

    if size <= 0:
        raise RuntimeError(f"待发布文件为空：{path.name}")

    if size >= ASSET_MAX_BYTES:
        raise RuntimeError(
            f"资产达到或超过 2 GiB 限制：{path.name}，"
            f"大小 {size} 字节"
        )

    return size


def prepare_versioned_assets(version: str) -> tuple[Path, list[Path], str]:
    """复制数据并统一改为唯一版本名称。"""
    source_manifest_path = RELEASE_DIR / "manifest.json"
    source_index_path = RELEASE_DIR / "mods_index.json"

    if not source_manifest_path.is_file():
        raise RuntimeError("缺少 work/release/manifest.json。")

    if not source_index_path.is_file():
        raise RuntimeError("缺少 work/release/mods_index.json。")

    manifest = load_json(source_manifest_path)
    index = load_json(source_index_path)

    source_assets = manifest.get("assets")

    if not isinstance(source_assets, list) or not source_assets:
        raise RuntimeError("manifest 中没有有效的数据分片。")

    if not isinstance(index.get("mods"), dict):
        raise RuntimeError("索引中的 mods 字段无效。")

    PUBLISH_DIR.parent.mkdir(parents=True, exist_ok=True)

    if PUBLISH_DIR.exists():
        shutil.rmtree(PUBLISH_DIR)

    PUBLISH_DIR.mkdir(parents=True)

    old_to_new: dict[str, str] = {}
    new_assets: list[dict[str, Any]] = []
    upload_files: list[Path] = []

    # 版本化数据分片。
    for number, asset in enumerate(source_assets, start=1):
        if not isinstance(asset, dict):
            raise RuntimeError("manifest 中存在无效分片项目。")

        old_name = asset.get("name")

        if not isinstance(old_name, str) or Path(old_name).name != old_name:
            raise RuntimeError("分片名称无效。")

        source_path = RELEASE_DIR / old_name
        size = verify_local_asset(source_path)

        new_name = f"mods_{version}_{number:05d}.json"
        destination = PUBLISH_DIR / new_name

        shutil.copyfile(source_path, destination)

        if destination.stat().st_size != size:
            raise RuntimeError(f"复制文件大小不一致：{new_name}")

        digest = sha256_file(destination)

        new_asset = dict(asset)
        new_asset.update(
            {
                "name": new_name,
                "size": size,
                "sha256": digest,
            }
        )

        new_assets.append(new_asset)
        upload_files.append(destination)
        old_to_new[old_name] = new_name

    # 更新索引中的分片引用。
    mod_mapping = index["mods"]

    for mod_id, old_name in list(mod_mapping.items()):
        if old_name not in old_to_new:
            raise RuntimeError(
                f"索引引用了 manifest 中不存在的分片：{old_name}"
            )

        mod_mapping[mod_id] = old_to_new[old_name]

    index["assets"] = new_assets
    index["generated_at"] = utc_now()
    index["data_generated_at"] = manifest.get("generated_at")

    index_name = f"mods_index-v{version}.json"
    index_path = PUBLISH_DIR / index_name
    save_json(index_path, index)

    index_size = verify_local_asset(index_path)
    index_hash = sha256_file(index_path)

    # 更新 manifest 中的版本化资产引用。
    manifest["assets"] = new_assets
    manifest["total_assets"] = len(new_assets)
    manifest["generated_at"] = utc_now()
    manifest["version"] = version
    manifest["index"] = {
        "name": index_name,
        "size": index_size,
        "sha256": index_hash,
        "total_mods": index.get("total_mods"),
    }

    manifest_name = f"manifest-v{version}.json"
    manifest_path = PUBLISH_DIR / manifest_name
    save_json(manifest_path, manifest)

    verify_local_asset(manifest_path)

    upload_files.append(index_path)
    upload_files.append(manifest_path)

    # 再次检查所有待上传文件。
    for file_path in upload_files:
        verify_local_asset(file_path)

    return manifest_path, upload_files, manifest_name


def get_or_create_release(
    repository: str,
    token: str,
) -> dict[str, Any]:
    url = (
        f"{GITHUB_API}/repos/{repository}"
        f"/releases/tags/{RELEASE_TAG}"
    )

    response = requests.get(
        url,
        headers=github_headers(token),
        timeout=REQUEST_TIMEOUT,
    )

    if response.status_code == 200:
        release = response.json()

        if release.get("draft"):
            raise RuntimeError(
                "正式 Release 当前是 Draft 状态，停止发布。"
            )

        return release

    if response.status_code != 404:
        response.raise_for_status()

    logger.info("正式 Release 不存在，创建：%s", RELEASE_TAG)

    create_url = f"{GITHUB_API}/repos/{repository}/releases"

    response = api_request(
        "POST",
        create_url,
        token,
        json={
            "tag_name": RELEASE_TAG,
            "name": "CurseForge Mod Data",
            "body": (
                "CurseForge Mod 数据正式发布。\n"
                "当前版本尚未完成切换。"
            ),
            "draft": False,
            "prerelease": False,
        },
    )

    return response.json()


def upload_asset(
    release: dict[str, Any],
    file_path: Path,
    token: str,
) -> dict[str, Any]:
    upload_url = release.get("upload_url")

    if not isinstance(upload_url, str):
        raise RuntimeError("Release 缺少 upload_url。")

    # GitHub 返回的 upload_url 通常带有 {?name,label} 模板。
    upload_url = upload_url.split("{", 1)[0]

    url = upload_url + "?name=" + quote(file_path.name, safe="")

    size = verify_local_asset(file_path)

    logger.info(
        "上传资产：%s（%s 字节）",
        file_path.name,
        size,
    )

    with file_path.open("rb") as file:
        response = requests.post(
            url,
            headers={
                **github_headers(token),
                "Content-Type": "application/json",
                "Content-Length": str(size),
            },
            data=file,
            timeout=(15, 600),
        )

    response.raise_for_status()
    result = response.json()

    if result.get("name") != file_path.name:
        raise RuntimeError(
            f"GitHub 返回的资产名称不匹配：{file_path.name}"
        )

    if result.get("size") != size:
        raise RuntimeError(
            f"GitHub 返回的资产大小不匹配：{file_path.name}"
        )

    expected_hash = sha256_file(file_path)
    remote_digest = result.get("digest")

    # GitHub 提供 digest 时进行比对。
    if remote_digest:
        expected_digest = f"sha256:{expected_hash}"

        if remote_digest.lower() != expected_digest.lower():
            raise RuntimeError(
                f"GitHub 返回的 SHA-256 不匹配：{file_path.name}"
            )

    logger.info("上传成功：%s", file_path.name)
    return result


def list_release_assets(
    repository: str,
    release_id: int,
    token: str,
) -> list[dict[str, Any]]:
    url = (
        f"{GITHUB_API}/repos/{repository}"
        f"/releases/{release_id}/assets"
    )

    assets: list[dict[str, Any]] = []

    while url:
        response = api_request("GET", url, token)
        page = response.json()

        if not isinstance(page, list):
            raise RuntimeError("GitHub 资产列表响应无效。")

        assets.extend(page)

        # 解析 Link 响应头中的下一页地址。
        url = None
        link_header = response.headers.get("Link", "")

        for part in link_header.split(","):
            if 'rel="next"' in part:
                match = re.search(r"<([^>]+)>", part)
                if match:
                    url = match.group(1)
                break

    return assets


def switch_manifest_pointer(
    repository: str,
    release: dict[str, Any],
    manifest_name: str,
    token: str,
) -> dict[str, Any]:
    release_id = release.get("id")

    if not isinstance(release_id, int):
        raise RuntimeError("Release ID 无效。")

    body = release.get("body") or ""

    pointer_line = f"CURSEFORGE_DATA_MANIFEST={manifest_name}"

    pattern = re.compile(
        r"(?m)^CURSEFORGE_DATA_MANIFEST=.*$"
    )

    if pattern.search(body):
        new_body = pattern.sub(pointer_line, body)
    else:
        new_body = body.rstrip() + "\n\n" + pointer_line + "\n"

    url = (
        f"{GITHUB_API}/repos/{repository}"
        f"/releases/{release_id}"
    )

    response = api_request(
        "PATCH",
        url,
        token,
        json={"body": new_body},
    )

    updated_release = response.json()

    if pointer_line not in (updated_release.get("body") or ""):
        raise RuntimeError("正式 manifest 指针更新后校验失败。")

    logger.info("正式版本指针已切换：%s", manifest_name)
    return updated_release


def is_managed_asset(name: str) -> bool:
    return (
        name.startswith("manifest-v")
        or name.startswith("mods_index-v")
        or re.fullmatch(r"mods_.+_\d{5}\.json", name) is not None
    )


def cleanup_old_assets(
    repository: str,
    release: dict[str, Any],
    current_names: set[str],
    token: str,
) -> None:
    """只在指针切换成功后清理旧版本管理资产。"""
    release_id = release["id"]

    assets = list_release_assets(
        repository,
        release_id,
        token,
    )

    for asset in assets:
        name = asset.get("name")
        asset_id = asset.get("id")

        if not isinstance(name, str) or not isinstance(asset_id, int):
            continue

        if name in current_names:
            continue

        if not is_managed_asset(name):
            continue

        url = (
            f"{GITHUB_API}/repos/{repository}"
            f"/releases/assets/{asset_id}"
        )

        try:
            api_request("DELETE", url, token)
            logger.info("已清理旧资产：%s", name)
        except requests.RequestException:
            # 新版本指针已经切换，清理失败不应让本次发布回滚。
            logger.exception("旧资产清理失败，保留待下次清理：%s", name)


def save_progress(status: str, **details: Any) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    value = {
        "status": status,
        "updated_at": utc_now(),
        **details,
    }

    temporary = PROGRESS_FILE.with_name(
        PROGRESS_FILE.name + ".tmp"
    )

    with temporary.open("w", encoding="utf-8") as file:
        json.dump(value, file, ensure_ascii=False, indent=2)
        file.write("\n")

    temporary.replace(PROGRESS_FILE)


def main() -> None:
    repository, token = get_environment()

    save_progress(
        "running",
        mode="publish",
        started_at=utc_now(),
    )

    try:
        version = make_version()

        logger.info("本次发布版本：%s", version)

        manifest_path, upload_files, manifest_name = (
            prepare_versioned_assets(version)
        )

        current_names = {
            file_path.name for file_path in upload_files
        }

        release = get_or_create_release(repository, token)
        release_id = release.get("id")

        if not isinstance(release_id, int):
            raise RuntimeError("无法取得正式 Release ID。")

        # 防止同名资产导致上传失败或误覆盖。
        existing_assets = list_release_assets(
            repository,
            release_id,
            token,
        )

        existing_names = {
            asset.get("name")
            for asset in existing_assets
            if isinstance(asset, dict)
        }

        conflicts = current_names.intersection(existing_names)

        if conflicts:
            raise RuntimeError(
                "发现同名资产，停止发布以避免覆盖："
                + ", ".join(sorted(conflicts))
            )

        # 先上传所有数据分片、索引和 manifest。
        for file_path in upload_files:
            upload_asset(release, file_path, token)

        # 上传完成后，重新读取远端资产清单。
        uploaded_assets = list_release_assets(
            repository,
            release_id,
            token,
        )

        uploaded_names = {
            asset.get("name")
            for asset in uploaded_assets
            if isinstance(asset, dict)
        }

        missing = current_names - uploaded_names

        if missing:
            raise RuntimeError(
                "远端资产检查失败，缺少："
                + ", ".join(sorted(missing))
            )

        # 只有全部新资产上传完成后才切换正式指针。
        updated_release = switch_manifest_pointer(
            repository,
            release,
            manifest_name,
            token,
        )

        # 指针切换成功后，才清理旧版本。
        cleanup_old_assets(
            repository,
            updated_release,
            current_names,
            token,
        )

        save_progress(
            "success",
            mode="publish",
            completed_at=utc_now(),
            version=version,
            manifest=manifest_name,
            total_assets=len(upload_files),
        )

        logger.info("正式 Release 发布完成。")

    except Exception as exc:
        logger.exception("正式 Release 发布失败。")

        save_progress(
            "failed",
            mode="publish",
            failed_at=utc_now(),
            error=str(exc),
        )
        raise


if __name__ == "__main__":
    main()
