
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any, Iterator

from sync_common import (
    clean_directory,
    iter_json_records,
    load_json,
    save_json,
    utc_now,
    verify_file,
    write_chunks,
)

ROOT_DIR = Path(__file__).resolve().parent
NEW_DATA_DIR = ROOT_DIR / "work" / "new_data"
RELEASE_DIR = ROOT_DIR / "work" / "release"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def iter_all_records(source_dir: Path) -> Iterator[dict[str, Any]]:
    """按文件顺序逐条读取源分片，不一次性加载所有记录。"""
    chunk_files = sorted(source_dir.glob("mods_*.json"))

    if not chunk_files:
        raise RuntimeError(f"找不到数据分片：{source_dir}")

    seen_ids: set[int] = set()
    total = 0

    for file_path in chunk_files:
        logger.info("读取分片：%s", file_path.name)

        for record in iter_json_records(file_path):
            mod_id = record.get("id")

            if isinstance(mod_id, bool) or not isinstance(mod_id, int):
                raise RuntimeError(
                    f"记录缺少有效的整数 Mod ID：{file_path.name}"
                )

            if mod_id in seen_ids:
                raise RuntimeError(f"发现重复 Mod ID：{mod_id}")

            seen_ids.add(mod_id)
            total += 1
            yield record

    if total == 0:
        raise RuntimeError("源分片中没有任何记录。")


def verify_release_assets(
    assets: list[dict[str, Any]],
    expected_total: int,
) -> None:
    """校验发布目录中的全部分片。"""
    actual_total = 0
    seen_ids: set[int] = set()

    for asset in assets:
        name = asset.get("name")
        if not isinstance(name, str) or not name:
            raise RuntimeError("分片清单中存在无效文件名。")

        file_path = RELEASE_DIR / name

        if not verify_file(
            file_path,
            expected_size=asset["size"],
            expected_sha256=asset["sha256"],
        ):
            raise RuntimeError(f"分片完整性校验失败：{name}")

        actual_count = 0

        for record in iter_json_records(file_path):
            mod_id = record.get("id")

            if isinstance(mod_id, bool) or not isinstance(mod_id, int):
                raise RuntimeError(f"{name} 中存在无效 Mod ID。")

            if mod_id in seen_ids:
                raise RuntimeError(f"发布数据中存在重复 Mod ID：{mod_id}")

            seen_ids.add(mod_id)
            actual_count += 1

        if actual_count != asset["count"]:
            raise RuntimeError(
                f"{name} 记录数不匹配："
                f"清单为 {asset['count']}，实际为 {actual_count}"
            )

        actual_total += actual_count
        logger.info("发布分片校验通过：%s", name)

    if actual_total != expected_total:
        raise RuntimeError(
            f"发布数据总记录数不匹配："
            f"预期 {expected_total}，实际 {actual_total}"
        )


def main() -> None:
    if not NEW_DATA_DIR.is_dir():
        raise RuntimeError(
            f"待整理的数据目录不存在：{NEW_DATA_DIR}。"
            "请先运行 fetch_full.py 或 fetch_incremental.py。"
        )

    source_manifest_path = NEW_DATA_DIR / "manifest.json"
    if not source_manifest_path.is_file():
        raise RuntimeError("缺少 new_data/manifest.json。")

    source_manifest = load_json(source_manifest_path, default=None)

    if not isinstance(source_manifest, dict):
        raise RuntimeError("源 manifest.json 格式无效。")

    source_total = source_manifest.get("total_mods")
    if isinstance(source_total, bool) or not isinstance(source_total, int):
        raise RuntimeError("源 manifest 缺少有效的 total_mods。")

    RELEASE_DIR.parent.mkdir(parents=True, exist_ok=True)
    clean_directory(RELEASE_DIR)

    try:
        # 重新写入发布分片，确保输出目录内容来自本次已校验的数据。
        assets = write_chunks(
            iter_all_records(NEW_DATA_DIR),
            RELEASE_DIR,
        )

        if not assets:
            raise RuntimeError("没有生成发布分片。")

        verify_release_assets(assets, source_total)

        release_manifest = dict(source_manifest)
        release_manifest.update(
            {
                "generated_at": utc_now(),
                "total_mods": source_total,
                "total_assets": len(assets),
                "assets": assets,
            }
        )

        manifest_path = RELEASE_DIR / "manifest.json"
        save_json(manifest_path, release_manifest)

        if not manifest_path.is_file() or manifest_path.stat().st_size == 0:
            raise RuntimeError("发布 manifest 写入失败。")

        # 再读取一次 manifest，避免只验证文件存在而没有验证内容。
        saved_manifest = load_json(manifest_path, default=None)

        if not isinstance(saved_manifest, dict):
            raise RuntimeError("发布 manifest 无法重新解析。")

        if saved_manifest.get("total_mods") != source_total:
            raise RuntimeError("发布 manifest 的总记录数不一致。")

        if saved_manifest.get("assets") != assets:
            raise RuntimeError("发布 manifest 的分片清单不一致。")

        logger.info(
            "数据整理完成：%s 条记录，%s 个分片。",
            source_total,
            len(assets),
        )

    except Exception:
        logger.exception("数据整理失败。")
        raise


if __name__ == "__main__":
    main()
