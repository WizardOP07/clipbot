# ClipBot: automated clipping with Claude + OpusClip + Telegram approval

What it does, every few hours:

1. Checks your source YouTube channels for new uploads (chess for `chess_en`, Hindi study/career podcasts for `podcast_hi`).
2. Pulls the transcript and asks **Claude** to pick only the moments that work for strangers, with a hook, context line, title and caption. Weak videos are skipped.
3. Renders each moment as a vertical clip: **OpusClip first** (reframe + captions), and **free local tools** (yt-dlp + Whisper + ffmpeg) if Opus fails or your monthly Opus budget is used up. On top it adds the hook text, a one-line context and an optional 2-second cold-open teaser of the payoff.
4. Sends the clip to your **Telegram** with ✅ Approve · ❌ Reject · 🔁 New hook buttons.
5. Approved clips go out at the next posting slot to **YouTube Shorts, Instagram Reels and Facebook Reels**, then Telegram gives you the links (to submit to Vyro / Content Rewards campaigns). Every post is also logged in `data\posted.csv`.

Nothing is ever posted without your tap.

---

## 1. Install (one time, ~15 min)

1. Install **Python 3.11 or newer** from python.org. Tick "Add python.exe to PATH" during install.
2. Install **ffmpeg**: open PowerShell and run `winget install Gyan.FFmpeg`, then close and reopen PowerShell.
3. Unzip this folder somewhere like `C:\clipbot` and double-click **setup.bat**.

## 2. Keys and accounts

Open `.env` in Notepad and fill these in:

| What | Where to get it |
|---|---|
| `ANTHROPIC_API_KEY` | console.anthropic.com → API keys. Add some credit. |
| `TELEGRAM_BOT_TOKEN` | In Telegram, message **@BotFather** → `/newbot`. Copy the token. |
| `TELEGRAM_CHAT_ID` | Send `/start` to your new bot, then run `.venv\Scripts\python tools\telegram_chat_id.py` |
| `OPUS_API_KEY`, `OPUS_ORG_ID` | OpusClip dashboard (bottom-left). API needs a Pro, Max or Business plan. Leave empty to use only the free local renderer. |

### YouTube (once per channel)

1. Make two YouTube channels (one per account). Brand accounts under the same Google login are fine.
2. Go to console.cloud.google.com → new project → enable **YouTube Data API v3**.
3. OAuth consent screen → External → add yourself as a test user.
4. Credentials → Create credentials → OAuth client ID → **Desktop app** → download the JSON and save it as `secrets\client_secret.json`.
5. Run, and pick the right channel in the browser that opens:
   ```
   .venv\Scripts\python tools\auth_youtube.py chess_en
   .venv\Scripts\python tools\auth_youtube.py podcast_hi
   ```

Two YouTube limits to know:
- **Quota:** each upload uses 1,600 of the default 10,000 daily units, so about 6 uploads a day per Google project. That fits 2 accounts × 3 posts.
- **Unverified apps:** until your Google project passes YouTube's API audit, uploads can be locked to **Private**. Open the YouTube Studio app and switch them to Public (one tap), or apply for the audit in the Google Cloud console.

### Instagram + Facebook (once per account)

1. Switch each Instagram account to **Professional (Creator or Business)** and link it to a **Facebook Page**.
2. developers.facebook.com → My Apps → Create app (type **Business**) → add **Facebook Login for Business** and the **Instagram** product.
3. Tools → **Graph API Explorer** → select your app → "Get User Access Token" with these permissions:
   `instagram_basic, instagram_content_publish, pages_show_list, pages_read_engagement, pages_manage_posts, business_management`
4. Click the ⓘ next to the token → **Open in Access Token Tool** → **Extend Access Token** (long-lived).
5. With that long-lived token, run `me/accounts` in the Explorer. Each Page shows an `id` and an `access_token`. A Page token made from a long-lived user token does not expire.
   - `..._FB_PAGE_ID` = page id, `..._FB_PAGE_TOKEN` = that page access_token
6. Run `{page-id}?fields=instagram_business_account` → that id is `..._IG_USER_ID`. Use the same page token for `..._IG_TOKEN`.

The app can stay in Development mode. It only posts to your own accounts.

## 3. Test before going live

```
.venv\Scripts\python tools\test_clip.py chess_en https://www.youtube.com/watch?v=SOME_VIDEO
```
It prints Claude's picks and renders the best one into `data\clips\...\final.mp4`. Nothing gets posted.

## 4. Run it

Double-click **start.bat** and leave the window open. In Telegram you can use:
- `/scan`: look for new videos right now
- `/queue`: what's approved and waiting
- `/stats`: counts, plus OpusClip clips used this month

**Start automatically with Windows:** press `Win+R`, type `shell:startup`, and put a shortcut to `start.bat` in that folder.

**Posting needs the laptop on.** The chess account's US-evening slots are 05:30–07:30 IST. Settings → System → Power → set "When plugged in, put my device to sleep after" to **Never**. If the laptop was off, the bot posts the missed clip when it wakes, but only within 3 hours of the slot; otherwise it waits for the next slot. Moving the same folder to a cheap VPS later needs no code changes.

