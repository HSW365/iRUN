"""Offline tests for iRun Motion Graphics + the Edit Studio spec.  python -m pytest tests/test_motion.py -q"""
import os
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import editor  # noqa: E402
import motion  # noqa: E402

HAS_FFMPEG = shutil.which("ffmpeg") is not None


def test_unknown_template_is_dropped():
    assert motion.sanitize_graphic({"template": "rm -rf"}) is None
    spec = editor.sanitize({"clips": [{"src": "motion:nope"}, {"src": "motion:ring", "graphic": {"value": 5}}]})
    assert [c["src"] for c in spec["clips"]] == ["motion:ring"]
    assert spec["clips"][0]["graphic"]["value"] == 5


def test_values_are_clamped_and_cleaned():
    g = motion.sanitize_graphic({"template": "hub", "tiles": ["a" * 99, "", "b", "c", "d", "e"], "accent": "red",
                                 "fill": 9, "url": "javascript:alert(1)"})
    assert len(g["tiles"]) == 4 and len(g["tiles"][0]) == 22
    assert g["accent"] == "#2f7bff" and g["fill"] == 1 and g["url"] == ""
    assert motion.sanitize_graphic({"template": "cta", "url": "https://hsw365.github.io/iRUN/"})["url"]


def test_graphic_over_footage_keeps_its_source():
    spec = editor.sanitize({"clips": [{"src": "edit/x.mp4", "graphic": {"template": "fromto", "before": "A"}, "dim": 3}],
                            "titles": [{"text": "Most founders", "sub": "do it wrong", "style": "kinetic"}]})
    c = spec["clips"][0]
    assert c["src"] == "edit/x.mp4" and c["graphic"]["template"] == "fromto" and c["dim"] == 1
    assert spec["titles"][0]["style"] == "kinetic"


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
@pytest.mark.parametrize("tp", motion.TEMPLATES)
def test_every_template_renders(tmp_path, tp):
    out = str(tmp_path / f"{tp}.mp4")
    motion.render_graphic(dict(motion.SAMPLES[tp], template=tp), 540, 960, 12, 1.0, out)
    assert editor.probe(out)["dur"] > 0.8


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_full_edit_with_graphics(tmp_path):
    src = str(tmp_path / "head.mp4")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=720x1280:d=4:r=30", "-f", "lavfi",
                    "-i", "sine=f=220:d=4", "-shortest", "-pix_fmt", "yuv420p", src], check=True)
    spec = editor.sanitize({
        "exports": ["9:16"], "fps": 24,
        "clips": [{"src": src, "in": 0, "out": 1.5},
                  {"src": "motion:ring", "dur": 1.2, "graphic": {"value": 10}, "transition": {"type": "dissolve", "dur": 0.3}},
                  {"src": src, "in": 1.5, "out": 3, "graphic": {"template": "cta", "button": "Go"}}],
        "titles": [{"text": "Most founders", "sub": "do it wrong", "style": "kinetic", "start": 0.2, "dur": 1.2}]})
    res = editor.render(spec, editor.local_fetch, str(tmp_path / "out"), str(tmp_path))
    assert res and 3.5 < res[0]["seconds"] < 4.5
