"""Scheduled flyer posts. config/flyer_posts.json holds a list of posts:
  {"id": "...", "image": "assets/flyers/x.png", "kind": "feed" | "story", "account": "hoodstar365",
   "caption": "...", "at": "2026-12-12T00:30:00Z", "done": false}
or a scheduled Reel: {"id": "...", "video": "assets/ads/built/x.mp4", "kind": "reel", "caption": "...", "at": "...", "done": false}
Every item whose time has come is posted once to Instagram (feed photo or Story) and marked done with its post id.
Run by .github/workflows/flyer-post.yml on a push to the file and every 15 minutes.
"""
import datetime as dt
import json
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
import db  # noqa: E402
import instagram  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CFG = os.path.join(ROOT, "config", "flyer_posts.json")


def main():
    with open(CFG) as f:
        items = json.load(f)
    now = dt.datetime.now(dt.timezone.utc)
    changed = False
    for it in items:
        if it.get("done"):
            continue
        at = dt.datetime.fromisoformat(it["at"].replace("Z", "+00:00"))
        if at > now:
            print(f"{it['id']}: waits until {it['at']}")
            continue
        try:
            if it.get("video"):   # scheduled Reel: videos live in the irun-media bucket
                url = db.upload_public(os.path.join(ROOT, it["video"]), f"{it.get('account', 'hoodstar365')}/ads/{it['id']}.mp4",
                                       "video/mp4", bucket="irun-media")
                res = instagram.publish(url, it.get("caption", ""), account=it.get("account", "hoodstar365"))
            else:
                jpg = os.path.join("/tmp", f"{it['id']}.jpg")
                Image.open(os.path.join(ROOT, it["image"])).convert("RGB").save(jpg, "JPEG", quality=92)
                url = db.upload_public(jpg, f"flyers/{it['id']}.jpg", content_type="image/jpeg")
                res = instagram.publish_image(url, it.get("caption", ""), account=it.get("account", "hoodstar365"),
                                              story=it.get("kind") == "story")
            it.update(done=True, posted_at=now.isoformat(), **res)
            print(f"{it['id']}: posted {res}")
        except Exception as e:  # keep the item open so the next run tries again, at most 3 times
            it["tries"] = it.get("tries", 0) + 1
            it["last_error"] = str(e)[:300]
            if it["tries"] >= 3:
                it["done"] = "failed"
            print(f"{it['id']}: failed {e}")
        changed = True
    if changed:
        with open(CFG, "w") as f:
            json.dump(items, f, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
