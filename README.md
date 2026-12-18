[![中文](https://img.shields.io/badge/语言-中文-red)](README_zh.md)
Please read the [![TERMS.md](https://img.shields.io/badge/TERMS.md)](TERMS.md) of software license.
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

