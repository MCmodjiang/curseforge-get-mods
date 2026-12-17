from datetime import datetime, timezone
from pathlib import Path
import shutil

from sync_common import (
    PAGE_SIZE, JsonArrayChunkWriter, atomic_save_state, fetch_page,
    format_datetime,
)


def main():
    data_dir = Path("data")
    data_dir.mkdir(parents=True, exist_ok=True)
    # A full initialization must not mix with any stale local files.
    for old_file in data_dir.glob("mods-*.json"):
        old_file.unlink()

    latest = datetime(1970, 1, 1, tzinfo=timezone.utc)
    total = 0
    page_index = 0

    with JsonArrayChunkWriter(directory=data_dir, prefix="mods") as writer:
        while True:
            print(f"Full fetch: index={page_index}")
            records = fetch_page(page_index)
            if not records:
                break

            for mod in records:
                writer.write(mod)
                modified = mod.get("dateModified")
                if modified:
                    parsed = datetime.fromisoformat(modified.replace("Z", "+00:00"))
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=timezone.utc)
                    parsed = parsed.astimezone(timezone.utc)
                    latest = max(latest, parsed)
                total += 1

            if len(records) < PAGE_SIZE:
                break
            page_index += PAGE_SIZE

    atomic_save_state({
        "last_update": format_datetime(latest),
        "total_records_seen": total,
        "initialized_at": format_datetime(datetime.now(timezone.utc)),
    })
    print(f"Full fetch completed: {total} records.")


if __name__ == "__main__":
    main()
