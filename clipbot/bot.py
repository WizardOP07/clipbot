"""Telegram bot: sends clips for review, takes Approve/Reject/New hook taps, runs the schedules."""
import asyncio
import logging
import os

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

from . import db, opus, picker, pipeline, render

log = logging.getLogger(__name__)
STATE = {"scanning": False}


def _owner(update: Update) -> bool:
    return str(update.effective_chat.id) == os.getenv("TELEGRAM_CHAT_ID", "").strip()


def _fmt(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def _review_text(cfg, clip) -> str:
    acc = cfg.accounts[clip["account"]]
    return (
        f"🎬 Clip #{clip['id']} · {acc.label}\n"
        f"Hook: {clip['hook']}\n"
        f"Title: {clip['title']}\n"
        f"Context: {clip['context']}\n"
        f"From: {clip['video_title']} ({clip['channel']}) {_fmt(clip['start'])}–{_fmt(clip['end'])}\n"
        f"Score {clip['score']:.0f}/10 · {clip['reason']}\n"
        f"Made with: {clip['engine']}"
    )[:1000]


def _buttons(clip_id):
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Approve", callback_data=f"ok:{clip_id}"),
        InlineKeyboardButton("❌ Reject", callback_data=f"no:{clip_id}"),
        InlineKeyboardButton("🔁 New hook", callback_data=f"hook:{clip_id}"),
    ]])


async def send_for_review(app: Application, cfg, clip_id: int):
    clip = db.get_clip(clip_id)
    chat = os.getenv("TELEGRAM_CHAT_ID")
    try:
        with open(clip["final_path"], "rb") as f:
            await app.bot.send_video(chat, video=f, caption=_review_text(cfg, clip),
                                     reply_markup=_buttons(clip_id), supports_streaming=True,
                                     read_timeout=180, write_timeout=180)
    except Exception as e:
        log.warning("Could not send video %s: %s", clip_id, e)
        await app.bot.send_message(chat, _review_text(cfg, clip) +
                                   f"\n\n(Video too big for Telegram, open it on the laptop: {clip['final_path']})",
                                   reply_markup=_buttons(clip_id))


# ------------------------------------------------------------------ jobs

async def scan_job(context: ContextTypes.DEFAULT_TYPE):
    cfg = context.application.bot_data["cfg"]
    if STATE["scanning"]:
        return
    STATE["scanning"] = True
    try:
        for acc in cfg.accounts.values():
            ids = await asyncio.to_thread(pipeline.scan_account, cfg, acc)
            for cid in ids:
                await send_for_review(context.application, cfg, cid)
    except Exception:
        log.exception("scan failed")
    finally:
        STATE["scanning"] = False


async def post_job(context: ContextTypes.DEFAULT_TYPE):
    cfg = context.application.bot_data["cfg"]
    chat = os.getenv("TELEGRAM_CHAT_ID")
    for acc in cfg.accounts.values():
        try:
            out = await asyncio.to_thread(pipeline.post_due, cfg, acc)
        except Exception as e:
            log.exception("post failed")
            await context.bot.send_message(chat, f"⚠️ Posting failed for {acc.label}: {e}")
            continue
        if not out:
            continue
        clip, results = out
        lines = [f"📤 Posted clip #{clip['id']} ({acc.label}): {clip['title']}"]
        for p, (st, val) in results.items():
            lines.append(f"{'✅' if st == 'ok' else '⚠️'} {p}: {val}")
        lines.append("Submit these links to your campaigns (Vyro / Content Rewards) if the source creator has one.")
        await context.bot.send_message(chat, "\n".join(lines), disable_web_page_preview=True)


# ------------------------------------------------------------------ handlers

async def on_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _owner(update):
        return
    cfg = context.application.bot_data["cfg"]
    q = update.callback_query
    await q.answer()
    action, cid = q.data.split(":")
    cid = int(cid)
    clip = db.get_clip(cid)
    if not clip:
        return
    acc = cfg.accounts[clip["account"]]

    if action == "ok":
        db.update_clip(cid, status="approved", approved_at=db.now())
        await q.edit_message_reply_markup(None)
        await q.message.reply_text(f"✅ #{cid} approved. It goes out at the next slot ({', '.join(acc.post_times)} IST).")
    elif action == "no":
        db.update_clip(cid, status="rejected")
        await q.edit_message_reply_markup(None)
        await q.message.reply_text(f"❌ #{cid} rejected.")
    elif action == "hook":
        await q.message.reply_text(f"🔁 Writing a new hook for #{cid}…")
        new = await asyncio.to_thread(picker.new_hook, acc, clip)
        if not new:
            await q.message.reply_text("Claude didn't return a usable hook, try again.")
            return
        db.update_clip(cid, hook=new.get("hook", clip["hook"]), title=new.get("title", clip["title"])[:95],
                       caption=new.get("caption", clip["caption"]))
        await asyncio.to_thread(render.apply_overlay, acc, cid)
        await q.edit_message_reply_markup(None)
        await send_for_review(context.application, cfg, cid)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Your chat id is {update.effective_chat.id}. Put it in .env as TELEGRAM_CHAT_ID.\n"
        "Commands: /scan (look for new videos now), /queue, /stats")


async def cmd_scan(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _owner(update):
        return
    await update.message.reply_text("🔎 Scanning sources… clips will arrive here when rendered.")
    context.application.job_queue.run_once(scan_job, 1)


async def cmd_queue(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _owner(update):
        return
    rows = db.all_("SELECT id, account, title FROM clips WHERE status='approved' ORDER BY account, score DESC")
    review = db.one("SELECT COUNT(*) c FROM clips WHERE status='review'")["c"]
    text = "\n".join(f"#{r['id']} [{r['account']}] {r['title']}" for r in rows) or "Nothing approved yet."
    await update.message.reply_text(f"Approved, waiting to post:\n{text}\n\nWaiting for your review: {review}")


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not _owner(update):
        return
    rows = db.all_("SELECT account, status, COUNT(*) c FROM clips GROUP BY account, status")
    lines = [f"{r['account']}: {r['status']} {r['c']}" for r in rows] or ["No clips yet."]
    lines.append(f"OpusClip clips used this month: {opus.used_this_month()}")
    await update.message.reply_text("\n".join(lines))


def build(cfg) -> Application:
    app = Application.builder().token(os.getenv("TELEGRAM_BOT_TOKEN")).build()
    app.bot_data["cfg"] = cfg
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("scan", cmd_scan))
    app.add_handler(CommandHandler("queue", cmd_queue))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CallbackQueryHandler(on_button))
    hours = float(cfg.get("scan_every_hours", default=3))
    app.job_queue.run_repeating(scan_job, interval=hours * 3600, first=20)
    app.job_queue.run_repeating(post_job, interval=300, first=60)
    app.job_queue.run_repeating(cleanup_job, interval=24 * 3600, first=600)
    return app


async def cleanup_job(context: ContextTypes.DEFAULT_TYPE):
    cfg = context.application.bot_data["cfg"]
    n = await asyncio.to_thread(pipeline.cleanup, int(cfg.get("keep_clip_files_days", default=10)))
    if n:
        log.info("Cleaned up %d old clip folders", n)
