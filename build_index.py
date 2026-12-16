import os
import json

DATA_DIR = "data"
INDEX_DIR = "index"
os.makedirs(INDEX_DIR, exist_ok=True)

index = {}

for file in os.listdir(DATA_DIR):
    if not file.endswith(".json"):
        continue

    path = os.path.join(DATA_DIR, file)
    with open(path, "r", encoding="utf8") as f:
        for line in f:
            if line.strip() in ["[", "]"]:
                continue
            try:
                mod = json.loads(line.rstrip(",\n"))
            except:
                continue

            modId = mod["id"]
            index[modId] = {
                "name": mod["name"],
                "slug": mod["slug"],
                "authors": [a["name"] for a in mod["authors"]],
                "categories": [c["name"] for c in mod["categories"]],
                "downloads": mod["downloadCount"],
                "versions": [v["gameVersion"] for v in mod["latestFilesIndexes"]]
            }

with open(os.path.join(INDEX_DIR, "mods_index.json"), "w", encoding="utf8") as f:
    json.dump(index, f, ensure_ascii=False)

print("索引生成完成！")
