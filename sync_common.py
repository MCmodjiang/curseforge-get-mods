from __future__ import annotations
import hashlib, json, os, time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
import requests

API_BASE = "https://api.curseforge.com/v1"
GAME_ID = 432
PAGE_SIZE = 50
MAX_SEARCH_RESULTS = 10_000
DEFAULT_SEED_LIMIT = 9000
SORT_FIELD_RELEASED_DATE = 11
SORT_ORDER_DESC = "desc"
REQUEST_INTERVAL = 1.0
TIMEOUT = (15, 90)
MAX_RETRIES = 8
BACKOFF_BASE = 2.0
BACKOFF_MAX = 120.0
CHUNK_TARGET_BYTES = 1800 * 1024 * 1024
ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024
SESSION = requests.Session()
_LAST_REQUEST = 0.0

def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")

def parse_api_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

def require_api_key() -> str:
    key = os.getenv("CF_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Missing CF_API_KEY environment secret.")
    return key

def _request(url: str, params: dict | None = None) -> dict:
    global _LAST_REQUEST
    headers = {"x-api-key": require_api_key(), "Accept": "application/json"}
    for attempt in range(MAX_RETRIES):
        delay = REQUEST_INTERVAL - (time.monotonic() - _LAST_REQUEST)
        if delay > 0:
            time.sleep(delay)
        try:
            response = SESSION.get(url, headers=headers, params=params, timeout=TIMEOUT)
            _LAST_REQUEST = time.monotonic()
            if response.status_code == 429 or response.status_code >= 500:
                retry_after = response.headers.get("Retry-After")
                wait = min(float(retry_after), BACKOFF_MAX) if retry_after and retry_after.isdigit() else min(BACKOFF_BASE * (2 ** attempt), BACKOFF_MAX)
                if attempt + 1 == MAX_RETRIES:
                    response.raise_for_status()
                time.sleep(wait)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or "data" not in payload:
                raise RuntimeError("CurseForge API returned an unexpected payload.")
            return payload
        except (requests.RequestException, ValueError):
            if attempt + 1 == MAX_RETRIES:
                raise
            time.sleep(min(BACKOFF_BASE * (2 ** attempt), BACKOFF_MAX))
    raise RuntimeError("CurseForge API request failed after retries.")

def fetch_page(index: int, sort_field: int | None = None, sort_order: str | None = None) -> tuple[list[dict], int]:
    if index < 0 or index + PAGE_SIZE > MAX_SEARCH_RESULTS:
        raise RuntimeError(f"CurseForge search offset exceeds the {MAX_SEARCH_RESULTS:,}-result window.")
    params = {"gameId": GAME_ID, "classId": 6, "index": index, "pageSize": PAGE_SIZE}
    if sort_field is not None:
        params["sortField"] = sort_field
    if sort_order is not None:
        params["sortOrder"] = sort_order
    payload = _request(f"{API_BASE}/mods/search", params)
    mods = payload.get("data")
    pagination = payload.get("pagination")
    total = pagination.get("totalCount") if isinstance(pagination, dict) else None
    if not isinstance(mods, list) or not isinstance(total, int):
        raise RuntimeError("Invalid CurseForge pagination response.")
    return mods, total

def fetch_all_pages() -> Iterator[dict]:
    index, expected_total = 0, None
    while True:
        page, total = fetch_page(index)
        if expected_total is None:
            expected_total = total
            if expected_total > MAX_SEARCH_RESULTS:
                raise RuntimeError(f"Full search reports {expected_total:,} mods, exceeding the API 10,000-result window. No incomplete dataset will be published.")
        elif total != expected_total:
            raise RuntimeError("CurseForge totalCount changed during full pagination; aborting.")
        for mod in page:
            yield mod
        index += len(page)
        if not page or index >= expected_total:
            break

def iter_recent_mods(limit: int = DEFAULT_SEED_LIMIT) -> Iterator[dict]:
    """按发布日期倒序取最近 N 条记录，用于冷启动。

    CurseForge 的搜索分页最多只能访问前 10,000 条，因此全量抓取在 Minecraft
    这类 20 万量级的目录下必然失败。冷启动先拿一个可用子集，历史数据不再补齐，
    之后由每小时的增量流程持续扩张。
    """
    if limit <= 0 or limit > MAX_SEARCH_RESULTS:
        raise RuntimeError(f"Seed limit must be within 1..{MAX_SEARCH_RESULTS:,}.")
    seen: set = set()
    index = 0
    while index < limit:
        page, _total = fetch_page(index, SORT_FIELD_RELEASED_DATE, SORT_ORDER_DESC)
        if not page:
            break
        for mod in page:
            mid = mod.get("id")
            if mid is None or mid in seen:
                continue
            seen.add(mid)
            yield mod
            if len(seen) >= limit:
                return
        index += len(page)

def iter_released_mods_since(watermark: str) -> Iterator[dict]:
    boundary = parse_api_datetime(watermark)
    if boundary is None:
        raise RuntimeError("Invalid incremental watermark.")
    index, total, reached_old_boundary = 0, None, False
    while index < MAX_SEARCH_RESULTS:
        page, current_total = fetch_page(index, SORT_FIELD_RELEASED_DATE, SORT_ORDER_DESC)
        total = current_total if total is None else total
        for mod in page:
            released = parse_api_datetime(mod.get("dateReleased"))
            if released is None:
                raise RuntimeError(f"Mod {mod.get('id')} has missing/invalid dateReleased; refusing to advance watermark.")
            if released < boundary:
                reached_old_boundary = True
                return
            yield mod
        index += len(page)
        if not page or index >= total:
            break
    if not reached_old_boundary:
        raise RuntimeError("Incremental search did not reach the previous watermark before the 10,000-result boundary.")

def load_json(path: Path):
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)

def save_json(path: Path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")
    tmp.replace(path)

def iter_json_records(path: Path) -> Iterator[dict]:
    # Dataset shards are JSON arrays; load one shard at a time.
    with path.open("r", encoding="utf-8") as f:
        value = json.load(f)
    if not isinstance(value, list):
        raise RuntimeError(f"Expected JSON array in {path}")
    yield from value

def get_mod_id(mod: dict) -> str:
    value = mod.get("id")
    if value is None:
        raise RuntimeError("Mod record is missing id.")
    return str(value)

def write_chunks(records: Iterator[dict], output_dir: Path) -> list[dict]:
    import shutil
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)
    assets, batch, size_estimate, total = [], [], 2, 0
    def flush():
        nonlocal batch, size_estimate, total
        if not batch:
            return
        name = f"mods-{len(assets)+1:05d}.json"
        path = output_dir / name
        with path.open("w", encoding="utf-8") as f:
            json.dump(batch, f, ensure_ascii=False, separators=(",", ":"))
        raw_size = path.stat().st_size
        if raw_size >= ASSET_MAX_BYTES:
            raise RuntimeError(f"Shard exceeds GitHub 2 GiB asset limit: {name}")
        assets.append({"name": name, "size": raw_size, "count": len(batch), "sha256": sha256_file(path)})
        total += len(batch)
        batch, size_estimate = [], 2
    for record in records:
        encoded = json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if batch and size_estimate + len(encoded) + 1 > CHUNK_TARGET_BYTES:
            flush()
        batch.append(record)
        size_estimate += len(encoded) + 1
    flush()
    return assets

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
