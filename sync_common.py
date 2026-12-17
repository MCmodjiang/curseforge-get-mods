
from __future__ import annotations

import hashlib
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import requests


API_BASE = "https://api.curseforge.com/v1"
GAME_ID = 432
PAGE_SIZE = 50

# 每次请求之间至少间隔 1 秒。
REQUEST_INTERVAL = 1.0

# GitHub Release 单个资产目标大小：1.8 GiB。
CHUNK_TARGET_BYTES = 1_800 * 1024 * 1024
ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024

# CurseForge Search API 的最大可访问偏移范围。
MAX_SEARCH_RESULTS = 10_000

# ReleasedDate = 11。
SORT_FIELD_RELEASED_DATE = 11
SORT_ORDER_DESC = "desc"

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
MAX_RETRIES = 8
REQUEST_TIMEOUT = (30, 120)

SESSION = requests.Session()
SESSION.headers.update({
    "Accept": "application/json",
})

_last_request_time = 0.0


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(value: datetime | None = None) -> str:
    value = value or utc_now()
    return value.astimezone(timezone.utc).isoformat(
        timespec="seconds"
    ).replace("+00:00", "Z")


def parse_api_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None

    try:
        parsed = datetime.fromisoformat(
            value.replace("Z", "+00:00")
        )

        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)

        return parsed.astimezone(timezone.utc)

    except (ValueError, TypeError):
        return None


def get_api_key() -> str:
    key = os.getenv("CF_API_KEY", "").strip()

    if not key:
        raise RuntimeError(
            "缺少 CF_API_KEY 环境变量，无法访问 CurseForge API。"
        )

    return key


def _wait_for_request_interval() -> None:
    global _last_request_time

    elapsed = time.monotonic() - _last_request_time

    if elapsed < REQUEST_INTERVAL:
        time.sleep(REQUEST_INTERVAL - elapsed)


def _retry_delay(response, attempt: int) -> float:
    retry_after = response.headers.get("Retry-After")

    if retry_after:
        try:
            return max(1.0, float(retry_after))
        except ValueError:
            pass

    return min(60.0, 2.0 ** attempt)


def request_json(
    url: str,
    params: dict[str, Any] | None = None,
) -> dict:
    global _last_request_time

    headers = {
        "x-api-key": get_api_key(),
        "Accept": "application/json",
    }

    for attempt in range(MAX_RETRIES + 1):
        _wait_for_request_interval()

        try:
            response = SESSION.get(
                url,
                params=params,
                headers=headers,
                timeout=REQUEST_TIMEOUT,
            )

            _last_request_time = time.monotonic()

            if response.status_code in RETRYABLE_STATUS_CODES:
                if attempt >= MAX_RETRIES:
                    response.raise_for_status()

                delay = _retry_delay(response, attempt)
                print(
                    f"API 返回 HTTP {response.status_code}，"
                    f"{delay:.1f} 秒后重试。"
                )
                time.sleep(delay)
                continue

            response.raise_for_status()

            result = response.json()

            if not isinstance(result, dict):
                raise ValueError(
                    "CurseForge API 返回了无效 JSON 结构。"
                )

            return result

        except (
            requests.Timeout,
            requests.ConnectionError,
        ) as exc:
            _last_request_time = time.monotonic()

            if attempt >= MAX_RETRIES:
                raise RuntimeError(
                    "CurseForge API 请求多次失败。"
                ) from exc

            delay = min(60.0, 2.0 ** attempt)

            print(
                f"网络请求失败，{delay:.1f} 秒后重试：{exc}"
            )
            time.sleep(delay)

    raise RuntimeError("API 请求意外结束。")


def fetch_page(
    index: int = 0,
    sort_field: int | None = None,
    sort_order: str | None = None,
) -> dict:
    if index < 0:
        raise ValueError("index 不能小于 0。")

    if index + PAGE_SIZE > MAX_SEARCH_RESULTS:
        raise RuntimeError(
            "搜索偏移超过 CurseForge API 的 10,000 条上限。"
        )

    params: dict[str, Any] = {
        "gameId": GAME_ID,
        "index": index,
        "pageSize": PAGE_SIZE,
    }

    if sort_field is not None:
        params["sortField"] = sort_field

    if sort_order is not None:
        if sort_order not in ("asc", "desc"):
            raise ValueError("sort_order 必须是 asc 或 desc。")

        params["sortOrder"] = sort_order

    return request_json(
        f"{API_BASE}/mods/search",
        params,
    )


