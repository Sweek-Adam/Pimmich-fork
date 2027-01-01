"""
Prénoms : qui est sur les photos, sans aucun service en ligne.

- Les visages sont repérés par YuNet (utils/faces.py), puis résumés en 128 nombres par SFace (OpenCV Zoo, licence
  Apache 2.0, 37 Mo téléchargés une fois à la demande et vérifiés par leur empreinte). Calcul sur le Raspberry Pi, dans
  un processus à part et peu prioritaire : le diaporama et l'interface ne sont pas ralentis.
- Les visages inconnus qui se ressemblent sont réunis en groupes : on donne un prénom au groupe, pas à chaque photo.
- Un visage proche de ceux déjà nommés reçoit le même prénom automatiquement ; une erreur se corrige d'un clic, et
  la correction est retenue.

Les choix faits à la main sont dans config/family.json (gardés par la sauvegarde complète, jamais envoyés sur Google Drive) ; le reste se
recalcule (cache/).
"""
import hashlib
import json
import logging
import os
import re
import secrets
import subprocess
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path

import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
MODEL = BASE_DIR / "cache" / "family" / "face_recognition_sface_2021dec.onnx"
MODEL_URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_recognition_sface/"
             "face_recognition_sface_2021dec.onnx")
MODEL_SHA256 = "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"
CHOICES_FILE = BASE_DIR / "config" / "family.json"
INDEX_FILE = BASE_DIR / "cache" / "family" / "index.json"
VECTORS_FILE = BASE_DIR / "cache" / "family" / "vectors.npz"
PROGRESS_FILE = BASE_DIR / "cache" / "family" / "progress.json"
SAME_PERSON = 0.45   # ressemblance (cosinus) pour donner un prénom tout seul ; SFace conseille 0,363, trop large pour une famille
SAME_GROUP = 0.48    # ressemblance au centre d'un groupe de visages inconnus
MARGIN = 0.05        # avance nécessaire sur la deuxième personne
MIN_FACE = 48        # côté minimal d'un visage (pixels) pour être reconnaissable
IGNORED = "-"        # visage à ne plus proposer (inconnu dans la rue, statue...)
INSTALL = {"running": False, "error": None}
logger = logging.getLogger("pimmich.family")
_lock = threading.RLock()
_process = [None]


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


# --- Modèle ---

def installed():
    return MODEL.is_file()


def install(get=None):
    """Télécharge le modèle ; un fichier dont l'empreinte ne correspond pas est refusé."""
    import requests
    INSTALL.update(running=True, error=None)
    part = MODEL.with_suffix(".part")
    try:
        MODEL.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        with (get or requests.get)(MODEL_URL, stream=True, timeout=60) as response:
            response.raise_for_status()
            with open(part, "wb") as f:
                for chunk in response.iter_content(1 << 20):
                    f.write(chunk)
                    digest.update(chunk)
        if digest.hexdigest() != MODEL_SHA256:
            raise ValueError("Fichier inattendu : refusé.")
        part.replace(MODEL)
    except Exception as e:
        part.unlink(missing_ok=True)
        INSTALL["error"] = str(e)[:200]
        raise
    finally:
        INSTALL["running"] = False


# --- Visages de toutes les photos ---

def face_id(key, box):
    return hashlib.sha1(f"{key}:{','.join(f'{v:.3f}' for v in box)}".encode()).hexdigest()[:14]


def read_faces(path, recognizer, detector):
    """[(cadre relatif (x, y, l, h), 128 nombres)] des visages assez grands d'une photo."""
    import cv2
    from utils import compositions
    image = compositions.load_photo(str(path), 1600)
    if image is None:
        return []
    pixels = np.asarray(image)[:, :, ::-1].copy()
    h, w = pixels.shape[:2]
    scale = min(1.0, 640 / max(w, h))
    small = cv2.resize(pixels, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA) if scale < 1 else pixels
    detector.setInputSize((small.shape[1], small.shape[0]))
    _ok, found = detector.detect(small)
    faces = []
    for row in found if found is not None else []:
        row = np.array(row, dtype=np.float32)
        row[:14] /= scale
        x, y, fw, fh = (float(v) for v in row[:4])
        if min(fw, fh) < MIN_FACE:
            continue
        vector = recognizer.feature(recognizer.alignCrop(pixels, row)).flatten()
        x0, y0 = max(0.0, x / w), max(0.0, y / h)
        box = [round(x0, 4), round(y0, 4), round(min(1 - x0, fw / w), 4), round(min(1 - y0, fh / h), 4)]
        faces.append((box, vector / (np.linalg.norm(vector) or 1)))
    return faces


