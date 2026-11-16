"""Instagram Reels + Facebook Reels via the Meta Graph API (direct file upload, no public URL needed)."""
import os
import time
from pathlib import Path

import requests


def _v():
    return os.getenv("META_GRAPH_VERSION", "v23.0")


def _check(r):
    if r.status_code >= 300:
        raise RuntimeError(f"Meta API {r.status_code}: {r.text[:400]}")
    return r.json()


def instagram_reel(account, path: str, caption: str) -> str:
    ig_user = account.env("IG_USER_ID")
    token = account.env("IG_TOKEN")
    if not (ig_user and token):
        raise RuntimeError(f"Instagram not configured for {account.key} (.env)")
    g = f"https://graph.facebook.com/{_v()}"

    # 1) create a resumable Reels container
    c = _check(requests.post(f"{g}/{ig_user}/media", data={
        "media_type": "REELS", "upload_type": "resumable",
        "caption": caption[:2200], "share_to_feed": "true", "access_token": token,
    }, timeout=60))
    container = c["id"]

    # 2) upload the bytes
    size = Path(path).stat().st_size
    with open(path, "rb") as f:
        _check(requests.post(
            f"https://rupload.facebook.com/ig-api-upload/{_v()}/{container}",
            headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
            data=f, timeout=600,
        ))

    # 3) wait until Instagram finishes processing
    for _ in range(60):
        s = _check(requests.get(f"{g}/{container}", params={
            "fields": "status_code,status", "access_token": token}, timeout=30))
        if s.get("status_code") == "FINISHED":
            break
        if s.get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram processing error: {s.get('status')}")
        time.sleep(10)
    else:
        raise RuntimeError("Instagram processing timed out")

    # 4) publish
    p = _check(requests.post(f"{g}/{ig_user}/media_publish", data={
        "creation_id": container, "access_token": token}, timeout=60))
    try:
        link = _check(requests.get(f"{g}/{p['id']}", params={
            "fields": "permalink", "access_token": token}, timeout=30)).get("permalink")
    except Exception:
        link = None
    return link or f"instagram media {p['id']}"


def facebook_reel(account, path: str, description: str) -> str:
    page = account.env("FB_PAGE_ID")
    token = account.env("FB_PAGE_TOKEN")
    if not (page and token):
        raise RuntimeError(f"Facebook not configured for {account.key} (.env)")
    g = f"https://graph.facebook.com/{_v()}"

    start = _check(requests.post(f"{g}/{page}/video_reels", data={
        "upload_phase": "start", "access_token": token}, timeout=60))
    vid = start["video_id"]
    size = Path(path).stat().st_size
    with open(path, "rb") as f:
        _check(requests.post(
            f"https://rupload.facebook.com/video-upload/{_v()}/{vid}",
            headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)},
            data=f, timeout=600,
        ))
    _check(requests.post(f"{g}/{page}/video_reels", data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
        "description": description[:2200], "access_token": token,
    }, timeout=60))
    return f"https://www.facebook.com/reel/{vid}"
