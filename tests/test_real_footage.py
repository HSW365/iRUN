"""Offline checks for the no-slideshow rule, the free footage route and the short-drama writer."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine"))
import cinema_quality as cq
import footage
import free_motion as fm
import movie
import post_flyer
import run
import story
import trailer

OWNER, CLIENT = {"id": "hoodstar365", "type": "owner"}, {"id": "c1", "type": "company"}
ENV = {k: v for k, v in os.environ.items() if not k.endswith(("_TOKEN", "_KEY")) and not k.startswith("IRUN_")}


def film(path, seconds=2, audio=True):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=s=832x1472:d={seconds}:r=24"]
                   + (["-f", "lavfi", "-i", f"sine=440:d={seconds}"] if audio else [])
                   + ["-pix_fmt", "yuv420p", "-shortest", str(path)], check=True)


def queued_trailer(tmp):
    """A real queued ad, with its pictures copied so clips can be added safely."""
    q = Path(run.ROOT) / "content" / "queue"
    spec = next(d for d in (json.loads(p.read_text()) for p in sorted(q.glob("*.json"))) if d.get("kind") == "trailer")
    shutil.copytree(Path(run.ROOT) / spec["shots_dir"], Path(tmp) / "shots")
    return {**spec, "shots_dir": str(Path(tmp) / "shots"), "vo": []}


class NoSlideshow(unittest.TestCase):
    def publish(self, acct, kind):
        row = {"footage": kind}
        with patch.object(run.accounts, "connected", return_value=(True, "")), \
                patch("instagram.publish", return_value={"post_id": "1"}) as post:
            tried = run.publish(acct, "instagram", "live", "v.mp4", "https://x/v.mp4", "c", row)
        return tried, row["status"], post.called

    def test_stills_are_held_and_footage_posts(self):
        self.assertEqual(self.publish(OWNER, "stills"), (False, "held", False))
        self.assertEqual(self.publish(OWNER, "footage"), (True, "posted", True))

    def test_paying_clients_keep_their_service(self):
        self.assertEqual(self.publish(CLIENT, "stills"), (True, "posted", True))

    def test_scheduled_reels_follow_their_own_switch(self):
        it = {"video": "assets/ads/services/calltwin/reel.mp4"}
        for on in (True, False):
            with patch.object(footage, "settings", return_value={"hold_scheduled_still_reels": on}):
                self.assertEqual(bool(footage.held_reel(it)), on)
                self.assertIsNone(footage.held_reel({"image": "assets/flyers/x.png"}))

    def test_trailer_needs_every_clip_and_then_really_moves(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec = queued_trailer(tmp)
            self.assertEqual(footage.of_trailer(spec), "stills")
            names = footage.shots(spec)
            film(Path(tmp) / "shots" / f"{names[0]}.mp4")
            self.assertEqual(footage.of_trailer(spec), "stills")
            for n in names[1:]:
                shutil.copy(Path(tmp) / "shots" / f"{names[0]}.mp4", Path(tmp) / "shots" / f"{n}.mp4")
            self.assertEqual(footage.of_trailer(spec), "footage")
            tr = trailer.Trailer(spec)
            tr._now = 0.0
            a = tr.plate(names[0]).copy()
            tr._now = 1.0
            self.assertGreater(abs(a - tr.plate(names[0])).mean(), 2)


class FreeFilms(unittest.TestCase):
    def series(self, tmp, shots, refs=None):
        cast = {"film": "T", "look": "l", "grades": story.GRADES, "cast": {"ana": "a woman, 30"}}
        Path(tmp, "cast.json").write_text(json.dumps(cast))
        Path(tmp, "episodes.json").write_text(json.dumps({"episodes": [{"n": 1, "title": "One", "next": "", "score": "", "shots": shots}]}))
        if refs:
            Path(tmp, "refs.json").write_text(json.dumps(refs))

    def test_free_is_used_without_a_budget_and_never_when_paid_is_chosen(self):
        with patch.dict(os.environ, {**ENV, "HF_TOKEN": "x", "POLLINATIONS_TOKEN": "y"}, clear=True):
            self.assertEqual(movie.require_motion([{"t": "act"}]), "free")
        with patch.dict(os.environ, {**ENV, "HF_TOKEN": "x", "POLLINATIONS_TOKEN": "y", "IRUN_MOVIE_ALLOW_PAID": "1"}, clear=True):
            self.assertEqual(movie.motion_provider(), "pollinations")

    def test_stops_at_the_daily_limit_then_finishes_next_day(self):
        shots = [{"t": "act", "g": "home", "c": ["ana"], "v": "She turns", "d": 4},
                 {"t": "talk", "g": "home", "c": ["ana"], "v": "She speaks", "s": "ana: Who is this?", "d": 4}]
        left = {"n": 1}

        def clip(image, prompt, seconds, seed, out, wide=False):
            if left["n"] < 1:
                raise fm.Spent("quota")
            left["n"] -= 1
            film(out, seconds + 1)

        def still(prompt, seed, out, wide=False):
            self.assertNotIn("reference photo", prompt)
            movie._fake_plate(out, 864, 1536, seed)

        with tempfile.TemporaryDirectory() as tmp, patch.object(fm, "clip", clip), patch.object(fm, "still", still), \
                patch.object(movie, "word_times", return_value=[]), \
                patch.dict(os.environ, {**ENV, "HF_TOKEN": "x", "IRUN_MOVIE_PARALLEL": "1"}, clear=True):
            self.series(tmp, shots)
            out = os.path.join(tmp, "o", "ep.mp4")
            with self.assertRaisesRegex(fm.Spent, "1 of 2 shots filmed"):
                movie.build("t", 1, out, os.path.join(tmp, "w1"), tmp)
            self.assertFalse(os.path.exists(out))
            left["n"] = 1  # a new day, a new machine: only the missing shot is filmed
            rep = movie.build("t", 1, out, os.path.join(tmp, "w2"), tmp)
            self.assertEqual((left["n"], rep["stills"], rep["failed"]), (0, [], []))
            cq.inspect_clip(out, audio=True)

    def test_free_models_never_replace_a_real_face(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {**ENV, "HF_TOKEN": "x"}, clear=True):
            self.series(tmp, [{"t": "act", "g": "home", "c": ["ana"], "v": "x", "d": 4}], {"ana": "https://x/me.jpg"})
            with self.assertRaisesRegex(cq.CinemaQualityError, "real face"):
                movie.build("t", 1, os.path.join(tmp, "o.mp4"), tmp, tmp)


class DramaWriter(unittest.TestCase):
    def write(self, tmp, req, reply):
        d = Path(tmp, "content", "movie", "s")
        d.mkdir(parents=True, exist_ok=True)
        (d / "story.json").write_text(json.dumps(req))
        with patch.object(story, "ROOT", tmp), patch.object(story, "LIBRARY", os.path.join(tmp, "content", "cast.json")), \
                patch("llm.ask_json", return_value=reply) as ask:
            story.build("s")
        return ask.call_args.args, json.loads((d / "cast.json").read_text()), json.loads(Path(tmp, "content", "cast.json").read_text())

    def reply(self, look="a woman, 30", cid="maya"):
        return {"cast": {cid: look}, "episodes": [{"title": "A", "cliff": "who?", "shots": [{"t": "act", "c": [cid], "v": "x"}]}]}

    def test_leads_are_saved_then_come_back_word_for_word(self):
        with tempfile.TemporaryDirectory() as tmp:
            (sys_, _), _, lib = self.write(tmp, {"title": "One", "story": "x", "format": "romance"}, self.reply())
            self.assertIn("unanswered question", sys_)
            self.assertIn("Romantic", sys_)
            self.assertEqual(lib["maya"]["look"], "a woman, 30")
            (_, user), cast, _ = self.write(tmp, {"title": "Two", "story": "@maya returns", "format": "thriller"}, self.reply("someone else"))
            self.assertIn("a woman, 30", user)
            self.assertEqual(cast["cast"]["maya"], "a woman, 30")
            with self.assertRaisesRegex(SystemExit, "@nobody"):
                self.write(tmp, {"title": "3", "story": "@nobody"}, self.reply())

    def test_real_people_are_not_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, lib = self.write(tmp, {"title": "One", "story": "x", "roles": [{"name": "Elvin", "photo": "https://x/e.jpg"}]},
                                   self.reply(cid="elvin"))
            self.assertEqual(lib, {})


if __name__ == "__main__":
    unittest.main()
