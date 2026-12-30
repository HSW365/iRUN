"""Scheduled flyer posts. config/flyer_posts.json holds a list of posts:
  {"id": "...", "image": "assets/flyers/x.png", "kind": "feed" | "story", "account": "hoodstar365",
   "caption": "...", "at": "2026-12-12T00:30:00Z", "done": false}
or a scheduled Reel: {"id": "...", "video": "assets/ads/built/x.mp4", "kind": "reel", "caption": "...", "at": "...", "done": false}
or a carousel: {"id": "...", "images": ["assets/ads/slideshows/x/list/01.jpg", ...], "kind": "carousel", ...}
Every item whose time has come is posted once to Instagram (feed photo or Story) and marked done with its post id.

Pinterest: add "pinterest": {"title": "...", "link": "https://sign-up page", "board": "<optional board id>",
"description": "<optional, defaults to the caption>", "alt": "<optional>"} and the same image or video also posts once
as a Pin on the account's Pinterest (connected on pinterest.html), tracked with pin_done / pin_id.
"instagram": false makes an item Pinterest only.
"repeat_every_days": N keeps a post running forever: once it posts, the same post is queued again N days later.
Run by .github/workflows/flyer-post.yml on a push to the file and every 15 minutes.
"""
import datetime as dt
import json
import os
import sys

from PIL import Image

sys.path.insert(0, os.path.dirname(__file__))
import db  # noqa: E402
import footage  # noqa: E402
import instagram  # noqa: E402
import pinterest  # noqa: E402
import pubhost  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
CFG = os.path.join(ROOT, "config", "flyer_posts.json")


def _ig_pending(it):
    return not it.get("done") and it.get("instagram", True) is not False


def _pin_pending(it):
    return bool(it.get("pinterest")) and not it.get("pin_done")


def _post_instagram(it, now, image_url):
    account = it.get("account", "hoodstar365")
    instagram.OWNER_OK["on"] = bool(it.get("owner_ok")) and account == "hoodstar365"
    if it.get("source_post_id"):
        source_id = int(it["source_post_id"])
        rows = db.select("irun_posts", f"id=eq.{source_id}&account=eq.hoodstar365&platform=eq.instagram&status=eq.posted&select=video_url&limit=1")
        if not rows or not rows[0].get("video_url"):
            raise RuntimeError("Original promotional video is unavailable")
        return instagram.publish(rows[0]["video_url"], it.get("caption", ""), account=account)
    if it.get("images"):  # carousel: every slide uploaded as a public JPEG, posted in order with one caption
        urls = []
        for n, rel in enumerate(it["images"], 1):
            jpg = os.path.join("/tmp", f"{it['id']}-{n:02d}.jpg")
            Image.open(os.path.join(ROOT, rel)).convert("RGB").save(jpg, "JPEG", quality=92)
            urls.append(pubhost.public_url(jpg, f"flyers/{it['id']}/{n:02d}.jpg", "image/jpeg"))
        return instagram.publish_carousel(urls, it.get("caption", ""), account=account)
    if it.get("video_url"):   # Reel already hosted at a public URL (GitHub Pages)
        return instagram.publish(it["video_url"], it.get("caption", ""), account=account)
    if it.get("video"):   # scheduled Reel: videos live in the irun-media bucket
        url = pubhost.public_url(os.path.join(ROOT, it["video"]), f"{account}/ads/{it['id']}.mp4",
                                 "video/mp4", bucket="irun-media")
        return instagram.publish(url, it.get("caption", ""), account=account)
    return instagram.publish_image(image_url(), it.get("caption", ""), account=account, story=it.get("kind") == "story")


def _post_pinterest(it, image_url):
    p = it["pinterest"] if isinstance(it["pinterest"], dict) else {}
    caption = it.get("caption", "")
    title = p.get("title") or (caption.strip().splitlines() or [""])[0]
    if not title:
        raise RuntimeError("Pinterest needs a title: set pinterest.title")
    args = dict(title=title, description=p.get("description") or caption, link=p.get("link", ""),
                account=p.get("account") or it.get("account", "hoodstar365"), board=p.get("board"), alt=p.get("alt", ""))
    if it.get("video"):
        return pinterest.publish_video(os.path.join(ROOT, it["video"]), cover_url=p.get("cover", ""), **args)
    return pinterest.publish_image(image_url(), **args)


