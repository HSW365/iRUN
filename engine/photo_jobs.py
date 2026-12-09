"""Render queued Photoshoot orders (irun_photo_jobs) with engine/photoshoot.py.

  python engine/photo_jobs.py --peek    # number of jobs waiting
  python engine/photo_jobs.py           # render the oldest one
This repo's logs are public: never print names, emails or photo paths.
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
import photoshoot  # noqa: E402

UPLOADS = "irun-video"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def queued():
    return db.select("irun_photo_jobs", "status=eq.queued&order=created_at.asc&limit=1&select=*")


def reap():
    cut = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for j in db.select("irun_photo_jobs", f"status=eq.rendering&started_at=lt.{cut}&select=id"):
        db.update("irun_photo_jobs", {"id": j["id"]}, {"status": "failed", "finished_at": now(),
                  "error": "The render stopped early. It did not use up a photo. Please try again."})


def render(job):
    jid = job["id"]
    if not job.get("consent"):
        raise RuntimeError("no consent on file")
    work = tempfile.mkdtemp(prefix="photo-job-")
    tmp_name = f"photo-src/{jid}.{job['photo_path'].rsplit('.', 1)[-1]}"
    try:
        r = requests.get(f"{db.URL}/storage/v1/object/{UPLOADS}/{job['photo_path']}",
                         headers={"apikey": db.KEY, "Authorization": f"Bearer {db.KEY}"}, timeout=120)
        r.raise_for_status()
        src = os.path.join(work, "src." + job["photo_path"].rsplit(".", 1)[-1])
        with open(src, "wb") as f:
            f.write(r.content)
        ctype = "image/png" if src.endswith("png") else "image/webp" if src.endswith("webp") else "image/jpeg"
        src_url = db.upload_public(src, tmp_name, ctype)
        paths = photoshoot.make(src_url, job["mode"], job.get("choice"), int(jid[:6], 16), os.path.join(work, "out"))
        urls = [db.upload_public(p, f"photo/{jid}-{i + 1}.jpg", "image/jpeg") for i, p in enumerate(paths)]
        db.update("irun_photo_jobs", {"id": jid}, {"status": "done", "result_urls": urls, "finished_at": now()})
        print("[photo-jobs] done", jid[:8])
    finally:
        try:  # the temporary public copy of the source photo must not stay online
            requests.delete(f"{db.URL}/storage/v1/object/{db.BUCKET}/{tmp_name}",
                            headers={"apikey": db.KEY, "Authorization": f"Bearer {db.KEY}"}, timeout=30)
        except Exception:  # noqa: BLE001
            pass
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
    db.update("irun_photo_jobs", {"id": job["id"]}, {"status": "rendering", "started_at": now()})
    try:
        render(job)
    except BaseException:  # noqa: BLE001
        traceback.print_exc()
        db.update("irun_photo_jobs", {"id": job["id"]}, {"status": "failed", "finished_at": now(),
                  "error": "The render failed. It did not use up a photo. Try a clear photo with your face visible."})
        raise SystemExit(1)


if __name__ == "__main__":
    main()
