
from __future__ import annotations

import hashlib
import json
import os
import random
import shutil
import tempfile
import threading
import time

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Iterable, Iterator

import requests


# ============================================================
# CurseForge API configuration
# ============================================================

API_BASE = "https://api.curseforge.com/v1"

GAME_ID = 432
PAGE_SIZE = 50

REQUEST_INTERVAL = 1.0
REQUEST_TIMEOUT = (15, 90)

MAX_RETRIES = 8
BACKOFF_BASE = 2.0
BACKOFF_MAX = 120.0

# ============================================================
# GitHub Release asset configuration
# ============================================================

CHUNK_TARGET_BYTES = 1800 * 1024 * 1024
ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024

CHUNK_PREFIX = "mods_"
CHUNK_SUFFIX = ".json"

# ============================================================
# HTTP session
# ============================================================

SESSION = requests.Session()

SESSION.headers.update({
    "Accept": "application/json",
    "User-Agent": "curseforge-get-mods",
})

_request_lock = threading.Lock()
_last_success_time = 0.0


# ============================================================
# Time utilities
# ============================================================

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def format_datetime(value: datetime | None = None) -> str:
    value = value or datetime.now(timezone.utc)

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc).isoformat()


# ============================================================
# API key
# ============================================================

def get_api_key() -> str:
    """
    Read the CurseForge key only when an API request is needed.

    The key is never written to files or printed.
    """

    key = os.environ.get("CF_API_KEY", "").strip()

    if not key:
        raise RuntimeError(
            "Missing GitHub Actions secret: CF_API_KEY"
        )

    return key


# ============================================================
# Rate limiting and retry
# ============================================================

def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None

    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        pass

    try:
        retry_time = parsedate_to_datetime(value)

        if retry_time.tzinfo is None:
            retry_time = retry_time.replace(
                tzinfo=timezone.utc
            )

        now = datetime.now(timezone.utc)

        return max(
            0.0,
            (retry_time - now).total_seconds()
        )

    except (TypeError, ValueError, OverflowError):
        return None


def _wait_before_request() -> None:
    """
    Enforce at least REQUEST_INTERVAL between successful
    response completions and the next request start.
    """

    global _last_success_time

    elapsed = time.monotonic() - _last_success_time

    remaining = REQUEST_INTERVAL - elapsed

    if remaining > 0:
        time.sleep(remaining)


def request_json(
    url: str,
    params: dict[str, Any] | None = None,
) -> dict:
    """
    Make a CurseForge API request.

    Retries:
    - HTTP 429
    - HTTP 500, 502, 503, 504
    - Connection errors
    - Timeouts

    Non-retryable HTTP errors fail immediately.
    """

    global _last_success_time

    headers = {
        "x-api-key": get_api_key(),
        "Accept": "application/json",
    }

    retryable_statuses = {
        429,
        500,
        502,
        503,
        504,
    }

    for attempt in range(MAX_RETRIES + 1):

        with _request_lock:
            _wait_before_request()

            try:
                response = SESSION.get(
                    url,
                    params=params,
                    headers=headers,
                    timeout=REQUEST_TIMEOUT,
                )

                if response.status_code in retryable_statuses:
                    retry_after = _parse_retry_after(
                        response.headers.get("Retry-After")
                    )

                    response.raise_for_status()

                response.raise_for_status()

                result = response.json()

                if not isinstance(result, dict):
                    raise ValueError(
                        "CurseForge API returned invalid JSON"
                    )

                _last_success_time = time.monotonic()

                return result

            except requests.exceptions.HTTPError as exc:
                status = (
                    exc.response.status_code
                    if exc.response is not None
                    else None
                )

                if status not in retryable_statuses:
                    raise

                retry_after = _parse_retry_after(
                    exc.response.headers.get("Retry-After")
                    if exc.response is not None
                    else None
                )

                if attempt >= MAX_RETRIES:
                    raise

            except (
                requests.exceptions.Timeout,
                requests.exceptions.ConnectionError,
            ):
                retry_after = None

                if attempt >= MAX_RETRIES:
                    raise

            except requests.exceptions.RequestException:
                raise

        delay = min(
            BACKOFF_BASE * (2 ** attempt),
            BACKOFF_MAX,
        )

        if retry_after is not None:
            delay = max(delay, retry_after)

        # Small random jitter reduces synchronized retries.
        delay += random.uniform(0.0, min(1.0, delay * 0.1))

        time.sleep(delay)

    raise RuntimeError("CurseForge API request failed")


