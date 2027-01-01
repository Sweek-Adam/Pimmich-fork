"""
Jeux sans photos : quiz, petit bac, dessine et devine, le menteur, l'imposteur, loup-garou, mot interdit...

Ils partagent la partie, les points et le déroulé de utils/family_game.py, qui délègue ici tout ce qui leur est propre :
  - begin(state)       : questions et rôles, une fois les joueurs connus ;
  - steps(state, n)    : étapes d'une manche ;
  - act(...)           : ce que fait un joueur (réponse, vote, dessin, lettre...) ;
  - points(state, n)   : points de la manche, toujours recalculés à partir des réponses ;
  - phone(...)         : description de l'écran du téléphone (dessinée par templates/game.html.jinja) ;
  - screen(...)        : description de l'écran du cadre (dessinée par utils/free_games_screen.py).

Les joueurs sont désignés par leur place (« seat ») : leur identifiant est aussi leur clé, il ne sort jamais d'ici.
Le contenu est dans resources/games/*.txt (en français, une ligne par question, facile à compléter).
"""
import difflib
import json
import random
import re
import unicodedata
from collections import Counter
from pathlib import Path

from utils.message_renderer import N_

BASE_DIR = Path(__file__).resolve().parent.parent
CONTENT_DIR = BASE_DIR / "resources" / "games"
SEEN_FILE = BASE_DIR / "cache" / "game_seen.json"  # questions déjà posées : les autres d'abord
MUSIC_DIR = BASE_DIR / "static" / "music"

MODES = {
    "quiz": N_("Quiz culture générale"), "quiz_enfants": N_("Quiz des enfants"), "prefere": N_("Tu préfères ?"),
    "epreuves": N_("Calcul et réflexes"), "vrai_faux": N_("Vrai ou faux express"), "emoji": N_("Emoji mystère"),
    "prix": N_("Le juste chiffre"), "bac": N_("Petit bac"), "menteur": N_("Le menteur"), "imposteur": N_("L'imposteur"),
    "qui_de_nous": N_("Qui de nous ?"), "dessin": N_("Dessine et devine"), "telephone": N_("Téléphone dessiné"),
    "pendu": N_("Le mot en ballons"), "mot_interdit": N_("Mot interdit"), "loup": N_("Loup-garou"), "blind": N_("Blind test"),
}
MIN_PLAYERS = {"prefere": 2, "bac": 2, "menteur": 2, "imposteur": 3, "qui_de_nous": 2, "dessin": 2, "telephone": 3, "mot_interdit": 4, "loup": 5}
KINDS = {"choix", "prefere", "reflexe", "bac", "menteur", "imposteur", "qui", "dessin", "tel", "pendu", "interdit", "loup"}
RULES = {
    "quiz": [N_("Une question, quatre réponses."), N_("Plus vous répondez tôt, plus vous gagnez de points !")],
    "quiz_enfants": [N_("Des questions faciles pour les plus jeunes."), N_("Plus vous répondez tôt, plus vous gagnez de points !")],
    "prefere": [N_("Dites ce que vous préférez, puis devinez l'avis de la majorité."), N_("100 points si vous devinez la majorité.")],
    "epreuves": [N_("Des mini-épreuves : calcul, couleur piège, intrus, réflexes."), N_("Il faut être rapide !")],
    "vrai_faux": [N_("Vrai ou faux ? Une erreur, et vous êtes éliminé !"), N_("Le dernier en course l'emporte.")],
    "emoji": [N_("Trouvez le film, le conte ou l'expression caché derrière les émojis."), N_("Plus vous répondez tôt, plus vous gagnez de points !")],
    "prix": [N_("Un nombre à estimer : une hauteur, une distance, une date..."), N_("Le plus proche marque 100 points, puis 60, 30 et 10.")],
    "bac": [N_("Une lettre, cinq catégories : un mot pour chacune."), N_("Puis signalez les réponses que vous refusez."),
            N_("20 points par réponse unique, 10 si un autre joueur a la même.")],
    "menteur": [N_("Inventez une fausse réponse qui a l'air vraie."), N_("Puis trouvez la vraie parmi toutes les réponses."),
                N_("100 points pour la vraie, 50 par joueur piégé.")],
    "imposteur": [N_("Tous reçoivent le même mot secret, sauf l'imposteur."), N_("Chacun écrit un indice, ni trop clair ni trop vague."),
                  N_("Puis votez pour démasquer l'imposteur !")],
    "qui_de_nous": [N_("Une question sur la famille : votez pour quelqu'un."), N_("100 points si vous votez comme la majorité.")],
    "dessin": [N_("Un joueur dessine un mot sur son téléphone, le dessin apparaît ici."), N_("Les autres écrivent leurs réponses, autant qu'ils veulent."),
               N_("Trouver tôt rapporte plus ; le dessinateur gagne aussi des points.")],
    "telephone": [N_("Écrivez une phrase ; le suivant la dessine, un autre décrit le dessin..."), N_("À la fin, tout défile ici : aimez vos moments préférés !")],
    "pendu": [N_("Tous ensemble : proposez des lettres pour trouver le mot."), N_("Chaque erreur fait éclater un ballon : il y en a huit.")],
    "mot_interdit": [N_("Deux équipes. L'orateur fait deviner des mots à voix haute, sans dire les mots interdits."),
                     N_("L'autre équipe surveille et peut buzzer."), N_("30 points par mot trouvé, 15 par faute buzzée.")],
    "loup": [N_("La nuit, les loups choisissent une victime. Le jour, tout le monde débat et vote."),
             N_("La voyante découvre un rôle par nuit, le garde protège quelqu'un."), N_("Cachez votre téléphone !")],
    "blind": [N_("Écoutez l'extrait et trouvez le morceau."), N_("Plus vous répondez tôt, plus vous gagnez de points !")],
}
COLORS = [(N_("Rouge"), "#e53935"), (N_("Bleu"), "#1e6fe0"), (N_("Vert"), "#2e9e4f"), (N_("Jaune"), "#f5c518"), (N_("Violet"), "#8e44ad"), (N_("Orange"), "#f57c00")]
ROLES = {"loup": N_("Loup-garou"), "voyante": N_("Voyante"), "garde": N_("Garde"), "villageois": N_("Villageois")}
BALLOONS = 8
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DRAW_MAX_POINTS = 12000
_decks = {}


# --- Contenu ---

def deck(name):
    if name not in _decks:
        try:
            lines = (CONTENT_DIR / f"{name}.txt").read_text(encoding="utf-8").splitlines()
        except OSError:
            lines = []
        _decks[name] = [[part.strip() for part in line.split("|")] for line in lines if line.strip() and not line.startswith("#")]
    return _decks[name]


