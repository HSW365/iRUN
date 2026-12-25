"""iRun YouTube agents: 41 agents in 7 teams run three YouTube channels (youtube.html).

  python engine/yt_agents.py plan   [channel ...]        Ideas team: outliers, trends, comment questions, scored ideas
  python engine/yt_agents.py make   <channel> [item ...]  Builds the batch in config/youtube_batch.json for one channel
  python engine/yt_agents.py upload [channel ...]        Uploads APPROVED items only, at the channel's time slots
  python engine/yt_agents.py comments [channel ...]      Drafts replies; posts them only when auto-reply is on

Rules (the owner's): real footage of real people and places, never cartoon or obvious-AI visuals; the HSW365 Media logo on
every video and thumbnail; a QR + link to the matching sign-up in every video; each video its own narrator voice; organic
only (no ads); no TikTok. Nothing goes public until the owner approves the item on youtube.html, which writes
irun_settings "yt_approved:<channel>". Uploads also stop if the connected Google login is not the expected channel.

Footage: Mixkit Stock Video Free License (commercial use OK). Streamer clips: Twitch clips, credited to the streamer.
State: content/youtube/<channel>.json (read by youtube.html). Thumbnails: assets/youtube/<channel>/.
Videos: Supabase storage irun-media/youtube/<channel>/ when small enough, else rendered again at upload time.
"""
import datetime as dt
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import db  # noqa: E402
import service_batch as sb  # noqa: E402
from real_reel import UA, download, mixkit_clips  # noqa: E402

CFG = json.load(open(os.path.join(ROOT, "config", "youtube_channels.json")))
BATCH = json.load(open(os.path.join(ROOT, "config", "youtube_batch.json")))
ET = ZoneInfo("America/New_York")
WORK = os.path.join(ROOT, "out", "youtube")
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
MAX_STORE_MB = 48
CATEGORY = {"hsw365media01": "28", "hoodstar365": "22", "easeyourmind": "22"}
CUTOUT = os.path.join(ROOT, "assets", "ads", "people", "elvin-cutout.png")


# ---------------------------------------------------------------- state + log
def now():
    return dt.datetime.now(dt.timezone.utc)


def iso(t=None):
    return (t or now()).isoformat(timespec="seconds")


def state_path(ch):
    return os.path.join(ROOT, "content", "youtube", f"{ch}.json")


def load(ch):
    p = state_path(ch)
    st = json.load(open(p)) if os.path.exists(p) else {}
    st.setdefault("channel", ch)
    for k, v in (("ideas", []), ("items", {}), ("log", []), ("comments", []), ("clips", [])):
        st.setdefault(k, v)
    return st


def save(ch, st):
    st["updated"] = iso()
    st["log"] = st["log"][-300:]
    os.makedirs(os.path.dirname(state_path(ch)), exist_ok=True)
    with open(state_path(ch), "w") as f:
        json.dump(st, f, indent=1)


def log(st, agent, text, status="done"):
    st["log"].append({"at": iso(), "agent": agent, "text": text, "status": status})
    print(f"[yt:{st['channel']}] {agent}: {text} ({status})")


def setting(key):
    if not db.enabled():
        return None
    try:
        rows = db.select("irun_settings", f"key=eq.{key}&select=value")
        return rows[0]["value"] if rows else None
    except Exception as e:  # noqa: BLE001
        print(f"[yt] setting {key}: {e}")
        return None


def put_setting(key, value):
    if db.enabled():
        db.insert("irun_settings", {"key": key, "value": value if isinstance(value, str) else json.dumps(value)},
                  upsert_on="key")


def jparse(v, default):
    try:
        return json.loads(v) if isinstance(v, str) else (v if v is not None else default)
    except Exception:  # noqa: BLE001
        return default


# ---------------------------------------------------------------- Google login
def access_token(ch):
    """Access token for a channel's own login (ytagent:<channel>), or None when not connected."""
    if not db.enabled():
        return None
    row = db.get_token(f"ytagent:{ch}")
    refresh = (row or {}).get("refresh_value")
    if not refresh:
        return None
    cid = os.environ.get("YOUTUBE_CLIENT_ID") or setting("youtube_client_id") or ""
    sec = os.environ.get("YOUTUBE_CLIENT_SECRET") or setting("youtube_client_secret") or ""
    r = requests.post(TOKEN_URL, timeout=30, data={"client_id": str(cid), "client_secret": str(sec),
                                                   "refresh_token": refresh, "grant_type": "refresh_token"}).json()
    if "access_token" not in r:
        print(f"[yt] {ch}: token refresh failed: {r.get('error')} {r.get('error_description', '')}")
        return None
    return r["access_token"]


def yt(tok, path, params=None, method="GET", body=None):
    r = requests.request(method, f"{API}/{path}", params=params or {}, json=body, timeout=60,
                         headers={"Authorization": f"Bearer {tok}"})
    if r.status_code >= 300:
        raise RuntimeError(f"YouTube {path} {r.status_code}: {r.text[:300]}")
    return r.json() if r.text else {}


def right_channel(tok, ch):
    me = yt(tok, "channels", {"part": "id,snippet", "mine": "true"})
    got = [c["id"] for c in me.get("items", [])]
    want = CFG["channels"][ch]["channel_id"]
    return want in got, (me.get("items") or [{}])[0].get("snippet", {}).get("title", "")


# ---------------------------------------------------------------- shared visuals
def logo_png(workdir, h=88):
    p = os.path.join(workdir, f"logo{h}.png")
    if not os.path.exists(p):
        sb.logo_tile(h).save(p)
    return p