def iter_search_mods(
    sort_field: int | None = None,
    sort_order: str | None = None,
) -> Iterator[dict]:
    index = 0
    reported_total = None

    while True:
        result = fetch_page(
            index=index,
            sort_field=sort_field,
            sort_order=sort_order,
        )

        data = result.get("data", [])

        if not isinstance(data, list):
            raise ValueError("API data 字段不是列表。")

        pagination = result.get("pagination") or {}

        total = pagination.get("totalCount")

        if total is not None:
            reported_total = int(total)

            if reported_total > MAX_SEARCH_RESULTS:
                raise RuntimeError(
                    "当前搜索条件的结果超过 10,000 条。"
                    "单次 Search Mods 分页无法完整访问全部结果，"
                    "必须先设计分类分区抓取，不能静默截断。"
                )

        if not data:
            break

        for mod in data:
            if isinstance(mod, dict) and mod.get("id") is not None:
                yield mod

        index += len(data)

        if reported_total is not None and index >= reported_total:
            break

        if len(data) < PAGE_SIZE:
            break

        if index >= MAX_SEARCH_RESULTS:
            raise RuntimeError(
                "达到 API 搜索偏移上限，但仍有未读取结果。"
            )


def fetch_all_pages() -> Iterator[dict]:
    return iter_search_mods()


def iter_released_mods_desc() -> Iterator[dict]:
    return iter_search_mods(
        sort_field=SORT_FIELD_RELEASED_DATE,
        sort_order=SORT_ORDER_DESC,
    )


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)

    temporary = path.with_suffix(path.suffix + ".tmp")

    with temporary.open("w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    temporary.replace(path)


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


def get_mod_id(mod: dict) -> str:
    mod_id = mod.get("id")

    if mod_id is None:
        raise ValueError("Mod 缺少 id 字段。")

    return str(mod_id)


def deduplicate_mods(mods: list[dict]) -> list[dict]:
    result: dict[str, dict] = {}

    for mod in mods:
        if not isinstance(mod, dict) or mod.get("id") is None:
            continue

        result[get_mod_id(mod)] = mod

    return list(result.values())


def load_all_mods(directory: Path) -> list[dict]:
    mods: list[dict] = []

    if not directory.exists():
        return mods

    for path in sorted(directory.glob("mods_*.json")):
        data = load_json(path)

        if not isinstance(data, list):
            raise ValueError(
                f"数据分片不是 JSON 数组：{path.name}"
            )

        for item in data:
            if isinstance(item, dict):
                mods.append(item)

    return deduplicate_mods(mods)


def write_mod_chunks(
    mods: list[dict],
    output_dir: Path,
) -> list[dict]:
    output_dir.mkdir(parents=True, exist_ok=True)

    for old_file in output_dir.glob("mods_*.json"):
        old_file.unlink()

    chunks: list[list[bytes]] = []
    current: list[bytes] = []
    current_size = 2

    for mod in mods:
        encoded = canonical_json_bytes(mod)
        added_size = len(encoded) + (1 if current else 0)

        if current and current_size + added_size > CHUNK_TARGET_BYTES:
            chunks.append(current)
            current = []
            current_size = 2
            added_size = len(encoded)

        if current_size + added_size > CHUNK_TARGET_BYTES:
            raise RuntimeError(
                f"单条 Mod 记录超过分片目标大小：{mod.get('id')}"
            )

        current.append(encoded)
        current_size += added_size

    if current:
        chunks.append(current)

    manifest_assets = []

    for number, records in enumerate(chunks, start=1):
        filename = f"mods_{number:05d}.json"
        payload = b"[" + b",".join(records) + b"]"

        if len(payload) >= ASSET_MAX_BYTES:
            raise RuntimeError(
                f"数据分片超过 GitHub 限制：{filename}"
            )

        path = output_dir / filename
        path.write_bytes(payload)

        manifest_assets.append({
            "name": filename,
            "size": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
            "count": len(records),
        })

    return manifest_assets
