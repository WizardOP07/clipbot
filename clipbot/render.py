"""Turn a picked moment into a finished vertical clip. OpusClip first, free local tools as fallback."""
import logging
from pathlib import Path

from . import db, local_render, opus
from .config import CLIPS_DIR

log = logging.getLogger(__name__)
HOOK_SECONDS = 3.2


def clip_dir(clip_id: int) -> Path:
    d = CLIPS_DIR / f"clip_{clip_id:05d}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def render_clip(cfg, account, clip_id: int) -> Path:
    clip = db.get_clip(clip_id)
    d = clip_dir(clip_id)
    base = d / "base.mp4"
    engine = None

    if opus.available(cfg):
        try:
            opus.render(clip["video_id"], clip["start"], clip["end"], account.language, base,
                        cfg.get("opus", "brand_template_id", default=""))
            engine = "opus"
        except Exception as e:
            log.warning("Opus failed for clip %s, using local render: %s", clip_id, e)
            base.unlink(missing_ok=True)

    words_path = d / "words.json"
    if engine is None and not cfg.get("local_render", "enabled", default=True):
        raise RuntimeError("OpusClip unavailable and local rendering is disabled (local_render.enabled: false)")
    if engine is None:
        local_render.download_section(clip["video_id"], clip["start"], clip["end"], base)
        words = local_render.transcribe_words(
            base, account.language,
            cfg.get("local_render", "whisper_model", default="small"),
            cfg.get("local_render", "device", default="cpu"),
        )
        local_render.save_words(words, words_path)
        engine = "local"

    db.update_clip(clip_id, engine=engine, raw_path=str(base),
                   words_path=str(words_path) if words_path.exists() else None)
    return apply_overlay(account, clip_id)


def apply_overlay(account, clip_id: int) -> Path:
    """(Re)build hook/context/captions + teaser on top of the base clip. Cheap: no re-download."""
    clip = db.get_clip(clip_id)
    base = Path(clip["raw_path"])
    final = base.parent / "final.mp4"
    dur = local_render.probe_duration(base)

    teaser = None
    if clip["teaser_start"] is not None and clip["teaser_end"] is not None:
        t0 = clip["teaser_start"] - clip["start"]
        t1 = clip["teaser_end"] - clip["start"]
        if 0 <= t0 < t1 <= dur:
            teaser = (round(t0, 2), round(t1, 2))
    teaser_len = (teaser[1] - teaser[0]) if teaser else 0
    total = dur + teaser_len

    if clip["engine"] == "local":
        events = local_render.timeline_captions(local_render.load_words(clip["words_path"]), dur, teaser)
        layout = account.layout
    else:  # Opus already burned captions and reframed to 9:16
        events = []
        layout = "none"

    ass = local_render.build_ass(
        font=account.caption_font, hook=clip["hook"], context=clip["context"],
        hook_dur=max(HOOK_SECONDS, teaser_len), total_dur=total,
        caption_events=events, uppercase=account.language == "en",
    )
    local_render.finish(base, final, layout, teaser, ass)
    db.update_clip(clip_id, final_path=str(final))
    return final
