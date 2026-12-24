"""Pinterest API v5: post an image or a video as a Pin. Logins are made on pinterest.html (irun-pin-auth function)
and stored in Supabase irun_tokens as "pinterest:<account>"; the app keys sit in irun_settings
(pinterest_app_id / pinterest_app_secret) unless PINTEREST_APP_ID / PINTEREST_APP_SECRET are set.

Apps that only have Trial access get their writes refused in production, so a refused write is retried on the
sandbox host. Those Pins are visible only to the account owner until Pinterest grants Standard access.
"""
import base64
import datetime as dt
import json
import os
import time

import requests

import db

API = "https://api.pinterest.com/v5"
SANDBOX = "https://api-sandbox.pinterest.com/v5"


def _setting(key):
    rows = db.select("irun_settings", f"key=eq.{key}&select=value")
    return rows[0]["value"] if rows else None


def keys():
    app_id, secret = os.environ.get("PINTEREST_APP_ID", ""), os.environ.get("PINTEREST_APP_SECRET", "")
    if (not app_id or not secret) and db.enabled():
        app_id = app_id or _setting("pinterest_app_id") or ""
        secret = secret or _setting("pinterest_app_secret") or ""
    return app_id, secret


def default_board(account):
    raw = _setting(f"pinterest_board:{account}") if db.enabled() else None
    try:
        return (json.loads(raw) or {}).get("id") if raw else None
    except (ValueError, AttributeError):
        return None


def access_token(account):
    name = f"pinterest:{account}"
    rows = db.select("irun_tokens", f"name=eq.{name}&select=value,refresh_value,expires_at")
    if not rows or not rows[0].get("value"):
        raise RuntimeError(f"Pinterest isn't connected for @{account}. Connect it on pinterest.html.")
    row = rows[0]
    exp = row.get("expires_at")
    soon = not exp or dt.datetime.fromisoformat(exp.replace("Z", "+00:00")) < dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1)
    if not soon or not row.get("refresh_value"):
        return row["value"]
    app_id, secret = keys()
    if not (app_id and secret):
        return row["value"]
    auth = base64.b64encode(f"{app_id}:{secret}".encode()).decode()
    r = requests.post(f"{API}/oauth/token", headers={"Authorization": f"Basic {auth}"},
                      data={"grant_type": "refresh_token", "refresh_token": row["refresh_value"], "continuous_refresh": "true"},
                      timeout=30).json()
    if "access_token" not in r:
        return row["value"]
    expires = (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=int(r.get("expires_in") or 2592000))).isoformat()
    db.set_token(name, r["access_token"], r.get("refresh_token") or row["refresh_value"], expires)
    return r["access_token"]


def _write(tok, path, payload):
    """POST to Pinterest; a refused write from a Trial app is retried on the sandbox host. Returns (json, sandbox)."""
    h = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
    r = requests.post(API + path, headers=h, json=payload, timeout=60)
    if r.status_code in (401, 403):
        r2 = requests.post(SANDBOX + path, headers=h, json=payload, timeout=60)
        if r2.ok:
            return r2.json(), True
    if not r.ok:
        raise RuntimeError(f"Pinterest {r.status_code}: {r.text[:300]}")
    return r.json(), False


def _pin_payload(board, title, description, link, alt):
    p = {"board_id": str(board), "title": (title or "")[:100], "description": (description or "")[:800]}
    if link:
        p["link"] = link[:2048]
    if alt:
        p["alt_text"] = alt[:500]
    return p


def _result(pin, sandbox):
    out = {"pin_id": pin.get("id")}
    if pin.get("id") and not sandbox:
        out["pin_url"] = f"https://www.pinterest.com/pin/{pin['id']}/"
    if sandbox:
        out["pin_sandbox"] = True
    return out


def publish_image(image_url, title, description, link="", account="hoodstar365", board=None, alt=""):
    import humanize
    title, description = humanize.text(title, kind="title"), humanize.text(description, kind="caption")
    board = board or default_board(account)
    if not board:
        raise RuntimeError(f"Pick a Pinterest board for @{account} on pinterest.html.")
    tok = access_token(account)
    payload = _pin_payload(board, title, description, link, alt)
    payload["media_source"] = {"source_type": "image_url", "url": image_url}
    pin, sandbox = _write(tok, "/pins", payload)
    return _result(pin, sandbox)


def publish_video(video_path, title, description, link="", account="hoodstar365", board=None, alt="", cover_url=""):
    board = board or default_board(account)
    if not board:
        raise RuntimeError(f"Pick a Pinterest board for @{account} on pinterest.html.")
    tok = access_token(account)
    reg, sandbox = _write(tok, "/media", {"media_type": "video"})
    with open(video_path, "rb") as f:
        up = requests.post(reg["upload_url"], data=reg.get("upload_parameters") or {}, files={"file": f}, timeout=600)
    if up.status_code >= 300:
        raise RuntimeError(f"Pinterest video upload {up.status_code}: {up.text[:200]}")
    base = SANDBOX if sandbox else API
    for _ in range(60):  # up to ~10 minutes of processing
        st = requests.get(f"{base}/media/{reg['media_id']}", headers={"Authorization": f"Bearer {tok}"}, timeout=30).json()
        if st.get("status") == "succeeded":
            break
        if st.get("status") == "failed":
            raise RuntimeError(f"Pinterest couldn't process the video: {st}")
        time.sleep(10)
    else:
        raise RuntimeError("Pinterest is still processing the video; try again later.")
    payload = _pin_payload(board, title, description, link, alt)
    media = {"source_type": "video_id", "media_id": reg["media_id"]}
    if cover_url:
        media["cover_image_url"] = cover_url
    else:
        media["cover_image_key_frame_time"] = 1
    payload["media_source"] = media
    pin, sb2 = _write(tok, "/pins", payload)
    return _result(pin, sandbox or sb2)
