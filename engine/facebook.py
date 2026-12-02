"""Facebook Page Reels publishing (Graph API video_reels: start, upload, finish).

A Reel is a vertical video, 3 to 90 seconds. Posts go to a Facebook Page, not a personal profile.
One-time login per Page: python engine/facebook_auth.py --account hoodstar365
The Page token is saved in irun_tokens as facebook:<account> (value = Page token, refresh_value = Page id).
For the lead account you can instead set GitHub secrets FACEBOOK_PAGE_ID and FACEBOOK_PAGE_TOKEN.
"""
import os
import time

import requests

import accounts
import db

GRAPH = "https://graph.facebook.com/v23.0"


def credentials(account=accounts.LEAD):
    """(page_token, page_id) for this account's Page."""
    stored = db.get_token(accounts.token_name("facebook", account)) if db.enabled() else None
    tok = (stored or {}).get("value")
    pid = (stored or {}).get("refresh_value")
    if not (tok and pid) and account == accounts.LEAD:
        tok = tok or os.environ.get("FACEBOOK_PAGE_TOKEN")
        pid = pid or os.environ.get("FACEBOOK_PAGE_ID")
    if not (tok and pid):
        raise RuntimeError(f"No Facebook Page login for @{account}. Run engine/facebook_auth.py --account {account} once.")
    return tok, pid


def _check(resp, what):
    try:
        body = resp.json()
    except ValueError:
        body = {"raw": resp.text[:300]}
    if not resp.ok or "error" in body:
        raise RuntimeError(f"Facebook {what} failed: {resp.status_code} {str(body)[:400]}")
    return body


def publish(video_path, description, account=accounts.LEAD):
    tok, pid = credentials(account)
    start = _check(requests.post(f"{GRAPH}/{pid}/video_reels", timeout=60,
                                 data={"upload_phase": "start", "access_token": tok}), "upload start")
    vid, upload_url = start["video_id"], start["upload_url"]
    size = os.path.getsize(video_path)
    with open(video_path, "rb") as f:
        up = requests.post(upload_url, data=f, timeout=900, headers={
            "Authorization": f"OAuth {tok}", "offset": "0", "file_size": str(size)})
    _check(up, "video upload")
    fin = _check(requests.post(f"{GRAPH}/{pid}/video_reels", timeout=60, data={
        "upload_phase": "finish", "video_id": vid, "video_state": "PUBLISHED",
        "description": description[:2200], "access_token": tok}), "publish")
    status = {}
    for _ in range(40):  # processing usually takes under two minutes
        time.sleep(6)
        status = requests.get(f"{GRAPH}/{vid}", timeout=30,
                              params={"fields": "status", "access_token": tok}).json().get("status", {})
        phase = (status.get("publishing_phase") or {}).get("status")
        if phase == "complete" or status.get("video_status") == "ready" and phase in (None, "complete"):
            break
        if status.get("video_status") == "error" or phase == "error":
            raise RuntimeError(f"Facebook processing failed: {status}")
    else:
        print(f"[facebook] still processing after 4 minutes: {status}")
    return {"post_id": vid, "page_id": pid, "success": fin.get("success"),
            "url": f"https://www.facebook.com/reel/{vid}"}
