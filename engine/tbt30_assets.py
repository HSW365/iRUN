"""Truth Be Told 30s trailer: raw assets, made free in iRun (no paid APIs).

  python engine/tbt30_assets.py content/shots/tbt30

Makes: vo1..vo3.wav (Jesus voice, Chatterbox performed from a deep Kokoro blend), talk1.mp4 / talk3.mp4
(the official portrait lip-synced to lines 1 and 3 with SadTalker + GFPGAN), and phone stills (Pollinations).
"""
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

LINES = [
    "What if you could sit face to face with me... and ask the questions you've been afraid to ask?",
    "Bring your questions. Bring your pain. Bring your doubts. Let us talk.",
    "You have questions. Let's explore the truth together.",
]
PHONES = {
    "phone1": "Black woman in her thirties wearing a grey hooded sweatshirt, sitting on the edge of her bed at night, face softly lit by her smartphone screen, eyes wet, worried, dim bedroom, fully clothed, modest",
    "phone2": "Latino construction worker in his forties sitting in his pickup truck at dawn, looking down at his smartphone, tired thoughtful face, window light",
    "phone3": "elderly white grandmother at a kitchen table with an open Bible, holding a smartphone, warm lamp light, hopeful face",
    "phone4": "young Asian man on a city rooftop at dusk looking at his smartphone, wind in his hair, skyline lights behind him",
    "phone5": "Middle Eastern woman in her twenties in a hijab by a rainy bus window holding a smartphone, reflection on the glass, quiet emotion",
}
try:  # a new cut can change the script and people in config/tbt30.json
    import json as _json
    _cfg = _json.load(open(os.path.join(ROOT, "config", "tbt30.json")))
    LINES = _cfg.get("lines") or LINES
    PHONES = _cfg.get("phones") or PHONES
except Exception:
    pass
LOOK = ("cinematic film still, photoreal, real person, natural skin texture, shallow depth of field, 35mm, warm golden "
        "highlights, deep shadows, vertical composition, fully clothed, modest, no text, no logos, no watermark")


def main(out):
    out = os.path.abspath(out)  # SadTalker runs from its own folder
    os.makedirs(out, exist_ok=True)
    # 1) voice
    os.environ.setdefault("IRUN_NARRATOR_REF", os.path.join(ROOT, "assets", "voice", "tbt_jesus_ref.wav"))
    os.environ.setdefault("IRUN_NARRATOR_BLEND", "am_onyx:0.6,am_fenrir:0.4")
    os.environ.setdefault("IRUN_NARRATOR_TONE", "deep")
    os.environ.setdefault("IRUN_NARRATOR_SPEED", "0.88")
    import narrator
    if not all(os.path.exists(os.path.join(out, f"vo{i}.wav")) for i in (1, 2, 3)):
        narrator.main(out, LINES)
    # 2) stills
    import visuals
    for i, (name, prompt) in enumerate(PHONES.items()):
        p = os.path.join(out, f"{name}.jpg")
        if os.path.exists(p):
            continue
        _, src = visuals.scene_image(f"{prompt}, {LOOK}", "photoreal", 7300 + i * 11, p)
        print(f"[stills] {name}: {src}")
    # 3) lip-sync the official portrait
    import talkingface
    face = os.path.join(out, "portrait_720.jpg")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", os.path.join(out, "portrait.jpg"),
                    "-vf", "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280", face], check=True)
    os.environ["IRUN_FACE_ENHANCE"] = "1"
    for i in (1, 3):
        dst = os.path.join(out, f"talk{i}.mp4")
        if os.path.exists(dst):
            continue
        work = os.path.join(out, f".st{i}")
        os.makedirs(work, exist_ok=True)
        vid = talkingface.lipsync(face, os.path.join(out, f"vo{i}.wav"), work)
        shutil.copy(vid, dst)
        shutil.rmtree(work, ignore_errors=True)
        print(f"[lipsync] talk{i}.mp4 ready")


if __name__ == "__main__":
    main(sys.argv[1])
