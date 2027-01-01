"""iRun trailer job: one spec in, a finished trailer ad out (and posted).

  python engine/trailer_job.py content/ads/<slug>-trailer.json [--post] [--account hoodstar365] [--out out]

The spec is a normal engine/trailer.py spec plus two optional build keys:
  "shot_prompts": {"<shot name>": "<cinematic still prompt>"}   any shot missing from shots_dir is generated (Pollinations)
  "shot_refs":    {"<shot name>": "<public image url>"}        product photo the shot must carry (image-to-image)
  "composites":   {"<shot>": {"bg": "<shot>", "fg": "<cutout.png>", "h": 0.8}}  a real person cut out and lit into a shot
  "vo_speed":     1.15  (faster owner read)  "vo_exag": 0.8 (more energy)
  "voice":        "owner"                                       VO in Elvin's own cloned voice (engine/myvoice.py)
  "look":         "bright"                                      daylight/high-key grade instead of the dark one
  "poster":       {"src": "...", "shots": {...}}                 shots cut from a real photo (engine/poster_shots.py)
  "vo_lines":     [[at_seconds, "narrator line", "optional caption spelling"], ...]            recorded with engine/narrator.py (ElevenLabs when
                                                                 IRUN_NARRATOR=elevenlabs, else free Kokoro) and wired in
                                                                 as spec["vo"] with burned-in captions
Shots and voice files are cached, so re-running only re-renders. IRUN_FRESH_SHOTS=1 / IRUN_FRESH_VO=1 rebuild them.
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, HERE)
LOOK = ("cinematic film still, anamorphic, high-contrast grade, shallow depth of field, film grain, photoreal, 35mm, "
        "vertical composition, no text, no logos, no watermark")
BRIGHT = ("cinematic film still, bright high-key daylight, vivid saturated color, sunlit, clean airy exposure, "
          "shallow depth of field, photoreal, 35mm, vertical composition, no text, no logos, no watermark")


def shots(spec, seed):
    import visuals
    d = os.path.join(ROOT, spec["shots_dir"])
    os.makedirs(d, exist_ok=True)
    if spec.get("poster"):  # shots cut from the owner's own photo/poster (engine/poster_shots.py), no generated pictures
        import poster_shots
        names = spec["poster"]["shots"]
        if os.environ.get("IRUN_FRESH_SHOTS") or not all(os.path.exists(os.path.join(d, f"{n}.jpg")) for n in names):
            poster_shots.build(spec)
        else:
            print("[shots] poster shots: cached")
    if spec.get("footage"):  # real live-action clips (free-license stock) instead of generated pictures
        footage(spec, d)
    look = BRIGHT if spec.get("look") == "bright" else LOOK
    refs = spec.get("shot_refs", {})
    for i, (name, prompt) in enumerate(spec.get("shot_prompts", {}).items()):
        out = os.path.join(d, f"{name}.jpg")
        if os.path.exists(out) and not os.environ.get("IRUN_FRESH_SHOTS"):
            print(f"[shots] {name}: cached"); continue
        _, src = visuals.scene_image(f"{prompt}, {look}", "photoreal", seed + i * 7, out, ref=refs.get(name))
        if src.startswith("pollinations"):
            clean(out)
        print(f"[shots] {name}: {src}")
    for name, c in spec.get("composites", {}).items():
        composite(d, name, c)


def footage(spec, d):
    """"footage": {"<shot>": {"url": "https://...mp4", "ss": 1.5, "t": 5}} downloads a real clip, trims it, fits it to
    1080x1920 and writes <shot>.mp4 (played by trailer.py instead of a still) plus <shot>.jpg (its first frame).
    Only use clips whose license allows commercial use (e.g. Mixkit Stock Video Free License); note it in "footage_license"."""
    import urllib.request
    for name, f in spec["footage"].items():
        f = {"url": f} if isinstance(f, str) else f
        mp4, jpg = os.path.join(d, f"{name}.mp4"), os.path.join(d, f"{name}.jpg")
        if os.path.exists(mp4) and os.path.exists(jpg) and not os.environ.get("IRUN_FRESH_SHOTS"):
            print(f"[footage] {name}: cached"); continue
        src = os.path.join(d, f".{name}-src.mp4")
        req = urllib.request.Request(f["url"], headers={"User-Agent": "Mozilla/5.0 (iRun footage)"})
        with urllib.request.urlopen(req, timeout=120) as r, open(src, "wb") as o:
            o.write(r.read())
        vf = "scale=1080:1920:force_original_aspect_ratio=increase:flags=lanczos,crop=1080:1920"
        if f.get("cx") is not None:  # horizontal focus for wide clips: 0 = left edge, 1 = right edge
            vf = f"scale=-2:1920:flags=lanczos,crop=1080:1920:(iw-1080)*{float(f['cx'])}:0"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", str(f.get("ss", 0)), "-i", src, "-t", str(f.get("t", 5)), "-an",
                        "-vf", vf + ",fps=30", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", mp4], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4, "-frames:v", "1", "-q:v", "2", jpg], check=True)
        os.remove(src)
        print(f"[footage] {name}: real clip from {f['url'].split('/')[2]}")


def clean(path, cut=0.055):
    """Free-tier images carry a small watermark along the bottom edge: crop it off and refit to 9:16."""
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w, h = im.size
    im = im.crop((int(w * cut / 2), 0, int(w * (1 - cut / 2)), int(h * (1 - cut))))
    im.resize((1080, 1920), Image.LANCZOS).save(path, "JPEG", quality=93)


def composite(d, name, c):
    """Put a cut-out person (PNG with alpha) into a generated backplate, lit to match it:
    {"bg": "<shot>", "fg": "assets/.../cutout.png", "h": 0.8, "x": 0.5, "bottom": 1.0, "rim": ["#22d3ee", "#ec4899"]}"""
    import numpy as np
    import visuals
    from PIL import Image, ImageFilter
    bg = Image.open(os.path.join(d, f"{c['bg']}.jpg")).convert("RGB").resize((1080, 1920), Image.LANCZOS)
    fg = Image.open(os.path.join(ROOT, c["fg"])).convert("RGBA")
    if c.get("crop"):  # [x0, y0, x1, y1] fractions of the cut-out, e.g. a close-up of the head
        w, h = fg.size; x0, y0, x1, y1 = c["crop"]
        fg = fg.crop((int(w * x0), int(h * y0), int(w * x1), int(h * y1)))
    th = int(1920 * c.get("h", 0.8)); fg = fg.resize((int(fg.width * th / fg.height), th), Image.LANCZOS)
    a = np.asarray(fg).astype(np.float32); rgb, al = a[..., :3], a[..., 3:4] / 255
    b = np.asarray(bg).astype(np.float32)
    tone = b.reshape(-1, 3).mean(0)  # pull the person toward the scene's colour and exposure
    rgb = rgb * 0.78 + tone * 0.22 * (rgb.mean() / max(1, tone.mean()))
    rgb = rgb * c.get("expose", 0.82)
    edge = np.asarray(Image.fromarray((al[..., 0] * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(7))).astype(np.float32)[..., None] / 255
    rim = np.clip((al - edge) * 2.2, 0, 1) * al  # thin band inside the silhouette edge
    xs = np.linspace(0, 1, rgb.shape[1], dtype=np.float32)[None, :, None]
    cols = [np.array(visuals._hex(x), np.float32) for x in c.get("rim", ["#22d3ee", "#ec4899"])]
    rgb = rgb + rim * (cols[0] * (1 - xs) + cols[-1] * xs) * 0.45
    px = int(1080 * c.get("x", 0.5) - fg.width / 2); py = int(1920 * c.get("bottom", 1.0) - fg.height)
    sh = Image.new("L", (1080, 1920), 0)  # contact shadow under the feet
    sh.paste(Image.new("L", (int(fg.width * 0.9), 60), 170), (px + int(fg.width * 0.05), py + fg.height - 40))
    sh = np.asarray(sh.filter(ImageFilter.GaussianBlur(30))).astype(np.float32)[..., None] / 255
    b = b * (1 - sh * 0.7)
    x0, y0 = max(0, px), max(0, py); x1, y1 = min(1080, px + fg.width), min(1920, py + fg.height)
    sub = slice(y0 - py, y1 - py), slice(x0 - px, x1 - px)
    b[y0:y1, x0:x1] = b[y0:y1, x0:x1] * (1 - al[sub]) + rgb[sub] * al[sub]
    Image.fromarray(np.clip(b, 0, 255).astype(np.uint8)).save(os.path.join(d, f"{name}.jpg"), "JPEG", quality=93)
    m = np.zeros((1920, 1080), np.float32); m[y0:y1, x0:x1] = al[sub][..., 0]
    Image.fromarray((m * 255).astype(np.uint8)).save(os.path.join(d, f"{name}.mask.png"))  # keeps FX behind the person
    print(f"[shots] {name}: composite of {c['fg']} on {c['bg']}")


def voice(spec, slug):
    lines = spec.get("vo_lines") or []
    if not lines:
        return
    d = os.path.join(ROOT, "assets", "voice", slug)
    files = [os.path.join(d, f"vo{i}.wav") for i in range(1, len(lines) + 1)]
    if os.environ.get("IRUN_FRESH_VO") or not all(os.path.exists(f) for f in files):
        if spec.get("vo_speed"): os.environ["IRUN_VO_SPEED"] = str(spec["vo_speed"])  # faster read, pitch kept
        if spec.get("vo_exag"): os.environ["IRUN_VO_EXAG"] = str(spec["vo_exag"])      # more energy
        if spec.get("vo_exag"): os.environ["IRUN_VO_CFG"] = "0.3"
        nv = spec.get("narrator") or {}
        if nv:  # this ad's own narrator voice: a Kokoro blend becomes its reference, so every ad sounds different
            os.environ["IRUN_NARRATOR_REF"] = os.path.join(d, "ref.wav")
            if nv.get("blend"): os.environ["IRUN_NARRATOR_BLEND"] = ",".join(f"{k}:{v}" for k, v in nv["blend"].items())
            if nv.get("tone"): os.environ["IRUN_NARRATOR_TONE"] = nv["tone"]
            if nv.get("speed"): os.environ["IRUN_NARRATOR_SPEED"] = str(nv["speed"])
            if nv.get("exag") and not spec.get("vo_exag"): os.environ["IRUN_VO_EXAG"] = str(nv["exag"])
        who = "myvoice.py" if spec.get("voice") == "owner" else "narrator.py"  # owner = Elvin's own cloned voice
        subprocess.run([sys.executable, os.path.join(HERE, who), d, *[ln[1] for ln in lines]], check=True)
    # a line is [at, spoken] or [at, spoken, caption]: spoken is spelled how it's said ("Klip it"), caption how the brand is written ("KLIPIT")
    spec["vo"] = [{"file": f"assets/voice/{slug}/vo{i}.wav", "at": ln[0], "text": ln[2] if len(ln) > 2 else ln[1]}
                  for i, ln in enumerate(lines, 1)]
    spec.setdefault("vo_captions", True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--post", action="store_true")
    ap.add_argument("--account")
    ap.add_argument("--out", default=os.path.join(ROOT, "out"))
    ap.add_argument("--seed", type=int, default=3650)
    a = ap.parse_args()
    with open(a.spec) as f:
        spec = json.load(f)
    slug = os.path.basename(a.spec).replace(".json", "").replace("-trailer", "")
    shots(spec, a.seed)
    voice(spec, slug)
    import trailer
    os.makedirs(a.out, exist_ok=True)
    video = os.path.join(a.out, f"{slug}-ad.mp4")
    secs = trailer.build(spec, video)
    import editor
    editor.safe_master(video)  # Edit Studio finish: -14 LUFS streaming loudness + detail polish (keeps original on error)
    print(json.dumps({"video": video, "seconds": secs}))
    if a.post:
        tags = " ".join("#" + t for t in spec.get("hashtags", []))
        subprocess.run([sys.executable, os.path.join(HERE, "run.py"), "--account", a.account or spec.get("account", "hoodstar365"),
                        "--platform", "instagram", "--video", video, "--caption", (spec.get("caption", "") + "\n\n" + tags).strip(),
                        "--mode", os.environ.get("IRUN_MODE", "live")], check=True)


if __name__ == "__main__":
    __import__("budget").preflight("trailer_job")  # iRun credit check: no surprise limits before a big job
    main()
