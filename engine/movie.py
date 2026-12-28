"""iRun Movie: turns a shot list into a real AI-filmed episode (moving footage, characters speaking on camera,
narrator, score, location supers, subtitles, end card). Built for the Hoodlum Soldier series; works for any
series folder in content/movie/<series>/ that has cast.json + episodes.json.

Per shot:
  1. start frame   identity-locked still (cast reference portraits passed as references) - IRUN_MOVIE_IMAGE_MODEL
  2. motion        image-to-video from that frame. "talk" shots use a model that generates synced dialogue audio
                   (IRUN_MOVIE_TALK_MODEL, lip-synced lines); other shots use IRUN_MOVIE_BROLL_MODEL
  3. narrator      "vo" lines in Ali's older voice (engine/narrator.py, open-source Kokoro, free)
Episode: graded 1080x1920 cut, cold open -> title card -> scenes -> end card (next episode + QR), score bed
(IRUN_MOVIE_SCORE_MODEL) ducked under dialogue and narration, burned subtitles for spoken lines.

With POLLINATIONS_TOKEN set, generation goes through the keyed Pollinations API (real moving footage, lip-synced
dialogue). Movie jobs require real generated motion or supplied moving footage. A missing provider stops the film.
ElevenLabs can be selected as the motion provider using IRUN_MOVIE_ENGINE=elevenlabs.
Free stills are available only as casting previews, never as movie shots.

IRUN_MOVIE_ASPECT=16:9 (or --aspect 16:9) renders widescreen 1920x1080 instead of vertical 1080x1920.

  python engine/movie.py hoodlum-soldier 2 out/ep02.mp4 [--work work/]
Writes the mp4, a poster jpg next to it, and <out>.json (shot log: models used, fallbacks, cost estimate).
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.parse
import wave

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cinema_quality as CQ  # noqa: E402
import free_motion as FM  # noqa: E402
import skyreels_motion as SKY  # noqa: E402
FONTS = os.path.join(ROOT, "assets", "fonts")
API = "https://gen.pollinations.ai"
MEDIA = "https://media.pollinations.ai"
FPS = 30
ASPECT = os.environ.get("IRUN_MOVIE_ASPECT", "9:16")
W, H = (1920, 1080) if ASPECT == "16:9" else (1080, 1920)
FREE = (not (os.environ.get("POLLINATIONS_TOKEN") or os.environ.get("POLLINATIONS_KEY"))
        or os.environ.get("IRUN_MOVIE_FREE") == "1")
FREE_IMAGE_MODEL = os.environ.get("IRUN_FREE_IMAGE_MODEL", "flux")
IMAGE_MODEL = os.environ.get("IRUN_MOVIE_IMAGE_MODEL", "google/gemini-nano-banana-2.1")
TALK_MODEL = os.environ.get("IRUN_MOVIE_TALK_MODEL", "google/veo-3.1-fast")
BROLL_MODEL = os.environ.get("IRUN_MOVIE_BROLL_MODEL", "bytedance/seedance-1-pro-fast")
FALLBACK_VIDEO = [m for m in os.environ.get("IRUN_MOVIE_FALLBACK_MODELS",
                  "alibaba/wan-2.6,x-ai/grok-imagine-video,prunaai/p-video").split(",") if m]
SCORE_MODEL = os.environ.get("IRUN_MOVIE_SCORE_MODEL", "stability-ai/stable-audio-3-medium")
TALK_DURS = (4, 6, 8)  # veo durations
RED = (214, 32, 39)
GRADE = {  # ffmpeg colour per grade id in cast.json
    "street": "eq=contrast=1.12:saturation=0.85:brightness=-0.03,colorbalance=bs=0.08:bm=0.04:rh=0.05:rm=0.03",
    "camp": "eq=contrast=1.08:saturation=0.8,colorbalance=rm=0.05:gm=0.03:bm=-0.06",
    "war": "eq=contrast=1.15:saturation=0.75:brightness=0.02,colorbalance=rm=0.08:gm=0.03:bm=-0.1:rh=0.05",
    "home": "eq=contrast=1.06:saturation=0.7:brightness=-0.02,colorbalance=bs=0.07:bm=0.05",
    "healing": "eq=contrast=1.05:saturation=1.0,colorbalance=rm=0.06:gm=0.02:bm=-0.05:rh=0.04",
}


def log(*a):
    print("[movie]", *a, flush=True)


def set_aspect(a):
    """9:16 (vertical, default) or 16:9 (widescreen)."""
    global ASPECT, W, H
    ASPECT = "16:9" if a in ("16:9", "wide", "widescreen") else "9:16"
    W, H = (1920, 1080) if ASPECT == "16:9" else (1080, 1920)


def wide():
    return ASPECT == "16:9"


def look(cast):
    lk = cast.get("look", "")
    if wide():
        lk = re.sub(r"vertical 9:16 frame", "widescreen 2.39:1 anamorphic composition in a 16:9 frame", lk)
    return lk


def _key():
    k = os.environ.get("POLLINATIONS_TOKEN") or os.environ.get("POLLINATIONS_KEY")
    if not k:
        raise SystemExit("POLLINATIONS_TOKEN is not set")
    return k


def _auth():
    return {"Authorization": f"Bearer {_key()}"}


def _h(*parts):
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()[:16]


def balance():
    if not (os.environ.get("POLLINATIONS_TOKEN") or os.environ.get("POLLINATIONS_KEY")) or os.environ.get("IRUN_MOVIE_FREE") == "1":
        return {"mode": "free"}
    try:
        r = requests.get(f"{API}/account/balance", headers=_auth(), timeout=30)
        r.raise_for_status()
        return r.json()
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def media_job(kind, prompt, params, out, timeout=1500):
    """Generate one media file (kind = image | video | audio) with the async job API, save it to out.
    Returns the public media URL when the server gives one."""
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        meta = out + ".url"
        return open(meta).read().strip() if os.path.exists(meta) else None
    url = f"{API}/{kind}/{urllib.parse.quote(prompt, safe='')}"
    hdr = {**_auth(), "Prefer": "respond-async"}
    for attempt in range(3):
        r = requests.get(url, params=params, headers=hdr, timeout=300)
        if r.status_code == 200 and len(r.content) > 1000:  # cached result came back directly
            open(out, "wb").write(r.content)
            link = _link(r)
            if link:
                open(out + ".url", "w").write(link)
            return link
        if r.status_code in (200, 202):
            job = r.json()
            break
        if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
            time.sleep(15 * (attempt + 1))
            continue
        raise RuntimeError(f"{kind} {params.get('model')} HTTP {r.status_code}: {r.text[:300]}")
    jid = job.get("id")
    t0 = time.time()
    while True:
        time.sleep(6)
        s = requests.get(f"{API}/v1/jobs/{jid}", headers=_auth(), timeout=60).json()
        st = s.get("status")
        if st == "succeeded":
            break
        if st == "failed":
            raise RuntimeError(f"{kind} {params.get('model')} job failed: {json.dumps(s)[:400]}")
        if time.time() - t0 > timeout:
            raise RuntimeError(f"{kind} {params.get('model')} job timed out")
    res = requests.get(f"{API}/v1/jobs/{jid}/result", headers=_auth(), timeout=300, allow_redirects=True)
    if res.status_code != 200 or len(res.content) < 1000:
        ru = s.get("result_url")
        res = requests.get(ru, timeout=300) if ru else res
    if res.status_code != 200:
        raise RuntimeError(f"{kind} result HTTP {res.status_code}")
    open(out, "wb").write(res.content)
    link = s.get("result_url") or _link(res)
    if link and link.startswith(MEDIA):
        open(out + ".url", "w").write(link)
        return link
    return None


FREE_WAITS = [8, 15, 25, 40, 60, 90, 120]  # the free tier queues and refuses bursts; be patient


def free_image(prompt, w, h, seed, out):
    """Free FLUX still (no key). Returns the image URL (stable for the same prompt, size and seed)."""
    url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(prompt[:1700], safe='')}"
    params = {"width": w, "height": h, "seed": seed, "nologo": "true", "private": "true", "enhance": "false",
              "model": FREE_IMAGE_MODEL}
    full = url + "?" + urllib.parse.urlencode(params)
    if os.path.exists(out) and os.path.getsize(out) > 5000:
        return full
    if os.environ.get("IRUN_MOVIE_FAKE_IMAGES") == "1":  # offline tests: a graded gradient plate
        _fake_plate(out, w, h, seed)
        return full
    err = None
    for k, wait in enumerate(FREE_WAITS):
        try:
            r = requests.get(url, params=params, timeout=180)
            if r.status_code == 200 and r.headers.get("content-type", "").startswith("image") and len(r.content) > 5000:
                from io import BytesIO
                Image.open(BytesIO(r.content)).convert("RGB").save(out, "JPEG", quality=94)
                return full
            err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            err = str(e)[:160]
        time.sleep(wait)
    raise RuntimeError(f"free image failed: {err}")


def fetch(url, out):
    """Download supplied footage, narration or score once (shots may carry "clip", "vo_url"; episodes "score_url")."""
    if os.path.exists(out) and os.path.getsize(out) > 1000:
        return out
    for attempt in range(4):
        try:
            r = requests.get(url, timeout=600)
            if r.ok and len(r.content) > 1000:
                open(out, "wb").write(r.content)
                return out
            err = f"HTTP {r.status_code}"
        except Exception as e:  # noqa: BLE001
            err = str(e)[:120]
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"download failed: {err}")


def _fake_plate(out, w, h, seed):
    import random
    rnd = random.Random(seed)
    a = tuple(rnd.randint(10, 90) for _ in range(3))
    b = tuple(rnd.randint(90, 200) for _ in range(3))
    im = Image.new("RGB", (w, h), a)
    d = ImageDraw.Draw(im)
    for y in range(h):
        t = y / h
        d.line((0, y, w, y), fill=tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3)))
    d.ellipse((w * 0.3, h * 0.3, w * 0.7, h * 0.6), fill=tuple(255 - c for c in a))
    im.save(out, "JPEG", quality=90)


def gen_size():
    """Free FLUX works best around one megapixel; ffmpeg upscales to the delivery size."""
    return (1344, 768) if wide() else (768, 1344)


def _link(r):
    m = re.search(r"<(https://media\.pollinations\.ai/[^>]+)>", r.headers.get("Link", ""))
    return m.group(1) if m else None


def public_url(path):
    """A public URL for a local file (uploads to Pollinations media storage once)."""
    meta = path + ".url"
    if os.path.exists(meta):
        return open(meta).read().strip()
    ctype = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "mp4": "video/mp4",
             "mp3": "audio/mpeg", "wav": "audio/wav"}[path.rsplit(".", 1)[-1].lower()]
    for attempt in range(3):
        with open(path, "rb") as f:
            r = requests.post(f"{MEDIA}/upload", data=f, timeout=600,
                              headers={**_auth(), "Content-Type": ctype, "X-File-Name": os.path.basename(path)})
        if r.ok:
            j = r.json()
            u = j.get("url") or f"{MEDIA}/{j['id']}"
            open(meta, "w").write(u)
            return u
        time.sleep(10)
    raise RuntimeError(f"upload failed {r.status_code}: {r.text[:200]}")


# ---------------------------------------------------------------- prompts
def speakers(s, cast):
    """'id: line | id: line' -> [(label, line)]"""
    out = []
    for part in s.split("|"):
        if ":" in part:
            who, line = part.split(":", 1)
            out.append((who.strip(), line.strip()))
        else:
            out.append(("", part.strip()))
    return out


def who_desc(who, cast):
    base = who.split("(")[0].strip()
    if base in cast["cast"]:
        return _short(cast["cast"][base])
    return who  # e.g. "mom (voicemail, off screen)", "kid (off screen)"


def _short(desc):
    return desc.split(",")[0]


def frame_prompt(shot, cast):
    people = "; ".join(cast["cast"][c] for c in shot.get("c", []))
    g = cast["grades"][shot["g"]]
    p = f"Cinematic film still from the prestige drama {cast['film']}. {shot['v']}."
    if people:
        p += f" Characters: {people}." + ("" if FREE else " Keep each character's face exactly like their reference photo.")
    for line in wardrobe_lines(shot, cast):
        p += " " + line
    p += f" {g}. {look(cast)}. Photorealistic, real actors, no text, no captions, no watermark, no logos."
    return CQ.direction(p, still=True)


def wardrobe_lines(shot, cast):
    """shot["w"] = {"cast_id" or "prop": wardrobe_id} -> exact garment from the product photo references."""
    wd = cast.get("wardrobe", {})
    out = []
    for who, wid in shot.get("w", {}).items():
        if wid not in wd:
            continue
        g = wd[wid]["desc"]
        if who == "prop":
            out.append(f"The t-shirt in the scene is the exact garment in its product reference photo ({g}):"
                       " same base color, same hand-bleached pattern, same graphic, unchanged.")
        else:
            out.append(f"{who_desc(who, cast)} wears the exact t-shirt from its product reference photo ({g}):"
                       " same color, same hand-bleached pattern and graphic, realistic fabric folds, unchanged design.")
    return out


def motion_prompt(shot, cast, talk):
    g = cast["grades"][shot["g"]]
    p = f"{shot['v']}. Realistic cinematic movement, natural acting, subtle handheld camera. {g}. {look(cast)}."
    if talk:
        lines = speakers(shot["s"], cast)
        said = " ".join(
            (f'{who_desc(w, cast)} says, clearly and naturally: "{t}"' if "off screen" not in w and "on the line" not in w
             else f'An off-screen voice ({w.split("(")[0].strip()}) is heard saying: "{t}"')
            for w, t in lines)
        p += (f" Dialogue: {said} The speaking character's lips move in sync with the words."
              " Realistic ambient room sound. No music, no subtitles, no on-screen text.")
    else:
        p += " No people talking, no text on screen."
    return CQ.direction(p, talking=talk)


# ---------------------------------------------------------------- generation
def motion_provider():
    """Resolve actual configured motion provider, without purchasing or exposing credentials."""
    selected = os.environ.get("IRUN_MOVIE_ENGINE", "auto").strip().lower() or "auto"
    poll = bool(os.environ.get("POLLINATIONS_TOKEN") or os.environ.get("POLLINATIONS_KEY")) and os.environ.get("IRUN_MOVIE_FREE") != "1"
    eleven = bool(os.environ.get("ELEVENLABS_API_KEY"))
    if selected not in ("auto", "free", "pollinations", "elevenlabs"):
        raise CQ.CinemaQualityError("Cinema quality: unknown motion provider setting.")
    paid = os.environ.get("IRUN_MOVIE_ALLOW_PAID") == "1"
    if FM.available() and (selected == "free" or (selected == "auto" and not paid)):
        return "free"
    if selected in ("auto", "pollinations") and poll:
        return "pollinations"
    if selected in ("auto", "elevenlabs") and eleven:
        return "elevenlabs"
    return None


def require_motion(shots):
    if all(s.get("clip") for s in shots):
        return "supplied"
    provider = motion_provider()
    if not provider:
        raise CQ.CinemaQualityError("Cinema quality: no configured motion provider. Add HF_TOKEN (free), POLLINATIONS_TOKEN or ELEVENLABS_API_KEY; no still-image fallback allowed.")
    if provider == "free":  # real motion on the free daily allowance: nothing to approve
        return provider
    if os.environ.get("IRUN_MOVIE_ALLOW_PAID") != "1":
        raise CQ.CinemaQualityError("Cinema quality: motion budget not approved. Set IRUN_MOVIE_ALLOW_PAID=1 only after approving provider credits.")
    if provider == "elevenlabs":
        import elevenlabs as EL
        try:
            EL.require(int(os.environ.get("IRUN_ELEVEN_RESERVE", "500")) + 1, "movie")
        except Exception as exc:
            raise CQ.CinemaQualityError("Cinema quality: ElevenLabs credit check failed or reserve reached.") from exc
    else:
        account = balance()
        if not account or "error" in account or account.get("mode") == "free":
            raise CQ.CinemaQualityError("Cinema quality: Pollinations account balance could not be verified.")
    return provider


def el_reference(ref, work):
    import elevenlabs as EL
    if ref.startswith("elevenlabs:"):
        return EL.ref_gen(ref.split(":", 1)[1])
    if not ref.startswith("https://"):
        raise CQ.CinemaQualityError("Cinema quality: invalid cast reference.")
    path = os.path.join(work, "ref_" + _h(ref) + ".jpg")
    fetch(ref, path)
    return EL.ref_file(path)


def cast_refs(series_dir, cast, ids=None, work=".", provider=None):
    """Reference portrait per cast id (generated once, kept in content/movie/<series>/refs.json)."""
    refs_path = os.path.join(series_dir, "refs.json")
    refs = json.load(open(refs_path)) if os.path.exists(refs_path) else {}
    os.makedirs(work, exist_ok=True)
    for cid in (ids if ids is not None else list(cast["cast"])):
        if cid in refs and not (provider == "pollinations" and refs[cid].startswith("elevenlabs:")):
            continue
        desc = cast["cast"][cid]
        prompt = (f"Casting headshot photo of an actor playing {desc}. Front facing, neutral expression, head and"
                  f" shoulders, soft key light, plain dark grey studio background, photorealistic, 85mm, sharp focus,"
                  f" no text")
        if provider == "elevenlabs":
            import elevenlabs as EL
            base = cast.get("same_person", {}).get(cid)
            if base and base not in refs:
                cast_refs(series_dir, cast, [base], work, provider)
                refs = json.load(open(refs_path))
            if base:
                prompt = "Same person as the reference, naturally aged. " + prompt
            out = os.path.join(work, f"el_ref_{cid}.png")
            gid = EL.image(prompt, out, refs=[el_reference(refs[base], work)] if base else None, aspect="1:1")
            refs[cid] = "elevenlabs:" + gid
            json.dump(refs, open(refs_path, "w"), indent=2)
            continue
        if FREE and provider != "pollinations":  # casting previews only
            out = os.path.join(work, f"ref_{cid}.jpg")
            try:
                refs[cid] = free_image(prompt, 768, 768, char_seed(cid), out)
            except Exception as e:  # noqa: BLE001
                log("cast ref (free) skipped", cid, str(e)[:120])
                continue
            json.dump(refs, open(refs_path, "w"), indent=2)
            log("cast ref (free)", cid)
            continue
        params = {"model": IMAGE_MODEL, "width": 1024, "height": 1024, "seed": 365}
        base = cast.get("same_person", {}).get(cid)  # e.g. every older Ali is the teen Ali, aged
        if base:
            if base not in refs or (provider == "pollinations" and refs[base].startswith("elevenlabs:")):
                cast_refs(series_dir, cast, [base], work, provider)
                refs = json.load(open(refs_path))
            params["image"] = refs[base]
            prompt = (f"The exact same person as in the reference photo, same face, same bone structure, same scar,"
                      f" now shown as {desc}. " + prompt)
        out = os.path.join(work, f"ref_{cid}.jpg")
        u = media_job("image", prompt, params, out)
        refs[cid] = u or public_url(out)
        json.dump(refs, open(refs_path, "w"), indent=2)
        log("cast ref", cid, refs[cid])
    return refs


def char_seed(cid):
    """One seed per character: the same seed with the same description keeps a face steady across free shots."""
    return int(_h("cast", cid), 16) % 1_000_000


def make_frame(shot, cast, refs, work, seed, cinema=False, provider=None):
    prompt = frame_prompt(shot, cast)
    if provider == "free":
        # The free picture model takes no reference photo: a face is held by the same words and the same seed.
        prompt = prompt.replace(" Keep each character's face exactly like their reference photo.", "")
        cs = shot.get("c") or []
        s2 = char_seed(cs[0]) if cs else seed
        out = os.path.join(work, f"frame_{_h(prompt, 'z-image', s2, ASPECT)}.png")
        if not os.path.exists(out):
            FM.still(prompt, s2, out, wide=wide())
        return out, out
    if provider == "elevenlabs":
        import elevenlabs as EL
        cast_refs_list = [refs[c] for c in shot.get("c", []) if c in refs]
        if len(cast_refs_list) != len(shot.get("c", [])):
            raise CQ.CinemaQualityError("Cinema quality: missing cast reference.")
        wardrobe = cast.get("wardrobe", {})
        ref_list = cast_refs_list + [wardrobe[w]["url"] for w in dict.fromkeys(shot.get("w", {}).values()) if w in wardrobe]
        out = os.path.join(work, f"el_frame_{_h(prompt, seed, ASPECT, ref_list)}.png")
        gid = EL.image(prompt + " Preserve exact reference identity.", out,
                       refs=[el_reference(r, work) for r in ref_list], aspect=ASPECT)
        return out, "elevenlabs:" + gid
    if FREE and provider != "pollinations":
        cs = shot.get("c") or []
        s2 = char_seed(cs[0]) if cs else seed
        gw, gh = gen_size()
        out = os.path.join(work, f"frame_{_h(prompt, 'free', s2, gw, gh)}.jpg")
        return out, free_image(prompt, gw, gh, s2, out)
    out = os.path.join(work, f"frame_{_h(prompt, IMAGE_MODEL, seed, ASPECT)}.jpg")
    params = {"model": IMAGE_MODEL, "width": W, "height": H, "aspectRatio": ASPECT, "seed": seed}
    wd = cast.get("wardrobe", {})
    tees = [wd[w]["url"] for w in dict.fromkeys(shot.get("w", {}).values()) if w in wd]
    imgs = (tees + [refs[c] for c in shot.get("c", []) if c in refs])[:int(cast.get("max_refs", 4))]
    if cinema and any(c not in refs for c in shot.get("c", [])):
        raise CQ.CinemaQualityError("Cinema quality: missing cast reference.")
    if imgs:
        params["image"] = "|".join(imgs)
    try:
        u = media_job("image", prompt, params, out)
    except Exception as e:  # noqa: BLE001
        if cinema and imgs:
            raise CQ.CinemaQualityError("Cinema quality: reference-locked frame generation failed.") from e
        log("frame retry without refs:", e)
        params.pop("image", None)
        u = media_job("image", prompt, params, out)
    return out, (u or public_url(out))


def make_clip(shot, cast, frame_url, work, seed, dur, cinema=False, provider=None):
    if provider == "free":
        talk = shot["t"] == "talk"
        prompt = motion_prompt(shot, cast, talk)
        use_sky = SKY.enabled() and not talk
        model = SKY.MODEL if use_sky else FM.MODEL
        # Separate SkyReels cache from the existing LTX cache; never reuse one as the other.
        cache_key = _h(prompt, dur, ASPECT, model) if use_sky else _h(prompt, dur, ASPECT)
        out = os.path.join(work, f"free_{cache_key}.mp4")
        if not os.path.exists(out):
            tmp = out + ".new.mp4"
            if use_sky:
                SKY.clip(frame_url, prompt, dur, seed, tmp)
            else:
                FM.clip(frame_url, prompt, dur, seed, tmp, wide=wide())  # Spent goes up to build(): try again tomorrow
            try:
                CQ.inspect_clip(tmp, dur, audio=talk)
            except CQ.CinemaQualityError as e:
                return None, None, [str(e)]
            os.replace(tmp, out)
        return out, model, []
    if provider == "elevenlabs":
        import elevenlabs as EL
        talk = shot["t"] == "talk"
        prompt = motion_prompt(shot, cast, talk)
        models = [EL.VIDEO_MODEL] if talk else list(dict.fromkeys([EL.VIDEO_MODEL] + [m for m in os.environ.get("IRUN_ELEVEN_BROLL_MODELS", "").split(",") if m]))
        errs = []
        for model in models:
            try:
                EL.require(int(os.environ.get("IRUN_ELEVEN_RESERVE", "500")) + 1, "scene")
                seconds = next((x for x in TALK_DURS if x >= dur), 8) if model.startswith("veo") else math.ceil(dur)
                if model.startswith("veo") and dur > 8:
                    raise CQ.CinemaQualityError("Cinema quality: split Veo shots longer than 8 seconds.")
                out = os.path.join(work, f"el_clip_{_h(prompt, frame_url, seconds, model, ASPECT)}.mp4")
                EL.video(prompt, out, start=el_reference(frame_url, work), seconds=seconds, model=model, aspect=ASPECT, audio=talk)
                CQ.inspect_clip(out, dur, audio=talk)
                return out, model, errs
            except Exception as exc:
                errs.append(f"{model}: {str(exc)[:180]}")
        return None, None, errs
    if FREE and provider != "pollinations":  # never used by strict film jobs
        return None, None, []
    talk = shot["t"] == "talk"
    prompt = motion_prompt(shot, cast, talk)
    models = list(dict.fromkeys([TALK_MODEL if talk else BROLL_MODEL] + FALLBACK_VIDEO))
    if cinema and talk:
        if dur > max(TALK_DURS):
            raise CQ.CinemaQualityError("Cinema quality: split dialogue shots longer than 8 seconds.")
        models = [TALK_MODEL]  # do not substitute a silent b-roll model for dialogue
    errs = []
    for m in models:
        d = dur
        if m == TALK_MODEL and talk:
            d = next((x for x in TALK_DURS if x >= dur), TALK_DURS[-1])
        params = {"model": m, "image": frame_url, "duration": int(math.ceil(d)), "aspectRatio": ASPECT,
                  "resolution": "720p", "seed": seed}
        if talk or m == TALK_MODEL:
            params["audio"] = "true"
        out = os.path.join(work, f"clip_{_h(prompt, params)}.mp4")
        try:
            media_job("video", prompt, params, out)
            if cinema:
                CQ.inspect_clip(out, dur, audio=talk)
            elif probe_dur(out) < 1.0:
                raise RuntimeError("empty clip")
            return out, m, errs
        except Exception as e:  # noqa: BLE001
            errs.append(f"{m}: {e}")
            log("clip fallback", m, str(e)[:200])
    return None, None, errs


def narrate(lines, outdir):
    """Narrator wavs (cached by text)."""
    import narrator
    todo = [t for t in lines if not os.path.exists(os.path.join(outdir, f"n_{_h(t)}.wav"))]
    if todo:
        tmp = os.path.join(outdir, "_n")
        narrator.main(tmp, todo)
        for i, t in enumerate(todo, 1):
            os.replace(os.path.join(tmp, f"vo{i}.wav"), os.path.join(outdir, f"n_{_h(t)}.wav"))
    return {t: os.path.join(outdir, f"n_{_h(t)}.wav") for t in lines}


MALE_VOICES = ["am_michael", "am_adam", "am_eric", "am_liam", "bm_george", "am_puck", "bm_lewis", "am_fenrir"]
FEMALE_VOICES = ["af_heart", "af_bella", "af_nicole", "af_sarah", "af_nova", "bf_emma", "af_river", "bf_isabella"]
FEMALE_WORDS = re.compile(r"\b(woman|women|girl|mother|mom|sister|daughter|wife|grandmother|grandma|aunt|she|her|"
                          r"lady|female|latina|niece|queen|actress)\b", re.I)


def voice_for(who, cast):
    """A steady Kokoro voice per character (cast.json "voices" overrides)."""
    base = who.split("(")[0].strip()
    if cast.get("voices", {}).get(base):
        return cast["voices"][base]
    desc = cast["cast"].get(base, base)
    pool = FEMALE_VOICES if FEMALE_WORDS.search(desc) else MALE_VOICES
    return pool[int(_h("voice", base), 16) % len(pool)]


def dialogue(shot, cast, work):
    """Free mode: speak a talk shot's lines with each character's own voice. Returns a wav or None."""
    lines = [(w, t) for w, t in speakers(shot["s"], cast) if t]
    if not lines:
        return None
    out = os.path.join(work, f"dlg_{_h(lines)}.wav")
    if os.path.exists(out):
        return out
    try:
        import numpy as np
        import soundfile as sf
        import narrator
        k = narrator._kokoro()
    except Exception as e:  # noqa: BLE001
        log("dialogue voices unavailable (subtitles only):", e)
        return None
    parts, sr = [], 24000
    for who, text in lines:
        a, sr = k.create(text, voice=voice_for(who, cast), speed=1.0, lang="en-us")
        parts += [a, np.zeros(int(sr * 0.28), dtype=a.dtype)]
    raw = out + ".raw.wav"
    sf.write(raw, np.concatenate(parts), sr)
    narrator._ffmpeg(raw, narrator.POLISH, out)
    os.remove(raw)
    return out


def make_score(ep, total, work):
    mood = {1: "dark tense urban", 6: "war tension, pounding", 9: "war tension, dread", 10: "tragic, war",
            11: "grief, solemn", 12: "lonely, cold", 14: "haunted, nightmares"}
    m = mood.get(ep["n"], "hopeful, rising, emotional" if ep["n"] >= 15 else "tense, determined, gritty")
    prompt = ep.get("score") or (f"Cinematic orchestral film score for a prestige drama, {m}. Low strings, deep piano notes, subtle"
              f" pulsing percussion, slow build, no vocals, no lyrics.")
    out = os.path.join(work, f"score_{ep['n']}_{int(total)}.mp3")
    if ep.get("score_url"):
        try:
            return fetch(ep["score_url"], out)
        except Exception as e:  # noqa: BLE001
            log("supplied score failed:", e)
    if FREE:
        raise_free = True
    else:
        raise_free = False
    if os.environ.get("ELEVENLABS_API_KEY") and os.environ.get("IRUN_SCORE") == "elevenlabs":
        try:
            import elevenlabs as EL
            if not os.path.exists(out):
                EL.music(prompt, out, seconds=min(300, total + 4))
            return out
        except Exception as e:  # noqa: BLE001
            log("ElevenLabs score failed, trying Pollinations:", e)
    try:
        if raise_free:
            raise RuntimeError("free mode")
        media_job("audio", prompt, {"model": SCORE_MODEL, "duration": int(min(180, total + 4)), "seed": ep["n"]}, out)
        return out
    except Exception as e:  # noqa: BLE001
        log("score: free original pad score", "" if raise_free else e)
        out = os.path.join(work, f"score_{ep['n']}_{int(total)}.wav")
        free_score(total + 4, out, ep["n"])
        return out


def free_score(seconds, out, seed=1):
    """Original cinematic bed, generated locally: minor-key string pads, low piano pulse, heartbeat sub, swell."""
    import numpy as np
    sr = 48000
    n = int(seconds * sr)
    t = np.arange(n) / sr
    roots = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]  # Am F C G
    k = seed % 4
    roots = roots[k:] + roots[:k]
    bar = 4 * 60 / 72.0
    pad = np.zeros(n)
    piano = np.zeros(n)
    for i in range(int(seconds / bar) + 1):
        a, b = int(i * bar * sr), min(n, int((i + 1) * bar * sr))
        if a >= n:
            break
        tt = t[a:b] - t[a]
        env = np.minimum(1, tt / 1.2) * np.minimum(1, (bar - tt) / 0.8 + 0.05)
        for m in roots[i % 4]:
            f = 440 * 2 ** ((m - 69) / 12)
            for det in (-0.12, 0.0, 0.13):
                pad[a:b] += env * np.sin(2 * np.pi * f * (1 + det / 100) * tt) * 0.06
            pad[a:b] += env * np.sin(2 * np.pi * f / 2 * tt) * 0.05
        for q in range(4):  # low piano note each beat
            s0 = a + int(q * bar / 4 * sr)
            if s0 >= b:
                break
            f = 440 * 2 ** ((roots[i % 4][q % 3] - 12 - 69) / 12)
            ln = min(b - s0, int(1.6 * sr))
            tq = np.arange(ln) / sr
            piano[s0:s0 + ln] += np.exp(-tq * 2.6) * (np.sin(2 * np.pi * f * tq) + 0.35 * np.sin(4 * np.pi * f * tq)) * 0.11
    beat = 60 / 72.0
    sub = np.zeros(n)
    for j in range(int(seconds / beat)):
        for off, amp in ((0, 0.5), (0.22, 0.32)):
            s0 = int((j * beat + off) * sr)
            ln = min(n - s0, int(0.35 * sr))
            if ln <= 0:
                continue
            tq = np.arange(ln) / sr
            sub[s0:s0 + ln] += amp * np.exp(-tq * 11) * np.sin(2 * np.pi * (48 + 30 * np.exp(-tq * 30)) * tq)
    swell = np.clip(t / max(1, seconds * 0.85), 0, 1) ** 2
    mix = pad * (0.7 + 0.6 * swell) + piano + sub * (0.25 + 0.5 * swell)
    mix = np.tanh(mix * 1.6) * 0.6
    st = np.stack([mix, np.roll(mix, int(0.011 * sr))], axis=1)
    raw = out + ".raw.wav"
    import soundfile as sf
    sf.write(raw, st.astype("float32"), sr)
    sh(["ffmpeg", "-y", "-v", "error", "-i", raw, "-af",
        "aecho=0.7:0.6:60|110:0.25|0.18,lowpass=f=7000,afade=t=in:d=2", "-ar", "48000", out])
    os.remove(raw)
    return out


# ---------------------------------------------------------------- text overlays
def F(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def accent(cast):
    h = cast.get("accent", "#d62027").lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def brand_png(path, cast, ep):
    """Brand on screen every frame: two-tone wordmark top-left, episode bug top-right."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    a, b = cast["brand"]
    f = F("BarlowCondensed-ExtraBold.ttf", 64)
    d.text((60, 70), a, font=f, fill=(255, 255, 255, 245), stroke_width=3, stroke_fill=(0, 0, 0, 170))
    d.text((60 + d.textlength(a, font=f) + 4, 70), b, font=f, fill=accent(cast) + (255,), stroke_width=3,
           stroke_fill=(0, 0, 0, 170))
    sm = F("SpaceMono-Bold.ttf", 26)
    tag = f"{cast.get('series', '')}  EP.{ep['n']:02d}".strip()
    d.text((W - 60 - d.textlength(tag, font=sm), 92), tag, font=sm, fill=(255, 255, 255, 220), stroke_width=2,
           stroke_fill=(0, 0, 0, 170))
    im.save(path)


