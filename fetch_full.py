
from __future__ import annotations

import json
import sys
from pathlib import Path

from sync_common import (
    fetch_all_pages,
    deduplicate_mods,
    write_chunks,
    data_hash,
)


ROOT_DIR = Path(__file__).resolve().parent

DATA_DIR = ROOT_DIR / "data"
STATE_DIR = ROOT_DIR / "state"

MANIFEST_PATH = STATE_DIR / "manifest.json"
PROGRESS_PATH = STATE_DIR / "progress.json"


def main():
    print("Starting full CurseForge data fetch...")

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    mods = []
    seen_ids = set()

    page_count = 0

    for mod in fetch_all_pages():
        mod_id = mod.get("id")

        if mod_id is None:
            continue

        key = str(mod_id)

        if key in seen_ids:
            continue

        seen_ids.add(key)
        mods.append(mod)

        if len(mods) % 1000 == 0:
            print(f"Fetched {len(mods)} mods")

    if not mods:
        raise RuntimeError(
            "No mods were fetched. Refusing to publish empty data."
        )

    mods = deduplicate_mods(mods)

    print(f"Total unique mods: {len(mods)}")

    manifest_entries = write_chunks(
        mods,
        DATA_DIR,
    )

    manifest = {
        "schema_version": 1,
        "source": "CurseForge API",
        "game_id": 432,
        "total_mods": len(mods),
        "total_assets": len(manifest_entries),
        "assets": manifest_entries,
        "data_hash": data_hash(mods),
    }

    with MANIFEST_PATH.open(
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            manifest,
            f,
            ensure_ascii=False,
            indent=2,
        )

    progress = {
        "mode": "full",
        "completed": True,
        "total_mods": len(mods),
    }

    with PROGRESS_PATH.open(
        "w",
        encoding="utf-8",
    ) as f:
        json.dump(
            progress,
            f,
            ensure_ascii=False,
            indent=2,
        )

    print("Full fetch completed successfully.")
    print(f"Mods: {len(mods)}")
    print(f"Assets: {len(manifest_entries)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FULL FETCH FAILED: {exc}", file=sys.stderr)
        raise
