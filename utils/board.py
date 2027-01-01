"""
Dessin à plusieurs : un tableau commun. Chaque téléphone envoie ses traits, le cadre les dessine au fur et à mesure et
les autres téléphones les reçoivent. Un trait par ligne dans un fichier d'échange, hors carte SD.
"""
import io
import json
import secrets
import time

from PIL import Image, ImageDraw

from utils.file_lock import locked
from utils.platform_info import tmp_path

FILE = tmp_path("pimmich_board.jsonl")
PAPER = (252, 250, 244)
COLORS = ("#1f2933", "#e5484d", "#f59e0b", "#facc15", "#22a06b", "#2f80ed", "#8b5cf6", "#ec4899", "#fcfaf4")  # la dernière : gomme
WIDTHS = (0.006, 0.014, 0.035)
IDLE_SECONDS, MAX_SECONDS, MAX_STROKES, MAX_POINTS = 60, 15 * 60, 4000, 400


def _lock():
    return locked(FILE.with_suffix(".lock"))


def start(now=None):
    """Tableau neuf."""
    head = {"id": secrets.token_hex(4), "at": now or time.time()}
    with _lock():
        FILE.write_text(json.dumps(head) + "\n")
    return head["id"]


def read():
    """(identifiant, traits), ou (None, []) s'il n'y a pas de tableau."""
    try:
        lines = FILE.read_text().splitlines()
        return json.loads(lines[0])["id"], [json.loads(line) for line in lines[1:]]
    except (OSError, ValueError, IndexError, KeyError):
        return None, []


def active(now=None):
    """Tableau encore à l'écran (un trait ou un départ il y a moins d'une minute)."""
    try:
        return (now or time.time()) - FILE.stat().st_mtime < IDLE_SECONDS
    except OSError:
        return False


def clean(stroke):
    """Trait vérifié : {c: couleur, w: épaisseur, p: points entre 0 et 1}."""
    color, width, points = int(stroke["c"]), int(stroke["w"]), stroke["p"]
    if not (0 <= color < len(COLORS) and 0 <= width < len(WIDTHS) and isinstance(points, list) and 0 < len(points) <= MAX_POINTS):
        raise ValueError("trait refusé")
    return {"c": color, "w": width, "p": [[round(min(1.0, max(0.0, float(x))), 4), round(min(1.0, max(0.0, float(y))), 4)] for x, y in points]}


def add(board_id, strokes):
    """Ajoute des traits ; False si le tableau a changé ou s'il est plein."""
    lines = [json.dumps(clean(s), separators=(",", ":")) for s in strokes]
    with _lock():
        current, known = read()
        if current != board_id or len(known) + len(lines) > MAX_STROKES:
            return False
        with open(FILE, "a") as f:
            f.write("".join(line + "\n" for line in lines))
    return True


def picture(strokes, width, height):
    """Le dessin terminé, en PNG."""
    scale = 2
    image = Image.new("RGB", (width * scale, height * scale), PAPER)
    d = ImageDraw.Draw(image)
    for stroke in strokes:
        size = max(2, int(WIDTHS[stroke["w"]] * min(width, height) * scale))
        points = [(x * width * scale, y * height * scale) for x, y in stroke["p"]]
        if len(points) > 1:
            d.line(points, fill=COLORS[stroke["c"]], width=size, joint="curve")
        for x, y in (points[0], points[-1]):
            d.ellipse([x - size / 2, y - size / 2, x + size / 2, y + size / 2], fill=COLORS[stroke["c"]])
    out = io.BytesIO()
    image.resize((width, height), Image.LANCZOS).save(out, "PNG")
    return out.getvalue()
