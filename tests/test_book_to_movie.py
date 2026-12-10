"""Offline tests for Book to Movie (no network, no keys).  python -m pytest tests/test_book_to_movie.py -q"""
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "engine"))
import book  # noqa: E402

PARA = ("Ali walked the block at night and thought about the choice in front of him. " * 12).strip()


def _book_text(chapters=4):
    out = ["Contents", "Chapter 1 ... 3", "Chapter 2 ... 9", ""]
    for i in range(1, chapters + 1):
        out += [f"CHAPTER {i}", "", "\n\n".join([PARA] * 3), ""]
    return "\n".join(out)


def test_split_uses_book_headings_and_skips_toc():
    ch = book.split_chapters(book._tidy(_book_text(4)))
    assert [c["n"] for c in ch] == [1, 2, 3, 4]
    assert ch[0]["title"] == "Chapter 1"
    assert all(c["words"] > 300 for c in ch)


def test_split_without_headings_cuts_parts():
    text = "\n\n".join([PARA] * 40)
    ch = book.split_chapters(text, target_words=1000)
    assert len(ch) >= 3 and ch[0]["title"] == "Part 1"


def test_parse_range():
    assert book.parse_range("all", 4) == [1, 2, 3, 4]
    assert book.parse_range("1-2,4,9", 5) == [1, 2, 4]


def test_docx_and_epub(tmp_path):
    d = tmp_path / "b.docx"
    body = "".join(f'<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Chapter {i}</w:t></w:r></w:p>'
                   f"<w:p><w:r><w:t>{PARA} {PARA}</w:t></w:r></w:p>" for i in (1, 2))
    with zipfile.ZipFile(d, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body>{body}</w:body></w:document>")
    assert len(book.split_chapters(book.extract_text(str(d)))) == 2
    e = tmp_path / "b.epub"
    with zipfile.ZipFile(e, "w") as z:
        z.writestr("OEBPS/content.opf", '<package><manifest><item id="c1" href="c1.xhtml"/><item id="c2" href="c2.xhtml"/>'
                   '</manifest><spine><itemref idref="c1"/><itemref idref="c2"/></spine></package>')
        for i in (1, 2):
            z.writestr(f"OEBPS/c{i}.xhtml", f"<html><body><h1>Chapter {i}</h1><p>{PARA}</p><p>{PARA}</p></body></html>")
    ch = book.split_chapters(book.extract_text(str(e)))
    assert [c["title"] for c in ch] == ["Chapter 1", "Chapter 2"]


def test_adapt_with_stub_model(tmp_path, monkeypatch):
    src = tmp_path / "ride.txt"
    src.write_text(_book_text(3))

    def fake(system, user, max_tokens=4000, model=None):
        if "showrunner" in system:
            return {"film": "Ride Out", "logline": "A man rides out.", "accent": "#ff4757", "look": "35mm",
                    "grades": {"street": "night"}, "cast": {"ali": "Ali, 25", "mom": "his mother, a woman, 50", "Bad Id": "x"},
                    "same_person": {"ali": "ali"}}
        n = int(user.split("numbered from ")[1].split(".")[0])
        k = int(user.split("Write exactly ")[1].split(" ")[0])
        return {"episodes": [{"title": f"Ep {n + i}", "shots": [
            {"t": "act", "g": "street", "c": ["ali", "ghost"], "v": "walks", "d": 20},
            {"t": "talk", "g": "nope", "c": ["mom"], "s": "mom: Come home.", "v": "kitchen"},
            {"t": "vo", "g": "street", "s": "", "v": "street"},
            {"t": "act", "g": "street", "v": "sunrise", "loc": "newark"}]} for i in range(k)]}

    monkeypatch.setattr(book.llm, "ask_json", fake)
    out = tmp_path / "series"
    info = book.adapt(str(src), str(out), "Ride Out", chapters_spec="1-2", eps="2")
    eps = json.load(open(out / "episodes.json"))["episodes"]
    cast = json.load(open(out / "cast.json"))
    assert info["episodes"] == 4 and [e["n"] for e in eps] == [1, 2, 3, 4]
    assert eps[0]["next"] == "Ep 2" and eps[-1]["next"] == ""
    assert "Bad Id" not in cast["cast"] and cast["same_person"] == {}
    s0, s1, s2 = eps[0]["shots"][:3]
    assert s0["c"] == ["ali"] and s0["d"] == 8 and s1["g"] in cast["grades"] and s2["t"] == "act"
    assert eps[0]["shots"][3]["loc"] == "NEWARK"
    assert "FROM THE BOOK BY" in cast["credit"]
    assert not any(PARA[:40] in json.dumps(x) for x in (cast, eps))  # the book's text never lands in the series
