"""iRun Credit Check: no surprise limits. Before a big job (a movie, a music video, a batch of ads) iRun checks what
the job will use against what is left, and switches to the free route or stops early instead of dying halfway.

  ElevenLabs   characters left this month (only if a key is set). Short -> this job uses iRun's free narrator voices.
  Images       Pollinations: with a token, fast; without one the free tier is slowed (one image every ~15 s), so the
               job's image count is checked against the time the job has.
  iRun Brain   the AI writer's lanes are up (free models first; Claude is off unless switched on).
  Disk         space left on the machine for renders (the one hard stop: under 1 GB free, the job does not start).
  Runner time  GitHub Actions minutes are free and unlimited on this public repo; each job still has its own time limit.

    import budget; budget.preflight("movie")                  # engines call this before main()
    python engine/budget.py movie                             # see the table without running the job

Nothing here spends anything. Set IRUN_BUDGET_OFF=1 to skip, IRUN_BUDGET_STRICT=1 to stop on any shortfall.
"""
import json
import os
import shutil
import sys
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))

# What each big job typically uses (images, narrated characters, minutes of runner time, GB of disk).
JOBS = {
    "movie": dict(images=220, voice_chars=18000, minutes=300, disk_gb=8),
    "musicvideo": dict(images=90, voice_chars=0, minutes=150, disk_gb=5),
    "product_batch": dict(images=60, voice_chars=3000, minutes=90, disk_gb=3),
    "service_batch": dict(images=50, voice_chars=4000, minutes=90, disk_gb=3),
    "studio": dict(images=40, voice_chars=3000, minutes=90, disk_gb=3),
    "book_jobs": dict(images=120, voice_chars=12000, minutes=240, disk_gb=6),
    "trailer_job": dict(images=40, voice_chars=1500, minutes=60, disk_gb=2),
    "video_jobs": dict(images=30, voice_chars=2500, minutes=60, disk_gb=2),
    "series_job": dict(images=60, voice_chars=6000, minutes=120, disk_gb=3),
    "slideshow": dict(images=40, voice_chars=0, minutes=40, disk_gb=1),
    "ambassadors": dict(images=60, voice_chars=3000, minutes=120, disk_gb=3),
    "real_reel": dict(images=20, voice_chars=2000, minutes=45, disk_gb=2),
    "admaker_jobs": dict(images=20, voice_chars=1500, minutes=45, disk_gb=2),
    "face_jobs": dict(images=5, voice_chars=3000, minutes=60, disk_gb=2),
}
FREE_IMAGE_SECS = 16


class BudgetError(RuntimeError):
    pass


def elevenlabs_left():
    key = os.environ.get("ELEVENLABS_API_KEY")
    if not key:
        return None
    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": key}, timeout=20)
        j = r.json() if r.ok else {}
        if "character_limit" in j:
            return {"left": int(j["character_limit"]) - int(j.get("character_count", 0)),
                    "limit": int(j["character_limit"]), "resets": j.get("next_character_count_reset_unix")}
        return {"error": f"HTTP {r.status_code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:80]}


def brain_up():
    try:
        r = requests.post((os.environ.get("SUPABASE_URL") or "https://lsxdlmrjrcivxwgfkpop.supabase.co").rstrip("/")
                          + "/functions/v1/irun-ai", json={"a": "status"}, timeout=25)
        j = r.json()
        return {"lanes": len(j.get("lanes") or []), "providers": j.get("providers")}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:80]}


def preflight(job, **override):
    """Check credits for `job`, switch to free routes where a paid one is short, stop only on a hard limit."""
    if os.environ.get("IRUN_BUDGET_OFF") == "1":
        return {"skipped": True}
    need = dict(JOBS.get(job, dict(images=20, voice_chars=2000, minutes=60, disk_gb=2)))
    need.update({k: v for k, v in override.items() if v is not None})
    minutes = float(os.environ.get("IRUN_JOB_MINUTES") or 355)
    rows, notes, short = [], [], []

    el = elevenlabs_left()
    if el is None:
        rows.append(("ElevenLabs", "not used", "free narrator voices"))
    elif "left" in el:
        ok = el["left"] >= need["voice_chars"]
        rows.append(("ElevenLabs", f"{el['left']:,} of {el['limit']:,} characters left",
                     "enough" if ok else f"needs ~{need['voice_chars']:,}"))
        if not ok and need["voice_chars"]:
            for k in ("ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID", "ELEVENLABS_NARRATOR_VOICE_ID"):
                os.environ.pop(k, None)
            notes.append("ElevenLabs is short this month: this job uses iRun's free narrator voices instead")
    else:
        rows.append(("ElevenLabs", f"could not read ({el.get('error')})", "free voices if it fails"))

    if os.environ.get("POLLINATIONS_TOKEN") or os.environ.get("POLLINATIONS_KEY"):
        rows.append(("Images", "Pollinations token set", f"~{need['images']} images, fast lane"))
    else:
        est = need["images"] * FREE_IMAGE_SECS / 60
        ok = est < minutes * 0.7
        rows.append(("Images", "free tier (no token)", f"~{need['images']} images = ~{est:.0f} min"
                     + ("" if ok else f", over the {minutes:.0f} min this job has")))
        if not ok:
            short.append("images would run past the job's time limit on the free tier")

    b = brain_up()
    rows.append(("iRun Brain", f"{b.get('lanes', 0)} AI lanes up" if "lanes" in b else f"unreachable ({b.get('error')})",
                 "free writer fallback" if not b.get("lanes") else "ok"))

    free_gb = shutil.disk_usage(ROOT).free / 1e9
    rows.append(("Disk", f"{free_gb:.1f} GB free", f"needs ~{need['disk_gb']} GB"))
    if free_gb < 1:
        raise BudgetError(f"Credit check: only {free_gb:.1f} GB of disk left, {job} would fail mid-render")
    if free_gb < need["disk_gb"]:
        short.append(f"disk is tight ({free_gb:.1f} GB free, ~{need['disk_gb']} GB needed)")

    rows.append(("Runner time", "free (public repo)", f"{minutes:.0f} min limit, job ~{need['minutes']} min"))
    if need["minutes"] > minutes:
        short.append("the job usually takes longer than this run's time limit")

    report = {"job": job, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "rows": rows, "notes": notes,
              "short": short}
    text = f"iRun credit check for {job}:\n" + "\n".join(f"  {a:<12} {b:<38} {c}" for a, b, c in rows)
    if notes or short:
        text += "\n" + "\n".join(f"  ! {x}" for x in notes + short)
    print(text, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(f"### iRun credit check: {job}\n\n| | Left | For this job |\n|---|---|---|\n"
                    + "".join(f"| {a} | {b} | {c} |\n" for a, b, c in rows)
                    + "".join(f"\n- {x}" for x in notes + short) + "\n\n")
    try:
        os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
        with open(os.path.join(ROOT, "out", "budget.json"), "w") as f:
            json.dump(report, f, indent=1)
    except OSError:
        pass
    if short and os.environ.get("IRUN_BUDGET_STRICT") == "1":
        raise BudgetError("Credit check: " + "; ".join(short))
    return report


if __name__ == "__main__":
    preflight(sys.argv[1] if len(sys.argv) > 1 else "movie")
