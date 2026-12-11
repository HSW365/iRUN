"""Talking-head ad ("kind": "talkinghead") — the BrightLoop shape: a real-looking person talks straight to camera with
bold word captions and a "who it's for" pill on top, then a clean end card: brand + one-line promise, "Built for"
with three checks, a "Not for" line, one CTA and the scan-to-sign-up QR.

  python engine/make_ad.py content/ads/<name>.json out/<name>-ad.mp4     (make_ad dispatches kind=talkinghead here)

Spec:
{
  "kind": "talkinghead", "name": "...", "link": "https://...signup",
  "clip": "assets/ads/talkinghead/x.mp4",            # the talking clip (vertical, with its own voice track)
  "pill": "For plumbing & HVAC shops · 10+ calls a week",
  "script": "the exact line spoken in the clip",       # captions come from it (faster-whisper word times when installed)
  "captions": [[0.4, 1.1, "Plumbers,"], ...],          # optional: fixed beats in seconds, 1-3 words each
  "caption_style": "stroke" | "box",
  "trim": [0.0, 8.0],
  "card": {"brand": "CallTwin", "mark": "C", "promise": "...", "built_for": ["..", "..", ".."], "not_for": "...",
           "cta": "Start free · 14 days", "bg": "#EEEDE8", "ink": "#0b0d12", "acc": "#22d3ee", "pill_bg": "#0b1626",
           "seconds": 4.0}
}
"""
import io
import json
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
FONTS = os.path.join(ROOT, "assets", "fonts")
W, H, FPS = 1080, 1920, 30


def font(name, px):
    return ImageFont.truetype(os.path.join(FONTS, name), px)


def hexrgb(h, a=255):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) + (a,)


def wrap(d, text, f, maxw):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=f) <= maxw or not cur:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def pill_png(text, acc, bg, path):
    f = font("Inter-Bold.otf", 40)
    im = Image.new("RGBA", (W, 140), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    tw = d.textlength(text, font=f)
    pw = min(W - 60, tw + 76)
    x0 = (W - pw) / 2
    d.rounded_rectangle((x0, 30, x0 + pw, 118), radius=44, fill=hexrgb(bg, 236))
    d.text((W / 2, 74), text, font=f, fill=hexrgb(acc), anchor="mm")
    im.save(path)


def caption_png(text, style, acc, path):
    im = Image.new("RGBA", (W, 260), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if style == "box":
        f = font("Inter-ExtraBold.otf", 74)
        tw = d.textlength(text, font=f)
        d.rounded_rectangle(((W - tw) / 2 - 30, 60, (W + tw) / 2 + 30, 186), radius=18, fill=hexrgb(acc))
        d.text((W / 2, 123), text, font=f, fill=(255, 255, 255, 255), anchor="mm")
    else:
        f = font("Inter-ExtraBold.otf", 86)
        d.text((W / 2, 130), text, font=f, fill=(255, 255, 255, 255), anchor="mm", stroke_width=9, stroke_fill=(10, 10, 15, 255))
    im.save(path)


def check_icon(size, ink, acc):
    s = size * 4
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, s - 1, s - 1), fill=hexrgb(ink))
    d.line([(s * .27, s * .53), (s * .43, s * .68), (s * .73, s * .36)], fill=hexrgb(acc), width=int(s * .12), joint="curve")
    return im.resize((size, size), Image.LANCZOS)


def qr_png(url, ink, size=300):
    import segno
    buf = io.BytesIO()
    segno.make(url, error="h").save(buf, kind="png", scale=20, border=0, dark=ink, light="#ffffff")
    return Image.open(buf).convert("RGBA").resize((size, size), Image.NEAREST)