def wrap(d, text, f, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


def endcard(cfg, link, label, size, workdir, name="end.png"):
    """Dark card with the logo, the sign-up label, a QR to the link and the short link."""
    Wd, H = size
    c1, c2 = cfg["accent"]
    cv = Image.new("RGBA", size, (6, 7, 12, 255))
    cv.alpha_composite(sb.radial(Wd, H, c1, int(Wd * .2), int(H * .15), int(max(Wd, H) * .7), 120))
    cv.alpha_composite(sb.radial(Wd, H, c2, int(Wd * .85), int(H * .9), int(max(Wd, H) * .6), 110))
    lt = sb.logo_tile(int(H * (0.085 if H > Wd else 0.12)))
    cv.alpha_composite(lt, ((Wd - lt.width) // 2, int(H * (0.08 if H > Wd else 0.07))))
    d = ImageDraw.Draw(cv)
    vertical = H > Wd
    qs = int(min(Wd, H) * (0.62 if vertical else 0.42))
    f = sb.font("black", int(Wd * (0.075 if vertical else 0.042)))
    lines = wrap(d, label.upper(), f, Wd * 0.86)
    y = int(H * (0.30 if vertical else 0.27))
    for ln in lines[:3]:
        sb.text_center(cv, y, ln, f)
        y += int(f.size * 1.15)
    q = sb.qr_img(link, qs)
    qy = y + int(H * 0.03)
    cv.alpha_composite(q, ((Wd - qs) // 2, qy))
    short = re.sub(r"^https?://(www\.)?", "", link).split("?")[0].rstrip("/")
    f2 = sb.fit_font(d, short, "semi", Wd * 0.9, int(Wd * (0.042 if vertical else 0.024)), 18)
    f3 = sb.font("black", int(Wd * (0.05 if vertical else 0.026)))
    sb.text_center(cv, qy + qs + int(H * 0.025), "SCAN TO SIGN UP", f3, fill=(255, 255, 255, 255))
    sb.text_center(cv, qy + qs + int(H * 0.025) + int(f3.size * 1.4), short, f2, fill=(220, 220, 228, 255))
    cv.alpha_composite(sb.grain(Wd, H, seed=5))
    p = os.path.join(workdir, name)
    cv.convert("RGB").save(p, quality=95)
    return p


def caption_png(text, width, workdir, name, size=64):
    """Bottom caption for wide video: white words, '*word*' in the accent yellow, on a soft dark band."""
    f = sb.font("black", size)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    plain = text.replace("*", "")
    lines = wrap(probe, plain, f, width * 0.82)
    hit_words = set(w.strip(".,!?").lower() for w in re.findall(r"\*([^*]+)\*", text) for w in w.split())
    lh = int(size * 1.2)
    im = Image.new("RGBA", (width, lh * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    sp = d.textlength(" ", font=f)
    for i, ln in enumerate(lines):
        x = (width - d.textlength(ln, font=f)) / 2
        for w in ln.split():
            col = sb.YELLOW if w.strip(".,!?").lower() in hit_words else (255, 255, 255, 255)
            d.text((x, 20 + i * lh), w, font=f, fill=col, stroke_width=7, stroke_fill=(0, 0, 0, 255))
            x += d.textlength(w, font=f) + sp
    p = os.path.join(workdir, name)
    im.save(p)
    return p


def hook_bar(text, width, color, workdir, name):
    """Top hook bar used on the GTA channel's Shorts: bold caps in a colored box."""
    f = sb.font("cond", 92)
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    lines = wrap(probe, text.upper(), f, width - 160)[:2]
    lh = 96
    h = lh * len(lines) + 40
    im = Image.new("RGBA", (width, h + 20), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        tw = d.textlength(ln, font=f)
        x0 = (width - tw) / 2 - 26
        d.rounded_rectangle((x0, 14 + i * lh, x0 + tw + 52, 14 + i * lh + lh - 4), 14, fill=color)
        d.text(((width - tw) / 2, 14 + i * lh - 2), ln, font=f, fill=(255, 255, 255, 255),
               stroke_width=4, stroke_fill=(0, 0, 0, 255))
    p = os.path.join(workdir, name)
    im.save(p)
    return p


def frame_at(video, sec, out):
    sb.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{sec:.2f}", "-i", video, "-frames:v", "1", "-q:v", "2", out])
    return out


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


def thumbnail(cfg, bg_path, words, out, face=None, variant="a"):
    """1280x720 thumbnail: a real frame, up to 4 big words, the logo; optional real cutout of the owner."""
    W, H = 1280, 720
    bg = Image.open(bg_path).convert("RGB")
    bg = ImageOps.fit(bg, (W, H), Image.LANCZOS)
    if variant == "b":
        bg = ImageOps.mirror(bg)
    bg = Image.eval(bg, lambda v: int(v * 0.72))
    cv = bg.convert("RGBA")
    a1, a2 = [sb.rgb(c) for c in cfg["accent"]]
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle((0, 0, int(W * .62), H), fill=(0, 0, 0, 120))
    cv.alpha_composite(shade.filter(ImageFilter.GaussianBlur(60)))
    if face and os.path.exists(face):
        fc = Image.open(face).convert("RGBA")
        s = H * 1.02 / fc.height
        fc = fc.resize((int(fc.width * s), int(fc.height * s)), Image.LANCZOS)
        glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        glow.paste((*a1[:3], 200), (W - fc.width + 10, H - fc.height + 10), fc.split()[3])
        cv.alpha_composite(glow.filter(ImageFilter.GaussianBlur(18)))
        cv.alpha_composite(fc, (W - fc.width + 10, H - fc.height + 10))
    d = ImageDraw.Draw(cv)
    lines = words[:2]
    y = 150
    for i, ln in enumerate(lines):
        f = sb.fit_font(d, ln, "cond", 760 if face else 1100, 230, 90)
        fill = (255, 255, 255, 255) if i == 0 else (a1 if variant == "a" else sb.YELLOW)
        d.text((60, y), ln, font=f, fill=fill, stroke_width=10, stroke_fill=(0, 0, 0, 255))
        y += int(f.size * 1.02)
    lt = sb.logo_tile(92)
    cv.alpha_composite(lt, (W - lt.width - 28, 26) if not face else (40, H - lt.height - 30))
    cv.convert("RGB").save(out, quality=92)
    return out


def store(path, ch, name):
    """Public preview link for youtube.html, when the file fits the storage limit."""
    if not db.enabled() or os.path.getsize(path) > MAX_STORE_MB * 1e6:
        return ""
    try:
        return db.upload_public(path, f"youtube/{ch}/{name}")
    except Exception as e:  # noqa: BLE001
        print(f"[yt] store {name}: {e}")
        return ""


def describe(cfg, body, extra_tags=()):
    tags = " ".join(cfg["hashtags"])
    return f"{body.strip()}\n\n{cfg['description_footer']}\n\n{tags}".strip()


# ---------------------------------------------------------------- audio beds
def soft_pad(secs, seed=3):
    """Quiet ambient pad (no beat) for calm Shorts."""
    n = int(secs * sb.SR)
    t = np.arange(n) / sb.SR
    a = np.zeros(n, np.float32)
    chords = [(220.0, 277.18, 329.63), (196.0, 246.94, 293.66), (174.61, 220.0, 261.63), (196.0, 246.94, 329.63)]
    seg = 6.0
    for i in range(int(secs / seg) + 1):
        s, e = int(i * seg * sb.SR), min(n, int((i + 1) * seg * sb.SR + 1.5 * sb.SR))
        if s >= n:
            break
        tt = t[s:e] - t[s]
        env = np.minimum(1, tt / 2.0) * np.minimum(1, np.maximum(0, (seg + 1.5 - tt)) / 2.0)
        for f0 in chords[i % len(chords)]:
            a[s:e] += (0.18 * np.sin(2 * np.pi * f0 / 2 * tt) * env).astype(np.float32)
    rng = np.random.default_rng(seed)
    a += np.convolve(rng.normal(0, .02, n), np.ones(400) / 400, mode="same").astype(np.float32)
    return a / (np.abs(a).max() + 1e-6) * 0.5


def mixkit_sounds(term, n=4):
    html = requests.get(f"https://mixkit.co/free-sound-effects/{term}/", headers=UA, timeout=40).text
    urls = re.findall(r"https://assets\.mixkit\.co/active_storage/sfx/\d+/\d+(?:-preview)?\.mp3", html)
    return list(dict.fromkeys(urls))[:n]


def noise_bed(kind, secs, seed=1):
    """Generated fallback: rain = pink noise with soft drops; ocean = brown noise with slow wave swells."""
    n = int(secs * sb.SR)
    rng = np.random.default_rng(seed)
    w = rng.normal(0, 1, n).astype(np.float32)
    if kind == "ocean":
        b = np.cumsum(w)
        b -= np.convolve(b, np.ones(4000) / 4000, mode="same")
        t = np.arange(n) / sb.SR
        swell = 0.35 + 0.65 * (0.5 + 0.5 * np.sin(2 * np.pi * t / 9.0 + np.sin(2 * np.pi * t / 23.0)))
        a = b * swell
    else:
        f = np.fft.rfft(w)
        f /= np.sqrt(np.arange(1, len(f) + 1))
        a = np.fft.irfft(f, n)
        for _ in range(int(secs * 40)):
            i = rng.integers(0, n - 400)
            a[i:i + 400] += rng.normal(0, 1, 400) * np.exp(-np.arange(400) / 60) * 3 * a.std()
    a = a.astype(np.float32)
    return a / (np.abs(a).max() + 1e-6) * 0.6


def ambient_loop(kind, secs, workdir):
    """A seamless loop of real rain/ocean audio (Mixkit free SFX), generated noise if none can be fetched."""
    out = os.path.join(workdir, f"{kind}_loop.wav")
    got = []
    try:
        for k, u in enumerate(mixkit_sounds("rain" if kind == "rain" else "ocean")):
            p = os.path.join(workdir, f"sfx{k}.mp3")
            if download(u, p) or os.path.getsize(p) > 20_000:
                if duration(p) >= 8:
                    got.append(p)
    except Exception as e:  # noqa: BLE001
        print(f"[yt] sfx: {e}")
    if got:
        best = max(got, key=duration)
        a = sb.pcm(best)
        seg = a
        while len(seg) < secs * sb.SR + sb.SR * 3:
            seg = np.concatenate([seg, a])
        seg = seg[: int((secs + 2) * sb.SR)]
        x = int(2 * sb.SR)
        fade = np.linspace(0, 1, x, dtype=np.float32)
        loop = seg[: int(secs * sb.SR)].copy()
        loop[:x] = loop[:x] * fade + seg[-x:] * (1 - fade)
        print(f"[yt] sound: {best} ({duration(best):.0f}s)")
    else:
        loop = noise_bed(kind, secs)
        print("[yt] sound: generated noise bed")
    sb.write_wav(out, loop / max(1.0, np.abs(loop).max() / 0.8))
    return out


# ---------------------------------------------------------------- footage
def real_clips(terms, n, workdir, tag):
    got, used = [], set()
    for term in terms:
        try:
            for k, u in enumerate(mixkit_clips(term, 8)):
                if u in used or len(got) >= n:
                    continue
                p = os.path.join(workdir, f"{tag}_{len(got)}.mp4")
                if download(u, p):
                    got.append(p)
                    used.add(u)
        except Exception as e:  # noqa: BLE001
            print(f"[yt] footage {term}: {e}")
        if len(got) >= n:
            break
    if not got:
        raise RuntimeError(f"no real footage for {terms}")
    return got


def narrate(lines, voice, workdir, slow=False):
    import narrator
    os.environ["IRUN_NARRATOR"] = "kokoro"
    os.environ["IRUN_NARRATOR_BLEND"] = voice
    vodir = os.path.join(workdir, "vo")
    shutil.rmtree(vodir, ignore_errors=True)
    narrator._kokoro_lines(vodir, lines, speed=0.82 if slow else 0.95)
    return [sb.pcm(os.path.join(vodir, f"vo{i + 1}.wav")) for i in range(len(lines))]


def mux(silent, voice_arr, music_arr, total, out, music_gain=0.2, duck=True):
    voice = np.zeros(int((total + 1) * sb.SR), np.float32)
    voice[:min(len(voice), len(voice_arr))] += voice_arr[:len(voice)]
    music = np.resize(music_arr, len(voice))
    if duck:
        env = np.convolve(np.abs(voice), np.ones(int(.25 * sb.SR)) / int(.25 * sb.SR), mode="same")
        music = music * (1 - 0.7 * np.clip(env / (env.max() + 1e-6) * 4, 0, 1))
    mixa = voice * 0.95 + music * music_gain
    wav = out + ".wav"
    sb.write_wav(wav, mixa / max(1.0, np.abs(mixa).max() / 0.95))
    sb.run(["ffmpeg", "-y", "-v", "error", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-shortest", "-movflags", "+faststart", out])
    os.remove(wav)


def place(voices, durs, lead=0.22):
    total = sum(durs)
    v = np.zeros(int((total + 1) * sb.SR), np.float32)
    t = 0.0
    for a, d in zip(voices, durs):
        s = int((t + lead) * sb.SR)
        v[s:s + len(a)] += a[: max(0, len(v) - s)]
        t += d
    return v, total


def concat(segs, out, workdir):
    lst = os.path.join(workdir, "list.txt")
    with open(lst, "w") as f:
        f.write("".join(f"file '{s}'\n" for s in segs))
    sb.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", out])


def still_seg(img, dur, size, out, fps=30):
    Wd, H = size
    nf = int(dur * fps)
    sb.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.3f}", "-i", img, "-filter_complex",
            f"[0:v]scale={int(Wd * 1.1)}:{int(H * 1.1)},zoompan=z='min(1+0.0006*on,1.05)':x='iw/2-(iw/zoom/2)':"
            f"y='ih/2-(ih/zoom/2)':d={nf}:s={Wd}x{H}:fps={fps}[v]", "-map", "[v]", "-t", f"{dur:.3f}",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", out])
    return out


# ---------------------------------------------------------------- builders
def build_story_short(ch, cfg, it, wd):
    """Vertical Short: real footage per scene, big word captions, the item's own narrator, logo, QR end card."""
    scenes = it["scenes"]
    clips = [real_clips(sc["search"], 1, wd, f"sc{i}")[0] for i, sc in enumerate(scenes)]
    link = it.get("link") or cfg["link"]
    label = it.get("link_label") or cfg["link_label"]
    lines = [sc["vo"] for sc in scenes] + [f"{label}. Scan the code."]
    vos = narrate(lines, it.get("voice") or cfg["voice"], wd, it.get("slow"))
    durs = [max(3.4, len(v) / sb.SR + (1.2 if it.get("slow") else 0.6)) for v in vos[:-1]]
    end_d = max(5.0, len(vos[-1]) / sb.SR + 1.6)
    need = cfg.get("min_short_seconds", 30) - end_d
    if sum(durs) < need:
        durs = [d * need / sum(durs) for d in durs]
    durs.append(end_d)
    lg = logo_png(wd, 88)
    segs = []
    for i, (clip, sc) in enumerate(zip(clips, scenes)):
        d = durs[i]
        caps = []
        for j, fr in enumerate(sb.caption_frames(sc["cap"])):
            cp = os.path.join(wd, f"cap{i}_{j}.png")
            fr.save(cp)
            caps.append(cp)
        reveal = min(1.1, d * 0.45)
        flt = [f"[0:v]scale=-2:1920:flags=lanczos,crop=1080:1920,setsar=1,fps=30,eq=contrast=1.04:saturation=1.05[bg]"]
        last = "bg"
        for j, cp in enumerate(caps):
            t0 = 0.15 + reveal * j / len(caps)
            t1 = 0.15 + reveal * (j + 1) / len(caps) if j < len(caps) - 1 else d + 1
            flt.append(f"[{last}][{j + 2}:v]overlay=(W-w)/2:H*0.62:enable='between(t,{t0:.3f},{t1:.3f})'[c{j}]")
            last = f"c{j}"
        flt.append(f"[{last}][1:v]overlay=46:150[v]")
        seg = os.path.join(wd, f"seg{i}.mp4")
        cmd = ["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", clip, "-i", lg]
        for cp in caps:
            cmd += ["-i", cp]
        cmd += ["-filter_complex", ";".join(flt), "-map", "[v]", "-t", f"{d:.3f}", "-r", "30", "-an",
                "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p", seg]
        sb.run(cmd)
        segs.append(seg)
    segs.append(still_seg(endcard(cfg, link, label, (1080, 1920), wd), durs[-1], (1080, 1920), os.path.join(wd, "seg_end.mp4")))
    silent = os.path.join(wd, "silent.mp4")
    concat(segs, silent, wd)
    voice, total = place(vos, durs)
    kind = it.get("music") or cfg.get("music", "bed")
    music = (np.zeros(int((total + 1) * sb.SR), np.float32) if kind == "none" else
             soft_pad(total + 1) if kind == "soft" else sb.bed(total + 1, seed=len(it["id"])))
    out = os.path.join(wd, f"{it['id']}.mp4")
    mux(silent, voice, music, total, out, music_gain=0.16 if kind == "soft" else 0.18, duck=kind != "none")
    thumb = os.path.join(ROOT, "assets", "youtube", ch, f"{it['id']}.jpg")
    frame_at(clips[0], 1.0, os.path.join(wd, "f.jpg"))
    Image.open(os.path.join(wd, "f.jpg")).save(thumb, quality=88)
    body = " ".join(sc["vo"] for sc in scenes) + f"\n\n{label}: {link}"
    return {"video": out, "seconds": round(total, 1), "thumb": thumb, "title": it["title"],
            "description": describe(cfg, body), "footage": "Mixkit free license", "short": True}


def build_explainer(ch, cfg, it, wd):
    """Wide AI-made explainer: real footage per scene, AI narrator, word captions, chapter label, logo, QR end card."""
    Wd, H = 1280, 720
    scenes, chapters = [], []
    for sec in it["sections"]:
        chapters.append(sec["chapter"])
        for sc in sec["scenes"]:
            scenes.append(dict(sc, chapter=sec["chapter"]))
    clips = [real_clips(sc["search"], 1, wd, f"x{i}")[0] for i, sc in enumerate(scenes)]
    link, label = it.get("link") or cfg["link"], it.get("link_label") or cfg["link_label"]
    lines = [sc["vo"] for sc in scenes] + [f"{label}. Scan the code on screen, and subscribe."]
    vos = narrate(lines, it.get("voice") or cfg["voice"], wd)
    durs = [len(v) / sb.SR + 0.7 for v in vos[:-1]] + [max(7.0, len(vos[-1]) / sb.SR + 2.5)]
    lg = logo_png(wd, 64)
    f_ch = sb.font("bold", 26)
    segs, marks, t = [], [], 0.0
    for i, (clip, sc) in enumerate(zip(clips, scenes)):
        if not marks or marks[-1][1] != sc["chapter"]:
            marks.append((t, sc["chapter"]))
        cap = caption_png(sc["cap"], Wd, wd, f"cap{i}.png", 58)
        tag = Image.new("RGBA", (Wd, 60), (0, 0, 0, 0))
        dd = ImageDraw.Draw(tag)
        tw = dd.textlength(sc["chapter"].upper(), font=f_ch)
        dd.rounded_rectangle((Wd - tw - 64, 14, Wd - 24, 54), 10, fill=(0, 0, 0, 150))
        dd.text((Wd - tw - 44, 20), sc["chapter"].upper(), font=f_ch, fill=(255, 255, 255, 235))
        tp = os.path.join(wd, f"tag{i}.png")
        tag.save(tp)
        seg = os.path.join(wd, f"seg{i}.mp4")
        d = durs[i]
        sb.run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", clip, "-i", lg, "-i", cap, "-i", tp,
                "-filter_complex",
                f"[0:v]scale={Wd}:{H}:force_original_aspect_ratio=increase,crop={Wd}:{H},setsar=1,fps=30,"
                f"eq=contrast=1.04:saturation=1.04[bg];[bg][1:v]overlay=24:20[a];"
                f"[a][2:v]overlay=(W-w)/2:H-h-36:enable='gte(t,0.2)'[b];[b][3:v]overlay=0:0[v]",
                "-map", "[v]", "-t", f"{d:.3f}", "-r", "30", "-an", "-c:v", "libx264", "-preset", "medium",
                "-crf", "24", "-pix_fmt", "yuv420p", seg])
        segs.append(seg)
        t += d
    segs.append(still_seg(endcard(cfg, link, label, (Wd, H), wd), durs[-1], (Wd, H), os.path.join(wd, "seg_end.mp4")))
    silent = os.path.join(wd, "silent.mp4")
    concat(segs, silent, wd)
    voice, total = place(vos, durs)
    out = os.path.join(wd, f"{it['id']}.mp4")
    kind = it.get("music") or cfg.get("music", "bed")
    music = np.zeros(int((total + 1) * sb.SR), np.float32) if kind == "none" else sb.bed(total + 1, seed=7, bpm=84)
    mux(silent, voice, music, total, out, music_gain=0.1, duck=kind != "none")
    bgs = real_clips(it.get("thumb_bg", ["office"]), 1, wd, "tbg")
    frame_at(bgs[0], 2.0, os.path.join(wd, "tbg.jpg"))
    tdir = os.path.join(ROOT, "assets", "youtube", ch)
    face = CUTOUT if it.get("face") else None
    ta = thumbnail(cfg, os.path.join(wd, "tbg.jpg"), it["thumb"], os.path.join(tdir, f"{it['id']}.jpg"), face=face)
    tb = thumbnail(cfg, os.path.join(wd, "tbg.jpg"), it["thumb"], os.path.join(tdir, f"{it['id']}-b.jpg"), face=face, variant="b")
    chap = "\n".join(f"{int(s // 60)}:{int(s % 60):02d} {name}" for s, name in marks)
    body = f"{it['title']}.\n\n{label}: {link}\n\nChapters\n{chap}"
    return {"video": out, "seconds": round(total, 1), "thumb": ta, "thumb_b": tb, "title": it["title"],
            "description": describe(cfg, body), "footage": "Mixkit free license", "short": False}


def build_ambient(ch, cfg, it, wd, full=False):
    """Real nature footage + real rain/ocean sound. Preview (45 s) at make time, the full hour at upload time."""
    Wd, H = 1280, 720
    clips = real_clips(it["footage"], 3, wd, "amb")
    parts = []
    for i, c in enumerate(clips):
        p = os.path.join(wd, f"amb_n{i}.mp4")
        sb.run(["ffmpeg", "-y", "-v", "error", "-stream_loop", "-1", "-i", c, "-t", "20", "-vf",
                f"scale={Wd}:{H}:force_original_aspect_ratio=increase,crop={Wd}:{H},setsar=1,fps=24,"
                "eq=saturation=0.95:brightness=-0.03", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "26",
                "-pix_fmt", "yuv420p", p])
        parts.append(p)
    while len(parts) < 3:
        parts.append(parts[0])
    base_v = os.path.join(wd, "base_v.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-i", parts[0], "-i", parts[1], "-i", parts[2], "-filter_complex",
            "[0][1]xfade=transition=fade:duration=3:offset=17[a];[a][2]xfade=transition=fade:duration=3:offset=34[v]",
            "-map", "[v]", "-c:v", "libx264", "-preset", "medium", "-crf", "26", "-pix_fmt", "yuv420p", "-r", "24", base_v])
    seg_len = duration(base_v)
    snd = ambient_loop(it["sound"], seg_len, wd)
    lg = logo_png(wd, 54)
    base = os.path.join(wd, "base.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-i", base_v, "-i", snd, "-i", lg, "-filter_complex",
            "[0:v][2:v]overlay=W-w-22:H-h-20:format=auto,format=yuv420p[v]", "-map", "[v]", "-map", "1:a",
            "-c:v", "libx264", "-preset", "medium", "-crf", "26", "-r", "24", "-c:a", "aac", "-b:a", "128k",
            "-ar", "44100", "-shortest", base])
    card = endcard(cfg, cfg["link"], cfg["link_label"], (Wd, H), wd)
    def carded(seconds, name):
        p = os.path.join(wd, name)
        sb.run(["ffmpeg", "-y", "-v", "error", "-i", base, "-loop", "1", "-i", card, "-filter_complex",
                f"[1:v]scale={int(Wd * .34)}:-1,format=rgba,colorchannelmixer=aa=0.92[c];"
                f"[0:v][c]overlay=W-w-30:30:enable='lte(t,{seconds})',format=yuv420p[v]",
                "-map", "[v]", "-map", "0:a", "-t", f"{seg_len:.3f}", "-c:v", "libx264", "-preset", "medium",
                "-crf", "26", "-r", "24", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", p])
        return p
    intro = carded(12, "intro.mp4")
    tdir = os.path.join(ROOT, "assets", "youtube", ch)
    frame_at(parts[0], 6.0, os.path.join(wd, "tbg.jpg"))
    thumb = thumbnail(cfg, os.path.join(wd, "tbg.jpg"), it["thumb"], os.path.join(tdir, f"{it['id']}.jpg"))
    minutes = it.get("minutes", 60)
    body = (f"{it['title']}. Real footage, real sound, no talking and no ads in the video. Put it on, dim the screen "
            f"and let your mind slow down.\n\n{cfg['link_label']}: {cfg['link']}")
    info = {"thumb": thumb, "title": it["title"], "description": describe(cfg, body), "footage": "Mixkit free license",
            "short": False, "seconds": minutes * 60, "render_at_upload": True}
    if not full:
        prev = os.path.join(wd, f"{it['id']}-preview.mp4")
        sb.run(["ffmpeg", "-y", "-v", "error", "-i", intro, "-t", "45", "-c", "copy", prev])
        info["video"] = prev
        info["preview"] = True
        return info
    reps = max(1, int(minutes * 60 / seg_len) - 1)
    outro = carded(seg_len, "outro.mp4")
    lst = [intro] + [base] * reps + [outro]
    out = os.path.join(wd, f"{it['id']}.mp4")
    concat(lst, out, wd)
    info["video"] = out
    return info


# ---------------------------------------------------------------- GTA clips (Twitch, credited)
GQL = "https://gql.twitch.tv/gql"
GQL_ID = "kimne78kx3ncx6brgo4mv6wki5h1ko"


def gql(query):
    r = requests.post(GQL, json={"query": query}, headers={"Client-ID": GQL_ID, "User-Agent": UA["User-Agent"]}, timeout=30)
    j = r.json()
    if isinstance(j, dict) and j.get("errors"):
        raise RuntimeError(str(j["errors"])[:200])
    return j


def twitch_clips(cfg):
    """Top GTA 6 Twitch clips this week: the game's top clips plus each listed streamer's."""
    node = "edges{node{slug title viewCount durationSeconds createdAt game{name} broadcaster{login displayName}}}"
    found = {}
    def add(edges):
        for e in edges or []:
            n = e["node"]
            if not n or not n.get("slug"):
                continue
            g = ((n.get("game") or {}).get("name") or "")
            if "grand theft auto vi" not in g.lower() and "gta" not in n.get("title", "").lower():
                continue
            found[n["slug"]] = {"slug": n["slug"], "title": n["title"].strip(), "views": n.get("viewCount", 0),
                                "seconds": n.get("durationSeconds", 0), "at": n.get("createdAt", ""),
                                "login": n["broadcaster"]["login"], "name": n["broadcaster"]["displayName"]}
    for period in ("LAST_WEEK", "LAST_MONTH"):
        try:
            j = gql('query{game(name:"%s"){clips(first:60,criteria:{period:%s,sort:VIEWS_DESC}){%s}}}' % (cfg["game"], period, node))
            add(((j.get("data") or {}).get("game") or {}).get("clips", {}).get("edges"))
        except Exception as e:  # noqa: BLE001
            print(f"[yt] twitch game clips {period}: {e}")
        if len(found) >= 30:
            break
    for login in cfg.get("streamers", []):
        try:
            j = gql('query{user(login:"%s"){clips(first:20,criteria:{period:LAST_WEEK,sort:VIEWS_DESC}){%s}}}' % (login, node))
            add((((j.get("data") or {}).get("user") or {}).get("clips") or {}).get("edges"))
        except Exception as e:  # noqa: BLE001
            print(f"[yt] twitch {login}: {e}")
    clips = sorted(found.values(), key=lambda c: -c["views"])
    print(f"[yt] twitch: {len(clips)} GTA 6 clips")
    return clips


def fetch_clip(slug, wd):
    out = os.path.join(wd, f"tw_{slug}.mp4")
    if os.path.exists(out) and os.path.getsize(out) > 100_000:
        return out
    subprocess.run(["yt-dlp", "-q", "--no-warnings", "-f", "best[ext=mp4]/best", "-o", out,
                    f"https://clips.twitch.tv/{slug}"], check=True, timeout=300)
    return out


def clean_title(t):
    t = re.sub(r"[@#]\S+", "", t)
    t = re.sub(r"[^\w\s'!?.,&-]", "", t)
    return re.sub(r"\s+", " ", t).strip(" -")


def clip_words(c):
    """Short hook for the top bar: from the clip's own title."""
    t = clean_title(c["title"]) or "GTA 6"
    words = t.split()
    return " ".join(words[:5]) if len(words) > 5 else t


def gta_title(c):
    t = clean_title(c["title"])
    base = f"{c['name']} GTA 6: {t}" if t and "gta" not in t.lower() else f"{c['name']} {t}"
    return base[:95]


def build_clip_short(ch, cfg, it, wd, clips):
    """Vertical GTA 6 Short from real streamer clips (credited), at least min_short_seconds long."""
    pick = it.get("pick", 0)
    pool = [c for c in clips if not c.get("used_by") or c.get("used_by") == it["id"]]
    if pick >= len(pool):
        raise RuntimeError("not enough GTA 6 clips found this week")
    main = pool[pick]
    chain, total = [main], main["seconds"]
    others = [c for c in pool if c is not main and c["login"] == main["login"]] + [c for c in pool if c is not main and c["login"] != main["login"]]
    for c in others:
        if total >= cfg.get("min_short_seconds", 60):
            break
        if c.get("used_by"):
            continue
        chain.append(c)
        total += c["seconds"]
    files = [fetch_clip(c["slug"], wd) for c in chain]
    lg = logo_png(wd, 84)
    pink = sb.rgb(cfg["accent"][0])
    segs = []
    for i, (c, fpath) in enumerate(zip(chain, files)):
        bar = hook_bar(clip_words(c), 1080, pink, wd, f"bar{i}.png")
        credit = Image.new("RGBA", (1080, 70), (0, 0, 0, 0))
        dd = ImageDraw.Draw(credit)
        fcr = sb.font("bold", 40)
        txt = f"CLIP: twitch.tv/{c['login']}"
        dd.text(((1080 - dd.textlength(txt, font=fcr)) / 2, 10), txt, font=fcr, fill=(255, 255, 255, 235),
                stroke_width=4, stroke_fill=(0, 0, 0, 255))
        cp = os.path.join(wd, f"credit{i}.png")
        credit.save(cp)
        seg = os.path.join(wd, f"cseg{i}.mp4")
        sb.run(["ffmpeg", "-y", "-v", "error", "-i", fpath, "-i", lg, "-i", bar, "-i", cp, "-filter_complex",
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,boxblur=24:2,eq=brightness=-0.18[bg];"
                "[0:v]scale=1080:-2[fg];[bg][fg]overlay=0:(H-h)/2[a];[a][2:v]overlay=0:H*0.16[b];"
                "[b][3:v]overlay=0:H*0.70[c];[c][1:v]overlay=40:60,fps=30,format=yuv420p[v]",
                "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-c:a", "aac",
                "-b:a", "160k", "-ar", "44100", "-ac", "2", seg])
        segs.append(seg)
    end = endcard(cfg, cfg["link"], cfg["link_label"], (1080, 1920), wd)
    end_v = os.path.join(wd, "cend.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", "4", "-i", end, "-f", "lavfi", "-t", "4", "-i",
            "anullsrc=r=44100:cl=stereo", "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
            "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-shortest", end_v])
    segs.append(end_v)
    out = os.path.join(wd, f"{it['id']}.mp4")
    lst = os.path.join(wd, "clist.txt")
    with open(lst, "w") as f:
        f.write("".join(f"file '{s}'\n" for s in segs))
    sb.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264", "-preset",
            "medium", "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out])
    for c in chain:
        c["used_by"] = it["id"]
    thumb = os.path.join(ROOT, "assets", "youtube", ch, f"{it['id']}.jpg")
    frame_at(out, min(3.0, duration(out) / 3), thumb)
    names = ", ".join(dict.fromkeys(f"{c['name']} (twitch.tv/{c['login']})" for c in chain))
    body = f"{gta_title(main)}\n\nClips from {names}. All credit to them, go follow."
    return {"video": out, "seconds": round(duration(out), 1), "thumb": thumb, "title": gta_title(main)[:90] + " #Shorts",
            "description": describe(cfg, body), "source": [f"https://clips.twitch.tv/{c['slug']}" for c in chain],
            "short": True}


def build_compilation(ch, cfg, it, wd, clips, full=False):
    """Wide countdown of the week's top GTA 6 streamer clips (credited). Thumbnail now, the video at upload time."""
    Wd, H = 1280, 720
    chosen = [c for c in clips if not c.get("used_by") or c.get("used_by") == it["id"]][: it.get("count", 10)]
    if len(chosen) < 5:
        raise RuntimeError("not enough GTA 6 clips found this week")
    top = fetch_clip(chosen[0]["slug"], wd)
    tdir = os.path.join(ROOT, "assets", "youtube", ch)
    frame_at(top, min(4.0, duration(top) / 2), os.path.join(wd, "tbg.jpg"))
    thumb = thumbnail(cfg, os.path.join(wd, "tbg.jpg"), it["thumb"], os.path.join(tdir, f"{it['id']}.jpg"))
    lines, t = [], 4.0
    for k, c in enumerate(reversed(chosen)):
        lines.append(f"{int(t // 60)}:{int(t % 60):02d} #{len(chosen) - k} {c['name']}: {clean_title(c['title'])}")
        t += c["seconds"] + 2.5
    body = (f"The {len(chosen)} funniest GTA 6 streamer moments this week, counted down.\n\n" + "\n".join(lines) +
            "\n\nAll clips credited to the streamers shown: " + ", ".join(dict.fromkeys(f"twitch.tv/{c['login']}" for c in chosen)))
    info = {"thumb": thumb, "title": it["title"], "description": describe(cfg, body), "short": False,
            "source": [f"https://clips.twitch.tv/{c['slug']}" for c in chosen], "render_at_upload": True,
            "seconds": round(sum(c["seconds"] for c in chosen) + 2.5 * len(chosen) + 12)}
    for c in chosen:
        c["used_by"] = it["id"]
    if not full:
        return info
    lg = logo_png(wd, 60)
    segs = []
    for k, c in enumerate(reversed(chosen)):
        n = len(chosen) - k
        fpath = fetch_clip(c["slug"], wd)
        num = Image.new("RGBA", (Wd, H), (0, 0, 0, 0))
        dd = ImageDraw.Draw(num)
        fn = sb.font("cond", 150)
        dd.text((60, 40), f"#{n}", font=fn, fill=sb.rgb(cfg["accent"][0]), stroke_width=8, stroke_fill=(0, 0, 0, 255))
        fc = sb.font("bold", 38)
        dd.text((64, H - 90), f"{c['name']}  ·  twitch.tv/{c['login']}", font=fc, fill=(255, 255, 255, 240),
                stroke_width=4, stroke_fill=(0, 0, 0, 255))
        np_ = os.path.join(wd, f"num{k}.png")
        num.save(np_)
        seg = os.path.join(wd, f"lseg{k}.mp4")
        sb.run(["ffmpeg", "-y", "-v", "error", "-i", fpath, "-i", np_, "-i", lg, "-filter_complex",
                f"[0:v]scale={Wd}:{H}:force_original_aspect_ratio=decrease,pad={Wd}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1[a];"
                f"[a][1:v]overlay=0:0:enable='lte(t,3)'[b];[b][2:v]overlay=W-w-24:20,fps=30,format=yuv420p[v]",
                "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac",
                "-b:a", "160k", "-ar", "44100", "-ac", "2", seg])
        segs.append(seg)
    end = endcard(cfg, cfg["link"], cfg["link_label"], (Wd, H), wd)
    end_v = os.path.join(wd, "lend.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", "8", "-i", end, "-f", "lavfi", "-t", "8", "-i",
            "anullsrc=r=44100:cl=stereo", "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium",
            "-crf", "23", "-c:a", "aac", "-b:a", "160k", "-shortest", end_v])
    segs.append(end_v)
    out = os.path.join(wd, f"{it['id']}.mp4")
    lst = os.path.join(wd, "llist.txt")
    with open(lst, "w") as f:
        f.write("".join(f"file '{s}'\n" for s in segs))
    sb.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264", "-preset",
            "medium", "-crf", "23", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out])
    info["video"] = out
    return info


# ---------------------------------------------------------------- commands
def make(ch, only=()):
    cfg = CFG["channels"][ch]
    st = load(ch)
    os.makedirs(os.path.join(ROOT, "assets", "youtube", ch), exist_ok=True)
    items = [i for i in BATCH.get(ch, []) if not only or i["id"] in only]
    clips = None
    if any(i["kind"] in ("clip_short", "compilation") for i in items):
        clips = twitch_clips(cfg)
        log(st, "clip-finder", f"found {len(clips)} GTA 6 streamer clips from this week on Twitch",
            "done" if clips else "failed")
        st["clips"] = clips[:80]
    for it in items:
        wd = os.path.join(WORK, ch, it["id"])
        shutil.rmtree(wd, ignore_errors=True)
        os.makedirs(wd, exist_ok=True)
        old = st["items"].get(it["id"], {})
        if old.get("uploaded"):
            print(f"[yt] {it['id']} already uploaded, skipped")
            continue
        try:
            k = it["kind"]
            if k == "story_short":
                info = build_story_short(ch, cfg, it, wd)
                agents = ["broll-finder", "script-writer", "caption-maker", "qr-endcard"]
            elif k == "explainer_long":
                info = build_explainer(ch, cfg, it, wd)
                agents = ["script-writer", "broll-finder", "chapter-marker", "thumbnail-maker", "ab-tester"]
            elif k == "ambient_long":
                info = build_ambient(ch, cfg, it, wd)
                agents = ["broll-finder", "sound-leveler", "thumbnail-maker", "qr-endcard"]
            elif k == "clip_short":
                info = build_clip_short(ch, cfg, it, wd, clips or [])
                agents = ["clip-cutter", "vertical-reframer", "shorts-captioner", "qr-endcard"]
            elif k == "compilation":
                info = build_compilation(ch, cfg, it, wd, clips or [])
                agents = ["clip-finder", "thumbnail-maker", "chapter-marker"]
            else:
                continue
            if info.get("video"):
                info["video_url"] = store(info["video"], ch, os.path.basename(info["video"]))
                info["mb"] = round(os.path.getsize(info["video"]) / 1e6, 1)
                if not info["video_url"] and not info.get("render_at_upload"):
                    info["render_at_upload"] = True
            for key in ("thumb", "thumb_b"):
                if info.get(key):
                    info[key] = os.path.relpath(info[key], ROOT)
            info.pop("video", None)
            item = {**old, **info, "id": it["id"], "kind": k, "status": "waiting_for_you", "made": iso()}
            st["items"][it["id"]] = item
            for a in agents:
                log(st, a, f"{it['id']}: {info['title']}")
            log(st, "upload-scheduler", f"{it['id']} is waiting for your yes", "waiting for you")
        except Exception as e:  # noqa: BLE001
            log(st, "rough-cutter", f"{it['id']} failed: {str(e)[:180]}", "failed")
        st["clips"] = (clips or st["clips"])[:80]
        save(ch, st)
    save(ch, st)


def plan(ch):
    """Ideas team. With the channel connected it reads YouTube itself; before that it works from the research seeds."""
    cfg = CFG["channels"][ch]
    st = load(ch)
    tok = access_token(ch)
    ideas = []
    if tok:
        since = (now() - dt.timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%SZ")
        vids = {}
        for q in cfg["search"][:3]:
            try:
                s = yt(tok, "search", {"part": "snippet", "q": q, "type": "video", "order": "viewCount",
                                       "publishedAfter": since, "maxResults": 25, "relevanceLanguage": "en"})
                for x in s.get("items", []):
                    vids[x["id"]["videoId"]] = x["snippet"]
            except Exception as e:  # noqa: BLE001
                log(st, "outlier-finder", f"search '{q}' failed: {str(e)[:120]}", "failed")
        if vids:
            stats = {}
            ids = list(vids)
            for i in range(0, len(ids), 50):
                r = yt(tok, "videos", {"part": "statistics", "id": ",".join(ids[i:i + 50])})
                for v in r.get("items", []):
                    stats[v["id"]] = int(v["statistics"].get("viewCount", 0))
            chans = list({s["channelId"] for s in vids.values()})
            subs = {}
            for i in range(0, len(chans), 50):
                r = yt(tok, "channels", {"part": "statistics", "id": ",".join(chans[i:i + 50])})
                for c in r.get("items", []):
                    subs[c["id"]] = int(c["statistics"].get("subscriberCount", 0) or 0)
            for vid, sn in vids.items():
                v = stats.get(vid, 0)
                sc = subs.get(sn["channelId"], 0)
                ideas.append({"title": sn["title"], "channel": sn["channelTitle"], "views": v, "subs": sc,
                              "score": round(v / max(sc, 1000), 1), "url": f"https://www.youtube.com/watch?v={vid}"})
            ideas.sort(key=lambda x: -x["score"])
            ideas = ideas[:20]
            log(st, "outlier-finder", f"{len(ideas)} outliers in the niche, best {ideas[0]['score']}x its channel size" if ideas else "no outliers found")
            words = {}
            for i in ideas:
                for w in re.findall(r"[a-zA-Z0-9']{4,}", i["title"].lower()):
                    words[w] = words.get(w, 0) + 1
            st["trends"] = sorted(words, key=lambda w: -words[w])[:12]
            log(st, "trend-finder", "rising words: " + ", ".join(st["trends"][:6]))
        try:
            ct = yt(tok, "commentThreads", {"part": "snippet", "allThreadsRelatedToChannelId": cfg["channel_id"],
                                            "maxResults": 50, "order": "time"})
            qs = [c["snippet"]["topLevelComment"]["snippet"]["textOriginal"] for c in ct.get("items", [])]
            qs = [q for q in qs if "?" in q][:10]
            st["questions"] = qs
            log(st, "comment-miner", f"{len(qs)} viewer questions turned into ideas")
        except Exception as e:  # noqa: BLE001
            log(st, "comment-miner", f"comments unavailable: {str(e)[:120]}", "failed")
    else:
        log(st, "outlier-finder", "channel not connected yet: using this week's research", "waiting for you")
    seeds = [{"title": s, "score": None, "source": "research"} for s in cfg.get("seed_ideas", [])]
    st["ideas"] = ideas + seeds
    log(st, "idea-scorer", f"ranked {len(st['ideas'])} ideas")
    log(st, "idea-logger", "idea bank saved")
    save(ch, st)


def slot_due(cfg, last_iso):
    """True when a posting slot (ET) has passed since the last upload."""
    t = now().astimezone(ET)
    last = dt.datetime.fromisoformat(last_iso).astimezone(ET) if last_iso else t - dt.timedelta(days=2)
    for day in (t.date() - dt.timedelta(days=1), t.date()):
        for s in cfg["slots_et"]:
            hh, mm = map(int, s.split(":"))
            at = dt.datetime(day.year, day.month, day.day, hh, mm, tzinfo=ET)
            # Any slot that passed since the last upload counts, so a late scheduled run still posts.
            if last < at <= t:
                return True
    return False


def publish(tok, path, meta):
    size = os.path.getsize(path)
    init = requests.post("https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
                         headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                                  "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
                         json=meta, timeout=60)
    if init.status_code != 200 or "Location" not in init.headers:
        raise RuntimeError(f"upload start {init.status_code}: {init.text[:300]}")
    with open(path, "rb") as f:
        up = requests.put(init.headers["Location"], data=f, timeout=3600,
                          headers={"Content-Type": "video/mp4", "Content-Length": str(size)})
    if up.status_code not in (200, 201):
        raise RuntimeError(f"upload {up.status_code}: {up.text[:300]}")
    return up.json()


def fetch_video(it, ch, wd, cfg, st):
    """The file to upload: the stored render, or a fresh full render for long videos."""
    k = it["kind"]
    spec = next(i for i in BATCH[ch] if i["id"] == it["id"])
    if it.get("render_at_upload"):
        if k == "ambient_long":
            return build_ambient(ch, cfg, spec, wd, full=True)["video"]
        if k == "compilation":
            clips = [c for c in st.get("clips", []) if c.get("used_by") == it["id"]]
            for c in clips:
                c["used_by"] = None
            return build_compilation(ch, cfg, spec, wd, clips, full=True)["video"]
        builder = {"story_short": build_story_short, "explainer_long": build_explainer}[k]
        return builder(ch, cfg, spec, wd)["video"]
    p = os.path.join(wd, f"{it['id']}.mp4")
    r = requests.get(it["video_url"], timeout=600, stream=True)
    r.raise_for_status()
    with open(p, "wb") as f:
        for b in r.iter_content(1 << 16):
            f.write(b)
    return p


def upload(ch):
    cfg = CFG["channels"][ch]
    st = load(ch)
    approved = jparse(setting(f"yt_approved:{ch}"), [])
    waiting = [st["items"][i] for i in approved if i in st["items"] and not st["items"][i].get("uploaded")]
    if not waiting:
        return
    tok = access_token(ch)
    if not tok:
        if st.get("last_note") != "not_connected":
            log(st, "upload-scheduler", "approved videos are ready, but the channel isn't connected in iRun yet", "waiting for you")
            st["last_note"] = "not_connected"
            save(ch, st)
        return
    ok, title = right_channel(tok, ch)
    if not ok:
        log(st, "upload-scheduler", f"the connected Google login is the channel \"{title}\", not {cfg['handle']}: nothing uploaded", "failed")
        save(ch, st)
        return
    if not slot_due(cfg, st.get("last_upload")) and os.environ.get("YT_FORCE") != "1":
        return
    it = waiting[0]
    wd = os.path.join(WORK, ch, it["id"] + "-up")
    shutil.rmtree(wd, ignore_errors=True)
    os.makedirs(wd, exist_ok=True)
    try:
        path = fetch_video(it, ch, wd, cfg, st)
        meta = {"snippet": {"title": it["title"][:100], "description": it["description"][:4900],
                            "tags": [h.lstrip("#") for h in cfg["hashtags"]][:15], "categoryId": CATEGORY.get(ch, "22"),
                            "defaultLanguage": "en"},
                "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}}
        body = publish(tok, path, meta)
        vid = body["id"]
        url = f"https://www.youtube.com/shorts/{vid}" if it.get("short") else f"https://www.youtube.com/watch?v={vid}"
        if not it.get("short") and it.get("thumb"):
            try:
                with open(os.path.join(ROOT, it["thumb"]), "rb") as f:
                    r = requests.post(f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={vid}",
                                      headers={"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg"}, data=f, timeout=120)
                if r.status_code >= 300:
                    log(st, "thumbnail-maker", f"custom thumbnail not accepted ({r.status_code}); YouTube needs the channel phone-verified", "failed")
            except Exception as e:  # noqa: BLE001
                log(st, "thumbnail-maker", f"thumbnail upload failed: {e}", "failed")
        it.update({"uploaded": iso(), "url": url, "video_id": vid, "status": "live",
                   "privacy": body.get("status", {}).get("privacyStatus")})
        st["last_upload"] = iso()
        st.pop("last_note", None)
        log(st, "upload-scheduler", f"uploaded {it['id']}: {it['title']} -> {url}")
        log(st, "description-writer", f"SEO description and links set on {it['id']}")
    except Exception as e:  # noqa: BLE001
        log(st, "upload-scheduler", f"{it['id']} upload failed: {str(e)[:200]}", "failed")
    save(ch, st)


def comments(ch):
    cfg = CFG["channels"][ch]
    st = load(ch)
    tok = access_token(ch)
    if not tok:
        return
    try:
        ok, _ = right_channel(tok, ch)
        if not ok:
            return
        ct = yt(tok, "commentThreads", {"part": "snippet", "allThreadsRelatedToChannelId": cfg["channel_id"],
                                        "maxResults": 50, "order": "time"})
    except Exception as e:  # noqa: BLE001
        log(st, "comment-replier", f"couldn't read comments: {str(e)[:150]}", "failed")
        save(ch, st)
        return
    have = {c["id"] for c in st["comments"]}
    new = 0
    for th in ct.get("items", []):
        sn = th["snippet"]
        top = sn["topLevelComment"]["snippet"]
        if th["id"] in have or sn.get("totalReplyCount", 0) or top.get("authorChannelId", {}).get("value") == cfg["channel_id"]:
            continue
        reply = draft_reply(cfg, top["textOriginal"])
        st["comments"].append({"id": th["id"], "parent": sn["topLevelComment"]["id"], "author": top.get("authorDisplayName", ""),
                               "text": top["textOriginal"][:500], "reply": reply, "posted": False, "at": top.get("publishedAt")})
        new += 1
    if new:
        log(st, "comment-replier", f"drafted {new} replies")
    auto = str(setting(f"yt_autoreply:{ch}") or "") == "true"
    if auto:
        sent = 0
        for c in st["comments"]:
            if c["posted"] or not c["reply"] or sent >= 10:
                continue
            try:
                yt(tok, "comments", {"part": "snippet"}, "POST", {"snippet": {"parentId": c["parent"], "textOriginal": c["reply"]}})
                c["posted"] = iso()
                sent += 1
            except Exception as e:  # noqa: BLE001
                log(st, "comment-replier", f"reply failed: {str(e)[:120]}", "failed")
                break
        if sent:
            log(st, "comment-replier", f"posted {sent} replies (auto-reply is on)")
    st["comments"] = st["comments"][-200:]
    save(ch, st)


def draft_reply(cfg, text):
    try:
        import llm
        j = llm.ask_json("You reply to YouTube comments for a channel. Warm, short (under 25 words), no hashtags, no links, "
                         "never promise money or results. Return JSON {\"reply\": \"...\"}. Return reply \"\" for spam or hate.",
                         f"Channel: {cfg['lane']}\nComment: {text}", max_tokens=300, job="reply")
        return str(j.get("reply", "")).strip()[:300]
    except Exception as e:  # noqa: BLE001
        print(f"[yt] reply draft: {e}")
        return "Appreciate you watching! More coming every day."


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd, args = sys.argv[1], sys.argv[2:]
    chans = [a for a in args if a in CFG["channels"]] or list(CFG["channels"])
    if cmd == "make":
        make(chans[0], [a for a in args if a not in CFG["channels"]])
    elif cmd == "plan":
        for c in chans:
            plan(c)
    elif cmd == "upload":
        for c in chans:
            upload(c)
    elif cmd == "comments":
        for c in chans:
            comments(c)
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
