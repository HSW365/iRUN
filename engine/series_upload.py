"""Upload one approved series episode to one YouTube channel, exactly as approved.

Usage (from the series-upload workflow): python engine/series_upload.py
Env: VIDEO_URL, TITLE, DESCRIPTION, ACCOUNT (stored iRun YouTube login), HANDLE (expected channel).
Title and description go up word for word; the channel is checked before any upload.
"""
import json, os, sys, tempfile
import requests
import youtube
import yt_agents

url, title, desc = os.environ["VIDEO_URL"], os.environ["TITLE"], os.environ["DESCRIPTION"]
account, handle = os.environ["ACCOUNT"], os.environ["HANDLE"].lower().lstrip("@")
tok = yt_agents.access_token(account)
if not tok:
    tok = youtube.access_token(account)
r = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                 headers={"Authorization": f"Bearer {tok}"}, timeout=30)
got = [x.get("snippet", {}).get("customUrl", "").lower().lstrip("@") for x in r.json().get("items", [])] if r.ok else []
if got != [handle]:
    sys.exit(f"Login {account} is channel {got}, not @{handle}. Nothing uploaded.")
with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, "ep.mp4")
    with requests.get(url, stream=True, timeout=120) as v:
        v.raise_for_status()
        with open(path, "wb") as f:
            for chunk in v.iter_content(1 << 20):
                f.write(chunk)
    size = os.path.getsize(path)
    meta = {"snippet": {"title": title[:100], "description": desc[:4900], "categoryId": "24"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
    init = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                         headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                                  "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                         json=meta, timeout=60)
    if init.status_code != 200 or "Location" not in init.headers:
        sys.exit(f"Upload start failed: {init.status_code} {init.text[:400]}")
    with open(path, "rb") as f:
        up = requests.put(init.headers["Location"], data=f, timeout=900,
                          headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
    if up.status_code not in (200, 201):
        sys.exit(f"Upload failed: {up.status_code} {up.text[:400]}")
    body = up.json()
    print("RESULT " + json.dumps({"id": body["id"], "privacy": body.get("status", {}).get("privacyStatus"),
                                  "url": f"https://www.youtube.com/shorts/{body['id']}"}))
