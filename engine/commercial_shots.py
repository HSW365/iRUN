"""Live-action shots for iRun cinematic commercials (engine/commercial.py). Free generators only, never posts.

  python engine/commercial_shots.py calltwin        make whatever shots are still missing

Still: Pollinations models that run on free pollen. Motion: Lightricks' public LTX-2.5 space on Hugging Face, using the
account's free GPU allowance (HF_TOKEN). LTX-2.x is free commercially for companies under $10M a year in revenue.
When the allowance is spent it stops, keeps what it has, and the next run carries on. No paid fallback.
Output: content/commercials/<id>/<shot>.jpg + <shot>.mp4, status in shots.json.
"""
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DIR = os.path.join(HERE, "..", "content", "commercials")
STILLS = ["microsoft/mai-image-2.7", "microsoft/mai-image-2.7-flash", "tongyi-mai/z-image-turbo"]  # none is paid_only
W, H = 832, 1472


class Spent(RuntimeError):
    pass


def still_hf(prompt, seed, out):
    """Z-Image-Turbo (Apache-2.0) on its makers' public space: sharp, full-size stills. Uses the same free allowance."""
    from gradio_client import Client
    try:
        c = Client("Tongyi-MAI/Z-Image-Turbo", token=os.environ["HF_TOKEN"], verbose=False)
    except TypeError:
        c = Client("Tongyi-MAI/Z-Image-Turbo", hf_token=os.environ["HF_TOKEN"], verbose=False)
    g = c.predict(prompt, "864x1536 ( 9:16 )", seed, 8, 3.0, False, [], api_name="/generate")[0][0]["image"]
    shutil.copy(g["path"] if isinstance(g, dict) else g, out)


def still(prompt, seed, out):
    import movie as M
    if os.environ.get("HF_TOKEN"):
        try:
            still_hf(prompt, seed, out)
            return "z-image-turbo"
        except Exception as e:  # noqa: BLE001
            print("[shots] z-image", str(e)[:200], flush=True)
    if not M.FREE:
        for m in STILLS:
            try:
                M.media_job("image", prompt, {"model": m, "width": W, "height": H, "seed": seed}, out, timeout=240)
                return m
            except Exception as e:  # noqa: BLE001
                print("[shots]", m, str(e)[:200], flush=True)
    M.free_image(prompt, W, H, seed, out)
    return "flux (free)"


def motion(img, prompt, seed, out):
    from gradio_client import Client, handle_file
    tok = os.environ.get("HF_TOKEN") or None
    try:
        try:
            c = Client("Lightricks/LTX-2.5", token=tok, verbose=False)
        except TypeError:
            c = Client("Lightricks/LTX-2.5", hf_token=tok, verbose=False)
        r = c.predict(prompt, handle_file(img), H, W, 2.0, seed, "conv", False, False, False, api_name="/run")
    except Exception as e:  # noqa: BLE001
        if "quota" in str(e).lower() or "limit" in str(e).lower():
            raise Spent(str(e)[:260]) from e
        raise
    v = r[0]["video"] if isinstance(r[0], dict) else r[0]
    shutil.copy(v, out)


def main(cid):
    from PIL import Image, ImageOps
    spec = json.load(open(os.path.join(DIR, cid + ".json")))
    d = os.path.join(DIR, cid)
    os.makedirs(d, exist_ok=True)
    rep, spent = {}, None
    for s in spec["shots"]:
        jpg, mp4 = os.path.join(d, s["id"] + ".jpg"), os.path.join(d, s["id"] + ".mp4")
        row = rep.setdefault(s["id"], {})
        try:
            if not os.path.exists(jpg):
                raw = jpg + ".raw"
                row["still"] = still(s["still"].format(**spec["cast"]) + ". " + spec["look"], s["seed"], raw)
                im = Image.open(raw).convert("RGB")
                row["size"] = im.size
                ImageOps.fit(im, (W, H), Image.LANCZOS).save(jpg, quality=95)
                for x in (raw, raw + ".url"):
                    if os.path.exists(x):
                        os.remove(x)
            if not os.path.exists(mp4) and not spent:
                motion(jpg, s["motion"] + " Photorealistic live action, stable faces and hands, natural motion blur.", s["seed"], mp4)
        except Spent as e:
            spent = str(e)
        except Exception as e:  # noqa: BLE001
            row["error"] = str(e)[:300]
        row["clip"] = os.path.exists(mp4)
        print("[shots]", s["id"], row, flush=True)
    json.dump({"hf_token": bool(os.environ.get("HF_TOKEN")), "pollinations_token": bool(os.environ.get("POLLINATIONS_TOKEN")),
               "shots": rep, "allowance": spent or "ok"}, open(os.path.join(d, "shots.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
