# Notion to Supabase Migration Plan (Approved)

Migrate Notion pages by fetching data, storing local snapshots, converting blocks to HTML, and syncing to Supabase.

## Objectives
- [x] Fetch Notion pages within date range.
- [x] Store local content JSON and images in `data/[slug]/`.
- [x] Implement parallel background image downloads.
- [x] Convert Notion blocks to semantic HTML (p, h1-h3, code, tables, etc.).
- [x] Sync to Supabase Storage and Update `blogs` table with `{"html": "..."}` schema.

## Components

### 1. Notion Data Fetcher (Phase 1)
- Fetches metadata and blocks via Notion API.
- Generates local slugs and folder structures.

### 2. HTML Converter (`notion_to_html.py`)
- Transforms blocks into semantic HTML strings.
- Handles rich text annotations (bold, italic, etc.).
- Embends Supabase public URLs in `<img>` tags.

### 3. Supabase Sync (Phase 2)
- Uploads images from local folders to Supabase Storage.
- Upserts blog entries to the database.
- **[NEW] Security Redaction**: Scans content for API keys (GPT, Notion, etc.) and replaces them with `[REDACTED]` before DB upsert.
