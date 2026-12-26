"""The no-slideshow rule: iRun does not publish still pictures dressed up as video on the owner's accounts.

It goes by how a video was built, not by how it looks: film grain, camera shake and zooms fool a pixel check.
  footage   every picture shot has a real moving clip next to it
  stills    AI pictures, flyers or text cards with a pan, zoom or shake
A "stills" video still renders and is saved as a draft, but publish() holds it. Client companies are not affected.
Settings: config/quality.json
"""
import json
import os

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
# These folders are filled by renderers that loop still pictures (trailer.py, ambassadors.py, service_batch.py, client_ad.py).
STILL_REELS = ("assets/ads/ambassadors/", "assets/ads/services/", "assets/ads/built/branded/",
               "assets/ads/built/newark/")


def settings():
    try:
        with open(os.path.join(ROOT, "config", "quality.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def shots(spec):
    names = [spec["open"]["shot"], spec["callback"]["shot"]]
    names += [s["shot"] for s in spec["scenes"] + spec["slams"] + spec["payoff"] if s.get("shot")]
    return list(dict.fromkeys(names))


def missing_clips(spec):
    d = os.path.join(ROOT, spec["shots_dir"])
    return [n for n in shots(spec) if not os.path.exists(os.path.join(d, n + ".mp4"))]


def of_trailer(spec):
    return "stills" if missing_clips(spec) else "footage"


def held(acct, kind):
    """Why this video must not go out, or None."""
    if kind != "stills" or acct.get("type") == "company" or not settings().get("hold_still_videos", True):
        return None
    return "held: built from still pictures, not real moving footage"


def held_reel(item):
    """Same rule for ready-made Reels in config/flyer_posts.json (separate switch: that campaign was approved)."""
    v = item.get("video") or ""
    if v.startswith(STILL_REELS) and settings().get("hold_scheduled_still_reels", False):
        return "held: built from still pictures, not real moving footage"
    return None
