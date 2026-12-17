
from __future__ import annotations

import sys
from pathlib import Path

from sync_common import (
    GAME_ID,
    PAGE_SIZE,
    clean_directory,
    fetch_all_pages,
    save_json,
    utc_now,
    write_chunks,
)


ROOT_DIR = Path(__file__).resolve().parent

DATA_DIR = ROOT_DIR / "data"

STATE_DIR = ROOT_DIR / "state"

MANIFEST_PATH = STATE_DIR / "manifest.json"

PROGRESS_PATH = STATE_DIR / "progress.json"


def main():
    print("Starting CurseForge full data fetch.")

    print(f"Game ID: {GAME_ID}")
    print(f"Page size: {PAGE_SIZE}")

    STATE_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    save_json(
        PROGRESS_PATH,
        {
            "status": "running",
            "mode": "full",
            "started_at": utc_now(),
            "completed_at": None,
            "total_mods": 0,
            "total_assets": 0,
        }
    )

    try:
        # ----------------------------------------------------
        # Fetch all records
        # ----------------------------------------------------

        print("Fetching all CurseForge Mods...")

        mods = fetch_all_pages()

        if not mods:
            raise RuntimeError(
                "CurseForge returned no Mods. "
                "Refusing to create an empty snapshot."
            )

        print(f"Fetched {len(mods)} records.")

        # ----------------------------------------------------
        # Prepare output directory
        # ----------------------------------------------------

        clean_directory(DATA_DIR)

        # ----------------------------------------------------
        # Write data chunks
        # ----------------------------------------------------

        print("Writing data chunks...")

        assets = write_chunks(
            mods,
            DATA_DIR
        )

        total_mods = sum(
            asset["count"]
            for asset in assets
        )

        if total_mods != len(mods):
            raise RuntimeError(
                "Written record count does not match "
                "the fetched record count."
            )

        # ----------------------------------------------------
        # Build manifest
        # ----------------------------------------------------

        manifest = {
            "schema_version": 1,

            "source": "CurseForge",

            "game_id": GAME_ID,

            "generated_at": utc_now(),

            "mode": "full",

            "page_size": PAGE_SIZE,

            "total_mods": total_mods,

            "total_assets": len(assets),

            "assets": assets,
        }

        save_json(
            MANIFEST_PATH,
            manifest
        )

        # ----------------------------------------------------
        # Save completed progress
        # ----------------------------------------------------

        save_json(
            PROGRESS_PATH,
            {
                "status": "completed",
                "mode": "full",
                "started_at": None,
                "completed_at": utc_now(),
                "total_mods": total_mods,
                "total_assets": len(assets),
            }
        )

        print("--------------------------------")
        print("Full fetch completed.")
        print(f"Total Mods: {total_mods}")
        print(f"Total Assets: {len(assets)}")
        print(f"Data Directory: {DATA_DIR}")
        print(f"Manifest: {MANIFEST_PATH}")
        print("--------------------------------")

    except Exception as error:

        save_json(
            PROGRESS_PATH,
            {
                "status": "failed",
                "mode": "full",
                "failed_at": utc_now(),
                "error": str(error),
            }
        )

        print(
            f"Full fetch failed: {error}",
            file=sys.stderr
        )

        raise


if __name__ == "__main__":
    main()
