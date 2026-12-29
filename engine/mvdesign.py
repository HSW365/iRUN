"""iRun Music Video Design: one photo, one song, one click.

The artist's photo becomes the star of a music video that moves through big-budget locations (a night car arrival,
a gold boutique, a palace lobby, a penthouse over the city): the artist sings the song in every location, lip-synced
to the real vocal, with bold word-by-word lyric captions on the beat, the HSW365 Media logo on screen and an end card
with a QR code. Free tools only, nothing here can spend money:

  scenes    free FLUX location plates (no people in them); with HF_TOKEN they move (LTX image-to-video, free daily
            GPU allowance), without it they get a slow camera move
  singer    the artist cut out of the photo (rembg, MIT) and lip-synced to the separated vocal (Demucs + SadTalker,
            both free on the runner CPU), then lit into each location: depth blur, colour match, accent rim light
  lyrics    faster-whisper word timings on the vocal stem, one word on screen at a time
  cut       on the bar, original song as the soundtrack, 1080x1920

  python engine/mvdesign.py photo.jpg song.mp3 out.mp4 --template luxury --title Bless --artist Hoodstar365
"""
import argparse
import json
import os
import re
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import movie as M  # noqa: E402
import free_motion as FM  # noqa: E402
import musicvideo as MV  # noqa: E402

W, H, FPS = 1080, 1920, M.FPS
LOGO = os.path.join(M.ROOT, "assets", "brand", "hsw365media-logo.jpg")
SITE = os.environ.get("IRUN_MV_SITE", "https://hoodstar365.com")
SING_MINUTES = float(os.environ.get("IRUN_MV_SING_MINUTES", "200"))
NO_PEOPLE = (" Empty of people, no faces, no text, no signs with words, no logos, no watermark. Photorealistic, shot on"
             " ARRI Alexa, anamorphic lens, real location, natural film grain, vertical 9:16 frame.")

# Each template: accent colour, ffmpeg grade, and the locations the artist performs in (in order).
TEMPLATES = {
    "luxury": {
        "name": "Luxury", "accent": (234, 179, 8),
        "grade": "eq=contrast=1.1:saturation=1.08:brightness=-0.01,colorbalance=rm=0.06:gm=0.02:bm=-0.06:rh=0.05",
        "scenes": [
            ("The back seat of a black luxury sedan at night, city lights streaking past the tinted window, warm"
             " cabin light, leather seats, reflections on glass", "Lights stream past the window, the car rolls"),
            ("The glowing gold facade of a high-end jewelry boutique at night, a black luxury car parked at the"
             " entrance with its rear door open, wet pavement reflecting gold light", "Slow push toward the boutique"),
            ("The grand lobby of a palace hotel, white marble floors, gold columns, crystal chandeliers, warm light,"
             " symmetrical wide view", "Slow dolly forward through the lobby, chandeliers sparkle"),
            ("A penthouse glass balcony high above a sprawling city at night, endless city lights, deep blue sky",
             "Slow orbit along the balcony, city lights twinkle far below"),
        ],
    },
    "street": {
        "name": "Street", "accent": (214, 32, 39),
        "grade": "eq=contrast=1.14:saturation=0.85:brightness=-0.03,colorbalance=bs=0.08:bm=0.04:rh=0.05",
        "scenes": [
            ("A New Jersey city block at night after rain, wet asphalt, sodium street lights, brick row houses",
             "Handheld drift down the block, steam rises from a grate"),
            ("Under an elevated train track at night, steel beams, a passing train blurred with light",
             "A train rushes overhead, lights strobe"),
            ("A corner bodega at night glowing neon green and red, empty sidewalk, puddles reflecting the light",
             "Slow push toward the corner"),
            ("A rooftop in New Jersey at dusk looking at the Manhattan skyline across the river, orange and purple sky",
             "Slow orbit across the rooftop, skyline glows"),
        ],
    },
    "spiritual": {
        "name": "Spiritual", "accent": (245, 177, 76),
        "grade": "eq=contrast=1.05:saturation=0.95,colorbalance=rm=0.06:gm=0.02:bm=-0.05:rh=0.04",
        "scenes": [
            ("Inside an old stone church at night, rows of flickering candles, warm golden light through haze",
             "Candle flames flicker, slow push forward"),
            ("A quiet city street at dawn, mist, first sunlight between buildings, wet road", "Mist drifts, slow dolly"),
            ("Golden light beams through tall stained glass windows into an empty cathedral", "Dust floats in the beams"),
            ("White doves lifting over a city skyline at sunset, warm orange sky", "Doves lift and fly across the sky"),
        ],
    },
    "studio": {
        "name": "Studio session", "accent": (245, 177, 76),
        "grade": "eq=contrast=1.06:saturation=1.0,colorbalance=rm=0.07:gm=0.02:bm=-0.06:rh=0.05",
        "scenes": [
            ("An intimate recording studio vocal booth, warm dim tungsten light, acoustic foam, a pop filter and"
             " studio microphone, shallow depth of field", "Slow handheld push, warm light breathes"),
            ("A recording studio control room at night, mixing console with glowing faders, monitor speakers",
             "Faders glow, slow slide along the console"),
            ("A dark studio lounge with a leather couch, gold records on the wall, low amber lamps",
             "Slow push, lamp light flickers"),
            ("A night city view through a big studio window, rain drops on the glass, bokeh lights",
             "Rain runs down the glass, city lights blur"),
        ],
    },
}
DESIGN_STYLES = {f"design-{k}": k for k in TEMPLATES}


