🌐 Language / 语言切换
English | 中文

CurseForge Mod Data Sync
A fully automated system for fetching, updating, indexing, and publishing CurseForge mod metadata to a GitHub Release.
It supports full dataset generation, incremental updates, data chunking, index building, and versioned publishing with strong integrity guarantees.

This project is designed for building large‑scale mod databases, mirrors, search engines, or analytics pipelines.

Features
✔ Full data fetch
Retrieves up to 10,000 mods from the CurseForge API (API limit)

Handles pagination, rate limits, retries, and server errors

Produces a complete dataset with manifest and index

✔ Incremental updates
Fetches only newly released mods since the last published watermark

Merges new mods with previously published data

Ensures continuity: incremental sync aborts if the previous watermark cannot be reached

✔ Robust API handling
Automatic throttling

Exponential backoff for 429/5xx responses

Strict validation of API payloads

UTC timestamp normalization

✔ Data chunking
Splits large datasets into multiple JSON shards

Target shard size: ~1.8 GiB

Hard limit: 2 GiB (GitHub Release asset limit)

Each shard includes name, size, mod count, SHA‑256 checksum

✔ Index generation
Builds a compact mods_index.json for fast lookup

Useful for search engines or downstream applications

✔ GitHub Release publishing
Uploads all shards, index, and manifest

Verifies remote asset sizes and checksums

Maintains a manifest pointer in the Release body

Cleans up old versioned assets

Supports draft reuse if a previous publish failed

✔ Automated hourly sync
Powered by GitHub Actions:

Detects full or incremental mode

Restores previous release data

Runs fetch → compact → index → publish

Concurrency control prevents duplicate runs

Repository Structure
Code

Copy
.
├── fetch_full.py
├── fetch_incremental.py
├── restore_release.py
├── compact_data.py
├── build_index.py
├── publish_release.py
├── sync_common.py
├── data/
├── work/new_data/
├── work/release/
└── .github/workflows/sync.yml
Environment Variables
Required
Variable	
Description

CF_API_KEY	
CurseForge API key

GITHUB_TOKEN	
GitHub API token

GITHUB_REPOSITORY	
Owner/repo name

Optional
Variable	
Description

RELEASE_TAG	
Release tag (default: mods-data)

GITHUB_RUN_ID	
Version stamping

Sync Modes
Full Sync
Triggered when:

No release exists

Release is invalid

Steps:

Fetch all mods

Chunk dataset

Build manifest

Build index

Publish release

Incremental Sync
Triggered when:

Release exists

Manifest pointer exists

Manifest asset exists

Steps:

Restore previous release data

Fetch newly released mods

Merge with existing dataset

Chunk dataset

Build new manifest

Build index

Publish release

GitHub Actions Workflow
Runs every hour:

Yaml

Copy
schedule:
  - cron: "0 * * * *"
Workflow:

Detect sync mode

Fetch

Compact

Index

Publish

Manifest Example
Json

Copy
{
  "schema_version": 1,
  "source": "CurseForge",
  "game_id": 432,
  "mode": "incremental",
  "generated_at": "2024-01-01T00:00:00Z",
  "incremental_watermark": "2023-12-31T23:00:00Z",
  "pending_incremental_watermark": "2024-01-01T00:00:00Z",
  "total_mods": 98765,
  "assets": [
    {
      "name": "mods-v20240101T000000Z-00001.json",
      "size": 1789234123,
      "count": 5000,
      "sha256": "..."
    }
  ],
  "index": {
    "name": "mods_index-v20240101T000000Z.json",
    "size": 1234567,
    "sha256": "..."
  },
  "version": "20240101T000000Z-123456"
}
Use Cases
Mod search engines

Metadata mirrors

Analytics pipelines

Offline mod databases

Modpack automation tools

Research datasets

中文说明
CurseForge 模组数据同步系统
一个用于自动抓取、更新、索引并发布 CurseForge 模组元数据 的完整自动化系统。
支持 全量同步、增量同步、数据分片、索引构建 和 版本化发布，并具备强大的数据完整性保障。

适用于构建大型模组数据库、镜像站、搜索引擎或分析平台。

功能特性
✔ 全量抓取
获取最多 10,000 个模组

自动处理分页、限流、重试

生成完整数据集与索引

✔ 增量更新
根据上次发布的时间戳抓取新模组

与旧数据合并

若无法找到旧 watermark，则增量同步中止

✔ 稳健 API 处理
自动节流

指数退避重试

严格验证数据结构

使用 UTC 时间戳

✔ 数据分片
将数据拆分为多个 JSON 分片

目标大小约 1.8 GiB

最大限制 2 GiB

每个分片包含名称、大小、数量、SHA‑256

✔ 索引构建
生成 mods_index.json

用于快速查找模组信息

✔ GitHub Release 发布
上传所有分片、索引、manifest

校验远端文件大小与 SHA‑256

在 Release body 中维护 manifest 指针

自动清理旧版本文件

✔ 每小时自动同步
自动判断全量/增量模式

恢复旧数据

执行抓取 → 压缩 → 索引 → 发布

仓库结构
Code

Copy
.
├── fetch_full.py
├── fetch_incremental.py
├── restore_release.py
├── compact_data.py
├── build_index.py
├── publish_release.py
├── sync_common.py
├── data/
├── work/new_data/
├── work/release/
└── .github/workflows/sync.yml
环境变量
必需
变量	
说明

CF_API_KEY	
CurseForge API 密钥

GITHUB_TOKEN	
GitHub API Token

GITHUB_REPOSITORY	
仓库名称

可选
变量	
说明

RELEASE_TAG	
Release 标签（默认：mods-data）

GITHUB_RUN_ID	
用于版本号生成

同步模式
全量同步
触发条件：

Release 不存在

Release 无效

步骤：

抓取全部模组

分片

生成 manifest

构建索引

发布

增量同步
触发条件：

Release 存在

manifest 指针存在

manifest 文件存在

步骤：

恢复旧数据

抓取新模组

合并数据

分片

生成新 manifest

构建索引

发布

Manifest 示例
（同英文版）

适用场景
模组搜索引擎

模组元数据镜像

数据分析平台

离线数据库

模组包自动化工具

学术研究

