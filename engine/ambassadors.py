"""iRun AI Brand Ambassadors: a fixed cast of AI models of every race and age presents every HSW365 product and service.

  python engine/ambassadors.py                  every ad in config/ambassadors.json (cast sheet, statics, Reels)
  python engine/ambassadors.py sculpt calltwin  some ads
  python engine/ambassadors.py --statics-only   skip the Reels
  python engine/ambassadors.py --offline        no network: drawn stand-ins for photos and prices (layout tests)

The look is the "AI content farm" format: real-looking phone-shot (UGC) photos of one consistent model per ad, a
handle bar on every frame that says "AI brand ambassador", white-box hook text, word-chunk subtitles, the real product
photo (or the service's own 3D hero) popping in as a card, benefit chips, the ambassador's own narrator voice (Kokoro,
free), a soft beat bed, and an end card with the HSW365 Media logo, the live price and a QR to the product page or
sign-up page. The models are AI and every frame and caption says so; they present, they never claim to be customers.

Per ad (assets/ads/ambassadors/<id>/): feed.png 1080x1350, story.png 1080x1920, reel.mp4 ~18s, info.json.
Cast sheet: assets/ads/ambassadors/cast/<amb>.jpg. Gallery: assets/ads/ambassadors/index.html.
Prices: products are read live from the store (/products/<handle>.js); an ad is skipped if its price can't be read.
Services use the price copied from their live page into config/service_ads.json. Nothing here posts anything.
"""
import argparse
import html
import json
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
import product_batch as pb  # noqa: E402
import service_batch as sb  # noqa: E402

CONFIG = os.path.join(ROOT, "config", "ambassadors.json")
OUT = os.path.join(ROOT, "assets", "ads", "ambassadors")
WORK = os.path.join(ROOT, "out", "ambassadors")
W = 1080
FPS, SR = sb.FPS, sb.SR
OFFLINE = False
font, rgb, blur_glow, rounded_mask = sb.font, sb.rgb, sb.blur_glow, sb.rounded_mask


# ---------------------------------------------------------------- items
def load_cfgs():
    return (json.load(open(CONFIG)), json.load(open(pb.CONFIG)), json.load(open(sb.CONFIG)))


def resolve(ad, pcfg, scfg, workdir):
    """Everything the ad shows about the thing it sells: name, live price, link, accent, card image."""
    if ad["kind"] == "product":
        C = pcfg["products"][ad["ref"]]
        store = pcfg.get("store", "hsw365.net")
        if OFFLINE:
            live = {"price": C.get("test_price", 21.99), "compare": 0, "images": []}
        else:
            live = pb.fetch(store, ad["ref"])  # raises if the store can't be read: no price, no ad
        price = pb.money(live["price"])
        if live.get("compare") and live["compare"] > live["price"]:
            price += f"  (was {pb.money(live['compare'])})"
        pal = C["palette"]
        imgs = [] if OFFLINE else pb.load_images(live["images"], n=6)
        order = C.get("use_images") or list(range(len(imgs)))
        picks = [imgs[i] for i in order if i < len(imgs)] or imgs
        k = ad.get("card_image", 0)  # which of the clean store photos (use_images order) goes on the card
        card = picks[min(k, len(picks) - 1)] if picks else None
        return {"name": C["short"], "price": price, "link": f"https://{store}/products/{ad['ref']}",
                "accent": [pal["a1"], pal["a2"]], "card": card, "card_kind": "photo",
                "cta": "SCAN TO SHOP", "end_vo": "Scan the code to shop.", "fine": C.get("fine", ""),
                "tags": C.get("hashtags", ["hsw365"])}
    svc = next(s for s in scfg["services"] if s["id"] == ad["ref"])
    sdir = os.path.join(ROOT, "assets", "ads", "services", svc["id"])
    feed_p, hero_p = os.path.join(sdir, "feed.png"), os.path.join(sdir, "hero.png")
    if os.path.exists(feed_p):  # the service's own ad (headline, 3D hero, phone UI) above its price bar
        f = Image.open(feed_p).convert("RGB")
        return {"name": svc["name"], "price": svc["price"], "link": svc["link"], "accent": svc["accent"],
                "card": f.crop((0, 0, f.width, int(f.width * 1.02))), "card_kind": "photo", "cta": svc["cta"],
                "end_vo": "Scan the code to get started.", "fine": "",
                "tags": [t.lstrip("#") for t in svc.get("tags", ["#hsw365"])]}
    card = Image.open(hero_p).convert("RGBA") if os.path.exists(hero_p) else None
    return {"name": svc["name"], "price": svc["price"], "link": svc["link"], "accent": svc["accent"], "card": card,
            "card_kind": "hero", "cta": svc["cta"], "end_vo": "Scan the code to get started.", "fine": "",
            "tags": [t.lstrip("#") for t in svc.get("tags", ["#hsw365"])]}


