"""
Écrans « découverte du jour » : éphéméride et mot du jour (calculés ou livrés avec le cadre), œuvre d'art et image de
l'espace (utils/daily.py). Même forme que utils/surprise_scenes.py : (image, photos utilisées) ou None.
"""
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw

from utils import compositions as base, daily, sky
from utils.home_scenes import BOLD, HANDWRITING, PLAIN, TITLE, WEEKDAYS, _config, paragraph
from utils.message_renderer import N_, _gradient, _paste_with_shadow, _textured, _vignette
from utils.surprise_scenes import MONTHS, _center, _dated

WORDS = Path(__file__).resolve().parent.parent / "resources" / "words.json"
MOONS = {"new": N_("Nouvelle lune"), "waxing_crescent": N_("Premier croissant"), "first_quarter": N_("Premier quartier"), "waxing_gibbous": N_("Lune gibbeuse croissante"),
         "full": N_("Pleine lune"), "waning_gibbous": N_("Lune gibbeuse décroissante"), "last_quarter": N_("Dernier quartier"), "waning_crescent": N_("Dernier croissant")}


def _duration(minutes):
    return f"{minutes // 60} h {minutes % 60:02d}"


def almanac(media, W, H, rng, t, now=None):
    """Éphéméride : la page du jour d'un calendrier à feuilles, le soleil, la lune, et une photo prise ce jour-là."""
    now = now or datetime.now()
    today, unit, tall = now.date(), min(W, H), H > W
    facts = sky.today(_config(), now)
    lines = [(t(N_("Jour {n} de l'année")).replace("{n}", str(today.timetuple().tm_yday)), t(N_("Semaine {n}")).replace("{n}", str(today.isocalendar()[1])))]
    rise, down = facts.get("sunrise"), facts.get("sunset")
    if rise and down:
        length = int((down - rise).total_seconds() // 60)
        lines.append((t(N_("Soleil")), f"{rise:%H:%M} – {down:%H:%M}"))
        coords = sky.location(_config())
        before = sky.sun_times(coords[0], coords[1], today - timedelta(days=7))
        change = length - int((before[1] - before[0]).total_seconds() // 60) if None not in before else 0
        lines.append((t(N_("Durée du jour")), _duration(length)))
        if change:
            lines.append((t(N_("En une semaine")), t(N_("{n} min de jour en plus")).replace("{n}", str(change)) if change > 0 else t(N_("{n} min de jour en moins")).replace("{n}", str(-change))))
    moon = facts["moon"]
    lines.append((t(N_("Lune")), t(MOONS.get(moon["phase"], moon["phase"]))))
    left = (date(today.year, 12, 31) - today).days
    lines.append((t(N_("Avant la fin de l'année")), t(N_("{n} jours")).replace("{n}", str(left)) if left > 1 else t(N_("Demain, c'est le réveillon !")) if left else t(N_("C'est le dernier jour !"))))
    same = [(p, d) for p, d in _dated(media) if (d.month, d.day) == (today.month, today.day) and d.year < today.year]
    photo = None
    for path, taken in rng.sample(same, min(3, len(same))):
        photo = base.load_photo(path, max(W, H) // 2)
        if photo is not None:
            break
    canvas = _textured(_gradient(W, H, (238, 226, 200), (214, 194, 158)), rng, 10).convert("RGBA")
    pw, ph = int(unit * (0.62 if not tall else 0.66)), int(unit * (0.84 if not tall else 0.72))
    page = Image.new("RGBA", (pw, ph), (255, 253, 246, 255))
    d = ImageDraw.Draw(page)
    red = (190, 52, 48)
    d.rectangle([0, 0, pw, ph * 0.19], fill=red)
    for k in range(9):  # perforations
        x = pw * (k + 0.5) / 9
        d.ellipse([x - pw * 0.012, ph * 0.02, x + pw * 0.012, ph * 0.02 + pw * 0.024], fill=(226, 210, 178))
    _center(d, f"{t(MONTHS[today.month - 1])} {today.year}".upper(), BOLD, pw * 0.085, (pw / 2, ph * 0.115), (255, 255, 255), pw * 0.9)
    _center(d, str(today.day), BOLD, pw * 0.56, (pw / 2, ph * 0.51), red if today.weekday() == 6 else (44, 40, 44), pw * 0.9)
    _center(d, t(WEEKDAYS[today.weekday()]).capitalize(), TITLE, pw * 0.15, (pw / 2, ph * 0.87), (44, 40, 44), pw * 0.9)
    _paste_with_shadow(canvas, page, (int(W * (0.24 if not tall else 0.5)), int(H * (0.5 if not tall else 0.24))))
    d = ImageDraw.Draw(canvas)
    x, w = (W * 0.47, W * 0.47) if not tall else (W * 0.1, W * 0.8)
    y, room = (H * 0.08, H * (0.46 if photo else 0.84)) if not tall else (H * 0.48, H * (0.24 if photo else 0.44))
    step = room / len(lines)
    for name, value in lines:
        size = min(unit * 0.042, step * 0.52)
        _center(d, name, PLAIN, size, (x, y + step / 2), (120, 98, 70), w * 0.48, anchor="lm")
        value_right = x + w
        if value == lines[-2][1]:
            s = int(min(step * 0.8, unit * 0.07))
            canvas.alpha_composite(sky.moon_image(s, moon["age"]), (int(value_right - s), int(y + step / 2 - s / 2)))
            d, value_right = ImageDraw.Draw(canvas), value_right - s - unit * 0.015
        _center(d, value, BOLD, size, (value_right, y + step / 2), (54, 44, 38), w * 0.5, anchor="rm")
        d.line([(x, y + step), (x + w, y + step)], fill=(190, 168, 130, 255), width=max(1, unit // 540))
        y += step
    if photo is not None:
        box = (w * 0.96, H * 0.3) if not tall else (w, H * 0.19)
        framed = base.framed(base.fit_inside(photo, *box), max(6, unit // 90))
        cy = H * 0.75 if not tall else H * 0.845
        _paste_with_shadow(canvas, framed.rotate(rng.uniform(-2, 2), resample=Image.BICUBIC, expand=True), (int(x + w / 2), int(cy)))
        years = today.year - taken.year
        label = t(N_("Il y a un an, ce jour-là")) if years == 1 else t(N_("Il y a {n} ans, ce jour-là")).replace("{n}", str(years))
        _center(ImageDraw.Draw(canvas), label, HANDWRITING, unit * 0.055, (x + w / 2, cy + framed.height / 2 + unit * 0.045), (90, 66, 44), w)
    return canvas.convert("RGB"), [path] if photo is not None else []


def word_of(day, language):
    """[mot, nature, définition, exemple] du jour dans cette langue."""
    data = json.loads(WORDS.read_text(encoding="utf-8"))
    words = data.get(language) or data["fr"]
    return words[day.toordinal() % len(words)]


def word(media, W, H, rng, t, today=None):
    name, kind, meaning, example = word_of(today or date.today(), (_config().get("language") or "fr")[:2])
    unit, tall = min(W, H), H > W
    canvas = _textured(_gradient(W, H, (246, 238, 220), (232, 218, 190)), rng, 12).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    d.rectangle([W * 0.04, H * 0.05, W * 0.96, H * 0.95], outline=(128, 90, 60, 255), width=max(3, unit // 270))
    d.rectangle([W * 0.05, H * 0.05 + W * 0.01, W * 0.95, H * 0.95 - W * 0.01], outline=(128, 90, 60, 120), width=max(1, unit // 700))
    _center(d, t(N_("Le mot du jour")).upper(), BOLD, unit * 0.034, (W / 2, H * 0.14), (158, 84, 56), W * 0.8)
    _center(d, name, TITLE, unit * 0.17, (W / 2, H * (0.32 if not tall else 0.28)), (48, 38, 34), W * 0.84)
    _center(d, kind, HANDWRITING, unit * 0.055, (W / 2, H * (0.445 if not tall else 0.37)), (128, 104, 84), W * 0.8)
    paragraph(d, meaning, PLAIN, unit * 0.05, (W * 0.11, H * 0.5 if not tall else H * 0.42, W * 0.78, H * 0.2), (58, 48, 44), 1.4)
    paragraph(d, example, HANDWRITING, unit * 0.07, (W * 0.1, H * (0.71 if not tall else 0.66), W * 0.8, H * 0.18), (158, 84, 56), 1.1)
    return canvas.convert("RGB"), []


def artwork(media, W, H, rng, t):
    found = daily.today("artwork")
    if found is None:
        return None
    path, notes = found
    image, unit, tall = base.load_photo(path, max(W, H)), min(W, H), H > W
    wall = _vignette(_textured(_gradient(W, H, (82, 98, 92), (48, 60, 58)), rng, 7), 0.45).convert("RGBA")
    photo = base.fit_inside(image, W * (0.56 if not tall else 0.84), H * (0.8 if not tall else 0.6))
    edge, mat = max(10, unit // 36), max(4, unit // 150)
    frame = Image.new("RGBA", (photo.width + 2 * (edge + mat), photo.height + 2 * (edge + mat)), (122, 86, 40, 255))
    f = ImageDraw.Draw(frame)
    for k in range(edge):  # moulure dorée
        light = 1 - abs(k / edge - 0.4) * 1.1
        f.rectangle([k, k, frame.width - 1 - k, frame.height - 1 - k], outline=tuple(int(c * (0.55 + 0.45 * light)) for c in (226, 180, 96)) + (255,))
    f.rectangle([edge, edge, frame.width - edge - 1, frame.height - edge - 1], fill=(30, 24, 20, 255))
    frame.paste(photo.convert("RGB"), (edge + mat, edge + mat))
    _paste_with_shadow(wall, frame, (int(W * (0.34 if not tall else 0.5)), int(H * (0.5 if not tall else 0.37))))
    bw, bh = int(W * (0.27 if not tall else 0.8)), int(H * (0.5 if not tall else 0.2))
    label = Image.new("RGBA", (bw, bh), (250, 248, 240, 255))
    d, pad, ink = ImageDraw.Draw(label), bw * 0.07, (46, 42, 40)
    _center(d, t(N_("L'œuvre du jour")).upper(), BOLD, unit * 0.022, (pad, bh * 0.1), (170, 110, 50), bw - 2 * pad, anchor="lm")
    paragraph(d, notes["title"], BOLD, unit * 0.04, (pad, bh * 0.17, bw - 2 * pad, bh * 0.3), ink, 1.25, anchor="lm")
    paragraph(d, "\n".join(x for x in (notes["by"], notes["date"]) if x), PLAIN, unit * 0.028, (pad, bh * 0.49, bw - 2 * pad, bh * 0.22), ink, 1.3, anchor="lm")
    paragraph(d, notes["technique"], PLAIN, unit * 0.022, (pad, bh * 0.72, bw - 2 * pad, bh * 0.12), (110, 102, 96), 1.3, anchor="lm")
    _center(d, notes["credit"], PLAIN, unit * 0.018, (pad, bh * 0.92), (140, 130, 122), bw - 2 * pad, anchor="lm")
    _paste_with_shadow(wall, label, (int(W * (0.825 if not tall else 0.5)), int(H * (0.5 if not tall else 0.84))))
    return wall.convert("RGB"), []


def space(media, W, H, rng, t):
    found = daily.today("space")
    if found is None:
        return None
    path, notes = found
    image, unit = base.load_photo(path, max(W, H)), min(W, H)
    canvas = Image.new("RGB", (W, H), (6, 8, 18))
    close = abs(image.width / image.height - W / H) / (W / H) < 0.12
    photo = base.cover(image, W, H) if close else base.fit_inside(image, W, H)
    canvas.paste(photo.convert("RGB"), ((W - photo.width) // 2, (H - photo.height) // 2))
    band = int(unit * 0.2)
    shade = Image.new("L", (1, band))
    for y in range(band):
        shade.putpixel((0, y), int(215 * min(1, y / band * 1.7)))
    canvas.paste((6, 8, 18), (0, H - band), shade.resize((W, band)))
    d = ImageDraw.Draw(canvas)
    _center(d, t(N_("L'image de l'espace")).upper(), BOLD, unit * 0.022, (unit * 0.04, H - unit * 0.125), (150, 190, 255), W * 0.8, anchor="lm")
    _center(d, f"{notes['title']} ({notes['date']})" if notes["date"] else notes["title"], BOLD, unit * 0.04, (unit * 0.04, H - unit * 0.08), (255, 255, 255), W - unit * 0.08, anchor="lm")
    _center(d, t(N_("Crédit : {name}")).replace("{name}", notes["credit"]), PLAIN, unit * 0.022, (unit * 0.04, H - unit * 0.035), (200, 206, 220), W - unit * 0.08, anchor="lm")
    return canvas, []


SCENES = {"almanac": almanac, "word": word, "artwork": artwork, "space": space}
