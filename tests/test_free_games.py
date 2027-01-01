"""Jeux sans photos : contenu, parties entières jouées par des joueurs simulés (avec l'écran de leur téléphone), règles et points."""
import json
import random
import sys
import time

import pytest

from utils import family_game as game
from utils import free_games as free

SAME = {"Sec-Fetch-Site": "same-origin"}
NAMES = ["Léa", "Paul", "Marie", "Tom", "Zoé", "Hugo"]


@pytest.fixture()
def table(sandbox, monkeypatch, tmp_path):
    monkeypatch.setattr(game, "STATE_FILE", tmp_path / "game.json")
    monkeypatch.setattr(game, "LOCK_FILE", tmp_path / "game.lock")
    monkeypatch.setattr(game, "PHOTOS_DIR", tmp_path / "photos")
    monkeypatch.setattr(free, "SEEN_FILE", tmp_path / "seen.json")
    monkeypatch.setattr(free, "tracks", lambda: [(f"{i}.mp3", f"Titre {i}") for i in range(5)])
    return tmp_path


def open_game(mode, players, rounds=4, seed=1, **timing):
    game.new_game({}, {}, rounds, mode=mode, timing=timing)
    ids = [game.join(name) for name in NAMES[:players]]
    random.seed(seed)
    assert game.start()
    return ids


def edit(change):
    state = game.current()
    change(state)
    game._save(state)


def go_to(phase, number=None):
    """Avance jusqu'à l'étape voulue."""
    for _ in range(300):
        kind, n, _left = game.phase(game.current())
        if kind == phase and number in (None, n):
            return
        assert game.skip(), f"{phase} jamais atteinte (étape {kind})"
    raise AssertionError(phase)


def play(ui, rng):
    """Ce que ferait un joueur devant cet écran."""
    kind = ui["type"]
    if kind == "choices":
        return rng.choice([i for i in ui["items"] if not i.get("off")])["v"] if any(not i.get("off") for i in ui["items"]) else None
    return {"text": lambda: "réponse " + rng.choice("abcdefgh"), "fields": lambda: [ui["big"] + rng.choice("aeiou") for _ in ui["fields"]],
            "flags": lambda: [i["v"] for i in ui["items"] if rng.random() < .3], "reflex": lambda: rng.randint(150, 900),
            "letters": lambda: rng.choice([x for x in free.LETTERS if x not in ui["tried"]]),
            "draw": lambda: {"strokes": [{"c": 1, "w": 9, "p": [10, 10, 500, 700]}], "final": True}, "info": lambda: None}[kind]()


def test_content_is_well_formed():
    for name in ("quiz", "quiz_enfants", "emoji"):
        assert len(free.deck(name)) >= 40
        for row in free.deck(name):
            assert len(row) == 6 and all(row) and len(set(row[2:])) == 4, row
    assert all(r[0] in "VF" and len(r) == 3 for r in free.deck("vrai_faux")) and all(int(r[1]) > 0 for r in free.deck("estimations"))
    assert all(len(r) == 2 and len(r[0].split(";")) == 3 for r in free.deck("intrus")) and all(len(r) == 2 for r in free.deck("prefere") + free.deck("menteur"))
    assert all(len(r[1].split(";")) == 4 and free.norm(r[0]) not in map(free.norm, r[1].split(";")) for r in free.deck("mot_interdit"))
    for name in ("quiz", "emoji", "mots_dessin", "mot_interdit", "vrai_faux", "prefere"):
        keys = [r[1] if name in ("quiz", "vrai_faux", "emoji") else r[0] for r in free.deck(name)]
        assert len(keys) == len(set(keys)), name


@pytest.mark.parametrize("mode", list(free.MODES))
def test_whole_game_with_simulated_players(table, mode):
    from utils import game_screen
    rng = random.Random(mode)
    players = open_game(mode, 6)
    seen, moves = set(), 0
    for _ in range(3000):
        state = game.current()
        kind, number, left = game.phase(state)
        if kind == "podium":
            break
        assert kind not in ("over", "lobby")
        question = state["questions"][number]
        if (number, kind) not in seen:
            seen.add((number, kind))
            assert game_screen.frame(state, time.time(), 480, 270, "http://x/jeu").size == (480, 270)
            game.admin_view(state)
        acted = False
        for player in players * 2:  # deux choix de suite dans « Tu préfères ? »
            view = game.public_view(game.current(), player)
            text = json.dumps(view)
            assert not any(p in text for p in players)  # l'identifiant d'un joueur est sa clé : jamais montré
            if question["kind"] == "closest":
                acted = view["phase"] == "question" and game.answer(player, rng.randint(1, 5000)) or acted
                continue
            if (view["phase"], view.get("number")) != (kind, number + 1):
                break
            value = play(view["ui"], rng)
            if value is not None:
                acted = game.act(player, value)["ok"] or acted
        moves += acted
        if game.phase(game.current())[:2] == (kind, number):
            game.skip()
    else:
        raise AssertionError("partie sans fin")
    assert moves and {k for _n, k in seen} >= ({"show"} if mode == "telephone" else {"question", "reveal"} if mode != "loup" else {"night", "dawn", "reveal"})
    view = game.public_view(game.current(), players[0])
    assert view["phase"] == "podium" and len(view["ranking"]) == 6 and (any(r["score"] for r in view["ranking"]) or mode == "dessin")
    assert game_screen.frame(game.current(), time.time(), 480, 270, "http://x/jeu").size == (480, 270)