# ============================================================
# CurseForge pagination
# ============================================================

def fetch_page(index: int = 0) -> dict:
    if index < 0:
        raise ValueError("Page index cannot be negative")

    return request_json(
        f"{API_BASE}/mods/search",
        {
            "gameId": GAME_ID,
            "index": index,
            "pageSize": PAGE_SIZE,
        },
    )


def fetch_all_pages() -> Iterator[dict]:
    """
    Fetch all CurseForge Mod records.

    Yields records one at a time to avoid accumulating
    every API page in memory.
    """

    index = 0
    total_count = None

    while True:
        result = fetch_page(index)

        data = result.get("data")

        if not isinstance(data, list):
            raise ValueError(
                "CurseForge API returned an invalid data field"
            )

        pagination = result.get("pagination") or {}

        if not isinstance(pagination, dict):
            raise ValueError(
                "CurseForge API returned invalid pagination"
            )

        current_total = pagination.get("totalCount")

        if current_total is not None:
            try:
                current_total = int(current_total)
            except (TypeError, ValueError):
                raise ValueError(
                    "Invalid CurseForge totalCount"
                )

            if current_total < 0:
                raise ValueError(
                    "Invalid negative totalCount"
                )

            if total_count is None:
                total_count = current_total
            elif current_total != total_count:
                raise RuntimeError(
                    "CurseForge totalCount changed during pagination"
                )

        if not data:
            if total_count is not None and index < total_count:
                raise RuntimeError(
                    "CurseForge returned an empty page before "
                    "the advertised total was reached"
                )
            break

        for mod in data:
            if not isinstance(mod, dict):
                raise ValueError(
                    "CurseForge returned a non-object Mod record"
                )

            if mod.get("id") is None:
                raise ValueError(
                    "CurseForge returned a Mod without an ID"
                )

            yield mod

        index += len(data)

        if total_count is not None:
            if index >= total_count:
                break
        elif len(data) < PAGE_SIZE:
            break


# ============================================================
# JSON utilities
# ============================================================

def load_json(
    path: Path,
    default: Any = None,
) -> Any:

    if not path.exists():
        return default

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_json(
    path: Path,
    data: Any,
) -> None:

    path.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    temp_path = path.with_name(
        path.name + ".tmp"
    )

    try:
        with temp_path.open(
            "w",
            encoding="utf-8",
            newline="\n",
        ) as file:

            json.dump(
                data,
                file,
                ensure_ascii=False,
                separators=(",", ":"),
            )

            file.flush()
            os.fsync(file.fileno())

        os.replace(temp_path, path)

    finally:
        if temp_path.exists():
            temp_path.unlink()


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


# ============================================================
# JSON array streaming reader
# ============================================================

