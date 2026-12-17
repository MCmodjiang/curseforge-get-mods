import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

# Keep the existing CurseForge API interface unchanged.
API_URL = "https://api.curseforge.com/v1/mods/search"
GAME_ID = 432
PAGE_SIZE = 50
MAX_FILE_SIZE = int(1.8 * 1024 * 1024 * 1024)
REQUEST_TIMEOUT = 45
MAX_RETRIES = 8


def require_api_key():
    key = os.getenv("CF_API_KEY")
    if not key:
        raise RuntimeError("CF_API_KEY is missing.")
    return key


def parse_datetime(value):
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def format_datetime(value):
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def fetch_page(index):
    api_key = require_api_key()
    # URL, query parameters, and x-api-key header are unchanged from the original scripts.
    url = f"{API_URL}?gameId={GAME_ID}&index={index}&pageSize={PAGE_SIZE}"
    headers = {"x-api-key": api_key}

    for attempt in range(MAX_RETRIES):
        response = requests.get(url, headers=headers, timeout=REQUEST_TIMEOUT)

        if response.status_code == 429 or response.status_code >= 500:
            retry_after = response.headers.get("Retry-After")
            try:
                delay = min(int(retry_after), 900) if retry_after else min(2 ** attempt, 300)
            except ValueError:
                delay = min(2 ** attempt, 300)
            if attempt == MAX_RETRIES - 1:
                response.raise_for_status()
            print(f"Temporary API response {response.status_code}; retrying in {delay}s.")
            time.sleep(delay)
            continue

        # 401/403 are authentication/authorization failures, not rate limits.
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise RuntimeError("Unexpected CurseForge API response: missing data array.")
        return payload["data"]

    raise RuntimeError("CurseForge API request retries exhausted.")


def atomic_save_state(state, state_file="state/progress.json"):
    path = Path(state_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    temp.replace(path)


def load_state(state_file="state/progress.json"):
    path = Path(state_file)
    if not path.exists():
        return {"last_update": "1970-01-01T00:00:00Z"}
    with path.open("r", encoding="utf-8") as handle:
        state = json.load(handle)
    if "last_update" not in state:
        state["last_update"] = "1970-01-01T00:00:00Z"
    return state


class JsonArrayChunkWriter:
    """Write valid JSON array assets, splitting before the GitHub asset-size limit."""

    def __init__(self, directory="data", prefix="mods", max_size=MAX_FILE_SIZE):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.prefix = prefix
        self.max_size = max_size
        self.index = 1
        self.handle = None
        self.current_size = 0
        self.count = 0

    def _open_next(self):
        if self.handle:
            self.handle.write("\n]\n")
            self.handle.close()
        path = self.directory / f"{self.prefix}-{self.index:03d}.json"
        self.index += 1
        self.handle = path.open("w", encoding="utf-8")
        self.handle.write("[\n")
        self.current_size = 2
        self.count = 0

    def write(self, obj):
        encoded = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
        byte_size = len(encoded.encode("utf-8")) + 2
        if self.handle is None:
            self._open_next()
        if self.count and self.current_size + byte_size > self.max_size:
            self._open_next()
        if self.count:
            self.handle.write(",\n")
            self.current_size += 2
        self.handle.write(encoded)
        self.current_size += len(encoded.encode("utf-8"))
        self.count += 1

    def close(self):
        if self.handle:
            self.handle.write("\n]\n")
            self.handle.close()
            self.handle = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.handle:
            if exc_type is None:
                self.close()
            else:
                self.handle.close()
        return False


def iter_json_records(path, chunk_size=1024 * 1024):
    """
    Stream JSON arrays without loading a potentially multi-GB asset into memory.
    Also tolerates the previous project's legacy '[ / object, / object,' format.
    """
    decoder = json.JSONDecoder()
    with open(path, "r", encoding="utf-8") as handle:
        buffer = ""
        position = 0
        eof = False

        def fill():
            nonlocal buffer, eof
            chunk = handle.read(chunk_size)
            if chunk:
                buffer += chunk
            else:
                eof = True

        fill()
        while position < len(buffer) and buffer[position].isspace():
            position += 1

        is_array = position < len(buffer) and buffer[position] == "["
        if is_array:
            position += 1
            while True:
                while True:
                    while position < len(buffer) and (
                        buffer[position].isspace() or buffer[position] == ","
                    ):
                        position += 1
                    if position < len(buffer) or eof:
                        break
                    buffer = buffer[position:]
                    position = 0
                    fill()

                if position >= len(buffer):
                    return
                if buffer[position] == "]":
                    return

                try:
                    record, end = decoder.raw_decode(buffer, position)
                    position = end
                    if isinstance(record, dict):
                        yield record
                except json.JSONDecodeError:
                    if eof:
                        # Legacy files may have no closing ']'; accept complete records only.
                        remainder = buffer[position:].strip().rstrip(",")
                        if remainder:
                            try:
                                record = json.loads(remainder)
                                if isinstance(record, dict):
                                    yield record
                            except json.JSONDecodeError as error:
                                raise ValueError(f"Invalid JSON record in {path}: {error}") from error
                        return
                    buffer = buffer[position:]
                    position = 0
                    fill()
        else:
            # Legacy newline-delimited records.
            pending = buffer
            while True:
                if "\n" in pending:
                    line, pending = pending.split("\n", 1)
                    line = line.strip().rstrip(",")
                    if line and line not in ("[", "]"):
                        try:
                            record = json.loads(line)
                            if isinstance(record, dict):
                                yield record
                        except json.JSONDecodeError:
                            pass
                elif eof:
                    line = pending.strip().rstrip(",")
                    if line and line not in ("[", "]"):
                        record = json.loads(line)
                        if isinstance(record, dict):
                            yield record
                    return
                else:
                    fill()
                    pending += buffer
                    buffer = ""
