"""iRun Clay: song title + lyrics -> a vertical claymation music-video ad (free: Pollinations stills, Kokoro vocal,
synthesized beat). Spec: content/clay/<slug>.json
  python engine/claymv.py content/clay/irun.json out.mp4
The vocal is a rhythmic spoken-word/rap delivery on the beat, not melodic singing."""
import json, os, subprocess, sys, tempfile, wave
import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..")
sys.path.insert(0, HERE)
import qr, visuals, narrator, trailer_job  # noqa: E402

W, H, FPS, SR = 1080, 1920, 30, 44100
LOOK = ("handmade claymation stop-motion still, plasticine characters with visible fingerprints, big expressive eyes, "
        "miniature set, warm cinematic studio lighting, shallow depth of field, vertical, no text, no logos, no watermark")
FONT = os.path.join(ROOT, "assets", "fonts", "BarlowCondensed-ExtraBold.ttf")
F = lambda s: ImageFont.truetype(FONT, s)


def pcm(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-f", "f32le", "-ac", "1", "-ar", str(SR), "-"],
                         capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.float32).copy()


def beat(secs, bpm):
    n = int(secs * SR); a = np.zeros(n, np.float32); step = 60 / bpm; r = np.random.default_rng(3)
    def add(t, s):
        i = int(t * SR); j = min(n, i + len(s))
        if j > i: a[i:j] += s[:j - i]
    t = lambda d: np.arange(int(d * SR)) / SR
    k = t(.28); kick = np.sin(2 * np.pi * (45 * k + 6 * (1 - np.exp(-k * 30)))) * np.exp(-k * 12) * .8
    s = t(.18); snare = r.normal(0, 1, len(s)).astype(np.float32) * np.exp(-s * 24) * .22
    h = t(.05); hat = np.diff(r.normal(0, 1, len(h) + 1)) * np.exp(-h * 90) * .07
    roots = [55.0, 43.65, 65.41, 49.0]
    for b in range(int(secs / step) + 1):
        at = b * step; root = roots[(b // 4) % 4]
        if b % 4 in (0, 2): add(at, kick)
        if b % 4 in (1, 3): add(at, snare)
        add(at, hat); add(at + step / 2, hat)
        x = t(step * .9); add(at, np.sin(2 * np.pi * root * x) * np.exp(-x * 2.5) * .22)
        p = t(step / 2); add(at + step / 2, sum(np.sin(2 * np.pi * root * m * p) for m in (4, 4.757, 6)) * np.exp(-p * 9) * .045)
    return a


def caption(text, accent):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(im)
    lines, cur = [], ""
    for w in text.upper().split():
        if cur and d.textlength(f"{cur} {w}", font=F(96)) > W - 160: lines.append(cur); cur = w
        else: cur = f"{cur} {w}".strip()
    lines.append(cur)
    for i, l in enumerate(lines):
        d.text((W / 2, 1360 + i * 104), l, font=F(96), anchor="mm", fill=accent if i == len(lines) - 1 else "white",
               stroke_width=9, stroke_fill="black")
    return im


def main(spec_path, out):
    spec = json.load(open(spec_path)); slug = os.path.basename(spec_path)[:-5]
    accent = spec.get("accent", "#22D3EE"); bpm = spec.get("bpm", 92); bar = 240 / bpm
    shots = os.path.join(ROOT, "content", "shots", f"clay-{slug}"); os.makedirs(shots, exist_ok=True)
    for i, ln in enumerate(spec["lines"]):
        p = os.path.join(shots, f"s{i}.jpg")
        if not os.path.exists(p):
            _, src = visuals.scene_image(f"{ln['shot']}, {spec.get('cast', '')}, {LOOK}", "3d", 410 + i, p, tries=8)
            if src == "backdrop":
                os.remove(p); sys.exit(f"shot {i} could not be generated")
            trailer_job.clean(p)
    work = tempfile.mkdtemp()
    os.environ.setdefault("IRUN_NARRATOR_BLEND", spec.get("voice", "am_puck:0.6,am_michael:0.4"))
    narrator._kokoro_lines(work, [l.get("say", l["text"]) for l in spec["lines"]], speed=1.08)
    starts, durs, t, vox = [], [], 0.0, []
    for i in range(len(spec["lines"])):
        v = pcm(os.path.join(work, f"vo{i + 1}.wav")); bars = max(1, int(np.ceil((len(v) / SR + .15) / bar)))
        starts.append(t); durs.append(bars * bar); vox.append(v); t += bars * bar
    endlen = 4.0; total = t + endlen
    mix = beat(total, bpm) * .75
    for s, v in zip(starts, vox):
        i = int((s + .08) * SR); mix[i:i + len(v)] += v[:len(mix) - i] * .95
    mix = np.clip(mix / max(1.0, np.abs(mix).max() / .95), -1, 1)
    wav = os.path.join(work, "mix.wav")
    with wave.open(wav, "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(SR); f.writeframes((mix * 32767).astype(np.int16).tobytes())
    ims = [Image.open(os.path.join(shots, f"s{i}.jpg")).convert("RGB").resize((W, H)) for i in range(len(vox))]
    caps = [caption(l["text"], accent) for l in spec["lines"]]
    end = ims[-1].point(lambda p: int(p * .28)).convert("RGBA"); d = ImageDraw.Draw(end)
    d.text((W / 2, 330), spec["brand"], font=F(230), anchor="mm", fill="white")
    d.text((W / 2, 500), spec["tagline"], font=F(70), anchor="mm", fill=accent)
    code = qr.card(spec["link"], size=560, label=spec.get("cta", "SCAN TO START"))
    end.alpha_composite(code, ((W - code.width) // 2, 700))
    d.text((W / 2, 1480), spec.get("fine", ""), font=F(54), anchor="mm", fill="white")
    enc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
                            "-i", "-", "-i", wav, "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac",
                            "-shortest", "-movflags", "+faststart", out], stdin=subprocess.PIPE)
    r = np.random.default_rng(1)
    for n in range(int(total * FPS)):
        now = n / FPS; hold = int(now * 12) / 12  # stop-motion: motion updates on 12s
        if now >= t:
            fr = end
        else:
            i = max(k for k, s in enumerate(starts) if s <= now); q = (hold - starts[i]) / durs[i]
            pulse = .025 * max(0, 1 - ((hold % (60 / bpm)) / (60 / bpm)) * 3)
            z = 1.05 + .10 * (q if i % 2 == 0 else 1 - q) + pulse
            r = np.random.default_rng(int(now * 12))
            cw, ch = W / z, H / z
            x = (W - cw) / 2 + r.uniform(-4, 4); y = (H - ch) / 2 + r.uniform(-4, 4)
            fr = ims[i].resize((W, H), Image.BICUBIC, box=(x, y, x + cw, y + ch)).convert("RGBA")
            fr.alpha_composite(caps[i])
            ImageDraw.Draw(fr).text((60, 90), spec["brand"], font=F(64), fill="white", stroke_width=5, stroke_fill="black")
        enc.stdin.write(fr.convert("RGB").tobytes())
    enc.stdin.close()
    if enc.wait(): sys.exit("encode failed")
    print(f"[clay] {out} {total:.1f}s")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