# ---------------------------------------------------------------- photos
def stand_in(amb, i, out):
    """Offline layout stand-in: soft colour field with a head-and-shoulders silhouette."""
    rng = np.random.default_rng(amb["seed"] + i)
    im = Image.new("RGB", (W, 1920), tuple(int(v) for v in rng.integers(40, 120, 3)))
    d = ImageDraw.Draw(im)
    d.ellipse((330, 420, 750, 900), fill=(205, 170, 140))
    d.rounded_rectangle((180, 900, 900, 1920), 300, fill=(60, 60, 70))
    im.filter(ImageFilter.GaussianBlur(4)).save(out, "JPEG", quality=90)
    return out


def photo(cfg, amb, prompt, seed, out):
    if OFFLINE:
        return stand_in(amb, seed % 7, out), "offline"
    fresh = not os.path.exists(out)
    p, src = sb.generate(f"{amb['who']}, {prompt}, {cfg['photo_look']}", seed, W, 1920, out)
    if p and fresh and src == "pollinations" and not os.environ.get("POLLINATIONS_TOKEN"):
        import trailer_job
        trailer_job.clean(p)  # free tier stamps a small watermark on the bottom edge: crop it off
    return (p, src) if p else (stand_in(amb, seed % 7, out), "failed")


def cast_sheet(cfg, ids):
    os.makedirs(os.path.join(OUT, "cast"), exist_ok=True)
    os.makedirs(os.path.join(WORK, "cast"), exist_ok=True)
    for aid in ids:
        amb = cfg["cast"][aid]
        dst = os.path.join(OUT, "cast", f"{aid}.jpg")
        stamp = os.path.join(OUT, "cast", f"{aid}.rev")
        rev = str(cfg.get("rev", 1)) + ":" + amb["who"]
        if os.path.exists(dst) and not OFFLINE and os.path.exists(stamp) and open(stamp).read() == rev:
            continue
        p, src = photo(cfg, amb, "friendly natural portrait looking into the camera, head and shoulders, "
                                 "plain warm light grey wall", amb["seed"], os.path.join(WORK, "cast", f"{aid}.jpg"))
        Image.open(p).convert("RGB").resize((540, 960), Image.LANCZOS).save(dst, "JPEG", quality=88)
        open(stamp, "w").write(rev)
        print(f"[ambassadors] cast {aid}: {src}")


def cover(im, w, h, focus_y=0.38):
    s = max(w / im.width, h / im.height)
    im = im.resize((int(im.width * s + .5), int(im.height * s + .5)), Image.LANCZOS)
    x = (im.width - w) // 2
    y = int(max(0, min(im.height - h, im.height * focus_y - h * focus_y)))
    return im.crop((x, y, x + w, y + h))


