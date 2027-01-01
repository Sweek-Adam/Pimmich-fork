"""
Surprises : écrans et effets qui s'intercalent entre les photos. Chaque idée a son interrupteur (réglage
« surprise_<nom> ») ; une idée désactivée ne prépare rien et ne télécharge rien.

Un seul rythme pour toutes (« surprises_every_minutes ») : quel que soit le nombre d'idées activées, elles ne prennent
jamais plus de place dans le diaporama, et chacune passe à son tour avant qu'une autre ne revienne.
Les photos qui se dévoilent suivent leur propre rythme : une photo sur « reveal_every ».
"""
import json
import logging
import os
import random
import threading
import time
from datetime import datetime
from pathlib import Path

from utils.platform_info import tmp_path

logger = logging.getLogger("pimmich.slideshow")

# Idées liées à un moment : heures (début, fin), jours (0 = lundi) et délai minimal entre deux passages. Pendant leur
# créneau, elles passent avant les autres ; en dehors, jamais. Une idée absente d'ici passe simplement à son tour.
PLAN = {"photo_week": {"gap": 20 * 3600}, "question": {"hours": (17.5, 22), "gap": 75 * 60}, "challenge": {"hours": (8, 22), "gap": 8 * 3600},
        "morning": {"hours": (6, 10), "gap": 45 * 60}, "menu": {"hours": (10, 20.5), "gap": 4 * 3600}, "capsule": {"gap": 20 * 3600},
        "whoshome": {"hours": (7, 22), "gap": 5 * 3600}, "sleeps": {"gap": 10 * 3600},
        "almanac": {"gap": 20 * 3600}, "word": {"gap": 8 * 3600}, "artwork": {"gap": 8 * 3600}, "space": {"gap": 8 * 3600},
        "board": {"hours": (0, 0)}}  # le tableau commun : seulement quand quelqu'un l'ouvre
SHOWN_FILE = Path(__file__).resolve().parent.parent / "cache" / "surprises_shown.json"  # survit aux redémarrages
SCREENS = ("museum", "colors", "season", "newspaper", "movie", "mosaic", "photo_week", "question", "challenge",
           "timeline", "story", "growing", "firsts", "tree",
           "kidwords", "capsule", "morning", "menu", "whoshome", "sleeps",
           "almanac", "word", "artwork", "space")  # écrans composés (utils/surprise_scenes.py)
LIVE = ("aquarium", "fireplace", "window", "stars", "train", "visualizer", "duel", "board", "flipbook", "then_now", "relief")  # scènes animées (slideshow/live.py)
TURNS = SCREENS + LIVE  # chacun son tour, entre deux photos
REVEALS = ("puzzle", "polaroid", "scratch", "painting", "recolor")  # photo qui se dévoile (slideshow/reveals.py)
AMBIENT = ("daylight", "backdrop", "pet")  # en continu, sur les photos (slideshow/display.py et slideshow/alive.py)
ALL = TURNS + REVEALS + AMBIENT
MIN_SLIDES = 5  # au moins autant de diapositives ordinaires entre deux écrans
RETRY_SECONDS = 600  # une idée sans matière (pas assez de photos datées...) n'est pas retentée tout de suite


def enabled(config, name):
    return config.get("surprises_enabled", True) and config.get(f"surprise_{name}", True)


REQUEST = tmp_path("pimmich_surprise.json")  # « Voir » depuis l'interface
REQUEST_SECONDS = 300


def ask(name):
    """Montrer cette idée dès que possible (même désactivée : c'est pour l'essayer)."""
    REQUEST.write_text(json.dumps({"name": name, "at": time.time()}))


def _asked(names):
    """Idée demandée, parmi `names` ; la demande est alors consommée."""
    try:
        data = json.loads(REQUEST.read_text())
        if data["name"] not in names:
            return None
        REQUEST.unlink(missing_ok=True)
        return data["name"] if time.time() - data["at"] < REQUEST_SECONDS else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


_media = []  # photos affichables du tour en cours
_state = {"ready": None, "thread": None, "shown_at": None, "slides": 0, "slot": 0, "asked": None}
_last = {}  # {idée: heure du dernier passage (ou du dernier essai sans matière)}
_reveal = {"count": 0, "last": None}
_scenes = {}  # {image affichée: scène animée à jouer ensuite}
_photos = {}  # {image affichée: photos qu'elle contient}, pour les compter


def set_media(paths, is_message=lambda p: False):
    _media[:] = [p for p in paths if str(p).lower().endswith((".jpg", ".jpeg", ".png")) and not is_message(p)]


def photos_of(path):
    return _photos.get(str(path), [])


def take_scene(path):
    """Scène animée à jouer pour cette image, sinon None (libérée aussitôt : elle prend de la mémoire)."""
    return _scenes.pop(str(path), None)


