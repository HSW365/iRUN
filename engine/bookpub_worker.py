"""BookPub365 Movie Studio worker: films one BookPub365 series with iRun's Book to Movie engine.

BookPub365 (the book publishing app) starts this with workflow_dispatch (series_id, base). One run:
  1. reads the series from BookPub365, signed in with this run's GitHub OIDC token (no shared secret),
  2. if there is no script yet: downloads the author's PDF, writes the screenplay (engine/book.py) and sends the
     episode list back,
  3. films the episodes the author booked (engine/movie.py, free motion route), uploading each finished MP4 back,
  4. posts episodes the owner approved for @HOODSTAR365 (owner series only, channel id checked).
Authors' own YouTube posting happens in BookPub365 itself with their own Google login. Nothing else is posted.
This repo's logs are public: never print book text, dialogue or links with tokens (IRUN_QUIET=1).

  python engine/bookpub_worker.py SERIES_ID [--base https://bookpub365.onrender.com]
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
import traceback

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import time

KEY = os.environ.get("BOOKPUB_WORKER_KEY", "")
BATCH = int(os.environ.get("BOOKPUB_BATCH", "3"))
HOODSTAR = "UCTz6a3sFfvLiAVRJzAqZRKw"  # @HOODSTAR365
LOOKS = {
    "cinematic": "",
    "noir": " High-contrast black-and-white film noir lighting, hard shadows, rain-slick streets.",
    "documentary": " Handheld documentary realism, natural light, observational framing.",
    "anime": " Hand-drawn anime film style, painterly backgrounds, expressive faces.",
}


class Api:
    def __init__(self, base, sid):
        self.base, self.sid = base.rstrip("/"), sid
        self._tok, self._exp = "", 0

    @property
    def h(self):
        """A fresh GitHub Actions OIDC token (audience bookpub365); BookPub365 checks it came from this workflow."""
        if KEY:
            return {"X-Worker-Key": KEY}
        if time.time() > self._exp:
            url, bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL"), os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
            if not url or not bearer:
                raise SystemExit("No OIDC token: run this from the bookpub-series workflow (id-token: write)")
            r = requests.get(url + "&audience=bookpub365", headers={"Authorization": "bearer " + bearer}, timeout=30)
            r.raise_for_status()
            self._tok, self._exp = r.json()["value"], time.time() + 240
        return {"Authorization": "Bearer " + self._tok}

    def get(self):
        r = requests.get(f"{self.base}/api/worker/series/{self.sid}", headers=self.h, timeout=120)
        r.raise_for_status()
        return r.json()["series"]

    def set(self, **f):
        r = requests.post(f"{self.base}/api/worker/series/{self.sid}", headers=self.h, json=f, timeout=120)
        r.raise_for_status()

    def put_episode(self, n, path, seconds):
        with open(path, "rb") as fh:
            r = requests.put(f"{self.base}/api/worker/series/{self.sid}/episode/{n}", data=fh, timeout=900,
                             headers={**self.h, "Content-Type": "video/mp4", "X-Seconds": str(int(seconds or 0))})
        r.raise_for_status()

    def get_episode(self, n, out):
        r = requests.get(f"{self.base}/api/worker/series/{self.sid}/episode/{n}", headers=self.h, timeout=600)
        r.raise_for_status()
        open(out, "wb").write(r.content)
        return out


def brand(cast, s, base):
    """BookPub365 authors get their own end card; the founder's series keep @HOODSTAR365."""
    cast["credit"] = f"FROM THE BOOK BY {str(s.get('author') or '').upper()}"[:60]
    if s.get("post"):
        return cast
    cast.update(follow="READ THE FULL BOOK", link=f"{base}/book/{s.get('slug') or ''}".rstrip("/"),
                qr_label="SCAN TO READ THE BOOK", next_note="NEXT EPISODE SOON")
    return cast


