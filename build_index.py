
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sync_common import (
    calculate_file_size,
    calculate_sha256,
    iter_json_records,
    load_json,
    save_json,
    utc_now,
)


NEW_DATA_DIR = ROOT_DIR / "work" / "new_data"
INDEX_DIR = ROOT_DIR / "index"
INDEX_FILE = INDEX_DIR / "mods_index.json"
MANIFEST_FILE = NEW_DATA_DIR / "manifest.json"


def get_mod_id(mod):
    mod_id = mod.get("id")

    if mod_id is None:
        raise ValueError("发现缺少 id 字段的 Mod 记录")

    return str(mod_id)


def build_index():
    if not NEW_DATA_DIR.exists():
        raise FileNotFoundError(
            f"找不到新数据目录：{NEW_DATA_DIR}"
        )

    if not MANIFEST_FILE.exists():
        raise FileNotFoundError(
            f"找不到数据清单：{MANIFEST_FILE}"
        )

    manifest = load_json(MANIFEST_FILE)

    if not isinstance(manifest, dict):
        raise ValueError("manifest.json 格式错误")

    manifest_assets = manifest.get("assets")

    if not isinstance(manifest_assets, list) or not manifest_assets:
        raise ValueError("manifest.json 中没有有效的分片列表")

    assets = []
    mod_locations = {}
    total_records = 0

    for asset in manifest_assets:
        asset_name = asset.get("name")

        if not asset_name:
            raise ValueError("manifest 分片缺少 name")

        # 防止 manifest 中的路径指向数据目录之外。
        if Path(asset_name).name != asset_name:
            raise ValueError(f"非法分片文件名：{asset_name}")

        asset_path = NEW_DATA_DIR / asset_name

        if not asset_path.is_file():
            raise FileNotFoundError(
                f"找不到分片文件：{asset_path}"
            )

        actual_size = calculate_file_size(asset_path)
        actual_sha256 = calculate_sha256(asset_path)

        if actual_size >= 2 * 1024 * 1024 * 1024:
            raise ValueError(
                f"分片超过 2 GiB 限制：{asset_name}"
            )

        expected_size = asset.get("size")
        expected_sha256 = asset.get("sha256")

        if expected_size is not None and actual_size != expected_size:
            raise ValueError(
                f"分片大小与 manifest 不一致：{asset_name}"
            )

        if expected_sha256 and actual_sha256 != expected_sha256:
            raise ValueError(
                f"分片 SHA256 与 manifest 不一致：{asset_name}"
            )

        asset_count = 0

        for mod in iter_json_records(asset_path):
            if not isinstance(mod, dict):
                raise ValueError(
                    f"分片中存在非对象记录：{asset_name}"
                )

            mod_id = get_mod_id(mod)

            if mod_id in mod_locations:
                raise ValueError(
                    f"发现重复 Mod ID：{mod_id}"
                )

            mod_locations[mod_id] = asset_name
            asset_count += 1

        expected_count = asset.get("count")

        if expected_count is not None and asset_count != expected_count:
            raise ValueError(
                f"分片记录数量与 manifest 不一致：{asset_name}"
            )

        total_records += asset_count

        assets.append({
            "name": asset_name,
            "size": actual_size,
            "count": asset_count,
            "sha256": actual_sha256,
        })

    expected_total = manifest.get("total_mods")

    if expected_total is not None and total_records != expected_total:
        raise ValueError(
            "索引记录总数与 manifest 中的 total_mods 不一致"
        )

    if len(mod_locations) != total_records:
        raise ValueError("索引中存在重复 Mod ID")

    result = {
        "schema_version": 1,
        "source": "CurseForge API",
        "game_id": manifest.get("game_id"),
        "generated_at": utc_now(),
        "data_generated_at": manifest.get("generated_at"),
        "mode": manifest.get("mode"),
        "total_mods": total_records,
        "total_assets": len(assets),
        "assets": assets,
        "mods": mod_locations,
    }

    INDEX_DIR.mkdir(parents=True, exist_ok=True)
    save_json(INDEX_FILE, result)

    print(f"索引生成成功：{INDEX_FILE}")
    print(f"Mod 总数：{total_records}")
    print(f"数据分片数：{len(assets)}")
    print(f"索引大小：{calculate_file_size(INDEX_FILE)} bytes")
    print(f"索引 SHA256：{calculate_sha256(INDEX_FILE)}")


def main():
    build_index()


if __name__ == "__main__":
    main()
