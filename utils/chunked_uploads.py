"""
Envois par morceaux depuis le téléphone : chaque fichier arrive en petits morceaux ajoutés à la suite d'un fichier partiel.

Un envoi interrompu reprend où il s'était arrêté, et un morceau (ou un fichier) reçu deux fois n'est jamais enregistré deux
fois : le téléphone donne à chaque fichier un identifiant, gardé quelques jours après la fin de l'envoi.
"""
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from werkzeug.utils import secure_filename

from utils import members

CHUNK_MAX = 16 * 1024 * 1024       # le téléphone envoie des morceaux de 8 Mo
FREE_MARGIN = 500 * 1024 * 1024    # place toujours laissée libre sur le cadre
KEEP_SECONDS = 14 * 86400          # envois partiels et mémoire des envois terminés
_locks = {}
_locks_guard = threading.Lock()
_name_lock = threading.Lock()


class UploadError(Exception):
    """Envoi impossible. code : « offset » (reprendre à `received`), « space » ou « size »."""
    def __init__(self, code, received=0):
        super().__init__(code)
        self.code, self.received = code, received


def valid_id(upload_id):
    return bool(re.fullmatch(r"[0-9a-f]{8,40}", str(upload_id or "")))


def _lock(path):
    with _locks_guard:
        return _locks.setdefault(str(path), threading.Lock())


def media_name(name, upload_id):
    """Nom de fichier sûr, ou None si ce n'est ni une photo ni une vidéo prise en charge."""
    from utils.prepare_all_photos import is_media
    filename = secure_filename(name)
    if not is_media(filename):  # nom sans lettre latine (« 写真.jpg ») : secure_filename n'en garde que l'extension
        filename = f"photo_{upload_id[:8]}{Path(name).suffix.lower()}"
    return filename if is_media(filename) else None


def _finished(folder, upload_id, target_dir, recent=0):
    """Nom du fichier déjà enregistré par cet envoi, s'il est toujours dans target_dir (ou arrivé depuis moins de `recent` secondes)."""
    marker = Path(folder) / f"{upload_id}.done"
    try:
        name = json.loads(marker.read_text(encoding="utf-8"))["name"]
        fresh = time.time() - marker.stat().st_mtime < recent
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return name if fresh or (Path(target_dir) / name).is_file() else None


def state(folder, upload_id, target_dir, recent=0):
    """Octets déjà reçus, et nom final si le fichier est complet."""
    name = _finished(folder, upload_id, target_dir, recent)
    part = Path(folder) / f"{upload_id}.part"
    return {"done": bool(name), "name": name, "received": part.stat().st_size if part.is_file() else 0}


def add_chunk(folder, upload_id, target_dir, filename, size, offset, data, recent=0):
    """Ajoute un morceau ; au dernier, range le fichier dans target_dir. Renvoie l'état, avec `new` si le fichier vient d'arriver."""
    folder, target_dir = Path(folder), Path(target_dir)
    folder.mkdir(parents=True, exist_ok=True)
    part = folder / f"{upload_id}.part"
    with _lock(part):
        current = state(folder, upload_id, target_dir, recent)
        if current["done"]:
            return dict(current, received=size, new=False)
        received = current["received"]
        if received > size:  # reste d'un autre envoi : on repart de zéro
            part.unlink()
            received = 0
        if offset != received:
            raise UploadError("offset", received)
        if not data and received < size or received + len(data) > size:
            raise UploadError("size", received)
        if shutil.disk_usage(folder).free < size - received + FREE_MARGIN:
            raise UploadError("space", received)
        try:
            with open(part, "ab") as f:
                f.write(data)
        except OSError:
            if part.exists():
                os.truncate(part, received)  # morceau incomplet : il sera renvoyé en entier
            raise UploadError("space", received)
        received += len(data)
        if received < size:
            return {"done": False, "name": None, "received": received, "new": False}
        target_dir.mkdir(parents=True, exist_ok=True)
        with _name_lock:
            target = members.unique_name(target_dir, filename)
            shutil.move(str(part), str(target))
        (folder / f"{upload_id}.done").write_text(json.dumps({"name": target.name}), encoding="utf-8")
        return {"done": True, "name": target.name, "received": size, "new": True}


def clean(folder, now=None):
    """Oublie les envois abandonnés depuis longtemps."""
    limit = (now or time.time()) - KEEP_SECONDS
    for path in Path(folder).glob("*/*"):
        if path.suffix in (".part", ".done") and path.stat().st_mtime < limit:
            path.unlink(missing_ok=True)
