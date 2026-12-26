"""Real moving footage for iRun with free models only. Nothing here can spend money.

Still:   Z-Image-Turbo (Apache-2.0) on its makers' public Hugging Face space.
Motion:  Lightricks LTX-2.5 image-to-video (it also generates sound and speech). LTX-2.x is free for companies
         under $10M a year in revenue.
Both run on the free daily GPU allowance of the account behind HF_TOKEN. When the allowance runs out this raises
Spent: callers keep what they have and the next run carries on.
"""
import json
import os
import shutil

SPACE_VIDEO = os.environ.get("IRUN_FREE_VIDEO_SPACE", "Lightricks/LTX-2.5")
SPACE_IMAGE = os.environ.get("IRUN_FREE_STILL_SPACE", "Tongyi-MAI/Z-Image-Turbo")
MODEL = "ltx-2.5 (free)"
W, H = 832, 1472


class Spent(RuntimeError):
    """Today's free GPU allowance is used up."""


def available():
    return bool(os.environ.get("HF_TOKEN"))


def _client(space):
    from gradio_client import Client
    tok = os.environ["HF_TOKEN"]
    try:
        return Client(space, token=tok, verbose=False)
    except TypeError:  # older gradio_client
        return Client(space, hf_token=tok, verbose=False)


def _call(space, *args, api):
    try:
        return _client(space).predict(*args, api_name=api)
    except Exception as e:  # noqa: BLE001
        if "quota" in str(e).lower():
            raise Spent(str(e)[:200]) from e
        raise


def _save(v, out):
    v = v.get("video") or v.get("path") if isinstance(v, dict) else v
    v = v.get("path") if isinstance(v, dict) else v
    shutil.copy(v, out + ".part")
    os.replace(out + ".part", out)
    return out


def still(prompt, seed, out, wide=False):
    size = "1536x864 ( 16:9 )" if wide else "864x1536 ( 9:16 )"
    r = _call(SPACE_IMAGE, prompt, size, int(seed) % 1_000_000, 8, 3.0, False, [], api="/generate")
    return _save(r[0][0]["image"], out)


def clip(image, prompt, seconds, seed, out, wide=False):
    from gradio_client import handle_file
    w, h = (H, W) if wide else (W, H)
    r = _call(SPACE_VIDEO, prompt, handle_file(image), h, w, float(seconds), int(seed) % 1_000_000,
              "conv", False, False, False, api="/run")
    return _save(r[0], out)


# ---------------------------------------------------------------- turn a queued trailer's still pictures into footage
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DEFAULT_MOTION = ("The scene comes alive with natural, physically believable movement: the person breathes, blinks and "
                  "shifts their weight, hands and fabric move, light and air move in the background. Slow handheld push-in.")
REAL = " Photorealistic live action, stable face and hands, natural motion blur, no morphing, no on-screen text."


def animate_trailer(spec):
    """Make <shot>.mp4 next to every shot picture that has none. Returns (made, still missing)."""
    import cinema_quality as CQ
    import footage
    d = os.path.join(ROOT, spec["shots_dir"])
    made = []
    for name in footage.missing_clips(spec):
        src = next(os.path.join(d, name + e) for e in (".jpg", ".png") if os.path.exists(os.path.join(d, name + e)))
        out = os.path.join(d, name + ".mp4")
        try:
            clip(src, spec.get("motion", {}).get(name, DEFAULT_MOTION) + REAL, 2.5, 365 + len(name), out)
            CQ.inspect_clip(out, 2.0)
        except Spent:
            raise
        except Exception as e:  # noqa: BLE001  a bad clip is thrown away; the ad stays on hold
            print(f"[footage] {name}: rejected {str(e)[:160]}")
            if os.path.exists(out):
                os.remove(out)
            continue
        made.append(name)
        print(f"[footage] {name}: moving")
    return made, footage.missing_clips(spec)


def main():
    import glob
    if not available():
        print("::notice::HF_TOKEN is not saved yet, so no free footage can be made.")
        return
    try:
        for p in sorted(glob.glob(os.path.join(ROOT, "content", "queue", "*.json"))):
            spec = json.load(open(p))
            if spec.get("kind") == "trailer":
                made, left = animate_trailer(spec)
                print(os.path.basename(p), "made", len(made), "left", len(left))
    except Spent as e:
        print(f"::notice::Free allowance used for today; the next run carries on. {e}")


if __name__ == "__main__":
    main()
