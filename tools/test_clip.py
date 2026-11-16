"""Dry run on one video without posting anything:

    python tools\\test_clip.py chess_en https://www.youtube.com/watch?v=VIDEO_ID

Picks moments with Claude, renders the best one, and prints where the file is.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import logging  # noqa: E402

from clipbot import config, db, picker, render, sources  # noqa: E402


def main():
    logging.basicConfig(level=logging.INFO)
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python tools\\test_clip.py <account_key> <youtube_url>")
    cfg = config.load()
    picker.set_model(cfg.get("claude_model", default="claude-sonnet-5-5"))
    acc = cfg.accounts[sys.argv[1]]
    vid = re.search(r"(?:v=|youtu\.be/|shorts/)([\w-]{11})", sys.argv[2]).group(1)
    info = sources.video_info(vid) or {}
    cues = sources.transcript(vid, acc.language)
    print(f"Transcript lines: {len(cues)}")
    moments = picker.pick_moments(acc, info.get("title", ""), info.get("channel", ""),
                                  sources.transcript_for_prompt(cues), 3)
    for m in moments:
        print(f"- {m['score']:.0f}/10 {m['start']:.0f}-{m['end']:.0f}s  hook: {m['hook']}  | {m['reason']}")
    if not moments:
        return
    m = moments[0]
    cid = db.add_clip(account=acc.key, video_id=vid, video_title=info.get("title", ""),
                      channel=info.get("channel", ""), start=m["start"], end=m["end"],
                      teaser_start=m["teaser_start"], teaser_end=m["teaser_end"], hook=m["hook"],
                      context=m["context"], title=m["title"], caption=m["caption"],
                      hashtags=acc.hashtags, score=m["score"], reason=m["reason"], status="test")
    print("Rendered:", render.render_clip(cfg, acc, cid))


if __name__ == "__main__":
    main()
