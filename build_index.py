from pathlib import Path
import json
from sync_common import iter_json_records, save_json

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "work" / "release"
INDEX_PATH = DATA_DIR / "mods_index.json"
MAX_SCREENSHOTS = 8

MOD_LOADER = {1: "forge", 2: "fabric", 3: "quilt", 4: "neoforge"}
HASH_ALGO = {1: "sha1", 2: "md5"}
DEP_TYPE = {1: "required", 2: "optional", 3: "incompatible", 4: "embedded"}


def _valid_url(value) -> str:
    if not isinstance(value, str):
        return ""
    value = value.strip()
    if value.startswith("https://") or value.startswith("http://"):
        return value
    return ""


def _clean_text(value) -> str:
    return value if isinstance(value, str) else ""


def _names(items) -> list[str]:
    out = []
    for x in items or []:
        if not isinstance(x, dict):
            continue
        value = x.get("name")
        if value is None:
            continue
        text = value if isinstance(value, str) else str(value)
        if text.strip():
            out.append(text)
    return out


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


def latest_files(mod: dict) -> list[dict]:
    """每个游戏版本保留一个最新正式版文件，并从 latestFiles 补齐大小、哈希、依赖。

    下载地址由客户端按 ForgeCDN 规则拼接：
        https://edge.forgecdn.net/files/{fileId // 1000}/{fileId % 1000}/{fileName}
    上游记录缺失的字段直接省略，不写空值。
    """
    best: dict[str, dict] = {}
    for item in mod.get("latestFilesIndexes") or []:
        if not isinstance(item, dict):
            continue
        if item.get("releaseType") not in (1, None):
            continue
        file_id = item.get("fileId")
        file_name = item.get("fileName") or item.get("filename")
        game_version = (item.get("gameVersion") or "").strip()
        if not isinstance(file_id, int) or file_id <= 0 or not file_name or not game_version:
            continue
        if game_version not in best or file_id > best[game_version]["fileId"]:
            raw_loader = item.get("modLoader")
            mod_loader = MOD_LOADER.get(raw_loader, raw_loader if isinstance(raw_loader, str) else "")
            best[game_version] = {
                "fileId": file_id,
                "fileName": file_name,
                "gameVersion": game_version,
                "modLoader": mod_loader,
            }

    by_id = {}
    for f in mod.get("latestFiles") or []:
        if isinstance(f, dict) and isinstance(f.get("id"), int):
            by_id[f["id"]] = f

    for entry in best.values():
        meta = by_id.get(entry["fileId"])
        if not meta:
            continue
        size = meta.get("fileLength") or meta.get("fileSize")
        if isinstance(size, int) and size > 0:
            entry["size"] = size
        for h in meta.get("hashes") or []:
            if isinstance(h, dict) and h.get("value"):
                entry["hash"] = h["value"]
                entry["hashType"] = HASH_ALGO.get(h.get("algorithm"), "unknown")
                break
        deps = []
        for d in meta.get("dependencies") or []:
            if isinstance(d, dict) and d.get("modId"):
                deps.append({
                    "modId": d["modId"],
                    "type": DEP_TYPE.get(d.get("dependencyType"), "unknown"),
                })
        if deps:
            entry["deps"] = deps

    return sorted(best.values(), key=lambda x: x["fileId"], reverse=True)


def index_record(mod):
    logo = normalize_logo(mod)
    versions = []
    for item in mod.get("latestFilesIndexes") or []:
        if not isinstance(item, dict):
            continue
        gv = item.get("gameVersion")
        if isinstance(gv, str) and gv.strip() and gv not in versions:
            versions.append(gv)
    record = {
        "name": mod.get("name"),
        "slug": mod.get("slug"),
        "authors": _names(mod.get("authors")),
        "categories": _names(mod.get("categories")),
        "downloads": mod.get("downloadCount", 0),
        "versions": versions,
        "iconUrl": logo.get("thumbnailUrl") or logo.get("url") or "",
        "logo": logo,
        "screenshots": normalize_screenshots(mod),
        "files": latest_files(mod),
    }
    if mod.get("dateReleased"):
        record["dateReleased"] = mod["dateReleased"]
    if mod.get("dateModified"):
        record["dateModified"] = mod["dateModified"]
    return record


def main():
    manifest = json.loads((DATA_DIR / "manifest.json").read_text("utf-8"))
    index = {}
    for shard in manifest["assets"]:
        for mod in iter_json_records(DATA_DIR / shard["name"]):
            mid = mod.get("id")
            if mid is None:
                continue
            record = index_record(mod)
            if not record.get("name") or not record.get("slug"):
                continue
            index[str(mid)] = record
    save_json(INDEX_PATH, index)
    print(f"Index generated: {len(index)} entries.")


if __name__ == "__main__":
    main()
