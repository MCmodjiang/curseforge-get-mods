import os
import json
import time
import requests
from datetime import datetime

API_KEY = os.getenv("CF_API_KEY")
GAME_ID = 432
PAGE_SIZE = 50
MAX_FILE_SIZE = 2 * 1024 * 1024 * 1024

DATA_DIR = "data"
STATE_FILE = "state/progress.json"

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs("state", exist_ok=True)


def load_state():
    if not os.path.exists(STATE_FILE):
        return {"last_update": "1970-01-01T00:00:00Z", "file_index": 1}
    with open(STATE_FILE, "r", encoding="utf8") as f:
        return json.load(f)


def save_state(state):
    with open(STATE_FILE, "w", encoding="utf8") as f:
        json.dump(state, f)


def get_current_file(file_index):
    filename = f"mods-{file_index:03d}.json"
    path = os.path.join(DATA_DIR, filename)

    if not os.path.exists(path):
        with open(path, "w", encoding="utf8") as f:
            f.write("[\n")
        return path

    if os.path.getsize(path) >= MAX_FILE_SIZE:
        file_index += 1
        new_filename = f"mods-{file_index:03d}.json"
        new_path = os.path.join(DATA_DIR, new_filename)
        with open(new_path, "w", encoding="utf8") as f:
            f.write("[\n")
        return new_path

    return path


def append_to_json(path, obj):
    with open(path, "a", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.write(",\n")


def fetch_page(index):
    url = f"https://api.curseforge.com/v1/mods/search?gameId={GAME_ID}&index={index}&pageSize={PAGE_SIZE}"
    headers = {"x-api-key": API_KEY}

    r = requests.get(url, headers=headers)

    if r.status_code in (429, 403):
        print("⚠ 限速触发，等待 60 分钟…")
        time.sleep(3600)
        return fetch_page(index)

    r.raise_for_status()
    return r.json()["data"]


def main():
    state = load_state()
    last_update = datetime.fromisoformat(state["last_update"].replace("Z", "+00:00"))

    index = 0
    new_last_update = last_update

    while True:
        print(f"增量抓取 index={index}")
        data = fetch_page(index)

        if not data:
            break

        updated_mods = [
            m for m in data
            if datetime.fromisoformat(m["dateModified"].replace("Z", "+00:00")) > last_update
        ]

        if not updated_mods:
            break

        path = get_current_file(state["file_index"])

        for mod in updated_mods:
            append_to_json(path, mod)
            mod_time = datetime.fromisoformat(mod["dateModified"].replace("Z", "+00:00"))
            if mod_time > new_last_update:
                new_last_update = mod_time

        index += PAGE_SIZE
        time.sleep(1)

    state["last_update"] = new_last_update.isoformat() + "Z"
    save_state(state)

    print("增量更新完成！")


if __name__ == "__main__":
    main()