def _load_vectors():
    try:
        with np.load(VECTORS_FILE, allow_pickle=False) as data:
            return dict(zip(data["ids"].tolist(), data["vectors"].astype(np.float32)))
    except (OSError, ValueError, KeyError):
        return {}


def _save_vectors(vectors):
    VECTORS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = VECTORS_FILE.with_name("vectors.tmp.npz")
    np.savez(tmp, ids=np.array(list(vectors), dtype="U14"),
             vectors=np.array(list(vectors.values()), dtype=np.float16).reshape(-1, 128))
    tmp.replace(VECTORS_FILE)


def _pending(index):
    from utils import photo_index
    paths = {f"{p.parent.name}/{p.name}": p for p in photo_index._photos(photo_index.PREPARED_DIR)}
    todo = [(k, p) for k, p in paths.items() if index.get(k, {}).get("t") != int(p.stat().st_mtime)]
    return paths, todo


def update_index(read=None, save_every=40):
    """Lit les visages des photos nouvelles ou modifiées, oublie celles disparues ; nombre de photos lues."""
    index, vectors = _read(INDEX_FILE, {}), _load_vectors()
    paths, todo = _pending(index)
    for key in [k for k in index if k not in paths]:
        index.pop(key)
    if todo and read is None:
        import cv2
        from utils import faces
        cv2.setNumThreads(2)  # deux cœurs restent libres pour le diaporama
        detector = cv2.FaceDetectorYN.create(str(faces.MODEL), "", (320, 320), faces.MIN_SCORE, 0.3, 50)
        recognizer = cv2.FaceRecognizerSF.create(str(MODEL), "")
        read = lambda path: read_faces(path, recognizer, detector)  # noqa: E731

    def save(done):
        known = {f["id"] for entry in index.values() for f in entry["faces"]}
        _save_vectors({i: v for i, v in vectors.items() if i in known})
        _write(INDEX_FILE, index)
        _write(PROGRESS_FILE, {"done": done, "total": len(todo), "at": time.time()})
    for count, (key, path) in enumerate(todo, 1):
        entry = {"t": int(path.stat().st_mtime), "faces": []}
        try:
            for box, vector in read(path):
                fid = face_id(key, box)
                vectors[fid] = vector
                entry["faces"].append({"id": fid, "box": box})
        except Exception as e:
            logger.warning(f"[Prénoms] {path.name} : {e}")
        index[key] = entry
        if count % save_every == 0:
            save(count)
        elif count % 5 == 0:
            _write(PROGRESS_FILE, {"done": count, "total": len(todo), "at": time.time()})
    save(len(todo))
    return len(todo)


def _step_aside():
    """Dans le processus lancé : priorité basse, et premier arrêté si la mémoire manque (jamais le diaporama)."""
    os.nice(15)
    try:
        with open("/proc/self/oom_score_adj", "w") as f:
            f.write("800")
    except OSError:
        pass


