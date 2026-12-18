"""iRun Brain self-test: runs real jobs through the gateway the way iRun's engines do, and saves the results.

    python engine/brain_selftest.py   ->  assets/brain/selftest.json
"""
import datetime as dt
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import brain  # noqa: E402

JOBS = [
    ("script", 'You write short-form vertical video scripts for HSW365 Media (founder Hoodstar365, U.S. Army veteran, '
               '"Turn Negative Into Positive"). No prices, no fake stats. Return ONLY JSON: {"hook": "...", "beats": ["..."], "cta": "..."}',
     "Product: CallTwin, an AI that answers a plumber's missed calls and books the job. Write 4 beats.", 900),
    ("caption", "You write Instagram captions for HSW365 Media. Output only the caption.",
     "Caption for a reel about iRun making and posting promo videos automatically. Under 40 words, 4 hashtags.", 500),
    ("sales", "You write cold email subject lines for HSW365 Media. Plain, honest, no hype, no prices. Output a numbered list.",
     "3 subject lines for an HVAC owner about CallTwin answering missed calls.", 500),
]


def main():
    out = {"at": dt.datetime.utcnow().isoformat() + "Z", "service_key": brain.configured(), "status": None, "jobs": [], "image": None}
    try:
        st = brain.status()
        out["status"] = {"lanes": [l["label"] for l in st.get("lanes", [])], "providers": st.get("providers"),
                         "image_models": st.get("image_models"), "routes": st.get("routes")}
    except Exception as e:  # noqa: BLE001
        out["status"] = {"error": str(e)[:300]}
    for job, system, user, mx in JOBS:
        t0 = time.time()
        try:
            d = brain.think(system, user, max_tokens=mx, job=job, show_work=True)
            row = {"job": job, "ok": True, "mode": d.get("mode"), "model": d.get("model"), "judge": d.get("judge"),
                   "team": d.get("team"), "final": d.get("text"), "answers": d.get("answers"), "secs": round(time.time() - t0, 1)}
            if job == "script":
                row["json_ok"] = bool(brain.parse_json(d.get("text", "")))
        except Exception as e:  # noqa: BLE001
            row = {"job": job, "ok": False, "error": str(e)[:400], "secs": round(time.time() - t0, 1)}
        out["jobs"].append(row)
        print(json.dumps({k: row.get(k) for k in ("job", "ok", "mode", "model", "secs", "error")}))
    try:
        t0 = time.time()
        im = brain.image("A plumber's work van parked outside a modern home at golden hour, phone on the dashboard glowing", n=2, width=768, height=1024)
        out["image"] = {"ok": True, "images": im.get("images"), "best": im.get("best"), "judge": im.get("judge"), "prompt": im.get("prompt"), "secs": round(time.time() - t0, 1)}
    except Exception as e:  # noqa: BLE001
        out["image"] = {"ok": False, "error": str(e)[:300]}
    print(json.dumps(out["image"])[:400])
    os.makedirs("assets/brain", exist_ok=True)
    json.dump(out, open("assets/brain/selftest.json", "w"), indent=2)


if __name__ == "__main__":
    main()
