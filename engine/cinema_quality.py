"""Shared cinematic direction and measurable pre-publish media checks.

No provider calls: enabling the quality gate never buys credits or changes a model.
The gate detects technical failures, not artistic merit, identity, or phoneme accuracy.
"""
import json
import math
import os
import re
import subprocess


class CinemaQualityError(RuntimeError):
    """A deliverable failed the cinema quality gate."""


def enabled(value=None):
    if value is None:
        value = os.environ.get("IRUN_CINEMA_QUALITY", "0")
    return str(value).strip().lower() in {"1", "true", "cinema"}


def direction(prompt, *, talking=False, performance=False, still=False):
    """Preserve creative intent; enrich rather than impose a specific film's aesthetic."""
    detail = (" Live-action realism: accurate anatomy, realistic skin and hair texture, physically plausible "
              "light and shadows, controlled highlights, natural depth of field and coherent perspective. "
              "Maintain the established character identity, wardrobe, props, location geometry, lighting direction "
              "and screen direction across shots. Preserve the requested framing and style; no text or watermarks.")
    if not still:
        detail += (" Show continuous, physically plausible subject and environment motion, stable faces and hands, "
                   "natural micro-expressions and eyelines, realistic motion blur, deliberate camera movement. "
                   "No morphing, flicker, jump cuts within a shot, rubbery motion or still-image slideshow.")
    if talking or performance:
        detail += (" The speaking or performing subject's mouth must stay visible with natural jaw and cheek "
                   "movement, accurate phoneme timing, no extra words or unintended speakers.")
    if talking:
        detail += " Clean intelligible dialogue, natural room ambience, no competing music."
    return prompt + detail


def _run(*args, binary="ffmpeg", text=True):
    try:
        return subprocess.run([binary, *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              check=True, timeout=120, text=text)
    except (OSError, subprocess.SubprocessError) as exc:
        raise CinemaQualityError("Cinema quality: could not decode or inspect media.") from exc


def inspect_clip(path, seconds=None, *, audio=False, motion=True, min_edge=720):
    """Reject broken, too short, low-resolution, obviously frozen or silent media.
    Inspect the intended playback window rather than extra generated footage.
    Motion sampling is a heuristic and cannot certify cinematic quality or lip-sync.
    """
    data = json.loads(_run("-v", "error", "-show_streams", "-show_format", "-of", "json", path,
                           binary="ffprobe").stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video is None:
        raise CinemaQualityError("Cinema quality: video stream missing.")
    try:
        duration = float(video.get("duration") or data["format"]["duration"])
    except (KeyError, ValueError, TypeError):
        raise CinemaQualityError("Cinema quality: invalid video duration.")
    if not math.isfinite(duration) or duration < 1 or (seconds and duration + .25 < seconds):
        raise CinemaQualityError(f"Cinema quality: clip too short ({duration:.2f}s).")
    width, height = int(video.get("width", 0)), int(video.get("height", 0))
    if min(width, height) < min_edge:
        raise CinemaQualityError(f"Cinema quality: native resolution {width}x{height} is below {min_edge}px.")
    window = min(duration, seconds) if seconds else duration
    result = {"seconds": round(duration, 3), "width": width, "height": height}
    if motion:
        raw = _run("-v", "error", "-i", path, "-t", str(window), "-an", "-vf",
                   "fps=3,scale=96:96,format=gray", "-f", "rawvideo", "pipe:1", text=False).stdout
        size = 96 * 96
        frames = [raw[i:i + size] for i in range(0, len(raw) - size + 1, size)]
        diffs = [sum(abs(a - b) for a, b in zip(x, y)) / size for x, y in zip(frames, frames[1:])]
        moving = sum(d >= .65 for d in diffs) / max(1, len(diffs))
        if len(diffs) < 2 or moving < .25:
            raise CinemaQualityError("Cinema quality: footage is frozen or has too little detectable motion.")
        result["motion_fraction"] = round(moving, 3)
    if audio:
        if not any(s.get("codec_type") == "audio" for s in streams):
            raise CinemaQualityError("Cinema quality: required audio track missing.")
        log = _run("-hide_banner", "-i", path, "-t", str(window), "-vn", "-af", "volumedetect",
                   "-f", "null", "-").stderr
        peak = re.search(r"max_volume:\s*(-?[\d.]+) dB", log)
        if not peak or float(peak.group(1)) < -45:
            raise CinemaQualityError("Cinema quality: required audio is silent or nearly silent.")
        result["audio_peak_db"] = float(peak.group(1))
    return result


DIRECTOR_NOTES = (
    "Build coherent live-action coverage: vary establishing wides, medium shots, close-ups and reaction/detail "
    "shots as appropriate, with matched eyelines, a consistent screen axis and motivated cuts. Keep identity, "
    "wardrobe, lighting and set geometry consistent. Each shot describes one achievable physical action and one "
    "motivated camera move. Keep spoken lines brief enough for the supplied shot duration. Preserve the requested "
    "genre and style, including authentic phone-video framing for UGC."
)


def read_frames(path, count, width, height, fps):
    """Decode forward-only frames for an editor; never loop, reverse or freeze to fill time."""
    proc = subprocess.Popen(
        ["ffmpeg", "-v", "error", "-i", path, "-an", "-frames:v", str(count),
         "-vf", f"fps={fps},scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}",
         "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        size = width * height * 3
        for _ in range(count):
            frame = proc.stdout.read(size)
            if len(frame) != size:
                raise CinemaQualityError("Cinema quality: source ran out of moving frames.")
            yield frame
        if proc.wait(timeout=30):
            raise CinemaQualityError("Cinema quality: frame decoder failed.")
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