def log(*a):
    print("[mvdesign]", *a, flush=True)


# ---------------------------------------------------------------- the artist
def cut_out(photo, work):
    """(crop.jpg, mask.png): the artist framed head to waist, and the matte of that crop."""
    crop, mask = os.path.join(work, "singer.jpg"), os.path.join(work, "singer_mask.png")
    if os.path.exists(crop) and os.path.exists(mask):
        return crop, mask
    from rembg import new_session, remove
    im = ImageOps.exif_transpose(Image.open(photo)).convert("RGB")
    im.thumbnail((1600, 1600), Image.LANCZOS)
    try:
        sess = new_session("u2net_human_seg")
    except Exception:  # noqa: BLE001
        sess = new_session("u2net")
    a = np.array(remove(im, session=sess, only_mask=True).convert("L"))
    ys, xs = np.where(a > 128)
    if len(xs) < 500:
        raise RuntimeError("Couldn't find a person in that photo. Use a clear photo of you, facing the camera.")
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    bw = x1 - x0
    top = max(0, y0 - int(0.06 * bw))
    bottom = min(im.height, top + int(bw * 1.45))  # head to waist: the singer fills the lower frame
    pad = int(0.08 * bw)
    box = (max(0, x0 - pad), top, min(im.width, x1 + pad), bottom)
    c = im.crop(box)
    m = Image.fromarray(a).crop(box)
    k = 720 / c.width  # SadTalker paste-back is quick at this size and the face still restores sharply
    size = (720, int(c.height * k) // 2 * 2)
    c.resize(size, Image.LANCZOS).save(crop, quality=95)
    m = m.resize(size, Image.LANCZOS).filter(ImageFilter.GaussianBlur(1.6))
    # fade the matte out along the bottom edge so the cut never shows a hard line
    g = np.array(m).astype(np.float32)
    fade = int(size[1] * 0.12)
    g[-fade:] *= np.linspace(1, 0, fade)[:, None]
    Image.fromarray(g.clip(0, 255).astype(np.uint8)).save(mask)
    return crop, mask


def sing(crop, voc, length, work):
    """The artist singing the whole section, lip-synced to the vocal (SadTalker). None if it can't run."""
    wav = os.path.join(work, "sing.wav")
    M.sh(["ffmpeg", "-y", "-v", "error", "-i", voc, "-t", f"{length + 0.5:.3f}", "-ac", "1", "-ar", "16000", wav])
    try:
        v = MV.sadtalk(crop, wav, work, "mv", timeout=SING_MINUTES * 60)
        log("singer lip-synced", round(M.probe_dur(v), 1), "s")
        return v
    except Exception as e:  # noqa: BLE001
        log("lip-sync unavailable, the singer stays a living still:", str(e)[:200])
        return None


def glow_png(mask, accent, out):
    """Accent-coloured rim light that sits behind the singer."""
    m = Image.open(mask).convert("L")
    big = Image.new("L", (m.width + 160, m.height + 160), 0)
    big.paste(m, (80, 80))
    halo = big.filter(ImageFilter.GaussianBlur(38))
    rgba = Image.new("RGBA", big.size, accent + (0,))
    rgba.putalpha(halo.point(lambda v: int(v * 0.75)))
    rgba.save(out)
    return out


def tint(crop, plate):
    """colorbalance values that pull the singer's colour toward the location's light."""
    a = np.array(Image.open(crop).convert("RGB").resize((64, 64))).reshape(-1, 3).mean(0)
    b = np.array(Image.open(plate).convert("RGB").resize((64, 64))).reshape(-1, 3).mean(0)
    d = np.clip((b - a) / 255.0 * 0.5, -0.15, 0.15)
    return f"colorbalance=rm={d[0]:.3f}:gm={d[1]:.3f}:bm={d[2]:.3f}"


# ---------------------------------------------------------------- locations
def plate(prompt, seed, work):
    out = os.path.join(work, f"plate_{M._h(prompt, seed)}.jpg")
    if not os.path.exists(out):
        raw = out[:-4] + "_raw.jpg"
        M.free_image(f"Cinematic vertical film still. {prompt}.{NO_PEOPLE}", 1080, 2080, seed, raw)
        Image.open(raw).convert("RGB").crop((0, 0, 1080, 1920)).save(out, quality=94)  # drop the corner stamp
    return out


def plate_motion(img, motion, secs, seed, work):
    """Real moving footage of the location when the free GPU allowance is there; None otherwise."""
    if not FM.available():
        return None
    out = img[:-4] + ".mp4"
    if os.path.exists(out):
        return out
    try:
        FM.clip(img, motion + FM.REAL, min(5.0, max(2.5, secs)), seed, out)
        return out
    except FM.Spent:
        log("free GPU allowance used for today; locations use camera moves")
        os.environ.pop("HF_TOKEN", None)
    except Exception as e:  # noqa: BLE001
        log("location motion failed:", str(e)[:160])
    return None


# ---------------------------------------------------------------- shots
def bg_chain(src, still, dur, blur):
    if still:
        inp = ["-loop", "1", "-t", f"{dur:.3f}", "-i", src]
        v = f"scale={W * 2}:{H * 2},{M.camera_move('push', dur)}fps={FPS},"
    else:
        inp = ["-stream_loop", "-1", "-t", f"{dur:.3f}", "-i", src]
        v = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},"
    v += f"trim=0:{dur:.3f},setpts=PTS-STARTPTS"
    if blur:
        v += ",gblur=sigma=7,eq=brightness=-0.05"
    return inp, v


