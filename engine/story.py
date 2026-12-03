"""iRun Story: one idea in, a filmable movie out (cast.json + episodes.json for engine/movie.py).

  python engine/story.py <slug>      reads content/movie/<slug>/story.json
story.json: {"title", "story", "episodes": 1, "roles": [{"name", "photo": public image URL}]}  (max 2 roles)
"""
import json
import os
import re
import sys

import requests

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
MODEL = os.environ.get("IRUN_MODEL", "claude-sonnet-5-5")
GRADES = {
    "street": "cold teal night, sodium-vapor orange streetlights, wet asphalt, crushed blacks",
    "camp": "hard sun, washed olive and khaki, dust in the air",
    "war": "bleached desert amber, heat haze, smoke, gritty and handheld",
    "home": "muted winter blue-grey, cold fluorescent, lonely",
    "healing": "warm golden hour, soft amber light, hopeful",
}
LOOK = ("shot on ARRI Alexa 35 with anamorphic lenses, 35mm film grain, shallow depth of field, motivated practical "
        "lighting, deep blacks, realistic prestige-drama cinematography, vertical 9:16 frame")

SYSTEM = """You turn a story idea into a realistic vertical micro-drama of about one minute per episode.
Return ONLY JSON:
{"cast": {"id": "full visual description: age, build, skin tone, hair, face, clothes"},
 "episodes": [{"n": 1, "title": "...", "next": "title of the following episode, or empty", "score": "music prompt, no vocals",
   "shots": [{"t": "act|talk|vo", "g": "street|camp|war|home|healing", "c": ["cast id"], "v": "one filmable action with camera move",
              "s": "only for talk: 'cast_id: line' (max 14 words); only for vo: narration (max 18 words)",
              "loc": "optional place super, caps", "d": 4}]}]}
Rules: 8 to 10 shots per episode. Shot 1 is a cold-open hook. At least 3 talk shots with one speaker each. d is 4 to 8.
At most 3 characters on screen. Fictional characters only, never real public figures or existing films' characters.
No on-screen text or logos in "v". Keep it suitable for Instagram and YouTube."""


def build(slug):
    d = os.path.join(ROOT, "content", "movie", slug)
    req = json.load(open(os.path.join(d, "story.json")))
    roles = [r for r in req.get("roles", []) if r.get("name")][:2]
    n = max(1, min(10, int(req.get("episodes", 1))))
    ids = {re.sub(r"[^a-z0-9]+", "_", r["name"].lower()).strip("_"): r for r in roles}
    user = f"Title: {req['title']}\nEpisodes: {n}\nStory: {req['story']}\n"
    if ids:
        user += "Use these cast ids for the leads: " + ", ".join(f"{k} ({v['name']})" for k, v in ids.items())
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=600,
                      headers={"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                      json={"model": MODEL, "max_tokens": 16000, "system": SYSTEM,
                            "messages": [{"role": "user", "content": user}]})
    r.raise_for_status()
    text = "".join(b.get("text", "") for b in r.json()["content"] if b.get("type") == "text")
    data = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
    check(data)
    cast = {"film": req["title"].upper(), "look": LOOK, "grades": GRADES, "cast": data["cast"]}
    json.dump(cast, open(os.path.join(d, "cast.json"), "w"), indent=2)
    json.dump({"episodes": data["episodes"]}, open(os.path.join(d, "episodes.json"), "w"), indent=2)
    refs = {k: v["photo"] for k, v in ids.items() if k in data["cast"] and str(v.get("photo", "")).startswith("https://")}
    if refs:
        json.dump(refs, open(os.path.join(d, "refs.json"), "w"), indent=2)
    return [e["n"] for e in data["episodes"]]


def check(data):
    """Fail here, before any paid render, if the script can't be filmed."""
    cast, eps = data["cast"], data["episodes"]
    assert cast and eps, "empty script"
    for i, e in enumerate(eps, 1):
        e["n"] = i
        assert e.get("title") and e.get("shots"), f"episode {i} incomplete"
        for s in e["shots"]:
            assert s.get("v"), "shot without action"
            s["t"] = s.get("t") if s.get("t") in ("act", "talk", "vo") else "act"
            if s["t"] != "act" and not s.get("s"):
                s["t"] = "act"
            s["g"] = s.get("g") if s.get("g") in GRADES else "street"
            s["c"] = [c for c in s.get("c", []) if c in cast][:3]
            s["d"] = max(4, min(8, int(s.get("d", 5))))


if __name__ == "__main__":
    print(json.dumps(build(sys.argv[1])))
