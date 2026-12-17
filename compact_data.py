import json
import sqlite3
from pathlib import Path
import shutil

from sync_common import JsonArrayChunkWriter, iter_json_records


DATA_DIR = Path("data")
TEMP_DIR = Path("data_compacted")
DB_PATH = Path("mods_compaction.sqlite")


def main():
    if not DATA_DIR.exists():
        raise RuntimeError("data directory is missing.")

    if TEMP_DIR.exists():
        shutil.rmtree(TEMP_DIR)
    TEMP_DIR.mkdir(parents=True)

    if DB_PATH.exists():
        DB_PATH.unlink()

    connection = sqlite3.connect(DB_PATH)
    connection.execute("""
        CREATE TABLE mods (
            id INTEGER PRIMARY KEY,
            payload TEXT NOT NULL,
            modified TEXT
        )
    """)

    source_files = sorted(DATA_DIR.glob("mods-*.json"))
    if not source_files:
        raise RuntimeError("No mod data files were found.")

    imported = 0
    try:
        with connection:
            for source in source_files:
                print(f"Importing {source.name}")
                for mod in iter_json_records(source):
                    mod_id = mod.get("id")
                    if mod_id is None:
                        continue
                    connection.execute(
                        """
                        INSERT INTO mods(id, payload, modified)
                        VALUES (?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                            payload=excluded.payload,
                            modified=excluded.modified
                        WHERE
                            COALESCE(excluded.modified, '') >= COALESCE(mods.modified, '')
                        """,
                        (
                            int(mod_id),
                            json.dumps(mod, ensure_ascii=False, separators=(",", ":")),
                            mod.get("dateModified"),
                        ),
                    )
                    imported += 1

        count = connection.execute("SELECT COUNT(*) FROM mods").fetchone()[0]
        print(f"Imported {imported} records; {count} unique mod IDs.")

        writer = JsonArrayChunkWriter(directory=TEMP_DIR, prefix="mods")
        try:
            cursor = connection.execute("SELECT payload FROM mods ORDER BY id")
            for (payload,) in cursor:
                writer.write(json.loads(payload))
        finally:
            writer.close()

    finally:
        connection.close()

    # Replace the old snapshot only after the new compacted snapshot is complete.
    backup_dir = Path("data_previous")
    if backup_dir.exists():
        shutil.rmtree(backup_dir)
    DATA_DIR.rename(backup_dir)
    TEMP_DIR.rename(DATA_DIR)
    shutil.rmtree(backup_dir)
    DB_PATH.unlink(missing_ok=True)
    print("Data compaction completed.")


if __name__ == "__main__":
    main()
