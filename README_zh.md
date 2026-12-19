# CurseForge Mod 数据同步

自动从 CurseForge API 抓取 Minecraft Mod 元数据，拆分成适合 GitHub Release 发布的 JSON 分片，生成轻量索引，并把版本化数据发布到固定 Release。

本仓库**不下载、不托管、不再分发 Mod JAR 文件**，只保存 API 生成的元数据和 CurseForge 源图片 URL。

## 发布内容

Release 标签固定为 `mods-data`，Release 描述中记录当前 manifest 指针：

```text
CURSEFORGE_DATA_MANIFEST=manifest-v{version}.json
```

| 文件 | 作用 |
|---|---|
| `manifest-v{version}.json` | 数据 schema、来源、游戏 ID、同步模式、水位线、Mod 总数、分片列表、索引校验信息和数据版本 |
| `mods-v{version}-00001.json` | 完整 CurseForge Mod 原始记录，按大小拆分为多个分片 |
| `mods_index-v{version}.json` | 轻量 Mod ID 索引，包含名称、作者、分类、版本、下载量、图片信息，以及各游戏版本最新文件的加载器、大小、哈希与依赖 |

### Manifest 字段

| 字段 | 含义 |
|---|---|
| `schema_version` | 当前支持的 schema：`1` |
| `source` | 数据来源：`CurseForge` |
| `game_id` | CurseForge Minecraft 游戏 ID：`432` |
| `mode` | `seed` 冷启动、`incremental` 增量同步 |
| `seed_limit` | 冷启动拉取的 Mod 记录条数上限 |
| `generated_at` | UTC 生成时间 |
| `incremental_watermark` | 增量分页使用的发布时间水位线 |
| `pending_incremental_watermark` | 发布成功后才会生效的新水位线 |
| `total_mods` | 当前发布快照中的 Mod 记录数量 |
| `assets` | 分片文件名、字节大小、记录数量和 SHA-256 |
| `index` | 索引文件名、字节大小和 SHA-256 |
| `version` | 由 UTC 时间和 GitHub Run ID 生成的发布数据版本 |

### 索引记录格式

每条索引以 CurseForge Mod ID 为键：

```json
{
  "name": "示例 Mod",
  "slug": "example-mod",
  "authors": ["示例作者"],
  "categories": ["Utility"],
  "downloads": 123456,
  "versions": ["1.21.1", "1.20.1"],
  "iconUrl": "https://mediafilez.forgecdn.net/example-thumb.png",
  "logo": {
    "thumbnailUrl": "https://mediafilez.forgecdn.net/example-thumb.png",
    "url": "https://mediafilez.forgecdn.net/example-logo.png",
    "title": "示例 Mod 图标"
  },
  "screenshots": [
    {
      "id": 987654,
      "title": "主界面",
      "thumbnailUrl": "https://mediafilez.forgecdn.net/screenshot-thumb.png",
      "url": "https://mediafilez.forgecdn.net/screenshot.png"
    }
  ],
  "files": [
    {
      "fileId": 5123456,
      "fileName": "example-mod-1.20.1-1.0.0.jar",
      "gameVersion": "1.20.1",
      "modLoader": "forge",
      "size": 1234567,
      "hash": "sha1-hex",
      "hashType": "sha1",
      "deps": [{ "modId": 987654, "type": "required" }]
    }
  ]
}
```

`files` 每个元素对应一个游戏版本的最新正式版（`releaseType == 1`）。`fileId`、`fileName`、`gameVersion`、`modLoader` 来自 `latestFilesIndexes`；`size`、`hash`、`hashType`、`deps` 来自 `latestFiles`，上游记录没有这些字段时对应键省略，不写空值。

下载地址由客户端按 ForgeCDN 规则拼接（索引不存完整 URL）：

```text
https://edge.forgecdn.net/files/{fileId // 1000}/{fileId % 1000}/{fileName}
```

