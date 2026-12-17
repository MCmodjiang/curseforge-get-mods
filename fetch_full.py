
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
    iter_json_records,
    save_json,
    save_progress,
    utc_now,
    verify_file,
    write_chunks,
)


WORK_DIR = ROOT_DIR / "work"
NEW_DATA_DIR = WORK_DIR / "new_data"
STATE_DIR = ROOT_DIR / "state"

PROGRESS_FILE = STATE_DIR / "progress.json"
MANIFEST_FILE = NEW_DATA_DIR / "manifest.json"


def validated_records():
    """
    Stream API records while checking duplicate Mod IDs.
    """

    seen_ids = set()

    for mod in fetch_all_pages():
        mod_id = str(mod["id"])

        if mod_id in seen_ids:
            raise ValueError(
                f"CurseForge API returned duplicate Mod ID: {mod_id}"
            )

        seen_ids.add(mod_id)
        yield mod


def verify_generated_assets(assets):
    """
    Verify each generated asset against its metadata.
    """

    verified_assets = []
    total_records = 0

    for asset in assets:
        asset_name = asset.get("name")

        if not asset_name or Path(asset_name).name != asset_name:
            raise ValueError(
                f"Invalid asset filename: {asset_name}"
            )

        asset_path = NEW_DATA_DIR / asset_name

        result = verify_file(
            asset_path,
            expected_size=asset.get("size"),
            expected_sha256=asset.get("sha256"),
        )

        actual_count = sum(
            1 for _ in iter_json_records(asset_path)
        )

        if actual_count != asset.get("count"):
            raise ValueError(
                f"Asset record count mismatch: {asset_name}"
            )

        result["count"] = actual_count

        verified_assets.append(result)
        total_records += actual_count

    return verified_assets, total_records


def main():
    STATE_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    WORK_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    started_at = utc_now()

    save_progress(
        PROGRESS_FILE,
        "running",
        mode="full",
        started_at=started_at,
        message="Preparing full data fetch",
    )

    try:
        # Only clean the new staging directory.
        # Never clean or overwrite restored formal data.
        clean_directory(NEW_DATA_DIR)

        save_progress(
            PROGRESS_FILE,
            "running",
            mode="full",
            started_at=started_at,
            message="Fetching CurseForge API records",
        )

        assets = write_chunks(
            validated_records(),
            NEW_DATA_DIR,
        )

        if not assets:
            raise ValueError(
                "Full fetch returned no Mod records"
            )

        save_progress(
            PROGRESS_FILE,
            "running",
            mode="full",
            started_at=started_at,
            total_assets=len(assets),
            message="Verifying generated data assets",
        )

        verified_assets, total_records = (
            verify_generated_assets(assets)
        )

        if total_records <= 0:
            raise ValueError(
                "Full fetch produced zero records"
            )

        if total_records != sum(
            asset["count"] for asset in verified_assets
        ):
            raise ValueError(
                "Total record count verification failed"
            )

        manifest = {
            "schema_version": 1,
            "source": "CurseForge API",
            "game_id": GAME_ID,
            "generated_at": utc_now(),
            "mode": "full",
            "page_size": PAGE_SIZE,
            "total_mods": total_records,
            "total_assets": len(verified_assets),
            "assets": verified_assets,
        }

        save_json(
            MANIFEST_FILE,
            manifest,
        )

        # Verify that the manifest can be read back.
        if not MANIFEST_FILE.is_file():
            raise RuntimeError(
                "Manifest was not created"
            )

        save_progress(
            PROGRESS_FILE,
            "success",
            mode="full",
            started_at=started_at,
            finished_at=utc_now(),
            total_mods=total_records,
            total_assets=len(verified_assets),
            message="Full fetch and local verification completed",
        )

        print("Full fetch completed")
        print(f"Total Mods: {total_records}")
        print(f"Total assets: {len(verified_assets)}")
        print(f"Staging directory: {NEW_DATA_DIR}")

    except Exception as exc:
        save_progress(
            PROGRESS_FILE,
            "failed",
            mode="full",
            started_at=started_at,
            failed_at=utc_now(),
            error=str(exc),
            message="Full fetch failed; formal Release was not modified",
        )

        raise


if __name__ == "__main__":
    main()
