"""Read-only Hoodlum Soldier readiness check. Never generates or uploads media."""
import json
import os
from pathlib import Path
import requests
import accounts
import youtube

ROOT = Path(__file__).resolve().parents[1]
plan = json.loads((ROOT / "config/hoodlum-soldier-youtube.json").read_text())
rows = []
for target in plan["channels"]:
    expected = target["handle"].lower().lstrip("@")
    status = "authentication required"
    try:
        token = youtube.access_token(target["account"])
        res = requests.get("https://www.googleapis.com/youtube/v3/channels",
                           params={"part": "snippet", "mine": "true"},
                           headers={"Authorization": f"Bearer {token}"}, timeout=30)
        if res.ok:
            found = [i.get("snippet", {}).get("customUrl", "").lower().lstrip("@") for i in res.json().get("items", [])]
            status = "verified" if expected in found and len(found) == 1 else "channel identity not verified"
        else:
            status = "channel verification denied; reconnect with YouTube read-only and upload scopes"
    except Exception:
        pass
    rows.append((target["handle"], status))
provider = "missing motion provider key"
if os.environ.get("ELEVENLABS_API_KEY"):
    provider = "ElevenLabs key configured; motion access and credits must be verified"
if os.environ.get("POLLINATIONS_TOKEN"):
    try:
        r = requests.get("https://gen.pollinations.ai/account/balance",
                         headers={"Authorization": "Bearer " + os.environ["POLLINATIONS_TOKEN"]}, timeout=30)
        provider = "balance endpoint reachable; render cost and available credits must be reviewed" if r.ok else "balance check failed"
    except Exception:
        provider = "balance check unavailable"
review_dir = ROOT / "content/review/hoodlum-soldier"
lines = ["# Hoodlum Soldier — Cinema series readiness", "", f"Episode queue: {len(plan['episodes'])} scripted episodes", "",
         "Motion provider: " + provider, "", "Paid generation authorized: no", "",
         "| Destination | Status |", "|---|---|"]
lines += [f"| {handle} | {status} |" for handle, status in rows]
lines += ["", "## Episode review", ""]
for e in plan["episodes"]:
    p = review_dir / f"ep{e['number']:02d}.json"
    state = "awaiting render"
    if p.is_file():
        try:
            r = json.loads(p.read_text())
            if r.get("status") == "rendered" and r.get("quality") == "cinema" and r.get("video"):
                state = "cinema output reported; audiovisual review still required"
            elif r.get("status") == "rendered_artifact" and r.get("quality") == "cinema":
                state = "cinema artifact available in Actions; audiovisual review and upload required"
            else:
                state = "not verified cinema output"
        except Exception:
            state = "invalid review record"
    lines.append(f"- EP {e['number']:02d}: {e['title']} — {state}")
lines += ["", "No render or post was performed by this check. Keep legacy faceless queue paused."]
report = "\n".join(lines)
print(report)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
        f.write(report + "\n")
