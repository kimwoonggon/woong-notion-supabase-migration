"""
migrate_works.py - Notion to Supabase Migration for Works Table.

This script mirrors migrate.py but targets the 'works' table.
Key differences from blogs:
- thumbnail_asset_id instead of cover_asset_id
- Additional fields: excerpt, year, category, tags
"""

import os
import sys
import argparse
import requests
import mimetypes
import json
import hashlib
from datetime import datetime
from typing import List, Dict, Any, Optional
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from notion_client import Client as NotionClient
from supabase import create_client, Client as SupabaseClient
from slugify import slugify

# Local imports
from notion_to_html import notion_blocks_to_html, redact_secrets

# Load environment variables
load_dotenv(".env.local")

NOTION_TOKEN = os.getenv("NOTION_TOKEN")
SUPABASE_URL = os.getenv("NEXT_PUBLIC_SUPABASE_URL")
SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

if not all([NOTION_TOKEN, SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY]):
    print("Error: Missing environment variables. Please check .env.local")
    sys.exit(1)

# Initialize clients
notion = NotionClient(auth=NOTION_TOKEN)
supabase: SupabaseClient = create_client(SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY)

STORAGE_BUCKET = "images"
LOCAL_DATA_DIR = "data_works"  # Separate folder for works

# Ensure root data directory exists
os.makedirs(LOCAL_DATA_DIR, exist_ok=True)


class BackgroundDownloader:
    """Tool to handle image downloads in parallel."""
    def __init__(self, max_workers: int = 10):
        self.executor = ThreadPoolExecutor(max_workers=max_workers)
        self.futures = []

    def queue_download(self, url: str, target_folder: str) -> str:
        """Queues a download and returns the expected url_hash."""
        url_hash = hashlib.md5(url.encode()).hexdigest()
        future = self.executor.submit(self._download, url, target_folder, url_hash)
        self.futures.append(future)
        return url_hash

    def _download(self, url: str, target_folder: str, url_hash: str) -> Optional[str]:
        try:
            os.makedirs(target_folder, exist_ok=True)
            response = requests.get(url, stream=True, timeout=10)
            response.raise_for_status()
            
            content = response.content
            content_type = response.headers.get("Content-Type", "image/jpeg")
            extension = mimetypes.guess_extension(content_type) or ".jpg"
            
            filename = f"{url_hash}{extension}"
            local_path = os.path.join(target_folder, filename)
            
            # Skip if already exists
            if os.path.exists(local_path):
                return filename

            with open(local_path, "wb") as f:
                f.write(content)
            
            return filename
        except Exception as e:
            print(f"Background Download Error ({url}): {e}")
            return None

    def wait_for_all(self) -> Dict[str, str]:
        """Waits for all downloads and returns mapping of url_hash -> filename."""
        results = {}
        for future in as_completed(self.futures):
            res = future.result()
            if res:
                h = os.path.splitext(res)[0]
                results[h] = res
        return results


