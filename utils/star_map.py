"""Ciel étoilé au-dessus du cadre : position des étoiles et des constellations (resources/sky.json), sans internet."""
import json
import math
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "resources" / "sky.json"


@lru_cache(maxsize=1)
def load():
    return json.loads(DATA.read_text(encoding="utf-8"))


def sidereal(moment, lon):
    """Temps sidéral local, en degrés (ascension droite qui passe au sud)."""
    days = (moment.astimezone(timezone.utc) - datetime(2000, 1, 1, 12, tzinfo=timezone.utc)).total_seconds() / 86400
    return (280.46061837 + 360.98564736629 * days + lon) % 360


def horizontal(ra, dec, lat, lst):
    """(azimut depuis le nord vers l'est, hauteur) en degrés."""
    h, d, p = math.radians(lst - ra), math.radians(dec), math.radians(lat)
    altitude = math.asin(max(-1, min(1, math.sin(d) * math.sin(p) + math.cos(d) * math.cos(p) * math.cos(h))))
    azimuth = math.atan2(-math.sin(h) * math.cos(d), math.sin(d) * math.cos(p) - math.cos(d) * math.sin(p) * math.cos(h))
    return math.degrees(azimuth) % 360, math.degrees(altitude)


def project(azimuth, altitude, facing, width, height, horizon, span=120):
    """Point de l'écran en regardant vers `facing` (projection stéréographique), ou None s'il est hors du champ."""
    a, h, centre = math.radians(azimuth - facing), math.radians(altitude), math.radians(32)
    cosc = math.sin(centre) * math.sin(h) + math.cos(centre) * math.cos(h) * math.cos(a)
    if cosc < -0.2 or altitude < 0:
        return None
    k = 2 / (1 + cosc)
    x = k * math.cos(h) * math.sin(a)
    y = k * (math.cos(centre) * math.sin(h) - math.sin(centre) * math.cos(h) * math.cos(a))
    scale = width / (4 * math.tan(math.radians(span / 4)))
    base = -2 * math.tan(centre / 2)  # l'horizon, droit devant
    return width / 2 + x * scale, horizon - (y - base) * scale


def visible(lat, lon, moment, width, height, horizon):
    """{"stars": [(x, y, magnitude, couleur B-V)], "constellations": [{lignes, nom par langue, x, y, rank}], "facing"}."""
    data, lst = load(), sidereal(moment, lon)
    facing = 180 if lat >= 0 else 0  # vers l'équateur : c'est là que défilent les constellations

    def place(ra, dec):
        azimuth, altitude = horizontal(ra, dec, lat, lst)
        return project(azimuth, altitude, facing, width, height, horizon)
    stars = [(*p, mag, bv) for ra, dec, mag, bv in data["stars"] if (p := place(ra, dec)) and 0 <= p[0] < width and 0 <= p[1] < horizon]
    shapes = []
    for item in data["constellations"]:
        lines = [[place(*point) for point in line] for line in item["lines"]]
        points = [p for line in lines for p in line]
        inside = [p for p in points if p and 0 <= p[0] < width and 0 <= p[1] < horizon]
        if points and len(inside) >= 0.7 * len(points):
            x, y = sum(p[0] for p in inside) / len(inside), sum(p[1] for p in inside) / len(inside)
            shapes.append(dict(item, lines=[[p for p in line if p] for line in lines], x=x, y=y))
    return {"stars": stars, "constellations": shapes, "facing": facing}
