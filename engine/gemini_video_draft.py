"""Opt-in iRUN Gemini motion draft. No publishing, fallback, or automatic retries."""
import argparse
import base64
import datetime as dt
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

MODEL = "gemini-omni-1.2-flash"
URL = "https://generativelanguage.googleapis.com/v1beta/interactions"
STYLE = ("Vertical, photoreal short-form contractor education for HSW365 Media. "
         "Open with a speaker addressing camera at eye level, then cut to hands checking a job folder, "
         "and back to the speaker. Show continuous natural human motion, restrained handheld camera, "
         "warm daylight, clear spoken dialogue and natural room tone. No music, no logos, "
         "no screen text, no prices, no likeness of a named person, and no feature or outcome claims.")
LESSONS = (
    "Say: Before you pick the lowest quote, check what's missing. Freight, startup, "
    "and exclusions can change the real number. Compare the scope, not just the price.",
    "Say: Before you send that bid, check the latest addendum. Mark what changed "
    "and make sure your quote covers it. One missed revision can change the whole job.",
    "Say: Two quotes may look the same until you check the equipment tags. Line them "
    "up one by one and flag anything you can't match. Get it in writing before you bid.",
)

def request_body(day):
    return {"model": MODEL, "store": False, "input": STYLE + " " + LESSONS[day.toordinal() % len(LESSONS)],
            "response_format": {"type": "video", "aspect_ratio": "9:16",
                                "resolution": "720p", "duration": "15s"}}

def extract_video(result):
    if result.get("status") != "completed":
        raise ValueError("Gemini did not return a completed render.")
    video = result.get("output_video") or {}
    if video.get("data"):
        return base64.b64decode(video["data"], validate=True)
    for step in reversed(result.get("steps", [])):
        if step.get("type") != "model_output":
            continue
        for part in step.get("content", []):
            if part.get("type") == "video" and part.get("mime_type") == "video/mp4" and part.get("data"):
                return base64.b64decode(part["data"], validate=True)
    raise ValueError("Gemini returned no inline MP4.")

def inspect(path):
    data = json.loads(subprocess.check_output(["ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type,width,height:format=duration", "-of", "json", str(path)]))
    video = next((v for v in data["streams"] if v["codec_type"] == "video"), {})
    if not 14.9 <= float(data["format"]["duration"]) <= 20.1 or not (
        video.get("height", 0) > video.get("width", 0) > 0
        and any(v["codec_type"] == "audio" for v in data["streams"])):
        raise ValueError("Render did not pass portrait, duration and audio-track checks.")
    check = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-i", str(path), "-vf",
        "freezedetect=n=-55dB:d=2.5", "-an", "-f", "null", "-"],
        capture_output=True, text=True, check=True, timeout=150)
    if re.search(r"freeze_start:", check.stderr):
        raise ValueError("Render contains a long frozen segment. No fallback used.")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path)
    p.add_argument("--plan", action="store_true", help="Print today's brief; never calls Google.")
    p.add_argument("--approve-one-paid-render", action="store_true")
    args = p.parse_args()
    day = dt.datetime.now(ZoneInfo("America/New_York")).date()
    body = request_body(day)
    if args.plan:
        print(json.dumps(body, indent=2))
        return
    key = os.getenv("GEMINI_API_KEY")
    if not args.out or not key or not args.approve_one_paid_render or os.getenv("IRUN_GEMINI_ENABLE") != "1":
        p.error("Needs a private output directory, Gemini server credential, and explicit paid-render enablement.")
    args.out.mkdir(mode=0o700, parents=True, exist_ok=True)
    final = args.out / f"irun-motion-{day}.mp4"
    lock = args.out / f".attempt-{day}"
    try:
        with lock.open("x", encoding="utf-8") as f:
            f.write("Do not remove until any provider charge or result is reconciled.\n")
    except FileExistsError:
        raise SystemExit("Today's render was already attempted. No further charge requested.")
    tmp = final.with_suffix(".pending.mp4")
    req = Request(URL, data=json.dumps(body).encode(), method="POST",
                  headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=360) as response:
            tmp.write_bytes(extract_video(json.load(response)))
        inspect(tmp)
        tmp.replace(final)
    except HTTPError as exc:
        raise SystemExit(f"Gemini request failed (HTTP {exc.code}); no retry.")
    except (URLError, TimeoutError, ValueError, OSError, subprocess.SubprocessError):
        raise SystemExit("Render or verification did not finish; reconcile the attempt before retrying.")
    finally:
        tmp.unlink(missing_ok=True)
    print(final)

if __name__ == "__main__":
    main()
