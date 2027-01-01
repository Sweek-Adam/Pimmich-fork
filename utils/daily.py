"""
Découverte du jour, cherchée en ligne une fois par jour et gardée sur le cadre : une œuvre du musée de Cleveland
(images et données CC0, sans clé : openaccess-api.clevelandart.org) et une image de la photothèque de la NASA (domaine
public ; seules celles créditées à la NASA et à ses propres équipes). La demande ne contient rien sur la famille.
"""
import hashlib
import io
import json
import logging
import random
import time
from datetime import date
from pathlib import Path

logger = logging.getLogger("pimmich.slideshow")
FOLDER = Path(__file__).resolve().parent.parent / "cache" / "daily"
HEADERS = {"User-Agent": "PhotoFrame/1.0"}
TIMEOUT, RETRY_SECONDS, MAX_BYTES = 20, 3600, 15_000_000
ART = "https://openaccess-api.clevelandart.org/api/artworks/"
NASA = "https://images-api.nasa.gov/search"
SUBJECTS = [("GSFC", "galaxy"), ("GSFC", "nebula"), ("GSFC", "earth from space"), ("GSFC", "aurora"), ("JPL", "saturn"), ("JPL", "jupiter"),
            ("JPL", "mars landscape"), ("JPL", "nebula"), ("JPL", "galaxy"), ("JPL", "earth"), ("JSC", "earth observation iss"), ("JSC", "spacewalk")]
# Seuls noms admis dans un crédit : la NASA, ses centres, ses missions et les équipes qui exploitent leurs caméras
NASA_TEAMS = r"""NASA|JPL|Caltech|GSFC|Goddard(?: Space Flight Center)?|JSC|Johnson Space Center|MSFC|KSC|Ames|Earth Observatory|SDO|MODIS|VIIRS|SVS|STScI|AURA|
Space Science Institute|MSSS|Malin Space Science Systems|SwRI|ASU|Cornell|Univ(?:ersity|\.)? of Arizona|Arizona State University|UCLA|MPS|DLR|IDA|Cassini|Hubble Heritage Team|
Rapid Response(?: Team)?|Scientific Visualization Studio|and|the|Team|by""".replace("\n", "")
_failed = {}


def _rng(kind, day):
    return random.Random(int(hashlib.sha256(f"{kind}{day.isoformat()}".encode()).hexdigest()[:12], 16))


def _json(get, url, **params):
    response = get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    response.raise_for_status()
    return response.json()


def _picture(get, url):
    """Image vérifiée (jamais plus de 15 Mo), 1920 points au plus."""
    from PIL import Image
    if not url.startswith("https://"):
        raise ValueError("adresse refusée")
    with get(url, headers=HEADERS, timeout=TIMEOUT, stream=True) as response:
        response.raise_for_status()
        data = b""
        for chunk in response.iter_content(65536):
            data += chunk
            if len(data) > MAX_BYTES:
                raise ValueError("image trop lourde")
    image = Image.open(io.BytesIO(data))
    image.draft("RGB", (1920, 1920))
    image = image.convert("RGB")
    image.thumbnail((1920, 1920), Image.LANCZOS)
    return image


def _artwork(get, day):
    query = {"cc0": "", "has_image": 1, "type": "Painting", "fields": "title,creators,creation_date,technique,share_license_status,images,url,accession_number"}
    total = int(_json(get, ART, limit=1, **query)["info"]["total"])
    for item in _json(get, ART, limit=10, skip=_rng("art", day).randrange(max(1, total - 10)), **query)["data"]:
        web = (item.get("images") or {}).get("web") or {}
        if item.get("share_license_status") != "CC0" or not web.get("url") or not item.get("title") or "text page" in item["title"].lower():
            continue
        ratio = float(web.get("width") or 1) / float(web.get("height") or 1)
        if not 0.45 <= ratio <= 2.4:  # rouleaux et frises : illisibles sur le cadre
            continue
        artist = next((c.get("description") for c in item.get("creators") or [] if c.get("description")), "")
        return _picture(get, web["url"]), {"title": item["title"], "by": artist, "date": item.get("creation_date") or "",
                                           "technique": item.get("technique") or "", "credit": "The Cleveland Museum of Art (CC0)"}
    return None


def nasa_credit(data):
    """Crédit à afficher si l'image vient de la NASA seule, sinon None."""
    import html
    import re
    text = re.sub(r"<[^>]+>", " ", html.unescape(data.get("description") or ""))
    found = re.search(r"credits?\s*:\s*((?:Univ\.|[^\n.#]){4,120})", text, re.I)
    credit = re.sub(r"\s+", " ", data.get("secondary_creator") or (found.group(1) if found else "")).strip()
    credit = re.split(r"\s+(?:To learn|Click|For more|Read|NASA image|Image|Text|Caption)\b", credit)[0].strip()
    others = re.sub(rf"\b(?:{NASA_TEAMS})\b", "", credit, flags=re.I)
    whole = f"{credit} {data.get('photographer') or ''} {text}"
    if not credit.upper().startswith("NASA") or re.search(r"[^\W\d_]", others) or re.search(r"copyright|©|\(c\)|\bESA\b|rights reserved|getty|courtesy", whole, re.I):
        return None
    return credit[:110]


def _space(get, day):
    rng = _rng("space", day)
    for center, words in rng.sample(SUBJECTS, 3):
        items = _json(get, NASA, q=words, center=center, media_type="image", page_size=100)["collection"]["items"]
        rng.shuffle(items)
        for item in items:
            data = (item.get("data") or [{}])[0]
            sizes = [link for link in item.get("links") or [] if link.get("width") and 1000 <= link["width"] <= 3200
                     and link.get("height") and 0.5 <= link["width"] / link["height"] <= 2.4 and link["href"].lower().endswith((".jpg", ".png"))]
            credit = nasa_credit(data)
            if credit and sizes and data.get("title"):
                best = min(sizes, key=lambda link: abs(link["width"] - 1920))
                return _picture(get, best["href"].replace("http://", "https://").replace(" ", "%20")), {
                    "title": data["title"][:90], "by": "", "date": str(data.get("date_created") or "")[:4], "technique": "", "credit": credit}
    return None


SOURCES = {"artwork": _artwork, "space": _space}


def today(kind, day=None, get=None):
    """(chemin de l'image, {title, by, date, technique, credit}) du jour, ou None (hors ligne, rien d'utilisable)."""
    day = day or date.today()
    picture, notes = FOLDER / f"{kind}.jpg", FOLDER / f"{kind}.json"
    try:
        known = json.loads(notes.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = None
    if known and known["day"] == day.isoformat() and picture.is_file():
        return str(picture), known
    if time.time() - _failed.get(kind, 0) < RETRY_SECONDS:
        return None
    if get is None:
        import requests
        get = requests.get
    try:
        found = SOURCES[kind](get, day)
    except Exception as e:  # panne, réponse inattendue : on réessaiera dans une heure
        logger.warning(f"[Découverte] « {kind} » indisponible : {type(e).__name__}")
        found = None
    if found is None:
        _failed[kind] = time.time()
        return None
    FOLDER.mkdir(parents=True, exist_ok=True)
    tmp = picture.with_suffix(".tmp")
    found[0].save(tmp, "JPEG", quality=90)
    notes.unlink(missing_ok=True)
    tmp.replace(picture)
    notes.write_text(json.dumps(dict(found[1], day=day.isoformat()), ensure_ascii=False), encoding="utf-8")
    return str(picture), dict(found[1], day=day.isoformat())
