"""iRun Brain client for iRun's Python engines.

Every engine asks one place for AI work: the irun-ai gateway (supabase/functions/irun-ai). The gateway routes each
job to the best model available for it and, for important work, has several top models answer at once while a
judge model merges their answers into one final result. Free models first; no paid key is needed.

    import brain
    text = brain.ask_text(system, user, job="script")
    data = brain.ask_json(system, user, job="sales")
    pics = brain.image("a plumber's van at golden hour", n=3)

Auth: the Supabase service key (SUPABASE_SERVICE_KEY), the same secret the engines already use for the database.
If the gateway can't be reached, the call falls back to the free writer directly so jobs keep moving.
"""
import json
import os
import re
import time

import requests

PROJECT = "https://lsxdlmrjrcivxwgfkpop.supabase.co"
URL = (os.environ.get("SUPABASE_URL") or PROJECT).rstrip("/") + "/functions/v1/irun-ai"
JOBS = ("write", "sales", "script", "caption", "code", "plan", "chat")


def _key():
    return os.environ.get("SUPABASE_SERVICE_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or ""


def configured():
    return bool(_key())


def _free(system, user, tries=4):
    """Last resort: the keyless free writer, called straight from the runner."""
    err = None
    for i in range(tries):
        try:
            r = requests.post("https://text.pollinations.ai/openai", timeout=120, json={
                "model": "openai", "private": True, "seed": int(time.time() * 1000) % 1000000,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
            if r.ok:
                text = r.json()["choices"][0]["message"]["content"].strip()
                if text:
                    return {"text": text, "model": "free:openai", "mode": "fallback", "team": []}
            err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            err = str(e)[:160]
        time.sleep(3 * (i + 1))
    raise RuntimeError(f"iRun Brain unreachable and free writer failed: {err}")


def think(system, user, max_tokens=3500, job=None, team=None, show_work=False, messages=None):
    """Full answer: {text, model, job, mode, team[...], judge, answers?}."""
    body = {"system": system, "messages": messages or [{"role": "user", "content": user}], "max_tokens": max_tokens}
    if job in JOBS:
        body["job"] = job
    if team is not None:
        body["team"] = bool(team)
    if show_work:
        body["show_work"] = True
    if not _key():
        return _free(system, user)
    last = None
    for attempt in range(3):
        try:
            r = requests.post(URL, json=body, timeout=170,
                              headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"})
            data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            if r.ok and data.get("text"):
                return data
            last = f"HTTP {r.status_code} {data.get('error', '')} {data.get('detail', '')}"[:300]
            if r.status_code in (400, 401, 403):
                break
        except Exception as e:  # noqa: BLE001
            last = str(e)[:200]
        time.sleep(5 * (attempt + 1))
    print(f"[brain] gateway failed ({last}); using the free writer")
    return _free(system, user)


def ask_text(system, user, max_tokens=3500, job=None, team=None):
    return think(system, user, max_tokens=max_tokens, job=job, team=team)["text"]


def parse_json(text):
    text = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise ValueError(f"no JSON in model reply: {text[:300]}")
    return json.loads(m.group(0))


def ask_json(system, user, max_tokens=4000, job=None, team=None):
    """JSON answer. If the merged answer won't parse, ask once more for the JSON alone."""
    if "json" not in system.lower():
        system += "\nReturn ONLY valid JSON."
    data = think(system, user, max_tokens=max_tokens, job=job, team=team, show_work=True)
    try:
        return parse_json(data["text"])
    except (ValueError, json.JSONDecodeError):
        for a in data.get("answers") or []:
            try:
                return parse_json(a.get("text", ""))
            except (ValueError, json.JSONDecodeError):
                continue
    return parse_json(ask_text(system + "\nYour last reply was not valid JSON. Reply with the JSON object only.",
                               user, max_tokens=max_tokens, job=job, team=False))


def image(prompt, n=3, width=1024, height=1024, raw=False):
    """Several image models paint the prompt; a vision model picks the best when one is available.
    Returns {images: [{url, model}], best, why, prompt}."""
    r = requests.post(URL, timeout=170, headers={"Authorization": f"Bearer {_key()}", "Content-Type": "application/json"},
                      json={"a": "image", "prompt": prompt, "n": n, "width": width, "height": height, "raw": raw})
    data = r.json()
    if not r.ok:
        raise RuntimeError(data.get("error") or f"HTTP {r.status_code}")
    return data


def status():
    return requests.post(URL, json={"a": "status"}, timeout=60).json()


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "status":
        print(json.dumps(status(), indent=2))
    else:
        print(ask_text("You are a helpful assistant for HSW365 Media.", " ".join(sys.argv[1:]) or "Say hello in one line."))
