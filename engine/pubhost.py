"""Public media URLs for Instagram without a paid store.

public_url(local_path, key, content_type) tries the old media bucket first; when that is unreachable it publishes the
file on iRun's own GitHub Pages site (site-media/<key>), pushes it, and waits until the page serves it. Free.
"""
import os
import shutil
import subprocess
import time

import requests

import db

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PAGES = os.environ.get("IRUN_PAGES", "https://hsw365.github.io/iRUN")
_bucket_ok = {"v": None}


def _bucket(local_path, key, content_type, bucket):
    if _bucket_ok["v"] is False or not db.enabled():
        return None
    try:
        url = db.upload_public(local_path, key, content_type, bucket=bucket) if bucket else \
            db.upload_public(local_path, key, content_type=content_type)
        _bucket_ok["v"] = True
        return url
    except Exception as e:  # noqa: BLE001  store offline: fall back to Pages
        print(f"[pubhost] media store unreachable, using GitHub Pages ({type(e).__name__})")
        _bucket_ok["v"] = False
        return None


def _git(*a):
    subprocess.run(["git", *a], cwd=ROOT, check=True)


def public_url(local_path, key, content_type="image/jpeg", bucket=None):
    url = _bucket(local_path, key, content_type, bucket)
    if url:
        return url
    rel = os.path.join("site-media", key)
    dst = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.abspath(local_path) != dst:
        shutil.copyfile(local_path, dst)
    url = f"{PAGES}/{rel}"
    try:
        head = requests.head(url, timeout=20)
        same = head.ok and int(head.headers.get("content-length", -1)) == os.path.getsize(dst)
    except Exception:  # noqa: BLE001
        same = False
    if not same:
        _git("add", rel)
        if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode:
            _git("-c", "user.name=iRun", "-c", "user.email=hsw365media@gmail.com", "commit", "-qm", f"iRun media: {key}")
            for i in range(4):
                if subprocess.run(["git", "pull", "--rebase", "-q", "origin", "main"], cwd=ROOT).returncode == 0 and \
                        subprocess.run(["git", "push", "-q", "origin", "HEAD:main"], cwd=ROOT).returncode == 0:
                    break
                time.sleep(5)
        size = os.path.getsize(dst)
        for _ in range(36):  # Pages usually serves a new file within 1-3 minutes
            try:
                h = requests.head(url, timeout=20)
                if h.ok and int(h.headers.get("content-length", -1)) == size:
                    break
            except Exception:  # noqa: BLE001
                pass
            time.sleep(10)
        else:
            raise RuntimeError(f"Pages did not serve {rel} in time")
    return url
