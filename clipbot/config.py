"""Loads config.yaml + .env into one object."""
import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CLIPS_DIR = DATA / "clips"
SECRETS_DIR = ROOT / "secrets"


@dataclass
class Account:
    key: str
    label: str
    language: str
    niche: str
    layout: str
    caption_font: str
    clips_per_day: int
    post_times: list
    max_clip_seconds: int
    youtube_category_id: str
    hashtags: str
    platforms: dict
    sources: list
    topic_filter: list = field(default_factory=list)

    def env(self, name: str) -> str:
        return os.getenv(f"{self.key.upper()}_{name}", "").strip()


@dataclass
class Config:
    raw: dict
    accounts: dict

    def get(self, *path, default=None):
        node = self.raw
        for p in path:
            if not isinstance(node, dict) or p not in node:
                return default
            node = node[p]
        return node


def load() -> Config:
    load_dotenv(ROOT / ".env")
    cfg_path = ROOT / "config.yaml"
    if not cfg_path.exists():
        raise SystemExit("config.yaml not found. Copy config.example.yaml to config.yaml first.")
    raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    accounts = {}
    for key, a in (raw.get("accounts") or {}).items():
        accounts[key] = Account(
            key=key,
            label=a.get("label", key),
            language=a.get("language", "en"),
            niche=a.get("niche", ""),
            layout=a.get("layout", "blur"),
            caption_font=a.get("caption_font", "Arial Black"),
            clips_per_day=int(a.get("clips_per_day", 3)),
            post_times=list(a.get("post_times", [])),
            max_clip_seconds=int(a.get("max_clip_seconds", 60)),
            youtube_category_id=str(a.get("youtube_category_id", "22")),
            hashtags=a.get("hashtags", ""),
            platforms=a.get("platforms", {}),
            sources=list(a.get("sources", [])),
            topic_filter=list(a.get("topic_filter") or []),
        )
    for d in (DATA, CLIPS_DIR, SECRETS_DIR):
        d.mkdir(parents=True, exist_ok=True)
    return Config(raw=raw, accounts=accounts)
