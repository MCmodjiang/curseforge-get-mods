from pathlib import Path
import json
from sync_common import iter_json_records, save_json

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "work" / "release"
INDEX_PATH = DATA_DIR / "mods_index.json"

def index_record(mod):
    return {
        "name": mod.get("name"), "slug": mod.get("slug"),
        "authors": [x.get("name") for x in (mod.get("authors") or []) if isinstance(x, dict) and x.get("name") is not None],
        "categories": [x.get("name") for x in (mod.get("categories") or []) if isinstance(x, dict) and x.get("name") is not None],
        "downloads": mod.get("downloadCount", 0),
        "versions": [x.get("gameVersion") for x in (mod.get("latestFilesIndexes") or []) if isinstance(x, dict) and x.get("gameVersion") is not None]
    }

def main():
    manifest = json.loads((DATA_DIR / "manifest.json").read_text("utf-8"))
    index = {}
    for shard in manifest["assets"]:
        for mod in iter_json_records(DATA_DIR / shard["name"]):
            mid = mod.get("id")
            if mid is not None:
                index[str(mid)] = index_record(mod)
    save_json(INDEX_PATH, index)
    print(f"Index generated: {len(index)} entries.")
if __name__ == "__main__":
    main()
