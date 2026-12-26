"""Render queued Talking Face orders (irun_face_jobs) with engine/talkingface.py.

  python engine/face_jobs.py --peek    # number of jobs waiting
  python engine/face_jobs.py           # render the oldest one
This repo's logs are public: never print scripts, names or emails.
"""
import datetime as dt
import os
import shutil
import sys
import tempfile
import traceback

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import db  # noqa: E402

UPLOADS = "irun-video"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def queued():
    return db.select("irun_face_jobs", "status=eq.queued&order=created_at.asc&limit=1&select=*")


def reap():
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for j in db.select("irun_face_jobs", f"status=eq.rendering&started_at=lt.{cut}&select=id"):
        db.update("irun_face_jobs", {"id": j["id"]}, {"status": "failed", "finished_at": now(),
                  "error": "The render stopped early. It did not use up a video. Please try again."})


def render(job):
    import talkingface
    jid = job["id"]
    work = tempfile.mkdtemp(prefix="face-job-")
    local = None
    try:
        spec = {"face": "ai", "face_prompt": job.get("face_prompt"), "script": job["script"], "voice": "narrator",
                "brand": (job.get("brand") or "iRUN BY HSW365").upper(), "tag": "MADE WITH AI",
                "accent": job.get("accent") or "#22d3ee"}
        if job.get("link"):
            spec["qr"] = job["link"]
        if job.get("photo_path"):
            if not job.get("consent"):
                raise RuntimeError("no consent on file")
            r = requests.get(f"{db.URL}/storage/v1/object/{UPLOADS}/{job['photo_path']}",
                             headers={"apikey": db.KEY, "Authorization": f"Bearer {db.KEY}"}, timeout=120)
            r.raise_for_status()
            os.makedirs(os.path.join(talkingface.FACES, "_orders"), exist_ok=True)
            rel = f"assets/faces/_orders/{jid}.{job['photo_path'].rsplit('.', 1)[-1]}"
            local = os.path.join(talkingface.ROOT, rel)
            with open(local, "wb") as f:
                f.write(r.content)
            spec["face"] = rel
        out = os.path.join(work, "video.mp4")
        talkingface.build(spec, out, seed=int(jid[:6], 16))
        url = db.upload_public(out, f"face/{jid}.mp4", "video/mp4")
        db.update("irun_face_jobs", {"id": jid}, {"status": "done", "video_url": url, "finished_at": now()})
        print("[face-jobs] done", jid[:8])
    finally:
        if local and os.path.exists(local):
            os.remove(local)
        shutil.rmtree(work, ignore_errors=True)


def main():
    if not db.enabled():
        raise SystemExit("SUPABASE_URL / SUPABASE_SERVICE_KEY not set")
    if "--peek" in sys.argv:
        reap()
        print(len(queued()))
        return
    jobs = queued()
    if not jobs:
        return
    job = jobs[0]
    db.update("irun_face_jobs", {"id": job["id"]}, {"status": "rendering", "started_at": now()})
    try:
        render(job)
    except BaseException:  # noqa: BLE001  (talkingface exits with SystemExit on failure)
        traceback.print_exc()
        db.update("irun_face_jobs", {"id": job["id"]}, {"status": "failed", "finished_at": now(),
                  "error": "The render failed. It did not use up a video. Try a clear, front-facing photo."})
        raise SystemExit(1)


if __name__ == "__main__":
    if "--peek" not in sys.argv:  # peek prints only the count (read by the workflow)
        __import__("budget").preflight("face_jobs")  # iRun credit check: no surprise limits before a big job
    main()