def logo_png(path, src):
    """Full-frame transparent overlay with the owner's logo small in the top-right corner."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    lg = Image.open(src).convert("RGBA")
    w = 150 if not wide() else 170
    lg = lg.resize((w, max(1, round(lg.height * w / lg.width))))
    lg.putalpha(Image.eval(lg.getchannel("A"), lambda v: int(v * 0.88)))
    im.alpha_composite(lg, (W - w - 54, 64 if not wide() else 48))
    im.save(path)


_STT = None


def word_times(path):
    """Word start/end times of what is actually spoken in a clip or narration file (faster-whisper, CPU).
    Returns [] when no speech is found or faster-whisper is missing; captions then fall back to even timing."""
    global _STT
    try:
        from faster_whisper import WhisperModel
        import numpy as np
    except ImportError:
        return []
    try:
        if _STT is None:
            _STT = WhisperModel(os.environ.get("IRUN_STT_MODEL", "base.en"), device="cpu", compute_type="int8")
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                             capture_output=True, check=True).stdout
        a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768
        segs, _ = _STT.transcribe(a, word_timestamps=True, vad_filter=True)
        return [(w.start, w.end) for sg in segs for w in (sg.words or [])]
    except Exception as e:  # never let captions stop a render
        log("captions: speech timing unavailable", str(e)[:120])
        return []


def caption_groups(lines, times, a, b, offset=0.0):
    """Split the script's exact words into short on-beat groups (max 3 words, breaking after punctuation) and time
    each group to the spoken words; the words shown are always the script's, never the transcript's."""
    words = [w for ln in lines for w in ln.split()]
    if not words:
        return []
    groups, cur = [], []
    for k, w in enumerate(words):
        cur.append(k)
        if len(cur) == 3 or w[-1:] in ".?!,;:" or w.endswith("..."):
            groups.append(cur)
            cur = []
    if cur:
        groups.append(cur)
    n = len(words)
    if times:
        t0 = [x[0] + offset for x in times]
        t1 = [x[1] + offset for x in times]
        m = len(times)
        def at(k):
            return t0[min(m - 1, round(k * m / n))]
        def end(k):
            return t1[min(m - 1, round((k + 1) * m / n) - 1)]
    else:
        tot = sum(len(w) + 1 for w in words)
        cum, acc = [], 0
        for w in words:
            cum.append(acc)
            acc += len(w) + 1
        def at(k):
            return a + (b - a) * cum[k] / tot
        def end(k):
            return a + (b - a) * (cum[k] + len(words[k]) + 1) / tot
    out = []
    for g in groups:
        s0, s1 = max(a, at(g[0])), min(b, max(end(g[-1]), at(g[0]) + 0.35))
        out.append((" ".join(words[k] for k in g), s0, s1))
    for k in range(len(out) - 1):  # no gaps or overlaps between consecutive groups
        out[k] = (out[k][0], out[k][1], max(out[k][1] + 0.2, out[k + 1][1]))
    return out


def overlay_png(path, sub=None, loc=None):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if loc:
        f = F("SpaceMono-Bold.ttf", 34)
        ly = int(H * 0.135) if not wide() else 120
        d.text((72, ly), loc, font=f, fill=(245, 246, 250, 235), stroke_width=2, stroke_fill=(0, 0, 0, 160))
        d.rectangle((72, ly + 52, 72 + 90, ly + 56), fill=RED + (255,))
    if sub and os.environ.get("IRUN_CAPTION_STYLE", "box") == "box":  # bold white-box caption, one beat at a time
        f = F("BarlowCondensed-ExtraBold.ttf", 76)
        lines = wrap(sub.upper(), f, min(W - 220, 1300))
        y = (H - 520 if not wide() else H - 230) - (len(lines) - 1) * 96
        for ln in lines:
            tw = d.textlength(ln, font=f)
            x0 = (W - tw) / 2
            d.rounded_rectangle((x0 - 26, y - 10, x0 + tw + 26, y + 88), radius=14, fill=(255, 255, 255, 245))
            d.text((x0, y), ln, font=f, fill=(10, 10, 12, 255))
            y += 96
    elif sub:
        f = F("BarlowCondensed-SemiBold.ttf", 58)
        lines = wrap(sub, f, min(W - 180, 1400))
        y = (H - 430 if not wide() else H - 190) - (len(lines) - 1) * 66
        for ln in lines:
            tw = d.textlength(ln, font=f)
            d.text(((W - tw) / 2, y), ln, font=f, fill=(255, 255, 255, 255), stroke_width=4,
                   stroke_fill=(0, 0, 0, 220))
            y += 66
    im.save(path)


def wrap(text, font, maxw):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if font.getlength(t) <= maxw:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def title_card(path, cast, ep):
    if wide():
        return title_card_wide(path, cast, ep)
    im = Image.new("RGB", (W, H), (6, 6, 9))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-200, 640, W + 200, 1300),
                                 fill=tuple(int(c * 0.35) for c in accent(cast)) if cast.get("brand") else (90, 8, 12))
    im = Image.blend(im, glow.filter(ImageFilter.GaussianBlur(160)), 0.85)
    d = ImageDraw.Draw(im)
    big = F("BarlowCondensed-ExtraBold.ttf", 200)
    for i, word in enumerate(cast["film"].split()):
        tw = d.textlength(word, font=big)
        d.text(((W - tw) / 2, 700 + i * 190), word, font=big,
               fill=accent(cast) if (cast.get("brand") and i == 1) else (245, 246, 250), stroke_width=3,
               stroke_fill=accent(cast) if not cast.get("brand") else (0, 0, 0))
    small = F("SpaceMono-Bold.ttf", 36)
    line = (f"{cast['series']}  /  " if cast.get("series") else "") + f"EPISODE {ep['n']}  /  {ep['title'].upper()}"
    tw = d.textlength(line, font=small)
    d.text(((W - tw) / 2, 1130), line, font=small, fill=(220, 220, 228))
    im.save(path)


def title_card_wide(path, cast, ep):
    im = Image.new("RGB", (W, H), (6, 6, 9))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((W * 0.15, H * 0.2, W * 0.85, H * 0.85), fill=tuple(int(c * 0.35) for c in accent(cast)))
    im = Image.blend(im, glow.filter(ImageFilter.GaussianBlur(180)), 0.85)
    d = ImageDraw.Draw(im)
    size = 190
    big = F("BarlowCondensed-ExtraBold.ttf", size)
    film = cast["film"]
    while d.textlength(film, font=big) > W - 240 and size > 90:
        size -= 10
        big = F("BarlowCondensed-ExtraBold.ttf", size)
    tw = d.textlength(film, font=big)
    d.text(((W - tw) / 2, H * 0.36), film, font=big, fill=(245, 246, 250), stroke_width=3, stroke_fill=(0, 0, 0))
    small = F("SpaceMono-Bold.ttf", 34)
    line = (f"{cast['series']}  /  " if cast.get("series") else "") + f"EPISODE {ep['n']}  /  {ep['title'].upper()}"
    tw = d.textlength(line, font=small)
    d.text(((W - tw) / 2, H * 0.36 + size + 30), line, font=small, fill=(220, 220, 228))
    d.rectangle((W / 2 - 60, H * 0.36 + size + 90, W / 2 + 60, H * 0.36 + size + 94), fill=accent(cast))
    im.save(path)


def end_card_wide(path, cast, ep, follow, link):
    import qr
    im = Image.new("RGB", (W, H), (6, 6, 9))
    d = ImageDraw.Draw(im)
    big = F("BarlowCondensed-ExtraBold.ttf", 130)
    d.text((140, 220), cast["film"], font=big, fill=(245, 246, 250), stroke_width=2, stroke_fill=accent(cast))
    mid = F("BarlowCondensed-SemiBold.ttf", 60)
    sm = F("SpaceMono-Bold.ttf", 30)
    nxt = (f"EPISODE {ep['n'] + 1}: {ep['next'].upper()}" if ep.get("next") else "THE END")
    d.text((140, 400), nxt, font=mid, fill=(245, 246, 250))
    d.text((140, 480), "NEXT EPISODE SOON" if ep.get("next") else "THANK YOU FOR WATCHING", font=sm, fill=accent(cast))
    d.text((140, 620), follow, font=mid, fill=(230, 230, 236))
    d.text((140, 700), "TURN NEGATIVE INTO POSITIVE", font=sm, fill=(160, 160, 172))
    d.text((140, 900), cast.get("credit", "FROM THE SCREENPLAY BY ELVIN TORRES SR."), font=sm, fill=(141, 140, 156))
    card = qr.card(link, size=420, label=cast.get("qr_label", "SCAN TO FOLLOW"))
    im.paste(card, (W - 140 - card.width, (H - card.height) // 2), card if card.mode == "RGBA" else None)
    im.save(path)


def end_card(path, cast, ep, follow, link):
    if wide():
        return end_card_wide(path, cast, ep, follow, link)
    if cast.get("shop"):
        return shop_end_card(path, cast, ep)
    import qr
    im = Image.new("RGB", (W, H), (6, 6, 9))
    d = ImageDraw.Draw(im)
    big = F("BarlowCondensed-ExtraBold.ttf", 150)
    for i, word in enumerate(cast["film"].split()):
        tw = d.textlength(word, font=big)
        d.text(((W - tw) / 2, 300 + i * 140), word, font=big, fill=(245, 246, 250), stroke_width=2,
               stroke_fill=RED)
    sm = F("SpaceMono-Bold.ttf", 34)
    mid = F("BarlowCondensed-SemiBold.ttf", 64)
    nxt = (f"EPISODE {ep['n'] + 1}: {ep['next'].upper()}" if ep.get("next") else "THE END")
    sub = cast.get("next_note", "IN 48 HOURS") if ep.get("next") else "THANK YOU FOR WATCHING"
    for txt, f, y, col in ((nxt, mid, 640, (245, 246, 250)), (sub, sm, 730, RED)):
        tw = d.textlength(txt, font=f)
        d.text(((W - tw) / 2, y), txt, font=f, fill=col)
    card = qr.card(link, size=420, label=cast.get("qr_label", "SCAN TO FOLLOW"))
    im.paste(card, ((W - card.width) // 2, 860), card if card.mode == "RGBA" else None)
    for txt, y in ((follow, 1340), ("TURN NEGATIVE INTO POSITIVE", 1410),
                   (cast.get("credit", "FROM THE SCREENPLAY BY ELVIN TORRES SR."), 1640)):
        f = mid if y == 1340 else sm
        tw = d.textlength(txt, font=f)
        d.text(((W - tw) / 2, y), txt, font=f, fill=(230, 230, 236) if y != 1640 else (141, 140, 156))
    im.save(path)


def shop_end_card(path, cast, ep):
    """Brand + product + price + QR straight to the shop + next episode."""
    import qr
    sh_ = cast["shop"]
    acc = accent(cast)
    im = Image.new("RGB", (W, H), (6, 6, 9))
    glow = Image.new("RGB", (W, H), (0, 0, 0))
    ImageDraw.Draw(glow).ellipse((-200, 120, W + 200, 760), fill=tuple(int(c * 0.35) for c in acc))
    im = Image.blend(im, glow.filter(ImageFilter.GaussianBlur(170)), 0.9)
    d = ImageDraw.Draw(im)
    big = F("BarlowCondensed-ExtraBold.ttf", 148)
    a, b = cast["brand"]
    tw = d.textlength(a + b, font=big)
    x = (W - tw) / 2
    d.text((x, 230), a, font=big, fill=(245, 246, 250))
    d.text((x + d.textlength(a, font=big), 230), b, font=big, fill=acc)
    mid = F("BarlowCondensed-ExtraBold.ttf", 92)
    sm = F("SpaceMono-Bold.ttf", 34)
    for txt, f, y, col in ((sh_["product"], mid, 470, (245, 246, 250)),
                           (f"{sh_['tag']}  ·  {sh_['price']}", sm, 590, acc)):
        tw = d.textlength(txt, font=f)
        d.text(((W - tw) / 2, y), txt, font=f, fill=col)
    if sh_.get("photo") and os.path.exists(os.path.join(ROOT, sh_["photo"])):
        ph = Image.open(os.path.join(ROOT, sh_["photo"])).convert("RGB")
        ph.thumbnail((440, 440))
        im.paste(ph, (W // 2 - ph.width - 20, 690))
        card = qr.card(sh_["link"], size=400, label=sh_.get("cta", "SCAN TO SHOP"))
        im.paste(card, (W // 2 + 20, 690), card)
    else:
        card = qr.card(sh_["link"], size=420, label=sh_.get("cta", "SCAN TO SHOP"))
        im.paste(card, ((W - card.width) // 2, 690), card)
    nm = F("BarlowCondensed-SemiBold.ttf", 64)
    nxt = f"NEXT: EPISODE {ep['n'] + 1}  {ep['next'].upper()}" if ep.get("next") else ""
    for txt, f, y, col in ((sh_.get("site", ""), mid, 1250, (245, 246, 250)), (nxt, nm, 1420, (230, 230, 236)),
                           ("TURN NEGATIVE INTO POSITIVE", sm, 1530, (160, 160, 172)),
                           ("FOLLOW @HOODSTAR365", sm, 1600, acc)):
        tw = d.textlength(txt, font=f)
        d.text(((W - tw) / 2, y), txt, font=f, fill=col)
    im.save(path)


# ---------------------------------------------------------------- ffmpeg
def sh(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(" ".join(cmd[:6]) + " ... " + r.stderr[-800:])
    return r.stdout


def probe_dur(p):
    try:
        return float(sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p]).strip())
    except Exception:  # noqa: BLE001
        return 0.0


def has_audio(p):
    return "audio" in sh(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", p])


def audio_dur(p):
    return wav_dur(p) if p.endswith(".wav") else probe_dur(p)


def wav_dur(p):
    with wave.open(p) as w:
        return w.getnframes() / w.getframerate()


MOVES = ("push", "pan_r", "pull", "tilt_up", "pan_l", "push_hard")


def camera_move(move, dur):
    """Eased camera move on a still (input pre-scaled 2x so the move is smooth, not jittery)."""
    n = max(2, int(dur * FPS))
    t = f"(on/{n})"
    e = f"({t}*{t}*(3-2*{t}))"  # smoothstep ease in/out
    drift_x = "+6*sin(on/23)"   # slow handheld drift
    drift_y = "+5*cos(on/29)"
    cx, cy = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    z, x, y = "1.0", cx, cy
    if move == "push":
        z = f"1.0+0.10*{e}"
    elif move == "push_hard":
        z = f"1.02+0.16*{e}"
    elif move == "pull":
        z = f"1.14-0.11*{e}"
    elif move == "pan_r":
        z, x = "1.12", f"(iw-iw/zoom)*(0.1+0.8*{e})"
    elif move == "pan_l":
        z, x = "1.12", f"(iw-iw/zoom)*(0.9-0.8*{e})"
    elif move == "tilt_up":
        z, y = "1.12", f"(ih-ih/zoom)*(0.85-0.7*{e})"
    return (f"scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2},"
            f"zoompan=z='{z}':d=1:x='{x}{drift_x}':y='{y}{drift_y}':s={W}x{H}:fps={FPS},")


def render_shot(src, out, dur, grade, ovs, still=False, move="push", audio=None, cinema=False):
    """One graded shot with its audio (or silence); ovs = [(png, start, end)] burned in.
    still: animate the image with a camera move. audio: a wav to lay under the shot (free-mode dialogue)."""
    if cinema and still:
        raise CQ.CinemaQualityError("Cinema quality: still shot refused by editor.")
    if cinema:
        dur = min(dur, probe_dur(src))
    vin = (["-loop", "1", "-t", f"{dur:.3f}", "-i", src] if still else ["-i", src])
    zoom = camera_move(move, dur) if still else ""
    pre = "" if still else f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
    padding = "" if cinema else "tpad=stop_mode=clone:stop_duration=3,"
    vf = (f"[0:v]{pre}{zoom}fps={FPS},"
          f"{padding}trim=0:{dur:.3f},setpts=PTS-STARTPTS,{GRADE[grade]},"
          f"noise=alls=7:allf=t,vignette=PI/4.5,format=yuv420p[v0]")
    ov_in = []
    for k, (png, a, b) in enumerate(ovs, 1):
        ov_in += ["-loop", "1", "-t", f"{dur:.3f}", "-i", png]
        vf += (f";[{k}:v]format=rgba,fade=t=in:st={max(0.0, a + 0.1):.3f}:d=0.25:alpha=1,"
               f"fade=t=out:st={max(a + 0.4, b - 0.3):.3f}:d=0.25:alpha=1[o{k}];[v{k-1}][o{k}]overlay=0:0[v{k}]")
    vf += f";[v{len(ovs)}]format=yuv420p[vo]"
    aud = (not still) and has_audio(src)
    if audio:
        ov_in += ["-i", audio]
        af = (f";[{len(ovs) + 1}:a]aresample=48000,aformat=channel_layouts=stereo,adelay=250|250,apad,"
              f"atrim=0:{dur:.3f}[a]")
    elif aud:
        af = f";[0:a]aresample=48000,aformat=channel_layouts=stereo,apad,atrim=0:{dur:.3f},afade=t=in:d=0.08,afade=t=out:st={max(0, dur-0.15):.3f}:d=0.15[a]"
    else:
        af = f";anullsrc=r=48000:cl=stereo,atrim=0:{dur:.3f}[a]"
    sh(["ffmpeg", "-y", "-v", "error", *vin, *ov_in,
        "-filter_complex", vf + af, "-map", "[vo]", "-map", "[a]", "-r", str(FPS), "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-t", f"{dur:.3f}", out])


def card_clip(png, out, dur):
    sh(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-framerate", str(FPS), "-t", f"{dur}", "-i", png, "-f", "lavfi", "-i",
        "anullsrc=r=48000:cl=stereo", "-filter_complex",
        f"[0:v]scale={W}:{H},zoompan=z='1.0+0.0006*on':d=1:s={W}x{H}:fps={FPS},noise=alls=6:allf=t,"
        f"fade=t=in:d=0.4,fade=t=out:st={dur-0.4}:d=0.4,format=yuv420p[v]", "-map", "[v]", "-map", "1:a",
        "-t", f"{dur}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-ar", "48000", out])


# ---------------------------------------------------------------- episode
def build(series, n, out, work, sdir=None):
    sdir = sdir or os.path.join(ROOT, "content", "movie", series)
    cast = json.load(open(os.path.join(sdir, "cast.json")))
    ep = next(e for e in json.load(open(os.path.join(sdir, "episodes.json")))["episodes"] if e["n"] == n)
    work = os.path.join(work, f"{series}-ep{n:02d}-{ASPECT.replace(':', 'x')}")
    os.makedirs(work, exist_ok=True)
    cinema = True  # all movies, including legacy jobs, fail closed
    provider = require_motion(ep["shots"])
    report = {"series": series, "episode": n, "title": ep["title"], "aspect": ASPECT,
              "quality": "cinema" if cinema else "standard",
              "mode": "supplied" if provider == "supplied" else "ai-generated", "provider": provider, "balance_start": balance() if provider == "pollinations" else {}, "shots": []}
    log(f"EPISODE {n}: {ep['title']}  balance:", report["balance_start"])

    ids = sorted({c for s in ep["shots"] for c in s.get("c", [])})
    ids = [c for c in ids if any(c in x.get("c", []) and not x.get("clip") for x in ep["shots"])]
    if provider == "free":  # finished shots are kept with the script, so tomorrow's allowance continues from here
        photo = json.load(open(os.path.join(sdir, "refs.json"))) if os.path.exists(os.path.join(sdir, "refs.json")) else {}
        locked = [c for c in ids if c in photo]
        if locked:  # never film a stranger as a real person
            raise CQ.CinemaQualityError("Cinema quality: the free models cannot keep a real face from a photo ("
                                        + ", ".join(locked) + "). Use an invented character or an approved paid provider.")
        work_shots = os.path.join(sdir, "shots", f"ep{n:02d}")
        os.makedirs(work_shots, exist_ok=True)
    refs = cast_refs(sdir, cast, ids, work, provider) if ids and provider != "free" else {}
    vo = narrate([s["s"] for s in ep["shots"] if s["t"] == "vo" and not s.get("vo_url")], work)
    for k, s in enumerate(ep["shots"]):
        if s["t"] == "vo" and s.get("vo_url"):
            vo[s["s"]] = fetch(s["vo_url"], os.path.join(work, f"vo_{_h(s['vo_url'])}.mp3"))

    # timing: vo shots must hold the whole narration line
    for s in ep["shots"]:
        if s["t"] == "vo" and not s.get("clip"):
            s["d"] = min(10, max(s["d"], math.ceil(audio_dur(vo[s["s"]]) + 0.9)))

    def one(i_s):
        i, s = i_s
        seed = int(_h(series, n, i), 16) % 2_000_000_000
        rec = {"i": i, "t": s["t"], "v": s["v"][:80]}
        if s.get("clip"):  # real footage supplied for this shot (e.g. filmed in ElevenLabs / Veo)
            try:
                p = fetch(s["clip"], os.path.join(work, f"supplied_{_h(s['clip'])}.mp4"))
                if cinema:
                    rec["quality"] = CQ.inspect_clip(p, audio=s["t"] == "talk")
                rec.update(model=s.get("model", "supplied"))
                return i, p, p, rec
            except Exception as e:  # noqa: BLE001
                rec["error"] = str(e)[:300]
                return i, None, None, rec
        try:
            if provider == "free":
                fpath, furl = make_frame(s, cast, refs, work_shots, seed, provider=provider)
                clip, model, errs = make_clip(s, cast, furl, work_shots, seed, s["d"], provider=provider)
                rec.update(model=model or "still", errors=errs)
                return i, fpath, clip, rec
            fpath, furl = make_frame(s, cast, refs, work, seed, cinema=cinema, provider=provider)
            rec["frame"] = furl
            clip, model, errs = make_clip(s, cast, furl, work, seed, s["d"], cinema=cinema, provider=provider)
            rec.update(model=model or "still", errors=errs)
            return i, fpath, clip, rec
        except FM.Spent as e:
            rec.update(waiting=True, error=str(e)[:300])
            return i, None, None, rec
        except Exception as e:  # noqa: BLE001
            rec["error"] = str(e)[:300]
            return i, None, None, rec

    with cf.ThreadPoolExecutor(max_workers=max(1, int(os.environ.get("IRUN_MOVIE_PARALLEL", "2" if provider != "supplied" else "4")))) as ex:
        results = sorted(ex.map(one, enumerate(ep["shots"])), key=lambda r: r[0])

    if cinema:
        failed = [str(i + 1) for i, f, clip, rec in results if not f or not clip]
        if any(rec.get("waiting") for *_, rec in results):
            raise FM.Spent(f"{len(results) - len(failed)} of {len(results)} shots filmed; today's free allowance is used. "
                           "Run it again tomorrow and it carries on from here.")
        if failed:
            raise CQ.CinemaQualityError("Cinema quality: rejected shots " + ", ".join(failed) + "; check provider and shot duration; no fallback exported.")
    parts, vo_at, t = [], [], 0.0
    for i, fpath, clip, rec in results:
        s = ep["shots"][i]
        report["shots"].append(rec)
        if not fpath:
            log("shot", i, "FAILED", rec.get("error"))
            continue
        dur = float(s["d"])
        if clip and s.get("clip"):
            dur = min(probe_dur(clip), float(s.get("max_d", 10)))
        elif clip and s["t"] == "talk":
            dur = max(dur, min(probe_dur(clip), 8.0))  # never cut a spoken line short
        spoken = dialogue(s, cast, work) if (not clip and s["t"] == "talk") else None
        if spoken:
            dur = max(dur, min(wav_dur(spoken) + 0.7, 12.0))
        ovs = []
        if cast.get("brand"):
            bp = os.path.join(work, "brand.png")
            if not os.path.exists(bp):
                brand_png(bp, cast, ep)
            ovs.append((bp, -0.2, dur + 2))
        if cast.get("logo"):  # owner's logo bug, top-right, on every shot
            lp = os.path.join(work, "logo.png")
            if not os.path.exists(lp):
                logo_png(lp, os.path.join(ROOT, cast["logo"]))
            ovs.append((lp, -0.2, dur + 2))
        if s.get("loc"):
            ovs.append((os.path.join(work, f"loc_{i}.png"), 0.0, min(dur, 3.2)))
            overlay_png(ovs[-1][0], loc=s["loc"])
        caps = []
        if s["t"] == "talk":  # the script's words on screen in short beats, timed to the spoken line
            lines = [ln for _, ln in speakers(s["s"], cast)]
            src = clip if clip else spoken
            caps = caption_groups(lines, word_times(src) if src else [], 0.2, dur - 0.3)
        elif s["t"] == "vo" and vo.get(s["s"]):  # narration captions, timed to the narrator file
            caps = caption_groups([s["s"]], word_times(vo[s["s"]]), 0.35, dur - 0.2, offset=0.35)
        for k, (txt, a, b) in enumerate(caps):
            ovs.append((os.path.join(work, f"sub_{i}_{k}.png"), a, b))
            overlay_png(ovs[-1][0], sub=txt)
        p = os.path.join(work, f"shot_{i:02d}.mp4")
        move = s.get("cam") or ("push_hard" if i == 0 else MOVES[i % len(MOVES)])
        render_shot(clip or fpath, p, dur, s["g"], ovs, still=clip is None, move=move, audio=spoken, cinema=cinema)
        if cinema:
            dur = min(dur, probe_dur(p))
        if s["t"] == "vo":
            vo_at.append((t + 0.35, vo[s["s"]]))
        parts.append(p)
        t += dur
        if i == int(ep.get("title_after", 0)):  # title card after the cold open (script may place it later)
            tpng = os.path.join(work, "title.png")
            title_card(tpng, cast, ep)
            tp = os.path.join(work, "title.mp4")
            card_clip(tpng, tp, 2.8)
            parts.append(tp)
            title_at = t
            t += 2.8
    try:
        acct = json.load(open(os.path.join(ROOT, "config", "series.json")))
        ser = next((x for x in acct["series"] if x["id"] == series), {})
    except (OSError, ValueError):
        ser = {}
    epng = os.path.join(work, "end.png")
    end_card(epng, cast, ep, cast.get("follow", "FOLLOW @HOODSTAR365"),
             cast.get("link") or ser.get("link", "https://www.instagram.com/hoodstar365/"))
    ep_end = os.path.join(work, "end.mp4")
    card_clip(epng, ep_end, 4.5)
    parts.append(ep_end)
    total = t + 4.5

    lst = os.path.join(work, "concat.txt")
    open(lst, "w").write("".join(f"file '{os.path.abspath(p)}'\n" for p in parts))
    cut = os.path.join(work, "cut.mp4")
    sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", cut])

    score = make_score(ep, total, work)
    # mix: dialogue/ambience from the clips + narrator + score ducked under both
    ins = ["-i", cut, "-i", score] + sum((["-i", f] for _, f in vo_at), [])
    fc = [f"[0:a]volume=1.0[dlg]",
          f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.2f},"
          f"afade=t=in:d=1.5,afade=t=out:st={total-2.5:.2f}:d=2.5,volume=0.55[sc]"]
    names = []
    for k, (at, _) in enumerate(vo_at):
        fc.append(f"[{k+2}:a]aresample=48000,aformat=channel_layouts=stereo,adelay={int(at*1000)}|{int(at*1000)},"
                  f"volume=1.35[n{k}]")
        names.append(f"[n{k}]")
    if names:
        fc.append("".join(names) + f"amix=inputs={len(names)}:normalize=0[nar]")
        fc.append("[dlg][nar]amix=inputs=2:normalize=0,asplit=2[voice][key]")
    else:
        fc.append("[dlg]asplit=2[voice][key]")
    fc.append("[sc][key]sidechaincompress=threshold=0.03:ratio=8:attack=20:release=400[duck]")
    fc.append(f"[voice][duck]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5,atrim=0:{total:.2f}[mix]")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    sh(["ffmpeg", "-y", "-v", "error", *ins, "-filter_complex", ";".join(fc), "-map", "0:v", "-map", "[mix]",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out])
    if cinema:
        report["export_quality"] = CQ.inspect_clip(out, total, audio=True, motion=False)
    poster = out.rsplit(".", 1)[0] + ".jpg"
    sh(["ffmpeg", "-y", "-v", "error", "-ss", f"{min(1.5, total/2):.2f}", "-i", out, "-frames:v", "1", "-q:v", "3",
        poster])
    report.update(duration=round(probe_dur(out), 2), balance_end=balance(),
                  stills=[r["i"] for r in report["shots"] if r.get("model") in ("still", None) and not r.get("error")],
                  failed=[r["i"] for r in report["shots"] if r.get("error")])
    if all(x.get("clip") for x in ep["shots"]):
        report["mode"] = "supplied-motion"
    elif any(x.get("clip") for x in ep["shots"]):
        report["mode"] = "mixed-generated-and-supplied"
    json.dump(report, open(out.rsplit(".", 1)[0] + ".json", "w"), indent=2)
    log("done", out, report["duration"], "s  stills:", report["stills"], "failed:", report["failed"])
    return report


if __name__ == "__main__":
    __import__("budget").preflight("movie")  # iRun credit check: no surprise limits before a big job
    ap = argparse.ArgumentParser()
    ap.add_argument("series")
    ap.add_argument("episode", nargs="?", type=int)
    ap.add_argument("out", nargs="?")
    ap.add_argument("--work", default=os.path.join(ROOT, "work"))
    ap.add_argument("--cinema", action="store_true", help="reject stills, silent dialogue, and failed clips")
    ap.add_argument("--refs-only", action="store_true", help="generate the cast reference portraits and stop")
    ap.add_argument("--aspect", default=None, help="9:16 (default) or 16:9")
    ap.add_argument("--dir", default=None, help="series folder (default content/movie/<series>)")
    a = ap.parse_args()
    if a.cinema:
        os.environ["IRUN_CINEMA_QUALITY"] = "1"
    if a.aspect:
        set_aspect(a.aspect)
    if a.refs_only:
        sd = os.path.join(ROOT, "content", "movie", a.series)
        print(json.dumps(cast_refs(sd, json.load(open(os.path.join(sd, "cast.json"))), None, a.work), indent=2))
    else:
        build(a.series, a.episode, a.out, a.work, a.dir)
