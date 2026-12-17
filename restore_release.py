
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any

import requests

from sync_common import (
    calculate_file_size,
    calculate_sha256,
    load_json,
    save_progress,
    utc_now,
)

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
STATE_DIR = ROOT_DIR / "state"
PROGRESS_FILE = STATE_DIR / "progress.json"

REPOSITORY = os.environ.get("GITHUB_REPOSITORY", "")
RELEASE_TAG = "mods-data"
GITHUB_API = "https://api.github.com"
REQUEST_TIMEOUT = (15, 120)
DOWNLOAD_BLOCK_SIZE = 1024 * 1024

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def github_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    return headers


def get_release() -> dict[str, Any]:
    if not REPOSITORY or "/" not in REPOSITORY:
        raise RuntimeError(
            "缺少有效的 GITHUB_REPOSITORY 环境变量。"
        )

    url = (
        f"{GITHUB_API}/repos/{REPOSITORY}"
        f"/releases/tags/{RELEASE_TAG}"
    )

    response = requests.get(
        url,
        headers=github_headers(),
        timeout=REQUEST_TIMEOUT,
    )

    if response.status_code == 404:
        raise RuntimeError(
            f"正式 Release 不存在：{RELEASE_TAG}。"
            "首次运行应执行全量抓取，而不是恢复旧数据。"
        )

    response.raise_for_status()

    release = response.json()

    if not isinstance(release, dict):
        raise RuntimeError("GitHub Release 响应格式无效。")

    return release


def get_manifest_name(release: dict[str, Any]) -> str:
    body = release.get("body") or ""

    match = re.search(
        r"(?m)^CURSEFORGE_DATA_MANIFEST=(manifest-v[^\s]+\.json)\s*$",
        body,
    )

    if not match:
        raise RuntimeError(
            "正式 Release 描述中找不到有效的 "
            "CURSEFORGE_DATA_MANIFEST 指针。"
        )

    return match.group(1)


def find_asset(
    release: dict[str, Any],
    asset_name: str,
) -> dict[str, Any]:
    assets = release.get("assets")

    if not isinstance(assets, list):
        raise RuntimeError("Release 缺少 assets 列表。")

    matches = [
        asset
        for asset in assets
        if isinstance(asset, dict)
        and asset.get("name") == asset_name
    ]

    if len(matches) != 1:
        raise RuntimeError(
            f"Release 中资产 {asset_name} 的匹配数量不是 1。"
        )

    return matches[0]


def download_asset(
    asset: dict[str, Any],
    destination: Path,
) -> None:
    download_url = asset.get("browser_download_url")

    if not isinstance(download_url, str) or not download_url.startswith(
        "https://"
    ):
        raise RuntimeError(
            f"资产下载地址无效：{asset.get('name')}"
        )

    expected_size = asset.get("size")

    if (
        isinstance(expected_size, bool)
        or not isinstance(expected_size, int)
        or expected_size < 0
    ):
        raise RuntimeError(
            f"资产大小信息无效：{asset.get('name')}"
        )

    destination.parent.mkdir(parents=True, exist_ok=True)

    temporary_path = destination.with_name(
        destination.name + ".part"
    )

    downloaded = 0

    try:
        with requests.get(
            download_url,
            headers=github_headers(),
            stream=True,
            timeout=REQUEST_TIMEOUT,
            allow_redirects=True,
        ) as response:
            response.raise_for_status()

            with temporary_path.open("wb") as output:
                for block in response.iter_content(
                    chunk_size=DOWNLOAD_BLOCK_SIZE
                ):
                    if not block:
                        continue

                    output.write(block)
                    downloaded += len(block)

                    if downloaded > expected_size:
                        raise RuntimeError(
                            f"下载文件超过预期大小：{asset['name']}"
                        )

        if downloaded != expected_size:
            raise RuntimeError(
                f"下载大小不匹配：{asset['name']}，"
                f"预期 {expected_size}，实际 {downloaded}"
            )

        temporary_path.replace(destination)

    except Exception:
        temporary_path.unlink(missing_ok=True)
        raise


def verify_manifest_asset(
    directory: Path,
    asset: dict[str, Any],
) -> Path:
    name = asset.get("name")
    expected_size = asset.get("size")
    expected_hash = asset.get("sha256")
    expected_count = asset.get("count")

    if not isinstance(name, str) or not name:
        raise RuntimeError("manifest 中存在无效资产名称。")

    if (
        isinstance(expected_size, bool)
        or not isinstance(expected_size, int)
        or expected_size < 0
    ):
        raise RuntimeError(f"{name} 的 size 无效。")

    if (
        not isinstance(expected_hash, str)
        or not re.fullmatch(r"[a-fA-F0-9]{64}", expected_hash)
    ):
        raise RuntimeError(f"{name} 的 SHA-256 无效。")

    if (
        isinstance(expected_count, bool)
        or not isinstance(expected_count, int)
        or expected_count < 0
    ):
        raise RuntimeError(f"{name} 的 count 无效。")

    file_path = directory / name

    if calculate_file_size(file_path) != expected_size:
        raise RuntimeError(f"{name} 文件大小校验失败。")

    if calculate_sha256(file_path).lower() != expected_hash.lower():
        raise RuntimeError(f"{name} SHA-256 校验失败。")

    return file_path


