
from pathlib import Path
import sys
import traceback

from sync_common import (
    GAME_ID,
    fetch_all_pages,
    utc_iso,
    write_mod_chunks,
    save_json,
    deduplicate_mods,
)


ROOT_DIR = Path(__file__).resolve().parent

DATA_DIR = ROOT_DIR / "data"
STATE_DIR = ROOT_DIR / "state"
MANIFEST_PATH = STATE_DIR / "manifest.json"


def main():
    print("开始 CurseForge 首次完整抓取……")

    # 在请求开始前记录时间，避免抓取期间发布的 Mod 被漏掉。
    full_fetch_started_at = utc_iso()

    print(f"完整抓取开始时间：{full_fetch_started_at}")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    mods = []

    for mod in fetch_all_pages():
        mods.append(mod)

        if len(mods) % 500 == 0:
            print(f"已搜索到 {len(mods)} 个 Mod。")

    mods = deduplicate_mods(mods)

    if not mods:
        raise RuntimeError(
            "完整抓取没有得到任何 Mod，停止生成 Manifest。"
        )

    print(f"搜索结束，去重后共 {len(mods)} 个 Mod。")

    assets = write_mod_chunks(
        mods,
        DATA_DIR,
    )

    if not assets:
        raise RuntimeError("没有生成任何数据分片。")

    manifest = {
        "schema_version": 1,
        "source": "CurseForge",
        "game_id": GAME_ID,
        "mode": "full",

        "generated_at": utc_iso(),

        # 后续增量搜索使用这个时间。
        "incremental_watermark": full_fetch_started_at,

        "watermark_type": "dateReleased",
        "watermark_sort_field": 11,

        "full_fetch_started_at": full_fetch_started_at,
        "full_fetch_completed_at": utc_iso(),

        "total_mods": len(mods),
        "total_assets": len(assets),
        "assets": assets,
    }

    save_json(
        MANIFEST_PATH,
        manifest,
    )

    # 同时在 data 中保留 Manifest，便于本地检查和恢复。
    save_json(
        DATA_DIR / "manifest.json",
        manifest,
    )

    print("完整抓取成功。")
    print(f"Mod 总数：{len(mods)}")
    print(f"数据分片数：{len(assets)}")
    print(f"增量水位线：{full_fetch_started_at}")
    print(f"Manifest：{MANIFEST_PATH}")


if __name__ == "__main__":
    try:
        main()

    except Exception as exc:
        print(
            f"完整抓取失败：{exc}",
            file=sys.stderr,
        )
        traceback.print_exc()
        sys.exit(1)
