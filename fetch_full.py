from pathlib import Path
from sync_common import iter_recent_mods, write_chunks, save_json, utc_now, GAME_ID, DEFAULT_SEED_LIMIT

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "work" / "new_data"


def main():
    started_at = utc_now()
    assets = write_chunks(iter_recent_mods(DEFAULT_SEED_LIMIT), OUT)
    total = sum(a["count"] for a in assets)
    manifest = {
        "schema_version": 1,
        "source": "CurseForge",
        "game_id": GAME_ID,
        "mode": "seed",
        "seed_limit": DEFAULT_SEED_LIMIT,
        "generated_at": utc_now(),
        "incremental_watermark": started_at,
        "total_mods": total,
        "assets": assets,
    }
    save_json(OUT / "manifest.json", manifest)
    print(f"Seed fetch staged: {total} recent mods in {len(assets)} shards.")


if __name__ == "__main__":
    main()
