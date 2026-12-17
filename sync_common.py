
from __future__ import annotations

import json
import os
import time
import hashlib
from pathlib import Path
from typing import Any, Iterator

import requests


API_BASE = "https://api.curseforge.com/v1"
GAME_ID = 432
PAGE_SIZE = 50
REQUEST_INTERVAL = 1.0

CHUNK_TARGET_BYTES = 1_800 * 1024 * 1024
ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024

API_KEY = os.getenv("CF_API_KEY")

if not API_KEY:
    raise RuntimeError("Missing CF_API_KEY environment variable")

HEADERS = {
    "x-api-key": API_KEY,
    "Accept": "application/json",
}

SESSION = requests.Session()
SESSION.headers.update(HEADERS)

_last_request_time = 0.0


def request_json(url: str, params: dict | None = None) -> dict:
    global _last_request_time

    elapsed = time.monotonic() - _last_request_time

    if elapsed < REQUEST_INTERVAL:
        time.sleep(REQUEST_INTERVAL - elapsed)

    response = SESSION.get(
        url,
        params=params,
        timeout=60,
    )

    _last_request_time = time.monotonic()

    response.raise_for_status()

    result = response.json()

    if not isinstance(result, dict):
        raise ValueError("API returned invalid JSON structure")

    return result


def fetch_page(index: int = 0) -> dict:
    return request_json(
        f"{API_BASE}/mods/search",
        {
            "gameId": GAME_ID,
            "index": index,
            "pageSize": PAGE_SIZE,
        },
    )


def fetch_all_pages() -> Iterator[dict]:
    index = 0

    while True:
        result = fetch_page(index)

        data = result.get("data", [])

        if not isinstance(data, list):
            raise ValueError("Invalid API data field")

        if not data:
            break

        for mod in data:
            if isinstance(mod, dict):
                yield mod

        pagination = result.get("pagination") or {}

        total = pagination.get("totalCount")

        index += len(data)

        if total is not None and index >= int(total):
            break

        if len(data) < PAGE_SIZE:
            break


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default

    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    temp_path = path.with_suffix(path.suffix + ".tmp")

    with temp_path.open("w", encoding="utf-8") as f:
        json.dump(
            data,
            f,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    temp_path.replace(path)


def canonical_json_bytes(data: Any) -> bytes:
    return json.dumps(
        data,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def data_hash(data: Any) -> str:
    return hashlib.sha256(
        canonical_json_bytes(data)
    ).hexdigest()


def deduplicate_mods(mods: list[dict]) -> list[dict]:
    result = {}

    for mod in mods:
        mod_id = mod.get("id")

        if mod_id is None:
            continue

        result[str(mod_id)] = mod

    return list(result.values())


def load_all_mods(directory: Path) -> list[dict]:
    mods = []

    if not directory.exists():
        return mods

    files = sorted(directory.glob("mods_*.json"))

    for path in files:
        data = load_json(path, [])

        if not isinstance(data, list):
            raise ValueError(
                f"Invalid mod data file: {path}"
            )

        mods.extend(
            item for item in data
            if isinstance(item, dict)
        )

    return deduplicate_mods(mods)


def split_mods(
    mods: list[dict],
    target_bytes: int = CHUNK_TARGET_BYTES,
) -> list[bytes]:
    if target_bytes <= 0 or target_bytes >= ASSET_MAX_BYTES:
        raise ValueError("Invalid chunk size")

    chunks = []
    current = []
    current_size = 2  # []

    for mod in mods:
        encoded = canonical_json_bytes(mod)

        # Account for the comma between array elements.
        added_size = len(encoded) + (1 if current else 0)

        if current and current_size + added_size > target_bytes:
            payload = b"[" + b",".join(current) + b"]"

            if len(payload) >= ASSET_MAX_BYTES:
                raise ValueError("Chunk exceeds GitHub asset limit")

            chunks.append(payload)
            current = []
            current_size = 2
            added_size = len(encoded)

        if current_size + added_size > target_bytes:
            raise ValueError(
                f"Single mod exceeds chunk target: {mod.get('id')}"
            )

        current.append(encoded)
        current_size += added_size

    if current:
        payload = b"[" + b",".join(current) + b"]"

        if len(payload) >= ASSET_MAX_BYTES:
            raise ValueError("Chunk exceeds GitHub asset limit")

        chunks.append(payload)

    return chunks


def write_chunks(
    mods: list[dict],
    output_dir: Path,
) -> list[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)

    for old_file in output_dir.glob("mods_*.json"):
        old_file.unlink()

    chunks = split_mods(mods)
    manifest = []

    for number, payload in enumerate(chunks, start=1):
        filename = f"mods_{number:05d}.json"
        path = output_dir / filename

        path.write_bytes(payload)

        actual_size = path.stat().st_size

        if actual_size >= ASSET_MAX_BYTES:
            raise ValueError(
                f"Asset too large: {filename}"
            )

        manifest.append({
            "name": filename,
            "size": actual_size,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "count": len(json.loads(payload)),
        })

    return manifest