def _shown():
    try:
        return json.loads(SHOWN_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _mark_shown(name, now):
    if name in PLAN:  # quelques écritures par jour seulement
        SHOWN_FILE.parent.mkdir(parents=True, exist_ok=True)
        SHOWN_FILE.write_text(json.dumps(dict(_shown(), **{name: now})))


def due(name, now, shown):
    """L'idée peut-elle passer maintenant ? (celles de PLAN : dans leur créneau, et pas déjà vues)"""
    plan = PLAN.get(name)
    if plan is None:
        return True
    at = datetime.fromtimestamp(now)
    start, end = plan.get("hours", (0, 24))
    return start <= at.hour + at.minute / 60 < end and at.weekday() in plan.get("days", range(7)) and now - shown.get(name, 0) >= plan.get("gap", 0)


def _next(config, now):
    shown = _shown()
    names = [n for n in TURNS if enabled(config, n) and now - _last.get(n, 0) > RETRY_SECONDS and due(n, now, shown)]
    random.shuffle(names)  # départage celles jamais passées
    return sorted(names, key=lambda n: (n not in PLAN, _last.get(n, 0)))


def _prepare(config, width, height, translate, asked=None):
    def work():
        from utils import compositions, surprise_scenes
        media = list(_media)
        for name in [asked] if asked else _next(config, time.time()):
            try:
                started = time.time()
                scene = None
                if name in LIVE:
                    from slideshow import live
                    scene = live.prepare(name, media, width, height, random.Random(), translate, config, asked=bool(asked))
                    result = scene and (scene["first"], scene["photos"])
                else:
                    result = surprise_scenes.render(name, media, width, height, random.Random(), translate)
                _last[name] = time.time()
                if result is None:
                    continue
                image, photos = result
                compositions.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                _state["slot"] = (_state["slot"] + 1) % 2  # jamais réécrire l'image affichée
                path = compositions.OUTPUT_DIR / f"surprise_{_state['slot']}.jpg"
                image.convert("RGB").save(path, "JPEG", quality=90)
                _photos[str(path)] = [str(p) for p in photos]
                _scenes.clear()
                if scene:
                    _scenes[str(path)] = scene
                _state["ready"] = (name, str(path))
                logger.info(f"[Surprises] « {name} » prête en {time.time() - started:.1f}s")
                return
            except Exception as e:
                _last[name] = time.time()
                logger.warning(f"[Surprises] « {name} » impossible : {e}")
    _state["thread"] = threading.Thread(target=work, daemon=True)
    _state["thread"].start()


def pop(config, width, height, translate=lambda text: text, now=None):
    """Écran à montrer maintenant, sinon None. Prépare le suivant en arrière-plan quelques minutes avant."""
    now = now or time.time()
    _state["slides"] += 1
    every = max(1, int(config.get("surprises_every_minutes", 20))) * 60
    if _state["shown_at"] is None:
        _state["shown_at"] = now - every * 0.75  # premier écran assez vite après le démarrage
    asked = _asked(TURNS)
    if asked:
        _state.update(asked=asked, ready=None)
        if _state["thread"] and _state["thread"].is_alive():
            _state["thread"].join(60)
        _prepare(config, width, height, translate, asked)
        _state["thread"].join(10)  # plus long (mosaïque) : le diaporama continue, elle passera dès qu'elle est prête
    if _state["ready"]:
        name, path = _state["ready"]
        if name == _state["asked"] and os.path.exists(path):
            _state.update(ready=None, asked=None, shown_at=now, slides=0)
            _mark_shown(name, now)
            return path
        if not enabled(config, name) or not os.path.exists(path):  # désactivée entre-temps
            _state["ready"] = None
            _scenes.pop(path, None)
        elif now - _state["shown_at"] >= every and _state["slides"] > MIN_SLIDES:
            _state.update(ready=None, shown_at=now, slides=0)
            _mark_shown(name, now)
            return path
        return None
    busy = _state["thread"] and _state["thread"].is_alive()
    if not busy and _media and now - _state["shown_at"] >= every - 180 and _next(config, now):
        _prepare(config, width, height, translate)
    return None


def pick_reveal(config, path):
    """Effet pour cette photo (une sur « reveal_every »), sinon None ; jamais deux fois le même de suite."""
    if not str(path).lower().endswith((".jpg", ".jpeg", ".png")):
        return None
    asked = _asked(REVEALS)
    if asked:
        return asked
    names = [n for n in REVEALS if enabled(config, n)]
    if not names:
        return None
    _reveal["count"] += 1
    if _reveal["count"] < max(1, int(config.get("reveal_every", 10))):
        return None
    _reveal["count"] = 0
    name = random.choice([n for n in names if n != _reveal["last"]] or names)
    _reveal["last"] = name
    return name


def daylight_tint(config, now, sunrise=None, sunset=None):
    """
    Teinte (r, v, b) selon l'heure, 1 = inchangé : chaude autour du coucher du soleil et le soir, neutre dans la
    journée, légèrement fraîche le matin. Les changements durent une heure et demie, sans à-coup.
    """
    if not enabled(config, "daylight"):
        return (1.0, 1.0, 1.0)
    minute = now.hour * 60 + now.minute
    rise = sunrise.hour * 60 + sunrise.minute if sunrise else 7 * 60
    down = sunset.hour * 60 + sunset.minute if sunset else 20 * 60
    cool, neutral, warm = (0.95, 0.985, 1.0), (1.0, 1.0, 1.0), (1.0, 0.91, 0.78)
    points = [(0, warm), (max(1, rise - 60), warm), (rise + 30, cool), (rise + 150, neutral), (down - 75, neutral), (down + 15, warm), (1440, warm)]
    points.sort(key=lambda p: p[0])
    for (a, first), (b, second) in zip(points, points[1:]):
        if a <= minute <= b:
            t = (minute - a) / max(1, b - a)
            return tuple(x + (y - x) * t for x, y in zip(first, second))
    return neutral
