"""Surprises : un interrupteur par idée, un seul rythme, rien de préparé pour une idée désactivée."""
import random
import re
from datetime import datetime, time as clock
from pathlib import Path

import pytest
from PIL import Image

from utils import photo_index, surprise_scenes, surprises

ROOT = Path(__file__).resolve().parent.parent
H = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture
def media(tmp_path, monkeypatch):
    rng, paths = random.Random(1), []
    for i in range(70):
        path = tmp_path / f"p{i}.jpg"
        color = (200, rng.randrange(60), rng.randrange(60)) if i % 2 else (rng.randrange(60), 90, 210)
        Image.new("RGB", (160, 120) if i % 3 else (120, 160), color).save(path)
        paths.append(str(path))
    dates = {p: datetime(2020 + i % 5, 1 + i % 12, 3) for i, p in enumerate(paths)}
    monkeypatch.setattr(photo_index, "load", lambda: {})
    monkeypatch.setattr(photo_index, "taken", lambda p, index=None: dates.get(p))
    return paths


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    from utils import compositions
    monkeypatch.setattr(compositions, "OUTPUT_DIR", tmp_path / "out")
    monkeypatch.setattr(surprises, "REQUEST", tmp_path / "ask.json")
    surprises._media.clear(), surprises._last.clear(), surprises._photos.clear()
    surprises._state.update(ready=None, thread=None, shown_at=None, slides=0, slot=0, asked=None)
    surprises._reveal.update(count=0, last=None)


def test_every_idea_has_a_setting_and_a_switch():
    from web.routes_settings import SETTINGS
    view = (ROOT / "frontend/src/views/SurprisesView.vue").read_text(encoding="utf-8")
    for name in surprises.ALL:
        assert SETTINGS[f"surprise_{name}"] == ("bool", None, True)
        assert f'idea("{name}"' in view
    assert set(re.findall(r'idea\("(\w+)"', view)) == set(surprises.ALL)
    assert set(surprise_scenes.SCENES) == set(surprises.SCREENS)


@pytest.mark.parametrize("name", surprises.SCREENS)
@pytest.mark.parametrize("size", [(640, 360), (360, 640)])
def test_screens(media, name, size):
    image, photos = surprise_scenes.render(name, media, *size, random.Random(2))
    assert image.size == size and photos and set(photos) <= set(media)
    assert surprise_scenes.render(name, [], *size, random.Random(2)) is None


