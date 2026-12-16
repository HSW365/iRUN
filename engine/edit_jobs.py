"""Run iRun Edit Studio jobs (irun_edit_jobs): download the timeline's media, render every export, save for review.

  python engine/edit_jobs.py --peek    # number of jobs waiting
  python engine/edit_jobs.py           # render the oldest queued edit
This repo's logs are public: never print titles, text, URLs or file paths. Nothing is posted anywhere; finished
videos go to the public irun-media bucket under an unguessable path for the owner to watch and download.
"""
import datetime as dt
import os
import re
import shutil
import sys
import tempfile
import traceback
import urllib.parse
import uuid

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import db  # noqa: E402
import editor  # noqa: E402

T = "irun_edit_jobs"
UPLOADS = "irun-edit"  # private bucket for the owner's raw uploads (edit/<uuid>.<ext>)
EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".jpg", ".jpeg", ".png", ".webp", ".mp3", ".wav", ".m4a", ".aac",
       ".ogg"}
MAX_BYTES = 600 * 1048576
UPLOAD_RE = re.compile(r"^edit/[0-9a-f-]{36}\.(mp4|mov|m4v|webm|mkv|jpg|jpeg|png|webp|mp3|wav|m4a|aac|ogg)$")


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def set_job(jid, **f):
    f["updated_at"] = now()
    db.update(T, {"id": jid}, f)


def allowed_url(src):
    """Only media this project owns: its own storage, or the iRun site. Anything else is refused."""
    u = urllib.parse.urlparse(src)
    if u.scheme != "https":
        return False
    own = urllib.parse.urlparse(db.URL).netloc
    if u.netloc == own and u.path.startswith("/storage/v1/object/public/"):
        return True
    return u.netloc == "hsw365.github.io" and u.path.startswith("/iRUN/")


def fetch(src, dest):
    if UPLOAD_RE.match(src):
        url = f"{db.URL}/storage/v1/object/{UPLOADS}/{src}"
        headers = {"apikey": db.KEY, "Authorization": f"Bearer {db.KEY}"}
        ext = os.path.splitext(src)[1].lower()
    elif allowed_url(src):
        url, headers = src, {}
        ext = os.path.splitext(urllib.parse.urlparse(src).path)[1].lower()
    else:
        raise ValueError("One clip points somewhere iRun can't read. Re-add it from your media bin.")
    if ext not in EXT:
        raise ValueError("One file isn't a video, photo or audio file iRun can use.")
    path = dest + ext
    got = 0
    with requests.get(url, headers=headers, timeout=600, stream=True) as r:
        if r.status_code == 404:
            raise ValueError("One of your clips was deleted. Remove it from the timeline and render again.")
        r.raise_for_status()
        with open(path, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                got += len(chunk)
                if got > MAX_BYTES:
                    raise ValueError("One file is too large to edit (600 MB max).")
                f.write(chunk)
    return path


def queued():
    return db.select(T, "status=eq.queued&order=updated_at.asc&limit=1&select=*")


def reap():
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=6)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for j in db.select(T, f"status=eq.rendering&updated_at=lt.{cut}&select=id"):
        set_job(j["id"], status="queued", pct=0, progress="Restarting after an interrupted run")


def deliver(src):
    """Phone-friendly copy under the bucket's size limit (long edits get one more pass at a lower cap)."""
    if os.path.getsize(src) <= 95 * 1048576:
        return src
    out = src.rsplit(".", 1)[0] + "-web.mp4"
    editor.sh(["ffmpeg", "-y", "-v", "error", "-i", src, "-c:v", "libx264", "-preset", "medium", "-crf", "21",
               "-maxrate", "5M", "-bufsize", "10M", "-pix_fmt", "yuv420p", "-profile:v", "high", "-c:a", "copy",
               "-movflags", "+faststart", out])
    if os.path.getsize(out) > 95 * 1048576:
        editor.sh(["ffmpeg", "-y", "-v", "error", "-i", src, "-c:v", "libx264", "-preset", "medium", "-crf", "24",
                   "-maxrate", "3M", "-bufsize", "6M", "-pix_fmt", "yuv420p", "-c:a", "copy",
                   "-movflags", "+faststart", out])
    return out


def run(job, work):
    jid = job["id"]
    spec = editor.sanitize(job["spec"])
    last = {"p": -1}

    def progress(p, msg):
        if p != last["p"]:
            last["p"] = p
            try:
                set_job(jid, pct=max(0, min(99, int(p))), progress=msg)
            except Exception:  # noqa: BLE001  a missed progress write never stops a render
                pass

    res = editor.render(spec, fetch, os.path.join(work, "out"), work, progress)
    outputs = []
    key = f"edit/{jid}/{uuid.uuid4().hex[:12]}"
    for r in res:
        tag = r["aspect"].replace(":", "x").replace(".", "")
        url = db.upload_public(deliver(r["path"]), f"{key}-{tag}.mp4", "video/mp4")
        outputs.append({"aspect": r["aspect"], "url": url, "seconds": r["seconds"], "at": now()})
    set_job(jid, status="done", pct=100, outputs=outputs, error=None,
            progress=f"{len(outputs)} video{'s' if len(outputs) > 1 else ''} ready")
    print("[edit-jobs] done", jid[:8], [o["aspect"] for o in outputs])


def main():
    if not db.enabled():
        raise SystemExit("SUPABASE_URL / SUPABASE_SERVICE_KEY not set")
    reap()
    jobs = queued()
    if "--peek" in sys.argv:
        print(len(jobs))
        return
    if not jobs:
        return
    job = jobs[0]
    work = tempfile.mkdtemp(prefix="edit-job-")
    set_job(job["id"], status="rendering", pct=1, started_at=now(), progress="Starting the render", error=None)
    try:
        run(job, work)
    except BaseException as e:  # noqa: BLE001
        traceback.print_exc()
        msg = str(e)[:300] if isinstance(e, ValueError) else "The render stopped early. Tap Retry."
        set_job(job["id"], status="failed", error=msg)
        raise SystemExit(1)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
