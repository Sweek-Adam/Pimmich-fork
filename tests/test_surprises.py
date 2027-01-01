"""Surprises : un interrupteur par idée, un seul rythme, rien de préparé pour une idée désactivée."""
import random
import re
from datetime import date, datetime, time as clock, timedelta
from pathlib import Path

import pytest
from PIL import Image

from utils import family, photo_index, surprise_scenes, surprises

ROOT = Path(__file__).resolve().parent.parent
H = {"Sec-Fetch-Site": "same-origin"}
NO_LIVE = {f"surprise_{n}": False for n in surprises.LIVE}
WITHOUT_PHOTOS = {"question", "challenge", "tree", "kidwords", "capsule", "morning", "menu", "whoshome", "sleeps", "almanac", "word", "artwork", "space"}
ROTATING = [n for n in surprises.SCREENS if n not in surprises.PLAN]


@pytest.fixture
def media(tmp_path, monkeypatch):
    rng, paths = random.Random(1), []
    folder = tmp_path / "static" / "prepared" / "x"
    folder.mkdir(parents=True)
    for i in range(70):
        path = folder / f"p{i}.jpg"
        color = (200, rng.randrange(60), rng.randrange(60)) if i % 2 else (rng.randrange(60), 90, 210)
        Image.new("RGB", (160, 120) if i % 3 else (120, 160), color).save(path)
        paths.append(str(path))
    dates = {p: datetime(2020 + i % 5, 1 + i % 12, 3) for i, p in enumerate(paths)}
    dates.update({paths[i]: datetime(2024, 7, 14, 9 + i - 60) for i in range(60, 68)})  # une journée bien remplie
    dates.update({paths[i]: datetime(2023, 5, 1, 12, 0, i - 49) for i in (49, 50, 52, 53)})  # une rafale
    monkeypatch.setattr(photo_index, "PREPARED_DIR", tmp_path / "static" / "prepared")
    faces = {f"f{i}": {"key": f"x/p{i}.jpg", "box": [0.3, 0.2, 0.3, 0.4]} for i in range(12)}
    people = [{"id": n, "name": n.title(), "birth": b, "faces": f, "manual": 1, "parents": p, "partner": None} for n, b, f, p in (
        ("anna", None, ["f1", "f2"], []), ("paul", None, [], []), ("lea", "2019-06-01", [f"f{i}" for i in range(12)], ["anna", "paul"]))]
    monkeypatch.setattr(family, "all_faces", lambda: faces)
    monkeypatch.setattr(family, "people", lambda: [dict(p) for p in people])
    monkeypatch.setattr(photo_index, "load", lambda: {})
    monkeypatch.setattr(photo_index, "taken", lambda p, index=None: dates.get(p))
    from utils import faces as smart
    monkeypatch.setattr(smart, "for_file", lambda path, image: [(0.4, 0.2, 0.2, 0.3)])
    return paths


@pytest.fixture(autouse=True)
def fresh(monkeypatch, tmp_path):
    from utils import compositions
    monkeypatch.setattr(compositions, "OUTPUT_DIR", tmp_path / "out")
    monkeypatch.setattr(surprises, "REQUEST", tmp_path / "ask.json")
    monkeypatch.setattr(surprises, "SHOWN_FILE", tmp_path / "shown.json")
    from utils import board, duel, evening, home_board, home_scenes, presence, reactions
    monkeypatch.setattr(home_board, "STORE", tmp_path / "home.json")
    monkeypatch.setattr(presence, "STATE_FILE", tmp_path / "presence.json")
    from utils import daily, daily_scenes
    Image.new("RGB", (300, 200), (90, 60, 120)).save(tmp_path / "day.jpg")
    notes = {"title": "Ruin by the Sea", "by": "Arnold Böcklin", "date": "1881", "technique": "oil on fabric", "credit": "NASA"}
    monkeypatch.setattr(daily, "today", lambda kind: (str(tmp_path / "day.jpg"), notes))
    monkeypatch.setattr(daily_scenes, "_config", lambda: {"latitude": 50.6, "longitude": 3.1})
    home_board.add_word("C'est quand hier ?", "Léa")
    home_board.add_capsule("Coucou", "Papa", (date.today() + timedelta(days=9)).isoformat())
    home_board.set_menu(home_board.monday().isoformat(), ["Pâtes"] * 7)
    monkeypatch.setattr(home_scenes, "_config", lambda: {"presence_enabled": True, "presence_devices": [{"mac": "a", "name": "Léa"}],
                                                         "countdowns": [{"title": "Fête", "date": (date.today() + timedelta(days=3)).isoformat()}]})
    monkeypatch.setattr(evening, "STORE", tmp_path / "evening.json")
    monkeypatch.setattr(board, "FILE", tmp_path / "board.jsonl")
    monkeypatch.setattr(duel, "STATE", tmp_path / "duel.json")
    monkeypatch.setattr(duel, "RESULTS", tmp_path / "duels.json")
    monkeypatch.setattr(reactions, "STORE", tmp_path / "reactions.json")
    surprises._media.clear(), surprises._last.clear(), surprises._photos.clear()
    surprises._state.update(ready=None, thread=None, shown_at=None, slides=0, slot=0, asked=None)
    surprises._reveal.update(count=0, last=None)
    surprises._scenes.clear()


