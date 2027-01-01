"""
Tableau familial : mots d'enfants, capsules temporelles et menus de la semaine, saisis dans l'interface (page Tableau
familial) et montrés par utils/home_scenes.py. Tout reste sur le cadre, et entre dans la sauvegarde complète (config/).
"""
import json
import uuid
from datetime import date, timedelta
from pathlib import Path

from utils.file_lock import locked
from utils.platform_info import tmp_path

STORE = Path(__file__).resolve().parent.parent / "config" / "family_board.json"
LOCK = tmp_path("pimmich_family_board.lock")
MAX_WORDS, MAX_CAPSULES, KEEP_WEEKS = 500, 100, 8
OPEN_DAYS = 7  # une capsule ouverte est montrée pendant une semaine


def load():
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"words": data.get("words", []), "capsules": data.get("capsules", []), "menus": data.get("menus", {})}


def _save(data):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(STORE)


def _clean(text, limit):
    text = "".join(c for c in str(text or "") if c == "\n" or c.isprintable()).strip()
    return text[:limit]


def add_word(text, who="", day=None):
    text, day = _clean(text, 240), day or date.today().isoformat()
    if not text or date.fromisoformat(day) > date.today():
        raise ValueError
    with locked(LOCK):
        data = load()
        data["words"] = (data["words"] + [{"id": uuid.uuid4().hex[:10], "text": text, "who": _clean(who, 40), "date": day}])[-MAX_WORDS:]
        _save(data)


def add_capsule(text, who, opens, today=None):
    text, today = _clean(text, 600), today or date.today()
    if not text or not today < date.fromisoformat(opens) <= today + timedelta(days=366 * 30):
        raise ValueError
    with locked(LOCK):
        data = load()
        if len(data["capsules"]) >= MAX_CAPSULES:
            raise ValueError
        data["capsules"].append({"id": uuid.uuid4().hex[:10], "text": text, "who": _clean(who, 40), "opens": opens, "written": today.isoformat()})
        _save(data)


def delete(kind, item):
    with locked(LOCK):
        data = load()
        kept = [w for w in data[kind] if w["id"] != item]
        if len(kept) == len(data[kind]):
            return False
        data[kind] = kept
        _save(data)
        return True


def capsules(today=None):
    """Capsules, la prochaine d'abord ; le texte n'est donné qu'une fois la date venue."""
    today = (today or date.today()).isoformat()
    return [dict(c, text=c["text"] if c["opens"] <= today else None, opened=c["opens"] <= today)
            for c in sorted(load()["capsules"], key=lambda c: c["opens"])]


def monday(day=None):
    day = day or date.today()
    return day - timedelta(days=day.weekday())


def menu(week=None):
    """Sept textes, du lundi au dimanche."""
    return (load()["menus"].get((week or monday()).isoformat()) or [""] * 7)[:7]


def set_menu(week, days):
    week = date.fromisoformat(week)
    if week.weekday() or not isinstance(days, list) or len(days) != 7:
        raise ValueError
    with locked(LOCK):
        data = load()
        data["menus"][week.isoformat()] = [_clean(d, 120).replace("\n", ", ") for d in days]
        data["menus"] = dict(sorted(data["menus"].items())[-KEEP_WEEKS:])
        _save(data)