# ---------------------------------------------------------------- overlays
def handle_bar(amb, avatar, h=86):
    """Top bar like a creator post: round avatar, name, 'AI brand ambassador · HSW365', logo at right."""
    bar = Image.new("RGBA", (W, h + 40), (0, 0, 0, 0))
    sh = Image.new("RGBA", bar.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rectangle((0, 0, W, h), fill=(0, 0, 0, 90))
    bar.alpha_composite(blur_glow(sh, 26))
    av = ImageOps.fit(avatar.convert("RGB"), (h - 14, h - 14), centering=(0.5, 0.3))
    m = Image.new("L", av.size, 0)
    ImageDraw.Draw(m).ellipse((0, 0, av.width - 1, av.height - 1), fill=255)
    ring = Image.new("RGBA", (h, h), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse((0, 0, h - 1, h - 1), fill=(255, 255, 255, 235))
    ring.paste(av, (7, 7), m)
    bar.alpha_composite(ring, (40, 20))
    d = ImageDraw.Draw(bar)
    x = 40 + h + 18
    d.text((x, 20 + h * 0.30), amb["name"].lower() + ".hsw365", font=font("bold", 36), fill=(255, 255, 255, 255),
           anchor="lm", stroke_width=2, stroke_fill=(0, 0, 0, 120))
    tag = "AI brand ambassador  ·  HSW365 Media"
    d.text((x, 20 + h * 0.74), tag, font=font("semi", 26), fill=(255, 255, 255, 220), anchor="lm",
           stroke_width=2, stroke_fill=(0, 0, 0, 110))
    lt = sb.logo_tile(h - 18)
    bar.alpha_composite(lt, (W - 40 - lt.width, 20 + (h - lt.height) // 2))
    return bar


def hook_boxes(text, maxw=900, size=58):
    """TikTok-style hook: each line on its own white rounded box, black bold text."""
    f = font("bold", size)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if probe.textlength(t, font=f) > maxw - 60 and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    lines.append(cur)
    if len(lines) == 2:  # balance two lines so no word sits alone
        best = None
        for k in range(1, len(words)):
            a, b = " ".join(words[:k]), " ".join(words[k:])
            wa, wb = probe.textlength(a, font=f), probe.textlength(b, font=f)
            if max(wa, wb) <= maxw - 60 and (best is None or abs(wa - wb) < best[0]):
                best = (abs(wa - wb), [a, b])
        lines = best[1] if best else lines
    lh = int(size * 1.42)
    im = Image.new("RGBA", (W, lh * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    for i, ln in enumerate(lines):
        tw = probe.textlength(ln, font=f)
        x0, y0 = (W - tw) / 2 - 26, 16 + i * lh
        d.rounded_rectangle((x0, y0, x0 + tw + 52, y0 + lh - 6), 18, fill=(255, 255, 255, 250))
        d.text((W / 2, y0 + (lh - 6) / 2), ln, font=f, fill=(12, 12, 14, 255), anchor="mm")
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sh.paste((0, 0, 0, 110), (0, 0), im.split()[3])
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.alpha_composite(blur_glow(sh, 14), (0, 6))
    out.alpha_composite(im)
    return out


def subtitle(text, size=54):
    f = font("black", size)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    tw = probe.textlength(text, font=f)
    if tw > W - 120:
        f = sb.fit_font(probe, text, "black", W - 120, size, 34)
    im = Image.new("RGBA", (W, size + 50), (0, 0, 0, 0))
    ImageDraw.Draw(im).text((W / 2, (size + 50) / 2), text, font=f, fill=(255, 255, 255, 255), anchor="mm",
                            stroke_width=6, stroke_fill=(0, 0, 0, 230))
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    sh.paste((0, 0, 0, 120), (0, 0), im.split()[3])
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    out.alpha_composite(blur_glow(sh, 10))
    out.alpha_composite(im)
    return out


def chunks(line, n=4):
    w = line.split()
    out, cur = [], []
    for wd in w:
        cur.append(wd)
        if len(cur) >= n or wd.endswith((".", ",", "?", "!")) and len(cur) >= 2:
            out.append(" ".join(cur))
            cur = []
    if cur:
        if out and len(cur) == 1:
            out[-1] += " " + cur[0]
        else:
            out.append(" ".join(cur))
    return out


def product_card(item, width=560):
    """The real thing being sold: store photo (or service hero) on a white card, name and price under it."""
    a1, a2 = item["accent"]
    pad = 22
    img_w = width - 2 * pad
    card_h = img_w + 150
    cv = Image.new("RGBA", (width, card_h), (0, 0, 0, 0))
    cv.paste(Image.new("RGBA", cv.size, (255, 255, 255, 255)), (0, 0), rounded_mask(width, card_h, 40))
    src = item.get("card")
    if src is not None and item["card_kind"] == "photo":
        ph = ImageOps.fit(src.convert("RGB"), (img_w, img_w), centering=(0.5, 0.5))
        cv.paste(ph, (pad, pad), rounded_mask(img_w, img_w, 26))
    else:
        hx = lambda c: "#%02x%02x%02x" % c[:3]
        bg = sb.hgrad(img_w, img_w, hx(sb.mix("#0b0d14", a1, .22)), hx(sb.mix("#0b0d14", a2, .15)))
        bgc = Image.new("RGBA", (img_w, img_w), (0, 0, 0, 0))
        bgc.paste(bg, (0, 0), rounded_mask(img_w, img_w, 26))
        if src is not None:
            hero = src.copy()
            hero.thumbnail((int(img_w * .92), int(img_w * .92)), Image.LANCZOS)
            bgc.alpha_composite(hero, ((img_w - hero.width) // 2, (img_w - hero.height) // 2))
        cv.alpha_composite(bgc, (pad, pad))
    d = ImageDraw.Draw(cv)
    f1 = sb.fit_font(d, item["name"], "black", width - 2 * pad - 10, 44, 24)
    d.text((width / 2, pad + img_w + 46), item["name"], font=f1, fill=(12, 12, 14, 255), anchor="mm")
    price = item["price"]
    f2 = sb.fit_font(d, price, "bold", width - 2 * pad - 60, 34, 20)
    pw = d.textlength(price, font=f2) + 48
    sb.pill(cv, ((width - pw) / 2, pad + img_w + 80, (width + pw) / 2, pad + img_w + 128), a1, a2)
    d.text((width / 2, pad + img_w + 104), price, font=f2, fill=sb.ink_on(rgb(a1)), anchor="mm")
    out = Image.new("RGBA", (width + 80, card_h + 80), (0, 0, 0, 0))
    sh = Image.new("RGBA", out.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle((40, 54, 40 + width, 54 + card_h), 40, fill=(0, 0, 0, 150))
    out.alpha_composite(blur_glow(sh, 24))
    out.alpha_composite(cv, (40, 40))
    return out


def chip_row(chips, accent, y_w=W):
    f = font("bold", 36)
    probe = ImageDraw.Draw(Image.new("RGBA", (8, 8)))
    items = []
    for c in chips:
        tw = probe.textlength(c, font=f)
        im = Image.new("RGBA", (int(tw + 92), 74), (0, 0, 0, 0))
        ImageDraw.Draw(im).rounded_rectangle((0, 0, im.width - 1, 73), 37, fill=(12, 12, 16, 215),
                                             outline=rgb(accent, 255), width=3)
        ImageDraw.Draw(im).ellipse((24, 28, 42, 46), fill=rgb(accent))
        ImageDraw.Draw(im).text((56, 37), c, font=f, fill=(255, 255, 255, 255), anchor="lm")
        items.append(im)
    return items


def shade(cv, top=0.0, bottom=0.55):
    """Darken the bottom (and a little of the top) so text and cards read on any photo."""
    h = cv.height
    a = np.zeros((h, 1), np.float32)
    y = np.arange(h)[:, None] / h
    a += np.clip((y - (1 - bottom)) / bottom, 0, 1) ** 1.6 * 200
    a += np.clip((0.16 - y) / 0.16, 0, 1) * 90
    lay = Image.fromarray(np.repeat(a, cv.width, 1).astype(np.uint8), "L")
    blk = Image.new("RGBA", cv.size, (0, 0, 0, 255))
    blk.putalpha(lay)
    cv.alpha_composite(blk)


def static_ad(ad, amb, item, photo_path, avatar, kind):
    w, h = sb.SIZES[kind]
    cv = cover(Image.open(photo_path).convert("RGB"), w, h, 0.30).convert("RGBA")
    shade(cv, bottom=0.62 if kind == "story" else 0.7)
    cv.alpha_composite(handle_bar(amb, avatar), (0, 26))
    hk = hook_boxes(ad["hook"], size=56 if kind == "story" else 50)
    cv.alpha_composite(hk, (0, 170 if kind == "story" else 140))
    bar_h = 220 if kind == "story" else 200
    bar_y0 = h - bar_h - 44
    card = product_card(item, 520 if kind == "story" else 400)
    cx = (W - card.width) // 2 if kind == "story" else W - card.width + 10
    cy = bar_y0 - card.height + (10 if kind == "story" else 30)
    cv.alpha_composite(card, (cx, cy))
    sb.bottom_bar(cv, item, bar_y0, bar_y0 + bar_h)
    d = ImageDraw.Draw(cv)
    fine = ("AI-generated ambassador. " + item["fine"]).strip()
    d.text((W / 2, h - 22), fine, font=font("semi", 20), fill=(255, 255, 255, 170), anchor="mm")
    return cv.convert("RGB")


# ---------------------------------------------------------------- reel
def save(im, path):
    im.save(path)
    return path


def scene_seg(still, dur, overlays, out, shake=True, zoom_in=True):
    """One shot: handheld drift on a phone photo, light grade and grain, then timed overlays.
    overlays: list of (png_path, x_expr, y_expr, t0, t1)."""
    nf = int(dur * FPS)
    z = "min(1.06+0.0009*on,1.16)" if zoom_in else "max(1.16-0.0009*on,1.06)"
    sx = "iw/2-(iw/zoom/2)+sin(on/7)*7+sin(on/23)*5" if shake else "iw/2-(iw/zoom/2)"
    sy = "ih/2-(ih/zoom/2)+cos(on/9)*6+sin(on/31)*4" if shake else "ih/2-(ih/zoom/2)"
    flt = [f"[0:v]scale=1296:2304,zoompan=z='{z}':x='{sx}':y='{sy}':d={nf}:s=1080x1920:fps={FPS},"
           f"eq=contrast=1.04:saturation=1.05,noise=alls=5:allf=t,vignette=PI/6[bg]"]
    last = "bg"
    cmd = ["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.3f}", "-i", still]
    for j, (png, x, y, t0, t1) in enumerate(overlays):
        cmd += ["-loop", "1", "-t", f"{dur:.3f}", "-i", png]
        flt.append(f"[{last}][{j + 1}:v]overlay=x='{x}':y='{y}':enable='between(t,{t0:.3f},{t1:.3f})'[o{j}]")
        last = f"o{j}"
    cmd += ["-filter_complex", ";".join(flt), "-map", f"[{last}]", "-t", f"{dur:.3f}", "-r", str(FPS),
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p", out]
    sb.run(cmd)
    return out


def reel(cfg, ad, amb, item, stills, avatar, endcard, workdir, out_path):
    import narrator
    lines = ad["lines"] + [item["end_vo"]]
    vodir = os.path.join(workdir, "vo")
    os.environ["IRUN_NARRATOR_BLEND"] = amb["voice"]
    os.environ["IRUN_NARRATOR"] = "kokoro"
    os.environ.setdefault("IRUN_NARRATOR_SPEED", "1.0")
    have_vo = True
    try:
        if OFFLINE:
            raise RuntimeError("offline")
        narrator.main(vodir, lines)
    except Exception as e:
        print(f"[ambassadors] narrator unavailable ({e}); music only")
        have_vo = False
    vos = [sb.pcm(os.path.join(vodir, f"vo{i + 1}.wav")) if have_vo else np.zeros(int(2.6 * SR), np.float32)
           for i in range(len(lines))]
    lead = 0.18
    durs = [max(2.8, len(v) / SR + lead + 0.35) for v in vos[:-1]] + [max(4.0, len(vos[-1]) / SR + 1.8)]
    hb = save(handle_bar(amb, avatar), os.path.join(workdir, "handle.png"))
    segs = []
    for i in range(3):
        dur, vlen = durs[i], len(vos[i]) / SR
        ov = [(hb, "0", "26", 0, dur + 1)]
        if i == 0:
            ov.append((save(hook_boxes(ad["hook"]), os.path.join(workdir, "hook.png")), "0", "190", 0, dur + 1))
        if i == 1:  # the real product / service card pops up from below
            card = save(product_card(item, 600), os.path.join(workdir, "card.png"))
            ov.append((card, "(W-w)/2", "if(lt(t,0.45),H*0.36+(0.45-t)*900,H*0.36)", 0.25, dur + 1))
        if i == 2:  # benefit chips land one by one
            for k, ch in enumerate(chip_row(ad["chips"], item["accent"][0])):
                p = save(ch, os.path.join(workdir, f"chip{k}.png"))
                ov.append((p, "(W-w)/2", str(1080 + k * 96), 0.3 + k * 0.45, dur + 1))
        parts = chunks(ad["lines"][i])
        words = [len(p.split()) for p in parts]
        span = max(vlen, 1.2)
        t = lead
        for k, (p, nw) in enumerate(zip(parts, words)):
            d = span * nw / sum(words)
            sp = save(subtitle(p), os.path.join(workdir, f"sub{i}_{k}.png"))
            y = "1440" if i != 1 else "1560"
            ov.append((sp, "0", y, t, t + d if k < len(parts) - 1 else dur + 1))
            t += d
        segs.append(scene_seg(stills[i], dur, ov, os.path.join(workdir, f"seg{i}.mp4"), zoom_in=i != 1))
    dur = durs[-1]
    nf = int(dur * FPS)
    seg = os.path.join(workdir, "seg_end.mp4")
    flash = item["accent"][0].lstrip("#")
    sb.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", f"{dur:.3f}", "-i", endcard,
            "-f", "lavfi", "-t", f"{dur:.3f}", "-i", f"color=c=0x{flash}:s=1080x1920:r={FPS}",
            "-filter_complex", f"[0:v]scale=1188:2112,zoompan=z='min(1+0.0006*on,1.05)':x='iw/2-(iw/zoom/2)':"
                               f"y='ih/2-(ih/zoom/2)':d={nf}:s=1080x1920:fps={FPS}[e];"
                               f"[1:v]format=rgba,fade=t=out:st=0:d=0.22:alpha=1[f];[e][f]overlay[v]",
            "-map", "[v]", "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
            "-pix_fmt", "yuv420p", seg])
    segs.append(seg)
    lst = os.path.join(workdir, "list.txt")
    with open(lst, "w") as f:
        f.write("".join(f"file '{s}'\n" for s in segs))
    silent = os.path.join(workdir, "silent.mp4")
    sb.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", silent])
    total = sum(durs)
    voice = np.zeros(int((total + 1) * SR), np.float32)
    t = 0.0
    for v, dd in zip(vos, durs):
        s = int((t + lead) * SR)
        voice[s:s + len(v)] += v[: max(0, len(voice) - s)]
        t += dd
    music = sb.bed(total + 1, seed=amb["seed"], bpm=96)
    env = np.convolve(np.abs(voice), np.ones(int(.25 * SR)) / int(.25 * SR), mode="same")
    duck = 1 - 0.75 * np.clip(env / (env.max() + 1e-6) * 4, 0, 1)
    n = len(music)
    fade = np.minimum(1, np.minimum(np.arange(n) / (0.3 * SR), (n - np.arange(n)) / (1.2 * SR)))
    mixa = voice * 0.95 + music * duck * 0.2 * fade
    wav = os.path.join(workdir, "mix.wav")
    sb.write_wav(wav, mixa / max(1.0, np.abs(mixa).max() / 0.95))
    sb.run(["ffmpeg", "-y", "-v", "error", "-i", silent, "-i", wav, "-map", "0:v", "-map", "1:a", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "160k", "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-shortest",
            "-movflags", "+faststart", out_path])
    return total


# ---------------------------------------------------------------- driver
def caption(ad, amb, item):
    tags = " ".join("#" + t for t in (item["tags"] + ["AIambassador", "hsw365media"]))
    fine = f" {item['fine']}" if item["fine"] else ""
    hook = "POV" + ad["hook"][3:] if ad["hook"].lower().startswith("pov") else ad["hook"][0].upper() + ad["hook"][1:]
    return (f"{hook}\n\n{' '.join(ad['lines'])}\n\n{item['name']}, {item['price']}. "
            f"Scan the QR in the post or tap the link in bio.\n\nPresented by {amb['name']}, an AI-generated HSW365 "
            f"brand ambassador.{fine}\n\n{tags}")


def build(cfg, pcfg, scfg, ad, statics_only=False):
    amb = cfg["cast"][ad["amb"]]
    od, wd = os.path.join(OUT, ad["id"]), os.path.join(WORK, ad["id"])
    os.makedirs(od, exist_ok=True)
    os.makedirs(wd, exist_ok=True)
    item = resolve(ad, pcfg, scfg, wd)
    setting = f"in {ad['setting']}"
    stills, srcs = [], []
    for i, pose in enumerate(cfg["poses"]):
        p, src = photo(cfg, amb, f"{pose}, {setting}", amb["seed"] + i * 3, os.path.join(wd, f"photo{i + 1}.jpg"))
        stills.append(p)
        srcs.append(src)
    avatar = Image.open(os.path.join(OUT, "cast", f"{ad['amb']}.jpg"))
    for kind in sb.SIZES:
        static_ad(ad, amb, item, stills[1], avatar, kind).save(os.path.join(od, f"{kind}.png"), optimize=True)
    info = {"id": ad["id"], "ambassador": amb["name"], "amb": ad["amb"], "name": item["name"], "price": item["price"],
            "link": item["link"], "photos": srcs, "caption": caption(ad, amb, item)}
    print(f"[ambassadors] {ad['id']}: statics done ({amb['name']}, photos {srcs})")
    if not statics_only:
        try:
            secs = reel(cfg, ad, amb, item, stills, avatar, os.path.join(od, "story.png"), wd,
                        os.path.join(od, "reel.mp4"))
            info["reel_seconds"] = round(secs, 1)
            print(f"[ambassadors] {ad['id']}: reel {secs:.1f}s")
        except subprocess.CalledProcessError as e:
            print(f"[ambassadors] {ad['id']}: reel failed: {e.stderr.decode()[-600:] if e.stderr else e}")
    with open(os.path.join(od, "info.json"), "w") as f:
        json.dump(info, f, indent=1)
    return info


def index(cfg, infos):
    cast = "".join(f'<figure><img src="cast/{k}.jpg" alt="{html.escape(v["name"])}"><figcaption>'
                   f'{html.escape(v["name"])}</figcaption></figure>' for k, v in cfg["cast"].items()
                   if os.path.exists(os.path.join(OUT, "cast", f"{k}.jpg")))
    cards = []
    for i in infos:
        vid = (f'<video src="{i["id"]}/reel.mp4" controls playsinline preload="none" poster="{i["id"]}/story.png">'
               f'</video>') if os.path.exists(os.path.join(OUT, i["id"], "reel.mp4")) else ""
        cards.append(f'<section><h2>{html.escape(i["name"])} <small>{html.escape(i["price"])} · presented by '
                     f'{html.escape(i["ambassador"])}</small></h2><div class="row"><img src="{i["id"]}/feed.png" '
                     f'alt="feed ad"><img src="{i["id"]}/story.png" alt="story ad">{vid}</div>'
                     f'<pre>{html.escape(i["caption"])}</pre></section>')
    doc = ("<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content='width=device-width,"
           "initial-scale=1'><meta name=robots content=noindex><title>HSW365 AI brand ambassadors | iRun</title><style>"
           "body{background:#07080c;color:#eee;font:15px/1.5 Inter,system-ui,sans-serif;margin:0;padding:24px}"
           "h1{font-size:22px}section{margin:0 0 40px}h2{font-size:18px}small{color:#9aa;font-weight:500}"
           ".row,.cast{display:flex;gap:14px;overflow-x:auto}.row img,.row video{height:420px;border-radius:14px;"
           "background:#000}.cast img{height:200px;border-radius:12px}figure{margin:0;text-align:center}"
           "pre{white-space:pre-wrap;color:#bbb;max-width:720px}</style><h1>HSW365 AI brand ambassadors</h1>"
           "<p>AI-generated models, labeled as AI on every ad. Built in iRun.</p><div class=cast>" + cast + "</div>"
           + "".join(cards) + "</html>")
    with open(os.path.join(OUT, "index.html"), "w") as f:
        f.write(doc)


def main():
    global OFFLINE
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--statics-only", action="store_true")
    ap.add_argument("--offline", action="store_true")
    a = ap.parse_args()
    OFFLINE = sb.OFFLINE = a.offline
    cfg, pcfg, scfg = load_cfgs()
    todo = [x for x in cfg["ads"] if not a.ids or x["id"] in a.ids]
    cast_sheet(cfg, sorted({x["amb"] for x in todo}))
    for ad in todo:
        try:
            build(cfg, pcfg, scfg, ad, a.statics_only)
        except Exception as e:  # one bad ad (e.g. the store page didn't answer) doesn't stop the rest
            import traceback
            traceback.print_exc()
            print(f"[ambassadors] {ad['id']}: skipped ({e})")
    infos = [json.load(open(p)) for p in (os.path.join(OUT, x["id"], "info.json") for x in cfg["ads"])
             if os.path.exists(p)]
    index(cfg, infos)


if __name__ == "__main__":
    __import__("budget").preflight("ambassadors")  # iRun credit check: no surprise limits before a big job
    main()