def perform_shot(loc_src, loc_still, singer, singer_t, crop, mask, glow, tint_f, dur, zoom, grade, out):
    """The artist singing inside the location: depth-blurred background, accent rim light, colour-matched singer."""
    inp, bg = bg_chain(loc_src, loc_still, dur, blur=True)
    sw = int(W * zoom)
    sh_ = int(Image.open(crop).height * sw / Image.open(crop).width)
    y = H - sh_ + int(sh_ * 0.04)
    if singer:
        inp += ["-ss", f"{singer_t:.3f}", "-t", f"{dur:.3f}", "-i", singer]
        sv = f"[1:v]fps={FPS},scale={sw}:{sh_},setpts=PTS-STARTPTS,trim=0:{dur:.3f},tpad=stop_mode=clone:stop_duration=2"
    else:  # living still: a slow breath so the photo never sits frozen
        inp += ["-loop", "1", "-t", f"{dur:.3f}", "-i", crop]
        sv = (f"[1:v]scale={sw * 2}:{sh_ * 2},zoompan=z='1.0+0.012*sin(on/{FPS}*1.6)':d=1:s={sw}x{sh_}:fps={FPS},"
              f"trim=0:{dur:.3f}")
    inp += ["-loop", "1", "-t", f"{dur:.3f}", "-i", mask, "-loop", "1", "-t", f"{dur:.3f}", "-i", glow]
    gw = int((Image.open(glow).width) * sw / Image.open(crop).width)
    gh = int((Image.open(glow).height) * sw / Image.open(crop).width)
    fc = (f"[0:v]{bg}[bg];{sv},{tint_f},eq=contrast=1.04:saturation=1.03,format=rgba[s];"
          f"[2:v]scale={sw}:{sh_},format=gray[m];[s][m]alphamerge[sa];"
          f"[3:v]scale={gw}:{gh},format=rgba[g];"
          f"[bg][g]overlay=x={(W - gw) // 2}:y={y - (gh - sh_) // 2}[b1];"
          f"[b1][sa]overlay=x={(W - sw) // 2}:y={y}:shortest=0,trim=0:{dur:.3f},{grade},"
          f"noise=alls=7:allf=t,vignette=PI/4.5,format=yuv420p[v]")
    M.sh(["ffmpeg", "-y", "-v", "error", *inp, "-filter_complex", fc, "-map", "[v]", "-r", str(FPS), "-an",
          "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-t", f"{dur:.3f}", out])
    return out


