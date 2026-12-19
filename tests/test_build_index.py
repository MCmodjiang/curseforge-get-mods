"""离线冒烟测试：build_index 的字段清洗、文件选取与元数据补齐规则。

不访问 CurseForge / GitHub，只验证纯函数行为，供 CI 在 push / PR 时运行。
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import build_index  # noqa: E402


def make_mod():
    return {
        "id": 1,
        "name": "TACZ",
        "slug": "tacz",
        "downloadCount": 123,
        "dateReleased": "2024-01-01T00:00:00Z",
        "dateModified": "2024-02-02T00:00:00Z",
        "authors": [{"name": "x"}],
        "categories": [{"name": "Gun"}, {"name": ""}, {"name": None}],
        "latestFilesIndexes": [
            {"fileId": 100, "gameVersion": "1.20.1", "releaseType": 1, "fileName": "a-1.0.jar", "modLoader": 1},
            {"fileId": 300, "gameVersion": "1.20.1", "releaseType": 1, "fileName": "a-1.2.jar", "modLoader": 1},
            {"fileId": 400, "gameVersion": "1.20.1", "releaseType": 2, "fileName": "beta.jar"},
            {"fileId": 200, "gameVersion": "1.21.1", "releaseType": 1, "fileName": "b-2.0.jar"},
            {"fileId": 201, "gameVersion": "", "releaseType": 1, "fileName": "c.jar"},
        ],
        "latestFiles": [
            {
                "id": 300,
                "fileName": "a-1.2.jar",
                "fileLength": 1234567,
                "hashes": [{"algorithm": 1, "value": "abc123"}],
                "dependencies": [{"modId": 987, "dependencyType": 1}],
            },
        ],
        "logo": {"thumbnailUrl": "https://mediafilez.forgecdn.net/a.png"},
    }


def test_latest_files_picks_release_and_enriches():
    files = build_index.latest_files(make_mod())
    by_version = {f["gameVersion"]: f for f in files}

    assert set(by_version) == {"1.20.1", "1.21.1"}

    latest = by_version["1.20.1"]
    assert latest["fileId"] == 300
    assert latest["modLoader"] == "forge"
    assert latest["size"] == 1234567
    assert latest["hash"] == "abc123"
    assert latest["hashType"] == "sha1"
    assert latest["deps"] == [{"modId": 987, "type": "required"}]

    other = by_version["1.21.1"]
    assert "size" not in other
    assert "hash" not in other
    assert "deps" not in other
    assert other["modLoader"] == ""


def test_record_cleans_empty_values_and_keeps_dates():
    record = build_index.index_record(make_mod())

    assert record["categories"] == ["Gun"]
    assert record["versions"] == ["1.20.1", "1.21.1"]
    assert record["dateReleased"].startswith("2024-01-01")
    assert record["dateModified"].startswith("2024-02-02")
    assert record["iconUrl"].endswith("a.png")


def test_missing_dates_are_omitted():
    mod = make_mod()
    mod.pop("dateReleased")
    mod.pop("dateModified")

    record = build_index.index_record(mod)
    assert "dateReleased" not in record
    assert "dateModified" not in record


def test_bad_entry_follows_main_skip_rule():
    record = build_index.index_record({"id": 3, "name": "", "slug": "y"})
    assert not record.get("name")


if __name__ == "__main__":
    test_latest_files_picks_release_and_enriches()
    test_record_cleans_empty_values_and_keeps_dates()
    test_missing_dates_are_omitted()
    test_bad_entry_follows_main_skip_rule()
    print("index smoke tests: OK")
