from pathlib import Path
import json
import sys
import traceback

ROOT_DIR = Path(__file__).resolve().parent

DATA_DIR = ROOT_DIR / "work" / "new_data"
INDEX_DIR = ROOT_DIR / "index"
INDEX_PATH = INDEX_DIR / "mods_index.json"


def load_mods():
    """读取所有 Mod 数据分片。"""

    if not DATA_DIR.exists():
        raise RuntimeError(f"数据目录不存在：{DATA_DIR}")

    files = sorted(DATA_DIR.glob("mods_*.json"))

    if not files:
        raise RuntimeError("没有找到 Mod 数据分片。")

    mods = []

    for file_path in files:
        print(f"读取：{file_path.name}")

        with file_path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, list):
            raise ValueError(
                f"{file_path.name} 的顶层数据不是列表。"
            )

        mods.extend(data)

    return mods


def build_index(mods):
    """建立 Mod ID 到 Mod 信息的索引。"""

    index = {}

    for mod in mods:
        if not isinstance(mod, dict):
            continue

        mod_id = mod.get("id")

        if mod_id is None:
            continue

        index[str(mod_id)] = {
            "id": mod_id,
            "name": mod.get("name"),
            "slug": mod.get("slug"),
            "summary": mod.get("summary"),
            "downloadCount": mod.get("downloadCount"),
            "dateCreated": mod.get("dateCreated"),
            "dateModified": mod.get("dateModified"),
            "dateReleased": mod.get("dateReleased"),
            "authors": mod.get("authors", []),
            "categories": mod.get("categories", []),
            "classId": mod.get("classId"),
            "primaryCategoryId": mod.get("primaryCategoryId"),
            "websiteUrl": mod.get("links", {}).get("websiteUrl"),
        }

    return index


def save_index(index):
    """原子写入索引文件。"""

    INDEX_DIR.mkdir(parents=True, exist_ok=True)

    temporary_path = INDEX_PATH.with_suffix(".json.tmp")

    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(
            index,
            file,
            ensure_ascii=False,
            separators=(",", ":"),
        )

    temporary_path.replace(INDEX_PATH)


def main():
    print("开始建立 Mod 索引……")

    mods = load_mods()

    if not mods:
        raise RuntimeError("Mod 数据为空。")

    index = build_index(mods)

    if not index:
        raise RuntimeError("索引为空，停止后续发布。")

    save_index(index)

    print("索引建立完成。")
    print(f"原始记录数量：{len(mods)}")
    print(f"索引记录数量：{len(index)}")
    print(f"索引位置：{INDEX_PATH}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"索引建立失败：{exc}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)