"""Offline tests for Pinterest posting (no network, no keys).  python -m pytest tests/test_pinterest.py -q"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import pinterest  # noqa: E402
import post_flyer  # noqa: E402


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b, self.text = code, body, json.dumps(body)
        self.ok = code < 400

    def json(self):
        return self._b


@pytest.fixture
def fake_db(monkeypatch):
    rows = {"irun_tokens": [{"value": "AT", "refresh_value": "RT", "expires_at": "2099-01-01T00:00:00+00:00"}],
            "irun_settings": [{"value": json.dumps({"id": "123456789", "name": "HSW365"})}]}
    monkeypatch.setattr(pinterest.db, "enabled", lambda: True)
    monkeypatch.setattr(pinterest.db, "select", lambda table, q="": rows[table])
    return rows


def test_image_pin_payload_and_board(fake_db, monkeypatch):
    sent = {}

    def post(url, headers=None, json=None, timeout=None, **k):
        sent.update(url=url, auth=headers["Authorization"], body=json)
        return Resp(201, {"id": "987"})
    monkeypatch.setattr(pinterest.requests, "post", post)
    out = pinterest.publish_image("https://x/f.jpg", "T" * 150, "D", link="https://hsw365.github.io/iRUN/#apply", account="hoodstar365")
    assert sent["url"] == pinterest.API + "/pins" and sent["auth"] == "Bearer AT"
    b = sent["body"]
    assert b["board_id"] == "123456789" and len(b["title"]) == 100 and b["link"].endswith("#apply")
    assert b["media_source"] == {"source_type": "image_url", "url": "https://x/f.jpg"}
    assert out == {"pin_id": "987", "pin_url": "https://www.pinterest.com/pin/987/"}


def test_trial_app_falls_back_to_sandbox(fake_db, monkeypatch):
    calls = []

    def post(url, **k):
        calls.append(url)
        return Resp(403, {"message": "trial"}) if url.startswith(pinterest.API) else Resp(201, {"id": "5"})
    monkeypatch.setattr(pinterest.requests, "post", post)
    out = pinterest.publish_image("https://x/f.jpg", "T", "D", account="hoodstar365")
    assert calls[1].startswith(pinterest.SANDBOX)
    assert out == {"pin_id": "5", "pin_sandbox": True}


def test_no_board_is_a_clear_error(fake_db, monkeypatch):
    fake_db["irun_settings"] = []
    with pytest.raises(RuntimeError, match="Pick a Pinterest board"):
        pinterest.publish_image("https://x/f.jpg", "T", "D", account="hoodstar365")


def test_queue_posts_pin_once_and_skips_instagram_when_off(tmp_path, monkeypatch):
    cfg = tmp_path / "q.json"
    items = [
        {"id": "a", "image": "x.png", "kind": "feed", "caption": "Line one\nmore", "at": "2020-01-01T00:00:00Z", "done": True,
         "pinterest": {"link": "https://example.com/signup"}},
        {"id": "b", "image": "x.png", "kind": "feed", "caption": "B", "at": "2020-01-01T00:00:00Z", "done": False,
         "instagram": False, "pinterest": {"title": "Bee", "link": "https://example.com"}},
        {"id": "c", "image": "x.png", "kind": "feed", "caption": "C", "at": "2099-01-01T00:00:00Z", "done": False,
         "pinterest": {"title": "Later"}},
    ]
    cfg.write_text(json.dumps(items))
    monkeypatch.setattr(post_flyer, "CFG", str(cfg))
    monkeypatch.setattr(post_flyer, "_post_instagram", lambda *a: pytest.fail("Instagram must not post"))
    pins = []
    monkeypatch.setattr(post_flyer.pinterest, "publish_image", lambda url, **k: pins.append(k) or {"pin_id": "1"})
    monkeypatch.setattr(post_flyer.db, "upload_public", lambda *a, **k: "https://cdn/x.jpg")

    class Img:
        def convert(self, m): return self
        def save(self, *a, **k): pass
    monkeypatch.setattr(post_flyer.Image, "open", lambda p: Img())
    post_flyer.main()
    out = {i["id"]: i for i in json.loads(cfg.read_text())}
    assert out["a"]["pin_done"] is True and out["b"]["pin_done"] is True and "pin_done" not in out["c"]
    assert out["b"]["done"] is False  # Instagram stays untouched for a Pinterest-only item
    assert pins[0]["title"] == "Line one" and pins[0]["link"] == "https://example.com/signup"
    assert pins[1]["title"] == "Bee"
    post_flyer.main()  # second run: nothing pinned again
    assert len(pins) == 2


def test_failed_pin_retries_then_stops(tmp_path, monkeypatch):
    cfg = tmp_path / "q.json"
    cfg.write_text(json.dumps([{"id": "a", "image": "x.png", "caption": "A", "at": "2020-01-01T00:00:00Z", "done": True,
                                "pinterest": {"title": "A"}}]))
    monkeypatch.setattr(post_flyer, "CFG", str(cfg))
    monkeypatch.setattr(post_flyer.pinterest, "publish_image", lambda url, **k: (_ for _ in ()).throw(RuntimeError("nope")))
    monkeypatch.setattr(post_flyer.db, "upload_public", lambda *a, **k: "u")

    class Img:
        def convert(self, m): return self
        def save(self, *a, **k): pass
    monkeypatch.setattr(post_flyer.Image, "open", lambda p: Img())
    for _ in range(4):
        post_flyer.main()
    it = json.loads(cfg.read_text())[0]
    assert it["pin_done"] == "failed" and it["pin_tries"] == 3
