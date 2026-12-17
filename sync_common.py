
from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import time

from pathlib import Path
from typing import Any, Iterable

import requests


# ============================================================
# CurseForge API configuration
# ============================================================

API_BASE = "https://api.curseforge.com/v1"

GAME_ID = 432

PAGE_SIZE = 50

REQUEST_INTERVAL = 1.0

MAX_RETRIES = 8

BACKOFF_BASE = 2.0

BACKOFF_MAX = 120.0

REQUEST_TIMEOUT = (15, 120)


# ============================================================
# Data storage configuration
# ============================================================

CHUNK_TARGET_BYTES = 1_800 * 1024 * 1024

ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024

CHUNK_PREFIX = "mods_"

CHUNK_SUFFIX = ".json"


# ============================================================
# HTTP session and rate limiting
# ============================================================

SESSION = requests.Session()

SESSION.headers.update({
    "Accept": "application/json",
    "User-Agent": "curseforge-get-mods"
})

_last_request_time = 0.0


def get_api_key() -> str:
    """
    Read CurseForge API key only when an API request is needed.
    """

    api_key = os.environ.get("CF_API_KEY", "").strip()

    if not api_key:
        raise RuntimeError(
            "Missing required environment variable: CF_API_KEY"
        )

    return api_key


def wait_for_rate_limit() -> None:
    """
    Ensure at least REQUEST_INTERVAL seconds between request starts.
    """

    global _last_request_time

    now = time.monotonic()

    elapsed = now - _last_request_time

    remaining = REQUEST_INTERVAL - elapsed

    if remaining > 0:
        time.sleep(remaining)

    _last_request_time = time.monotonic()


