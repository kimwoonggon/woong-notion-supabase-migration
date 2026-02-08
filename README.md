# Notion to Supabase Migration Tool

A robust, local-first migration tool to sync Notion pages with a Supabase database. Supports background image downloads, semantic HTML conversion, and flexible "crawl-then-sync" workflows.

## Features

- **Local Snapshot**: Stores every Notion page and its images locally in `data/[slug]/`.
- **Background Downloader**: Uses a thread pool for fast, parallel image downloads.
- **HTML Converter**: Automatically converts Notion blocks into clean, semantic HTML (headings, code blocks, tables, etc.).
- **Supabase Sync**: Uploads local assets to Supabase Storage and upserts blog content to the database.
- **Flexible Modes**: Run the full migration or split it into crawl (Notion -> Local) and sync (Local -> Supabase) phases.

## Prerequisites

- [Python 3.10+](https://www.python.org/)
- [uv](https://github.com/astral-sh/uv) (recommended) or `pip`
- A Notion Integration Token
- A Supabase Project with a `blogs` and `assets` table.

## Setup

1. **Environment Variables**: Create a `.env.local` file in the project root:
   ```env
   NOTION_TOKEN=your_notion_token
   NEXT_PUBLIC_SUPABASE_URL=your_supabase_url
   SUPABASE_SERVICE_ROLE_KEY=your_service_role_key
   ```

2. **Install Dependencies**:
   ```bash
   uv sync
   # or
   pip install -r requirements.txt
   ```

## Usage

### 1. Full Migration (Default)
Fetches from Notion and syncs to Supabase in one go.
```bash
uv run python migrate.py --start 2025-06-01 --end 2025-07-31
```

### 2. Crawl Mode (Notion -> Local)
Fetches data and images from Notion and saves them to the `data/` folder. No Supabase interaction.
```bash
uv run python migrate.py --mode crawl --start 2025-06-01
```

### 4. Incremental Sync (Skip Existing)
Avoids re-fetching Notion data if already local, and avoids re-uploading to Supabase if already in the database.
```bash
uv run python migrate.py --start 2025-06-01 --skip-existing
```

## Directory Structure

- `migrate.py`: Main orchestration script.
- `notion_to_html.py`: Logic for converting blocks to HTML strings.
- `data/`: Local storage directory.
  - `[slug]/content.json`: raw Notion data and image hashes.
  - `[slug]/final_data.json`: Final processed JSON with HTML and Supabase URLs.
  - `[slug]/images/`: Local copies of all assets.

## Database Requirements

The tool expects the following Supabase tables:
- **blogs**: `title`, `slug` (unique), `content` (jsonb: `{"html": "..."}`), `cover_asset_id`, `published`, `published_at`.
- **assets**: `bucket`, `path`, `mime_type`, `size`, `kind`.
- **Storage Bucket**: An `images` bucket must exist.