def end_card(c, link, path):
    bg, ink, acc = c.get("bg", "#EEEDE8"), c.get("ink", "#0b0d12"), c.get("acc", "#22d3ee")
    dark_bg = sum(hexrgb(bg)[:3]) < 300
    text_on_bg = "#ffffff" if dark_bg else ink
    im = Image.new("RGBA", (W, H), hexrgb(bg))
    d = ImageDraw.Draw(im)
    y = 250
    # brand row: mark + name
    fn = font("Inter-ExtraBold.otf", 104)
    name_w = d.textlength(c["brand"], font=fn)
    mark = 150
    gap = 34
    x0 = (W - (mark + gap + name_w)) / 2
    d.rounded_rectangle((x0, y, x0 + mark, y + mark), radius=30, fill=hexrgb(acc))
    d.text((x0 + mark / 2, y + mark / 2 + 4), c.get("mark", c["brand"][0]), font=font("BarlowCondensed-ExtraBold.ttf", 118),
           fill=hexrgb(c.get("mark_ink", ink)), anchor="mm")
    d.text((x0 + mark + gap, y + mark / 2), c["brand"], font=fn, fill=hexrgb(text_on_bg), anchor="lm")
    y += mark + 46
    fp = font("Inter-SemiBold.otf", 52)
    for ln in wrap(d, c["promise"], fp, W - 160):
        d.text((W / 2, y), ln, font=fp, fill=hexrgb(text_on_bg), anchor="mt")
        y += 66
    y += 44
    # built-for card
    fb, fi = font("Inter-ExtraBold.otf", 46), font("Inter-SemiBold.otf", 44)
    rows = []
    for it in c["built_for"]:
        rows.append(wrap(d, it, fi, W - 120 - 70 - 120))
    ch = 60 + 64 + sum(len(r) * 56 + 30 for r in rows) + 30
    d.rounded_rectangle((60, y, W - 60, y + ch), radius=40, fill=(255, 255, 255, 255))
    d.text((120, y + 54), "Built for:", font=fb, fill=hexrgb(ink))
    ry = y + 54 + 86
    icon = check_icon(56, ink, acc)
    for r in rows:
        im.alpha_composite(icon, (120, int(ry - 4)))
        for i, ln in enumerate(r):
            d.text((120 + 76, ry + i * 56), ln, font=fi, fill=hexrgb(ink))
        ry += len(r) * 56 + 30
    y += ch + 40
    fn2 = font("Inter-SemiBold.otf", 38)
    nf = "Not for: " + c["not_for"]
    for ln in wrap(d, nf, fn2, W - 120):
        d.text((W / 2, y), ln, font=fn2, fill=hexrgb(text_on_bg, 210), anchor="mt")
        y += 50
    y += 40
    # CTA pill
    fc = font("Inter-ExtraBold.otf", 50)
    d.rounded_rectangle((50, y, W - 50, y + 138), radius=69, fill=hexrgb(c.get("pill_bg", ink)))
    d.text((W / 2, y + 69), c["cta"], font=fc, fill=hexrgb(c.get("cta_ink", acc)), anchor="mm")
    y += 138 + 50
    # QR
    q = 260
    qx = (W - q - 40) / 2
    d.rounded_rectangle((qx, y, qx + q + 40, y + q + 40), radius=26, fill=(255, 255, 255, 255))
    im.alpha_composite(qr_png(link, ink, q), (int(qx + 20), int(y + 20)))
    d.text((W / 2, y + q + 74), c.get("scan", "SCAN TO SIGN UP"), font=font("Inter-ExtraBold.otf", 34), fill=hexrgb(text_on_bg), anchor="mt")
    im.convert("RGB").save(path, quality=95)


def word_times(clip, script):
    """Per-word (start, end, word) for the clip's speech. faster-whisper when installed; otherwise the script's words
    spread over the speech window found by silencedetect. Script spelling wins when the word counts match."""
    words = []
    try:
        from faster_whisper import WhisperModel
        m = WhisperModel(os.environ.get("IRUN_WHISPER", "small.en"), device="cpu", compute_type="int8")
        segs, _ = m.transcribe(clip, word_timestamps=True, vad_filter=True)
        for sg in segs:
            for w in sg.words or []:
                words.append([w.start, w.end, w.word.strip()])
    except Exception as e:
        print(f"[talkinghead] whisper unavailable ({e}); spreading script words")
    sw = (script or "").split()
    if words and len(words) == len(sw):
        for w, t in zip(words, sw):
            w[2] = t
    if not words and sw:
        out = subprocess.run(["ffmpeg", "-i", clip, "-af", "silencedetect=n=-32dB:d=0.25", "-f", "null", "-"],
                             capture_output=True, text=True).stderr
        import re
        ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", out)]
        starts = [float(x) for x in re.findall(r"silence_start: ([\d.]+)", out)]
        a = ends[0] if ends and ends[0] < 2 else 0.3
        b = max([x for x in starts if x > a + 1] or [7.6])
        step = (b - a) / len(sw)
        words = [[a + i * step, a + (i + 1) * step, t] for i, t in enumerate(sw)]
    return words


