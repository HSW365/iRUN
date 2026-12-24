"""iRun Human Writer, Instagram agents and Self-Check: offline tests (no network, no AI calls)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))

import humanize  # noqa: E402


def test_strips_ai_tells_and_keeps_brands_links_tags():
    t = ("In today's fast-paced world, iRun is a game-changer — leverage our seamless tools. "
         "Max's Journey is out. Visit https://hsw365.github.io/iRUN/ #fyp #viral #a #b #c #d #e #hsw365 @hoodstar365")
    out = humanize.caption(t)
    assert "—" not in out and "leverage" not in out.lower() and "fast-paced" not in out.lower()
    assert "iRun" in out and "Max's Journey" in out and "https://hsw365.github.io/iRUN/" in out
    assert "@hoodstar365" in out and "#hsw365" in out and "#fyp" not in out
    assert len([w for w in out.split() if w.startswith("#")]) <= 5


def test_email_layout_survives():
    out = humanize.text("Hi Joe,\n\nThanks for the call — moreover, it helps.\n\nElvin Torres Sr.\nHSW365 Media")
    assert out.startswith("Hi Joe,\n\n") and out.endswith("Elvin Torres Sr.\nHSW365 Media")


def test_html_tags_untouched():
    h = humanize.clean_html('<p style="x">We leverage it.</p><a href="https://x.com/leverage">utilize</a>')
    assert 'href="https://x.com/leverage"' in h and "We use it." in h and ">use<" in h


def test_hook_scoring():
    import ig_agents
    good = ig_agents.score_hook("Your missed calls cost you $400 a job")
    bad = ig_agents.score_hook("Stop scrolling, this changes everything")
    assert good["verdict"] == "STRONG" and good["score"] > bad["score"]


def test_selfcheck_fixes_an_ad():
    from PIL import Image
    import numpy as np
    import selfcheck
    d = tempfile.mkdtemp()
    p = os.path.join(d, "feed.png")
    Image.fromarray((np.random.rand(900, 700, 3) * 255).astype("uint8")).save(p)
    link = "https://hsw365.github.io/calltwin/signup.html"
    r = selfcheck.check_image(p, link=link, fix=True, ad=True)
    assert r["ready"] and Image.open(p).size == (1080, 1350)
    if selfcheck.qr_values(Image.open(p)) is not None:
        assert link in selfcheck.qr_values(Image.open(p))
