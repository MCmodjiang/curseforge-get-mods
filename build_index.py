import json
from pathlib import Path

from sync_common import iter_json_records


DATA_DIR = Path("data")
INDEX_PATH = Path("index/mods_index.json")


def index_record(mod):
    return {
        "name": mod.get("name"),
        "slug": mod.get("slug"),
        "authors": [
            author.get("name")
            for author in (mod.get("authors") or [])
            if isinstance(author, dict) and author.get("name") is not None
        ],
        "categories": [
            category.get("name")
            for category in (mod.get("categories") or [])
            if isinstance(category, dict) and category.get("name") is not None
        ],
        "downloads": mod.get("downloadCount", 0),
        "versions": [
            item.get("gameVersion")
            for item in (mod.get("latestFilesIndexes") or [])
            if isinstance(item, dict) and item.get("gameVersion") is not None
        ],
    }


def main():
    if not DATA_DIR.exists():
        raise RuntimeError("data directory is missing.")

    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    temp_path = INDEX_PATH.with_suffix(".json.tmp")
    seen = set()
    first = True

    with temp_path.open("w", encoding="utf-8") as output:
        output.write("{")
        for source in sorted(DATA_DIR.glob("mods-*.json")):
            for mod in iter_json_records(source):
                mod_id = mod.get("id")
                if mod_id is None:
                    continue
                key = str(mod_id)
                if key in seen:
                    continue
                seen.add(key)
                if not first:
                    output.write(",")
                output.write(json.dumps(key, ensure_ascii=False))
                output.write(":")
                output.write(json.dumps(index_record(mod), ensure_ascii=False, separators=(",", ":")))
                first = False
        output.write("}\n")

    # Validate before replacing the previous index.
    with temp_path.open("r", encoding="utf-8") as handle:
        json.load(handle)
    temp_path.replace(INDEX_PATH)
    print(f"Index generated: {len(seen)} unique mods.")


if __name__ == "__main__":
    main()
