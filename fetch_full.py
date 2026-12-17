
import os
import time
from pathlib import Path

from sync_common import (
    GAME_ID,
    PAGE_SIZE,
    request_mods_page,
    write_json_array,
    save_progress,
    utc_now,
)

OUTPUT_DIR = Path("data")
STATE_FILE = Path("state/progress.json")

# 每次成功请求后等待 1 秒
REQUEST_INTERVAL = 1.0

# 每个数据分片的目标大小
CHUNK_SIZE = 1_800 * 1024 * 1024


def fetch_full():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    all_mods = []
    index = 0
    chunk_number = 1
    chunk_size = 0
    total_count = None

    while True:
        print(f"Fetching page: index={index}")

        result = request_mods_page(
            game_id=GAME_ID,
            index=index,
            page_size=PAGE_SIZE,
        )

        mods = result.get("data", [])
        pagination = result.get("pagination", {})

        if total_count is None:
            total_count = pagination.get("totalCount")

        if not mods:
            break

        for mod in mods:
            all_mods.append(mod)

        index += len(mods)

        print(
            f"Fetched {index}"
            + (f" / {total_count}" if total_count is not None else "")
        )

        # 达到分片大小时写入文件
        current_size = sum(
            len(str(mod)) for mod in all_mods
        )

        if current_size >= CHUNK_SIZE:
            output_file = OUTPUT_DIR / (
                f"mods_{chunk_number:05d}.json"
            )

            write_json_array(output_file, all_mods)

            print(f"Saved: {output_file}")

            all_mods.clear()
            chunk_number += 1

        # 只有还有下一页时才等待
        if len(mods) < PAGE_SIZE:
            break

        time.sleep(REQUEST_INTERVAL)

    # 保存剩余数据
    if all_mods:
        output_file = OUTPUT_DIR / (
            f"mods_{chunk_number:05d}.json"
        )

        write_json_array(output_file, all_mods)
        print(f"Saved: {output_file}")

    if total_count is not None and index < total_count:
        raise RuntimeError(
            f"Incomplete fetch: fetched {index}, "
            f"expected {total_count}"
        )

    # 全量抓取成功后更新进度
    save_progress(
        STATE_FILE,
        {
            "last_update": utc_now(),
            "last_index": index,
            "game_id": GAME_ID,
        },
    )

    print(f"Full fetch completed: {index} mods")


if __name__ == "__main__":
    fetch_full()