def draw_deck(name, count, rng, rows=None):
    """Tire des lignes au hasard, en commençant par celles qui n'ont pas encore été posées sur ce cadre."""
    rows = deck(name) if rows is None else rows
    try:
        seen = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    done = seen.get(name) or []
    fresh = [r for r in rows if r[0] + r[-1] not in done]
    rng.shuffle(fresh)
    if len(fresh) < count:  # tout a été vu : on recommence
        again = [r for r in rows if r not in fresh]
        rng.shuffle(again)
        fresh, done = fresh + again, []
    chosen = fresh[:count]
    seen[name] = done + [r[0] + r[-1] for r in chosen]
    try:
        SEEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        SEEN_FILE.write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return chosen


def norm(text):
    """Texte comparable : sans accents, majuscules, ponctuation ni article."""
    text = unicodedata.normalize("NFKD", str(text or "").lower().replace("œ", "oe")).encode("ascii", "ignore").decode().lower()
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    return re.sub(r"^(le|la|les|l|un|une|des|du|de la|de l|de|d|au|aux|a)\s+(?=\S)", "", text)


def tracks():
    """Morceaux du cadre utilisables pour le blind test : [(fichier, titre)]."""
    if not MUSIC_DIR.is_dir():
        return []
    out = {}
    for f in sorted(MUSIC_DIR.iterdir()):
        if f.suffix.lower() in (".mp3", ".ogg", ".flac", ".wav") and not f.name.startswith("."):
            title = " ".join(re.sub(r"\([^)]*\)|\[[^]]*\]", "", f.stem).replace("_", " ").split())
            out.setdefault(title or f.stem, f.name)
    return [(name, title) for title, name in out.items()]


def available(mode):
    return mode != "blind" or len(tracks()) >= 4


# --- Début de la partie ---

def _quiz(rows, rng, prompt=None, big=None):
    out = []
    for row in rows:
        options = row[2:6]
        rng.shuffle(options)
        out.append({"kind": "choix", "theme": row[0], "text": prompt or row[1], "big": row[1] if big else None, "options": options,
                    "answer": options.index(row[2]), "effect": "speed"})
    return out


def _trial(i, rng):
    """Une mini-épreuve (dans l'ordre : calcul, couleur, intrus, réflexe)."""
    kind = i % 4
    if kind == 0:
        a, b = rng.randint(3, 9), rng.randint(3, 9)
        c = rng.randint(2, 20)
        big, answer = rng.choice([(f"{a} × {b}", a * b), (f"{a * b} + {c}", a * b + c), (f"{a * b + c} − {c}", a * b), (f"{a} × {b} + {c}", a * b + c)])
        wrong = {answer + d for d in (-10, -2, -1, 1, 2, 10) if answer + d > 0}
        options = rng.sample(sorted(wrong), 3) + [answer]
        rng.shuffle(options)
        return {"kind": "choix", "say": N_("Combien ça fait ?"), "big": big, "options": [str(o) for o in options], "answer": options.index(answer), "effect": "speed"}
    if kind == 1:
        word, ink = rng.sample(range(len(COLORS)), 2)
        options = rng.sample([i for i in range(len(COLORS)) if i not in (word, ink)], 2) + [word, ink]
        rng.shuffle(options)
        return {"kind": "choix", "say": N_("De quelle couleur est écrit ce mot ?"), "big_say": COLORS[word][0], "color": COLORS[ink][1],
                "options": [COLORS[o][0] for o in options], "say_options": True, "answer": options.index(ink), "effect": "speed"}
    if kind == 2:
        family, odd = draw_deck("intrus", 1, rng)[0]
        options = family.split(";") + [odd]
        rng.shuffle(options)
        return {"kind": "choix", "say": N_("Trouvez l'intrus !"), "options": options, "answer": options.index(odd), "effect": "speed"}
    return {"kind": "reflexe", "delay": round(rng.uniform(2, 6), 1)}


