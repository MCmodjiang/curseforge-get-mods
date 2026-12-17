from pathlib import Path
from sync_common import fetch_all_pages, write_chunks, save_json, utc_now, GAME_ID

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "work" / "new_data"

def main():
    started_at = utc_now()
    assets = write_chunks(fetch_all_pages(), OUT)
    total = sum(a["count"] for a in assets)
    manifest = {
        "schema_version": 1, "source": "CurseForge", "game_id": GAME_ID,
        "mode": "full", "generated_at": utc_now(),
        "incremental_watermark": started_at,
        "total_mods": total, "assets": assets
    }
    save_json(OUT / "manifest.json", manifest)
    print(f"Full fetch staged: {total} mods in {len(assets)} shards.")

if __name__ == "__main__":
    main()
