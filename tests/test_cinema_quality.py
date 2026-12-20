import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import cinema_quality as cq


class DirectionTests(unittest.TestCase):
    def test_default_preserves_existing_mode(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertFalse(cq.enabled())
            self.assertTrue(cq.enabled("cinema"))
            self.assertFalse(cq.enabled("standard"))

    def test_director_keeps_prompt_and_dialogue(self):
        text = cq.direction("A warm phone-camera product demonstration", talking=True)
        self.assertIn("A warm phone-camera product demonstration", text)
        self.assertIn("phoneme timing", text)
        self.assertIn("no competing music", text)
        self.assertNotIn("phoneme timing", cq.direction("Wide forest vista"))


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires FFmpeg")
class MediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.paths = {}
        for name, video, audio in (
            ("good", "testsrc2=size=720x1280:rate=24", True),
            ("still", "color=blue:size=720x1280:rate=24", True),
            ("small", "testsrc2=size=360x640:rate=24", True),
            ("silent", "testsrc2=size=720x1280:rate=24", False),
            ("mute", "testsrc2=size=720x1280:rate=24", "mute"),
        ):
            path = str(Path(cls.folder.name) / (name + ".mp4"))
            inputs = ["-f", "lavfi", "-i", video]
            if audio:
                inputs += ["-f", "lavfi", "-i", "anullsrc" if audio == "mute" else "sine=frequency=440"]
            subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-t", "2.5", "-c:v", "libx264",
                            "-threads", "2", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", path], check=True)
            cls.paths[name] = path

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_accepts_motion_and_audio(self):
        metrics = cq.inspect_clip(self.paths["good"], 2, audio=True)
        self.assertEqual(metrics["width"], 720)
        self.assertGreater(metrics["motion_fraction"], .25)
        self.assertGreater(metrics["audio_peak_db"], -45)

    def test_rejects_frozen(self):
        with self.assertRaisesRegex(cq.CinemaQualityError, "frozen"):
            cq.inspect_clip(self.paths["still"], 2)

    def test_rejects_low_resolution(self):
        with self.assertRaisesRegex(cq.CinemaQualityError, "native resolution"):
            cq.inspect_clip(self.paths["small"], 2)

    def test_rejects_silent_dialogue(self):
        for file in ["silent", "mute"]:
            with self.subTest(file=file), self.assertRaisesRegex(cq.CinemaQualityError, "audio"):
                cq.inspect_clip(self.paths[file], 2, audio=True)

    def test_rejects_short_footage(self):
        with self.assertRaisesRegex(cq.CinemaQualityError, "too short"):
            cq.inspect_clip(self.paths["good"], 4)

    def test_forward_frames_no_loop(self):
        frames = list(cq.read_frames(self.paths["good"], 4, 96, 96, 24))
        self.assertEqual(len(frames), 4)
        self.assertEqual(len(frames[0]), 96 * 96 * 3)
        self.assertNotEqual(frames[0], frames[-1])
        with self.assertRaisesRegex(cq.CinemaQualityError, "ran out"):
            list(cq.read_frames(self.paths["good"], 100, 96, 96, 24))


if __name__ == "__main__":
    unittest.main()
