from pathlib import Path
import hashlib
import json
import sys
import traceback

ROOT_DIR = Path(__file__).resolve().parent

SOURCE_DIR = ROOT_DIR / "work" / "new_data"
INDEX_PATH = ROOT_DIR / "index" / "mods_index.json"

OUTPUT_DIR = ROOT_DIR / "work" / "release"

ASSET_MAX_BYTES = 2 * 1024 * 1024 * 1024


def calculate_sha256(file_path):
    """计算文件 SHA-256。"""

    digest = hashlib.sha256()

    with file_path.open("rb") as file:
        while True:
            chunk = file.read(8 * 1024 * 1024)

            if not chunk:
                break

            digest.update(chunk)

    return digest.hexdigest()


def load_json(path):
    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def verify_source():
    """验证待发布的数据和 manifest。"""

    manifest_path = SOURCE_DIR / "manifest.json"

    if not manifest_path.exists():
        raise RuntimeError("缺少 manifest.json。")

    manifest = load_json(manifest_path)

    assets = manifest.get("assets")

    if not isinstance(assets, list) or not assets:
        raise RuntimeError("manifest 中没有有效的 assets。")

    total_count = 0
    seen_files = set()

    for asset in assets:
        name = asset.get("name")

        if not name or name in seen_files:
            raise RuntimeError("manifest 存在无效或重复的文件名。")

        seen_files.add(name)

        file_path = SOURCE_DIR / name

        if not file_path.is_file():
            raise RuntimeError(f"缺少数据分片：{name}")

        size = file_path.stat().st_size

        if size >= ASSET_MAX_BYTES:
            raise RuntimeError(f"分片超过 2 GiB：{name}")

        if size != asset.get("size"):
            raise RuntimeError(f"分片大小不一致：{name}")

        actual_hash = calculate_sha256(file_path)

        if actual_hash != asset.get("sha256"):
            raise RuntimeError(f"分片 SHA-256 不一致：{name}")

        with file_path.open("r", encoding="utf-8") as file:
            data = json.load(file)

        if not isinstance(data, list):
            raise RuntimeError(f"分片格式错误：{name}")

        if len(data) != asset.get("count"):
            raise RuntimeError(f"分片记录数量不一致：{name}")

        total_count += len(data)

    if total_count != manifest.get("total_mods"):
        raise RuntimeError("总记录数与 manifest 不一致。")

    return manifest


def prepare_output(manifest):
    """创建最终 Release 文件集合。"""

    if OUTPUT_DIR.exists():
        import shutil
        shutil.rmtree(OUTPUT_DIR)

    OUTPUT_DIR.mkdir(parents=True)

    # 复制数据分片
    for asset in manifest["assets"]:
        name = asset["name"]

        source = SOURCE_DIR / name
        destination = OUTPUT_DIR / name

        destination.write_bytes(source.read_bytes())

    # 复制 manifest
    (OUTPUT_DIR / "manifest.json").write_bytes(
        (SOURCE_DIR / "manifest.json").read_bytes()
    )

    # 复制索引
    if not INDEX_PATH.is_file():
        raise RuntimeError("缺少 mods_index.json。")

    index = load_json(INDEX_PATH)

    if not isinstance(index, dict):
        raise RuntimeError("索引格式错误。")

    (OUTPUT_DIR / "mods_index.json").write_bytes(
        INDEX_PATH.read_bytes()
    )


def verify_output(manifest):
    """再次验证最终发布目录。"""

    for asset in manifest["assets"]:
        file_path = OUTPUT_DIR / asset["name"]

        if not file_path.exists():
            raise RuntimeError(
                f"最终发布目录缺少文件：{asset['name']}"
            )

        if file_path.stat().st_size != asset["size"]:
            raise RuntimeError(
                f"最终文件大小错误：{asset['name']}"
            )

        if calculate_sha256(file_path) != asset["sha256"]:
            raise RuntimeError(
                f"最终文件校验失败：{asset['name']}"
            )

    required_files = [
        OUTPUT_DIR / "manifest.json",
        OUTPUT_DIR / "mods_index.json",
    ]

    for file_path in required_files:
        if not file_path.is_file():
            raise RuntimeError(
                f"最终发布目录缺少文件：{file_path.name}"
            )


def main():
    print("开始整理 Release 数据……")

    manifest = verify_source()

    print("源数据验证通过。")

    prepare_output(manifest)

    verify_output(manifest)

    print("Release 数据整理完成。")
    print(f"Mod 总数：{manifest['total_mods']}")
    print(f"数据分片：{manifest['total_assets']}")
    print(f"输出目录：{OUTPUT_DIR}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"数据整理失败：{exc}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)