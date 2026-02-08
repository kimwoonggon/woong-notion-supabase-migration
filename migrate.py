import os
import sys
import argparse
import requests
import uuid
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
LOCAL_DATA_DIR = "data"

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

class LocalSync:
    """Phase 1: Fetch from Notion and store everything locally in page folders."""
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

    def sync_page(self, page: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        page_id = page["id"]
        properties = page.get("properties", {})
        title = "Untitled"
        for prop in properties.values():
            if prop.get("type") == "title":
                title_list = prop.get("title", [])
                if title_list:
                    title = "".join([t.get("plain_text", "") for t in title_list])
        
        slug = slugify(title) or f"post-{page_id[:8]}"
        page_dir = os.path.join(LOCAL_DATA_DIR, slug)
        content_file = os.path.join(page_dir, "content.json")

        if self.skip_existing and os.path.exists(content_file):
            print(f"Phase 1: Skipping '{title}' (already exists locally)")
            with open(content_file, "r") as f:
                return json.load(f)

        image_dir = os.path.join(page_dir, "images")
        os.makedirs(image_dir, exist_ok=True)

        print(f"Phase 1: Syncing '{title}' locally...")

        cover_hash = None
        cover = page.get("cover")
        if cover:
            cover_url = cover.get("file", {}).get("url") or cover.get("external", {}).get("url")
            if cover_url:
                cover_hash = self.downloader.queue_download(cover_url, image_dir)

        blocks = self.get_all_blocks(page_id)
        processed_blocks = self.process_blocks_locally(blocks, image_dir)

        local_data = {
            "notion_id": page_id,
            "title": title,
            "slug": slug,
            "created_time": page["created_time"],
            "cover_url_hash": cover_hash,
            "content": processed_blocks
        }
        
        # Initial save with hashes
        with open(content_file, "w", encoding="utf-8") as f:
            json.dump(local_data, f, ensure_ascii=False, indent=2)
        
        return local_data

class SupabaseSync:
    """Phase 2: Upload local images and content to Supabase."""
    def __init__(self, supabase_client: SupabaseClient, skip_existing: bool = False):
        self.supabase = supabase_client
        self.skip_existing = skip_existing
        self.asset_cache = {}
        self.synced_slugs = set()

    def load_synced_slugs(self):
        """Pre-loads existing slugs from Supabase to avoid individual queries."""
        if not self.skip_existing: return
        try:
            res = self.supabase.table("blogs").select("slug").execute()
            self.synced_slugs = {row["slug"] for row in res.data}
        except Exception as e:
            print(f"Error loading synced slugs: {e}")

    def upload_image(self, local_path: str) -> Optional[Dict[str, str]]:
        filename = os.path.basename(local_path)
        remote_path = f"blog/{filename}"
        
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

        cover_asset_id = None
        cover_hash = local_data.get("cover_url_hash")
        if cover_hash:
            filename = download_results.get(cover_hash)
            if not filename:
                for f in os.listdir(image_dir):
                    if f.startswith(cover_hash):
                        filename = f
                        break
            
            if filename:
                local_path = os.path.join(image_dir, filename)
                sb_info = self.upload_image(local_path)
                if sb_info: cover_asset_id = sb_info["id"]

        # 1. Update blocks with Supabase URLs
        final_blocks = self.finalize_content_blocks(local_data["content"], image_dir, download_results)

        # 2. Convert to HTML
        html_content = notion_blocks_to_html(final_blocks)

        blog_entry = {
            "title": redact_secrets(local_data["title"]), 
            "slug": redact_secrets(local_data["slug"]),
            "content": {"html": html_content},
            "cover_asset_id": cover_asset_id,
            "published": True, 
            "published_at": local_data["created_time"][:10]
        }

        # Save Final JSON (with HTML) Locally
        try:
            with open(os.path.join(LOCAL_DATA_DIR, slug, "final_data.json"), "w", encoding="utf-8") as f:
                json.dump(blog_entry, f, ensure_ascii=False, indent=2)
            
            self.supabase.table("blogs").upsert(blog_entry, on_conflict="slug").execute()
            print(f"Successfully synced: {local_data['title']}")
        except Exception as e:
            print(f"Supabase Sync Error for '{local_data['title']}': {e}")

def main():
    parser = argparse.ArgumentParser(description="Incremental Notion Migration Tool: Crawl and Sync.")
    parser.add_argument("--mode", type=str, choices=["all", "crawl", "sync"], default="all", 
                        help="Mode: 'crawl' (Notion -> Local), 'sync' (Local -> Supabase), or 'all' (default)")
    parser.add_argument("--start", type=str, help="Start date (YYYY-MM-DD) - required for crawl/all")
    parser.add_argument("--end", type=str, help="End date (YYYY-MM-DD)")
    parser.add_argument("--skip-existing", action="store_true", help="Skip already crawled (locally) or already synced (in Supabase) pages")
    args = parser.parse_args()

    if args.mode in ["all", "crawl"] and not args.start:
        print("Error: --start date is required for crawl mode.")
        sys.exit(1)

    downloader = BackgroundDownloader()
    local_pages = []

    if args.mode in ["all", "crawl"]:
        start_date = datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=datetime.now().astimezone().tzinfo)
        end_date = None
        if args.end:
            end_dt = datetime.strptime(args.end, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
            end_date = end_dt.replace(tzinfo=datetime.now().astimezone().tzinfo)

        local_sync = LocalSync(notion, downloader, skip_existing=args.skip_existing)
        
        print("Fetching pages from Notion...")
        pages_to_sync = []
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
            print("Crawl complete. Local snapshots saved in 'data/'.")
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
        sb_sync = SupabaseSync(supabase, skip_existing=args.skip_existing)
        sb_sync.load_synced_slugs()
        for lp in local_pages:
            sb_sync.sync_page(lp, results)

if __name__ == "__main__":
    main()
