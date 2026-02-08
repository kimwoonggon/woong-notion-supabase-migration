from notion_to_html import notion_blocks_to_html

test_blocks = [
    {
        "type": "paragraph",
        "paragraph": {
            "rich_text": [
                {"plain_text": "Here is my GPT key: sk-1234567890abcdef1234567890abcdef1234567890abcdef. Do not share it.", "annotations": {}}
            ]
        }
    },
    {
        "type": "code",
        "code": {
            "language": "python",
            "rich_text": [
                {"plain_text": "notion_token = \"secret_1234567890abcdef1234567890abcdef123456789a\"", "annotations": {}}
            ]
        }
    }
]

html = notion_blocks_to_html(test_blocks)
print("--- REDACTION TEST ---")
print(html)
print("----------------------")

if "[REDACTED]" in html and "sk-" not in html and "secret_" not in html:
    print("SUCCESS: Secrets were redacted!")
else:
    print("FAILURE: Secrets are still visible!")