def test_every_idea_has_a_setting_and_a_switch():
    from web.routes_settings import SETTINGS
    view = (ROOT / "frontend/src/views/SurprisesView.vue").read_text(encoding="utf-8")
    for name in surprises.ALL:
        assert SETTINGS[f"surprise_{name}"] == ("bool", None, True)
        assert f'idea("{name}"' in view
    assert set(re.findall(r'idea\("(\w+)"', view)) == set(surprises.ALL)
    from slideshow import live
    assert set(surprise_scenes.scenes()) == set(surprises.SCREENS) and set(live.SCENES) == set(surprises.LIVE)


@pytest.mark.parametrize("name", surprises.SCREENS)
@pytest.mark.parametrize("size", [(640, 360), (360, 640)])
def test_screens(media, name, size):
    from utils import reactions
    reactions.add("prepared/x/p3.jpg", "love")
    image, photos = surprise_scenes.render(name, media, *size, random.Random(2))
    assert image.size == size and (photos or name in WITHOUT_PHOTOS) and set(photos) <= set(media)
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
    turns = len(ROTATING) + 2
    shown = _run(dict(NO_LIVE, **{f"surprise_{n}": False for n in surprises.PLAN}, surprises_every_minutes=20), media, 20 * turns)
    assert turns - 2 <= len(shown) <= turns and all(b[0] - a[0] >= 1200 for a, b in zip(shown, shown[1:]))
    assert set([n for n in names if n in ROTATING][:len(ROTATING)]) == set(ROTATING)
    assert shown[-1][1] in surprises._photos


def test_disabled_ideas_prepare_nothing(media, monkeypatch):
    names = []
    monkeypatch.setattr(surprise_scenes, "render", lambda name, *a: names.append(name))
    assert not _run(dict({f"surprise_{n}": False for n in surprises.TURNS}), media, 120) and not names
    assert not _run({"surprises_enabled": False}, media, 120) and not names
    _run(dict({f"surprise_{n}": n == "movie" for n in surprises.TURNS}), media, 60)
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


