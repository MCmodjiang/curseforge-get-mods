
from pathlib import Path
import sys
import traceback

from sync_common import (
    GAME_ID,
    iter_released_mods_desc,
    load_json,
    load_all_mods,
    parse_api_datetime,
    utc_now,
    utc_iso,
    write_mod_chunks,
    save_json,
    get_mod_id,
)


ROOT_DIR = Path(__file__).resolve().parent

DATA_DIR = ROOT_DIR / "data"
NEW_DATA_DIR = ROOT_DIR / "work" / "new_data"

OLD_MANIFEST_PATH = DATA_DIR / "manifest.json"


def load_previous_manifest():
    if not OLD_MANIFEST_PATH.is_file():
        raise RuntimeError(
            "找不到旧 Manifest，无法执行增量抓取。"
        )

    manifest = load_json(OLD_MANIFEST_PATH)

    if not isinstance(manifest, dict):
        raise RuntimeError("旧 Manifest 格式错误。")

    watermark = manifest.get("incremental_watermark")

    if not watermark:
        raise RuntimeError(
            "旧 Manifest 缺少 incremental_watermark。"
            "请先完成一次新的完整抓取。"
        )

    parsed = parse_api_datetime(watermark)

    if parsed is None:
        raise RuntimeError(
            f"旧水位线格式错误：{watermark}"
        )

    return manifest, parsed


def main():
    print("开始增量搜索……")

    old_manifest, old_watermark = load_previous_manifest()

    # 使用旧数据建立 ID 集合。
    existing_mods = load_all_mods(DATA_DIR)

    existing_by_id = {
        get_mod_id(mod): mod
        for mod in existing_mods
    }

    existing_ids = set(existing_by_id)

    print(f"旧数据 Mod 数量：{len(existing_ids)}")
    print(f"旧水位线：{utc_iso(old_watermark)}")

    # 记录本轮开始时间，作为待提交的新水位线。
    sync_started_at = utc_now()
    pending_watermark = utc_iso(sync_started_at)

    new_mods = []

    scanned = 0
    stopped_at_boundary = False

    for mod in iter_released_mods_desc():
        scanned += 1

        released_at = parse_api_datetime(
            mod.get("dateReleased")
        )

        # 没有有效发布时间的记录不能可靠地参与时间比较。
        # 不将其加入本轮新增数据，避免错误推进水位线。
        if released_at is None:
            continue

        # 已经进入旧时间范围，停止后续搜索。
        if released_at < old_watermark:
            stopped_at_boundary = True
            print(
                "已到达旧发布时间边界，停止搜索。"
            )
            break

        mod_id = get_mod_id(mod)

        # 包含边界时间的记录，但通过 ID 排除已有 Mod。
        if mod_id not in existing_ids:
            new_mods.append(mod)
            existing_ids.add(mod_id)

        if scanned % 500 == 0:
            print(
                f"已检查 {scanned} 条搜索结果，"
                f"发现 {len(new_mods)} 个新 Mod。"
            )

    if not stopped_at_boundary:
        print(
            "警告：本轮搜索没有遇到旧时间边界。"
            "请检查搜索结果是否达到 API 分页上限。"
        )

    print(f"本轮搜索结果：{scanned}")
    print(f"新增 Mod：{len(new_mods)}")

    # 旧数据和新增数据合并。
    merged_mods = list(existing_by_id.values())
    merged_mods.extend(new_mods)

    # 写入独立的新发布目录，不直接覆盖旧 Release。
    assets = write_mod_chunks(
        merged_mods,
        NEW_DATA_DIR,
    )

    if not assets:
        raise RuntimeError(
            "增量数据没有生成有效分片。"
        )

    manifest = dict(old_manifest)

    manifest.update({
        "schema_version": 1,
        "source": "CurseForge",
        "game_id": GAME_ID,
        "mode": "incremental",
        "generated_at": utc_iso(),

        "total_mods": len(merged_mods),
        "total_assets": len(assets),
        "assets": assets,

        # 正式水位线保持不变。
        "incremental_watermark": utc_iso(old_watermark),

        # 新水位线等待正式发布成功后再提交。
        "pending_incremental_watermark": pending_watermark,

        "last_incremental_started_at": pending_watermark,
        "last_incremental_scanned": scanned,
        "last_incremental_added": len(new_mods),
        "last_incremental_reached_boundary": stopped_at_boundary,
    })

    save_json(
        NEW_DATA_DIR / "manifest.json",
        manifest,
    )

    print("增量数据生成完成。")
    print(f"合并后 Mod 总数：{len(merged_mods)}")
    print(f"新增 Mod：{len(new_mods)}")
    print(f"旧水位线：{utc_iso(old_watermark)}")
    print(f"待提交新水位线：{pending_watermark}")
    print(f"输出目录：{NEW_DATA_DIR}")


if __name__ == "__main__":
    try:
        main()

    except Exception as exc:
        print(
            f"增量抓取失败：{exc}",
            file=sys.stderr,
        )
        traceback.print_exc()
        sys.exit(1)
