"""Claude reads the transcript and picks the moments worth clipping."""
import json
import logging
import os
import re

from anthropic import Anthropic

from .sources import parse_ts

log = logging.getLogger(__name__)
_client = None


def client():
    global _client
    if _client is None:
        _client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
    return _client


SYSTEM = """You are the editor of a short-form clip channel. Your only job is finding moments
that make a stranger stop scrolling and watch to the end, then packaging them.

Rules for picking a moment:
- It must make sense on its own to someone who has never seen this creator.
- It must have a payoff: a reveal, a twist, a punchline, a strong opinion, a blunder, a brilliant move,
  an emotional peak. No payoff = no clip.
- Length {min_len}-{max_len} seconds. Start right before the action, not at a greeting or setup chatter.
  End right after the payoff lands (a reaction is fine), never mid-sentence.
- "teaser": optionally pick 1.5-3 seconds INSIDE the moment (usually the payoff line or loudest reaction)
  that will be played first as a cold open before the clip starts. Use it when the clip's own first
  2 seconds are not gripping.
- Be strict. Returning zero moments is better than returning weak ones. Score honestly (1-10);
  only include moments scoring 7 or more.
- Never pick content that is hateful, sexual, or misleading, and never cut a quote so it changes
  its meaning.

Packaging:
- "hook": on-screen text for the first seconds, max 8 words, creates curiosity, no clickbait lies.
- "context": one short line that tells a stranger the stakes (who / what is happening), max 12 words.
- "title": YouTube Shorts title, max 70 characters.
- "caption": 1-2 sentence Instagram/Facebook caption ending with a question that invites comments.
Language: {language_rule}

Channel niche:
{niche}

Answer with JSON only, no prose:
{{"relevant": true/false, "moments": [{{"start": "m:ss", "end": "m:ss", "teaser_start": "m:ss" or null,
"teaser_end": "m:ss" or null, "hook": "...", "context": "...", "title": "...", "caption": "...",
"score": 8, "reason": "why this works in one line"}}]}}"""

LANG_RULES = {
    "en": "English.",
    "hi": "Hook, title and caption in natural Hinglish written in Roman script (how Indian students "
          "actually type), context line in Hinglish too.",
}


def pick_moments(account, video_title: str, channel: str, transcript_text: str, max_moments: int) -> list[dict]:
    system = SYSTEM.format(
        min_len=20,
        max_len=account.max_clip_seconds,
        language_rule=LANG_RULES.get(account.language, "Same language as the video."),
        niche=account.niche.strip(),
    )
    user = (
        f"Video: {video_title}\nChannel: {channel}\n"
        f"Pick up to {max_moments} moments. If this video does not fit the channel niche, "
        f'return {{"relevant": false, "moments": []}}.\n\nTranscript:\n{transcript_text}'
    )
    data = _json(complete(system, user, 4000))
    if not data or not data.get("relevant", True):
        return []
    out = []
    for m in data.get("moments", []):
        try:
            start, end = parse_ts(m["start"]), parse_ts(m["end"])
        except Exception:
            continue
        if end - start < 10:
            continue
        end = min(end, start + account.max_clip_seconds)
        ts, te = m.get("teaser_start"), m.get("teaser_end")
        ts = parse_ts(ts) if ts else None
        te = parse_ts(te) if te else None
        if ts is not None and te is not None and not (start <= ts < te <= end and te - ts <= 4):
            ts = te = None
        out.append({
            "start": start, "end": end, "teaser_start": ts, "teaser_end": te,
            "hook": (m.get("hook") or "").strip(), "context": (m.get("context") or "").strip(),
            "title": (m.get("title") or video_title)[:95], "caption": (m.get("caption") or "").strip(),
            "score": float(m.get("score") or 0), "reason": m.get("reason", ""),
        })
    out.sort(key=lambda x: -x["score"])
    return [m for m in out if m["score"] >= 7][:max_moments]


def new_hook(account, clip) -> dict | None:
    """Ask Claude for a different hook/title for an existing clip."""
    prompt = (
        f"This clip's hook didn't land. Old hook: \"{clip['hook']}\". Old title: \"{clip['title']}\".\n"
        f"Context: {clip['context']}\nWhy the clip works: {clip['reason']}\n"
        f"Language: {LANG_RULES.get(account.language, '')}\n"
        'Write a sharper, different angle. JSON only: {"hook": "...", "title": "...", "caption": "..."}'
    )
    return _json(complete("", prompt, 500))


def backend() -> str:
    """'api' if an Anthropic API key is set, else 'claude-code' (uses your Claude subscription)."""
    return "api" if os.getenv("ANTHROPIC_API_KEY", "").strip() else "claude-code"


def claude_bin() -> str | None:
    import shutil
    from pathlib import Path
    for c in (os.getenv("CLAUDE_BIN", "").strip(), shutil.which("claude"),
              str(Path.home() / ".local" / "bin" / "claude")):
        if c and Path(c).exists():
            return c
    return None


def complete(system: str, user: str, max_tokens: int) -> str:
    if backend() == "api":
        resp = client().messages.create(
            model=_MODEL["value"], max_tokens=max_tokens,
            **({"system": system} if system else {}),
            messages=[{"role": "user", "content": user}],
        )
        return resp.content[0].text

    # No API key: run Claude Code in print mode with your logged-in Claude account.
    # The full brief + transcript goes in on stdin (too long for a command-line argument).
    import subprocess
    exe = claude_bin()
    if not exe:
        raise RuntimeError("No ANTHROPIC_API_KEY and Claude Code not found. Install Claude Code and log in, "
                           "or set CLAUDE_BIN in .env")
    brief = (f"INSTRUCTIONS:\n{system}\n\n" if system else "") + f"TASK:\n{user}"
    res = subprocess.run(
        [exe, "-p", "Do the task described in the input. Do not use any tools. "
                    "Reply with the JSON only.", "--output-format", "json"],
        input=brief, capture_output=True, text=True, encoding="utf-8", timeout=600,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Claude Code failed: {(res.stderr or res.stdout)[-400:]}")
    try:
        out = json.loads(res.stdout)
        if out.get("is_error"):
            raise RuntimeError(f"Claude Code error: {str(out.get('result'))[:300]}")
        return out.get("result") or ""
    except json.JSONDecodeError:
        return res.stdout


_MODEL = {"value": "claude-sonnet-5-5"}


def set_model(name: str):
    if name:
        _MODEL["value"] = name


def account_model(_account) -> str:
    return _MODEL["value"]


def _json(text: str):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text, flags=re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                pass
    log.warning("Claude returned non-JSON: %s", text[:300])
    return None