def chunk(words, maxw=3, maxchars=16):
    """Group words into 1-3 word caption beats, breaking after punctuation."""
    out, cur = [], []
    for w in words:
        cur.append(w)
        text = " ".join(x[2] for x in cur)
        if len(cur) >= maxw or len(text) >= maxchars or w[2][-1:] in ",.!?":
            out.append([cur[0][0], cur[-1][1], text])
            cur = []
    if cur:
        out.append([cur[0][0], cur[-1][1], " ".join(x[2] for x in cur)])
    for i in range(len(out) - 1):  # hold each beat until the next one starts
        out[i][1] = out[i + 1][0]
    return out


def run(cmd):
    subprocess.run(cmd, check=True)


def build(spec, out_path):
    work = tempfile.mkdtemp(prefix="irun-th-")
    clip = spec["clip"] if os.path.isabs(spec["clip"]) else os.path.join(ROOT, spec["clip"])
    if not os.path.exists(clip) and spec.get("clip_url"):
        os.makedirs(os.path.dirname(clip), exist_ok=True)
        run(["curl", "-fsSL", "-o", clip, spec["clip_url"]])
    t0, t1 = spec.get("trim", [0.0, 8.0])
    c = spec["card"]
    acc = c.get("acc", "#22d3ee")
    # 1) talking segment: scale/crop to 1080x1920, pill on top, word captions
    pill = os.path.join(work, "pill.png")
    pill_png(spec["pill"], c.get("top_ink", acc), c.get("top_bg", c.get("pill_bg", "#0b1626")), pill)
    inputs = ["-ss", f"{t0}", "-t", f"{t1 - t0}", "-i", clip, "-i", pill]
    flt = [f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps={FPS}[v0]",
           "[v0][1:v]overlay=0:150[v1]"]
    last = "v1"
    caps = spec.get("captions") or chunk(word_times(clip, spec.get("script", "")))
    for a, b in (spec.get("fix") or {}).items():  # brand names the speech model splits ("Call Twin" -> "CallTwin")
        for cp in caps:
            cp[2] = cp[2].replace(a, b)
    print("[talkinghead] captions:", json.dumps(caps))
    for i, (a, b, txt) in enumerate(caps):
        p = os.path.join(work, f"cap{i}.png")
        caption_png(txt, spec.get("caption_style", "stroke"), acc, p)
        inputs += ["-i", p]
        a, b = a - t0, b - t0
        flt.append(f"[{last}][{i + 2}:v]overlay=0:{int(H * .60)}:enable='between(t,{a:.2f},{b:.2f})'[c{i}]")
        last = f"c{i}"
    talk = os.path.join(work, "talk.mp4")
    run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(flt), "-map", f"[{last}]", "-map", "0:a",
         "-af", "afade=t=out:st=%.2f:d=0.25,aresample=48000" % (t1 - t0 - 0.25), "-ac", "2",
         "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", talk])
    # 2) end card with a soft push-in
    card = os.path.join(work, "card.jpg")
    end_card(c, spec["link"], card)
    secs = c.get("seconds", 4.0)
    endv = os.path.join(work, "end.mp4")
    n = int(secs * FPS)
    run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", card, "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
         "-filter_complex", f"[0:v]scale={W * 2}:{H * 2},zoompan=z='1.0+0.03*on/{n}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},"
                            f"fade=t=in:st=0:d=0.18,format=yuv420p[v]",
         "-map", "[v]", "-map", "1:a", "-t", f"{secs}", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-c:a", "aac", "-b:a", "192k", endv])
    # 3) join
    lst = os.path.join(work, "list.txt")
    open(lst, "w").write(f"file '{talk}'\nfile '{endv}'\n")
    run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264", "-preset", "medium",
         "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out_path])
    return out_path


if __name__ == "__main__":
    build(json.load(open(sys.argv[1])), sys.argv[2])
