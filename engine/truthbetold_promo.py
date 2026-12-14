"""iRun ad: Truth Be Told micro-drama trailer.

Cold open (2 AM prayer) -> title slam -> Jesus answers on camera -> reaction -> end card
with narrator, HSW365 Media logo and a QR straight to the Truth Be Told sign-up.

usage: python engine/truthbetold_promo.py content/ads/truth-be-told out.mp4
"""
import os
import subprocess
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS = 1080, 1920, 30
ACCENT = (200, 85, 61)          # Truth Be Told clay
SIGNUP = "https://truth-be-told-tlmr.onrender.com/?join=1"
ROOT = os.path.join(os.path.dirname(__file__), "..")
FONTS = os.path.join(ROOT, "assets", "fonts")


def font(name, size):
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def sh(*args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def caption_png(path, lines, y, size=64):
    """White-box hook caption (bold black text in a white box), transparent elsewhere."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    f = font("Inter-ExtraBold.otf", size)
    for i, line in enumerate(lines):
        tw = d.textlength(line, font=f)
        x0 = (W - tw) / 2 - 26
        y0 = y + i * (size + 34)
        d.rounded_rectangle([x0, y0, x0 + tw + 52, y0 + size + 26], 14, fill=(255, 255, 255, 245))
        d.text((x0 + 26, y0 + 8), line, font=f, fill=(12, 10, 8))
    im.save(path)


def heart_png(path, size=64):
    im = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = size * 4
    d.ellipse([r * .08, r * .12, r * .52, r * .56], fill=(255, 59, 92, 255))
    d.ellipse([r * .48, r * .12, r * .92, r * .56], fill=(255, 59, 92, 255))
    d.polygon([(r * .1, r * .42), (r * .9, r * .42), (r * .5, r * .9)], fill=(255, 59, 92, 255))
    im.resize((size, size), Image.LANCZOS).save(path)


def live_png(path, raw, comments, timer="0:42"):
    """Instagram Live-style UI over the video: profile, LIVE badge, comment feed, comment bar."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    # soft top and bottom shades so text reads
    for yy in range(260):
        d.line([(0, yy), (W, yy)], fill=(0, 0, 0, int(120 * (1 - yy / 260))))
    for yy in range(H - 760, H):
        d.line([(0, yy), (W, yy)], fill=(0, 0, 0, int(170 * (yy - (H - 760)) / 760)))
    # avatar
    av = Image.open(os.path.join(raw, "portrait.jpg")).convert("RGB")
    s0 = min(av.width, av.height)
    av = av.crop(((av.width - s0) // 2, int(av.height * .12), (av.width + s0) // 2, int(av.height * .12) + s0)).resize((96, 96))
    mask = Image.new("L", (96, 96), 0); ImageDraw.Draw(mask).ellipse([0, 0, 95, 95], fill=255)
    d.ellipse([34, 54, 142, 162], fill=(225, 48, 108))
    im.paste(av, (40, 60), mask)
    fb = font("Inter-ExtraBold.otf", 38); fs = font("Inter-SemiBold.otf", 30)
    d.text((162, 66), "truthbetold", font=fb, fill=(255, 255, 255))
    tw = d.textlength("truthbetold", font=fb)
    d.ellipse([162 + tw + 10, 76, 162 + tw + 40, 106], fill=(55, 151, 240))
    d.line([(162 + tw + 18, 91), (162 + tw + 24, 98), (162 + tw + 33, 84)], fill=(255, 255, 255), width=4)
    d.text((162, 114), "Live now · answering you", font=fs, fill=(255, 255, 255, 220))
    # LIVE badge + timer + close
    bx = W - 330
    d.rounded_rectangle([bx, 72, bx + 112, 122], 10, fill=(255, 0, 105))
    d.text((bx + 18, 78), "LIVE", font=font("Inter-ExtraBold.otf", 34), fill=(255, 255, 255))
    d.rounded_rectangle([bx + 124, 72, bx + 230, 122], 10, fill=(0, 0, 0, 110))
    d.text((bx + 140, 80), timer, font=fs, fill=(255, 255, 255))
    d.line([(W - 76, 78), (W - 36, 118)], fill=(255, 255, 255), width=5)
    d.line([(W - 36, 78), (W - 76, 118)], fill=(255, 255, 255), width=5)
    # comment feed (bottom-left), newest at the bottom
    fc = font("Inter-SemiBold.otf", 38); fcb = font("Inter-ExtraBold.otf", 38)
    y = H - 330
    lines = []
    for who, text in comments:
        words, cur, out = text.split(), "", []
        maxw = W - 220
        first = True
        for w_ in words:
            trial = (cur + " " + w_).strip()
            lead = (d.textlength(who + " ", font=fcb) if first else 0)
            if lead + d.textlength(trial, font=fc) > maxw and cur:
                out.append((who if first else "", cur)); first = False; cur = w_
            else:
                cur = trial
        out.append((who if first else "", cur))
        lines.append(out)
    flat = [l for block in lines for l in block + [("", None)]][:-1]
    y -= len(flat) * 50
    for who, txt in flat:
        if txt is None:
            y += 14; continue
        x = 40
        if who:
            col = (255, 214, 201) if who == "truthbetold" else (255, 255, 255)
            d.text((x + 2, y + 2), who, font=fcb, fill=(0, 0, 0, 150)); d.text((x, y), who, font=fcb, fill=col)
            x += d.textlength(who + " ", font=fcb)
        d.text((x + 2, y + 2), txt, font=fc, fill=(0, 0, 0, 150)); d.text((x, y), txt, font=fc, fill=(255, 255, 255))
        y += 50
    # comment bar
    d.rounded_rectangle([36, H - 230, W - 280, H - 130], 50, outline=(255, 255, 255, 200), width=4, fill=(0, 0, 0, 70))
    d.text((84, H - 203), "Ask Jesus anything…", font=fs, fill=(255, 255, 255, 210))
    d.ellipse([W - 250, H - 230, W - 150, H - 130], fill=(255, 255, 255))
    d.rounded_rectangle([W - 212, H - 212, W - 188, H - 170], 12, fill=(21, 16, 12))
    d.arc([W - 222, H - 196, W - 178, H - 158], 0, 180, fill=(21, 16, 12), width=5)
    d.line([(W - 200, H - 158), (W - 200, H - 146)], fill=(21, 16, 12), width=5)
    im.save(path)


def title_png(path):
    im = Image.new("RGB", (W, H), (12, 9, 7))
    d = ImageDraw.Draw(im)
    f1 = font("books/DMSerifDisplay-Regular.ttf", 190)
    f2 = font("Inter-ExtraBold.otf", 40)
    for i, word in enumerate(["TRUTH", "BE TOLD"]):
        tw = d.textlength(word, font=f1)
        d.text(((W - tw) / 2, 700 + i * 210), word, font=f1, fill=(255, 255, 255))
    d.rectangle([W / 2 - 90, 1160, W / 2 + 90, 1166], fill=ACCENT)
    sub = "LIVE WITH JESUS"
    tw = d.textlength(sub, font=f2)
    d.text(((W - tw) / 2, 1200), sub, font=f2, fill=(240, 200, 182))
    im.save(path)


def endcard_png(path, raw):
    import segno
    bg = Image.open(os.path.join(raw, "portrait.jpg")).convert("RGB")
    bg = bg.resize((W, int(bg.height * W / bg.width)))
    bg = bg.crop((0, 0, W, H)) if bg.height >= H else bg.resize((W, H))
    bg = bg.filter(ImageFilter.GaussianBlur(2))
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shade)
    for yy in range(H):  # darker toward the bottom for the CTA
        a = int(70 + 170 * max(0, (yy - 500) / (H - 500)))
        sd.line([(0, yy), (W, yy)], fill=(10, 7, 5, min(a, 235)))
    im = Image.alpha_composite(bg.convert("RGBA"), shade)
    d = ImageDraw.Draw(im)
    # HSW365 Media logo, top
    logo = Image.open(os.path.join(raw, "logo.jpg")).convert("RGB")
    logo = logo.resize((210, int(logo.height * 210 / logo.width)))
    im.paste(logo, ((W - logo.width) // 2, 90))
    fh = font("books/DMSerifDisplay-Regular.ttf", 112)
    fs = font("Inter-SemiBold.otf", 40)
    fb = font("Inter-ExtraBold.otf", 44)
    for i, line in enumerate(["Talk to Jesus.", "Live."]):
        tw = d.textlength(line, font=fh)
        d.text(((W - tw) / 2, 930 + i * 122), line, font=fh, fill=(255, 255, 255))
    sub = "Unlimited questions · any language · $20/mo"
    tw = d.textlength(sub, font=fs)
    d.text(((W - tw) / 2, 1190), sub, font=fs, fill=(235, 215, 200))
    # QR card straight to sign-up
    import io
    buf = io.BytesIO()
    segno.make(SIGNUP, error="h").save(buf, kind="png", scale=12, border=2, dark="#120d09", light="#ffffff")
    qr = Image.open(buf).convert("RGB").resize((330, 330), Image.NEAREST)
    cx, cy = (W - 380) // 2, 1300
    d.rounded_rectangle([cx, cy, cx + 380, cy + 450], 28, fill=(255, 255, 255))
    im.paste(qr, (cx + 25, cy + 25))
    lab = "SCAN TO START"
    tw = d.textlength(lab, font=fb)
    d.rounded_rectangle([cx, cy + 370, cx + 380, cy + 450], 28, fill=ACCENT)
    d.rectangle([cx, cy + 370, cx + 380, cy + 400], fill=ACCENT)
    d.text(((W - tw) / 2, cy + 385), lab, font=fb, fill=(255, 255, 255))
    fine = "AI portrayal · dramatization"
    ff = font("Inter-SemiBold.otf", 26)
    tw = d.textlength(fine, font=ff)
    d.text(((W - tw) / 2, 1830), fine, font=ff, fill=(200, 185, 170))
    im.convert("RGB").save(path, quality=95)


def build(adir, out):
    raw = os.path.join(adir, "raw")
    t = tempfile.mkdtemp()
    p = lambda n: os.path.join(t, n)
    norm = ["-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},eq=contrast=1.06:saturation=1.05",
            "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k"]

    # 1) cold open 0-6s with hook caption
    caption_png(p("cap1.png"), ["2 AM.", "He had one question for God."], 260)
    sh("ffmpeg", "-y", "-i", os.path.join(raw, "cold-open.mp4"), "-i", p("cap1.png"), "-filter_complex",
       f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}[v];[v][1:v]overlay=0:0:enable='between(t,0.2,5.9)'[o]",
       "-map", "[o]", "-map", "0:a", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-ar", "48000", "-ac", "2", p("s1.mp4"))
    # 2) title slam 0.8s, white flash in, hit sound
    title_png(p("title.png"))
    sh("ffmpeg", "-y", "-loop", "1", "-t", "0.9", "-i", p("title.png"),
       "-f", "lavfi", "-t", "0.9", "-i", "aevalsrc=0.9*sin(2*PI*48*t)*exp(-5*t)+0.35*sin(2*PI*96*t)*exp(-7*t):s=48000:c=stereo",
       "-filter_complex", f"[0:v]fps={FPS},scale={W}:{H},zoompan=z='1.12-0.12*on/27':d=1:s={W}x{H}:fps={FPS},fade=in:st=0:d=0.12:color=white[v]",
       "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-ar", "48000", "-ac", "2", p("s2.mp4"))
    # 3) Jesus answers live (Instagram Live-style screen) with his own voice
    you = ("you", "Is God even listening to me?")
    live_png(p("l1.png"), raw, [("", "You joined Jesus's live"), you], "0:41")
    live_png(p("l2.png"), raw, [("", "You joined Jesus's live"), you, ("truthbetold", "You've carried that question a long time. Ask me.")], "0:44")
    live_png(p("l3.png"), raw, [you, ("truthbetold", "You've carried that question a long time. Ask me."), ("truthbetold", "I'll tell you the truth.")], "0:47")
    heart_png(p("heart.png"), 76)
    starts = [1.2, 1.5, 2.9, 3.2, 3.4, 5.6, 5.9, 6.6]
    hf, prev = [], "[b]"
    for i, st in enumerate(starts):
        hf.append(f"{prev}[h{i}]overlay=x='W-170-{(i % 3) * 22}+16*sin(2*PI*(t-{st})*0.9)':y='H-300-(t-{st})*300':enable='between(t,{st},{st + 2.3})'[q{i}]")
        prev = f"[q{i}]"
    heart_graph = "[4:v]split=" + str(len(starts)) + "".join(f"[h{i}]" for i in range(len(starts))) + ";" + ";".join(hf)
    sh("ffmpeg", "-y", "-i", os.path.join(raw, "jesus-talk-full.mp4"), "-i", p("l1.png"), "-i", p("l2.png"), "-i", p("l3.png"),
       "-loop", "1", "-i", p("heart.png"),
       "-filter_complex",
       f"[0:v]scale={W}:{H},fps={FPS},eq=contrast=1.05[v];"
       "[v][1:v]overlay=0:0:enable='between(t,0,2.4)'[a];[a][2:v]overlay=0:0:enable='between(t,2.4,5.2)'[a2];"
       "[a2][3:v]overlay=0:0:enable='gte(t,5.2)'[b];"
       + heart_graph + f";{prev}null[o]",
       "-map", "[o]", "-map", "0:a", "-t", "8", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-ar", "48000", "-ac", "2", p("s3.mp4"))
    # 4) reaction
    sh("ffmpeg", "-y", "-i", os.path.join(raw, "reaction.mp4"), *norm, p("s4.mp4"))
    # 5) end card with narrator, slow push-in
    endcard_png(p("end.png"), raw)
    nd = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                               os.path.join(raw, "narrator.mp3")], capture_output=True, text=True).stdout.strip())
    ed = round(nd + 0.9, 2)
    frames = int(ed * FPS)
    sh("ffmpeg", "-y", "-loop", "1", "-t", str(ed), "-i", p("end.png"), "-i", os.path.join(raw, "narrator.mp3"),
       "-filter_complex", f"[0:v]scale={W * 2}:{H * 2},zoompan=z='1+0.04*on/{frames}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={W}x{H}:fps={FPS},fade=in:st=0:d=0.25[v];"
       "[1:a]adelay=300|300,apad,aresample=48000,aformat=channel_layouts=stereo[a]",
       "-map", "[v]", "-map", "[a]", "-t", str(ed), "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-ar", "48000", "-ac", "2", p("s5.mp4"))

    with open(p("list.txt"), "w") as fh:
        for i in range(1, 6):
            fh.write(f"file '{p(f's{i}.mp4')}'\n")
    sh("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", p("list.txt"), "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-ar", "48000", "-ac", "2", p("cut.mp4"))
    total = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p("cut.mp4")],
                                 capture_output=True, text=True).stdout.strip())
    # score bed: low warm drone + swell into the end card, under the dialogue
    bed = (f"aevalsrc='0.10*sin(2*PI*55*t)*(0.6+0.4*sin(2*PI*0.25*t))+0.07*sin(2*PI*82.4*t)+0.05*sin(2*PI*110*t)*min(1,max(0,(t-14)/4))'"
           f":s=48000:c=stereo:d={total}")
    sh("ffmpeg", "-y", "-i", p("cut.mp4"), "-f", "lavfi", "-i", bed, "-filter_complex",
       "[1:a]afade=in:st=0:d=1.5,afade=out:st=" + str(round(total - 1.2, 2)) + ":d=1.2,volume=0.9[b];"
       "[0:a][b]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95,loudnorm=I=-14:TP=-1.2:LRA=9[a]",
       "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", out)
    print("built", out, round(total, 2), "s")


if __name__ == "__main__":
    build(sys.argv[1], sys.argv[2])
