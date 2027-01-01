"""Question du soir, défi photo de la semaine et dessin à plusieurs."""
import io
import random
from datetime import date, timedelta

import pytest
from PIL import Image

from utils import board, evening, surprise_scenes, surprises

SAME = {"Sec-Fetch-Site": "same-origin"}


@pytest.fixture(autouse=True)
def stores(monkeypatch, tmp_path):
    from utils import rate_limit
    monkeypatch.setattr(evening, "STORE", tmp_path / "evening.json")
    monkeypatch.setattr(evening, "LOCK", tmp_path / "evening.lock")
    monkeypatch.setattr(board, "FILE", tmp_path / "board.jsonl")
    monkeypatch.setattr(surprises, "REQUEST", tmp_path / "ask.json")
    monkeypatch.setattr(rate_limit, "allow", lambda *a, **k: True)
    return tmp_path


def test_questions_and_challenges_all_come_round():
    day = date(2027, 1, 4)  # un lundi
    assert len({evening.question(day + timedelta(days=i)) for i in range(len(evening.QUESTIONS))}) == len(evening.QUESTIONS)
    assert len({evening.challenge(day + timedelta(weeks=i)) for i in range(len(evening.CHALLENGES))}) == len(evening.CHALLENGES)
    assert len({evening.challenge(day + timedelta(days=i)) for i in range(7)}) == 1 != evening.challenge(day + timedelta(days=7))


def test_one_answer_per_phone():
    evening.answer("a", "La mer", "Léa")
    evening.answer("b", "Le goûter")
    evening.answer("a", "  La   montagne ", "Léa")
    assert [(a["name"], a["text"]) for a in evening.answers()] == [("", "Le goûter"), ("Léa", "La montagne")]
    with pytest.raises(ValueError):
        evening.answer("a", "   ")


@pytest.mark.parametrize("size", [(640, 360), (360, 640)])
def test_screens_with_and_without_answers(stores, size):
    for count in (0, 1, 6):
        for i in range(count):
            evening.answer(f"d{i}", "Une réponse assez longue pour tenir sur deux lignes, peut-être même trois " + str(i), "Prénom")
        assert surprise_scenes.question([], *size, random.Random(1), str)[0].size == size
    assert surprise_scenes.challenge([], *size, random.Random(1), str)[0].size == size


def test_question_api_shows_answers_only_after_answering(client):
    evening.answer("autre", "Dormir", "Tom")
    before = client.get("/upload/question").get_json()
    assert before["question"] and before["answers"] is None and before["count"] == 1
    assert client.post("/upload/question", json={"text": " "}, headers=SAME).status_code == 400
    assert client.post("/upload/question", json={"text": "Rire", "name": "Léa"}, headers=SAME).get_json()["success"]
    assert [a["text"] for a in client.get("/upload/question").get_json()["answers"]] == ["Dormir", "Rire"]


def test_challenge_photo_waits_for_approval_then_shows(client, monkeypatch, stores):
    from web import routes_guests, routes_play
    monkeypatch.setattr(routes_play, "PENDING_UPLOADS_DIR", stores / "pending")
    monkeypatch.setattr(routes_guests, "guest_photos_received", lambda saved, device, name: "ok")
    image = io.BytesIO()
    Image.new("RGB", (80, 60), (200, 30, 30)).save(image, "JPEG")
    sent = client.post("/upload/challenge", data={"photo": (io.BytesIO(image.getvalue()), "rouge.jpg"), "name": "Léa"}, headers=SAME)
    assert sent.get_json()["success"]
    pending = next((stores / "pending").iterdir())
    prepared = stores / "prepared"
    prepared.mkdir()
    assert evening.entries(prepared=prepared) == []
    (prepared / pending.name).write_bytes(image.getvalue())
    assert evening.entries(prepared=prepared) == [(str(prepared / pending.name), "Léa")]
    for bad in ("a.txt", "film.mp4"):
        assert client.post("/upload/challenge", data={"photo": (io.BytesIO(b"x"), bad)}, headers=SAME).status_code == 400


def test_board_shares_strokes(client, monkeypatch):
    from web import routes_play as r
    monkeypatch.setattr(r, "is_slideshow_running", lambda: True)
    assert client.post("/upload/board", json={"id": "x", "strokes": [{"c": 1, "w": 1, "p": [[0, 0]]}]}, headers=SAME).status_code == 409
    assert client.post("/upload/board/start", headers=SAME).get_json()["success"] and surprises.REQUEST.exists()
    state = client.get("/upload/board").get_json()
    strokes = [{"c": 1, "w": 1, "p": [[0.1, 0.1], [0.9, 2]]}, {"c": 2, "w": 0, "p": [[0.5, 0.5]]}]
    assert client.post("/upload/board", json={"id": state["id"], "strokes": strokes}, headers=SAME).get_json()["success"]
    got = client.get(f"/upload/board?id={state['id']}&from=1").get_json()
    assert got["strokes"] == [strokes[1]] and client.get("/upload/board?id=vieux&from=1").get_json()["strokes"][0]["p"][1] == [0.9, 1.0]
    for bad in ([{"c": 99, "w": 1, "p": [[0, 0]]}], [{"c": 1, "w": 1, "p": []}], [{"c": 1, "w": 1, "p": [["x", 1]]}], [{"c": 1}], "x"):
        assert client.post("/upload/board", json={"id": state["id"], "strokes": bad}, headers=SAME).status_code == 400
    picture = Image.open(io.BytesIO(board.picture(board.read()[1], 320, 180)))
    assert picture.size == (320, 180) and picture.getpixel((160, 90)) != board.PAPER


def test_board_on_screen(monkeypatch):
    monkeypatch.setenv("SDL_VIDEODRIVER", "dummy")
    import pygame
    from slideshow import live
    pygame.display.init()
    screen = pygame.display.set_mode((320, 180))
    board.add(board.start(), [{"c": 1, "w": 2, "p": [[0.2, 0.5], [0.8, 0.5]]}])
    scene = live.prepare("board", [], 320, 180, random.Random(1), str, {})
    rects = []
    live.play(scene, screen, 320, 180, lambda s, r: rects.extend(r), lambda: not rects)
    assert screen.get_at((160, 90))[:3] == pygame.Color(board.COLORS[1])[:3]
    monkeypatch.setattr(board, "IDLE_SECONDS", -1)
    assert live.play(scene, screen, 320, 180, lambda s, r: None, lambda: True) == 0  # plus personne : retour aux photos


def test_board_never_comes_alone():
    assert not surprises.due("board", 1_800_000_000, {})
