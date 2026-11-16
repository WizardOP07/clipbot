"""After sending any message to your bot, run this to print your chat id."""
import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")
token = os.getenv("TELEGRAM_BOT_TOKEN")
if not token:
    sys.exit("Set TELEGRAM_BOT_TOKEN in .env first.")
r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=30).json()
ids = {u["message"]["chat"]["id"] for u in r.get("result", []) if "message" in u}
print("Chat id(s):", ", ".join(map(str, ids)) or "none yet: send your bot a message first")
