import os
from datetime import datetime, timezone
from pathlib import Path

from sync_common import (
    PAGE_SIZE, JsonArrayChunkWriter, atomic_save_state, fetch_page,
    format_datetime, load_state, parse_datetime,
)


def main():
    state = load_state()
    last_update = parse_datetime(state["last_update"])
    latest_seen = last_update

    run_id = os.getenv("GITHUB_RUN_ID", "manual")
    run_attempt = os.getenv("GITHUB_RUN_ATTEMPT", "1")
    output_prefix = f"mods-update-{run_id}-{run_attempt}"

    data_dir = Path("data")
    data_dir.mkdir(parents=True, exist_ok=True)

    page_index = 0
    total_seen = 0
    total_updated = 0
    writer = None

    try:
        while True:
            print(f"Incremental scan: index={page_index}")
            records = fetch_page(page_index)
            if not records:
                break

            changed = []
            for mod in records:
                total_seen += 1
                modified = parse_datetime(mod.get("dateModified"))
                if modified and modified > latest_seen:
                    latest_seen = modified
                if modified and modified > last_update:
                    changed.append(mod)

            if changed:
                if writer is None:
                    writer = JsonArrayChunkWriter(
                        directory=data_dir,
                        prefix=output_prefix,
                    )
                for mod in changed:
                    writer.write(mod)
                    total_updated += 1

            # Do not stop at the first unchanged page: the existing endpoint
            # does not explicitly guarantee dateModified ordering.
            if len(records) < PAGE_SIZE:
                break
            page_index += PAGE_SIZE

        if writer is not None:
            writer.close()

        # Save progress only after every page has been scanned successfully.
        state["last_update"] = format_datetime(latest_seen)
        state["total_records_scanned"] = total_seen
        state["last_incremental_updated"] = total_updated
        atomic_save_state(state)

    except Exception:
        if writer is not None and writer.handle:
            writer.handle.close()
        # Do not advance progress on a failed or incomplete scan.
        raise

    print(
        f"Incremental scan completed: scanned={total_seen}, "
        f"updated={total_updated}, last_update={format_datetime(latest_seen)}"
    )


if __name__ == "__main__":
    main()
