import re
from typing import List, Dict, Any, Optional

# Regex patterns for common secrets
SECRET_PATTERNS = [
    r"sk-[a-zA-Z0-9]{32,}", # OpenAI (legacy/standard)
    r"sk-proj-[a-zA-Z0-9_-]{32,}", # OpenAI (modern)
    r"secret_[a-zA-Z0-9]{32,}", # Notion
    r"sbp_[a-zA-Z0-9]{32,}", # Supabase Personal token
    r"eyJ[a-zA-Z0-9._-]{50,}", # JWT (Supabase / Auth)
    r"ghp_[a-zA-Z0-9]{32,}", # GitHub
]

def redact_secrets(text: str) -> str:
    """Standalone function to redact sensitive patterns from text."""
    for pattern in SECRET_PATTERNS:
        text = re.sub(pattern, "[REDACTED]", text)
    return text

class NotionToHTMLConverter:
    def __init__(self):
        self.list_type = None # 'bulleted_list_item' or 'numbered_list_item'

    def redact_secrets(self, text: str) -> str:
        return redact_secrets(text)

    def rich_text_to_html(self, rich_text_list: List[Dict[str, Any]]) -> str:
        html = ""
        for rt in rich_text_list:
            text = rt.get("plain_text", "")
            # Redact Secrets
            text = self.redact_secrets(text)
            
            # HTML Escape
            text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            
            annotations = rt.get("annotations", {})
            if annotations.get("bold"): text = f"<b>{text}</b>"
            if annotations.get("italic"): text = f"<i>{text}</i>"
            if annotations.get("strikethrough"): text = f"<s>{text}</s>"
            if annotations.get("code"): text = f"<code>{text}</code>"
            if rt.get("href"):
                text = f'<a href="{rt["href"]}">{text}</a>'
            
            html += text
        return html

    def blocks_to_html(self, blocks: List[Dict[str, Any]]) -> str:
        html_output = []
        i = 0
        while i < len(blocks):
            block = blocks[i]
            b_type = block["type"]
            
            # Handle List Wrapping
            if b_type in ["bulleted_list_item", "numbered_list_item"]:
                list_tag = "ul" if b_type == "bulleted_list_item" else "ol"
                html_output.append(f"<{list_tag}>")
                while i < len(blocks) and blocks[i]["type"] == b_type:
                    item_content = self.rich_text_to_html(blocks[i][b_type].get("rich_text", []))
                    # Handle nested children in lists if any
                    if blocks[i].get("has_children") and "children" in blocks[i]:
                         item_content += self.blocks_to_html(blocks[i]["children"])
                    html_output.append(f"<li>{item_content}</li>")
                    i += 1
                html_output.append(f"</{list_tag}>")
                continue

            # Handle other types
            res = self.block_to_html(block)
            if res:
                html_output.append(res)
            i += 1
            
        return "".join(html_output)

    def block_to_html(self, block: Dict[str, Any]) -> str:
        b_type = block["type"]
        
        if b_type == "paragraph":
            content = self.rich_text_to_html(block["paragraph"].get("rich_text", []))
            return f"<p>{content}</p>"
        
        elif b_type in ["heading_1", "heading_2", "heading_3"]:
            level = b_type[-1]
            content = self.rich_text_to_html(block[b_type].get("rich_text", []))
            return f"<h{level}>{content}</h{level}>"
        
        elif b_type == "quote":
            content = self.rich_text_to_html(block["quote"].get("rich_text", []))
            return f"<blockquote>{content}</blockquote>"
        
        elif b_type == "code":
            lang = block["code"].get("language", "plain text")
            content = self.rich_text_to_html(block["code"].get("rich_text", []))
            return f'<pre><code class="language-{lang}">{content}</code></pre>'
        
        elif b_type == "image":
            # Image logic assumes Phase 2 has already resolved the URL to Supabase
            url = block["image"].get("external", {}).get("url")
            if url:
                return f'<img src="{url}" alt="Notion Image" />'
            return ""

        elif b_type == "table":
            rows = block.get("children", [])
            table_html = "<table>"
            for row in rows:
                if row["type"] == "table_row":
                    cells = row["table_row"].get("cells", [])
                    table_html += "<tr>"
                    for cell in cells:
                        cell_content = self.rich_text_to_html(cell)
                        table_html += f"<td>{cell_content}</td>"
                    table_html += "</tr>"
            table_html += "</table>"
            return table_html

        elif b_type == "divider":
            return "<hr />"

        # Special case for generic children handling if not already handled
        if block.get("has_children") and "children" in block:
             return self.blocks_to_html(block["children"])

        return ""

def notion_blocks_to_html(blocks: List[Dict[str, Any]]) -> str:
    converter = NotionToHTMLConverter()
    return converter.blocks_to_html(blocks)
