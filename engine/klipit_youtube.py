"""Klipit -> YouTube: posts Klipit's daily stream clips to @HOODSTAR365, 3 a day, 7 days a week.

Klipit (klipit.onrender.com) picks the most-viewed new stream every morning, cuts the clips and marks them
pub="queued" with the streamer for the credit line. This posts them from iRun with the @HOODSTAR365 login
(GitHub secret YOUTUBE_REFRESH_TOKEN), one per run, between 9 AM and 7 PM New York time, 4 hours apart.
It never posts to any channel but @HOODSTAR365 (channel id checked before every upload).

  python engine/klipit_youtube.py          post the next clip if it is time
  python engine/klipit_youtube.py --status what would post next
"""
import datetime as dt
import os
import sys
import tempfile
from zoneinfo import ZoneInfo

import requests

import db
import youtube

CHANNEL_ID = "UCTz6a3sFfvLiAVRJzAqZRKw"  # @HOODSTAR365
ACCOUNT = "hoodstar365"
PER_DAY = int(os.environ.get("KLIPIT_YT_PER_DAY", "3"))
GAP_H = float(os.environ.get("KLIPIT_YT_GAP_HOURS", "4"))
HOURS = (9, 19)
NY = ZoneInfo("America/New_York")
FOOTER = "\n\nWebsite: hsw365.net\nSupport the channel: CashApp $hsw365\nClipped with Klipit."


def queued():
    jobs = db.select("klipit_jobs", "clips=cs.%5B%7B%22pub%22%3A%22queued%22%7D%5D&select=id,source_title,clips,created_at&order=created_at.asc&limit=20")
    for j in jobs:
        for i, c in enumerate(j.get("clips") or []):
            if c.get("pub") == "queued" and c.get("streamer") and c.get("url"):
                yield j, i, c


def posted_times():
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=24)).isoformat()
    jobs = db.select("klipit_jobs", f"updated_at=gte.{since}&select=clips")
    out = []
    for j in jobs:
        for c in j.get("clips") or []:
            if c.get("pub_at") and c["pub_at"] >= since and (c.get("posts") or {}).get("youtube", {}).get("status") == "posted":
                out.append(c["pub_at"])
    return sorted(out)


def set_clip(job_id, index, patch):
    job = db.select("klipit_jobs", f"id=eq.{job_id}&select=clips")[0]
    clips = job["clips"]
    clips[index] = {**clips[index], **patch}
    db.update("klipit_jobs", {"id": job_id}, {"clips": clips, "updated_at": dt.datetime.now(dt.timezone.utc).isoformat()})


def upload(path, title, description, tags):
    tok = youtube.access_token(ACCOUNT)
    me = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "id", "mine": "true"},
                      headers={"Authorization": f"Bearer {tok}"}, timeout=30).json()
    got = (me.get("items") or [{}])[0].get("id")
    if got != CHANNEL_ID:
        raise RuntimeError(f"YouTube login is channel {got}, not @HOODSTAR365; nothing uploaded")
    meta = {"snippet": {"title": title[:100], "description": description[:4900], "tags": tags[:15], "categoryId": "20"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}
    size = os.path.getsize(path)
    init = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                         headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                                  "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                         json=meta, timeout=60)
    if init.status_code != 200 or "Location" not in init.headers:
        raise RuntimeError(f"YouTube upload start failed: {init.status_code} {init.text[:300]}")
    with open(path, "rb") as f:
        up = requests.put(init.headers["Location"], data=f, timeout=900, headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
    if up.status_code not in (200, 201):
        raise RuntimeError(f"YouTube upload failed: {up.status_code} {up.text[:300]}")
    return f"https://youtube.com/shorts/{up.json()['id']}"


def copy(job, clip):
    streamer = clip["streamer"]
    title = clip.get("title") or ""
    if not title or title.lower().startswith("moment at"):
        title = f"{streamer} live moment"
    if "#shorts" not in title.lower():
        title = (title + " #Shorts")[:100]
    tag = "".join(ch for ch in streamer if ch.isalnum())
    credit = f"Credit: {streamer} live stream" + (f", {clip['creditUrl']}" if clip.get("creditUrl") else "")
    hook = clip.get("caption") or ""
    desc = f"{hook + chr(10) + chr(10) if hook else ''}{credit}{FOOTER}\n\n#{tag} #Shorts #Klipit"
    return title, desc, [tag, "Shorts", "Klipit", "live stream"]


def main():
    now = dt.datetime.now(NY)
    nxt = next(queued(), None)
    if "--status" in sys.argv:
        print("next:", (nxt[0]["id"], nxt[1], nxt[2].get("title")) if nxt else None, "| posted 24h:", len(posted_times()))
        return
    if not nxt:
        print("[klipit-yt] queue empty")
        return
    if not (HOURS[0] <= now.hour < HOURS[1]):
        print("[klipit-yt] outside posting hours")
        return
    times = posted_times()
    if len(times) >= PER_DAY:
        print(f"[klipit-yt] {PER_DAY} already posted in 24h")
        return
    if times and dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(times[-1].replace("Z", "+00:00")) < dt.timedelta(hours=GAP_H):
        print("[klipit-yt] waiting between posts")
        return
    job, i, clip = nxt
    title, desc, tags = copy(job, clip)
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "clip.mp4")
        r = requests.get(clip["url"], timeout=300)
        r.raise_for_status()
        open(path, "wb").write(r.content)
        try:
            url = upload(path, title, desc, tags)
        except Exception as e:
            tries = int((clip.get("posts") or {}).get("youtube", {}).get("tries", 0)) + 1
            set_clip(job["id"], i, {"pub": "failed" if tries >= 3 else "queued",
                                    "posts": {**(clip.get("posts") or {}), "youtube": {"status": "failed" if tries >= 3 else "retry", "error": str(e)[:300], "tries": tries}}})
            raise
    at = dt.datetime.now(dt.timezone.utc).isoformat()
    set_clip(job["id"], i, {"pub": "posted", "pub_at": at, "yt": "posted", "yt_url": url,
                            "posts": {**(clip.get("posts") or {}), "youtube": {"status": "posted", "url": url, "at": at}}})
    print("[klipit-yt] posted", url)


if __name__ == "__main__":
    main()
