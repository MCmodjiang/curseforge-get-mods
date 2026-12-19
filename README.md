# CurseForge Mod Data Sync

Automated pipeline that fetches Minecraft mod metadata from the CurseForge API, splits it into GitHub Release-sized JSON shards, builds a compact lookup index, and publishes versioned data to a fixed Release.

This repository does **not** download, host, or redistribute Mod JAR files. It stores API-derived metadata and CurseForge source image URLs only.

## Published data

The Release tag is `mods-data`. The Release description points to the current manifest:

```text
CURSEFORGE_DATA_MANIFEST=manifest-v{version}.json
```

| File | Purpose |
|---|---|
| `manifest-v{version}.json` | Data schema, source, game ID, sync mode, watermark, mod count, shard list, index checksum, data version |
| `mods-v{version}-00001.json` | Full raw CurseForge mod records split into size-controlled shards |
| `mods_index-v{version}.json` | Lightweight mod ID lookup table for names, authors, categories, versions, downloads and images |

### Manifest fields

| Field | Meaning |
|---|---|
| `schema_version` | Current supported schema: `1` |
| `source` | Source catalog: `CurseForge` |
| `game_id` | CurseForge game ID for Minecraft: `432` |
| `mode` | `full` or `incremental` |
| `generated_at` | UTC generation time |
| `incremental_watermark` | Release timestamp used for incremental pagination |
| `pending_incremental_watermark` | Watermark to activate after successful publication |
| `total_mods` | Number of mod records in the published snapshot |
| `assets` | Shard file name, byte size, record count and SHA-256 |
| `index` | Index file name, byte size and SHA-256 |
| `version` | Published data version generated from UTC time and GitHub Run ID |

### Index record format

Each index entry is keyed by CurseForge Mod ID:

```json
{
  "name": "Example Mod",
  "slug": "example-mod",
  "authors": ["Example Author"],
  "categories": ["Utility"],
  "downloads": 123456,
  "versions": ["1.21.1", "1.20.1"],
  "iconUrl": "https://mediafilez.forgecdn.net/example-thumb.png",
  "logo": {
    "thumbnailUrl": "https://mediafilez.forgecdn.net/example-thumb.png",
    "url": "https://mediafilez.forgecdn.net/example-logo.png",
    "title": "Example Mod Logo"
  },
  "screenshots": [
    {
      "id": 987654,
      "title": "Main Screen",
      "thumbnailUrl": "https://mediafilez.forgecdn.net/screenshot-thumb.png",
      "url": "https://mediafilez.forgecdn.net/screenshot.png"
    }
  ]
}
```

Image URLs remain CurseForge source URLs. The generator does not download or mirror image binaries.

## Pipeline scripts

| Script | Responsibility |
|---|---|
| `fetch_full.py` | Fetch the full current CurseForge Minecraft mod search window and write staging shards |
| `restore_release.py` | Download the previous Release manifest and mod shards for an incremental update |
| `fetch_incremental.py` | Fetch mods released after the stored watermark and merge them with restored records |
| `compact_data.py` | Validate deduplication, manifest totals, game ID and watermark; write validated release shards |
| `build_index.py` | Build the compact mod ID index, including normalized icon/logo and screenshot URLs |
| `publish_release.py` | Version files, verify local shard/index checksums, upload assets, verify remote asset sizes, update the Release pointer and remove obsolete managed assets |
| `sync_common.py` | Shared API throttling, retry/backoff, JSON helpers, chunking and SHA-256 utilities |

## Scheduled workflow

`.github/workflows/fetch.yml` runs hourly and detects the sync mode:

1. If the fixed Release, manifest pointer or manifest asset is missing, run a **full** fetch.
2. Otherwise restore the previous published snapshot and run an **incremental** fetch.
3. Compact and validate staging data.
4. Build the index.
5. Publish all shards, the index and the new manifest to the `mods-data` Release.

The pointer is updated only after every new asset has been uploaded and verified. Previous managed assets are removed after the new pointer is active.

## Environment variables

| Variable | Required | Description |
|---|---:|---|
| `CF_API_KEY` | Yes | CurseForge API key used by the server-side sync workflow. Never commit or distribute it. |
| `GITHUB_TOKEN` | Yes | GitHub token used to read the Release, upload assets and update the Release body. |
| `GITHUB_REPOSITORY` | Yes | `Owner/Repository`, supplied by GitHub Actions as `${{ github.repository }}`. |
| `RELEASE_TAG` | No | Fixed Release tag; defaults to `mods-data`. |
| `GITHUB_RUN_ID` | No | Included in the published data version when provided. |

## Limits and integrity

- CurseForge search pagination is limited to the API's 10,000-result window; the pipeline aborts if the reported total exceeds it.
- Shards target about 1.8 GiB and must remain below the GitHub Release asset 2 GiB limit.
- Every published shard and index record contains its local byte size and SHA-256.
- The incremental watermark is only advanced after a successful publish.
- Duplicate Mod IDs are rejected during validation.
- Missing or invalid `dateReleased` values abort incremental progress instead of silently advancing the watermark.

## Compliance notes

- The CurseForge API key is a server-side secret and must not be embedded in distributed clients, source archives, logs or public Release assets.
- Downstream use should follow CurseForge's API terms, attribution requirements, caching rules and redistribution restrictions.
- Mod JAR files are not hosted by this repository; this snapshot only contains metadata and image source URLs.

## Local development

```bash
python -m pip install -r requirements.txt

export CF_API_KEY="your-curseforge-api-key"
export GITHUB_TOKEN="your-github-token"
export GITHUB_REPOSITORY="MCmodjiang/curseforge-get-mods"

# Full rebuild
python fetch_full.py
python compact_data.py
python build_index.py
python publish_release.py

# Incremental update
python restore_release.py
python fetch_incremental.py
python compact_data.py
python build_index.py
python publish_release.py
```

`requests>=2.31.0,<3` is the only Python dependency.