def request_json(
    endpoint: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Send a rate-limited CurseForge API request.

    Retries:
    - HTTP 429
    - HTTP 500, 502, 503, 504
    - Connection errors and timeouts

    Other HTTP errors fail immediately.
    """

    url = f"{API_BASE}/{endpoint.lstrip('/')}"

    headers = {
        "x-api-key": get_api_key()
    }

    last_error = None

    for attempt in range(MAX_RETRIES):
        wait_for_rate_limit()

        try:
            response = SESSION.get(
                url,
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            )

            if response.status_code == 200:
                data = response.json()

                if not isinstance(data, dict):
                    raise RuntimeError(
                        "CurseForge API returned invalid JSON structure."
                    )

                return data

            if response.status_code == 429 or (
                response.status_code in (500, 502, 503, 504)
            ):
                retry_after = response.headers.get(
                    "Retry-After"
                )

                if retry_after:
                    try:
                        delay = float(retry_after)
                    except ValueError:
                        delay = BACKOFF_BASE * (2 ** attempt)
                else:
                    delay = BACKOFF_BASE * (2 ** attempt)

                delay = min(
                    max(delay, REQUEST_INTERVAL),
                    BACKOFF_MAX
                )

                last_error = RuntimeError(
                    f"CurseForge HTTP {response.status_code}"
                )

                if attempt + 1 >= MAX_RETRIES:
                    break

                time.sleep(delay)
                continue

            response.raise_for_status()

            raise RuntimeError(
                f"Unexpected HTTP status: {response.status_code}"
            )

        except (
            requests.Timeout,
            requests.ConnectionError
        ) as error:

            last_error = error

            if attempt + 1 >= MAX_RETRIES:
                break

            delay = min(
                BACKOFF_BASE * (2 ** attempt),
                BACKOFF_MAX
            )

            time.sleep(delay)

    raise RuntimeError(
        f"CurseForge API request failed after "
        f"{MAX_RETRIES} attempts: {last_error}"
    )


# ============================================================
# CurseForge pagination
# ============================================================

def fetch_page(
    index: int = 0,
    page_size: int = PAGE_SIZE,
) -> dict[str, Any]:

    if index < 0:
        raise ValueError("index cannot be negative")

    if page_size <= 0:
        raise ValueError("page_size must be positive")

    params = {
        "gameId": GAME_ID,
        "index": index,
        "pageSize": page_size,
    }

    return request_json(
        "mods/search",
        params=params,
    )


def fetch_all_pages() -> list[dict[str, Any]]:
    """
    Fetch all CurseForge Mods for Minecraft.

    The function stops when:
    - API returns no more records.
    - API totalCount is reached.
    """

    all_mods = []

    index = 0

    total_count = None

    while True:

        result = fetch_page(
            index=index,
            page_size=PAGE_SIZE,
        )

        data = result.get("data", [])

        if not isinstance(data, list):
            raise RuntimeError(
                "Invalid CurseForge page data."
            )

        if not data:
            break

        all_mods.extend(data)

        pagination = result.get("pagination")

        if isinstance(pagination, dict):
            reported_total = pagination.get("totalCount")

            if reported_total is not None:
                total_count = int(reported_total)

        index += len(data)

        print(
            f"Fetched {len(all_mods)}"
            + (
                f" / {total_count}"
                if total_count is not None
                else ""
            ),
            flush=True,
        )

        if total_count is not None and index >= total_count:
            break

    return all_mods


# ============================================================
# JSON utilities
# ============================================================

def load_json(path: str | Path) -> Any:

    path = Path(path)

    with path.open(
        "r",
        encoding="utf-8"
    ) as file:

        return json.load(file)


def save_json(
    path: str | Path,
    data: Any,
) -> None:
    """
    Atomically write JSON.
    """

    path = Path(path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary_path = path.with_suffix(
        path.suffix + ".tmp"
    )

    try:
        with temporary_path.open(
            "w",
            encoding="utf-8",
            newline="\n"
        ) as file:

            json.dump(
                data,
                file,
                ensure_ascii=False,
                separators=(",", ":")
            )

            file.flush()
            os.fsync(file.fileno())

        os.replace(
            temporary_path,
            path
        )

    finally:
        if temporary_path.exists():
            temporary_path.unlink()


def write_json_array(
    path: str | Path,
    records: Iterable[dict[str, Any]],
) -> int:
    """
    Write a JSON array without building another full list.
    Returns the number of records.
    """

    path = Path(path)

    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    temporary_path = path.with_suffix(
        path.suffix + ".tmp"
    )

    count = 0

    try:
        with temporary_path.open(
            "w",
            encoding="utf-8"
        ) as file:

            file.write("[")

            first = True

            for record in records:

                if not first:
                    file.write(",")

                json.dump(
                    record,
                    file,
                    ensure_ascii=False,
                    separators=(",", ":")
                )

                first = False
                count += 1

            file.write("]")

            file.flush()
            os.fsync(file.fileno())

        os.replace(
            temporary_path,
            path
        )

    finally:
        if temporary_path.exists():
            temporary_path.unlink()

    return count


def iter_json_records(
    path: str | Path,
):
    """
    Read JSON array records.

    This implementation uses the standard JSON parser,
    so it loads the current file into memory.
    """

    data = load_json(path)

    if not isinstance(data, list):
        raise RuntimeError(
            f"Expected JSON array: {path}"
        )

    yield from data


# ============================================================
# Mod ID utilities
# ============================================================

def deduplicate_mods(
    mods: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:

    unique = {}

    for mod in mods:

        if not isinstance(mod, dict):
            continue

        mod_id = mod.get("id")

        if mod_id is None:
            continue

        unique[str(mod_id)] = mod

    return list(unique.values())


def read_mod_chunks(
    directory: str | Path,
) -> list[dict[str, Any]]:

    directory = Path(directory)

    if not directory.exists():
        return []

    mods = []

    for path in sorted(
        directory.glob(
            f"{CHUNK_PREFIX}*{CHUNK_SUFFIX}"
        )
    ):

        records = load_json(path)

        if not isinstance(records, list):
            raise RuntimeError(
                f"Invalid Mod chunk: {path}"
            )

        mods.extend(records)

    return deduplicate_mods(mods)


# ============================================================
# Hash utilities
# ============================================================

def calculate_sha256(
    path: str | Path,
) -> str:

    digest = hashlib.sha256()

    with Path(path).open("rb") as file:

        while True:

            block = file.read(8 * 1024 * 1024)

            if not block:
                break

            digest.update(block)

    return digest.hexdigest()


def calculate_file_size(
    path: str | Path,
) -> int:

    return Path(path).stat().st_size


# ============================================================
# Chunk writing
# ============================================================

def write_chunks(
    mods: Iterable[dict[str, Any]],
    output_directory: str | Path,
) -> list[dict[str, Any]]:
    """
    Write Mod records into size-limited JSON chunks.

    Each output chunk is smaller than ASSET_MAX_BYTES.
    """

    output_directory = Path(output_directory)

    output_directory.mkdir(
        parents=True,
        exist_ok=True
    )

    for old_file in output_directory.glob(
        f"{CHUNK_PREFIX}*{CHUNK_SUFFIX}"
    ):
        old_file.unlink()

    assets = []

    chunk_number = 1

    chunk_records = []

    chunk_size = 2

    def flush_chunk():

        nonlocal chunk_number
        nonlocal chunk_records
        nonlocal chunk_size

        if not chunk_records:
            return

        filename = (
            f"{CHUNK_PREFIX}"
            f"{chunk_number:05d}"
            f"{CHUNK_SUFFIX}"
        )

        path = output_directory / filename

        count = write_json_array(
            path,
            chunk_records
        )

        size = path.stat().st_size

        if size >= ASSET_MAX_BYTES:
            raise RuntimeError(
                f"Asset exceeds 2 GiB: {filename}"
            )

        assets.append({
            "name": filename,
            "size": size,
            "sha256": calculate_sha256(path),
            "count": count,
        })

        chunk_number += 1

        chunk_records = []
        chunk_size = 2

    for mod in mods:

        encoded = json.dumps(
            mod,
            ensure_ascii=False,
            separators=(",", ":")
        ).encode("utf-8")

        record_size = len(encoded)

        additional_size = record_size

        if chunk_records:
            additional_size += 1

        if (
            chunk_records
            and chunk_size + additional_size
            > CHUNK_TARGET_BYTES
        ):
            flush_chunk()
            additional_size = record_size

        if record_size + 2 >= ASSET_MAX_BYTES:
            raise RuntimeError(
                "A single Mod record exceeds the asset limit."
            )

        chunk_records.append(mod)

        chunk_size += additional_size

    flush_chunk()

    return assets


# ============================================================
# File utilities
# ============================================================

def copy_file(
    source: str | Path,
    destination: str | Path,
) -> None:
    """
    Copy large files without loading them entirely into memory.
    """

    source = Path(source)
    destination = Path(destination)

    destination.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    shutil.copyfile(
        source,
        destination
    )


def clean_directory(
    directory: str | Path,
) -> None:

    directory = Path(directory)

    if directory.exists():
        shutil.rmtree(directory)

    directory.mkdir(
        parents=True,
        exist_ok=True
    )


# ============================================================
# Progress utilities
# ============================================================

def save_progress(
    path: str | Path,
    progress: dict[str, Any],
) -> None:

    save_json(
        path,
        progress
    )


def utc_now() -> str:

    from datetime import datetime, timezone

    return datetime.now(
        timezone.utc
    ).isoformat()


def format_datetime(value: Any) -> str | None:

    if value is None:
        return None

    return str(value)


def atomic_save_state(
    path: str | Path,
    state: dict[str, Any],
) -> None:

    save_json(
        path,
        state
    )


# ============================================================
# Temporary directory utilities
# ============================================================

def create_temp_directory(
    parent: str | Path | None = None,
) -> Path:

    if parent is not None:
        parent = Path(parent)
        parent.mkdir(
            parents=True,
            exist_ok=True
        )

    return Path(
        tempfile.mkdtemp(
            dir=parent
        )
    )
