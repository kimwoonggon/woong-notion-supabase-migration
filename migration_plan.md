# Notion to Supabase Migration Plan

## Progress Tracker
- [x] Planning and Setup
- [x] Development [/]
    - [x] Notion data fetching with date range
    - [x] Local Storage Phase (Images & JSON)
    - [x] Parallel Background Downloader
    - [ ] HTML Converter Module [NEW] [/]
    - [ ] Supabase Sync Phase (with HTML)
    - [ ] Security Redaction (Masking secrets) [NEW] [/]
- [ ] Verification

## HTML Conversion Requirements
- Convert Blocks to semantic HTML tags (`<p>`, `<h1>`, `<ul>`, etc.).
- Handle Rich Text annotations.
- Replace image URLs with Supabase Public URLs in `<img>` tags.
- Store content in Supabase as `{"html": "..."}`.
