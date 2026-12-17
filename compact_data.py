from pathlib import Path
import json, shutil
from sync_common import load_json, save_json, sha256_file, ASSET_MAX_BYTES, CHUNK_TARGET_BYTES, write_chunks, iter_json_records, get_mod_id, utc_now

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "work" / "new_data"
OUTPUT = ROOT / "work" / "release"

def main():
    manifest = load_json(SOURCE / "manifest.json")
    if manifest.get("game_id") != 432:
        raise RuntimeError("Unexpected game_id in staging manifest.")
    if not manifest.get("incremental_watermark"):
        raise RuntimeError("Missing incremental_watermark.")
    seen = set()
    def records():
        for shard in sorted(SOURCE.glob("mods-*.json")):
            for mod in iter_json_records(shard):
                mid = get_mod_id(mod)
                if mid in seen:
                    raise RuntimeError(f"Duplicate mod ID in staging data: {mid}")
                seen.add(mid)
                yield mod
    assets = write_chunks(records(), OUTPUT)
    total = sum(a["count"] for a in assets)
    if total != manifest.get("total_mods"):
        raise RuntimeError(f"Manifest total mismatch: expected {manifest.get('total_mods')}, got {total}")
    result = dict(manifest)
    result["generated_at"] = utc_now()
    result["assets"] = assets
    save_json(OUTPUT / "manifest.json", result)
    print(f"Validated {total} mods; {len(assets)} output shards.")
if __name__ == "__main__":
    main()