def _run(config, media, minutes, step=20):
    """Diaporama simulé : une diapositive toutes les `step` secondes ; idées montrées."""
    surprises.set_media(media)
    shown, now = [], 1_000_000.0
    for _ in range(minutes * 60 // step):
        now += step
        path = surprises.pop(config, 320, 180, now=now)
        if surprises._state["thread"]:
            surprises._state["thread"].join()
        if path:
            shown.append((now, path))
    return shown


def test_one_rhythm_for_all_and_each_in_turn(media, monkeypatch):
    names = []
    real = surprise_scenes.render
    monkeypatch.setattr(surprise_scenes, "render", lambda name, *a: names.append(name) or real(name, *a))
    shown = _run({"surprises_every_minutes": 20}, media, 130)
    assert 6 <= len(shown) <= 7 and all(b[0] - a[0] >= 1200 for a, b in zip(shown, shown[1:]))
    assert set(names[:6]) == set(surprises.SCREENS)
    assert surprises.photos_of(shown[-1][1])


def test_disabled_ideas_prepare_nothing(media, monkeypatch):
    names = []
    monkeypatch.setattr(surprise_scenes, "render", lambda name, *a: names.append(name))
    assert not _run(dict({f"surprise_{n}": False for n in surprises.SCREENS}), media, 120) and not names
    assert not _run({"surprises_enabled": False}, media, 120) and not names
    _run(dict({f"surprise_{n}": n == "movie" for n in surprises.SCREENS}), media, 60)
    assert set(names) == {"movie"}
    off = {f"surprise_{n}": False for n in surprises.REVEALS}
    assert all(surprises.pick_reveal(off, "a.jpg") is None for _ in range(50))
    assert surprises.daylight_tint({"surprise_daylight": False}, datetime(2027, 1, 1, 22)) == (1.0, 1.0, 1.0)


def test_switched_off_while_ready(media):
    surprises.set_media(media)
    surprises._state.update(ready=("movie", media[0]), shown_at=0, slides=99)
    assert surprises.pop({"surprise_movie": False, "surprises_every_minutes": 20}, 320, 180, now=1200) is None


def test_ask_shows_it_now_even_if_disabled(media):
    surprises.set_media(media)
    surprises.ask("museum")
    assert surprises.pop({"surprise_museum": False}, 320, 180)
    surprises.ask("puzzle")
    assert surprises.pop({}, 320, 180) is None  # une photo qui se dévoile : pour la photo suivante
    assert surprises.pick_reveal({"surprise_puzzle": False}, "a.jpg") == "puzzle"


def test_reveal_one_photo_in_n():
    picks = [surprises.pick_reveal({"reveal_every": 4}, "a.jpg") for _ in range(40)]
    found = [p for p in picks if p]
    assert len(found) == 10 and all(a != b for a, b in zip(found, found[1:]))
    assert surprises.pick_reveal({"reveal_every": 1}, "film.mp4") is None


def test_daylight_is_smooth():
    previous = None
    for minute in range(1440):
        tint = surprises.daylight_tint({}, datetime(2027, 1, 1, minute // 60, minute % 60), clock(8, 50), clock(16, 50))
        assert all(0.7 <= c <= 1 for c in tint)
        if previous:
            assert max(abs(a - b) for a, b in zip(tint, previous)) < 0.02, minute
        previous = tint
    noon = surprises.daylight_tint({}, datetime(2027, 1, 1, 13), clock(8, 50), clock(16, 50))
    evening = surprises.daylight_tint({}, datetime(2027, 1, 1, 21), clock(8, 50), clock(16, 50))
    assert noon == (1.0, 1.0, 1.0) and evening[2] < 0.8 < evening[0]


@pytest.mark.parametrize("name", surprises.REVEALS)
def test_reveals_end_on_the_photo(name, monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame
    from slideshow import reveals
    assert set(reveals.EFFECTS) == set(surprises.REVEALS)
    monkeypatch.setitem(reveals.EFFECTS, name, (reveals.EFFECTS[name][0], 1.0))
    pygame.display.init()
    screen = pygame.display.set_mode((320, 180))
    final, fps = reveals.play(name, screen, Image.new("RGB", (320, 180), (200, 80, 40)), 320, 180, lambda s, r: None, lambda: True, random.Random(1))
    assert final.size == (320, 180) and fps > 1
    if name in ("puzzle", "scratch"):  # entièrement dévoilée, sans trou
        shown = Image.frombytes("RGB", (320, 180), pygame.image.tobytes(screen, "RGB"))
        assert all(abs(a - b) <= 3 for low_high, c in zip(shown.getextrema(), (200, 80, 40)) for a, b in ((low_high[0], c), (low_high[1], c)))
    stopped, _fps = reveals.play(name, screen, Image.new("RGB", (320, 180)), 320, 180, lambda s, r: None, lambda: False)
    assert stopped.size == (320, 180)


def test_show_api(admin_client, monkeypatch):
    from web import routes_settings as r
    assert admin_client.post("/api/surprises/show", json={"name": "../x"}, headers=H).status_code == 400
    monkeypatch.setattr(r, "is_slideshow_running", lambda: False)
    assert admin_client.post("/api/surprises/show", json={"name": "movie"}, headers=H).status_code == 409
    monkeypatch.setattr(r, "is_slideshow_running", lambda: True)
    assert admin_client.post("/api/surprises/show", json={"name": "movie"}, headers=H).get_json()["success"]
    assert surprises.REQUEST.exists()
