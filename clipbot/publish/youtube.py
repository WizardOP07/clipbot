"""Upload a Short with the YouTube Data API.

Notes:
- Each upload costs 1,600 quota units; the default daily quota is 10,000 (about 6 uploads/day per
  Google Cloud project). Request more in Google Cloud console if needed.
- Until your Google Cloud project passes YouTube's API audit, uploads may be locked to Private.
  Then just switch them to Public in the YouTube Studio app (one tap) or apply for the audit.
"""
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from ..config import SECRETS_DIR

SCOPES = ["https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly"]


def token_path(account_key: str) -> Path:
    return SECRETS_DIR / f"youtube_{account_key}.json"


def _creds(account_key: str) -> Credentials:
    p = token_path(account_key)
    if not p.exists():
        raise RuntimeError(f"YouTube not connected for {account_key}. Run: python tools\\auth_youtube.py {account_key}")
    creds = Credentials.from_authorized_user_file(str(p), SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
        p.write_text(creds.to_json())
    return creds


def upload(account, path: str, title: str, description: str) -> str:
    yt = build("youtube", "v3", credentials=_creds(account.key), cache_discovery=False)
    tags = [t.lstrip("#") for t in account.hashtags.split() if t.startswith("#")]
    body = {
        "snippet": {
            "title": title[:100],
            "description": description[:4900],
            "tags": tags[:15],
            "categoryId": account.youtube_category_id,
            "defaultLanguage": account.language,
        },
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(path, mimetype="video/mp4", chunksize=-1, resumable=True)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    return f"https://youtube.com/shorts/{resp['id']}"