def verify_chunk_records(
    file_path: Path,
    expected_count: int,
) -> None:
    from sync_common import get_mod_id, iter_json_records

    count = 0

    for record in iter_json_records(file_path):
        get_mod_id(record)
        count += 1

    if count != expected_count:
        raise RuntimeError(
            f"{file_path.name} 记录数不匹配："
            f"预期 {expected_count}，实际 {count}"
        )


def restore() -> dict[str, Any]:
    release = get_release()
    manifest_name = get_manifest_name(release)

    manifest_asset = find_asset(release, manifest_name)

    temporary_root = Path(
        tempfile.mkdtemp(
            prefix="curseforge-restore-",
            dir=ROOT_DIR,
        )
    )

    temporary_data = temporary_root / "data"
    temporary_data.mkdir(parents=True, exist_ok=True)

    try:
        manifest_path = temporary_data / "manifest.json"

        logger.info("下载正式 manifest：%s", manifest_name)
        download_asset(manifest_asset, manifest_path)

        manifest = load_json(manifest_path, default=None)

        if not isinstance(manifest, dict):
            raise RuntimeError("下载的 manifest 格式无效。")

        assets = manifest.get("assets")
        total_mods = manifest.get("total_mods")

        if not isinstance(assets, list) or not assets:
            raise RuntimeError("manifest 中没有有效的数据分片。")

        if (
            isinstance(total_mods, bool)
            or not isinstance(total_mods, int)
            or total_mods <= 0
        ):
            raise RuntimeError("manifest.total_mods 无效。")

        verified_total = 0
        all_ids: set[int] = set()

        for asset_info in assets:
            if not isinstance(asset_info, dict):
                raise RuntimeError("manifest 中存在无效分片项目。")

            asset_name = asset_info.get("name")
            if not isinstance(asset_name, str):
                raise RuntimeError("分片名称无效。")

            # 只允许普通文件名，禁止目录穿越。
            if Path(asset_name).name != asset_name:
                raise RuntimeError(
                    f"分片名称包含非法路径：{asset_name}"
                )

            remote_asset = find_asset(release, asset_name)
            destination = temporary_data / asset_name

            logger.info("下载数据分片：%s", asset_name)
            download_asset(remote_asset, destination)

            verified_path = verify_manifest_asset(
                temporary_data,
                asset_info,
            )

            verify_chunk_records(
                verified_path,
                asset_info["count"],
            )

            from sync_common import get_mod_id, iter_json_records

            for record in iter_json_records(verified_path):
                mod_id = get_mod_id(record)

                if mod_id in all_ids:
                    raise RuntimeError(
                        f"不同分片中出现重复 Mod ID：{mod_id}"
                    )

                all_ids.add(mod_id)

            verified_total += asset_info["count"]

        if verified_total != total_mods:
            raise RuntimeError(
                f"总记录数不匹配：manifest={total_mods}，"
                f"实际={verified_total}"
            )

        # 保留恢复所用的 manifest，便于后续排查和复核。
        logger.info(
            "全部数据校验通过：%s 条记录，%s 个分片。",
            verified_total,
            len(assets),
        )

        return {
            "temporary_data": temporary_data,
            "temporary_root": temporary_root,
            "total_mods": verified_total,
            "total_assets": len(assets),
            "manifest_name": manifest_name,
        }

    except Exception:
        shutil.rmtree(temporary_root, ignore_errors=True)
        raise


def main() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    save_progress(
        PROGRESS_FILE,
        "running",
        mode="restore",
        started_at=utc_now(),
    )

    try:
        result = restore()

        temporary_data = result["temporary_data"]
        backup_dir = ROOT_DIR / "data.backup"

        # 旧 data 目录只在新数据完整校验后才替换。
        if backup_dir.exists():
            shutil.rmtree(backup_dir)

        if DATA_DIR.exists():
            DATA_DIR.replace(backup_dir)

        try:
            temporary_data.replace(DATA_DIR)
        except Exception:
            # 替换失败时恢复旧目录。
            if backup_dir.exists() and not DATA_DIR.exists():
                backup_dir.replace(DATA_DIR)
            raise

        if backup_dir.exists():
            shutil.rmtree(backup_dir)

        shutil.rmtree(result["temporary_root"], ignore_errors=True)

        save_progress(
            PROGRESS_FILE,
            "success",
            mode="restore",
            completed_at=utc_now(),
            total_mods=result["total_mods"],
            total_assets=result["total_assets"],
            manifest=result["manifest_name"],
        )

        logger.info("正式 Release 数据恢复完成。")

    except Exception as exc:
        logger.exception("正式 Release 数据恢复失败。")

        save_progress(
            PROGRESS_FILE,
            "failed",
            mode="restore",
            failed_at=utc_now(),
            error=str(exc),
        )
        raise


if __name__ == "__main__":
    main()
