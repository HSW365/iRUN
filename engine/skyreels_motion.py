"""Optional local SkyReels-V2 diffusion-forcing motion for iRUN.
Only silent/action/narrated shots use it; dialogue remains with an audio-capable model.
No hosted inference or paid API calls are made by this adapter.
"""
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading

MODEL = "Skywork/SkyReels-V2-DF-14B-540P"
_LOCK = threading.Lock()

def enabled():
    return bool(os.environ.get("IRUN_SKYREELS_DIR"))

def clip(image, prompt, seconds, seed, out):
    root = Path(os.environ["IRUN_SKYREELS_DIR"]).expanduser().resolve()
    script = root / "generate_video_df.py"
    if not script.is_file():
        raise RuntimeError("SkyReels V2 checkout missing generate_video_df.py")
    source = Path(image).resolve(strict=True)
    target = Path(out).resolve()
    fps = 24
    frames = max(97, 4 * math.ceil((math.ceil(float(seconds) * fps) - 1) / 4) + 1)
    # Upstream joins result/ with outdir; an absolute temp dir isolates concurrent runs.
    with _LOCK, tempfile.TemporaryDirectory(prefix="irun-skyreels-") as tmp:
        args = [os.environ.get("IRUN_SKYREELS_PYTHON", sys.executable), str(script),
                "--model_id", MODEL, "--resolution", "540P", "--image", str(source),
                "--prompt", prompt, "--seed", str(int(seed) % 4294967294),
                "--fps", str(fps), "--ar_step", "0", "--base_num_frames", "97",
                "--num_frames", str(frames), "--overlap_history", "17",
                "--addnoise_condition", "20", "--offload", "--teacache",
                "--use_ret_steps", "--teacache_thresh", "0.3",
                "--outdir", tmp]
        subprocess.run(args, cwd=root, check=True,
                       timeout=int(os.environ.get("IRUN_SKYREELS_TIMEOUT", "7200")))
        files = list(Path(tmp).glob("*.mp4"))
        if len(files) != 1 or files[0].stat().st_size < 1024:
            raise RuntimeError("SkyReels did not produce exactly one usable MP4")
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_suffix(target.suffix + ".part")
        try:
            shutil.copyfile(files[0], part)
            os.replace(part, target)
        finally:
            part.unlink(missing_ok=True)
    return str(target)