def iter_json_records(
    path: Path,
    buffer_size: int = 1024 * 1024,
) -> Iterator[dict]:
    """
    Read a JSON array incrementally.

    This avoids loading an entire large data asset into memory.
    """

    decoder = json.JSONDecoder()

    with path.open("r", encoding="utf-8") as file:

        buffer = ""
        position = 0
        eof = False

        def fill_buffer() -> bool:
            nonlocal buffer, position, eof

            if eof:
                return False

            if position:
                buffer = buffer[position:]
                position = 0

            chunk = file.read(buffer_size)

            if not chunk:
                eof = True
                return False

            buffer += chunk
            return True

        def skip_whitespace() -> None:
            nonlocal position

            while True:
                while (
                    position < len(buffer)
                    and buffer[position].isspace()
                ):
                    position += 1

                if position < len(buffer) or eof:
                    return

                fill_buffer()

        skip_whitespace()

        if position >= len(buffer) or buffer[position] != "[":
            raise ValueError(
                f"Expected JSON array: {path}"
            )

        position += 1
        first_item = True

        while True:
            skip_whitespace()

            if position >= len(buffer):
                raise ValueError(
                    f"Unexpected end of JSON array: {path}"
                )

            if buffer[position] == "]":
                position += 1
                break

            if not first_item:
                if buffer[position] != ",":
                    raise ValueError(
                        f"Expected comma in JSON array: {path}"
                    )

                position += 1
                skip_whitespace()

                if (
                    position < len(buffer)
                    and buffer[position] == "]"
                ):
                    raise ValueError(
                        f"Trailing comma in JSON array: {path}"
                    )

            while True:
                try:
                    value, end = decoder.raw_decode(
                        buffer,
                        position,
                    )

                    position = end
                    break

                except json.JSONDecodeError:
                    if not fill_buffer():
                        raise ValueError(
                            f"Invalid or incomplete JSON: {path}"
                        )

            if not isinstance(value, dict):
                raise ValueError(
                    f"Non-object record in {path}"
                )

            yield value

            first_item = False

        skip_whitespace()

        if position < len(buffer):
            if buffer[position:].strip():
                raise ValueError(
                    f"Unexpected data after JSON array: {path}"
                )

        while fill_buffer():
            if buffer.strip():
                raise ValueError(
                    f"Unexpected trailing data: {path}"
                )


# ============================================================
# Mod data utilities
# ============================================================

def get_mod_id(mod: dict) -> str:
    mod_id = mod.get("id")

    if mod_id is None:
        raise ValueError("Mod record is missing id")

    return str(mod_id)


def deduplicate_mods(
    mods: Iterable[dict],
) -> list[dict]:

    result = {}

    for mod in mods:
        mod_id = get_mod_id(mod)
        result[mod_id] = mod

    return list(result.values())


def read_mod_chunks(
    directory: Path,
) -> list[dict]:

    if not directory.exists():
        return []

    result = {}
    files = sorted(
        directory.glob("mods_*.json")
    )

    for path in files:
        for mod in iter_json_records(path):
            mod_id = get_mod_id(mod)

            if mod_id in result:
                raise ValueError(
                    f"Duplicate Mod ID in old data: {mod_id}"
                )

            result[mod_id] = mod

    return list(result.values())


# ============================================================
# File integrity
# ============================================================

def calculate_file_size(path: Path) -> int:
    return path.stat().st_size


def calculate_sha256(
    path: Path,
    buffer_size: int = 8 * 1024 * 1024,
) -> str:

    digest = hashlib.sha256()

    with path.open("rb") as file:
        while True:
            chunk = file.read(buffer_size)

            if not chunk:
                break

            digest.update(chunk)

    return digest.hexdigest()


def verify_file(
    path: Path,
    expected_size: int | None = None,
    expected_sha256: str | None = None,
) -> dict:

    if not path.is_file():
        raise FileNotFoundError(path)

    actual_size = calculate_file_size(path)
    actual_sha256 = calculate_sha256(path)

    if expected_size is not None:
        if actual_size != expected_size:
            raise ValueError(
                f"File size mismatch: {path.name}"
            )

    if expected_sha256 is not None:
        if actual_sha256 != expected_sha256:
            raise ValueError(
                f"SHA256 mismatch: {path.name}"
            )

    return {
        "name": path.name,
        "size": actual_size,
        "sha256": actual_sha256,
    }


