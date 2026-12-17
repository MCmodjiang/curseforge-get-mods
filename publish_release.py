from pathlib import Path
import os, re, json, shutil, time
import requests
from sync_common import load_json, sha256_file, ASSET_MAX_BYTES

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "work" / "release"
API = "https://api.github.com"
TAG = os.getenv("RELEASE_TAG", "mods-data")
MANAGED = re.compile(r"^(?:manifest|mods_index|mods)-v[0-9A-Za-z_.-]+\\.json$")

def headers():
    token = os.getenv("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is missing.")
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}

def req(method, url, **kwargs):
    response = requests.request(method, url, headers=headers(), timeout=180, **kwargs)
    response.raise_for_status()
    return response

def main():
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if not repo:
        raise RuntimeError("GITHUB_REPOSITORY is missing.")
    source_manifest = load_json(DATA / "manifest.json")
    version = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + os.getenv("GITHUB_RUN_ID", "local")
    assets = []
    for item in source_manifest["assets"]:
        name = item["name"]
        src = DATA / name
        if src.stat().st_size >= ASSET_MAX_BYTES or sha256_file(src) != item["sha256"]:
            raise RuntimeError(f"Asset validation failed: {name}")
        versioned = f"mods-v{version}-{Path(name).stem.split('-')[-1]}.json"
        target = DATA / versioned
        shutil.copy2(src, target)
        assets.append({"name": versioned, "size": target.stat().st_size, "count": item["count"], "sha256": sha256_file(target)})
    index_src = DATA / "mods_index.json"
    index_name = f"mods_index-v{version}.json"
    index_target = DATA / index_name
    shutil.copy2(index_src, index_target)
    index_info = {"name": index_name, "size": index_target.stat().st_size, "sha256": sha256_file(index_target)}
    final_manifest = dict(source_manifest)
    if final_manifest.get("pending_incremental_watermark"):
        final_manifest["incremental_watermark"] = final_manifest.pop("pending_incremental_watermark")
    final_manifest["assets"] = assets
    final_manifest["index"] = index_info
    final_manifest["version"] = version
    manifest_name = f"manifest-v{version}.json"
    manifest_path = DATA / manifest_name
    manifest_path.write_text(json.dumps(final_manifest, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    upload_files = [DATA / a["name"] for a in assets] + [index_target, manifest_path]

    release_url = f"{API}/repos/{repo}/releases/tags/{TAG}"
    get = requests.get(release_url, headers=headers(), timeout=60)
    if get.status_code == 404:
        # A failed first publication may have left a draft; find and reuse it.
        listing = req("GET", f"{API}/repos/{repo}/releases?per_page=100").json()
        release = next((x for x in listing if x.get("tag_name") == TAG and x.get("draft")), None)
        if release is None:
            release = req("POST", f"{API}/repos/{repo}/releases",
                json={"tag_name": TAG, "name": "CurseForge Mods Data", "draft": True, "body": ""}).json()
    else:
        get.raise_for_status()
        release = get.json()

    release_id = release["id"]
    upload_url = release["upload_url"].split("{")[0]
    uploaded_names = set()
    for path in upload_files:
        with path.open("rb") as f:
            response = requests.post(
                upload_url, params={"name": path.name},
                headers={**headers(), "Content-Type": "application/octet-stream"},
                data=f, timeout=900
            )
        response.raise_for_status()
        uploaded_names.add(path.name)

    # Verify the assets against the exact release ID (works for drafts too).
    refreshed = req("GET", f"{API}/repos/{repo}/releases/{release_id}").json()
    remote = {a["name"]: a for a in refreshed.get("assets", [])}
    for path in upload_files:
        if path.name not in remote or remote[path.name]["size"] != path.stat().st_size:
            raise RuntimeError(f"Remote asset verification failed: {path.name}")

    # Switch the pointer only after every new asset has been uploaded and verified.
    body = (refreshed.get("body") or "").splitlines()
    body = [line for line in body if not line.startswith("CURSEFORGE_DATA_MANIFEST=")]
    body.append(f"CURSEFORGE_DATA_MANIFEST={manifest_name}")
    req("PATCH", f"{API}/repos/{repo}/releases/{release_id}",
        json={"body": "\n".join(body), "draft": False})

    # Delete previous managed assets only after the pointer has switched.
    refreshed = req("GET", f"{API}/repos/{repo}/releases/{release_id}").json()
    for asset in refreshed.get("assets", []):
        if MANAGED.match(asset["name"]) and asset["name"] not in uploaded_names:
            req("DELETE", f"{API}/repos/{repo}/releases/assets/{asset['id']}")
    print(f"Published {version}: {len(assets)} shards, {source_manifest['total_mods']} mods.")
if __name__ == "__main__":
    main()
