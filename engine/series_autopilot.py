"""Daily series autopilot (owner Jan 1 2027): one episode a day, every series in order, in iRun.

  python engine/series_autopilot.py pick            -> prints "series episode" for today's job, or nothing
  python engine/series_autopilot.py finish S N MP4  -> uploads to YouTube, queues the Instagram Reel, advances
A series whose folder content/movie/<series>/episodes.json does not exist yet waits for its script.
Nothing here spends money: filming is the free route, uploads use the owner's own logins.
"""
import datetime as dt
import json
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
CFG = os.path.join(ROOT, "config", "series_autopilot.json")
POSTS = os.path.join(ROOT, "config", "flyer_posts.json")


def load():
    return json.load(open(CFG))


def save(c):
    json.dump(c, open(CFG, "w"), indent=2, ensure_ascii=False)
    open(CFG, "a").write("\n")


def episodes(series):
    p = os.path.join(ROOT, "content", "movie", series, "episodes.json")
    return json.load(open(p))["episodes"] if os.path.exists(p) else None


def current(c):
    for q in c["queue"]:
        eps = episodes(q["series"])
        if eps is None:
            q["waiting"] = "script"
            continue
        q.pop("waiting", None)
        last = q.get("last") or max(e["n"] for e in eps)
        if q["next"] <= last:
            return q, next(e for e in eps if e["n"] == q["next"])
    return None, None


def yt_upload(c, mp4, title, desc):
    import requests
    import youtube
    try:
        import yt_agents
        tok = yt_agents.access_token(c["youtube"]["account"])
    except Exception:  # noqa: BLE001
        tok = None
    if not tok:
        tok = youtube.access_token(youtube.accounts.YT_MAIN) if os.environ.get("YOUTUBE_REFRESH_TOKEN") else None
    if not tok:
        raise RuntimeError("no YouTube login")
    r = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "snippet", "mine": "true"},
                     headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    got = [x.get("snippet", {}).get("customUrl", "").lower().lstrip("@") for x in r.json().get("items", [])] if r.ok else []
    want = c["youtube"]["handle"].lower().lstrip("@")
    if got != [want]:
        raise RuntimeError(f"YouTube login is {got}, not @{want}")
    size = os.path.getsize(mp4)
    meta = {"snippet": {"title": title[:100], "description": desc[:4900], "categoryId": "24"},
            "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True}}
    init = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                         headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                                  "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                         json=meta, timeout=60)
    if init.status_code != 200 or "Location" not in init.headers:
        raise RuntimeError(f"upload start {init.status_code}")
    with open(mp4, "rb") as f:
        up = requests.put(init.headers["Location"], data=f, timeout=900,
                          headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
    if up.status_code not in (200, 201):
        raise RuntimeError(f"upload {up.status_code}")
    return f"https://www.youtube.com/shorts/{up.json()['id']}"


def texts(q, ep):
    title = f"{q['title']} Ep. {ep['n']}: {ep['title']} #shorts"
    desc = f"Episode {ep['n']} of {q['title']}, from the book by Elvin Torres Sr. New episode every day. #{q['title'].replace(' ', '').replace(',', '').replace('?', '')} #ElvinTorresSr #HSW365Media"
    return title, desc


def queue_reel(c, q, ep, rel):
    items = json.load(open(POSTS))
    pid = f"{q['series']}-ep{ep['n']:02d}-reel"
    if any(x["id"] == pid for x in items):
        return
    title, desc = texts(q, ep)
    items.append({"id": pid, "video": rel, "kind": "reel", "account": c["instagram"], "owner_ok": True,
                  "campaign": f"{q['series']}-autopilot", "caption": title.replace(" #shorts", "") + "\n\n" + desc,
                  "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "done": False})
    json.dump(items, open(POSTS, "w"), indent=1, ensure_ascii=False)


def retry_pending(c):
    left = []
    for p in c.get("youtube_pending", []):
        mp4 = os.path.join(ROOT, p["file"])
        try:
            if not os.path.exists(mp4):
                raise RuntimeError("file missing")
            p["youtube"] = yt_upload(c, mp4, p["title"], p["desc"])
            c["done"].append(p)
            print("[autopilot] uploaded pending", p["title"], p["youtube"])
        except Exception as e:  # noqa: BLE001
            print("[autopilot] still pending:", p["title"], e)
            left.append(p)
    c["youtube_pending"] = left


def main():
    c = load()
    if sys.argv[1] == "pick":
        q, ep = current(c)
        save(c)
        print(f"{q['series']} {ep['n']}" if q else "")
        return
    series, n, mp4 = sys.argv[2], int(sys.argv[3]), sys.argv[4]
    q = next(x for x in c["queue"] if x["series"] == series)
    ep = next(e for e in episodes(series) if e["n"] == n)
    rel = f"assets/movie/{series}/ep{n:02d}.mp4"
    os.makedirs(os.path.join(ROOT, os.path.dirname(rel)), exist_ok=True)
    subprocess.run(["cp", mp4, os.path.join(ROOT, rel)], check=True)
    title, desc = texts(q, ep)
    rec = {"series": series, "n": n, "title": title, "desc": desc, "file": rel,
           "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    retry_pending(c)
    try:
        rec["youtube"] = yt_upload(c, mp4, title, desc)
        c["done"].append(rec)
        print("[autopilot] YouTube:", rec["youtube"])
    except Exception as e:  # noqa: BLE001
        print("[autopilot] YouTube waits:", e)
        c["youtube_pending"].append(rec)
    queue_reel(c, q, ep, rel)
    q["next"] = n + 1
    save(c)


if __name__ == "__main__":
    main()
