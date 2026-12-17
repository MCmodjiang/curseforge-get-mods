from pathlib import Path
import sys
import traceback

from sync_common import (
    fetch_all_pages,
    deduplicate_mods,
    load_all_mods,
    write_chunks,
    data_hash,
    save_json,
)

ROOT_DIR = Path(__file__).resolve().parent
DATA_DIR = ROOT_DIR / "data"
STATE_DIR = ROOT_DIR / "state"

OUTPUT_DIR = ROOT_DIR / "work" / "new_data"

MANIFEST_PATH = STATE_DIR / "manifest.json"
PROGRESS_PATH = STATE_DIR / "progress.json"


def load_old_snapshot():
    """读取工作流从旧 Release 恢复的数据。"""

    if not DATA_DIR.exists():
        raise RuntimeError(
            "找不到旧数据目录。请先由 GitHub Actions 恢复 mods-data Release。"
        )

    old_mods = load_all_mods(DATA_DIR)

    if not old_mods:
        raise RuntimeError(
            "旧数据为空。首次运行请使用 fetch_full.py。"
        )

    return old_mods


def merge_mods(old_mods, new_mods):
    """按 Mod ID 合并，新 API 数据覆盖旧记录。"""

    merged = {}

    for mod in old_mods:
        mod_id = mod.get("id")

        if mod_id is not None:
            merged[mod_id] = mod

    for mod in new_mods:
        mod_id = mod.get("id")

        if mod_id is not None:
            merged[mod_id] = mod

    return deduplicate_mods(list(merged.values()))


def main():
    print("开始增量同步。")

    STATE_DIR.mkdir(parents=True, exist_ok=True)

    # 1. 读取旧 Release 恢复的数据
    print("正在读取旧数据……")
    old_mods = load_old_snapshot()

    print(f"旧数据数量：{len(old_mods)}")

    # 2. 完整扫描 CurseForge API
    print("正在完整扫描 CurseForge API……")
    new_mods = fetch_all_pages()

    if not new_mods:
        raise RuntimeError(
            "API 没有返回任何 Mod，停止发布以保护旧快照。"
        )

    print(f"本次 API 返回：{len(new_mods)}")

    # 3. 合并数据
    print("正在合并数据……")
    merged_mods = merge_mods(old_mods, new_mods)

    if not merged_mods:
        raise RuntimeError("合并结果为空，停止发布。")

    print(f"合并后总数量：{len(merged_mods)}")

    # 4. 写入独立暂存目录，不直接覆盖旧数据
    print("正在生成新的数据分片……")

    if OUTPUT_DIR.exists():
        for file in OUTPUT_DIR.glob("mods_*.json"):
            file.unlink()

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    assets = write_chunks(
        merged_mods,
        OUTPUT_DIR,
    )

    # 5. 生成 manifest
    manifest = {
        "schema_version": 1,
        "source": "CurseForge API",
        "game_id": 432,
        "total_mods": len(merged_mods),
        "total_assets": len(assets),
        "assets": assets,
        "data_hash": data_hash(merged_mods),
    }

    manifest_path = OUTPUT_DIR / "manifest.json"
    save_json(manifest_path, manifest)

    # 6. 记录同步进度
    progress = {
        "mode": "incremental",
        "completed": True,
        "old_mods": len(old_mods),
        "api_mods": len(new_mods),
        "total_mods": len(merged_mods),
        "total_assets": len(assets),
        "data_hash": manifest["data_hash"],
    }

    save_json(PROGRESS_PATH, progress)

    # 7. 输出结果
    print("增量同步完成。")
    print(f"旧数据：{len(old_mods)}")
    print(f"API 数据：{len(new_mods)}")
    print(f"合并数据：{len(merged_mods)}")
    print(f"分片数量：{len(assets)}")
    print(f"暂存目录：{OUTPUT_DIR}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"增量同步失败：{exc}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)