from pathlib import Path
import json
from sync_common import iter_json_records, save_json

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "work" / "release"
INDEX_PATH = DATA_DIR / "mods_index.json"
MAX_SCREENSHOTS = 8


def _valid_url(value) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if value.startswith("https://") or value.startswith("http://"):
        return value
    return ""


def _asset_url(asset: dict) -> str:
    for key in ("thumbnailUrl", "url"):
        url = _valid_url(asset.get(key))
        if url:
            return url
    return ""


def _clean_text(value) -> str:
    return value if isinstance(value, str) else ""


def normalize_logo(mod: dict) -> dict:
    logo = mod.get("logo")
    if not isinstance(logo, dict):
        return {}
    thumbnail_url = _valid_url(logo.get("thumbnailUrl"))
    url = _valid_url(logo.get("url"))
    if not thumbnail_url and not url:
        return {}
    return {
        "thumbnailUrl": thumbnail_url,
        "url": url,
        "title": _clean_text(logo.get("title")),
    }


def normalize_screenshots(mod: dict) -> list[dict]:
    screenshots = mod.get("screenshots")
    if not isinstance(screenshots, list):
        return []
    result = []
    for shot in screenshots[:MAX_SCREENSHOTS]:
        if not isinstance(shot, dict):
            continue
        thumbnail_url = _valid_url(shot.get("thumbnailUrl"))
        url = _valid_url(shot.get("url"))
        if not thumbnail_url and not url:
            continue
        result.append(
            {
                "id": shot.get("id", ""),
                "title": _clean_text(shot.get("title")),
                "thumbnailUrl": thumbnail_url,
                "url": url,
            }
        )
    return result


def index_record(mod):
    logo = normalize_logo(mod)
    return {
        "name": mod.get("name"),
        "slug": mod.get("slug"),
        "authors": [x.get("name") for x in (mod.get("authors") or []) if isinstance(x, dict) and x.get("name") is not None],
        "categories": [x.get("name") for x in (mod.get("categories") or []) if isinstance(x, dict) and x.get("name") is not None],
        "downloads": mod.get("downloadCount", 0),
        "versions": [x.get("gameVersion") for x in (mod.get("latestFilesIndexes") or []) if isinstance(x, dict) and x.get("gameVersion") is not None],
        "iconUrl": logo.get("thumbnailUrl") or logo.get("url") or "",
        "logo": logo,
        "screenshots": normalize_screenshots(mod),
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