class LocalSyncWorks:
    """Phase 1: Fetch from Notion and store everything locally in page folders for works."""
    def __init__(self, notion_client: NotionClient, downloader: BackgroundDownloader, skip_existing: bool = False):
        self.notion = notion_client
        self.downloader = downloader
        self.skip_existing = skip_existing

    def get_all_blocks(self, block_id: str) -> List[Dict[str, Any]]:
        blocks = []
        cursor = None
        try:
            while True:
                response = self.notion.blocks.children.list(block_id=block_id, start_cursor=cursor)
                blocks.extend(response["results"])
                if not response["has_more"]: break
                cursor = response["next_cursor"]
        except Exception as e:
            print(f"Warning: Could not list children for block {block_id}: {e}")
        return blocks

    def process_blocks_locally(self, blocks: List[Dict[str, Any]], image_folder: str) -> List[Dict[str, Any]]:
        for block in blocks:
            if block["type"] == "image":
                img_data = block["image"]
                url = img_data.get("file", {}).get("url") or img_data.get("external", {}).get("url")
                if url:
                    url_hash = self.downloader.queue_download(url, image_folder)
                    block["image"]["local_url_hash"] = url_hash
            
            if block.get("has_children"):
                child_blocks = self.get_all_blocks(block["id"])
                block["children"] = self.process_blocks_locally(child_blocks, image_folder)
        return blocks

    def extract_property_text(self, prop: Dict[str, Any]) -> str:
        """Extract plain text from various Notion property types."""
        prop_type = prop.get("type")
        if prop_type == "title":
            return "".join([t.get("plain_text", "") for t in prop.get("title", [])])
        elif prop_type == "rich_text":
            return "".join([t.get("plain_text", "") for t in prop.get("rich_text", [])])
        elif prop_type == "select":
            select_val = prop.get("select")
            return select_val.get("name", "") if select_val else ""
        elif prop_type == "multi_select":
            return [s.get("name", "") for s in prop.get("multi_select", [])]
        elif prop_type == "number":
            return prop.get("number")
        elif prop_type == "date":
            date_val = prop.get("date")
            return date_val.get("start") if date_val else None
        return ""

    def sync_page(self, page: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        page_id = page["id"]
        properties = page.get("properties", {})
        
        # Extract ALL properties dynamically
        extracted_props = {}
        title = "Untitled"
        
        for prop_name, prop in properties.items():
            prop_type = prop.get("type")
            prop_lower = prop_name.lower()
            
            # Handle title specially
            if prop_type == "title":
                title = self.extract_property_text(prop) or "Untitled"
                extracted_props["title"] = title
            else:
                extracted_props[prop_name] = self.extract_property_text(prop)
        
        # Map to standard fields for backwards compatibility
        excerpt = extracted_props.get("내용") or extracted_props.get("description") or extracted_props.get("excerpt") or ""
        year = extracted_props.get("year") or extracted_props.get("연도")
        category = extracted_props.get("category") or extracted_props.get("분류") or ""
        tags = extracted_props.get("태그") or extracted_props.get("tags") or []
        if not isinstance(tags, list):
            tags = [tags] if tags else []
        period = extracted_props.get("기간") or extracted_props.get("period") or ""
        published_at = extracted_props.get("date") or extracted_props.get("생성일") or extracted_props.get("published_at")
        
        slug = slugify(title) or f"work-{page_id[:8]}"
        page_dir = os.path.join(LOCAL_DATA_DIR, slug)
        content_file = os.path.join(page_dir, "content.json")

        if self.skip_existing and os.path.exists(content_file):
            print(f"Phase 1: Skipping '{title}' (already exists locally)")
            with open(content_file, "r") as f:
                return json.load(f)

        image_dir = os.path.join(page_dir, "images")
        os.makedirs(image_dir, exist_ok=True)

        print(f"Phase 1: Syncing '{title}' locally...")

        # Handle icon (태극기 등)
        icon_hash = None
        icon_data = page.get("icon")
        if icon_data:
            icon_type = icon_data.get("type")
            if icon_type == "file":
                icon_url = icon_data.get("file", {}).get("url")
                if icon_url:
                    icon_hash = self.downloader.queue_download(icon_url, image_dir)
            elif icon_type == "external":
                icon_url = icon_data.get("external", {}).get("url")
                if icon_url:
                    icon_hash = self.downloader.queue_download(icon_url, image_dir)
            elif icon_type == "emoji":
                extracted_props["icon_emoji"] = icon_data.get("emoji")

        # Handle thumbnail (using cover as thumbnail source)
        thumbnail_hash = None
        cover = page.get("cover")
        if cover:
            cover_url = cover.get("file", {}).get("url") or cover.get("external", {}).get("url")
            if cover_url:
                thumbnail_hash = self.downloader.queue_download(cover_url, image_dir)

        blocks = self.get_all_blocks(page_id)
        processed_blocks = self.process_blocks_locally(blocks, image_dir)

        local_data = {
            "notion_id": page_id,
            "title": title,
            "slug": slug,
            "excerpt": excerpt,
            "year": year,
            "category": category,
            "tags": tags,
            "period": period,  # 기간 추가
            "created_time": page["created_time"],
            "published_at": published_at or page["created_time"][:10],
            "thumbnail_url_hash": thumbnail_hash,
            "icon_url_hash": icon_hash,  # 아이콘 추가
            "all_properties": extracted_props,  # 모든 원본 속성 저장
            "content": processed_blocks
        }
        
        # Initial save with hashes
        with open(content_file, "w", encoding="utf-8") as f:
            json.dump(local_data, f, ensure_ascii=False, indent=2)
        
        return local_data



class SupabaseSyncWorks:
    """Phase 2: Upload local images and content to Supabase for Works."""
    def __init__(self, supabase_client: SupabaseClient, skip_existing: bool = False):
        self.supabase = supabase_client
        self.skip_existing = skip_existing
        self.asset_cache = {}
        self.synced_slugs = set()

    def load_synced_slugs(self):
        """Pre-loads existing slugs from Supabase to avoid individual queries."""
        if not self.skip_existing: return
        try:
            res = self.supabase.table("works").select("slug").execute()
            self.synced_slugs = {row["slug"] for row in res.data}
        except Exception as e:
            print(f"Error loading synced slugs: {e}")

    def upload_image(self, local_path: str) -> Optional[Dict[str, str]]:
        filename = os.path.basename(local_path)
        remote_path = f"works/{filename}"  # Different folder for works
        
        try:
            file_ext = Path(filename).suffix.lower()
            mime_type = mimetypes.types_map.get(file_ext, "image/jpeg")
            
            with open(local_path, "rb") as f:
                file_content = f.read()

            self.supabase.storage.from_(STORAGE_BUCKET).upload(
                path=remote_path,
                file=file_content,
                file_options={"cache-control": "3600", "upsert": "true", "content-type": mime_type}
            )
            
            public_url = self.supabase.storage.from_(STORAGE_BUCKET).get_public_url(remote_path)

            if remote_path in self.asset_cache:
                asset_id = self.asset_cache[remote_path]
            else:
                existing = self.supabase.table("assets").select("id").eq("path", remote_path).execute()
                if existing.data:
                    asset_id = existing.data[0]["id"]
                else:
                    asset_data = {
                        "bucket": STORAGE_BUCKET, "path": remote_path, "mime_type": mime_type,
                        "size": len(file_content), "kind": "image"
                    }
                    res = self.supabase.table("assets").insert(asset_data).execute()
                    asset_id = res.data[0]["id"]
                self.asset_cache[remote_path] = asset_id

            return {"id": asset_id, "url": public_url}
        except Exception as e:
            print(f"Upload failed for {local_path}: {e}")
            return None

    def finalize_content_blocks(self, blocks: List[Dict[str, Any]], image_dir: str, download_results: Dict[str, str]) -> List[Dict[str, Any]]:
        """Updates blocks with Supabase URLs BEFORE conversion to HTML."""
        for block in blocks:
            if block["type"] == "image":
                url_hash = block["image"].get("local_url_hash")
                if url_hash:
                    filename = download_results.get(url_hash)
                    if not filename:
                        for f in os.listdir(image_dir):
                            if f.startswith(url_hash):
                                filename = f
                                break
                    
                    if filename:
                        local_path = os.path.join(image_dir, filename)
                        sb_info = self.upload_image(local_path)
                        if sb_info:
                            block["image"]["type"] = "external"
                            block["image"]["external"] = {"url": sb_info["url"]}
                            block["image"]["asset_id"] = sb_info["id"]
                
                if "local_url_hash" in block["image"]: del block["image"]["local_url_hash"]
                if "file" in block["image"]: del block["image"]["file"]
            
            if "children" in block:
                block["children"] = self.finalize_content_blocks(block["children"], image_dir, download_results)
        return blocks

    def sync_page(self, local_data: Dict[str, Any], download_results: Dict[str, str] = None):
        if download_results is None: download_results = {}
        slug = local_data["slug"]

        if self.skip_existing and slug in self.synced_slugs:
            print(f"Phase 2: Skipping '{local_data['title']}' (already in Supabase)")
            return

        image_dir = os.path.join(LOCAL_DATA_DIR, slug, "images")
        print(f"Phase 2: Syncing '{local_data['title']}' to Supabase...")

        # Handle thumbnail (instead of cover)
        thumbnail_asset_id = None
        thumbnail_hash = local_data.get("thumbnail_url_hash")
        if thumbnail_hash:
            filename = download_results.get(thumbnail_hash)
            if not filename:
                if os.path.exists(image_dir):
                    for f in os.listdir(image_dir):
                        if f.startswith(thumbnail_hash):
                            filename = f
                            break
            
            if filename:
                local_path = os.path.join(image_dir, filename)
                sb_info = self.upload_image(local_path)
                if sb_info: thumbnail_asset_id = sb_info["id"]

        # Handle icon (태극기 등)
        icon_asset_id = None
        icon_hash = local_data.get("icon_url_hash")
        if icon_hash:
            filename = download_results.get(icon_hash)
            if not filename:
                if os.path.exists(image_dir):
                    for f in os.listdir(image_dir):
                        if f.startswith(icon_hash):
                            filename = f
                            break
            
            if filename:
                local_path = os.path.join(image_dir, filename)
                sb_info = self.upload_image(local_path)
                if sb_info: icon_asset_id = sb_info["id"]

        # 1. Update blocks with Supabase URLs
        final_blocks = self.finalize_content_blocks(local_data["content"], image_dir, download_results)

        # 2. Convert to HTML
        html_content = notion_blocks_to_html(final_blocks)

        # 3. Prepend metadata table (Optional but highly recommended based on user feedback)
        all_props = local_data.get("all_properties", {})
        if all_props:
            prop_rows = ""
            for key, val in all_props.items():
                if key == "title": continue
                if not val: val = "-"
                # Convert list to string for tags
                if isinstance(val, list):
                    val = ", ".join(val)
                prop_rows += f"<tr><th style='text-align: left; padding-right: 20px; vertical-align: top;'>{key}</th><td>{val}</td></tr>"
            
            if prop_rows:
                meta_table = f"<table class='work-metadata' style='width: 100%; margin-bottom: 2rem; border-spacing: 0;'><tbody>{prop_rows}</tbody></table><hr style='margin-bottom: 2rem;' />"
                html_content = meta_table + html_content

        work_entry = {
            "title": redact_secrets(local_data["title"]), 
            "slug": redact_secrets(local_data["slug"]),
            "excerpt": redact_secrets(local_data.get("excerpt", "")),
            "content": {"html": html_content},
            "thumbnail_asset_id": thumbnail_asset_id,
            "icon_asset_id": icon_asset_id,
            "year": local_data.get("year"),
            "category": local_data.get("category", ""),
            "tags": local_data.get("tags", []),
            "period": local_data.get("period", ""),
            "all_properties": local_data.get("all_properties", {}),
            "published": True, 
            "published_at": local_data.get("published_at", local_data["created_time"][:10])
        }


        # Save Final JSON (with HTML) Locally
        try:
            with open(os.path.join(LOCAL_DATA_DIR, slug, "final_data.json"), "w", encoding="utf-8") as f:
                json.dump(work_entry, f, ensure_ascii=False, indent=2)
            
            self.supabase.table("works").upsert(work_entry, on_conflict="slug").execute()
            print(f"Successfully synced: {local_data['title']}")
        except Exception as e:
            print(f"Supabase Sync Error for '{local_data['title']}': {e}")


def main():
    parser = argparse.ArgumentParser(description="Notion to Supabase Migration for Works Table")
    parser.add_argument("--mode", type=str, choices=["all", "crawl", "sync"], default="all", 
                        help="Mode: 'crawl' (Notion -> Local), 'sync' (Local -> Supabase), or 'all' (default)")
    parser.add_argument("--start", type=str, help="Start date (YYYY-MM-DD) - required for crawl/all")
    parser.add_argument("--end", type=str, help="End date (YYYY-MM-DD)")
    parser.add_argument("--skip-existing", action="store_true", help="Skip already crawled (locally) or already synced (in Supabase) pages")
    parser.add_argument("--database-id", type=str, help="Notion database ID for works (optional, uses search if not provided)")
    args = parser.parse_args()

    if args.mode in ["all", "crawl"] and not args.start and not args.database_id:
        print("Error: --start date is required for crawl mode (unless --database-id is provided).")
        sys.exit(1)

    downloader = BackgroundDownloader()
    local_pages = []

    if args.mode in ["all", "crawl"]:
        start_date = None
        end_date = None
        
        if args.start:
            start_date = datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=datetime.now().astimezone().tzinfo)
        if args.end:
            end_dt = datetime.strptime(args.end, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
            end_date = end_dt.replace(tzinfo=datetime.now().astimezone().tzinfo)

        local_sync = LocalSyncWorks(notion, downloader, skip_existing=args.skip_existing)
        
        pages_to_sync = []
        
        if args.database_id:
            # Query specific database using direct API call
            print(f"Fetching pages from Notion database {args.database_id}...")
            cursor = None
            headers = {
                "Authorization": f"Bearer {NOTION_TOKEN}",
                "Notion-Version": "2022-06-28",
                "Content-Type": "application/json"
            }
            while True:
                payload = {}
                if cursor:
                    payload["start_cursor"] = cursor
                
                resp = requests.post(
                    f"https://api.notion.com/v1/databases/{args.database_id}/query",
                    headers=headers,
                    json=payload
                )
                response = resp.json()
                
                if "results" not in response:
                    print(f"Error querying database: {response.get('message', response)}")
                    break
                    
                for page in response.get("results", []):
                    if start_date:
                        created_time = datetime.fromisoformat(page["created_time"].replace("Z", "+00:00"))
                        if created_time < start_date: continue
                        if end_date and created_time > end_date: continue
                    pages_to_sync.append(page)
                if response.get("has_more"): cursor = response.get("next_cursor")
                else: break
        else:
            # Search all pages
            print("Fetching pages from Notion (search)...")
            cursor = None
            while True:
                response = notion.search(
                    start_cursor=cursor, filter={"property": "object", "value": "page"},
                    sort={"direction": "descending", "timestamp": "last_edited_time"}
                )
                for page in response.get("results", []):
                    created_time = datetime.fromisoformat(page["created_time"].replace("Z", "+00:00"))
                    if created_time < start_date: continue
                    if end_date and created_time > end_date: continue
                    pages_to_sync.append(page)
                if response.get("has_more"): cursor = response.get("next_cursor")
                else: break

        print(f"Found {len(pages_to_sync)} pages. Syncing locally...")
        for p in pages_to_sync:
            res = local_sync.sync_page(p)
            if res: local_pages.append(res)

        if args.mode == "crawl":
            print("\nWaiting for image downloads to finish...")
            downloader.wait_for_all()
            print("Crawl complete. Local snapshots saved in 'data_works/'.")
            return

    if args.mode in ["all", "sync"]:
        if args.mode == "sync":
            print("Loading local data for synchronization...")
            for slug_dir in sorted(os.listdir(LOCAL_DATA_DIR)):
                content_file = os.path.join(LOCAL_DATA_DIR, slug_dir, "content.json")
                if os.path.exists(content_file):
                    with open(content_file, "r") as f:
                        local_pages.append(json.load(f))
        
        print("\nWaiting for pending background downloads (if any)...")
        results = downloader.wait_for_all()
        
        print("\nStarting Supabase synchronization...")
        sb_sync = SupabaseSyncWorks(supabase, skip_existing=args.skip_existing)
        sb_sync.load_synced_slugs()
        for lp in local_pages:
            sb_sync.sync_page(lp, results)


if __name__ == "__main__":
    main()