def main():
    with open(CFG) as f:
        items = json.load(f)
    now = dt.datetime.now(dt.timezone.utc)
    changed = False
    media_ready = None
    reposted_recently = any(
        x.get("migration_repost") and x.get("done") is True and x.get("posted_at")
        and now - dt.datetime.fromisoformat(x["posted_at"].replace("Z", "+00:00")) < dt.timedelta(hours=12)
        for x in items
    )
    again = []
    for it in items:
        ig, pin = _ig_pending(it), _pin_pending(it)
        if not (ig or pin):
            continue
        if it.get("hold"):  # queued and ready, waiting for the owner's go
            continue
        if footage.held_reel(it):  # config/quality.json; stays queued until real footage replaces it
            continue
        at = dt.datetime.fromisoformat(it["at"].replace("Z", "+00:00"))
        if it.get("keep_cadence") and now - at > dt.timedelta(hours=6):
            # a paced campaign never floods: a slot missed while waiting moves forward a day at a time
            while at <= now:
                at += dt.timedelta(days=1)
            it["at"] = at.strftime("%Y-%m-%dT%H:%M:%SZ")
            changed = True
        if at > now:
            print(f"{it['id']}: waits until {it['at']}")
            continue
        if ig and it.get("account") == "hsw365media" and not it.get("migration_repost"):
            if media_ready is None:
                try:
                    instagram.user_id(instagram.access_token("hsw365media"), "hsw365media")
                    media_ready = True
                except Exception:
                    media_ready = False
                    print("@hsw365.net_ posts waiting for its Instagram connection")
            if not media_ready:
                continue
        if ig and it.get("migration_repost"):
            if reposted_recently:
                continue
            if media_ready is None:
                try:
                    instagram.user_id(instagram.access_token("hsw365media"), "hsw365media")
                    media_ready = True
                except Exception:
                    media_ready = False
                    print("Media reposts waiting for verified @hsw365.net_ authorization")
            if not media_ready:
                continue
        cache = {}

        def image_url():  # the flyer as a public JPEG, uploaded once and shared by Instagram and Pinterest
            if "url" not in cache:
                jpg = os.path.join("/tmp", f"{it['id']}.jpg")
                Image.open(os.path.join(ROOT, it["image"])).convert("RGB").save(jpg, "JPEG", quality=92)
                cache["url"] = pubhost.public_url(jpg, f"flyers/{it['id']}.jpg", "image/jpeg")
            return cache["url"]

        if ig:
            try:
                res = _post_instagram(it, now, image_url)
                it.update(done=True, posted_at=now.isoformat(), **res)
                if it.get("repeat_every_days"):  # evergreen: queue the same post again, never expires
                    n = int(it.get("round", 1)) + 1
                    nxt = {k: v for k, v in it.items() if k in ("image", "images", "video", "kind", "account", "caption", "hold",
                           "keep_cadence", "campaign", "owner_ok", "approved", "repeat_every_days", "pinterest",
                           "instagram", "source_post_id")}
                    base = it.get("base_id", it["id"])
                    nxt.update(id=f"{base}-r{n}", base_id=base, round=n, done=False,
                               at=(dt.datetime.fromisoformat(it["at"].replace("Z", "+00:00"))
                                   + dt.timedelta(days=int(it["repeat_every_days"]))).strftime("%Y-%m-%dT%H:%M:%SZ"))
                    again.append(nxt)
                if it.get("migration_repost"):
                    reposted_recently = True
                print(f"{it['id']}: posted {res}")
            except Exception as e:  # keep the item open so the next run tries again, at most 3 times
                if "No Instagram token" not in str(e):  # a missing login waits; it never uses up the 3 tries
                    it["tries"] = it.get("tries", 0) + 1
                it["last_error"] = str(e)[:300]
                if it.get("tries", 0) >= 3:
                    it["done"] = "failed"
                print(f"{it['id']}: failed {e}")
            changed = True
        if pin:
            try:
                res = _post_pinterest(it, image_url)
                it.update(pin_done=True, pinned_at=now.isoformat(), **res)
                print(f"{it['id']}: pinned {res}")
            except Exception as e:
                it["pin_tries"] = it.get("pin_tries", 0) + 1
                it["pin_last_error"] = str(e)[:300]
                if it["pin_tries"] >= 3:
                    it["pin_done"] = "failed"
                print(f"{it['id']}: pin failed {e}")
            changed = True
    items.extend(again)
    if changed:
        with open(CFG, "w") as f:
            json.dump(items, f, indent=1)
            f.write("\n")


if __name__ == "__main__":
    main()
