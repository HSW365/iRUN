"""iRun Ad Maker runner (admaker.html -> irun-admaker function -> here). Each pass:
  1. renders queued video ads with engine/admaker_video.py and saves the mp4 + poster to the public irun-ads bucket
  2. posts the ads the owner sent to Instagram (Reels for video, feed photo, carousel) through iRun's IG login
  3. refreshes the Instagram stats of posted ads (views, reach, likes, comments, saves, shares) every few hours

  python engine/admaker_jobs.py --peek      # prints how much work is waiting (0 = idle run exits)
  python engine/admaker_jobs.py [--max 3] [--id <creative id>]
"""
import argparse
import datetime as dt
import os
import shutil
import sys
import tempfile
import time
import traceback
import urllib.parse

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402

BUCKET = "irun-ads"
STALE_MIN = 90
STATS_HOURS = 6
T = "irun_ad_creatives"


def now():
    return dt.datetime.now(dt.timezone.utc)


def iso(x=None):
    return (x or now()).isoformat()


def log(*a):
    print("[admaker]", *a, flush=True)


def stats_due():
    cut = iso(now() - dt.timedelta(hours=STATS_HOURS))
    rows = db.select(T, "post_status=eq.posted&select=id,stats,post&order=updated_at.asc&limit=40")
    return [r for r in rows if (r.get("stats") or {}).get("at", "") < cut and (r.get("post") or {}).get("post_id")]


def needs_shots():
    rows = db.select("irun_ad_projects", "url=not.is.null&select=id,url,product&order=created_at.desc&limit=15")
    return [r for r in rows if not (r.get("product") or {}).get("images") and not (r.get("product") or {}).get("shots_done")]


def shots(project):
    """No product photos on the page (common for apps and service sites): screenshot the page on a phone-sized
    screen so the ads show the real site. Saved to irun-ads and added to the project's photos."""
    from playwright.sync_api import sync_playwright
    pid, url = project["id"], project["url"]
    product = dict(project.get("product") or {})
    urls = []
    work = tempfile.mkdtemp(prefix="admaker-shots-")
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page(viewport={"width": 390, "height": 760}, device_scale_factor=3, is_mobile=True, has_touch=True,
                            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                                       "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")
            pg.goto(url, wait_until="networkidle", timeout=45000)
            pg.wait_for_timeout(1500)
            height = pg.evaluate("document.documentElement.scrollHeight")
            for i, y in enumerate(range(0, min(height, 760 * 4), 760)):
                pg.evaluate(f"window.scrollTo(0, {y})")
                pg.wait_for_timeout(700)
                f = os.path.join(work, f"shot{i}.jpg")
                pg.screenshot(path=f, type="jpeg", quality=90)
                urls.append(db.upload_public(f, f"admaker/shots/{pid}-{i}.jpg", "image/jpeg", bucket=BUCKET))
            b.close()
    except Exception as e:  # noqa: BLE001
        log("screenshots failed", url, str(e)[:200])
    finally:
        shutil.rmtree(work, ignore_errors=True)
    product["images"] = urls
    product["shots_done"] = True
    product["shots"] = bool(urls)
    db.update("irun_ad_projects", {"id": pid}, {"product": product, "updated_at": iso()})
    log("screenshots", pid, len(urls))
    return urls


def peek():
    q = len(db.select(T, "status=eq.queued&select=id&limit=20")) + len(needs_shots())
    p = len(db.select(T, "post_status=eq.requested&status=eq.ready&select=id&limit=20"))
    return q + p + (1 if stats_due() else 0)


def reap():
    cut = iso(now() - dt.timedelta(minutes=STALE_MIN))
    for r in db.select(T, f"status=eq.rendering&updated_at=lt.{urllib.parse.quote(cut)}&select=id"):
        db.update(T, {"id": r["id"]}, {"status": "queued", "progress": "Restarting the render", "updated_at": iso()})


def set_(cid, **kw):
    kw["updated_at"] = iso()
    db.update(T, {"id": cid}, kw)


# ---------- render ----------

def render(row):
    import admaker_video
    cid = row["id"]
    set_(cid, status="rendering", progress="Recording the narrator and cutting the shots", error=None)
    work = tempfile.mkdtemp(prefix="admaker-")
    try:
        spec = dict(row["spec"])
        spec["id"] = cid
        if not spec.get("images"):  # take the page screenshots when the product had no photos
            p = db.select("irun_ad_projects", f"id=eq.{row['project_id']}&select=product")
            spec["images"] = ((p[0]["product"] or {}).get("images") or [])[:8] if p else []
        out = os.path.join(work, f"{cid}.mp4")
        res = admaker_video.build(spec, out, work)
        import editor
        editor.safe_master(out)  # Edit Studio mastering: -14 LUFS streaming loudness + detail polish (keeps original on error)
        set_(cid, progress="Uploading")
        vurl = db.upload_public(out, f"admaker/videos/{cid}.mp4", "video/mp4", bucket=BUCKET)
        purl = db.upload_public(res["poster"], f"admaker/videos/{cid}.jpg", "image/jpeg", bucket=BUCKET)
        meta = dict(row.get("meta") or {})
        meta.update({"seconds": res["seconds"], "voice": res["voice"], "photos": res["photos"]})
        set_(cid, status="ready", progress="Ready", media_url=vurl, poster_url=purl, meta=meta)
        log("rendered", cid, res)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        set_(cid, status="failed", progress="Render failed", error=str(e)[:400])
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ---------- Instagram ----------