def location_shot(loc_src, loc_still, dur, grade, out):
    inp, bg = bg_chain(loc_src, loc_still, dur, blur=False)
    M.sh(["ffmpeg", "-y", "-v", "error", *inp, "-filter_complex",
          f"[0:v]{bg},{grade},noise=alls=7:allf=t,vignette=PI/4.5,format=yuv420p[v]", "-map", "[v]", "-r", str(FPS),
          "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-t", f"{dur:.3f}", out])
    return out


# ---------------------------------------------------------------- lyrics on screen
def words(voc, length, work):
    """[(start, end, WORD)] relative to the section, from the separated vocal. [] if transcription isn't there."""
    try:
        from faster_whisper import WhisperModel
    except Exception:  # noqa: BLE001
        log("faster-whisper not installed: no lyric captions")
        return []
    try:
        model = WhisperModel(os.environ.get("IRUN_MV_WHISPER", "small"), device="cpu", compute_type="int8")
        segs, _ = model.transcribe(voc, language="en", word_timestamps=True, vad_filter=True,
                                   condition_on_previous_text=False)
        out = []
        for s in segs:
            for w in s.words or []:
                t = re.sub(r"[^A-Z0-9]", "", w.word.upper())
                if t and w.start < length and (w.probability or 0) >= 0.45:
                    out.append([float(w.start), float(min(w.end, length)), t[:14]])
        for k in range(len(out) - 1):  # hold each word until the next one, never longer than 0.9 s
            out[k][1] = min(max(out[k][1], out[k][0] + 0.18), out[k + 1][0], out[k][0] + 0.9)
        log(f"lyrics: {len(out)} words")
        return out
    except Exception as e:  # noqa: BLE001
        log("lyric timing failed:", str(e)[:160])
        return []


def caption_filter(ws, font):
    f = font.replace(":", r"\:")
    parts = []
    for a, b, t in ws:
        parts.append(f"drawtext=fontfile='{f}':text='{t}':fontsize=104:fontcolor=white:borderw=9:bordercolor=black"
                     f":x=(w-text_w)/2:y=h*0.58:enable='between(t,{a:.3f},{b:.3f})'")
    return ",".join(parts)


# ---------------------------------------------------------------- cards
def _font(name, size):
    return ImageFont.truetype(os.path.join(M.FONTS, name), size)


def title_png(path, artist, title, accent):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    big = _font("BarlowCondensed-ExtraBold.ttf", 150)
    small = _font("Inter-Bold.otf", 46)
    t = (title or "").upper()
    tw = d.textlength(t, font=big)
    while tw > W - 120 and big.size > 70:
        big = _font("BarlowCondensed-ExtraBold.ttf", big.size - 8)
        tw = d.textlength(t, font=big)
    y = int(H * 0.16)
    d.text(((W - d.textlength((artist or '').upper(), font=small)) / 2, y), (artist or "").upper(), font=small,
           fill=accent + (255,), stroke_width=3, stroke_fill=(0, 0, 0, 255))
    d.text(((W - tw) / 2, y + 60), t, font=big, fill=(255, 255, 255, 255), stroke_width=6, stroke_fill=(0, 0, 0, 255))
    im.save(path)
    return path


def logo_png(path):
    lg = Image.open(LOGO).convert("RGB")
    lg.thumbnail((190, 190), Image.LANCZOS)
    a = np.array(lg).astype(np.float32)
    lum = a.mean(axis=2)
    alpha = np.clip((lum - 28) * 3.2, 0, 235).astype(np.uint8)  # cream shield on black: key the black out
    rgba = np.dstack([a.astype(np.uint8), alpha])
    Image.fromarray(rgba, "RGBA").save(path)
    return path


