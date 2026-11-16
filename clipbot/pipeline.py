"""Scan sources -> pick moments with Claude -> render clips. Also the posting step."""
import csv
import logging
from datetime import datetime, timedelta

from . import db, picker, render, sources
from .config import DATA
from .publish import meta, youtube

log = logging.getLogger(__name__)


# ------------------------------------------------------------------ scanning

def scan_account(cfg, account) -> list[int]:
    """Returns ids of clips that are rendered and ready for review."""
    ready = []
    remaining = account.clips_per_day - db.clips_sent_today(account.key)
    if remaining <= 0:
        return ready

    for handle in account.sources:
        if remaining <= 0:
            break
        vids = sources.latest_videos(handle, n=5)
        init_key = f"init_{account.key}_{handle}"
        if not db.kv_get(init_key):
            # first time we see this channel: ignore the back catalogue except the newest upload
            for v in vids[1:]:
                db.add_video(account.key, v["id"], v["title"], v["channel"], "backlog")
            db.kv_set(init_key, "1")
            vids = vids[:1]

        for v in vids:
            if remaining <= 0:
                break
            if db.video_seen(account.key, v["id"]):
                continue
            status, new_ids = process_video(cfg, account, v, remaining)
            db.add_video(account.key, v["id"], v["title"], v["channel"], status)
            ready += new_ids
            remaining -= len(new_ids)
    return ready


def process_video(cfg, account, v, max_moments) -> tuple[str, list[int]]:
    title = v["title"]
    if account.topic_filter and not any(k.lower() in title.lower() for k in account.topic_filter):
        return "filtered", []

    info = sources.video_info(v["id"])
    if not info:
        return "no_info", []
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        return "live", []
    minutes = (info.get("duration") or 0) / 60
    if minutes < cfg.get("min_source_minutes", default=4) or minutes > cfg.get("max_source_minutes", default=240):
        return "length", []

    cues = sources.transcript(v["id"], account.language)
    if not cues:
        return "no_transcript", []

    moments = picker.pick_moments(account, title, v["channel"],
                                  sources.transcript_for_prompt(cues), min(max_moments, 3))
    if not moments:
        return "no_moments", []

    ids = []
    for m in moments:
        cid = db.add_clip(account=account.key, video_id=v["id"], video_title=title, channel=v["channel"],
                          start=m["start"], end=m["end"], teaser_start=m["teaser_start"],
                          teaser_end=m["teaser_end"], hook=m["hook"], context=m["context"],
                          title=m["title"], caption=m["caption"], hashtags=account.hashtags,
                          score=m["score"], reason=m["reason"], status="rendering")
        try:
            render.render_clip(cfg, account, cid)
            db.update_clip(cid, status="review")
            ids.append(cid)
        except Exception as e:
            log.exception("Render failed for clip %s", cid)
            db.update_clip(cid, status="failed", error=str(e)[:500])
    return "clipped", ids


# ------------------------------------------------------------------ posting

def due_slot(account, now: datetime):
    """Most recent posting slot today that has passed (within the last 3 hours), else None."""
    best = None
    for t in account.post_times:
        h, m = map(int, t.split(":"))
        slot = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if slot <= now and now - slot <= timedelta(hours=3):
            best = slot if best is None or slot > best else best
    return best


def post_due(cfg, account, now: datetime | None = None):
    """Post one approved clip if a slot is due. Returns (clip_row, results) or None."""
    now = now or datetime.now()
    slot = due_slot(account, now)
    if not slot:
        return None
    last = db.kv_get(f"last_post_{account.key}")
    if last and datetime.fromisoformat(last) >= slot:
        return None
    clip = db.one("SELECT * FROM clips WHERE account=? AND status='approved' "
                  "ORDER BY score DESC, approved_at ASC LIMIT 1", (account.key,))
    if not clip:
        return None

    title = clip["title"]
    text = f"{clip['caption']}\n\n{clip['hashtags']}".strip()
    credit = f"\n\nCredit: {clip['channel']} (full video: https://youtu.be/{clip['video_id']})"
    results = {}
    jobs = {
        "youtube": lambda: youtube.upload(account, clip["final_path"], title, text + credit + "\n#Shorts"),
        "instagram": lambda: meta.instagram_reel(account, clip["final_path"], text + credit),
        "facebook": lambda: meta.facebook_reel(account, clip["final_path"], text + credit),
    }
    for platform, fn in jobs.items():
        if not account.platforms.get(platform):
            continue
        try:
            url = fn()
            results[platform] = ("ok", url)
            db.q("INSERT INTO posts(clip_id,platform,url,posted_at) VALUES (?,?,?,?)",
                 (clip["id"], platform, url, db.now()))
            _log_csv(account, clip, platform, url)
        except Exception as e:
            log.exception("%s upload failed", platform)
            results[platform] = ("error", str(e)[:300])

    if any(r[0] == "ok" for r in results.values()):
        db.update_clip(clip["id"], status="posted", posted_at=db.now())
    db.kv_set(f"last_post_{account.key}", now.isoformat(timespec="seconds"))
    return clip, results


def cleanup(days: int = 10) -> int:
    """Delete video files of clips that were posted/rejected/failed more than `days` ago (keeps the DB rows)."""
    import shutil
    from pathlib import Path
    cutoff = (datetime.now() - timedelta(days=days)).isoformat()
    rows = db.all_("SELECT id, raw_path FROM clips WHERE status IN ('posted','rejected','failed','test') "
                   "AND created_at < ? AND raw_path IS NOT NULL", (cutoff,))
    n = 0
    for r in rows:
        d = Path(r["raw_path"]).parent
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
            n += 1
        db.update_clip(r["id"], raw_path=None, final_path=None)
    return n


def _log_csv(account, clip, platform, url):
    path = DATA / "posted.csv"
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["posted_at", "account", "platform", "url", "title", "source_video", "clip_id"])
        w.writerow([db.now(), account.key, platform, url, clip["title"],
                    f"https://youtu.be/{clip['video_id']}", clip["id"]])
