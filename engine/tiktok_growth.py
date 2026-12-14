"""Read-only TikTok growth intelligence for an authorized iRUN account.

Run: python engine/tiktok_growth.py --account hoodstar365 --out /private/path/report.json
Requires approved Display API and user-authorized video.list + user.info.stats.
Run separately from publishing jobs because the existing token refresh rotates tokens.
"""
import argparse
import datetime as dt
import json
import os
import tempfile
from pathlib import Path

VIDEO_FIELDS = "id,create_time,title,video_description,duration,view_count,like_count,comment_count,share_count"
STATS_FIELDS = "follower_count,following_count,likes_count,video_count"


def request_data(session, method, path, token, fields, body=None):
    args = {"headers": {"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            "params": {"fields": fields}, "timeout": 30}
    if body is not None:
        args["json"] = body
    response = session.request(method, "https://open.tiktokapis.com/v2/" + path, **args)
    response.raise_for_status()
    payload = response.json()
    code = payload.get("error", {}).get("code")
    if code != "ok":
        raise RuntimeError("TikTok API error: " + str(code) + "; verify authorized scopes and app approval.")
    return payload["data"]


def report(profile, videos, previous=None, min_views=200):
    ranked = []
    for video in videos:
        counts = [video.get(k) for k in ("view_count", "like_count", "comment_count", "share_count")]
        if any(type(v) is not int or v < 0 for v in counts):
            continue
        views, likes, comments, shares = counts
        if views < min_views:
            continue
        ranked.append(dict(video, engagement_per_1000=round(1000*(likes+comments+shares)/views, 2),
                           shares_per_1000=round(1000*shares/views, 2)))
    ranked.sort(key=lambda v: (-v["shares_per_1000"], -v["engagement_per_1000"], v["id"]))
    now = profile.get("follower_count")
    old = (previous or {}).get("profile", {}).get("follower_count")
    delta = now-old if type(now) is int and type(old) is int else None
    return {"collected_at": dt.datetime.now(dt.timezone.utc).isoformat(), "profile": profile,
            "follower_change_since_previous_snapshot": delta, "videos_observed": len(videos),
            "ranked_videos": ranked,
            "recommendation": "Test original variations of top shared videos within the same niche; compare equal-age posts before scaling. Do not infer individual follower or sales attribution."}


def collect(session, token, max_pages=3):
    profile = request_data(session, "GET", "user/info/", token, STATS_FIELDS)["user"]
    videos, cursor, seen = [], None, set()
    for _ in range(max_pages):
        body = {"max_count": 20}
        if cursor is not None:
            body["cursor"] = cursor
        data = request_data(session, "POST", "video/list/", token, VIDEO_FIELDS, body)
        for video in data.get("videos", []):
            if video["id"] not in seen:
                videos.append(video)
                seen.add(video["id"])
        nxt = data.get("cursor")
        if not data.get("has_more") or nxt is None or nxt == cursor:
            break
        cursor = nxt
    return profile, videos


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--account", required=True)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--pages", type=int, default=3, choices=range(1, 11))
    a = p.parse_args()
    # Never accidentally overwrite an account's previous snapshot with another account's data.
    previous = json.loads(a.out.read_text()) if a.out.exists() else None
    if previous is not None and previous.get("account") != a.account:
        p.error("snapshot belongs to a different account")
    import requests
    import accounts
    import tiktok
    account = accounts.get(a.account)
    if "tiktok" not in account.get("platforms", []):
        p.error("account is not configured for TikTok")
    with requests.Session() as session:
        profile, videos = collect(session, tiktok.access_token(a.account), a.pages)
    result = dict(report(profile, videos, previous), account=a.account)
    # Private, atomic snapshot; never put tokens into the report.
    a.out.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=a.out.parent, prefix=".tiktok-growth-")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(result, f, indent=2)
            f.write("\n")
        os.replace(temp, a.out)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    print("TikTok growth snapshot saved:", a.out)


if __name__ == "__main__":
    main()