def end_png(path, artist, title, accent, poster):
    import segno
    bg = ImageOps.fit(Image.open(poster).convert("RGB"), (W, H)).filter(ImageFilter.GaussianBlur(30))
    bg = Image.blend(bg, Image.new("RGB", (W, H), (5, 5, 8)), 0.7)
    d = ImageDraw.Draw(bg)
    lg = Image.open(LOGO).convert("RGB")
    lg.thumbnail((520, 520), Image.LANCZOS)
    bg.paste(lg, ((W - lg.width) // 2, 230))
    f1, f2, f3 = (_font("BarlowCondensed-ExtraBold.ttf", 110), _font("Inter-Bold.otf", 44),
                  _font("Inter-SemiBold.otf", 36))
    y = 230 + lg.height + 70
    for txt, f, col in (((title or "").upper(), f1, (255, 255, 255)), ((artist or "").upper(), f2, accent)):
        while d.textlength(txt, font=f) > W - 120 and f.size > 40:
            f = _font("BarlowCondensed-ExtraBold.ttf" if f is f1 else "Inter-Bold.otf", f.size - 6)
        d.text(((W - d.textlength(txt, font=f)) / 2, y), txt, font=f, fill=col)
        y += f.size + 30
    qr = os.path.join(os.path.dirname(path), "qr.png")
    segno.make(SITE, error="m").save(qr, scale=12, border=2, dark="#0b0b0f", light="#ffffff")
    q = Image.open(qr).convert("RGB")
    q.thumbnail((330, 330))
    bg.paste(q, ((W - q.width) // 2, y + 40))
    cap = "SCAN FOR MORE  ·  " + SITE.replace("https://", "").upper()
    d.text(((W - d.textlength(cap, font=f3)) / 2, y + 40 + q.height + 30), cap, font=f3, fill=(230, 230, 236))
    bg.save(path, quality=94)
    return path


# ---------------------------------------------------------------- build
def build(photo, song, out, template="luxury", title="", artist="Hoodstar365", length=60, work="work/mvdesign",
          progress=None, lyrics=True):
    tpl = TEMPLATES.get(DESIGN_STYLES.get(template, template), TEMPLATES["luxury"])
    accent, grade = tpl["accent"], tpl["grade"]
    step = progress or (lambda p, s: log(f"{p:3d}%", s))
    os.makedirs(work, exist_ok=True)
    report = {"kind": "music_video", "design": tpl["name"], "engine": "free", "moving_locations": FM.available()}

    step(4, "Listening to your song")
    t0, length, bpm, total = MV.analyse(song, min(float(length), 172.0))
    durs = MV.cut_points(length, bpm, "music_video")
    starts = np.concatenate([[0.0], np.cumsum(durs)[:-1]])
    report.update(song_start=round(t0, 2), length=round(length, 2), bpm=round(bpm, 1))
    log(f"section {t0:.1f}s +{length:.1f}s bpm {bpm:.1f} shots {len(durs)}")

    step(8, "Cutting you out of the photo")
    crop, mask = cut_out(photo, work)
    glow = glow_png(mask, accent, os.path.join(work, "glow.png"))

    step(12, "Separating your vocal")
    voc = MV.vocals_stem(song, t0, length, work)

    step(16, "Building your locations")
    scenes = tpl["scenes"]
    plates = []
    for k, (p, motion) in enumerate(scenes):
        seed = int(M._h(p, title, k), 16) % 2_000_000_000
        img = plate(p, seed, work)
        plates.append((img, motion, seed))
    report["locations"] = [s[0][:80] for s in scenes]

    step(30, "Lip-syncing you to your song")
    singer = sing(crop, voc, length, work)
    report["lip_sync"] = bool(singer)

    step(70, "Filming the shots")
    n = len(durs)
    per = max(1, n // len(plates))
    parts = []
    zooms = (0.82, 0.95, 0.7, 0.88)  # mid, close, wide, mid: the location stays in frame
    for i, d in enumerate(durs):
        k = min(len(plates) - 1, i // per)
        img, motion, seed = plates[k]
        clip = plate_motion(img, motion, d, seed + i, work)
        src, still = (clip, False) if clip else (img, True)
        p = os.path.join(work, f"shot_{i:02d}.mp4")
        if i % 4 == 3 and i != n - 1:  # every fourth bar: the location alone, then back to the artist
            location_shot(src, still, d, grade, p)
        else:
            perform_shot(src, still, singer, starts[i], crop, mask, glow, tint(crop, img), d, zooms[i % 4], grade, p)
        parts.append(p)
        step(70 + int(15 * (i + 1) / n), f"Filming shot {i + 1} of {n}")

    step(86, "Adding the lyrics and your logo")
    lst = os.path.join(work, "concat.txt")
    open(lst, "w").write("".join(f"file '{os.path.abspath(p)}'\n" for p in parts))
    cut = os.path.join(work, "cut.mp4")
    M.sh(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", cut])
    body = M.probe_dur(cut)
    ws = words(voc, body, work) if lyrics else []
    report["lyric_words"] = len(ws)
    tpng = title_png(os.path.join(work, "title.png"), artist, title, accent)
    lpng = logo_png(os.path.join(work, "logo.png"))
    capf = caption_filter([w for w in ws if w[0] > 3.4], os.path.join(M.FONTS, "BarlowCondensed-ExtraBold.ttf"))
    fc = (f"[0:v]null[v0];[1:v]format=rgba,fade=t=in:st=0.3:d=0.3:alpha=1,fade=t=out:st=3.0:d=0.4:alpha=1[t];"
          f"[v0][t]overlay=0:0:enable='lt(t,3.5)'[v1];[2:v]format=rgba[l];[v1][l]overlay=40:56[v2];"
          f"[v2]{capf + ',' if capf else ''}format=yuv420p[v]")
    dressed = os.path.join(work, "dressed.mp4")
    M.sh(["ffmpeg", "-y", "-v", "error", "-i", cut, "-loop", "1", "-t", f"{body:.3f}", "-i", tpng, "-loop", "1", "-t",
          f"{body:.3f}", "-i", lpng, "-filter_complex", fc, "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "18", "-t", f"{body:.3f}", dressed])

    poster = os.path.join(work, "poster_src.jpg")
    M.sh(["ffmpeg", "-y", "-v", "error", "-ss", f"{min(1.5, body / 2):.2f}", "-i", parts[0], "-frames:v", "1", poster])
    epng = end_png(os.path.join(work, "end.png"), artist, title, accent, poster)
    end_len = 4.0
    ep = os.path.join(work, "end.mp4")
    M.card_clip(epng, ep, end_len)
    vonly = os.path.join(work, "vonly.mp4")
    M.sh(["ffmpeg", "-y", "-v", "error", "-i", dressed, "-i", ep, "-filter_complex",
          "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "veryfast",
          "-crf", "18", vonly])

    step(92, "Mixing the sound")
    total_len = body + end_len
    tail = min(end_len, max(0.0, total - (t0 + body)))
    a_len = body + tail
    fca = (f"[1:a]atrim=0:{a_len:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
           f"afade=t=in:d=0.25,afade=t=out:st={max(0, a_len - 2.5):.3f}:d=2.5,apad,atrim=0:{total_len:.3f},"
           f"loudnorm=I=-14:TP=-1.0[mix]")
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    M.sh(["ffmpeg", "-y", "-v", "error", "-i", vonly, "-ss", f"{t0:.3f}", "-i", song, "-filter_complex", fca,
          "-map", "0:v", "-map", "[mix]", "-c:v", "copy", "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart",
          "-t", f"{total_len:.3f}", out])
    M.sh(["ffmpeg", "-y", "-v", "error", "-ss", "2.0", "-i", out, "-frames:v", "1", "-q:v", "3",
          out.rsplit(".", 1)[0] + ".jpg"])
    report.update(duration=round(M.probe_dur(out), 2), stills=[], failed=[])
    json.dump(report, open(out.rsplit(".", 1)[0] + ".json", "w"), indent=2)
    log("done", out, report)
    return report


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("photo")
    ap.add_argument("song")
    ap.add_argument("out")
    ap.add_argument("--template", default="luxury", choices=list(TEMPLATES))
    ap.add_argument("--title", default="")
    ap.add_argument("--artist", default="Hoodstar365")
    ap.add_argument("--length", type=float, default=60)
    ap.add_argument("--work", default=os.path.join(M.ROOT, "work", "mvdesign"))
    a = ap.parse_args()
    build(a.photo, a.song, a.out, a.template, a.title, a.artist, a.length, a.work)
