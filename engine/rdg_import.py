"""Copy the Respect Da Game back catalog off Spotify for Creators onto his own storage (his yes, Dec 12 2026).

Reads the old Spotify for Creators feed, and for every episode not copied yet:
  - downloads the audio, re-encodes it only if it is over the ~50 MB storage limit
  - uploads it to the podcast-audio bucket under respect-da-game/archive/
  - adds an rdg_episodes row with the ORIGINAL guid, title, notes and date, released and done
The public feed (HSW365/links scripts/podcast_feed.py) prefers his own copy for any guid it has, so apps keep
the same episodes (no duplicates) but play them from his storage. Safe to run again: copied guids are skipped.

    python engine/rdg_import.py [--limit 200]
"""
import html
import os
import re
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from datetime import timezone

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import db  # noqa: E402
from rdg_ai import BUCKET, LIMIT, probe_seconds, storage_upload  # noqa: E402

RSS = "https://anchor.fm/s/de0b624/podcast/rss"
IT = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
UA = {"User-Agent": "Mozilla/5.0 (RespectDaGame feed import)"}


def text(s):
    s = re.sub(r"<br\s*/?>|</p>", "\n", s or "", flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    return re.sub(r"\n{3,}", "\n\n", s).strip()[:4000]


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:60] or "episode"


def main():
    limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 200
    if not db.enabled():
        sys.exit("no SUPABASE_URL / SUPABASE_SERVICE_KEY")
    root = ET.fromstring(requests.get(RSS, headers=UA, timeout=60).content)
    items = root.find("channel").findall("item")
    have = {r["guid"] for r in db.select("rdg_episodes", "select=guid&limit=5000")}
    todo = [it for it in items if (it.findtext("guid") or "").strip() not in have]
    print(f"{len(items)} in the old feed, {len(items) - len(todo)} already copied, {len(todo)} to copy")
    done = failed = 0
    for it in todo[:limit]:
        guid = (it.findtext("guid") or "").strip()
        title = (it.findtext("title") or "").strip() or "Respect Da Game"
        enc = it.find("enclosure")
        src_url = enc.get("url") if enc is not None else ""
        if not guid or not src_url:
            continue
        try:
            pub = parsedate_to_datetime(it.findtext("pubDate")).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except Exception:  # noqa: BLE001
            print("  no date, skipped:", title)
            continue
        print("-", pub[:10], title[:70])
        try:
            with tempfile.TemporaryDirectory() as work:
                src = os.path.join(work, "src")
                with requests.get(src_url, headers=UA, stream=True, timeout=120, allow_redirects=True) as r:
                    r.raise_for_status()
                    ctype = (r.headers.get("content-type") or "audio/mpeg").split(";")[0].strip()
                    with open(src, "wb") as f:
                        for chunk in r.iter_content(1 << 20):
                            f.write(chunk)
                secs = probe_seconds(src)
                if not secs:
                    raise RuntimeError("downloaded file is not audio")
                up, mime, ext = src, ctype if ctype.startswith("audio/") else "audio/mpeg", "mp3"
                if "mp4" in mime or "m4a" in mime or "aac" in mime:
                    ext = "m4a"
                if os.path.getsize(src) > LIMIT:
                    kbps = next((b for b in (128, 112, 96, 80, 64, 56, 48, 40, 32) if b <= LIMIT * 8 / secs / 1000 * 0.97), 32)
                    up = os.path.join(work, "ep.mp3")
                    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", src, "-vn", "-ac", "2" if kbps >= 96 else "1",
                                    "-ar", "44100", "-b:a", f"{kbps}k", up], check=True)
                    mime, ext = "audio/mpeg", "mp3"
                    print(f"  re-encoded to {kbps} kbps to fit storage")
                path = f"respect-da-game/archive/{pub[:10]}-{slug(title)}-{uuid.uuid4().hex[:6]}.{ext}"
                url = storage_upload(path, up, mime)
                size = os.path.getsize(up)
            explicit = (it.findtext(IT + "explicit") or "true").strip().lower() in ("true", "yes", "explicit")
            db.insert("rdg_episodes", {
                "id": str(uuid.uuid4()), "file_name": os.path.basename(src_url.split("?")[0])[:200] or "episode.mp3",
                "audio_path": path, "audio_url": url, "mime": mime, "bytes": size, "duration_sec": secs,
                "title": title[:200], "notes": text(it.findtext("description")), "title_source": "owner",
                "pub_at": pub, "status": "ready", "ai_status": "skip", "explicit": explicit, "guid": guid,
            })
            done += 1
            print(f"  copied ({size // 1048576} MB, {secs // 60} min)")
        except Exception as e:  # noqa: BLE001
            failed += 1
            print("  FAILED:", str(e)[:200])
    print(f"copied {done}, failed {failed}, left {max(0, len(todo) - limit)}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
