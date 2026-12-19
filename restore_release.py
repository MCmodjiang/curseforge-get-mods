from pathlib import Path
import os, re, shutil
import requests
from sync_common import sha256_file

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
API = "https://api.github.com"
TAG = os.getenv("RELEASE_TAG", "mods-data")

def gh_headers():
    token = os.getenv("GITHUB_TOKEN", "")
    if not token:
        raise RuntimeError("GITHUB_TOKEN is missing.")
    return {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}

def main():
    repo = os.getenv("GITHUB_REPOSITORY", "")
    if not repo:
        raise RuntimeError("GITHUB_REPOSITORY is missing.")
    r = requests.get(f"{API}/repos/{repo}/releases/tags/{TAG}", headers=gh_headers(), timeout=60)
    if r.status_code == 404:
        raise RuntimeError("No existing mods-data Release. Run a full fetch first.")
    r.raise_for_status()
    release = r.json()
    match = re.search(r"^CURSEFORGE_DATA_MANIFEST=(manifest-v[0-9A-Za-z_.-]+\.json)$", release.get("body") or "", re.M)
    if not match:
        raise RuntimeError("Release description has no valid manifest pointer.")
    assets = {a["name"]: a for a in release.get("assets", [])}
    manifest_name = match.group(1)
    if manifest_name not in assets:
        raise RuntimeError("Referenced manifest asset is missing.")
    def download(name, target, expected_size=None, expected_sha256=None):
        asset = assets.get(name)
        if not asset:
            raise RuntimeError(f"Release asset missing: {name}")
        response = requests.get(asset["browser_download_url"], timeout=180)
        response.raise_for_status()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(response.content)
        if expected_size is not None and target.stat().st_size != expected_size:
            raise RuntimeError(f"Restored asset size mismatch: {name}")
        if expected_sha256 and sha256_file(target) != expected_sha256:
            raise RuntimeError(f"Restored asset checksum mismatch: {name}")
    if DATA.exists():
        shutil.rmtree(DATA)
    DATA.mkdir(parents=True)
    manifest_path = DATA / "manifest.json"
    download(manifest_name, manifest_path)
    import json
    manifest = json.loads(manifest_path.read_text("utf-8"))
    for item in manifest["assets"]:
        download(item["name"], DATA / item["name"], item.get("size"), item.get("sha256"))
    print(f"Restored {manifest.get('total_mods')} records from Release.")
if __name__ == "__main__":
    main()
