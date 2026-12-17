
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from sync_common import (
    GAME_ID,
    PAGE_SIZE,
    clean_directory,
    fetch_all_pages,
    get_mod_id,
    iter_json_records,
    save_json,
    save_progress,
    utc_now,
    verify_file,
    write_chunks,
)

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
WORK_DIR = ROOT_DIR / "work"
NEW_DATA_DIR = WORK_DIR / "new_data"
STATE_DIR = ROOT_DIR / "state"
PROGRESS_FILE = STATE_DIR / "progress.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def load_previous_records() -> dict[int, dict[str, Any]]:
    """读取已恢复的旧分片，并按 Mod ID 建立记录表。"""
    if not DATA_DIR.is_dir():
        raise RuntimeError(
            f"旧数据目录不存在：{DATA_DIR}。"
            "请先运行 restore_release.py；如果没有正式 Release，应运行 fetch_full.py。"
        )

    chunk_files = sorted(DATA_DIR.glob("mods_*.json"))
    if not chunk_files:
        raise RuntimeError(
            f"旧数据目录中没有 mods_*.json：{DATA_DIR}。"
            "不能将空数据当作增量更新成功。"
        )

    records: dict[int, dict[str, Any]] = {}

    for file_path in chunk_files:
        logger.info("读取旧数据：%s", file_path.name)

        for record in iter_json_records(file_path):
            mod_id = get_mod_id(record)

            if mod_id in records:
                raise RuntimeError(
                    f"旧数据存在重复 Mod ID：{mod_id}，文件：{file_path.name}"
                )

            records[mod_id] = record

    if not records:
        raise RuntimeError("旧数据分片中没有任何 Mod 记录。")

    logger.info("旧数据读取完成：%s 条", len(records))
    return records


def fetch_and_merge(
    previous_records: dict[int, dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], int]:
    """扫描全部 API 分页，新记录覆盖旧记录，旧记录不会因 API 缺失而删除。"""
    merged = previous_records
    seen_api_ids: set[int] = set()
    fetched_count = 0

    for record in fetch_all_pages():
        mod_id = get_mod_id(record)

        if mod_id in seen_api_ids:
            raise RuntimeError(f"API 返回重复 Mod ID：{mod_id}")

        seen_api_ids.add(mod_id)
        merged[mod_id] = record
        fetched_count += 1

        if fetched_count % 1000 == 0:
            logger.info("API 已扫描 %s 条记录", fetched_count)

    if fetched_count == 0:
        raise RuntimeError(
            "API 扫描结果为空，停止发布，避免将异常响应当作成功更新。"
        )

    return merged, fetched_count


def verify_generated_assets(assets: list[dict[str, Any]]) -> None:
    """重新验证生成的分片文件及记录数量。"""
    verified_total = 0
    verified_ids: set[int] = set()

    for asset in assets:
        file_path = NEW_DATA_DIR / asset["name"]

        if not verify_file(
            file_path,
            expected_size=asset["size"],
            expected_sha256=asset["sha256"],
        ):
            raise RuntimeError(f"分片完整性校验失败：{file_path.name}")

        count = 0
        for record in iter_json_records(file_path):
            mod_id = get_mod_id(record)

            if mod_id in verified_ids:
                raise RuntimeError(f"生成的数据中存在重复 Mod ID：{mod_id}")

            verified_ids.add(mod_id)
            count += 1

        if count != asset["count"]:
            raise RuntimeError(
                f"{file_path.name} 记录数不匹配："
                f"预期 {asset['count']}，实际 {count}"
            )

        verified_total += count
        logger.info("分片校验通过：%s（%s 条）", file_path.name, count)

    if verified_total != len(verified_ids):
        raise RuntimeError("分片总记录数与唯一 Mod ID 数量不一致。")


def main() -> None:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    save_progress(
        PROGRESS_FILE,
        "running",
        mode="incremental",
        started_at=utc_now(),
    )

    try:
        # 只清理本次输出目录，不修改 restore_release.py 恢复的旧数据。
        clean_directory(NEW_DATA_DIR)

        previous_records = load_previous_records()
        previous_count = len(previous_records)

        merged_records, fetched_count = fetch_and_merge(previous_records)

        logger.info(
            "合并完成：旧数据 %s 条，API 本次返回 %s 条，合并后 %s 条",
            previous_count,
            fetched_count,
            len(merged_records),
        )

        assets = write_chunks(merged_records.values(), NEW_DATA_DIR)

        if not assets:
            raise RuntimeError("没有生成任何数据分片。")

        verify_generated_assets(assets)

        manifest = {
            "schema_version": 1,
            "source": "CurseForge API",
            "game_id": GAME_ID,
            "generated_at": utc_now(),
            "mode": "incremental",
            "page_size": PAGE_SIZE,
            "previous_total_mods": previous_count,
            "fetched_api_mods": fetched_count,
            "total_mods": len(merged_records),
            "total_assets": len(assets),
            "assets": assets,
        }

        manifest_path = NEW_DATA_DIR / "manifest.json"
        save_json(manifest_path, manifest)

        if not manifest_path.is_file() or manifest_path.stat().st_size == 0:
            raise RuntimeError("manifest.json 写入失败或文件为空。")

        save_progress(
            PROGRESS_FILE,
            "success",
            mode="incremental",
            completed_at=utc_now(),
            previous_total_mods=previous_count,
            fetched_api_mods=fetched_count,
            total_mods=len(merged_records),
            total_assets=len(assets),
        )

        logger.info("增量更新完成。")

    except Exception as exc:
        logger.exception("增量更新失败。")
        save_progress(
            PROGRESS_FILE,
            "failed",
            mode="incremental",
            failed_at=utc_now(),
            error=str(exc),
        )
        raise


if __name__ == "__main__":
    main()
