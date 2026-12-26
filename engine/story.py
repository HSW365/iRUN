"""iRun Story: one idea in, a filmable movie out (cast.json + episodes.json for engine/movie.py).

  python engine/story.py <slug>      reads content/movie/<slug>/story.json
story.json: {"title", "story", "episodes": 1, "roles": [{"name", "photo": public image URL}], "format": "drama"}
(max 2 new roles). "format" picks the short-drama shape below. Any @name in the story or roles brings back a saved
character from content/cast.json: same face, same clothes, same voice in every series.
"""
import json
import os
import re
import sys

import requests

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LIBRARY = os.path.join(ROOT, "content", "cast.json")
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


FORMATS = {
    "drama": "Short drama: one clear want, one obstacle, a reversal in the middle of every episode.",
    "romance": "Romantic mini-series: two leads, slow-burn tension, a secret between them, longing looks before words. "
               "Adults only, nothing explicit.",
    "thriller": "Cliffhanger thriller: a ticking clock, a lie the audience learns before the hero does.",
    "revenge": "Underdog comeback: humiliated in the first scene, quietly holding the winning card, the reveal is earned.",
    "family": "Family drama: an old wound, a hard truth at the table, love under the anger.",
    "promo": "Branded short drama: a real problem acted out, the product solves it on screen in the last third, no sales talk "
             "until the end card.",
}
DRAMA = """
This is a phone-first short drama series:
- The first 3 seconds are a confrontation, a discovery or a shock, already in progress. No scene setting.
- Lines are short and said to someone. No speeches, no narration of what we can already see.
- Something changes every 10 seconds.
- Every episode ends on an unanswered question: a door opens, a name on a phone, a line that flips what we knew. The last
  shot holds on the face that just heard it. Give that episode "cliff": the question in one line.
- The next episode opens on the answer, and the answer makes things worse. Only the final episode resolves.
- Keep each character's description word for word the same; one outfit per episode unless the story needs a change."""


def library():
    try:
        with open(LIBRARY) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def called(req, lib):
    """Saved characters mentioned as @name in the story or the role boxes."""
    text = req.get("story", "") + " " + " ".join(r.get("name", "") for r in req.get("roles", []))
    want = [slugify(m) for m in re.findall(r"@([A-Za-z0-9_-]+)", text)]
    missing = [w for w in dict.fromkeys(want) if w not in lib]
    if missing:
        raise SystemExit("No saved character called " + ", ".join("@" + m for m in missing)
                         + ". Saved: " + (", ".join("@" + k for k in lib) or "none yet"))
    return {w: lib[w] for w in dict.fromkeys(want)}


def remember(data, saved, photos, film):
    """Keep this film's invented leads for the next one. People from photos are never saved to the public library."""
    lib = library()
    lines = {}
    for e in data["episodes"]:
        for s in e["shots"]:
            for c in s["c"]:
                lines[c] = lines.get(c, 0) + 1
    for cid in sorted(lines, key=lines.get, reverse=True)[:3]:
        if cid not in saved and cid not in photos and cid not in lib:
            lib[cid] = {"look": data["cast"][cid], "from": film}
    with open(LIBRARY, "w") as f:
        json.dump(lib, f, indent=2, sort_keys=True)


def build(slug):
    d = os.path.join(ROOT, "content", "movie", slug)
    req = json.load(open(os.path.join(d, "story.json")))
    lib = library()
    saved = called(req, lib)
    roles = [r for r in req.get("roles", []) if r.get("name") and not r["name"].startswith("@")][:2]
    n = max(1, min(10, int(req.get("episodes", 1))))
    ids = {re.sub(r"[^a-z0-9]+", "_", r["name"].lower()).strip("_"): r for r in roles}
    user = f"Title: {req['title']}\nEpisodes: {n}\nStory: {req['story']}\n"
    if ids:
        user += "Use these cast ids for the leads: " + ", ".join(f"{k} ({v['name']})" for k, v in ids.items())
    if saved:
        user += "\nReturning characters. Use these ids and copy these descriptions word for word: " + json.dumps(
            {k: v["look"] for k, v in saved.items()})
    fmt = req.get("format") if req.get("format") in FORMATS else None
    system = SYSTEM + (DRAMA + "\nShape: " + FORMATS[fmt] if fmt else "")
    import llm  # iRun Brain: several top models write it, a judge merges them
    data = llm.ask_json(system, user, max_tokens=8000, job="script")
    for k, v in saved.items():  # the saved look wins over whatever the writer paraphrased
        data["cast"][k] = v["look"]
    check(data)
    cast = {"quality": "cinema", "film": req["title"].upper(), "look": LOOK, "grades": GRADES, "cast": data["cast"]}
    voices = {k: v["voice"] for k, v in saved.items() if v.get("voice")}
    if voices:
        cast["voices"] = voices
    json.dump(cast, open(os.path.join(d, "cast.json"), "w"), indent=2)
    json.dump({"episodes": data["episodes"]}, open(os.path.join(d, "episodes.json"), "w"), indent=2)
    refs = {k: v["photo"] for k, v in ids.items() if k in data["cast"] and str(v.get("photo", "")).startswith("https://")}
    if refs:
        json.dump(refs, open(os.path.join(d, "refs.json"), "w"), indent=2)
    remember(data, saved, refs, req["title"])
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
