"""Publish a specifically reviewed cinema export to both designated YouTube channels.

Usage: python engine/hoodlum_youtube_publish.py EPISODE SHA256
Requires an actual reviewed MP4 and separate identity-verified YouTube logins.
Never retries an ambiguous upload automatically.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import urlparse
import requests
import youtube

ROOT = Path(__file__).resolve().parents[1]
plan = json.loads((ROOT / "config/hoodlum-soldier-youtube.json").read_text())
ep = int(sys.argv[1])
digest = sys.argv[2].lower()
if not re.fullmatch("[0-9a-f]{64}", digest):
    raise SystemExit("A SHA-256 of the audiovisually reviewed MP4 is required.")
spec = next(e for e in plan["episodes"] if e["number"] == ep)
review = json.loads((ROOT / f"content/review/hoodlum-soldier/ep{ep:02d}.json").read_text())
if (review.get("series") != "hoodlum-soldier" or review.get("episode") != ep
    or review.get("status") != "rendered" or review.get("quality") != "cinema"
    or review.get("failed") != [] or review.get("stills") != []
    or not review.get("export_quality")):
    raise SystemExit("No strict cinema export verified for this episode.")
url = review["video"]
parsed = urlparse(url)
if parsed.scheme != "https" or parsed.hostname != "media.pollinations.ai" or parsed.port is not None:
    raise SystemExit("Review media must come from iRUN's existing cinema media host.")
receipt_dir = ROOT / "content/review/hoodlum-soldier/receipts"
receipt_dir.mkdir(parents=True, exist_ok=True)
pending = []
for target in plan["channels"]:
    path = receipt_dir / f"ep{ep:02d}-{target['account']}.json"
    if path.exists():
        receipt = json.loads(path.read_text())
        if receipt.get("state") != "published":
            raise SystemExit(f"Check prior ambiguous upload for {target['handle']} before retrying.")
        if receipt.get("sha256") != digest:
            raise SystemExit("This episode was uploaded before with different reviewed bytes.")
        print(f"Already uploaded to {target['handle']}: {receipt.get('url')}")
        continue
    token = youtube.access_token(target["account"])
    res = requests.get("https://www.googleapis.com/youtube/v3/channels",
                       params={"part":"snippet","mine":"true"},
                       headers={"Authorization":f"Bearer {token}"},timeout=30)
    handles = [x.get("snippet", {}).get("customUrl", "").lower().lstrip("@")
               for x in res.json().get("items", [])] if res.ok else []
    if handles != [target["handle"].lower().lstrip("@")]:
        raise SystemExit(f"Cannot verify exact channel {target['handle']}; no upload started.")
    pending.append((target,path))
if not pending:
    raise SystemExit(0)
with tempfile.TemporaryDirectory() as tmp:
    video = Path(tmp) / f"ep{ep:02d}.mp4"
    checksum = hashlib.sha256()
    total = 0
    with requests.get(url, stream=True, timeout=120, allow_redirects=False) as r:
        r.raise_for_status()
        if r.status_code != 200:
            raise SystemExit("Review media did not return a direct response.")
        with video.open("wb") as f:
            for chunk in r.iter_content(1024*1024):
                total += len(chunk)
                if total > 250*1024*1024:
                    raise SystemExit("Review media exceeds 250 MB limit.")
                checksum.update(chunk)
                f.write(chunk)
    if checksum.hexdigest() != digest:
        raise SystemExit("MP4 did not match audiovisually reviewed file hash.")
    os.environ["YOUTUBE_PRIVACY"] = "public"
    title = f"Hoodlum Soldier | Episode {ep:02d}: {spec['title']}"
    desc = "A cinematic dramatization adapted from the screenplay by Elvin Torres Sr. Subscribe for the next episode. The Journey Continues. #HoodlumSoldier #HSW365 #Shorts"
    for target, path in pending:
        receipt = {"state":"upload_started","episode":ep,"handle":target["handle"],"sha256":digest}
        path.write_text(json.dumps(receipt,indent=2)+"\n")
        try:
            result = youtube.publish(str(video),title,desc,["Hoodlum Soldier","HSW365","Shorts"],target["account"])
            receipt.update(result,state="published")
            path.write_text(json.dumps(receipt,indent=2)+"\n")
            print(f"{target['handle']}: {result.get('url')} ({result.get('privacy')})")
        except Exception:
            raise SystemExit(f"Upload failed or uncertain for {target['handle']}; check YouTube Studio before retrying.")
