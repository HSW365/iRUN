"""Read-only: print status of YouTube videos on a channel login. Env ACCOUNT, IDS (comma list)."""
import json, os, requests, yt_agents
tok = yt_agents.access_token(os.environ["ACCOUNT"])
r = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=30,
                 params={"part": "status,snippet,statistics", "id": os.environ["IDS"]},
                 headers={"Authorization": f"Bearer {tok}"}).json()
for v in r.get("items", []):
    print("CHECK " + json.dumps({"id": v["id"], "title": v["snippet"]["title"], "channel": v["snippet"]["channelTitle"],
          "privacy": v["status"]["privacyStatus"], "upload": v["status"].get("uploadStatus"),
          "rejection": v["status"].get("rejectionReason"), "views": v.get("statistics", {}).get("viewCount")}))
if not r.get("items"):
    print("CHECK none " + json.dumps(r)[:300])
