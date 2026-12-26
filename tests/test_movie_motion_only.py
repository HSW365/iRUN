"""Offline checks: no account access, video generation or credits consumed."""
import os
import sys
import tempfile
import json
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import movie
import cinema_quality as cq
import elevenlabs

class MotionOnlyTests(unittest.TestCase):
    def test_missing_provider(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(cq.CinemaQualityError, "no configured motion provider"):
                movie.require_motion([{"t":"act"}])

    def test_supplied_motion_no_spend(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(movie.require_motion([{"clip":"https://example.com/clip.mp4"}]), "supplied")

    def test_unapproved_credits(self):
        with patch.dict(os.environ, {"POLLINATIONS_TOKEN":"test"}, clear=True):
            with self.assertRaisesRegex(cq.CinemaQualityError, "budget not approved"):
                movie.require_motion([{"t":"act"}])

    def test_elevenlabs_selection(self):
        with patch.dict(os.environ, {"ELEVENLABS_API_KEY":"test","IRUN_MOVIE_ALLOW_PAID":"1"}, clear=True):
            with patch.object(elevenlabs,"require") as credit_check:
                self.assertEqual(movie.require_motion([{"t":"act"}]), "elevenlabs")
                credit_check.assert_called_once()

    def test_legacy_standard_movie_cannot_fallback(self):
        with tempfile.TemporaryDirectory() as folder:
            p=Path(folder)
            (p/"cast.json").write_text(json.dumps({"quality":"standard"}))
            (p/"episodes.json").write_text(json.dumps({"episodes":[{"n":1,"title":"Test","shots":[{"t":"act"}]}]}))
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaisesRegex(cq.CinemaQualityError,"no configured motion provider"):
                    movie.build("test",1,str(p/"out.mp4"),str(p/"work"),folder)
            self.assertFalse((p/"out.mp4").exists())

    def test_editor_rejects_still_before_ffmpeg(self):
        with patch.object(movie, "sh") as shell:
            with self.assertRaisesRegex(cq.CinemaQualityError,"still shot refused"):
                movie.render_shot("image.jpg","movie.mp4",5,"street",[],still=True,cinema=True)
            shell.assert_not_called()

    def test_dialogue_only_uses_audio_capable_route(self):
        with patch.object(movie,"FREE",False), patch.object(movie,"motion_prompt",return_value="Dialogue"), patch.object(movie,"media_job",side_effect=RuntimeError("test provider offline")) as gen:
            clip, model, errs = movie.make_clip({"t":"talk"}, {}, "https://example.com", "/tmp", 1, 5, cinema=True, provider="pollinations")
            self.assertIsNone(clip)
            self.assertEqual(gen.call_count,1)
            self.assertEqual(gen.call_args.args[2]["model"],movie.TALK_MODEL)
            self.assertEqual(gen.call_args.args[2]["audio"],"true")

    def test_elevenlabs_dialogue_is_requested_and_checked(self):
        with patch.object(movie,"motion_prompt",return_value="Dialogue"), patch.object(elevenlabs,"require"), patch.object(elevenlabs,"video") as video, patch.object(cq,"inspect_clip") as inspect:
            clip, model, errs = movie.make_clip({"t":"talk"}, {}, "elevenlabs:example", "/tmp", 1, 5, cinema=True, provider="elevenlabs")
            self.assertIsNotNone(clip)
            self.assertTrue(video.call_args.kwargs["audio"])
            self.assertEqual(video.call_args.kwargs["seconds"],6)
            inspect.assert_called_once_with(clip,5,audio=True)

    def test_elevenlabs_rounds_duration_up(self):
        with patch.object(elevenlabs,"_generate") as gen:
            elevenlabs.video("motion","out.mp4",seconds=5,model="veo-test",audio=True)
            self.assertEqual(gen.call_args.args[1]["duration_secs"],6)

if __name__ == "__main__":
    unittest.main()