`fileName` 需要做 URL 编码（空格转 `%20`）。`modLoader` 取值：`forge` / `fabric` / `quilt` / `neoforge`；`deps[].type` 取值：`required` / `optional` / `incompatible` / `embedded`。`dateReleased` / `dateModified` 为上游原始发布与更新时间（ISO 字符串），缺失时省略。图片 URL 仍指向 CurseForge 源地址，本系统不下载或镜像图片二进制文件。

## 脚本说明

| 脚本 | 职责 |
|---|---|
| `fetch_full.py` | 冷启动：按发布日期倒序抓取最近 9,000 条 Mod，写入暂存分片 |
| `restore_release.py` | 下载上一次 Release 的 manifest 和 Mod 分片，供增量更新合并 |
| `fetch_incremental.py` | 抓取水位线之后发布的新 Mod，并与旧记录合并 |
| `compact_data.py` | 校验去重、Manifest 总数、游戏 ID 和水位线，写出待发布分片 |
| `build_index.py` | 生成轻量 Mod ID 索引，规范化图标、Logo、截图 URL，并提取各版本最新文件的加载器、大小、哈希与依赖 |
| `publish_release.py` | 版本化文件、校验本地分片/索引校验值、上传附件、核对远端附件大小、更新 Release 指针并清理旧托管附件 |
| `sync_common.py` | 公共 API 节流、重试退避、JSON 工具、分片和 SHA-256 工具 |

## 定时流程

`.github/workflows/fetch.yml` 每小时运行一次，并自动判断同步模式：

1. 如果固定 Release、manifest 指针或 manifest 附件缺失，执行**冷启动**抓取。
2. 否则恢复上一次发布快照，执行**增量**抓取。
3. 压缩并校验暂存数据。
4. 构建索引。
5. 把所有分片、索引和新 manifest 发布到 `mods-data` Release。

所有新附件上传并校验完成后，才会更新 Release 指针；新指针生效后，才删除旧的托管附件。

## 环境变量

| 变量 | 必需 | 说明 |
|---|---:|---|
| `CF_API_KEY` | 是 | CurseForge API Key，只给服务端同步流程使用，不能提交到仓库或分发给客户端。 |
| `GITHUB_TOKEN` | 是 | 读取 Release、上传附件和更新 Release 描述使用的 GitHub Token。 |
| `GITHUB_REPOSITORY` | 是 | `Owner/Repository`，GitHub Actions 中由 `${{ github.repository }}` 提供。 |
| `RELEASE_TAG` | 否 | 固定 Release 标签，默认 `mods-data`。 |
| `GITHUB_RUN_ID` | 否 | 提供时写入发布数据版本。 |

## 限制与完整性

- CurseForge 搜索分页最多只能访问前 10,000 条结果，而 Minecraft 的 Mod 总数远超该窗口，因此冷启动只取最近 9,000 条；更早的历史 Mod 不会补齐，数据集由每小时增量持续扩张。
- 分片目标大小约 1.8 GiB，并且必须低于 GitHub Release 单附件 2 GiB 限制。
- 每个已发布分片和索引都记录本地字节大小和 SHA-256。
- 增量水位线只有在发布成功后才会推进。
- 校验阶段会拒绝重复 Mod ID。
- `dateReleased` 缺失或无效时，增量流程会中止，不会静默推进水位线。

## 合规说明

- CurseForge API Key 是服务端机密，不能写入客户端、源码包、日志或公开 Release 附件。
- 下游使用应遵守 CurseForge API 条款、作者归属、缓存规则和再分发限制。
- 本仓库不托管 Mod JAR 文件；快照只包含元数据和图片源 URL。

## 本地开发

```bash
python -m pip install -r requirements.txt

export CF_API_KEY="你的-curseforge-api-key"
export GITHUB_TOKEN="你的-github-token"
export GITHUB_REPOSITORY="MCmodjiang/curseforge-get-mods"

# 冷启动
python fetch_full.py
python compact_data.py
python build_index.py
python publish_release.py

# 增量更新
python restore_release.py
python fetch_incremental.py
python compact_data.py
python build_index.py
python publish_release.py
```

Python 唯一依赖是 `requests>=2.31.0,<3`。
