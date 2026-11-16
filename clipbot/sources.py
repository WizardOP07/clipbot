"""Find new videos on source channels and get their transcripts (via yt-dlp)."""
import logging
import re
import tempfile
from pathlib import Path

import yt_dlp

log = logging.getLogger(__name__)

def _base_opts() -> dict:
    """Common yt-dlp options. On a VPS YouTube often blocks datacenter IPs ("confirm you're not a
    bot"); a cookies.txt exported from a logged-in browser (YTDLP_COOKIES in .env) fixes that."""
    import os
    o = {"quiet": True, "no_warnings": True, "noprogress": True}
    cookies = os.getenv("YTDLP_COOKIES", "").strip()
    if cookies and os.path.exists(cookies):
        o["cookiefile"] = cookies
    return o





def latest_videos(handle: str, n: int = 5) -> list[dict]:
    """Return [{id, title}] for the newest uploads of a channel handle like '@GothamChess'."""
    url = f"https://www.youtube.com/{handle.strip()}/videos"
    opts = {**_base_opts(), "extract_flat": True, "playlistend": n}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:  # bad handle, network, etc.
        log.warning("Could not list %s: %s", handle, e)
        return []
    out = []
    for e in info.get("entries") or []:
        if e and e.get("id"):
            out.append({"id": e["id"], "title": e.get("title") or "", "channel": info.get("channel") or handle})
    return out


def video_info(video_id: str) -> dict | None:
    try:
        with yt_dlp.YoutubeDL(_base_opts()) as ydl:
            return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False)
    except Exception as e:
        log.warning("No info for %s: %s", video_id, e)
        return None


def transcript(video_id: str, lang: str) -> list[tuple[float, float, str]]:
    """Download YouTube subtitles (manual first, then auto) and return [(start, end, text)]."""
    langs = [lang, f"{lang}-orig", f"{lang}.*", "en", "en-orig"]
    with tempfile.TemporaryDirectory() as tmp:
        opts = {
            **_base_opts(),
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": langs,
            "subtitlesformat": "vtt",
            "outtmpl": str(Path(tmp) / "%(id)s.%(ext)s"),
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
        except Exception as e:
            log.warning("Subtitle download failed for %s: %s", video_id, e)
            return []
        files = sorted(Path(tmp).glob("*.vtt"))
        if not files:
            return []
        # prefer the requested language
        files.sort(key=lambda p: (f".{lang}" not in p.name, p.name))
        return parse_vtt(files[0].read_text(encoding="utf-8", errors="ignore"))


_TS = re.compile(r"(\d+):(\d\d):(\d\d)[.,](\d{3})")


def _sec(ts: str) -> float:
    h, m, s, ms = map(int, _TS.match(ts).groups())
    return h * 3600 + m * 60 + s + ms / 1000


def parse_vtt(text: str) -> list[tuple[float, float, str]]:
    """Parse WebVTT, removing the rolling duplicates YouTube auto-captions produce."""
    cues = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i]
        if "-->" in line:
            a, b = [x.strip().split(" ")[0] for x in line.split("-->")]
            if not (_TS.match(a) and _TS.match(b)):
                i += 1
                continue
            start, end = _sec(a), _sec(b)
            i += 1
            body = []
            while i < len(lines) and lines[i].strip():
                body.append(lines[i])
                i += 1
            txt = re.sub(r"<[^>]+>", "", " ".join(body))
            txt = re.sub(r"\s+", " ", txt).strip()
            if txt:
                cues.append((start, end, txt))
        i += 1

    # De-duplicate rolling captions: keep only text not already at the end of the previous cue.
    out = []
    prev = ""
    for s, e, t in cues:
        if t == prev:
            continue
        if prev and t.startswith(prev):
            new = t[len(prev):].strip()
        elif out and out[-1][2] and t in out[-1][2]:
            new = ""
        else:
            # handle 2-line rolling: drop the first line if it equals previous last line
            new = t
            for k in range(min(len(prev), len(t)), 0, -1):
                if prev.endswith(t[:k]) and k > 10:
                    new = t[k:].strip()
                    break
        prev = t
        if new:
            out.append((s, e, new))
    return out


def transcript_for_prompt(cues, chunk_seconds: int = 15) -> str:
    """Group cues into ~15s lines like '[12:34] text' so Claude can give timestamps."""
    lines, buf, buf_start = [], [], None
    for s, e, t in cues:
        if buf_start is None:
            buf_start = s
        buf.append(t)
        if s - buf_start >= chunk_seconds:
            lines.append(f"[{_fmt(buf_start)}] {' '.join(buf)}")
            buf, buf_start = [], None
    if buf:
        lines.append(f"[{_fmt(buf_start)}] {' '.join(buf)}")
    return "\n".join(lines)


def _fmt(sec: float) -> str:
    sec = int(sec)
    h, m, s = sec // 3600, (sec % 3600) // 60, sec % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_ts(ts) -> float:
    """'1:02:03' / '12:34' / 754 -> seconds."""
    if isinstance(ts, (int, float)):
        return float(ts)
    parts = [float(p) for p in str(ts).strip().split(":")]
    sec = 0.0
    for p in parts:
        sec = sec * 60 + p
    return sec
