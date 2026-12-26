"""Run Book to Movie studio jobs (irun_book_jobs): read + adapt queued books, film queued episodes.

  python engine/book_jobs.py --peek    # number of jobs waiting
  python engine/book_jobs.py           # work the oldest job one step (adapt, or film up to IRUN_BOOK_BATCH episodes)
This repo's logs are public: never print book text, file paths or dialogue (IRUN_QUIET=1 keeps the narrator quiet).
Finished episodes go to the public irun-media bucket under an unguessable path; nothing is posted anywhere.
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import traceback
import uuid

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, HERE)
import db  # noqa: E402

UPLOADS = "irun-video"
T = "irun_book_jobs"
BATCH = int(os.environ.get("IRUN_BOOK_BATCH", "3"))


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def set_job(jid, **f):
    f["updated_at"] = now()
    db.update(T, {"id": jid}, f)


def queued():
    return db.select(T, "status=in.(queued,render_queued)&order=updated_at.asc&limit=1&select=*")


def reap():
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for j in db.select(T, f"status=in.(adapting,rendering)&updated_at=lt.{cut}&select=id,status,plan"):
        back = "queued" if j["status"] == "adapting" else "render_queued"
        set_job(j["id"], status=back, progress="Restarting after an interrupted run")


def deliver(src):
    """Upload-ready copy: H.264 high, capped bitrate so a minute-long episode stays well under 50 MB."""
    import subprocess
    import editor
    editor.safe_master(src)  # Edit Studio mastering: -14 LUFS streaming loudness + detail polish (keeps original on error)
    out = src.rsplit(".", 1)[0] + "-web.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-c:v", "libx264", "-preset", "medium", "-crf", "21",
                    "-maxrate", "5M", "-bufsize", "10M", "-pix_fmt", "yuv420p", "-profile:v", "high",
                    "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out], check=True)
    if os.path.getsize(out) > 48 * 1048576:  # very long episode: one more pass at a lower cap
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-c:v", "libx264", "-preset", "medium",
                        "-crf", "24", "-maxrate", "3M", "-bufsize", "6M", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-b:a", "128k", "-movflags", "+faststart", out], check=True)
    return out


def write_series(plan, sdir):
    os.makedirs(sdir, exist_ok=True)
    json.dump(plan["cast"], open(os.path.join(sdir, "cast.json"), "w"), indent=2)
    json.dump({"episodes": plan["episodes"]}, open(os.path.join(sdir, "episodes.json"), "w"), indent=2)
    if plan.get("refs"):
        json.dump(plan["refs"], open(os.path.join(sdir, "refs.json"), "w"), indent=2)


def adapt_job(job, work):
    import book
    import movie
    jid = job["id"]
    sdir = os.path.join(work, "series")
    if job.get("series"):
        src = os.path.join(ROOT, "content", "movie", job["series"])
        cast = json.load(open(os.path.join(src, "cast.json")))
        eps = json.load(open(os.path.join(src, "episodes.json")))["episodes"]
        info = {"title": job["title"], "author": job["author"], "film": cast.get("film"), "episodes": len(eps),
                "chapters": [], "logline": "Scripted from the screenplay."}
    else:
        set_job(jid, progress="Reading your book")
        r = requests.get(f"{db.URL}/storage/v1/object/{UPLOADS}/{job['file_path']}",
                         headers={"apikey": db.KEY, "Authorization": f"Bearer {db.KEY}"}, timeout=300)
        r.raise_for_status()
        path = os.path.join(work, "book." + job["file_path"].rsplit(".", 1)[-1])
        open(path, "wb").write(r.content)
        set_job(jid, progress="Writing the screenplay, chapter by chapter")
        info = book.adapt(path, sdir, job["title"], job["author"], job["chapters"], job["eps"])
        cast = json.load(open(os.path.join(sdir, "cast.json")))
        eps = json.load(open(os.path.join(sdir, "episodes.json")))["episodes"]
    cast["quality"] = "cinema"
    plan = {"book": info, "cast": cast, "episodes": eps}
    set_job(jid, plan=plan, progress="Casting: one portrait per character")
    write_series(plan, sdir)
    try:
        # Casting previews must never initiate paid movie generation.
        if movie.FREE:
            movie.cast_refs(sdir, cast, None, os.path.join(work, "refs"))
    except Exception as e:  # noqa: BLE001  portraits are a preview; filming makes its own if this fails
        print("[book-jobs] cast portraits stopped:", str(e)[:200])
    rp = os.path.join(sdir, "refs.json")
    if os.path.exists(rp):
        plan["refs"] = json.load(open(rp))
    if job.get("render_eps"):  # episodes picked up front: go straight to filming
        set_job(jid, plan=plan, status="render_queued", error=None,
                progress=f"Script ready: {len(eps)} episodes. Filming {len(job['render_eps'])} now.")
    else:
        set_job(jid, plan=plan, status="ready", error=None,
                progress=f"Script ready: {len(eps)} episodes. Pick the ones to film.")
    print("[book-jobs] adapted", jid[:8], len(eps), "episodes")


def render_job(job, work):
    import movie
    jid = job["id"]
    plan = job["plan"]
    sdir = os.path.join(work, "series")
    write_series(plan, sdir)
    todo = list(job.get("render_eps") or [])
    aspects = ["9:16", "16:9"] if job["aspect"] == "both" else [job["aspect"]]
    videos = list(job.get("videos") or [])
    slug = "book-" + jid[:8]
    done = 0
    for n in todo[:BATCH]:
        for asp in aspects:
            movie.set_aspect(asp)
            set_job(jid, progress=f"Filming episode {n} ({'vertical' if asp == '9:16' else 'widescreen'})")
            out = os.path.join(work, f"ep{n:02d}-{asp.replace(':', 'x')}.mp4")
            rep = movie.build(slug, n, out, os.path.join(work, "w"), sdir)
            key = f"book/{jid}/{uuid.uuid4().hex[:12]}-ep{n:02d}-{asp.replace(':', 'x')}"
            url = db.upload_public(deliver(out), key + ".mp4", "video/mp4")
            poster = None  # the media bucket takes video only; the studio shows the video's first frame
            ep = next(e for e in plan["episodes"] if e["n"] == n)
            videos = [v for v in videos if not (v["n"] == n and v["aspect"] == asp)]
            videos.append({"n": n, "title": ep["title"], "aspect": asp, "url": url, "poster": poster,
                           "seconds": rep.get("duration"), "mode": rep.get("mode"), "at": now()})
            videos.sort(key=lambda v: (v["n"], v["aspect"]))
            set_job(jid, videos=videos)
            print("[book-jobs] filmed", jid[:8], "ep", n, asp, rep.get("duration"), "s", rep.get("mode"))
        done += 1
        left = todo[done:]
        set_job(jid, render_eps=left)
    left = todo[done:]
    set_job(jid, status="render_queued" if left else "ready",
            progress=(f"{len(left)} episode(s) still filming" if left else f"{len(videos)} video(s) ready to watch"))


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
    work = tempfile.mkdtemp(prefix="book-job-")
    step = "adapting" if job["status"] == "queued" else "rendering"
    set_job(job["id"], status=step, started_at=now())
    try:
        (adapt_job if step == "adapting" else render_job)(job, work)
    except BaseException as e:  # noqa: BLE001
        traceback.print_exc()
        msg = str(e)[:300] if isinstance(e, ValueError) or str(e).startswith("Cinema quality:") else (
            "Reading or writing the script failed. Tap Retry." if step == "adapting" else
            "Filming stopped early. Tap Retry to pick up where it left off.")
        set_job(job["id"], status="failed", error=msg)
        raise SystemExit(1)
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    if "--peek" not in sys.argv:  # peek prints only the count (read by the workflow)
        __import__("budget").preflight("book_jobs")  # iRun credit check: no surprise limits before a big job
    main()
