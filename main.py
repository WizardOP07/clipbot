"""ClipBot entry point:  python main.py"""
import logging
import os
import sys
import time

from clipbot import bot, config, picker


def main():
    cfg = config.load()
    # Posting slots are in India time. On a Linux server (usually UTC) switch the process clock.
    if hasattr(time, "tzset"):
        os.environ["TZ"] = cfg.get("timezone", default="Asia/Kolkata")
        time.tzset()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(config.DATA / "clipbot.log", encoding="utf-8")],
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if not os.getenv("TELEGRAM_BOT_TOKEN"):
        raise SystemExit("Missing in .env: TELEGRAM_BOT_TOKEN")
    if picker.backend() == "api":
        print("Claude: using ANTHROPIC_API_KEY (API credits)")
    elif picker.claude_bin():
        print(f"Claude: no API key, using Claude Code with your Claude account ({picker.claude_bin()})")
    else:
        raise SystemExit("Set ANTHROPIC_API_KEY in .env, or install Claude Code and log in (see README).")
    if not os.getenv("TELEGRAM_CHAT_ID"):
        print("TELEGRAM_CHAT_ID not set yet: open your bot in Telegram, send /start, "
              "copy the chat id into .env, then restart.")
    picker.set_model(cfg.get("claude_model", default="claude-sonnet-5-5"))
    app = bot.build(cfg)
    print("ClipBot running. Keep this window open. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