def adapt(api, s, work, base):
    import book
    sdir = os.path.join(work, "series")
    api.set(status="adapting", progress="Reading your book")
    pdf = os.path.join(work, "book.pdf")
    r = requests.get(s["pdf"], timeout=600)
    r.raise_for_status()
    open(pdf, "wb").write(r.content)
    want = int(s.get("episodes") or 5)
    outline = book.adapt(pdf, sdir, s["title"], s.get("author") or "", plan_only=True, log=lambda *a: None)
    chapters = len(outline["chapters"]) or 1
    per = max(1, min(5, -(-want // chapters)))
    api.set(progress="Writing the screenplay, chapter by chapter")
    info = book.adapt(pdf, sdir, s["title"], s.get("author") or "", f"1-{min(chapters, want)}", str(per),
                      log=lambda *a: None)
    cast = json.load(open(os.path.join(sdir, "cast.json")))
    eps = json.load(open(os.path.join(sdir, "episodes.json")))["episodes"][:want]
    cast["look"] = (cast.get("look") or "") + LOOKS.get(s.get("look") or "cinematic", "")
    cast = brand(cast, s, base)
    plan = {"cast": cast, "episodes": eps}
    api.set(plan=plan, logline=info.get("logline") or "", status="render_queued" if s.get("renderEps") else "ready",
            progress=f"Script ready: {len(eps)} episodes",
            eps=[{"n": e["n"], "title": e.get("title", f"Episode {e['n']}"), "logline": e.get("next") and f"Next: {e['next']}" or ""} for e in eps])
    return plan


def film(api, s, plan, work):
    import movie
    from book_jobs import deliver, write_series
    sdir = os.path.join(work, "series")
    write_series(plan, sdir)
    todo = [n for n in (s.get("renderEps") or []) if any(e["n"] == n for e in plan["episodes"])]
    movie.set_aspect(s.get("aspect") or "9:16")
    for n in todo[:BATCH]:
        title = next(e for e in plan["episodes"] if e["n"] == n).get("title", "")
        api.set(status="rendering", progress=f"Filming episode {n}: {title}")
        out = os.path.join(work, f"ep{n:02d}.mp4")
        rep = movie.build("bookpub-" + s["id"][:8], n, out, os.path.join(work, "w"), sdir)
        api.put_episode(n, deliver(out), rep.get("duration"))
        print("[bookpub] filmed episode", n, rep.get("duration"), "s")
    left = [n for n in todo[BATCH:]]
    api.set(status="render_queued" if left else "ready", renderEps=left,
            progress=f"{len(left)} episode(s) still filming" if left else "Episodes ready to watch")
    return bool(left)


def post_hoodstar(api, s, work):
    """Owner series only: post the episodes he approved to @HOODSTAR365."""
    import youtube
    if not s.get("post"):
        return
    for e in s.get("eps") or []:
        meta = e.get("postWanted")
        if not meta or e.get("youtube") or not e.get("videoKey"):
            continue
        tok = youtube.access_token()
        me = requests.get("https://www.googleapis.com/youtube/v3/channels", params={"part": "id", "mine": "true"},
                          headers={"Authorization": f"Bearer {tok}"}, timeout=30).json()
        if ((me.get("items") or [{}])[0].get("id")) != HOODSTAR:
            raise RuntimeError("YouTube login is not @HOODSTAR365; nothing posted")
        path = api.get_episode(e["n"], os.path.join(work, f"post{e['n']}.mp4"))
        size = os.path.getsize(path)
        init = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                             headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                                      "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                             json={"snippet": {"title": meta["title"][:100], "description": meta["description"][:4900],
                                               "tags": meta.get("tags", [])[:15], "categoryId": "1"},
                                   "status": {"privacyStatus": meta.get("privacy", "public"), "selfDeclaredMadeForKids": False}},
                             timeout=60)
        init.raise_for_status()
        with open(path, "rb") as f:
            up = requests.put(init.headers["Location"], data=f, timeout=900, headers={"Content-Type": "video/mp4"})
        up.raise_for_status()
        vid = up.json()["id"]
        url = f"https://youtube.com/shorts/{vid}" if (s.get("aspect") or "9:16") == "9:16" else f"https://youtube.com/watch?v={vid}"
        api.set(posted={"n": e["n"], "url": url})
        print("[bookpub] posted episode", e["n"], "to @HOODSTAR365")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("series_id")
    ap.add_argument("--base", default=os.environ.get("BOOKPUB_URL", "https://bookpub365.onrender.com"))
    a = ap.parse_args()
    api = Api(a.base, a.series_id)
    s = api.get()
    work = tempfile.mkdtemp(prefix="bookpub-")
    try:
        plan = s.get("plan")
        if not plan:
            plan = adapt(api, s, work, a.base)
            s = api.get()
        more = film(api, s, plan, work) if s.get("renderEps") else False
        post_hoodstar(api, api.get(), work)
        if more:
            print("MORE=1")
    except BaseException as e:  # noqa: BLE001
        traceback.print_exc()
        msg = str(e)[:300] if isinstance(e, ValueError) or str(e).startswith("Cinema quality:") else \
            "The studio stopped early. It will pick up where it left off on the next run."
        try:
            api.set(status="failed", error=msg)
        except Exception:  # noqa: BLE001
            pass
        raise SystemExit(1)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
