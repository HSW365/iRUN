"""Instagram Reels publishing via the Instagram API with Instagram Login (graph.instagram.com)."""
import datetime as dt
import os
import time
import requests
import accounts
import db
import humanize
import selfcheck

GRAPH = "https://graph.instagram.com/v23.0"


def access_token(account=accounts.MAIN):
    name = accounts.token_name("instagram", account)
    try:
        stored = db.get_token(name) if db.enabled() else None
    except Exception:  # noqa: BLE001  token store offline: use the GitHub secret login
        stored = None
    env = os.environ.get(f"IG_TOKEN_{account.upper()}") or os.environ.get("IG_ACCESS_TOKEN")
    tok = (stored or {}).get("value") or env
    if tok and not stored and account != accounts.MAIN:
        me = requests.get(f"{GRAPH}/me", params={"fields": "username", "access_token": tok}, timeout=30)
        if not me.ok or str(me.json().get("username", "")).lower() != account.lower():
            raise RuntimeError(f"The Instagram login in GitHub secrets is not @{account}.")
    if not tok:
        raise RuntimeError(f"No Instagram token for @{account}. See SETUP.md.")
    # Long-lived tokens last 60 days; refresh on every run (allowed once the token is >24h old).
    r = requests.get("https://graph.instagram.com/refresh_access_token",
                     params={"grant_type": "ig_refresh_token", "access_token": tok}, timeout=30)
    if r.ok and "access_token" in r.json():
        tok = r.json()["access_token"]
        exp = (dt.datetime.utcnow() + dt.timedelta(seconds=r.json().get("expires_in", 0))).isoformat() + "Z"
        try:
            if db.enabled():
                db.set_token(name, tok, expires_at=exp)
        except Exception:  # noqa: BLE001
            pass
    return tok


# Business posts the owner approved for @hoodstar365 by name (a flyer_posts.json item with "owner_ok": true).
OWNER_OK = {"on": False}


def user_id(tok, account=accounts.MAIN):
    # The artist account is reserved for manual artist content. Never let a
    # legacy scheduled advertisement or an explicit ad job publish there,
    # unless the owner approved that exact post batch for it.
    if account == "hoodstar365" and not OWNER_OK["on"]:
        raise RuntimeError("Automated Instagram publishing is paused for @hoodstar365; use the HSW365 Media account for business promotions.")
    profile = requests.get(f"{GRAPH}/me", params={"fields": "user_id,username", "access_token": tok}, timeout=30)
    profile.raise_for_status()
    me = profile.json()
    if account == accounts.MAIN:
        if str(me.get("username", "")).lower().lstrip("@") != "hsw365.net_":
            raise RuntimeError("Instagram account mismatch: reconnect @hsw365.net_ before publishing.")
    return me["user_id"]

def publish(video_url, caption, account=accounts.MAIN, collaborators=(), first_comment=None):
    """Post a Reel. collaborators: up to 3 usernames who get a Collab invite (the post shows on both profiles once
    they accept). first_comment: posted right after publishing, to start the comment thread."""
    caption = humanize.caption(caption or "")
    first_comment = humanize.text(first_comment, kind="reply") if first_comment else first_comment
    selfcheck.preflight_url(video_url, "video")  # iRun Self-Check: never post a broken file
    tok = access_token(account)
    uid = user_id(tok, account)
    data = {"media_type": "REELS", "video_url": video_url, "caption": caption[:2200],
            "share_to_feed": "true", "access_token": tok}
    collab = [str(u).lstrip("@") for u in (collaborators or ()) if str(u).strip()][:3]
    if collab:
        import json as _json
        data["collaborators"] = _json.dumps(collab)
    c = requests.post(f"{GRAPH}/{uid}/media", timeout=60, data=data).json()
    if "id" not in c:
        raise RuntimeError(f"IG container failed: {c}")
    cid = c["id"]
    for _ in range(60):
        time.sleep(8)
        st = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": tok}, timeout=30).json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG processing failed: {st}")
    else:
        raise RuntimeError("IG processing timed out")
    p = requests.post(f"{GRAPH}/{uid}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60).json()
    if "id" not in p:
        raise RuntimeError(f"IG publish failed: {p}")
    out = {"post_id": p["id"]}
    if first_comment:
        cm = requests.post(f"{GRAPH}/{p['id']}/comments", data={"message": first_comment[:300], "access_token": tok},
                           timeout=30).json()
        out["first_comment"] = cm.get("id") or cm.get("error", {}).get("message")
    if collab:
        out["collaborators"] = collab
    return out


def publish_image(image_url, caption="", account=accounts.MAIN, story=False):
    """Post a JPEG flyer: a feed photo post, or (story=True) an Instagram Story. Stories take no caption."""
    caption = humanize.caption(caption or "")
    selfcheck.preflight_url(image_url, "story" if story else "image")  # iRun Self-Check: never post a broken file
    tok = access_token(account)
    uid = user_id(tok, account)
    data = {"image_url": image_url, "access_token": tok}
    if story:
        data["media_type"] = "STORIES"
    else:
        data["caption"] = caption[:2200]
    c = requests.post(f"{GRAPH}/{uid}/media", timeout=60, data=data).json()
    if "id" not in c:
        raise RuntimeError(f"IG container failed: {c}")
    cid = c["id"]
    for _ in range(30):
        st = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": tok}, timeout=30).json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG processing failed: {st}")
        time.sleep(4)
    p = requests.post(f"{GRAPH}/{uid}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60).json()
    if "id" not in p:
        raise RuntimeError(f"IG publish failed: {p}")
    link = requests.get(f"{GRAPH}/{p['id']}", params={"fields": "permalink", "access_token": tok}, timeout=30).json()
    return {"post_id": p["id"], "permalink": link.get("permalink")}


def publish_carousel(image_urls, caption="", account=accounts.MAIN):
    """Post an Instagram carousel (2-10 JPEG slides, public URLs, in order) with one caption."""
    if not 2 <= len(image_urls) <= 10:
        raise RuntimeError(f"IG carousel needs 2-10 images, got {len(image_urls)}")
    caption = humanize.caption(caption or "")
    for u in image_urls:
        selfcheck.preflight_url(u, "image")  # iRun Self-Check: never post a broken slide
    tok = access_token(account)
    uid = user_id(tok, account)
    children = []
    for u in image_urls:
        c = requests.post(f"{GRAPH}/{uid}/media", timeout=60,
                          data={"image_url": u, "is_carousel_item": "true", "access_token": tok}).json()
        if "id" not in c:
            raise RuntimeError(f"IG carousel slide failed: {c}")
        children.append(c["id"])
    parent = requests.post(f"{GRAPH}/{uid}/media", timeout=60, data={
        "media_type": "CAROUSEL", "children": ",".join(children), "caption": caption[:2200], "access_token": tok}).json()
    if "id" not in parent:
        raise RuntimeError(f"IG carousel container failed: {parent}")
    cid = parent["id"]
    for _ in range(30):
        st = requests.get(f"{GRAPH}/{cid}", params={"fields": "status_code,status", "access_token": tok}, timeout=30).json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG processing failed: {st}")
        time.sleep(4)
    p = requests.post(f"{GRAPH}/{uid}/media_publish", data={"creation_id": cid, "access_token": tok}, timeout=60).json()
    if "id" not in p:
        raise RuntimeError(f"IG publish failed: {p}")
    link = requests.get(f"{GRAPH}/{p['id']}", params={"fields": "permalink", "access_token": tok}, timeout=30).json()
    return {"post_id": p["id"], "permalink": link.get("permalink")}