def start_index():
    """Lance la lecture des visages à part, si elle n'est pas déjà en cours ; False si rien à lancer."""
    with _lock:
        if running() or not installed():
            return False
        _process[0] = subprocess.Popen([sys.executable, "-m", "utils.family"], cwd=BASE_DIR,
                                       preexec_fn=_step_aside if os.name == "posix" else None,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True


def running():
    return _process[0] is not None and _process[0].poll() is None


def progress():
    state = _read(PROGRESS_FILE, {"done": 0, "total": 0})
    return {"running": running(), "done": state.get("done", 0), "total": state.get("total", 0)}


def new_photos():
    return len(_pending(_read(INDEX_FILE, {}))[1])


# --- Prénoms ---

def choices():
    data = _read(CHOICES_FILE, {})
    return {"people": data.get("people", []), "faces": data.get("faces", {}), "not": data.get("not", {})}


def all_faces():
    """{identifiant: {key, box}} de tous les visages lus."""
    return {f["id"]: {"key": key, "box": f["box"]} for key, entry in _read(INDEX_FILE, {}).items() for f in entry["faces"]}


_recognized = {"stamp": None, "faces": {}}


def _stamp():
    def of(path):
        try:
            info = path.stat()
            return info.st_mtime_ns, info.st_size
        except OSError:
            return None
    return of(CHOICES_FILE), of(VECTORS_FILE), of(INDEX_FILE)


def recognized():
    """{visage: (personne, choisi à la main ?)} : choix de la famille, puis ressemblance avec les visages nommés."""
    with _lock:
        stamp = _stamp()
        if _recognized["stamp"] == stamp:
            return _recognized["faces"]
        data, faces, vectors = choices(), all_faces(), _load_vectors()
        people = {p["id"] for p in data["people"]}
        result = {f: (p, True) for f, p in data["faces"].items() if f in faces and (p in people or p == IGNORED)}
        examples = {}
        for face, (person, _manual) in result.items():
            if person != IGNORED and face in vectors:
                examples.setdefault(person, []).append(vectors[face])
        unknown = [f for f in faces if f not in result and f in vectors]
        if examples and unknown:
            matrix, names = np.array([vectors[f] for f in unknown]), list(examples)
            scores = []
            for person in names:  # moyenne des trois visages nommés les plus proches (un enfant change avec les années)
                likeness = np.sort(matrix @ np.array(examples[person]).T, axis=1)[:, ::-1][:, :3]
                scores.append(likeness.mean(axis=1))
            scores = np.array(scores).T
            taken = {}  # une personne n'est qu'une fois sur une photo
            for face, (person, _manual) in result.items():
                taken.setdefault(faces[face]["key"], set()).add(person)
            for row in np.argsort(-scores.max(axis=1)):
                face, line = unknown[row], scores[row].copy()
                for refused in data["not"].get(face, []):
                    if refused in names:
                        line[names.index(refused)] = -1
                order = np.argsort(-line)
                best, second = line[order[0]], line[order[1]] if len(order) > 1 else -1
                person, here = names[order[0]], taken.setdefault(faces[face]["key"], set())
                if best >= SAME_PERSON and best - second >= MARGIN and person not in here:
                    result[face] = (person, False)
                    here.add(person)
        _recognized.update(stamp=stamp, faces=result)
        return result


def groups(limit=30, smallest=2):
    """Visages encore sans prénom, réunis par ressemblance : [[identifiants]], les plus grands groupes d'abord."""
    named, vectors, faces = recognized(), _load_vectors(), all_faces()
    found = []  # [somme des vecteurs, identifiants]
    for face in faces:
        if face in named or face not in vectors:
            continue
        vector = vectors[face]
        best, score = None, SAME_GROUP
        for group in found:
            likeness = float(vector @ group[0]) / (float(np.linalg.norm(group[0])) or 1)
            if likeness > score:
                best, score = group, likeness
        if best is None:
            found.append([vector.copy(), [face]])
        else:
            best[0] += vector
            best[1].append(face)
    return sorted((g[1] for g in found if len(g[1]) >= smallest), key=len, reverse=True)[:limit]


def _clean_name(name):
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f<>]", "", str(name or ""))).strip()[:40]


def name_faces(face_ids, name):
    """Donne un prénom à des visages ; crée la personne si elle est nouvelle. Renvoie son identifiant."""
    name, known = _clean_name(name), all_faces()
    face_ids = [f for f in face_ids if f in known]
    if not name or not face_ids:
        raise ValueError
    with _lock:
        data = choices()
        person = next((p for p in data["people"] if p["name"].casefold() == name.casefold()), None)
        if person is None:
            person = {"id": secrets.token_hex(4), "name": name, "birth": None}
            data["people"].append(person)
        for face in face_ids:
            data["faces"][face] = person["id"]
            data["not"].pop(face, None)
        _write(CHOICES_FILE, data)
        return person["id"]


def ignore_faces(face_ids):
    with _lock:
        data, known = choices(), all_faces()
        data["faces"].update({f: IGNORED for f in face_ids if f in known})
        _write(CHOICES_FILE, data)


def reject(person_id, face_ids):
    """« Ce n'est pas cette personne » : retenu pour ne plus la proposer sur ces visages."""
    with _lock:
        data, known = choices(), all_faces()
        for face in face_ids:
            if face not in known:
                continue
            if data["faces"].get(face) == person_id:
                data["faces"].pop(face)
            refused = data["not"].setdefault(face, [])
            if person_id not in refused:
                refused.append(person_id)
        _write(CHOICES_FILE, data)


def set_links(person_id, parents=None, partner=None):
    """Parents (deux au plus) et conjoint d'une personne, pour l'arbre de famille."""
    with _lock:
        data = choices()
        known = {p["id"]: p for p in data["people"]}
        person = known[person_id]
        parents = list(dict.fromkeys(p for p in parents or [] if p))
        if len(parents) > 2 or any(p not in known or p == person_id for p in parents + ([partner] if partner else [])) or partner in parents:
            raise ValueError
        above, seen = list(parents), set()
        while above:  # personne ne peut être son propre ancêtre
            other = above.pop()
            if other == person_id:
                raise ValueError
            if other not in seen:
                seen.add(other)
                above += [p for p in known[other].get("parents") or [] if p in known]
        person["parents"] = parents
        for other in known.values():  # le lien de couple est réciproque et unique
            if other.get("partner") in (person_id, partner) and other["id"] not in (person_id, partner):
                other["partner"] = None
            elif other["id"] == person.get("partner") and other["id"] != partner:
                other["partner"] = None
        person["partner"] = partner or None
        if partner:
            known[partner]["partner"] = person_id
        _write(CHOICES_FILE, data)