def begin(state, rng=None):
    """Questions de la partie, une fois les joueurs connus (places et rôles compris)."""
    rng = rng or random.Random()
    mode, rounds, timing = state["mode"], state["rounds"], state["timing"]
    seats = list(state["players"])
    rng.shuffle(seats)
    state["seats"] = seats
    count = len(seats)
    if mode in ("quiz", "quiz_enfants"):
        questions = _quiz(draw_deck(mode, rounds, rng), rng)
    elif mode == "emoji":
        questions = _quiz(draw_deck("emoji", rounds, rng), rng, big=True)
        for q in questions:
            q.update(text=None, say=N_("Que cachent ces émojis ?"), emoji=True)
    elif mode == "vrai_faux":
        questions = [{"kind": "choix", "sudden": True, "text": row[1], "options": [N_("Vrai"), N_("Faux")], "say_options": True,
                      "answer": 0 if row[0] == "V" else 1, "note": row[2]} for row in draw_deck("vrai_faux", max(8, rounds * 2), rng)]
    elif mode == "epreuves":
        questions = [_trial(i, rng) for i in range(rounds)]
    elif mode == "blind":
        found = tracks()
        questions = []
        for name, title in rng.sample(found, min(rounds, len(found))):
            options = rng.sample([t for _f, t in found if t != title], 3) + [title]
            rng.shuffle(options)
            questions.append({"kind": "choix", "say": N_("Quel est ce morceau ?"), "big": "♪", "options": options, "answer": options.index(title),
                              "effect": "speed", "audio": name, "from": rng.randint(10, 45)})
    elif mode == "prefere":
        questions = [{"kind": "prefere", "options": row[:2]} for row in draw_deck("prefere", rounds, rng)]
    elif mode == "prix":
        questions = [{"kind": "closest", "text": row[0], "answer": int(row[1]), "unit": row[2] if len(row) > 2 else ""} for row in draw_deck("estimations", rounds, rng)]
    elif mode == "bac":
        letters = rng.sample("ABCDEFGILMNOPRSTV", min(rounds, 17))
        questions = [{"kind": "bac", "letter": letter, "fields": [r[0] for r in rng.sample(deck("petit_bac"), 5)]} for letter in letters]
    elif mode == "menteur":
        questions = [{"kind": "menteur", "text": row[0], "answer": row[1]} for row in draw_deck("menteur", rounds, rng)]
    elif mode == "imposteur":
        words = [[category, word] for category, group in deck("imposteur") for word in group.split(";")]
        questions = [{"kind": "imposteur", "category": c, "word": w, "impostor": rng.randrange(count)} for c, w in draw_deck("imposteur", rounds, rng, words)]
    elif mode == "qui_de_nous":
        questions = [{"kind": "qui", "text": row[0]} for row in draw_deck("qui_de_nous", rounds, rng)]
    elif mode == "dessin":
        questions = [{"kind": "dessin", "word": row[0], "drawer": i % count} for i, row in enumerate(draw_deck("mots_dessin", rounds, rng))]
    elif mode == "pendu":
        questions = [{"kind": "pendu", "word": row[0]} for row in draw_deck("mots_dessin", rounds, rng)]
    elif mode == "mot_interdit":
        turns = rounds + rounds % 2  # autant de tours pour chaque équipe
        words = draw_deck("mot_interdit", len(deck("mot_interdit")), rng)
        size = min(12, len(words) // turns) if turns else 0
        questions = [{"kind": "interdit", "team": i % 2, "speaker": [s for s in range(count) if s % 2 == i % 2][(i // 2) % len(range(i % 2, count, 2))],
                      "words": [[w, *forbidden.split(";")] for w, forbidden in words[i * size:(i + 1) * size]]} for i in range(turns)]
    elif mode == "telephone":
        length = min(count, 6)
        starts = [r[0] for r in draw_deck("telephone", count, rng)]
        questions = [{"kind": "tel", "task": "write" if s == 0 else "draw" if s % 2 else "describe", "step": s, "starts": starts} for s in range(length)]
        questions += [{"kind": "tel", "task": "show", "chain": c, "step": s, "starts": starts, "pair": s + 1 < length} for c in range(min(count, 8)) for s in range(0, length, 2)]
    elif mode == "loup":
        wolves = max(1, count // 4)
        roles = ["loup"] * wolves + ["voyante", "garde"]
        state["roles"] = roles + ["villageois"] * (count - len(roles))  # les places sont déjà tirées au sort
        rng.shuffle(state["roles"])
        questions = [{"kind": "loup"} for _ in range(count)]
    else:
        questions = []
    for q in questions:
        q["seed"] = rng.randint(0, 10 ** 6)
    state["questions"] = questions
    state["timing"] = timing


# --- Déroulé ---

def steps(state, n):
    """Étapes d'une manche : [(nom, secondes)]."""
    from utils.family_game import TIMING
    t = dict(TIMING, **(state.get("timing") or {}))
    q = state["questions"][n]
    kind, end = q["kind"], ("reveal", t["reveal"])
    if kind == "choix" and q.get("sudden"):
        return [("question", max(6, t["question"] // 2)), ("reveal", max(5, t["reveal"] // 2 + 1))]
    if kind == "reflexe":
        return [("question", 15), end]
    if kind == "bac":
        return [("question", t["caption"] * 1.5), ("vote", t["vote"]), ("reveal", t["reveal"] + 5)]
    if kind == "menteur":
        return [("question", t["caption"]), ("vote", t["vote"]), ("reveal", t["reveal"] + 4)]
    if kind == "imposteur":
        return [("secret", 12), ("question", t["caption"]), ("vote", t["vote"] + 20), end]
    if kind == "dessin":
        return [("question", t["draw"]), end]
    if kind == "pendu":
        return [("question", t["draw"] * 2), end]
    if kind == "interdit":
        return [("ready", 10), ("question", 60), end]
    if kind == "tel":
        return [("show", 6)] if q["task"] == "show" else [("question", t["draw"] if q["task"] == "draw" else t["caption"])]
    if kind == "loup":
        out = [("night", 45), ("dawn", 10)]
        if not _winner(state, _wolf(state, n, "dawn")[0]):
            out += [("debate", t["debate"]), ("vote", t["vote"] + 10)]
        return out + [("reveal", 12)]
    return [("question", t["question"]), end]


def over_before(state, n):
    """La partie s'arrête-t-elle avant la manche n (tous éliminés, un camp a gagné) ?"""
    if n == 0:
        return False
    q = state["questions"][n]
    if q.get("sudden"):
        left = len(_survivors(state, n))
        return left == 0 or left == 1 and len(state["seats"]) > 1
    if q["kind"] == "loup":
        return bool(_winner(state, _wolf(state, n - 1, "end")[0]))
    return False


# --- Outils ---

def seat_of(state, player):
    seats = state.get("seats") or []
    return seats.index(player) if player in seats else None


def _name(state, seat):
    return state["players"].get(state["seats"][seat], "?")


def _answers(state, n):
    return state["answers"].get(str(n), {})


def _votes(state, n):
    return state.get("votes", {}).get(str(n), {})


def _by_seat(state, values):
    """{place: valeur} des réponses ou des votes."""
    return {i: values[p] for i, p in enumerate(state["seats"]) if p in values}


def _top(counts):
    """Valeurs en tête (plusieurs en cas d'égalité)."""
    best = max(counts.values(), default=0)
    return [v for v, c in counts.items() if c == best and c]


def _fast(state, n, player, base):
    from utils.family_game import TIMING
    if not dict(TIMING, **(state.get("timing") or {}))["speed_bonus"]:
        return base
    return round(base * (0.4 + 0.6 * float(state.get("times", {}).get(str(n), {}).get(player, 0))))


def _survivors(state, n):
    """Places encore en course avant la manche n (vrai ou faux express)."""
    return [i for i, p in enumerate(state["seats"]) if all(_answers(state, k).get(p) == state["questions"][k]["answer"] for k in range(n))]


def drawing_file(state, n, seat):
    from utils.family_game import PHOTOS_DIR
    return PHOTOS_DIR / f"{state['id']}_{int(n)}_{int(seat)}.json"


def load_drawing(state, n, seat):
    try:
        return json.loads(drawing_file(state, n, seat).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def clean_strokes(strokes):
    """Traits valides seulement : [{c: couleur, w: épaisseur, p: [x, y, x, y...]}], coordonnées de 0 à 1000."""
    out, total = [], 0
    for stroke in strokes if isinstance(strokes, list) else []:
        try:
            points = [max(0, min(1000, int(v))) for v in stroke["p"]]
            color, width = max(0, min(7, int(stroke["c"]))), max(1, min(60, int(stroke["w"])))
        except (TypeError, KeyError, ValueError, AttributeError):
            continue
        points = points[:len(points) // 2 * 2]
        total += len(points)
        if not points or total > DRAW_MAX_POINTS:
            continue
        out.append({"c": color, "w": width, "p": points})
    return out


# Le menteur : réponses proposées
def _bluffs(state, n):
    """[(texte, places des auteurs ou None pour la vraie)], dans un ordre fixe ; les inventions identiques sont réunies."""
    q = state["questions"][n]
    groups = {}
    for seat, text in _by_seat(state, _answers(state, n)).items():
        groups.setdefault(norm(text), [text[:1].upper() + text[1:].rstrip(" ."), []])[1].append(seat)
    out = [(text, authors) for text, authors in groups.values()] + [(q["answer"], None)]
    random.Random(q["seed"]).shuffle(out)
    return out


# Petit bac
def _bac_items(state, n):
    """Réponses qui commencent par la bonne lettre : {clé: (catégorie, texte, places)}."""
    q, out = state["questions"][n], {}
    for seat, values in _by_seat(state, _answers(state, n)).items():
        for i, text in enumerate(values):
            word = norm(text)
            plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().strip().upper()
            if word and (word[:1].upper() == q["letter"] or plain[:1] == q["letter"]):
                out.setdefault(f"{i}:{word}", (i, text, []))[2].append(seat)
    return out


def _bac_refused(state, n):
    votes, out = _by_seat(state, _votes(state, n)), set()
    for key, (_i, _text, authors) in _bac_items(state, n).items():
        judges = [seat for seat in votes if seat not in authors]
        if judges and 2 * sum(key in votes[seat] for seat in judges) >= len(judges):
            out.add(key)
    return out


# Le mot en ballons
def _hangman(state, n):
    """(mot masqué, lettres ratées, gagné, perdu)."""
    word = state["questions"][n]["word"]
    tried = (state.get("data", {}).get(str(n)) or {}).get("tried", {})
    plain = {c: unicodedata.normalize("NFKD", c.replace("œ", "o")).encode("ascii", "ignore").decode().upper()[:1] for c in word}
    letters = {plain[c] for c in word if plain[c].isalpha()}
    mask = " ".join(c.upper() if not plain[c].isalpha() or plain[c] in tried else "_" for c in word)
    missed = [c for c in tried if c not in letters]
    return mask, missed, letters <= set(tried), len(missed) >= BALLOONS


# Téléphone dessiné : la chaîne c passe, à l'étape s, par la place (c + s)
def _tel_text(state, chain, step):
    """Dernière phrase connue de la chaîne avant l'étape (phrase proposée si personne n'a écrit)."""
    seats = state["seats"]
    for s in range(step - 1, -1, -1):
        if s % 2 == 0:
            text = _answers(state, s).get(seats[(chain + s) % len(seats)])
            if text:
                return text
    return state["questions"][0]["starts"][chain]


def _tel_shown(state, q):
    """Places des auteurs montrés à l'écran : la phrase, puis le dessin qu'elle a inspiré."""
    first = q["chain"] + q["step"]
    return [(first + i) % len(state["seats"]) for i in range(2 if q.get("pair") else 1)]


# Loup-garou
def _winner(state, alive):
    wolves = sum(state["roles"][s] == "loup" for s in alive)
    return "village" if not wolves else "loup" if wolves >= len(alive) - wolves else None


def _wolf(state, n, stage):
    """Rejoue la partie jusqu'à la manche n : (vivants, victime de la nuit, éliminé par le vote). stage : before, dawn ou end."""
    roles, alive, killed, out = state["roles"], set(range(len(state["seats"]))), None, None
    for r in range(n + 1):
        if r == n and stage == "before":
            break
        killed = out = None
        night = {s: v for s, v in _by_seat(state, _answers(state, r)).items() if s in alive and v in alive}
        targets = _top(Counter(v for s, v in night.items() if roles[s] == "loup"))
        if targets:
            target = random.Random(state["questions"][r]["seed"]).choice(sorted(targets))
            if target not in [v for s, v in night.items() if roles[s] == "garde"]:
                killed = target
                alive.discard(target)
        if r == n and stage == "dawn" or _winner(state, alive):
            break
        chosen = _top(Counter(v for s, v in _by_seat(state, _votes(state, r)).items() if s in alive and v in alive))
        if len(chosen) == 1:
            out = chosen[0]
            alive.discard(out)
        if _winner(state, alive):
            break
    return alive, killed, out


# --- Ce que fait un joueur ---

NO = {"ok": False}


def _record(store, state, n, player, value):
    values = state.setdefault(store, {}).setdefault(str(n), {})
    if player in values:
        return False
    values[player] = value
    return True


def _index(value, size):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if 0 <= value < size else None


def _short(value, size):
    return " ".join(str(value or "").split())[:size]


def act(state, n, phase, player, value, remaining):
    """Action d'un joueur. remaining : part du temps restant (0 à 1). Renvoie {ok, message?, done?, force?} ;
    done : l'étape peut se terminer (tout le monde a joué) ; force : elle se termine de toute façon."""
    seat = seat_of(state, player)
    if seat is None:
        return NO
    q = state["questions"][n]
    kind, seats = q["kind"], state["seats"]
    answers = state["answers"].setdefault(str(n), {})

    def once(store, stored, needed=len(seats)):
        if not _record(store, state, n, player, stored):
            return NO
        if store == "answers":
            state.setdefault("times", {}).setdefault(str(n), {})[player] = round(remaining, 3)
        return {"ok": True, "done": len(state[store][str(n)]) >= needed}

    if kind == "choix" and phase == "question":
        choice = _index(value, len(q["options"]))
        alive = _survivors(state, n) if q.get("sudden") else range(len(seats))
        return once("answers", choice, len(alive)) if choice is not None and seat in alive else NO
    if kind == "reflexe" and phase == "question":
        try:
            value = int(value)
        except (TypeError, ValueError):
            return NO
        return once("answers", value if 80 <= value <= 15000 else -1)
    if kind == "prefere" and phase == "question":
        choice = _index(value, 2)
        own = state.setdefault("data", {}).setdefault(str(n), {})
        if choice is None:
            return NO
        if player not in own:
            own[player] = choice
            return {"ok": True}
        return once("answers", choice)
    if kind == "qui" and phase == "question":
        choice = _index(value, len(seats))
        return once("answers", choice) if choice is not None else NO
    if kind == "bac":
        if phase == "question" and isinstance(value, list):
            return once("answers", [_short(v, 40) for v in value[:len(q["fields"])]])
        if phase == "vote" and isinstance(value, list):
            items = _bac_items(state, n)
            return once("votes", [k for k in map(str, value) if k in items and seat not in items[k][2]])
        return NO
    if kind == "menteur":
        if phase == "question":
            text = _short(value, 60)
            if not norm(text):
                return NO
            if norm(text) == norm(q["answer"]):
                return {"ok": False, "message": N_("C'est la vraie réponse ! Inventez-en une fausse.")}
            return once("answers", text)
        if phase == "vote":
            options = _bluffs(state, n)
            choice = _index(value, len(options))
            return once("votes", choice) if choice is not None and seat not in (options[choice][1] or []) else NO
        return NO
    if kind == "imposteur":
        if phase == "question":
            text = _short(value, 40)
            if not text:
                return NO
            if seat != q["impostor"] and norm(q["word"]) in norm(text):
                return {"ok": False, "message": N_("Votre indice ne doit pas contenir le mot secret.")}
            return once("answers", text)
        choice = _index(value, len(seats)) if phase == "vote" else None
        return once("votes", choice) if choice is not None and choice != seat else NO
    if kind == "dessin" and phase == "question":
        if seat == q["drawer"]:
            return _save_drawing(state, n, seat, value)
        if player in answers:
            return NO
        guess, word = norm(value), norm(q["word"])
        if not guess:
            return NO
        if guess != word:
            close = difflib.SequenceMatcher(None, guess, word).ratio() > 0.75 or len(word.split()) > 1 and guess in word.split()
            return {"ok": True, "message": N_("Presque !") if close else N_("Non, essayez encore.")}
        return once("answers", True, len(seats) - 1)
    if kind == "tel":
        if phase == "show":
            choice = _index(value, len(seats))
            return once("votes", choice, len(seats) + 1) if choice in _tel_shown(state, q) and choice != seat else NO
        if q["task"] == "draw":
            result = _save_drawing(state, n, seat, value)
            if result["ok"] and isinstance(value, dict) and value.get("final"):
                return once("answers", True)
            return result
        text = _short(value, 90)
        return once("answers", text) if text else NO
    if kind == "pendu" and phase == "question":
        letter = str(value or "").upper()
        tried = state.setdefault("data", {}).setdefault(str(n), {}).setdefault("tried", {})
        if letter not in LETTERS or len(letter) != 1 or letter in tried:
            return NO
        tried[letter] = player
        _mask, _missed, won, lost = _hangman(state, n)
        return {"ok": True, "force": won or lost}
    if kind == "interdit":
        if phase == "ready":
            return {"ok": True, "force": True} if seat == q["speaker"] else NO
        data = state.setdefault("data", {}).setdefault(str(n), {"log": []})
        if phase != "question" or value not in ("ok", "pass", "buzz") or len(data["log"]) >= len(q["words"]):
            return NO
        if (value == "buzz") != (seat % 2 != q["team"]) or value != "buzz" and seat != q["speaker"]:
            return NO
        data["log"].append(value)
        return {"ok": True, "force": len(data["log"]) >= len(q["words"])}
    if kind == "loup":
        alive = _wolf(state, n, "before" if phase == "night" else "dawn")[0]
        if seat not in alive:
            return NO
        if phase == "debate":
            ready = state.setdefault("data", {}).setdefault(str(n), {}).setdefault("ready", [])
            if seat in ready:
                return NO
            ready.append(seat)
            return {"ok": True, "done": len(ready) >= len(alive)}
        target = _index(value, len(seats))
        if target not in alive or phase not in ("night", "vote") or phase == "vote" and target == seat:
            return NO
        if phase == "night" and (state["roles"][seat] == "loup" and state["roles"][target] == "loup" or state["roles"][seat] != "garde" and target == seat):
            return NO
        return once("answers" if phase == "night" else "votes", target, len(alive))
    return NO


def _save_drawing(state, n, seat, value):
    strokes = clean_strokes(value.get("strokes")) if isinstance(value, dict) else []
    path = drawing_file(state, n, seat)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(strokes, separators=(",", ":")), encoding="utf-8")
    return {"ok": True, "drawn": True}


# --- Points ---

def points(state, n):
    """{identifiant: points} de la manche."""
    q = state["questions"][n]
    kind, seats = q["kind"], state.get("seats") or []
    answers = {p: v for p, v in _answers(state, n).items() if p in seats}
    votes = {p: v for p, v in _votes(state, n).items() if p in seats}
    if kind == "choix":
        right = [p for p, v in answers.items() if v == q["answer"]]
        return {p: (_fast(state, n, p, 100) if q.get("effect") else 100) if p in right else 0 for p in answers}
    if kind == "reflexe":
        ranked = sorted((v, p) for p, v in answers.items() if v > 0)
        return {**{p: 0 for p in answers}, **{p: s for (_v, p), s in zip(ranked, [100, 60, 30, 10])}}
    if kind == "prefere":
        majority = _top(Counter((state.get("data", {}).get(str(n)) or {}).values()))
        return {p: 100 if v in majority else 0 for p, v in answers.items()}
    if kind == "qui":
        majority = _top(Counter(answers.values()))
        return {p: 100 if v in majority else 0 for p, v in answers.items()}
    out = {p: 0 for p in seats}
    if kind == "bac":
        refused = _bac_refused(state, n)
        for key, (_i, _text, authors) in _bac_items(state, n).items():
            for seat in authors if key not in refused else []:
                out[seats[seat]] += 20 if len(authors) == 1 else 10
    elif kind == "menteur":
        options = _bluffs(state, n)
        for player, choice in votes.items():
            authors = options[choice][1] if choice < len(options) else []
            if authors is None:
                out[player] += 100
            for seat in authors or []:
                out[seats[seat]] += 50
    elif kind == "imposteur":
        for player, choice in votes.items():
            if choice == q["impostor"] and seats[q["impostor"]] != player:
                out[player] += 100
        if _top(Counter(votes.values())) != [q["impostor"]]:
            out[seats[q["impostor"]]] += 200
    elif kind == "dessin":
        for player in answers:
            out[player] = _fast(state, n, player, 100)
        out[seats[q["drawer"]]] = min(120, 40 * len(answers))
    elif kind == "tel" and q["task"] == "show":
        for choice in votes.values():
            out[seats[choice]] += 20
    elif kind == "pendu":
        tried = (state.get("data", {}).get(str(n)) or {}).get("tried", {})
        won = _hangman(state, n)[2]
        missed = _hangman(state, n)[1]
        for letter, player in tried.items():
            if player in out and letter not in missed:
                out[player] += 20
        for player in set(tried.values()) & set(out) if won else []:
            out[player] += 50
    elif kind == "interdit":
        log = (state.get("data", {}).get(str(n)) or {}).get("log", [])
        for i, player in enumerate(seats):
            out[player] = 30 * log.count("ok") if i % 2 == q["team"] else 15 * log.count("buzz")
    elif kind == "loup" and not over_before(state, n):
        alive = _wolf(state, n, "end")[0]
        winner = _winner(state, alive)
        for i, player in enumerate(seats) if winner else []:
            if (state["roles"][i] == "loup") == (winner == "loup"):
                out[player] = 200 + (50 if i in alive else 0)
    return out


# --- Textes ---

TITLES = {"reflexe": N_("Réflexes : attendez le vert !"), "prefere": N_("Tu préfères ?"), "bac": N_("Petit bac"), "menteur": N_("Le menteur"),
          "imposteur": N_("L'imposteur"), "dessin": N_("Dessine et devine"), "pendu": N_("Trouvez le mot ensemble"), "interdit": N_("Mot interdit"),
          "tel": N_("Téléphone dessiné"), "loup": N_("Loup-garou")}


def title(q, tr):
    if q["kind"] == "choix":
        return tr(q["say"]) if q.get("say") else q["text"]
    if q["kind"] == "qui":
        return f"{tr(N_('Qui de nous...'))} {q['text']}"
    return tr(TITLES[q["kind"]])


def solution(q, tr):
    """Réponse montrée à l'organisateur (page Jeux) ; None s'il n'y en a pas, ou si elle gâcherait le jeu."""
    if q["kind"] == "choix":
        option = q["options"][q["answer"]]
        return tr(option) if q.get("say_options") else option
    return q.get("answer") or (q.get("word") if q["kind"] in ("dessin", "pendu") else None)


def _options(q, tr):
    return [tr(o) if q.get("say_options") else o for o in q["options"]]


def _wolf_news(state, n, phase, tr):
    alive, killed, out = _wolf(state, n, "dawn" if phase == "dawn" else "end")
    lines = []
    if phase == "dawn":
        lines.append(tr(N_("Cette nuit, %(name)s a été dévoré(e)... C'était : %(role)s."), name=_name(state, killed), role=tr(ROLES[state["roles"][killed]]))
                     if killed is not None else tr(N_("Personne n'a été dévoré cette nuit !")))
    elif out is not None:
        lines.append(tr(N_("%(name)s est éliminé(e) par le village. C'était : %(role)s."), name=_name(state, out), role=tr(ROLES[state["roles"][out]])))
    elif not _winner(state, _wolf(state, n, "dawn")[0]):
        lines.append(tr(N_("Égalité : personne n'est éliminé.")))
    winner = _winner(state, alive)
    if winner and phase == "reveal":
        lines.append(tr(N_("Le village a gagné !")) if winner == "village" else tr(N_("Les loups-garous ont gagné !")))
        lines.append(tr(N_("Les loups étaient : %(names)s"), names=", ".join(_name(state, s) for s, r in enumerate(state["roles"]) if r == "loup")))
    return lines


def _reveal(state, n, tr):
    """(grand texte, lignes) du dévoilement, communs au cadre et aux téléphones."""
    q = state["questions"][n]
    kind = q["kind"]
    if kind == "choix":
        return solution(q, tr), [q["note"]] if q.get("note") else []
    if kind == "reflexe":
        ranked = sorted((v, s) for s, v in _by_seat(state, _answers(state, n)).items() if v > 0)
        return (_name(state, ranked[0][1]) if ranked else "—"), [f"{_name(state, s)} : {v / 1000:.3f} s" for v, s in ranked[:4]]
    if kind == "prefere":
        own = Counter((state.get("data", {}).get(str(n)) or {}).values())
        return None, [f"{text} : {own.get(i, 0)}" for i, text in enumerate(q["options"])]
    if kind == "qui":
        ranked = Counter(_by_seat(state, _answers(state, n)).values()).most_common(4)
        return (" & ".join(_name(state, s) for s in _top(dict(ranked))) or "—"), [f"{_name(state, s)} : {c}" for s, c in ranked]
    if kind == "bac":
        refused = _bac_refused(state, n)
        rows = [[] for _ in q["fields"]]
        for key, (i, text, authors) in _bac_items(state, n).items():
            if key not in refused:
                rows[i].append(f"{text} ({', '.join(_name(state, s) for s in authors)})")
        return None, [f"{field} : {', '.join(row) or '—'}" for field, row in zip(q["fields"], rows)]
    if kind == "menteur":
        chosen = Counter(_votes(state, n).values())
        return q["answer"], [tr(N_("« %(text)s » de %(name)s : %(count)s piégé(s)"), text=text, name=" & ".join(_name(state, s) for s in authors), count=chosen[i])
                             for i, (text, authors) in enumerate(_bluffs(state, n)) if authors and chosen[i]]
    if kind == "imposteur":
        found = _top(Counter(_votes(state, n).values())) == [q["impostor"]]
        return _name(state, q["impostor"]), [tr(N_("L'imposteur est démasqué !")) if found else tr(N_("L'imposteur s'en sort !")), tr(N_("Le mot secret : %(word)s"), word=q["word"])]
    if kind == "dessin":
        return q["word"], [tr(N_("%(count)s joueur(s) ont trouvé"), count=len(_answers(state, n)))]
    if kind == "pendu":
        return q["word"].upper(), [tr(N_("Bravo, vous avez trouvé !")) if _hangman(state, n)[2] else tr(N_("Raté pour cette fois !"))]
    if kind == "interdit":
        log = (state.get("data", {}).get(str(n)) or {}).get("log", [])
        return str(log.count("ok")), [tr(N_("mots trouvés")), tr(N_("Fautes : %(count)s"), count=log.count("buzz"))]
    if kind == "loup":
        return None, _wolf_news(state, n, "reveal", tr)
    return None, []


# --- Écran du téléphone ---

def phone(state, n, phase, player, tr):
    """Description de l'écran : {title, big?, color?, lines, drawing?, type, ...}. Rien de secret pour ce joueur."""
    q, seat = state["questions"][n], seat_of(state, player)
    kind = q["kind"]
    ui = {"title": title(q, tr), "lines": [], "type": "info"}

    def say(*lines, **more):
        ui.update(more)
        ui["lines"] += [line for line in lines if line]
        return ui

    wait = tr(N_("C'est noté ! Regardez le cadre."))
    if seat is None:
        return say(tr(N_("La partie a commencé : vous pourrez jouer à la prochaine.")))
    if phase == "reveal":
        big, lines = _reveal(state, n, tr)
        return say(*lines, big=big)
    answers, votes, seats = _answers(state, n), _votes(state, n), state["seats"]
    people = [{"v": i, "t": _name(state, i)} for i in range(len(seats))]

    if kind == "choix":
        ui.update(big=tr(q["big_say"]) if q.get("big_say") else q.get("big"), color=q.get("color"))
        if q.get("theme"):
            say(q["theme"])
        if q.get("sudden") and seat not in _survivors(state, n):
            return say(tr(N_("Vous êtes éliminé : regardez la suite sur le cadre !")))
        if player in answers:
            return say(wait)
        return say(type="choices", items=[{"v": i, "t": o} for i, o in enumerate(_options(q, tr))])
    if kind == "reflexe":
        return say(wait) if player in answers else say(type="reflex", delay=q["delay"], wait=tr(N_("Attendez...")), go=tr(N_("Touchez !")))
    if kind == "prefere":
        items = [{"v": i, "t": o} for i, o in enumerate(q["options"])]
        if player in answers:
            return say(wait)
        if player in (state.get("data", {}).get(str(n)) or {}):
            return say(type="choices", items=items, title=tr(N_("Et la majorité, que préfère-t-elle ?")))
        return say(type="choices", items=items)
    if kind == "qui":
        return say(wait) if player in answers else say(type="choices", items=people)
    if kind == "bac":
        if phase == "question":
            return say(wait) if player in answers else say(type="fields", big=q["letter"], fields=q["fields"], button=tr(N_("Valider")), auto=True)
        if player in votes:
            return say(wait)
        items = [{"v": k, "t": f"{q['fields'][i]} : {text}"} for k, (i, text, authors) in sorted(_bac_items(state, n).items()) if seat not in authors]
        return say(tr(N_("Cochez les réponses que vous refusez :")), type="flags", items=items, button=tr(N_("Valider")), auto=True)
    if kind == "menteur":
        ui["title"] = q["text"]
        if phase == "question":
            return say(wait) if player in answers else say(type="text", hint=tr(N_("Votre fausse réponse")), max=60, button=tr(N_("Valider")), auto=True)
        if player in votes:
            return say(wait)
        return say(tr(N_("Quelle est la vraie réponse ?")), type="choices",
                   items=[{"v": i, "t": text, "off": seat in (authors or [])} for i, (text, authors) in enumerate(_bluffs(state, n))])
    if kind == "imposteur":
        if seat == q["impostor"]:
            say(tr(N_("Vous êtes l'imposteur ! Faites semblant de connaître le mot.")), tr(N_("Catégorie : %(name)s"), name=q["category"]), big="🕵️")
        else:
            say(tr(N_("Le mot secret (ne le montrez pas) :")), big=q["word"])
        if phase == "question":
            return say(wait) if player in answers else say(type="text", hint=tr(N_("Votre indice, en un ou deux mots")), max=40, button=tr(N_("Valider")), auto=True)
        if phase == "vote":
            if player in votes:
                return say(wait)
            clues = _by_seat(state, answers)
            return say(tr(N_("Qui est l'imposteur ?")), type="choices",
                       items=[{"v": i, "t": f"{_name(state, i)} : {clues.get(i, '—')}", "off": i == seat} for i in range(len(seats))])
        return ui
    if kind == "dessin":
        if seat == q["drawer"]:
            return say(tr(N_("Dessinez ce mot, sans écrire de lettres :")), type="draw", big=q["word"], live=True, own=f"/jeu/drawing?q={n}&s={seat}")
        if player in answers:
            return say(tr(N_("Trouvé, bravo !")), big="🎉")
        return say(tr(N_("%(name)s dessine : regardez le cadre."), name=_name(state, q["drawer"])), type="text", hint=tr(N_("Votre réponse")), max=40,
                   button=tr(N_("Proposer")), repeat=True)
    if kind == "pendu":
        mask, missed, _won, _lost = _hangman(state, n)
        tried = (state.get("data", {}).get(str(n)) or {}).get("tried", {})
        return say(tr(N_("Ballons restants : %(count)s"), count=BALLOONS - len(missed)), big=mask, type="letters", tried="".join(sorted(tried)))
    if kind == "interdit":
        mine, speaker = seat % 2 == q["team"], seat == q["speaker"]
        teams = tr(N_("Équipe rouge")), tr(N_("Équipe bleue"))
        say(teams[seat % 2])
        if phase == "ready":
            if speaker:
                return say(tr(N_("À vous de faire deviner ! Prêt ?")), type="choices", items=[{"v": "go", "t": tr(N_("Je suis prêt"))}])
            return say(tr(N_("%(name)s va faire deviner des mots."), name=_name(state, q["speaker"])))
        done = len((state.get("data", {}).get(str(n)) or {}).get("log", []))
        word, *forbidden = q["words"][min(done, len(q["words"]) - 1)]
        if mine and not speaker:
            return say(tr(N_("Devinez à voix haute !")), big="🗣️")
        say(tr(N_("Interdit : %(words)s"), words=", ".join(forbidden)), big=word, type="choices")
        return say(items=[{"v": "ok", "t": tr(N_("Trouvé !"))}, {"v": "pass", "t": tr(N_("Passer"))}] if speaker
                   else [{"v": "buzz", "t": tr(N_("Buzz ! Mot interdit prononcé"))}], step=done)
    if kind == "tel":
        if q["task"] == "show":
            say(tr(N_("Regardez le cadre !")))
            items = [{"v": s, "t": f"❤️ {'🎨' if i else '✏️'} {_name(state, s)}"} for i, s in enumerate(_tel_shown(state, q)) if s != seat]
            return say(type="choices", items=items) if items and player not in votes else ui
        chain = (seat - q["step"]) % len(seats)
        if player in answers:
            return say(wait)
        if q["task"] == "write":
            return say(tr(N_("Écrivez une phrase drôle à dessiner :")), type="text", hint=q["starts"][chain], max=90, button=tr(N_("Valider")), auto=True)
        if q["task"] == "draw":
            return say(tr(N_("Dessinez cette phrase :")), type="draw", big=_tel_text(state, chain, q["step"]), button=tr(N_("J'ai fini")), own=f"/jeu/drawing?q={n}&s={seat}")
        source = (chain + q["step"] - 1) % len(seats)
        return say(tr(N_("Que voyez-vous sur ce dessin ?")), type="text", drawing=f"/jeu/drawing?q={n - 1}&s={source}", hint=tr(N_("Votre description")), max=90,
                   button=tr(N_("Valider")), auto=True)
    if kind == "loup":
        role = state["roles"][seat]
        alive = _wolf(state, n, "before" if phase == "night" else "dawn")[0]
        if phase == "dawn":
            say(*_wolf_news(state, n, "dawn", tr))
        if seat not in alive:
            return say(tr(N_("Vous êtes éliminé : gardez le secret !")), big="👻")
        say(tr(N_("Votre rôle : %(role)s"), role=tr(ROLES[role])))
        targets = [p for p in people if p["v"] in alive and p["v"] != seat]
        if phase == "night":
            if role == "loup":
                others = [_name(state, s) for s, r in enumerate(state["roles"]) if r == "loup" and s != seat and s in alive]
                say(tr(N_("Avec vous : %(names)s"), names=", ".join(others)) if others else None)
            if player in answers:
                target = answers[player]
                if role == "voyante":
                    say(tr(N_("%(name)s est : %(role)s"), name=_name(state, target), role=tr(ROLES[state["roles"][target]])))
                return say(tr(N_("Fermez les yeux jusqu'au matin.")), big="🌙")
            ask = {"loup": N_("Qui dévorer cette nuit ?"), "voyante": N_("De qui voulez-vous voir le rôle ?"), "garde": N_("Qui protéger cette nuit ?"),
                   "villageois": N_("Qui soupçonnez-vous ? (votre choix reste secret)")}[role]
            if role == "loup":
                targets = [p for p in targets if state["roles"][p["v"]] != "loup"]
            elif role == "garde":
                targets = [p for p in people if p["v"] in alive]
            return say(tr(ask), type="choices", items=targets)
        if phase == "debate":
            ready = (state.get("data", {}).get(str(n)) or {}).get("ready", [])
            say(tr(N_("Débattez : qui est un loup-garou ?")))
            return say(tr(N_("En attente des autres..."))) if seat in ready else say(type="choices", items=[{"v": 1, "t": tr(N_("Prêt à voter"))}])
        if phase == "vote":
            return say(wait) if player in votes else say(tr(N_("Qui éliminer ?")), type="choices", items=targets)
    return ui


# --- Écran du cadre ---

def screen(state, n, phase, progress, tr):
    """Description de l'écran : {title, big?, color?, emoji?, lines, items?, drawing?, balloons?, info?, points?}."""
    q, seats = state["questions"][n], state["seats"]
    kind, answers, votes = q["kind"], _answers(state, n), _votes(state, n)
    out = {"title": title(q, tr), "lines": []}
    done = tr(N_("%(done)s / %(count)s ont répondu"), done=len(votes if phase == "vote" else answers), count=len(seats))
    if phase == "reveal":
        big, lines = _reveal(state, n, tr)
        out.update(big=big, lines=lines, points=True)
        if kind == "dessin":
            out["drawing"] = load_drawing(state, n, q["drawer"])
        if kind == "menteur":
            out["title"] = q["text"]
        return out
    if kind == "choix":
        out.update(big=tr(q["big_say"]) if q.get("big_say") else q.get("big"), color=q.get("color"), emoji=q.get("emoji"), items=_options(q, tr), info=done)
        if not out["big"]:
            out.update(big=out["title"], title=q.get("theme") or tr(MODES.get(state["mode"], "")))
        elif q.get("theme"):
            out["lines"] = [q["theme"]]
        if q.get("sudden"):
            alive = _survivors(state, n)
            out["info"] = tr(N_("Encore en course : %(names)s"), names=", ".join(_name(state, s) for s in alive))
    elif kind == "reflexe":
        out.update(big=tr(N_("Touchez votre téléphone dès qu'il devient vert !")), info=done)
    elif kind == "prefere":
        out.update(items=q["options"], info=done)
    elif kind == "qui":
        out.update(big=out["title"], title=tr(MODES["qui_de_nous"]), info=done)
    elif kind == "bac":
        if phase == "question":
            out.update(big=q["letter"], lines=[" · ".join(q["fields"])], info=done)
        else:
            rows = [[text for i, text, _a in _bac_items(state, n).values() if i == k] for k in range(len(q["fields"]))]
            out.update(lines=[f"{field} : {', '.join(row) or '—'}" for field, row in zip(q["fields"], rows)],
                       info=tr(N_("Refusez les réponses fausses sur votre téléphone")) + "  ·  " + done)
    elif kind == "menteur":
        out.update(big=q["text"], info=done, title=tr(N_("Inventez une fausse réponse")) if phase == "question" else tr(N_("Quelle est la vraie réponse ?")))
        if phase == "vote":
            out["items"] = [text for text, _a in _bluffs(state, n)]
    elif kind == "imposteur":
        clues = _by_seat(state, answers)
        out.update(big={"secret": tr(N_("Regardez votre mot secret")), "question": tr(N_("Écrivez votre indice")), "vote": tr(N_("Qui est l'imposteur ?"))}[phase],
                   info=done if phase != "secret" else None)
        if phase == "vote":
            out["lines"] = [f"{_name(state, i)} : {clues.get(i, '—')}" for i in range(len(seats))]
    elif kind == "dessin":
        word = q["word"]
        hint = " ".join(c if not c.isalpha() or progress > 0.5 and i == 0 else "_" for i, c in enumerate(word.upper()))
        out.update(title=tr(N_("%(name)s dessine..."), name=_name(state, q["drawer"])), drawing=load_drawing(state, n, q["drawer"]),
                   info=hint + "   ·   " + tr(N_("%(count)s joueur(s) ont trouvé"), count=len(answers)))
    elif kind == "pendu":
        mask, missed, _won, _lost = _hangman(state, n)
        out.update(big=mask, balloons=BALLOONS - len(missed), info=tr(N_("Lettres ratées : %(letters)s"), letters=" ".join(missed) or "—"))
    elif kind == "interdit":
        log = (state.get("data", {}).get(str(n)) or {}).get("log", [])
        out.update(big=_name(state, q["speaker"]), lines=[tr(N_("fait deviner des mots à l'équipe rouge")) if q["team"] == 0 else tr(N_("fait deviner des mots à l'équipe bleue")),
                   tr(N_("Trouvés : %(count)s"), count=log.count("ok")) + "   ·   " + tr(N_("Fautes : %(count)s"), count=log.count("buzz"))],
                   info="   ·   ".join(tr(label) + " : " + ", ".join(_name(state, s) for s in range(t, len(seats), 2)) for t, label in enumerate((N_("Équipe rouge"), N_("Équipe bleue")))))
    elif kind == "tel":
        if q["task"] == "show":
            shown, hearts = _tel_shown(state, q), Counter(votes.values())
            out["info"] = "   ·   ".join(f"{_name(state, s)}  ♥ {hearts[s]}" for s in shown)
            out["big"] = _answers(state, q["step"]).get(seats[shown[0]]) or (q["starts"][q["chain"]] if q["step"] == 0 else "…")
            if q.get("pair"):
                out["drawing"] = load_drawing(state, q["step"] + 1, shown[1])
        else:
            out.update(big={"write": tr(N_("Écrivez une phrase drôle")), "draw": tr(N_("Dessinez la phrase reçue")), "describe": tr(N_("Décrivez le dessin reçu"))}[q["task"]], info=done)
    elif kind == "loup":
        alive = _wolf(state, n, "before" if phase == "night" else "dawn")[0]
        out["info"] = tr(N_("En vie : %(names)s"), names=", ".join(_name(state, s) for s in sorted(alive)))
        if phase == "night":
            out.update(big=tr(N_("La nuit tombe sur le village...")), lines=[tr(N_("Chacun fait son choix en secret sur son téléphone."))], night=True)
        elif phase == "dawn":
            out.update(big=tr(N_("Le jour se lève")), lines=_wolf_news(state, n, "dawn", tr))
        elif phase == "debate":
            out.update(big=tr(N_("Débattez : qui est un loup-garou ?")))
        else:
            out.update(big=tr(N_("Votez pour éliminer un suspect")), lines=[done])
    return out
