
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

from sync_common import (
    GAME_ID,
    iter_json_records,
    load_json,
    save_json,
    utc_now,
)

ROOT_DIR = Path(__file__).resolve().parent
RELEASE_DIR = ROOT_DIR / "work" / "release"

MANIFEST_PATH = RELEASE_DIR / "manifest.json"
INDEX_PATH = RELEASE_DIR / "mods_index.json"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def build_index() -> dict[str, Any]:
    if not MANIFEST_PATH.is_file():
        raise RuntimeError("找不到 work/release/manifest.json。")

    manifest = load_json(MANIFEST_PATH, default=None)

    if not isinstance(manifest, dict):
        raise RuntimeError("manifest.json 格式无效。")

    if manifest.get("game_id") != GAME_ID:
        raise RuntimeError("manifest 中的 game_id 与配置不一致。")

    assets = manifest.get("assets")
    if not isinstance(assets, list) or not assets:
        raise RuntimeError("manifest 中没有有效的数据分片列表。")

    mod_to_asset: dict[str, str] = {}
    verified_total = 0

    for asset in assets:
        if not isinstance(asset, dict):
            raise RuntimeError("manifest 的 assets 中存在无效项目。")

        filename = asset.get("name")
        expected_count = asset.get("count")

        if not isinstance(filename, str) or not filename:
            raise RuntimeError("分片名称无效。")

        if (
            isinstance(expected_count, bool)
            or not isinstance(expected_count, int)
            or expected_count < 0
        ):
            raise RuntimeError(f"{filename} 的 count 无效。")

        file_path = RELEASE_DIR / filename

        if not file_path.is_file():
            raise RuntimeError(f"数据分片不存在：{filename}")

        actual_count = 0

        for record in iter_json_records(file_path):
            mod_id = record.get("id")

            if isinstance(mod_id, bool) or not isinstance(mod_id, int):
                raise RuntimeError(f"{filename} 中存在无效 Mod ID。")

            key = str(mod_id)

            if key in mod_to_asset:
                raise RuntimeError(f"发现重复 Mod ID：{mod_id}")

            mod_to_asset[key] = filename
            actual_count += 1

        if actual_count != expected_count:
            raise RuntimeError(
                f"{filename} 记录数不匹配："
                f"manifest={expected_count}，实际={actual_count}"
            )

        verified_total += actual_count
        logger.info("已索引 %s：%s 条", filename, actual_count)

    if verified_total != manifest.get("total_mods"):
        raise RuntimeError(
            "索引扫描总记录数与 manifest.total_mods 不一致。"
        )

    index = {
        "schema_version": 1,
        "source": "CurseForge API",
        "game_id": GAME_ID,
        "generated_at": utc_now(),
        "data_generated_at": manifest.get("generated_at"),
        "mode": manifest.get("mode"),
        "total_mods": verified_total,
        "total_assets": len(assets),
        "assets": assets,
        "mods": mod_to_asset,
    }

    return index


def main() -> None:
    if not RELEASE_DIR.is_dir():
        raise RuntimeError(f"发布目录不存在：{RELEASE_DIR}")

    index = build_index()
    save_json(INDEX_PATH, index)

    if not INDEX_PATH.is_file() or INDEX_PATH.stat().st_size == 0:
        raise RuntimeError("mods_index.json 写入失败。")

    # 更新 manifest，让发布程序能够知道索引文件及其校验信息。
    manifest = load_json(MANIFEST_PATH, default=None)

    if not isinstance(manifest, dict):
        raise RuntimeError("重新读取 manifest.json 失败。")

    import hashlib

    index_hash = hashlib.sha256(INDEX_PATH.read_bytes()).hexdigest()
    index_size = INDEX_PATH.stat().st_size

    manifest["index"] = {
        "name": INDEX_PATH.name,
        "size": index_size,
        "sha256": index_hash,
        "total_mods": index["total_mods"],
    }

    save_json(MANIFEST_PATH, manifest)

    # 回读索引，检查基本结构和数量。
    saved_index = load_json(INDEX_PATH, default=None)

    if not isinstance(saved_index, dict):
        raise RuntimeError("索引文件无法重新解析。")

    if len(saved_index.get("mods", {})) != index["total_mods"]:
        raise RuntimeError("索引 Mod 数量校验失败。")

    logger.info(
        "索引生成完成：%s 条 Mod，%s 个分片，文件大小 %s 字节。",
        index["total_mods"],
        index["total_assets"],
        index_size,
    )


if __name__ == "__main__":
    main()