def edit_person(person_id, name=None, birth=None):
    """Change le prénom ou la date de naissance (AAAA-MM-JJ, "" pour l'effacer). Même prénom qu'une autre : réunies."""
    with _lock:
        data = choices()
        person = next((p for p in data["people"] if p["id"] == person_id), None)
        if person is None:
            raise KeyError(person_id)
        if birth is not None:
            if birth and not date(1900, 1, 1) <= date.fromisoformat(birth) <= date.today():
                raise ValueError
            person["birth"] = birth or None
        if name is not None:
            name = _clean_name(name)
            if not name:
                raise ValueError
            twin = next((p for p in data["people"] if p["id"] != person_id and p["name"].casefold() == name.casefold()), None)
            if twin:
                data["faces"] = {f: twin["id"] if p == person_id else p for f, p in data["faces"].items()}
                twin["birth"] = twin.get("birth") or person.get("birth")
                twin["parents"] = twin.get("parents") or person.get("parents") or []
                twin["partner"] = twin.get("partner") or person.get("partner")
                for other in data["people"]:  # les liens de parenté suivent
                    other["parents"] = [q for q in dict.fromkeys(twin["id"] if q == person_id else q for q in other.get("parents") or []) if q != other["id"]]
                    if other.get("partner") == person_id:
                        other["partner"] = twin["id"] if other is not twin else None
                data["people"].remove(person)
            else:
                person["name"] = name
        _write(CHOICES_FILE, data)


def delete_person(person_id):
    with _lock:
        data = choices()
        data["people"] = [p for p in data["people"] if p["id"] != person_id]
        data["faces"] = {f: p for f, p in data["faces"].items() if p != person_id}
        data["not"] = {f: kept for f, refused in data["not"].items() if (kept := [p for p in refused if p != person_id])}
        _write(CHOICES_FILE, data)


def forget_everything():
    """Efface prénoms, visages et modèle : plus rien n'est gardé."""
    with _lock:
        if running():
            _process[0].terminate()
            _process[0].wait(10)
        for path in (CHOICES_FILE, INDEX_FILE, VECTORS_FILE, PROGRESS_FILE, MODEL):
            path.unlink(missing_ok=True)


# --- Pour le reste du cadre ---

def people():
    """Personnes, avec leurs visages : [{id, name, birth, faces: [identifiants], manual: nombre choisis à la main}]."""
    by_person = {}
    for face, (person, manual) in recognized().items():
        by_person.setdefault(person, []).append((face, manual))
    return [dict(p, faces=[f for f, _m in sorted(by_person.get(p["id"], []), key=lambda x: not x[1])],
                 manual=sum(m for _f, m in by_person.get(p["id"], []))) for p in choices()["people"]]


def photos_of(person_id):
    """Photos d'une personne : [(source/nom.jpg, cadre du visage)]."""
    faces = all_faces()
    return [(faces[f]["key"], faces[f]["box"]) for f, (p, _m) in recognized().items() if p == person_id]


def names_by_photo():
    """{source/nom.jpg: [prénoms]} pour la bibliothèque."""
    if not CHOICES_FILE.exists():
        return {}
    names, faces, found = {p["id"]: p["name"] for p in choices()["people"]}, all_faces(), {}
    for face, (person, _manual) in recognized().items():
        if person in names:
            found.setdefault(faces[face]["key"], []).append(names[person])
    return found


def face_image(face, size=160):
    """Vignette carrée d'un visage (image Pillow), ou None."""
    from utils import compositions, photo_index
    info = all_faces().get(face)
    if info is None:
        return None
    image = compositions.load_photo(str(photo_index.PREPARED_DIR / info["key"]), 1000)
    if image is None:
        return None
    x, y, w, h = info["box"]
    side = max(w * image.width, h * image.height) * 1.5
    cx, cy = (x + w / 2) * image.width, (y + h / 2) * image.height
    return image.crop((int(cx - side / 2), int(cy - side / 2), int(cx + side / 2), int(cy + side / 2))).resize((size, size))


def age_at(person, day):
    """Âge (années) un jour donné, ou None sans date de naissance."""
    try:
        birth = date.fromisoformat(person.get("birth") or "")
    except ValueError:
        return None
    day = day.date() if isinstance(day, datetime) else day
    return day.year - birth.year - ((day.month, day.day) < (birth.month, birth.day)) if day >= birth else None


if __name__ == "__main__":
    update_index()
