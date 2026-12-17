
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sync_common import (
    GAME_ID,
    PAGE_SIZE,
    clean_directory,
    fetch_all_pages,
    read_mod_chunks,
    save_json,
    utc_now,
    write_chunks,
)


DATA_DIR = ROOT_DIR / "data"
WORK_DIR = ROOT_DIR / "work"
NEW_DATA_DIR = WORK_DIR / "new_data"
STATE_DIR = ROOT_DIR / "state"

PROGRESS_FILE = STATE_DIR / "progress.json"
MANIFEST_FILE = NEW_DATA_DIR / "manifest.json"


def get_mod_id(mod):
    mod_id = mod.get("id")

    if mod_id is None:
        raise ValueError("发现缺少 id 字段的 Mod 记录")

    return str(mod_id)


def validate_mods(mods):
    seen_ids = set()

    for mod in mods:
        if not isinstance(mod, dict):
            raise ValueError("Mod 记录必须是 JSON 对象")

        mod_id = get_mod_id(mod)

        if mod_id in seen_ids:
            raise ValueError(f"发现重复 Mod ID：{mod_id}")

        seen_ids.add(mod_id)

    return seen_ids


def build_manifest(
    assets,
    previous_total,
    fetched_total,
    merged_total,
):
    return {
        "schema_version": 1,
        "source": "CurseForge API",
        "game_id": GAME_ID,
        "generated_at": utc_now(),
        "mode": "incremental",
        "page_size": PAGE_SIZE,
        "previous_total_mods": previous_total,
        "fetched_api_mods": fetched_total,
        "total_mods": merged_total,
        "total_assets": len(assets),
        "assets": assets,
    }


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    try:
        save_json(
            PROGRESS_FILE,
            {
                "status": "running",
                "mode": "incremental",
                "started_at": utc_now(),
                "message": "正在读取旧数据",
            },
        )

        if not DATA_DIR.exists():
            raise FileNotFoundError(
                "找不到 data 目录，请先恢复正式 Release 数据"
            )

        old_mods = read_mod_chunks(DATA_DIR)

        if not old_mods:
            raise ValueError(
                "旧数据为空，不能执行增量更新；请先运行全量抓取"
            )

        old_ids = validate_mods(old_mods)

        save_json(
            PROGRESS_FILE,
            {
                "status": "running",
                "mode": "incremental",
                "started_at": utc_now(),
                "previous_total_mods": len(old_mods),
                "message": "正在完整扫描 CurseForge API",
            },
        )

        api_mods = fetch_all_pages()

        if not api_mods:
            raise ValueError(
                "CurseForge API 没有返回任何数据，停止更新"
            )

        api_ids = validate_mods(api_mods)

        merged = {}

        # 先加入旧记录，确保 API 未返回的记录得到保留。
        for mod in old_mods:
            merged[get_mod_id(mod)] = mod

        # API 返回的新记录覆盖旧记录。
        for mod in api_mods:
            merged[get_mod_id(mod)] = mod

        merged_mods = list(merged.values())

        if not merged_mods:
            raise ValueError("合并结果为空")

        validate_mods(merged_mods)

        if len(merged_mods) < len(old_mods):
            raise ValueError(
                "合并后的记录数量小于旧数据数量，停止更新"
            )

        save_json(
            PROGRESS_FILE,
            {
                "status": "running",
                "mode": "incremental",
                "previous_total_mods": len(old_mods),
                "fetched_api_mods": len(api_mods),
                "merged_total_mods": len(merged_mods),
                "message": "正在生成新数据分片",
            },
        )

        clean_directory(NEW_DATA_DIR)

        assets = write_chunks(
            merged_mods,
            NEW_DATA_DIR,
        )

        if not assets:
            raise ValueError("没有生成任何数据分片")

        # 验证分片大小、记录数量、SHA256。
        verified_mods = read_mod_chunks(NEW_DATA_DIR)
        verified_ids = validate_mods(verified_mods)

        if len(verified_mods) != len(merged_mods):
            raise ValueError("分片验证失败：记录数量不一致")

        if verified_ids != set(merged.keys()):
            raise ValueError("分片验证失败：Mod ID 集合不一致")

        for asset in assets:
            asset_name = asset.get("name")
            asset_size = asset.get("size")
            asset_count = asset.get("count")
            asset_sha256 = asset.get("sha256")

            if not asset_name:
                raise ValueError("分片缺少文件名")

            if not asset_size or asset_size <= 0:
                raise ValueError(
                    f"分片大小无效：{asset_name}"
                )

            if not asset_count or asset_count <= 0:
                raise ValueError(
                    f"分片记录数量无效：{asset_name}"
                )

            if not asset_sha256:
                raise ValueError(
                    f"分片缺少 SHA256：{asset_name}"
                )

        manifest = build_manifest(
            assets=assets,
            previous_total=len(old_mods),
            fetched_total=len(api_mods),
            merged_total=len(merged_mods),
        )

        save_json(MANIFEST_FILE, manifest)

        save_json(
            PROGRESS_FILE,
            {
                "status": "success",
                "mode": "incremental",
                "finished_at": utc_now(),
                "previous_total_mods": len(old_mods),
                "fetched_api_mods": len(api_mods),
                "merged_total_mods": len(merged_mods),
                "new_api_ids": len(api_ids - old_ids),
                "updated_or_existing_api_ids": len(api_ids & old_ids),
                "retained_old_ids": len(old_ids - api_ids),
                "total_assets": len(assets),
                "message": "增量数据生成并完成基础验证",
            },
        )

        print(f"旧数据记录数：{len(old_mods)}")
        print(f"API 返回记录数：{len(api_mods)}")
        print(f"合并后记录数：{len(merged_mods)}")
        print(f"新增 ID 数量：{len(api_ids - old_ids)}")
        print(f"API 未返回而保留的旧 ID：{len(old_ids - api_ids)}")
        print(f"生成分片数：{len(assets)}")

    except Exception as exc:
        save_json(
            PROGRESS_FILE,
            {
                "status": "failed",
                "mode": "incremental",
                "failed_at": utc_now(),
                "error": str(exc),
            },
        )
        raise


if __name__ == "__main__":
    main()
