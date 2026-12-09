"""iRun Photoshoot: GIO-style AI photo studio. One photo of you (or someone who said yes) in, finished photos out.

Modes: headshot, outfit, background, hairstyle, retouch, holiday, custom.
Engine: image-to-image edit (Pollinations "kontext", free tier; POLLINATIONS_TOKEN uses the keyed endpoint) so the
same person stays in the shot, then a light finish (autocontrast, gentle sharpen) with Pillow.
Never used on a photo without consent: the job runner refuses it.
"""
import io
import os
import time
import urllib.parse

import requests
from PIL import Image, ImageEnhance, ImageFilter, ImageOps

KEEP = ("Keep the exact same person: same face, same features, same skin tone, same expression and the same age. "
        "Photorealistic, natural skin texture, sharp focus, no text, no watermark. ")
PRESETS = {
    "headshot": {
        "corporate": "Professional corporate headshot, tailored navy blazer, crisp white shirt, soft studio key light, clean light-grey backdrop, shoulders-up framing.",
        "linkedin": "Warm LinkedIn profile photo, smart business casual, friendly confident look, softly blurred modern office behind.",
        "creative": "Creative-industry portrait, dark textured jacket, dramatic soft side light, deep charcoal backdrop.",
        "editorial": "Editorial magazine portrait, cinematic color grade, shallow depth of field, golden hour rim light.",
        "street": "Street style portrait on a city sidewalk at dusk, natural light, shallow depth of field.",
        "dating": "Warm natural portrait outdoors in soft afternoon light, relaxed genuine smile, casual style.",
    },
    "outfit": {
        "suit": "Change the clothing to a sharp tailored dark suit with a white shirt.",
        "streetwear": "Change the clothing to premium streetwear: an oversized black hoodie and a gold chain.",
        "leather": "Change the clothing to a black leather jacket over a plain tee.",
        "athletic": "Change the clothing to a fitted athletic performance jacket.",
        "formal": "Change the clothing to formal evening wear.",
        "army": "Change the clothing to a pressed U.S. Army dress uniform.",
    },
    "background": {
        "studio": "Replace only the background with a seamless soft grey photo studio backdrop.",
        "city": "Replace only the background with a New York City street at golden hour, softly blurred.",
        "beach": "Replace only the background with a calm sunlit beach, softly blurred.",
        "office": "Replace only the background with a bright modern office, softly blurred.",
        "night": "Replace only the background with neon city lights at night, softly blurred.",
        "stage": "Replace only the background with a concert stage with warm spotlights and haze.",
    },
    "hairstyle": {
        "fade": "Change only the hairstyle to a clean low skin fade with a sharp lineup.",
        "braids": "Change only the hairstyle to neat cornrow braids.",
        "waves": "Change only the hairstyle to long soft glossy waves.",
        "bob": "Change only the hairstyle to a sleek chin-length bob.",
        "buzz": "Change only the hairstyle to a short buzz cut.",
        "curls": "Change only the hairstyle to defined natural curls.",
    },
    "retouch": {
        "fresh": "Retouch: remove under-eye bags and dark circles, even out the skin, keep natural texture, brighten the eyes slightly. Change nothing else.",
        "glow": "Retouch: even skin tone, soft healthy glow, tidy flyaway hair, keep natural texture. Change nothing else.",
        "sharp": "Enhance: restore detail, fix lighting and color so it looks like a pro camera shot. Change nothing else.",
    },
    "holiday": {
        "snow": "Place the person in a frosty snowy winter wonderland with soft falling snow, a cozy knit sweater.",
        "tree": "Place the person beside a warmly lit Christmas tree, festive sweater, cozy glow.",
        "newyear": "Place the person at a New Year's Eve party, gold confetti, sparkling lights.",
    },
}
SUFFIX = {"headshot": " This is a headshot.", "outfit": "", "background": "", "hairstyle": "", "retouch": "", "holiday": "", "custom": ""}


def prompt_for(mode, choice):
    if mode == "custom":
        body = (choice or "").strip()[:120]
        if len(body) < 5:
            raise ValueError("custom edit needs a description")
        return KEEP + body
    table = PRESETS[mode]
    body = table.get(choice or "") or next(iter(table.values()))
    return KEEP + body + SUFFIX.get(mode, "")


def _edit(src_url, prompt, seed):
    q = urllib.parse.quote(prompt, safe="")
    token = os.environ.get("POLLINATIONS_TOKEN")
    params = {"seed": seed, "model": os.environ.get("IRUN_REF_MODEL", "kontext"), "image": src_url}
    if token:
        r = requests.get(f"https://gen.pollinations.ai/image/{q}", params=params,
                         headers={"Authorization": "Bearer " + token}, timeout=180)
    else:
        params.update({"nologo": "true", "private": "true"})
        r = requests.get(f"https://image.pollinations.ai/prompt/{q}", params=params, timeout=150)
    r.raise_for_status()
    im = Image.open(io.BytesIO(r.content))
    im.load()
    if min(im.size) < 256:
        raise RuntimeError("result too small")
    return im.convert("RGB")


def finish(im):
    im = ImageOps.autocontrast(im, cutoff=0.4)
    im = ImageEnhance.Contrast(im).enhance(1.04)
    return im.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=3))


def make(src_url, mode, choice, seed, out_dir, variants=2, tries=5):
    """Return a list of saved JPEG paths. Raises RuntimeError if no variant could be made."""
    prompt = prompt_for(mode, choice)
    os.makedirs(out_dir, exist_ok=True)
    paths, err = [], None
    for v in range(variants):
        for k in range(tries):
            try:
                im = finish(_edit(src_url, prompt, seed + v * 101 + k))
                p = os.path.join(out_dir, f"photo-{v + 1}.jpg")
                im.save(p, "JPEG", quality=94)
                paths.append(p)
                break
            except Exception as e:  # rate limit / timeout: wait and retry
                err = e
                time.sleep([10, 20, 35, 45, 60][min(k, 4)])
    if not paths:
        raise RuntimeError(f"no photo made: {err}")
    return paths
