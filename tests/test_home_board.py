"""Tableau familial : mots d'enfants, capsules scellées, menus, écran du matin, présence, dodos."""
import random
from datetime import date, datetime, timedelta

import pytest

from utils import family, family_calendar, home_board, home_scenes, presence, surprises

H = {"Sec-Fetch-Site": "same-origin"}
URL = "/api/family_board"
DAY = date(2026, 7, 16)  # un jeudi


@pytest.fixture(autouse=True)
def alone(tmp_path, monkeypatch):
    config = {}
    monkeypatch.setattr(home_board, "STORE", tmp_path / "board.json")
    monkeypatch.setattr(presence, "STATE_FILE", tmp_path / "presence.json")
    monkeypatch.setattr(home_scenes, "_config", lambda: config)
    monkeypatch.setattr(family, "people", lambda: [])
    return config


def _scene(name, **more):
    return home_scenes.SCENES[name]([], 640, 360, random.Random(1), str, **more)


def test_nothing_written_nothing_shown():
    assert all(_scene(name) is None for name in home_scenes.SCENES)


def test_sealed_capsule_keeps_its_secret(admin_client):
    opens = (date.today() + timedelta(days=30)).isoformat()
    data = admin_client.post(URL, json={"kind": "capsules", "text": "Le secret", "who": "Papa", "date": opens}, headers=H)
    assert data.status_code == 200 and "Le secret" not in data.get_data(as_text=True)
    assert "Le secret" not in admin_client.get(URL).get_data(as_text=True)
    capsule, = home_board.capsules(date.today() + timedelta(days=30))
    assert capsule["text"] == "Le secret" and capsule["opened"]
    assert _scene("capsule") and _scene("capsule", today=date.today() + timedelta(days=36))
    assert _scene("capsule", today=date.today() + timedelta(days=37)) is None  # montrée une semaine


def test_api(admin_client, client):
    monday = home_board.monday().isoformat()
    word = admin_client.post(URL, json={"kind": "words", "text": " Encore ! ", "who": "Léa"}, headers=H).get_json()["words"][0]
    assert word["text"] == "Encore !" and word["date"] == date.today().isoformat()
    assert admin_client.post(URL, json={"kind": "menus", "week": monday, "days": ["Pâtes"] + [""] * 6}, headers=H).get_json()["menus"][0]["days"][0] == "Pâtes"
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    for bad in ({}, {"kind": "words", "text": " "}, {"kind": "words", "text": ["x"]}, {"kind": "words", "text": "x", "date": tomorrow},
                {"kind": "words", "text": "x", "date": "hier"}, {"kind": "capsules", "text": "x"}, {"kind": "capsules", "text": "x", "date": date.today().isoformat()},
                {"kind": "capsules", "text": "x", "date": "2999-01-01"}, {"kind": "menus", "week": monday, "days": ["x"]},
                {"kind": "menus", "week": tomorrow if date.today().weekday() != 6 else date.today().isoformat(), "days": [""] * 7}, {"kind": "autre", "delete": "x"}):
        assert admin_client.post(URL, json=bad, headers=H).status_code == 400, bad
    assert admin_client.post(URL, json={"kind": "words", "delete": "inconnu"}, headers=H).status_code == 404
    assert not admin_client.post(URL, json={"kind": "words", "delete": word["id"]}, headers=H).get_json()["words"]


def test_login_needed(client):
    assert client.get(URL).status_code in (302, 401) and client.post(URL, json={"kind": "words", "text": "x"}, headers=H).status_code in (302, 401, 403)


def test_menu_only_while_days_remain():
    home_board.set_menu("2026-07-13", ["Soupe", "", "", "Riz", "", "", ""])
    assert _scene("menu", today=DAY) and _scene("menu", today=DAY + timedelta(days=1)) is None


def test_morning_shows_what_it_knows(alone, monkeypatch):
    monkeypatch.setattr("slideshow.weather.get_weather_and_forecast", lambda config: None)
    monkeypatch.setattr(family_calendar, "upcoming", lambda *a: [{"title": "Dentiste", "when": datetime(2026, 7, 17, 9), "all_day": False}])
    now = datetime(2026, 7, 16, 7)
    assert _scene("morning", now=now) is None  # le rendez-vous est demain
    monkeypatch.setattr("slideshow.weather.get_weather_and_forecast", lambda config: {"current": {"main": {"temp": 3.6}, "weather": [{"icon": "13d", "description": "neige"}]}})
    assert home_scenes._weather_lines({}, now, str) == ("13d", 4, ["Neige"]) and _scene("morning", now=now)


def test_who_is_home(alone):
    alone.update(presence_enabled=True, presence_devices=[{"mac": "aa", "name": "Léa"}, {"mac": "bb", "name": "Léa"}, {"mac": "cc", "name": "Tom"}])
    presence.save_state({"bb": {"present": True}})
    assert _scene("whoshome")
    alone["presence_enabled"] = False
    assert _scene("whoshome") is None


def test_next_event(alone):
    alone.update(countdowns=[{"title": "Mer", "date": "2026-07-28"}, {"title": "Loin", "date": "2027-07-01"}],
                 family_dates=[{"kind": "birthday", "name": "Tom", "date": "2018-07-19"}])
    assert home_scenes.next_event(alone, DAY) == (3, "Tom", True) and home_scenes.next_event(alone, date(2026, 7, 20)) == (8, "Mer", False)
    assert home_scenes.next_event(alone, date(2026, 8, 1)) is None
    for day in (DAY, date(2026, 7, 18), date(2026, 7, 19)):
        assert _scene("sleeps", today=day)


def test_no_line_starts_with_a_question_mark():
    from PIL import Image, ImageDraw
    d = ImageDraw.Draw(Image.new("RGB", (10, 10)))
    font = home_scenes._font(home_scenes.HANDWRITING, 40)
    for width in range(60, 700, 20):
        lines = home_scenes._lines(d, "« Maman, c'est quand hier ? »", font, width)
        assert not any(line[:1] in "?»" for line in lines) and " ".join(lines) == "« Maman, c'est quand hier ? »"


def test_morning_slot():
    at = lambda hour: datetime(2026, 7, 16, hour).timestamp()  # noqa: E731
    assert surprises.due("morning", at(7), {}) and not surprises.due("morning", at(11), {}) and not surprises.due("morning", at(7), {"morning": at(7) - 600})


def test_show_button_says_what_is_missing(admin_client, monkeypatch):
    from web import routes_settings as r
    asked = []
    monkeypatch.setattr(r, "is_slideshow_running", lambda: True)
    monkeypatch.setattr(r, "load_config", lambda: {})
    monkeypatch.setattr(r.surprises, "ask", asked.append)

    def show(name):
        return admin_client.post("/api/surprises/show", json={"name": name}, headers=H)
    for name in ("growing", "firsts", "tree", "kidwords", "capsule", "menu", "whoshome", "sleeps"):
        assert show(name).status_code == 409 and show(name).get_json()["message"], name
    home_board.add_word("Encore !")
    assert show("kidwords").status_code == 200 and show("museum").status_code == 200 and asked == ["kidwords", "museum"]
