"""Free rendering path: yt-dlp cut + faster-whisper captions + ffmpeg."""
import json
import logging
import subprocess
from pathlib import Path

import yt_dlp
from yt_dlp.utils import download_range_func

log = logging.getLogger(__name__)
_whisper = {}


def download_section(video_id: str, start: float, end: float, dest: Path) -> None:
    from .sources import _base_opts
    opts = {
        **_base_opts(),
        "format": "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
        "download_ranges": download_range_func(None, [(start, end)]),
        "force_keyframes_at_cuts": True,
        "merge_output_format": "mp4",
        "outtmpl": str(dest.with_suffix("")) + ".%(ext)s",
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([f"https://www.youtube.com/watch?v={video_id}"])
    if not dest.exists():
        found = list(dest.parent.glob(dest.stem + ".*"))
        if not found:
            raise RuntimeError("yt-dlp produced no file")
        found[0].rename(dest)


def transcribe_words(path: Path, lang: str, model_name: str = "small", device: str = "cpu") -> list:
    """Word-level timestamps: [[start, end, word], ...]"""
    from faster_whisper import WhisperModel  # imported lazily (heavy)

    key = (model_name, device)
    if key not in _whisper:
        _whisper[key] = WhisperModel(model_name, device=device,
                                     compute_type="int8" if device == "cpu" else "float16")
    segments, _ = _whisper[key].transcribe(str(path), language=lang, word_timestamps=True, vad_filter=True)
    words = []
    for seg in segments:
        for w in seg.words or []:
            if w.word.strip():
                words.append([round(w.start, 2), round(w.end, 2), w.word.strip()])
    return words


def save_words(words, path: Path):
    path.write_text(json.dumps(words, ensure_ascii=False), encoding="utf-8")


def load_words(path) -> list:
    if not path or not Path(path).exists():
        return []
    return json.loads(Path(path).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- captions (ASS)

def _ts(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _esc(text: str) -> str:
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\n", " ")


def caption_chunks(words, max_words=3, max_chars=18, gap=0.45):
    """Group words into short punchy caption chunks."""
    chunks, cur = [], []
    for w in words:
        if cur and (len(cur) >= max_words
                    or len(" ".join(x[2] for x in cur + [w])) > max_chars
                    or w[0] - cur[-1][1] > gap):
            chunks.append(cur)
            cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return [(c[0][0], c[-1][1], " ".join(x[2] for x in c)) for c in chunks]


LINUX_FONTS = {"Arial Black": "Noto Sans", "Nirmala UI": "Noto Sans Devanagari",
               "Segoe UI Black": "Noto Sans", "Arial": "Noto Sans"}


def build_ass(font: str, hook: str, context: str, hook_dur: float, total_dur: float,
              caption_events: list, uppercase: bool) -> str:
    import sys
    if not sys.platform.startswith("win"):
        font = LINUX_FONTS.get(font, font)
    head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Hook,{font},74,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,3,18,0,8,70,70,230,1
Style: Context,{font},44,&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,4,2,8,80,80,200,1
Style: Cap,{font},86,&H0000F0FF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,7,3,2,60,60,560,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ev = []
    if hook:
        ev.append(f"Dialogue: 2,{_ts(0)},{_ts(hook_dur)},Hook,,0,0,0,,{_esc(hook)}")
    if context:
        ev.append(f"Dialogue: 1,{_ts(hook_dur if hook else 0)},{_ts(total_dur)},Context,,0,0,0,,{_esc(context)}")
    for s, e, t in caption_events:
        t = t.upper() if uppercase else t
        ev.append(f"Dialogue: 0,{_ts(s)},{_ts(e)},Cap,,0,0,0,,{_esc(t)}")
    return head + "\n".join(ev) + "\n"


def timeline_captions(words, clip_dur, teaser):
    """Map word times (relative to clip start) onto the output timeline (teaser + clip)."""
    chunks = caption_chunks(words)
    events = []
    offset = 0.0
    if teaser:
        t0, t1 = teaser
        offset = t1 - t0
        for s, e, t in chunks:
            if s >= t0 and s < t1:
                events.append((s - t0, min(e, t1) - t0, t))
    for s, e, t in chunks:
        if s < clip_dur:
            events.append((s + offset, min(e, clip_dur) + offset, t))
    return events


# ---------------------------------------------------------------- ffmpeg

def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return float(out)


def finish(src: Path, dest: Path, layout: str, teaser, ass_text: str) -> None:
    """teaser = (t0, t1) seconds relative to src start, or None.
    layout: blur | crop | none (src already vertical)."""
    work = src.parent
    (work / "overlay.ass").write_text(ass_text, encoding="utf-8")

    parts = []
    if teaser:
        t0, t1 = teaser
        parts.append("[0:v]split[v1][v2];[0:a]asplit[a1][a2];"
                     f"[v1]trim=start={t0}:end={t1},setpts=PTS-STARTPTS[tv];"
                     f"[a1]atrim=start={t0}:end={t1},asetpts=PTS-STARTPTS[ta];"
                     "[v2]setpts=PTS-STARTPTS[mv];[a2]asetpts=PTS-STARTPTS[ma];"
                     "[tv][ta][mv][ma]concat=n=2:v=1:a=1[cv][ca]")
    else:
        parts.append("[0:v]null[cv];[0:a]anull[ca]")

    if layout == "blur":
        parts.append("[cv]split[b][f];"
                     "[b]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2[bg];"
                     "[f]scale=1080:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2[lv]")
    elif layout == "crop":
        parts.append("[cv]scale=-2:1920,crop=1080:1920[lv]")
    else:
        parts.append("[cv]scale=1080:1920:force_original_aspect_ratio=decrease,"
                     "pad=1080:1920:(ow-iw)/2:(oh-ih)/2[lv]")
    parts.append("[lv]ass=overlay.ass,fps=30,format=yuv420p[outv]")

    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src.name,
           "-filter_complex", ";".join(parts),
           "-map", "[outv]", "-map", "[ca]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-c:a", "aac", "-b:a", "160k", "-ar", "44100",
           "-movflags", "+faststart", dest.name]
    res = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + res.stderr[-800:])
