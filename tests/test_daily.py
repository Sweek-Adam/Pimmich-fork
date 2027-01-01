"""Découverte du jour : choix des images libres, cache d'un jour, pannes, éphéméride, mots."""
import io
import json
import random
from datetime import date, datetime

import pytest
from PIL import Image

from utils import daily, daily_scenes, photo_index

DAY = date(2027, 1, 1)


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(daily, "FOLDER", tmp_path / "daily")
    daily._failed.clear()
    monkeypatch.setattr(photo_index, "load", lambda: {})


class Web:
    """Faux internet : renvoie les réponses prévues et note les demandes."""
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def __call__(self, url, params=None, headers=None, timeout=None, stream=False):
        self.asked.append((url, params, headers))
        answer = next((a for start, a in self.answers.items() if url.startswith(start)), None)
        if answer is None:
            raise OSError("hors ligne")
        self.answer = answer(params or {}) if callable(answer) else answer
        return self

    def __enter__(self): return self
    def __exit__(self, *a): return False
    def raise_for_status(self): pass
    def json(self): return self.answer
    def iter_content(self, size): return [self.answer]


def _jpg():
    data = io.BytesIO()
    Image.new("RGB", (900, 700), (120, 90, 40)).save(data, "JPEG")
    return data.getvalue()


def _work(title, licence="CC0", width="900"):
    return {"title": title, "share_license_status": licence, "creators": [{"description": "Anonyme"}], "creation_date": "1700", "technique": "huile",
            "images": {"web": {"url": f"https://cdn.example/{title}.jpg", "width": width, "height": "700"}}}


def test_artwork_is_free_and_fetched_once():
    web = Web({daily.ART: {"info": {"total": 4000}, "data": [_work("Protégé", "Copyrighted"), _work("Rouleau", width="9000"), _work("Libre")]}, "https://cdn.example/": _jpg()})
    path, notes = daily.today("artwork", DAY, web)
    assert notes["title"] == "Libre" and "Cleveland" in notes["credit"] and Image.open(path).size == (900, 700)
    count = len(web.asked)
    assert daily.today("artwork", DAY, web)[1]["title"] == "Libre" and len(web.asked) == count  # gardée toute la journée
    assert daily.today("artwork", date(2027, 1, 2), web) and len(web.asked) > count
    assert all(headers == daily.HEADERS for _u, _p, headers in web.asked)  # rien d'autre que le nom du programme


def test_offline_waits_before_asking_again():
    web = Web({})
    assert daily.today("space", DAY, web) is None and daily.today("space", DAY, web) is None
    assert len(web.asked) == 1


@pytest.mark.parametrize("credit, kept", [
    ("NASA/JPL-Caltech", True), ("NASA/JPL/Space Science Institute", True), ("NASA/JPL-Caltech/Univ. of Arizona", True), ("NASA Earth Observatory", True),
    ("NASA/JPL-Caltech/CTIO/Las Campanas/Palomar", False), ("NASA, ESA, and the Hubble Heritage Team", False), ("ESA/Hubble & NASA", False),
    ("NASA / Jane Doe", False), ("Getty Images", False), ("", False)])
def test_only_nasa_pictures(credit, kept):
    assert bool(daily.nasa_credit({"secondary_creator": credit, "description": "A galaxy."})) is kept
    assert bool(daily.nasa_credit({"description": f"A galaxy.\nCredit: {credit}\n"})) is kept


def test_copyright_notice_is_refused():
    assert daily.nasa_credit({"secondary_creator": "NASA/JPL", "description": "Copyright 2010 Somebody"}) is None
    assert daily.nasa_credit({"secondary_creator": "NASA/JPL", "photographer": "© X"}) is None


def test_space():
    def item(title, credit, width):
        return {"data": [{"title": title, "secondary_creator": credit, "date_created": "2009-01-01T00:00:00Z"}],
                "links": [{"href": "http://img.example/a b~large.jpg", "width": width, "height": 1000}]}
    web = Web({daily.NASA: lambda p: {"collection": {"items": [item("Petite", "NASA", 300), item("Autre", "ESA", 1900), item("Saturne", "NASA/JPL", 1900)]}}, "https://img.example/": _jpg()})
    _path, notes = daily.today("space", DAY, web)
    assert notes["title"] == "Saturne" and notes["credit"] == "NASA/JPL" and notes["date"] == "2009"
    assert web.asked[-1][0] == "https://img.example/a%20b~large.jpg"


def test_too_heavy(monkeypatch):
    monkeypatch.setattr(daily, "MAX_BYTES", 10)
    assert daily.today("artwork", DAY, Web({daily.ART: {"info": {"total": 1}, "data": [_work("X")]}, "https://cdn.example/": _jpg()})) is None


def test_words_are_complete():
    data = json.loads(daily_scenes.WORDS.read_text(encoding="utf-8"))
    assert set(data) == {"fr", "en", "es", "de", "ja"}
    for words in data.values():
        assert len({w[0] for w in words}) == len(words) >= 15 and all(len(w) == 4 and all(w) for w in words)
    assert daily_scenes.word_of(DAY, "fr") != daily_scenes.word_of(date(2027, 1, 2), "fr") and daily_scenes.word_of(DAY, "xx")


@pytest.mark.parametrize("config", [{}, {"latitude": 50.6, "longitude": 3.1}, {"latitude": 89, "longitude": 0}])
@pytest.mark.parametrize("day", [datetime(2026, 12, 30, 9), datetime(2026, 12, 31, 9), datetime(2028, 2, 29, 9)])
def test_almanac_everywhere(monkeypatch, config, day):
    monkeypatch.setattr(daily_scenes, "_config", lambda: config)
    monkeypatch.setattr(daily_scenes.sky, "LOCATION_FILE", daily.FOLDER / "absent.json")
    assert daily_scenes.almanac([], 640, 360, random.Random(1), str, now=day)[0].size == (640, 360)