# ============================================================
# Streaming chunk writer
# ============================================================

def write_chunks(
    mods: Iterable[dict],
    output_dir: Path,
    target_bytes: int = CHUNK_TARGET_BYTES,
) -> list[dict]:
    """
    Write Mod records into JSON array assets.

    Records are streamed, rather than accumulated into one
    giant in-memory list.
    """

    if target_bytes <= 0:
        raise ValueError("Invalid chunk target size")

    if target_bytes >= ASSET_MAX_BYTES:
        raise ValueError(
            "Chunk target must be smaller than asset limit"
        )

    output_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    for old_file in output_dir.glob("mods_*.json"):
        old_file.unlink()

    assets = []
    current_file = None
    current_path = None
    current_size = 0
    current_count = 0
    current_hash = None
    chunk_number = 0

    def close_chunk():
        nonlocal current_file
        nonlocal current_path
        nonlocal current_size
        nonlocal current_count
        nonlocal current_hash

        if current_file is None:
            return

        current_file.write(b"]")
        current_file.flush()
        os.fsync(current_file.fileno())
        current_file.close()

        actual_size = current_path.stat().st_size
        actual_hash = calculate_sha256(current_path)

        if actual_size >= ASSET_MAX_BYTES:
            raise ValueError(
                f"Asset exceeds GitHub limit: {current_path.name}"
            )

        assets.append({
            "name": current_path.name,
            "size": actual_size,
            "count": current_count,
            "sha256": actual_hash,
        })

        current_file = None
        current_path = None
        current_size = 0
        current_count = 0
        current_hash = None

    def open_chunk():
        nonlocal current_file
        nonlocal current_path
        nonlocal current_size
        nonlocal current_count
        nonlocal current_hash
        nonlocal chunk_number

        chunk_number += 1

        filename = (
            f"{CHUNK_PREFIX}{chunk_number:05d}"
            f"{CHUNK_SUFFIX}"
        )

        current_path = output_dir / filename
        current_file = current_path.open("wb")

        current_file.write(b"[")
        current_size = 1
        current_count = 0
        current_hash = hashlib.sha256()

    for mod in mods:
        if not isinstance(mod, dict):
            raise ValueError(
                "Mod record must be a JSON object"
            )

        get_mod_id(mod)

        encoded = canonical_json_bytes(mod)

        added_size = len(encoded)

        if current_count:
            added_size += 1

        if current_file is None:
            open_chunk()

        if (
            current_count
            and current_size + added_size + 1 > target_bytes
        ):
            close_chunk()
            open_chunk()
            added_size = len(encoded)

        if current_size + added_size + 1 > target_bytes:
            raise ValueError(
                f"Single Mod exceeds chunk target: {mod.get('id')}"
            )

        if current_count:
            current_file.write(b",")

        current_file.write(encoded)

        current_size += added_size
        current_count += 1

    close_chunk()

    return assets


# ============================================================
# Directory and copy utilities
# ============================================================

def clean_directory(directory: Path) -> None:
    if directory.exists():
        shutil.rmtree(directory)

    directory.mkdir(
        parents=True,
        exist_ok=True,
    )


def copy_file(
    source: Path,
    destination: Path,
) -> None:

    destination.parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    shutil.copyfile(
        source,
        destination,
    )


def create_temp_directory(
    parent: Path,
    prefix: str = "staging-",
) -> Path:

    parent.mkdir(
        parents=True,
        exist_ok=True,
    )

    return Path(
        tempfile.mkdtemp(
            prefix=prefix,
            dir=parent,
        )
    )


# ============================================================
# Runtime state
# ============================================================

def save_progress(
    path: Path,
    status: str,
    **details: Any,
) -> None:

    payload = {
        "status": status,
        "updated_at": utc_now(),
        **details,
    }

    save_json(path, payload)


def atomic_save_state(
    path: Path,
    data: dict,
) -> None:

    save_json(path, data)
