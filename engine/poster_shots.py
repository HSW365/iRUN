"""Turn one real campaign photo/poster into the 1080x1920 shots a trailer spec cuts between.

The trailer engine (engine/trailer.py) only needs stills in spec["shots_dir"]; this makes them from the owner's
own image instead of generated pictures, so the ad stays true to the photo he sent.

Spec block:
  "poster": {
    "src": "content/posters/<file>.jpg",
    "fix_title": {"box": [x0, y0, x1, y1], "words": ["SECURED", "365"], "colors": ["#ffffff", "#38bdf8"]},
    "shots": {"<name>": {"box": [x0, y0, x1, y1]} | {"full": true}}
  }
  bg    optional crop used for the blurred backdrop instead of the crop itself
  box   crop on the source image; it is fitted into 9:16 over a blurred, darkened copy of itself
  full  the whole image on that backdrop (with the fixed title)

  python engine/poster_shots.py content/ads/<slug>.json
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
W, H = 1080, 1920
FONT = os.path.join(ROOT, "assets", "fonts", "Inter-ExtraBold.otf")


def hexrgb(h):
    h = h.lstrip("#"); return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def fix_title(im, ft):
    """Cover the image's own wordmark with a soft blur and set the right product name in its place."""
    x0, y0, x1, y1 = ft["box"]; im = im.copy()
    region = im.crop((x0, y0, x1, y1)).filter(ImageFilter.GaussianBlur(34))
    region = ImageEnhance.Brightness(region).enhance(0.55)
    mask = Image.new("L", region.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((18, 10, region.width - 18, region.height - 10), radius=60, fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(16))
    im.paste(region, (x0, y0), mask)
    words = ft["words"]; cols = [hexrgb(c) for c in ft.get("colors", ["#ffffff", "#38bdf8"])]
    bw, bh = x1 - x0, y1 - y0
    size = int(bh * 0.78)
    while True:
        f = ImageFont.truetype(FONT, size)
        tw = sum(f.getlength(w) for w in words)
        if tw < bw * 0.9 or size < 20:
            break
        size -= 4
    pad = 60
    lay = Image.new("RGBA", (int(tw) + 2 * pad, size + 2 * pad), (0, 0, 0, 0)); d = ImageDraw.Draw(lay)
    x = pad
    for w, c in zip(words, cols):
        d.text((x, pad - size * 0.12), w, font=f, fill=c + (255,)); x += f.getlength(w)
    # italic lean like the original wordmark
    k = 0.18
    lay = lay.transform(lay.size, Image.AFFINE, (1, k, -k * lay.height / 2, 0, 1, 0), Image.BICUBIC)
    glow = Image.new("RGBA", lay.size, hexrgb(ft.get("glow", "#3b82f6")) + (0,))
    glow.putalpha(lay.getchannel("A").filter(ImageFilter.GaussianBlur(22)).point(lambda v: int(v * 0.85)))
    shadow = Image.new("RGBA", lay.size, (0, 0, 0, 0)); shadow.putalpha(lay.getchannel("A").filter(ImageFilter.GaussianBlur(8)).point(lambda v: int(v * 0.7)))
    px = x0 + (bw - lay.width) // 2; py = y0 + (bh - lay.height) // 2
    base = im.convert("RGBA")
    base.alpha_composite(shadow, (px + 4, py + 8)); base.alpha_composite(glow, (px, py)); base.alpha_composite(lay, (px, py))
    return base.convert("RGB")


def fit(crop, bgsrc=None):
    """Fit a crop into 1080x1920: sharp image centred, blurred dark copy of itself (or of bgsrc) behind."""
    bg = (bgsrc or crop).copy(); s = max(W / bg.width, H / bg.height)
    bg = bg.resize((int(bg.width * s) + 1, int(bg.height * s) + 1), Image.LANCZOS)
    bg = bg.crop(((bg.width - W) // 2, (bg.height - H) // 2, (bg.width - W) // 2 + W, (bg.height - H) // 2 + H))
    bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(40))).enhance(0.42)
    s = min(W / crop.width, H / crop.height)
    fg = crop.resize((int(crop.width * s), int(crop.height * s)), Image.LANCZOS)
    if s > 1.4:
        fg = fg.filter(ImageFilter.UnsharpMask(radius=2.2, percent=120, threshold=2))
    out = bg.copy()
    if fg.height < H - 4:   # feather the top and bottom edges into the backdrop
        m = Image.new("L", fg.size, 255); md = ImageDraw.Draw(m); e = 90
        for i in range(e):
            a = int(255 * i / e); md.line((0, i, fg.width, i), fill=a); md.line((0, fg.height - 1 - i, fg.width, fg.height - 1 - i), fill=a)
        out.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2), m)
    else:
        out.paste(fg, ((W - fg.width) // 2, (H - fg.height) // 2))
    return out


def build(spec):
    p = spec["poster"]
    src = Image.open(os.path.join(ROOT, p["src"])).convert("RGB")
    if p.get("fix_title"):
        src = fix_title(src, p["fix_title"])
    d = os.path.join(ROOT, spec["shots_dir"]); os.makedirs(d, exist_ok=True)
    for name, c in p["shots"].items():
        crop = src if c.get("full") else src.crop(tuple(c["box"]))
        bgs = src.crop(tuple(c["bg"])) if c.get("bg") else None
        fit(crop, bgs).save(os.path.join(d, f"{name}.jpg"), quality=94)
        print(f"[poster] {name}")


if __name__ == "__main__":
    build(json.load(open(sys.argv[1])))
