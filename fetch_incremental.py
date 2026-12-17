from pathlib import Path
from sync_common import (load_json, iter_json_records, iter_released_mods_since,
                         write_chunks, save_json, utc_now, get_mod_id, GAME_ID)

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
OUT = ROOT / "work" / "new_data"

def main():
    old_manifest = load_json(DATA / "manifest.json")
    watermark = old_manifest.get("incremental_watermark")
    if not watermark:
        raise RuntimeError("Existing manifest has no incremental_watermark; run a full fetch.")
    started_at = utc_now()
    existing = {}
    for shard in sorted(DATA.glob("mods-*.json")):
        for mod in iter_json_records(shard):
            existing[get_mod_id(mod)] = mod
    added = 0
    for mod in iter_released_mods_since(watermark):
        key = get_mod_id(mod)
        if key not in existing:
            existing[key] = mod
            added += 1
    assets = write_chunks(iter(existing.values()), OUT)
    manifest = {
        "schema_version": 1, "source": "CurseForge", "game_id": GAME_ID,
        "mode": "incremental", "generated_at": utc_now(),
        "incremental_watermark": watermark,
        "pending_incremental_watermark": started_at,
        "total_mods": len(existing), "assets": assets
    }
    save_json(OUT / "manifest.json", manifest)
    print(f"Incremental staging complete: {added} new mods; {len(existing)} total.")
if __name__ == "__main__":
    main()
