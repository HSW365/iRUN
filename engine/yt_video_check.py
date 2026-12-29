"""Read-only: print status of YouTube videos on a channel login. Env ACCOUNT, IDS (comma list)."""
import json, os, requests
for vid in os.environ["IDS"].split(","):
    o = requests.get("https://www.youtube.com/oembed", params={"url": f"https://www.youtube.com/shorts/{vid}", "format": "json"}, timeout=30)
    print("PUBLIC " + vid + " " + str(o.status_code) + " " + (json.dumps({k: o.json().get(k) for k in ("title", "author_name", "author_url")}) if o.ok else o.text[:120]))
try:
    import yt_agents
except Exception as e:  # noqa: BLE001
    raise SystemExit(f"login check skipped: {e}")
try:
    tok = yt_agents.access_token(os.environ["ACCOUNT"])
except Exception as e:  # noqa: BLE001
    raise SystemExit(f"login check skipped: {type(e).__name__}")
r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=30,
                 params={"part": "status,snippet,statistics", "id": os.environ["IDS"]},
                 headers={"Authorization": f"Bearer {tok}"}).json()
for v in r.get("items", []):
    print("CHECK " + json.dumps({"id": v["id"], "title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"],
          "privacy": v["status"]["privacyStatus"], "upload": v["status"].get("uploadStatus"),
          "rejection": v["status"].get("rejectionReason"), "views": v.get("statistics", {}).get("viewCount")}))
if not r.get("items"):
    print("CHECK none " + json.dumps(r)[:300])
