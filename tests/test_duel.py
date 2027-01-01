"""Duel de photos : votes depuis les téléphones, résultats, photo de la semaine, créneaux horaires des surprises."""
import random
import threading
import time
from datetime import datetime

import pytest
from PIL import Image

from utils import duel, reactions, surprise_scenes, surprises

SAME = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture(autouse=True)
def stores(monkeypatch, tmp_path):
    from utils import rate_limit
    monkeypatch.setattr(duel, "STATE", tmp_path / "duel.json")
    monkeypatch.setattr(duel, "RESULTS", tmp_path / "duels.json")
    monkeypatch.setattr(reactions, "STORE", tmp_path / "reactions.json")
    monkeypatch.setattr(reactions, "EVENT_FILE", tmp_path / "event.json")
    monkeypatch.setattr(surprises, "REQUEST", tmp_path / "ask.json")
    monkeypatch.setattr(surprises, "SHOWN_FILE", tmp_path / "shown.json")
    monkeypatch.setattr(rate_limit, "allow", lambda *a, **k: True)
    return tmp_path


def test_one_vote_per_device_and_results():
    first = duel.start(["a.jpg", "b.jpg"], now=1000)
    for device in ("x", "y", "z"):
        assert duel.vote(first["id"], 1, device, now=1010)
    assert duel.vote(first["id"], 0, "z", now=1020)  # changé d'avis
    assert duel.counts(duel.current(1030)) == [1, 2] and duel.winner(duel.current(1030)) == 1
    second = duel.start(["c.jpg", "a.jpg"], now=2000)
    assert duel.vote(first["id"], 1, "x", now=2010) is None  # duel précédent : fermé
    duel.vote(second["id"], 1, "x", now=2010)
    assert duel.points(0) == {"a.jpg": 2, "b.jpg": 2} and duel.points(1500) == {"a.jpg": 1}
    assert duel.current(2000 + duel.OPEN_SECONDS + 1) is None
    with pytest.raises(ValueError):
        duel.vote(second["id"], 3, "x")


def test_votes_arriving_together_are_all_counted():
    state = duel.start(["a.jpg", "b.jpg"])
    threads = [threading.Thread(target=duel.vote, args=(state["id"], i % 2, f"tel{i}")) for i in range(30)]
    [t.start() for t in threads], [t.join() for t in threads]
    assert duel.counts(duel.current()) == [15, 15]


def test_vote_api(client, monkeypatch, stores):
    from web import routes_play as r
    monkeypatch.setattr(r, "BASE_DIR", stores)
    monkeypatch.setattr(r, "is_slideshow_running", lambda: True)
    (stores / "static").mkdir()
    for name in "ab":
        (stores / "static" / f"{name}.jpg").write_bytes(b"x")
    assert client.get("/upload/duel").get_json() == {"success": True, "duel": None, "can_start": True}
    state = duel.start(["a.jpg", "b.jpg"])
    shown = client.get("/upload/duel").get_json()["duel"]
    assert shown["mine"] is None and shown["votes"] is None  # pas de résultats avant d'avoir voté
    assert client.post("/upload/duel", json={"id": state["id"], "side": "1"}, headers=SAME).status_code == 400
    assert client.post("/upload/duel", json={"id": state["id"], "side": True}, headers=SAME).status_code == 400
    voted = client.post("/upload/duel", json={"id": state["id"], "side": 1}, headers=SAME).get_json()
    assert voted["duel"]["votes"] == [0, 1] and voted["duel"]["mine"] == 1
    late = client.post("/upload/duel", json={"id": "00000000", "side": 1}, headers=SAME)
    assert late.status_code == 409 and late.get_json()["success"] is False and late.get_json()["duel"]
    assert client.post("/upload/duel/start", headers=SAME).get_json()["success"] and surprises.REQUEST.exists()
    monkeypatch.setattr(r, "load_config", lambda: {"surprise_duel": False})
    assert client.post("/upload/duel/start", headers=SAME).status_code == 403


def test_not_reachable_from_internet():
    from utils import remote_guests
    assert not {"guest_duel", "guest_duel_vote", "guest_duel_start"} & remote_guests.ALLOWED_ENDPOINTS


def test_photo_of_the_week(stores):
    folder = stores / "static" / "prepared" / "x"
    folder.mkdir(parents=True)
    media = []
    for i in range(3):
        Image.new("RGB", (160, 120), (i * 80, 90, 120)).save(folder / f"{i}.jpg")
        media.append(str(folder / f"{i}.jpg"))
    assert surprise_scenes.photo_week(media, 320, 180, random.Random(1), str) is None
    reactions.add("prepared/x/1.jpg", "love")
    state = duel.start(["prepared/x/0.jpg", "prepared/x/2.jpg"])
    for device in "ab":
        duel.vote(state["id"], 1, device)
    assert surprise_scenes.photo_week(media, 320, 180, random.Random(1), str)[1] == [media[2]]
    assert surprise_scenes.week_scores(time.time() + 8 * 86400) == {}


def test_time_slots(monkeypatch):
    monkeypatch.setitem(surprises.PLAN, "movie", {"hours": (18, 22), "days": (4,), "gap": 20 * 3600})
    surprises._last.clear()
    at = lambda day, hour: datetime(2027, 1, day, hour, 30).timestamp()  # noqa: E731  (le 1er janvier 2027 est un vendredi)
    assert surprises.due("movie", at(1, 19), {}) and not surprises.due("movie", at(1, 17), {}) and not surprises.due("movie", at(2, 19), {})
    assert not surprises.due("movie", at(1, 21), {"movie": at(1, 19)})
    names = surprises._next({}, at(1, 19))
    assert names.index("movie") < names.index("museum") and "movie" not in surprises._next({}, at(1, 12))  # les créneaux d'abord
    surprises._mark_shown("movie", at(1, 19))
    surprises._mark_shown("museum", at(1, 19))  # sans créneau : rien à retenir
    assert surprises._shown() == {"movie": at(1, 19)}