def test_minimum_players_and_questions_not_repeated(table):
    game.new_game({}, {}, 4, mode="loup")
    for name in NAMES[:4]:
        game.join(name)
    assert not game.start() and game.public_view(game.current())["min_players"] == 5
    rng, rows = random.Random(1), [["a"], ["b"], ["c"], ["d"]]
    first, second = free.draw_deck("essai", 2, rng, rows), free.draw_deck("essai", 2, rng, rows)
    assert sorted(first + second) == rows and len(free.draw_deck("essai", 3, rng, rows)) == 3


def test_quiz_speed_and_answer_hidden(table):
    a, b = open_game("quiz", 2, auto_reveal=False)
    right = game.current()["questions"][0]["answer"]
    assert "answer" not in game.public_view(game.current(), a)
    assert game.act(a, right)["ok"] and not game.act(a, right)["ok"] and not game.act("inconnu", right)["ok"] and not game.act(b, 9)["ok"]
    game.act(b, (right + 1) % 4)
    points = game.round_points(game.current(), 0)
    assert 90 <= points[a] <= 100 and points[b] == 0


def test_sudden_death_stops_with_the_last_player(table):
    a, b = open_game("vrai_faux", 2)
    right = game.current()["questions"][0]["answer"]
    game.act(a, right), game.act(b, 1 - right)
    go_to("reveal", 0)
    game.skip()
    assert game.phase(game.current())[0] == "podium"


def test_petit_bac_votes_and_points(table):
    a, b, c = open_game("bac", 3)
    edit(lambda s: s["questions"][0].update(letter="E"))
    game.act(a, ["Éléphant", "Étoile", "Banane", "", "Euh"])
    game.act(b, ["elephant", "Eau", "", "", ""])
    game.act(c, ["", "", "", "", ""])
    go_to("vote", 0)
    flags = {free.norm(i["t"].split(" : ")[1]): i["v"] for i in game.public_view(game.current(), c)["ui"]["items"]}
    assert set(flags) == {"elephant", "etoile", "eau", "euh"}  # « Banane » ne commence pas par E
    assert not any(i["t"].endswith("Étoile") for i in game.public_view(game.current(), a)["ui"]["items"])
    game.act(b, [flags["euh"]]), game.act(c, [flags["euh"]]), game.act(a, [])
    assert game.round_points(game.current(), 0) == {a: 30, b: 30, c: 0}


def test_answers_compare_in_capitals():
    from utils.free_games import norm
    assert norm("DES ŒUFS") == norm("Des œufs") == norm("oeufs") and norm("L'ÉTÉ !") == norm("été")


def test_liar_points_and_true_answer_refused(table):
    a, b, c = open_game("menteur", 3)
    truth = game.current()["questions"][0]["answer"]
    refused = game.act(a, truth.upper())
    assert not refused["ok"] and refused["message"]
    game.act(a, "Un gros mensonge"), game.act(b, "un gros mensonge."), game.act(c, "Autre chose")
    go_to("vote", 0)
    items = {i["t"]: i for i in game.public_view(game.current(), c)["ui"]["items"]}
    assert len(items) == 3 and items["Autre chose"]["off"] and not game.act(c, items["Autre chose"]["v"])["ok"]
    game.act(c, items["Un gros mensonge"]["v"]), game.act(a, items[truth]["v"])
    assert game.round_points(game.current(), 0) == {a: 150, b: 50, c: 0}