## 4b. Run it on your VPS instead (always on, next to BotixDigital)

The bot opens **no ports** and needs no domain or nginx changes. It only makes outgoing connections (the Telegram bot uses polling), so it can't clash with your store's web server.

1. **Make the YouTube tokens on your laptop first.** Google sign-in needs a browser. Do steps 1–2 above on Windows (setup.bat, then `tools\auth_youtube.py` for each account), then copy `secrets\youtube_chess_en.json` and `secrets\youtube_podcast_hi.json` to the server:
   ```
   scp secrets\youtube_*.json root@YOUR_SERVER_IP:/tmp/
   ```
2. **Upload and install** (Ubuntu/Debian):
   ```
   scp clipbot.zip root@YOUR_SERVER_IP:~
   ssh root@YOUR_SERVER_IP
   apt install -y unzip && unzip clipbot.zip && cd clipbot
   sudo bash deploy/setup_server.sh
   sudo mv /tmp/youtube_*.json /opt/clipbot/secrets/ && sudo chown clipbot: /opt/clipbot/secrets/*
   ```
3. Fill in `/opt/clipbot/.env` and `/opt/clipbot/config.yaml` (`sudo nano ...`). If the server has under ~2.5 GB RAM, set `local_render: enabled: false` so only OpusClip renders. Whisper alone needs about 1 GB.
4. Start it: `sudo systemctl start clipbot`. Watch the logs with `sudo journalctl -u clipbot -f`. Restart after config changes with `sudo systemctl restart clipbot`.

**How it protects your store:**
- It runs as its own `clipbot` user with no access to your store's files.
- It gets low CPU and disk priority, so when BotixDigital needs the CPU, the bot waits.
- It has a hard 700 MB memory cap: if it goes over, only ClipBot gets restarted, never the store.
- It deletes old clip files after 10 days so the disk doesn't fill up.
- The setup script tells you if the server has no swap. Adding 2 GB of swap is recommended either way.

**If YouTube blocks the server ("Sign in to confirm you're not a bot"):** YouTube often blocks data-centre IPs from reading videos. OpusClip isn't affected because it fetches videos from its own servers, but transcripts and local renders are. To fix it:
1. On your laptop, log into a spare Google account in Chrome. Use a throwaway account, not your main one.
2. Use a "Get cookies.txt LOCALLY" browser extension to export youtube.com cookies.
3. Copy the file to `/opt/clipbot/secrets/cookies.txt` and set `YTDLP_COOKIES=/opt/clipbot/secrets/cookies.txt` in `.env`.
4. Restart the bot. Re-export the cookies if the block comes back.

### No API credits? Use your Claude subscription

Leave `ANTHROPIC_API_KEY` empty and the bot asks **Claude Code** (signed in with your Claude account) to pick moments instead. Set it up for the `clipbot` user, because that's the user the service runs as:

```
sudo -u clipbot -H bash -c 'curl -fsSL https://claude.ai/install.sh | bash'
sudo -u clipbot -H /home/clipbot/.local/bin/claude      # sign in with your Claude account, then type /exit
```
Then put `CLAUDE_BIN=/home/clipbot/.local/bin/claude` in `.env` and restart. These runs use your plan's usage limits, the same limits your normal Claude chats use. If you hit them, scans fail until the limit resets; nothing breaks. Fewer `clips_per_day` and a tight `topic_filter` keep usage low. You can add an API key later and the bot switches to it automatically.

On Windows it works the same way: install Claude Code, sign in once, and leave the key empty.

Times are always India time (the service sets `TZ=Asia/Kolkata`), even though servers usually run on UTC.

## 5. Tuning (config.yaml)

- `sources`: the channels to clip. Edit freely. Handles look like `@GothamChess`.
- `topic_filter`: only clip videos whose title contains one of these words. Clear it (`[]`) if Hindi titles are being skipped.
- `clips_per_day`, `post_times` (IST), `max_clip_seconds`.
- `niche`: plain-English brief that Claude follows when picking moments. This is the most powerful setting.
- `layout`: `blur` (whole frame on a blurred background, best for chess boards) or `crop` (centre crop). Only used by the local renderer; Opus does its own smart reframe.
- `opus.monthly_clip_budget`: the API charges at least 10 credits per project, and each clip is one project. After this many clips in a month, the bot switches to local rendering.
- `local_render.whisper_model`: use `medium` for better Hindi captions if your laptop can handle it.

## 6. Your daily routine (~20 min)

- Open Telegram, watch the clips, and tap Approve, Reject or New hook.
- When posts go out, paste the links into any matching Vyro / Content Rewards campaign.
- Once a week, check which hooks got views and edit the `niche` text in `config.yaml` to steer Claude toward them.

## Good to know

- **Credit:** every post's caption credits the original creator with a link to the full video.
- **Original value:** YouTube's reused-content rules want real added value. The hook, context line, teaser and captions are that value. Approve only clips you'd actually stop scrolling for.
- **yt-dlp:** start.bat updates yt-dlp on every launch, because YouTube changes often.
- **OpusClip:** the bot matches OpusClip's published API docs. If Opus changes something, the bot logs a warning and uses the local renderer, so posting never stops. See `data\clipbot.log`.
