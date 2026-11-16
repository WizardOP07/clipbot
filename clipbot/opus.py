"""OpusClip API: render one exact moment (reframe + captions) from a YouTube URL.

Docs: https://help.opus.pro/api-reference/overview  (API needs a Pro/Max/Business plan)
"""
import logging
import os
import time
from datetime import datetime

import requests

from . import db

log = logging.getLogger(__name__)
BASE = "https://api.opus.pro/api"


class OpusError(Exception):
    pass


def available(cfg) -> bool:
    if not cfg.get("opus", "enabled", default=True):
        return False
    if not os.getenv("OPUS_API_KEY"):
        return False
    budget = int(cfg.get("opus", "monthly_clip_budget", default=80))
    return used_this_month() < budget


def _month_key():
    return "opus_used_" + datetime.now().strftime("%Y-%m")


def used_this_month() -> int:
    return int(db.kv_get(_month_key(), 0))


def _headers():
    h = {"Authorization": f"Bearer {os.getenv('OPUS_API_KEY')}", "Content-Type": "application/json"}
    if os.getenv("OPUS_ORG_ID"):
        h["x-opus-org-id"] = os.getenv("OPUS_ORG_ID")
    return h


def create_project(video_url: str, start: float, end: float, lang: str, brand_template_id: str = "") -> str:
    body = {
        "videoUrl": video_url,
        "curationPref": {
            "range": {"startSec": int(start), "endSec": int(round(end))},
            "skipCurate": True,  # we already chose the moment; just render this range
        },
        "importPreference": {"sourceLang": lang or "auto"},
    }
    if brand_template_id:
        body["brandTemplateId"] = brand_template_id
    r = requests.post(f"{BASE}/clip-projects", json=body, headers=_headers(), timeout=60)
    if r.status_code >= 300:
        raise OpusError(f"create failed {r.status_code}: {r.text[:300]}")
    data = r.json()
    pid = data.get("id") or data.get("projectId") or (data.get("data") or {}).get("id")
    if not pid:
        raise OpusError(f"no project id in response: {str(data)[:300]}")
    db.kv_set(_month_key(), used_this_month() + 1)
    return pid


def wait_for_clips(project_id: str, timeout_s: int = 1800, every_s: int = 30) -> list[dict]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        r = requests.get(
            f"{BASE}/exportable-clips",
            params={"q": "findByProjectId", "projectId": project_id},
            headers=_headers(), timeout=60,
        )
        if r.status_code < 300:
            clips = r.json()
            if isinstance(clips, dict):
                clips = clips.get("data") or clips.get("items") or []
            ready = [c for c in clips if c.get("uriForExport")]
            if ready:
                return ready
        elif r.status_code not in (404, 425, 429):
            raise OpusError(f"query failed {r.status_code}: {r.text[:300]}")
        time.sleep(every_s)
    raise OpusError("timed out waiting for Opus clip")


def download(uri: str, dest) -> None:
    if uri.startswith("gs://"):
        uri = "https://storage.googleapis.com/" + uri[len("gs://"):]
    with requests.get(uri, stream=True, timeout=300) as r:
        if r.status_code >= 300:
            raise OpusError(f"download failed {r.status_code}")
        with open(dest, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)


def render(video_id: str, start: float, end: float, lang: str, dest, brand_template_id: str = "") -> None:
    url = f"https://www.youtube.com/watch?v={video_id}"
    pid = create_project(url, start, end, lang, brand_template_id)
    log.info("Opus project %s for %s %.0f-%.0f", pid, video_id, start, end)
    clips = wait_for_clips(pid)
    # with skipCurate there should be one clip; take the longest if several
    clips.sort(key=lambda c: -(c.get("durationMs") or 0))
    download(clips[0]["uriForExport"], dest)