def test_impostor_never_sees_the_word(table):
    players = open_game("imposteur", 4)
    state = game.current()
    question, seats = state["questions"][0], state["seats"]
    impostor = seats[question["impostor"]]
    others = [p for p in players if p != impostor]
    word = f'"{question["word"]}"'
    assert word not in json.dumps(game.public_view(state, impostor), ensure_ascii=False)
    assert all(word in json.dumps(game.public_view(state, p), ensure_ascii=False) for p in others)
    go_to("question", 0)
    assert not game.act(others[0], f"c'est {question['word']}")["ok"]
    for p in players:
        game.act(p, "indice")
    go_to("vote", 0)
    for p in others:
        assert game.act(p, question["impostor"])["ok"]
    assert not game.act(impostor, question["impostor"])["ok"]
    assert game.round_points(game.current(), 0) == {impostor: 0, **{p: 100 for p in others}}


def test_draw_and_guess(table):
    a, b, c = open_game("dessin", 3)
    edit(lambda s: s["questions"][0].update(word="éléphant"))
    state = game.current()
    drawer = state["seats"][state["questions"][0]["drawer"]]
    x, y = [p for p in (a, b, c) if p != drawer]
    assert "éléphant" not in json.dumps(game.public_view(state, x), ensure_ascii=False)
    before = game.STATE_FILE.read_text()
    assert game.act(drawer, {"strokes": [{"c": 2, "w": 9, "p": [1, 2, 3000, -4]}, {"c": "x"}, "nul"]})["ok"]
    assert free.load_drawing(state, 0, state["questions"][0]["drawer"]) == [{"c": 2, "w": 9, "p": [1, 2, 1000, 0]}] and game.STATE_FILE.read_text() == before
    assert game.act(x, "elefant")["message"] == "Presque !" and "essayez" in game.act(x, "maison")["message"]
    assert game.act(x, "un Elephant")["ok"] and not game.act(x, "elephant")["ok"]
    game.act(y, "éléphant")
    points = game.round_points(game.current(), 0)
    assert points[drawer] == 80 and points[x] >= points[y] > 0
    assert game.phase(game.current())[2] < 1  # tout le monde a trouvé : la réponse arrive


def test_word_with_balloons(table):
    a, b = open_game("pendu", 2)
    edit(lambda s: s["questions"][0].update(word="île déserte"))
    assert game.public_view(game.current(), a)["ui"]["big"] == "_ _ _   _ _ _ _ _ _ _"
    for letter in "ILDSER":
        assert game.act(a, letter)["ok"]
    assert not game.act(b, "E")["ok"] and not game.act(b, "EE")["ok"] and game.act(b, "Z")["ok"]
    assert game.act(b, "T")["ok"] and game.phase(game.current())[2] < 1
    assert game.round_points(game.current(), 0) == {a: 170, b: 70}


def test_forbidden_word_teams(table):
    open_game("mot_interdit", 4)
    state = game.current()
    q, seats = state["questions"][0], state["seats"]
    speaker, mate = seats[q["speaker"]], next(p for i, p in enumerate(seats) if i % 2 == q["team"] and i != q["speaker"])
    rival = next(p for i, p in enumerate(seats) if i % 2 != q["team"])
    word = q["words"][0][0]
    assert word not in json.dumps(game.public_view(state, speaker), ensure_ascii=False)  # pas encore prêt
    assert not game.act(mate, "go")["ok"] and game.act(speaker, "go")["ok"]
    go_to("question", 0)
    big = lambda p: game.public_view(game.current(), p)["ui"].get("big")
    assert big(speaker) == big(rival) == word != big(mate)
    assert not game.act(mate, "ok")["ok"] and not game.act(speaker, "buzz")["ok"] and not game.act(rival, "ok")["ok"]
    assert game.act(speaker, "ok")["ok"] and game.act(rival, "buzz")["ok"] and game.act(speaker, "pass")["ok"]
    points = game.round_points(game.current(), 0)
    assert points[speaker] == points[mate] == 30 and points[rival] == 15


def test_telephone_passes_from_player_to_player(table):
    open_game("telephone", 3)
    seats = game.current()["seats"]
    for i, p in enumerate(seats):
        game.act(p, f"phrase {i}")
    go_to("question", 1)
    assert game.public_view(game.current(), seats[1])["ui"]["big"] == "phrase 0"  # la phrase du voisin
    game.act(seats[1], {"strokes": [{"c": 0, "w": 9, "p": [5, 5]}], "final": True})
    go_to("question", 2)
    ui = game.public_view(game.current(), seats[2])["ui"]
    assert ui["type"] == "text" and ui["drawing"] == "/jeu/drawing?q=1&s=1"
    go_to("show", 3)
    view = free.screen(game.current(), 3, "show", 0, lambda text, **kw: text % kw if kw else text)
    assert view["big"] == "phrase 0" and view["drawing"]  # la phrase et son dessin ensemble
    assert not game.act(seats[0], 0)["ok"] and not game.act(seats[1], 2)["ok"]  # ni soi-même, ni quelqu'un qui n'est pas à l'écran
    assert game.act(seats[1], 0)["ok"] and game.act(seats[2], 1)["ok"] and not game.act(seats[2], 0)["ok"]  # un seul cœur par écran
    assert game.round_points(game.current(), 3) == {seats[0]: 20, seats[1]: 20, seats[2]: 0}
    assert [i["v"] for i in game.public_view(game.current(), seats[0])["ui"]["items"]] == [1]
    go_to("show", 4)  # dernière phrase : seule à l'écran
    view = free.screen(game.current(), 4, "show", 0, lambda text, **kw: text % kw if kw else text)
    assert view["big"] and view.get("drawing") is None


