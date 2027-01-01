"""
Duel de photos : deux photos à l'écran, chacun vote depuis son téléphone (page des invités, réseau de la maison).

Le diaporama lance le duel (`start`), l'interface reçoit les votes (`vote`) : un seul fichier d'échange, hors carte SD,
protégé par un verrou. Le vote reste ouvert après le passage à l'écran, jusqu'au duel suivant (ou 12 heures). Les
résultats sont gardés à part des réactions, pour ne pas fausser les « photos les plus aimées ».
"""
import json
import secrets
import time
from pathlib import Path

from utils.file_lock import locked
from utils.platform_info import tmp_path

BASE_DIR = Path(__file__).resolve().parent.parent
STATE = tmp_path("pimmich_duel.json")
RESULTS = BASE_DIR / "cache" / "duels.json"
OPEN_SECONDS = 12 * 3600
KEEP = 400


def _read(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _lock():
    return locked(STATE.with_suffix(".lock"))


def start(photos, now=None):
    """Nouveau duel entre deux photos (chemins relatifs à static/) ; le précédent est terminé et compté."""
    now = now or time.time()
    with _lock():
        previous = _read(STATE, None)
        if previous:
            _record(previous)
        duel = {"id": secrets.token_hex(4), "photos": list(photos), "at": now, "votes": {}}
        _write(STATE, duel)
    return duel


def _record(duel):
    votes = counts(duel)
    if not sum(votes):
        return
    results = _read(RESULTS, [])
    if any(r["id"] == duel["id"] for r in results):
        return
    _write(RESULTS, ([{"id": duel["id"], "at": duel["at"], "photos": duel["photos"], "votes": votes}] + results)[:KEEP])


def current(now=None):
    """Duel ouvert au vote, sinon None."""
    duel = _read(STATE, None)
    return duel if duel and (now or time.time()) - duel["at"] < OPEN_SECONDS else None


def counts(duel):
    sides = list(duel["votes"].values())
    return [sides.count(0), sides.count(1)]


def vote(duel_id, side, device, now=None):
    """Un vote par appareil (le dernier compte). Renvoie le duel, ou None s'il est terminé."""
    if side not in (0, 1):
        raise ValueError("camp inconnu")
    with _lock():
        duel = current(now)
        if not duel or duel["id"] != duel_id:
            return None
        duel["votes"][device] = side
        _write(STATE, duel)
    return duel


def winner(duel):
    a, b = counts(duel)
    return None if a == b else 0 if a > b else 1


def points(since, now=None):
    """{photo: votes reçus} dans les duels depuis `since` (horodatage), celui en cours compris."""
    found = {}
    duel = _read(STATE, None)
    rows = [dict(duel, votes=counts(duel))] if duel else []
    for row in rows + [r for r in _read(RESULTS, []) if not duel or r["id"] != duel["id"]]:
        if row["at"] >= since:
            for photo, count in zip(row["photos"], row["votes"]):
                if count:
                    found[photo] = found.get(photo, 0) + count
    return found