def caption_for(row):
    cap = (row.get("post") or {}).get("caption") or ""
    if cap:
        return cap
    p = db.select("irun_ad_projects", f"id=eq.{row['project_id']}&select=brief")
    b = (p[0]["brief"] if p else {}) or {}
    tags = " ".join("#" + t.lstrip("#") for t in (b.get("hashtags") or [])[:12])
    return "\n\n".join(x for x in [b.get("caption", ""), tags] if x)


def carousel(urls, caption):
    import accounts
    import instagram
    tok = instagram.access_token(accounts.MAIN)
    uid = instagram.user_id(tok, accounts.MAIN)
    g = instagram.GRAPH
    kids = []
    for u in urls[:10]:
        c = requests.post(f"{g}/{uid}/media", data={"image_url": u, "is_carousel_item": "true", "access_token": tok}, timeout=60).json()
        if "id" not in c:
            raise RuntimeError(f"IG carousel item failed: {c}")
        kids.append(c["id"])
    c = requests.post(f"{g}/{uid}/media", data={"media_type": "CAROUSEL", "children": ",".join(kids), "caption": caption[:2200],
                                              "access_token": tok}, timeout=60).json()
    if "id" not in c:
        raise RuntimeError(f"IG carousel failed: {c}")
    for _ in range(30):
        st = requests.get(f"{g}/{c['id']}", params={"fields": "status_code", "access_token": tok}, timeout=30).json()
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG carousel processing failed: {st}")
        time.sleep(4)
    p = requests.post(f"{g}/{uid}/media_publish", data={"creation_id": c["id"], "access_token": tok}, timeout=60).json()
    if "id" not in p:
        raise RuntimeError(f"IG publish failed: {p}")
    link = requests.get(f"{g}/{p['id']}", params={"fields": "permalink", "access_token": tok}, timeout=30).json()
    return {"post_id": p["id"], "permalink": link.get("permalink")}


def post(row):
    import accounts
    import instagram
    cid = row["id"]
    post_ = dict(row.get("post") or {})
    # One explicitly approved organic ebook promotion; preserve the artist-account pause for all other jobs.
    approved_ebook = (cid == "fb1213d1-f904-4cff-8e0c-8bfefdf21177"
                      and row.get("project_id") == "c0485697-3b73-483f-9557-0875d70435b4"
                      and row.get("kind") == "image")
    account = "hoodstar365" if approved_ebook else accounts.MAIN
    previous_owner_ok = instagram.OWNER_OK["on"]
    try:
        instagram.OWNER_OK["on"] = approved_ebook
        if approved_ebook:
            post_["account"] = account
        cap = caption_for(row)
        if row["kind"] == "video":
            res = instagram.publish(row["media_url"], cap, account=accounts.MAIN)
        elif row["kind"] == "carousel":
            res = carousel(row.get("media") or [row["media_url"]], cap)
        else:
            res = instagram.publish_image(row["media_url"], cap, account=account, story=bool(post_.get("story")))
        post_.update(res if isinstance(res, dict) else {"post_id": str(res)})
        post_["posted_at"] = iso()
        set_(cid, post_status="posted", post=post_)
        log("posted", cid, post_.get("permalink"))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        post_["error"] = str(e)[:400]
        set_(cid, post_status="failed", post=post_)
    finally:
        instagram.OWNER_OK["on"] = previous_owner_ok


def refresh_stats(rows):
    import accounts
    import instagram
    try:
        tok = instagram.access_token(accounts.MAIN)
    except Exception as e:  # noqa: BLE001
        log("no IG token for stats:", e)
        return
    for r in rows:
        mid = r["post"]["post_id"]
        stats = {}
        for metrics in ("views,reach,likes,comments,saved,shares", "reach,likes,comments,saved,shares"):
            j = requests.get(f"{instagram.GRAPH}/{mid}/insights", params={"metric": metrics, "access_token": tok}, timeout=30).json()
            if "data" in j:
                stats = {m["name"]: (m.get("values") or [{}])[0].get("value", 0) for m in j["data"]}
                break
        stats["at"] = iso()
        db.update(T, {"id": r["id"]}, {"stats": stats})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--peek", action="store_true")
    ap.add_argument("--max", type=int, default=3)
    ap.add_argument("--id")
    a = ap.parse_args()
    if a.peek:
        print(peek())
        return
    reap()
    for p in needs_shots()[:3]:
        shots(p)
    q = f"id=eq.{a.id}&status=in.(queued,failed)" if a.id else f"status=eq.queued&order=created_at.asc&limit={a.max}"
    for row in db.select(T, q + "&select=*"):
        render(row)
    for row in db.select(T, "post_status=eq.requested&status=eq.ready&order=updated_at.asc&limit=5&select=*"):
        post(row)
    due = stats_due()
    if due:
        refresh_stats(due)


if __name__ == "__main__":
    if "--peek" not in sys.argv:  # peek prints only the count (read by the workflow)
        __import__("budget").preflight("admaker_jobs")  # iRun credit check: no surprise limits before a big job
    main()