@pytest.mark.parametrize("count, seconds", [(3, 36), (6, 108), (8, 144), (12, 144)])
def test_telephone_final_show_stays_short(table, monkeypatch, count, seconds):
    monkeypatch.setattr(sys.modules[__name__], "NAMES", [f"Joueur {i}" for i in range(count)])
    open_game("telephone", count)
    state = game.current()
    shows = [n for n, q in enumerate(state["questions"]) if q["task"] == "show"]
    assert sum(s for n in shows for _k, s in free.steps(state, n)) == seconds


def test_werewolf_night_vote_and_victory(table):
    open_game("loup", 5)
    edit(lambda s: s.update(roles=["loup", "voyante", "garde", "villageois", "villageois"]))
    seats = game.current()["seats"]
    look = lambda i: " ".join(game.public_view(game.current(), seats[i])["ui"]["lines"])
    assert "Loup-garou" not in look(3) and "dévorer" in look(0)
    assert game.act(seats[0], 3)["ok"] and game.act(seats[1], 0)["ok"] and game.act(seats[2], 3)["ok"]
    assert "est : Loup-garou" in look(1)
    go_to("dawn", 0)
    assert free._wolf(game.current(), 0, "dawn")[:2] == ({0, 1, 2, 3, 4}, None)  # protégé par le garde
    go_to("vote", 0)
    assert not game.act(seats[0], 0)["ok"]
    for i, target in enumerate([4, 4, 4, 4, 0]):
        assert game.act(seats[i], target)["ok"]
    go_to("night", 1)
    assert not game.act(seats[4], 0)["ok"]  # éliminé
    game.act(seats[0], 3)
    go_to("vote", 1)
    for i in (1, 2):
        game.act(seats[i], 0)
    go_to("reveal", 1)
    assert "Le village a gagné" in look(3)
    assert game.round_points(game.current(), 1) == {seats[0]: 0, seats[1]: 250, seats[2]: 250, seats[3]: 200, seats[4]: 200}
    game.skip()
    assert game.phase(game.current())[0] == "podium"


def test_estimation_has_its_unit(table):
    open_game("prix", 1, auto_reveal=False)
    edit(lambda s: s["questions"][0].update(answer=8849, unit="m"))
    go_to("reveal", 0)
    assert game.public_view(game.current())["answer"] == "8 849 m"


def test_blind_test_needs_music(table, monkeypatch):
    monkeypatch.setattr(free, "tracks", lambda: [("a.mp3", "A")])
    assert game.new_game({}, {}, 4, mode="blind") is None


def test_pages(client, admin_client, table, monkeypatch):
    from utils import rate_limit
    monkeypatch.setattr(rate_limit, "allow", lambda *a: True)
    modes = client.get("/jeu/modes").get_json()["modes"]
    assert {m["key"] for m in modes if not m["photos"]} == set(free.MODES)
    assert client.post("/jeu/new", json={"mode": "loup"}, headers=SAME).get_json()["success"]
    client.post("/jeu/join", json={"name": "Léa"}, headers=SAME)
    refused = client.post("/jeu/start", json={}, headers=SAME)
    assert refused.status_code == 400 and "5" in refused.get_json()["message"]
    game.stop()
    client.post("/jeu/new", json={"mode": "dessin"}, headers=SAME)
    client.post("/jeu/join", json={"name": "Léa"}, headers=SAME)
    game.join("Paul")
    assert client.post("/jeu/start", json={}, headers=SAME).status_code == 200
    ui = client.get("/jeu/state").get_json()["ui"]
    value = {"strokes": [{"c": 0, "w": 9, "p": [1, 1, 2, 2]}]} if ui["type"] == "draw" else "maison bleue"
    assert client.post("/jeu/act", json={"value": value}, headers=SAME).get_json()["success"]
    if ui["type"] == "draw":
        assert client.get(ui["own"]).get_json()["strokes"]
    assert client.get("/jeu/drawing").status_code == 404
    assert admin_client.get("/api/game/status").get_json()["phase"] == "question"
