"""Connect a YouTube channel to an account.

On your own PC:     python tools\\auth_youtube.py chess_en          (a browser opens)
On a VPS (no browser): keep an SSH tunnel open from your laptop:
    ssh -L 8765:localhost:8765 root@YOUR_SERVER_IP
  then on the server:
    sudo -u clipbot -H /opt/clipbot/.venv/bin/python /opt/clipbot/tools/auth_youtube.py chess_en --no-browser
  and open the printed link in your laptop's browser.

Needs secrets/client_secret.json (Google Cloud OAuth "Desktop app" client), see README.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from google_auth_oauthlib.flow import InstalledAppFlow  # noqa: E402

from clipbot.config import SECRETS_DIR  # noqa: E402
from clipbot.publish.youtube import SCOPES, token_path  # noqa: E402

PORT = 8765


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    headless = "--no-browser" in sys.argv
    if len(args) != 1:
        raise SystemExit("Usage: auth_youtube.py <account_key> [--no-browser]   e.g. chess_en")
    secret = SECRETS_DIR / "client_secret.json"
    if not secret.exists():
        raise SystemExit(f"Put your Google OAuth client file at {secret}")
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), SCOPES)
    if headless:
        print("\nOpen the link below in your LAPTOP browser (the SSH tunnel on port 8765 must be open).")
        print("Sign in and pick the YouTube channel for this account.\n")
    creds = flow.run_local_server(port=PORT, open_browser=not headless, prompt="consent",
                                  authorization_prompt_message="{url}\n")
    token_path(args[0]).write_text(creds.to_json())
    print(f"\nYouTube connected for {args[0]}.")


if __name__ == "__main__":
    main()