@pytest.fixture
def small_screen(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame
    from utils import sky
    monkeypatch.setattr(sky, "location", lambda config=None: (50.63, 3.06))
    pygame.display.init()
    return lambda size: pygame.display.set_mode(size)


@pytest.fixture
def song(tmp_path, monkeypatch):
    import shutil
    import subprocess
    from slideshow import live
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg absent")
    path = tmp_path / "la.wav"
    subprocess.run(["ffmpeg", "-v", "quiet", "-f", "lavfi", "-i", "sine=frequency=440:duration=8", str(path)], check=True)
    monkeypatch.setitem(live.MUSIC, "path", str(path))


@pytest.mark.parametrize("name", [n for n in surprises.LIVE if n != "visualizer"])
@pytest.mark.parametrize("size", [(640, 360), (360, 640)])
def test_live_scenes_play_and_only_report_what_changed(media, small_screen, name, size):
    import pygame
    from slideshow import live
    screen = small_screen(size)
    scene = live.prepare(name, media, *size, random.Random(3), lambda text: text, {}, asked=True)
    assert scene["first"].size == size and set(scene["photos"]) <= set(media)
    copy = pygame.Surface(size)  # ce que l'écran montre si on n'envoie que les zones annoncées
    started = []

    def show(surface, rects):
        if not started:
            copy.blit(pygame.image.frombytes(scene["first"].convert("RGB").tobytes(), size, "RGB"), (0, 0))
        started.append(1)
        for rect in rects:
            assert surface.get_rect().contains(rect)
            copy.blit(surface, rect, rect)
    assert live.play(scene, screen, *size, show, lambda: len(started) < 12, random.Random(1), seconds=4) > 1
    a, b = (Image.frombytes("RGB", size, pygame.image.tobytes(s, "RGB")) for s in (screen, copy))
    from PIL import ImageChops
    assert max(high for _low, high in ImageChops.difference(a, b).getextrema()) <= 8


def test_stars_only_at_night_but_shown_when_asked(media, small_screen):
    from slideshow import live
    noon, night = datetime(2027, 1, 1, 12), datetime(2027, 1, 1, 22)
    assert live.stars(media, 320, 180, random.Random(1), str, {}, now=noon) is None
    assert live.stars(media, 320, 180, random.Random(1), str, {}, now=noon, asked=True)
    assert live.stars(media, 320, 180, random.Random(1), str, {}, now=night)


def test_star_positions():
    from datetime import timezone
    from utils import star_map
    # Étoile polaire : à la hauteur de la latitude, plein nord, à toute heure
    for hour in (0, 7, 15):
        azimuth, altitude = star_map.horizontal(37.95, 89.26, 50.63, star_map.sidereal(datetime(2027, 1, 1, hour, tzinfo=timezone.utc), 3.06))
        assert abs(altitude - 50.63) < 1 and min(azimuth, 360 - azimuth) < 2
    # Sirius passe au sud vers 0 h (heure solaire) au Nouvel An, à 90 - 50,63 - 16,7 = 22,7 degrés
    azimuth, altitude = star_map.horizontal(101.29, -16.72, 50.63, star_map.sidereal(datetime(2027, 1, 1, 23, 50, tzinfo=timezone.utc), 3.06))
    assert abs(azimuth - 180) < 4 and abs(altitude - 22.7) < 0.5


def test_live_scene_goes_through_the_common_rhythm(media, small_screen):
    surprises.set_media(media)
    surprises.ask("train")
    path = surprises.pop({"surprise_train": False}, 320, 180)
    assert path and surprises.take_scene(path)["name"] == "train"
    assert surprises.take_scene(path) is None and surprises.photos_of(path)


def test_stars_need_a_place(admin_client, monkeypatch):
    from web import routes_settings as r
    monkeypatch.setattr(r, "is_slideshow_running", lambda: True)
    monkeypatch.setattr(r.sky, "location", lambda config=None: None)
    assert admin_client.post("/api/surprises/show", json={"name": "stars"}, headers=H).status_code == 409


def test_visualizer_follows_the_sound(media, small_screen, song, monkeypatch):
    import numpy
    from slideshow import live
    import pygame
    monkeypatch.setattr(pygame.mixer, "get_init", lambda: None)  # un autre test peut avoir ouvert le son
    screen = small_screen((640, 360))
    scene = live.prepare("visualizer", media, 640, 360, random.Random(3), str, {})
    edges = numpy.arange(2, 513, 10)
    loudest = int(live._levels(scene["samples"], 2.0, edges).argmax())
    assert edges[loudest] <= 440 / (live.MUSIC_RATE / live.WINDOW) + 1 and edges[loudest + 1] >= 440 / (live.MUSIC_RATE / live.WINDOW) - 1
    assert live.play(scene, screen, 640, 360, lambda s, r: None, lambda: True, seconds=1) > 1
    monkeypatch.setitem(live.MUSIC, "path", None)
    assert live.prepare("visualizer", media, 640, 360, random.Random(3), str, {}) is None


def test_visualizer_needs_a_background_music(admin_client, monkeypatch):
    from web import routes_settings as r
    monkeypatch.setattr(r, "is_slideshow_running", lambda: True)
    monkeypatch.setattr(r, "load_config", lambda: {})
    assert admin_client.post("/api/surprises/show", json={"name": "visualizer"}, headers=H).status_code == 409


@pytest.fixture
def portrait(tmp_path, small_screen):
    """Photo en hauteur préparée : nette au milieu, fond flou de chaque côté ; un « habillage » blanc posé sur la bande."""
    import piexif
    import pygame
    folder = tmp_path / "prepared" / "x"
    folder.mkdir(parents=True)
    image = Image.linear_gradient("L").resize((640, 360)).convert("RGB")
    image.paste((200, 60, 60), (200, 0, 440, 360))
    exif = piexif.dump({"Exif": {piexif.ExifIFD.UserComment: b"pimmich_bbox:200,0,240,360"}})
    image.save(folder / "a.jpg", exif=exif)
    image = Image.open(folder / "a.jpg").convert("RGB")
    screen = small_screen((640, 360))
    base = pygame.image.frombytes(image.tobytes(), image.size, "RGB")

    def draw():
        screen.blit(base, (0, 0))
        pygame.draw.rect(screen, (255, 255, 255), (50, 40, 30, 20))
    draw()
    return str(folder / "a.jpg"), image, base, screen, draw


def test_backdrop_moves_behind_the_clock_and_never_touches_the_photo(portrait):
    import pygame
    from slideshow.alive import Alive
    path, image, base, screen, _draw = portrait
    alive = Alive(path, base, image, {"surprise_pet": False}, now=1000.0)
    assert [tuple(b["box"]) for b in alive.bands] == [(0, 0, 200, 360), (440, 0, 200, 360)]
    before, moved = screen.copy(), 0
    for i in range(1, 60):
        rects, _wait = alive.step(screen, 1000 + i * 0.3)
        assert all(r.right <= 200 or r.left >= 440 for r in rects)
        moved += bool(rects)
    assert moved > 20
    assert screen.get_at((60, 50))[:3] == (255, 255, 255)
    assert screen.get_at((320, 180)) == before.get_at((320, 180)) and screen.get_at((20, 200)) != before.get_at((20, 200))
    assert Alive(path, base, image, {"surprise_backdrop": False, "surprise_pet": False}).step(screen)[0] == []


def test_pet_jumps_for_a_heart_then_leaves_the_photo_intact(portrait, monkeypatch):
    import pygame
    from slideshow.alive import Alive
    from utils import reactions
    path, image, base, screen, _draw = portrait
    event = {"photo": "ailleurs.jpg", "kind": "love", "at": 1003.0}
    monkeypatch.setattr(reactions, "latest_event", lambda since: event if since < event["at"] <= clock_now[0] else None)
    clock_now = [1000.0]
    alive = Alive(path, base, image, {"surprise_backdrop": False}, now=1000.0)
    alive.pet.update({"from": None, "until": 0.0})  # cette fois il ne venait pas de lui-même
    before, poses = pygame.image.tobytes(screen, "RGB"), {}
    for i in range(1, 130):
        clock_now[0] = 1000 + i * 0.1
        alive.step(screen, clock_now[0])
        if alive.shown:
            poses.setdefault(alive.shown[0], clock_now[0])
    assert poses["happy"] >= 1003 and alive.shown is None
    assert pygame.image.tobytes(screen, "RGB") == before
    assert Alive(path, base, image, {"surprise_pet": False}).pet is None
    assert not Alive("/x/message.jpg", base, image, {}).pet  # jamais sur un message


def test_pet_never_covers_the_clock(portrait):
    import pygame
    from slideshow.alive import Alive
    path, image, base, screen, _draw = portrait
    alive = Alive(path, base, image, {"surprise_backdrop": False})
    pygame.draw.rect(screen, (255, 255, 255), (20, 330, 60, 20))
    alive.set_overlay(screen)
    assert alive.pet["box"].x > 320
    pygame.draw.rect(screen, (255, 255, 255), (560, 330, 60, 20))
    alive.set_overlay(screen)
    assert alive.pet["box"] is None and alive.step(screen)[0] == []
