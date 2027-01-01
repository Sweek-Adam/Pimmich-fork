"""
Écrans de la vie de la maison : mots d'enfants, capsule temporelle, écran du matin, menu de la semaine, qui est à la
maison, dodos avant un événement. Même forme que utils/surprise_scenes.py : (image, photos utilisées) ou None.
"""
import math
from datetime import date, datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw

from utils import home_board
from utils.message_renderer import N_, _font, _gradient, _paste_with_shadow, _textured, _vignette
from utils.surprise_scenes import MONTHS, _center, _long_date

TITLE, HANDWRITING, BOLD, PLAIN = "PermanentMarker-Regular.ttf", "Caveat-Regular.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"
WEEKDAYS = [N_("lundi"), N_("mardi"), N_("mercredi"), N_("jeudi"), N_("vendredi"), N_("samedi"), N_("dimanche")]
ICONS = Path(__file__).resolve().parent.parent / "static" / "weather_icons"


def _config():
    from utils.config_manager import load_config
    return load_config()


def _lines(d, text, font, width):
    """Comme message_renderer._wrap, sans jamais couper avant « ? », « ! », « : » ou « » »."""
    glue = "\x01"
    for sign in "?!:;»":
        text = text.replace(f" {sign}", glue + sign)
    lines = []
    for part in text.replace("« ", "«" + glue).split("\n"):
        line = ""
        for word in part.split():
            longer = f"{line} {word}".strip()
            if line and d.textlength(longer.replace(glue, " "), font=font) > width:
                lines.append(line)
                longer = word
            line = longer
        lines.append(line)
    return [line.replace(glue, " ") for line in lines]


def paragraph(d, text, font_name, size, box, fill, spacing=1.2, anchor="mm"):
    """Texte sur plusieurs lignes, réduit pour tenir dans (x, y, largeur, hauteur), centré en hauteur."""
    x, y, w, h = box
    while True:
        font = _font(font_name, int(size))
        lines = _lines(d, text, font, w)
        if size <= 12 or (len(lines) * size * spacing <= h and max(d.textlength(line, font=font) for line in lines) <= w):
            break
        size *= 0.93
    top = y + h / 2 - (len(lines) - 1) * size * spacing / 2
    for i, line in enumerate(lines):
        d.text((x + w / 2 if anchor == "mm" else x, top + i * size * spacing), line, font=font, fill=fill, anchor=anchor)
    return size


def _soft_panel(canvas, box, fill, radius):
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).rounded_rectangle(box, radius, fill=fill)
    canvas.alpha_composite(layer)
    return ImageDraw.Draw(canvas)


# --- Mots d'enfants ---

def kidwords(media, W, H, rng, t):
    words = home_board.load()["words"]
    if not words:
        return None
    word, unit = rng.choice(words), min(W, H)
    top, bottom = rng.choice([((255, 214, 120), (250, 160, 110)), ((140, 206, 236), (96, 150, 214)), ((178, 222, 158), (96, 176, 140)), ((246, 178, 196), (206, 124, 176))])
    canvas = _textured(_gradient(W, H, top, bottom), rng, 8).convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    for _ in range(46):  # gribouillis : ronds, croix, petites étoiles
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), unit * rng.uniform(0.012, 0.028)
        ink, width = (255, 255, 255, 120), max(3, unit // 260)
        kind = rng.randrange(3)
        if kind == 0:
            d.ellipse([x - r, y - r, x + r, y + r], outline=ink, width=width)
        elif kind == 1:
            d.line([(x - r, y - r), (x + r, y + r)], fill=ink, width=width)
            d.line([(x - r, y + r), (x + r, y - r)], fill=ink, width=width)
        else:
            a = rng.uniform(0, 1)
            d.line([(x + r * math.cos(a + k * 4 * math.pi / 5), y + r * math.sin(a + k * 4 * math.pi / 5)) for k in range(6)], fill=ink, width=width, joint="curve")
    canvas.alpha_composite(layer)
    bw, bh = W * 0.8, H * 0.52
    x, y = (W - bw) / 2, H * 0.17
    d = ImageDraw.Draw(canvas)
    d.polygon([(W * 0.3, y + bh - 4), (W * 0.3 + unit * 0.13, y + bh - 4), (W * 0.27, y + bh + unit * 0.11)], fill=(255, 255, 255, 255))
    d.rounded_rectangle([x, y, x + bw, y + bh], unit * 0.09, fill=(255, 255, 255, 255))
    paragraph(d, f"« {word['text']} »", HANDWRITING, unit * 0.13, (x + bw * 0.07, y + bh * 0.08, bw * 0.86, bh * 0.84), (52, 46, 66), spacing=1.05)
    when = date.fromisoformat(word["date"])
    signed = f"{t(MONTHS[when.month - 1])} {when.year}"
    _center(d, f"{word['who']}, {signed}" if word["who"] else signed, TITLE, unit * 0.055, (W / 2, H * 0.87), (255, 255, 255), W * 0.8)
    return canvas.convert("RGB"), []


# --- Capsule temporelle ---

def capsule(media, W, H, rng, t, today=None):
    today = today or date.today()
    known = home_board.capsules(today)
    fresh = [c for c in known if c["opened"] and (today - date.fromisoformat(c["opens"])).days < home_board.OPEN_DAYS]
    sealed = [c for c in known if not c["opened"]]
    if not fresh and not sealed:
        return None
    unit = min(W, H)
    canvas = _vignette(_textured(_gradient(W, H, (58, 42, 84), (24, 18, 46)), rng, 8), 0.35).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    if fresh:
        c = rng.choice(fresh)
        _center(d, t(N_("La capsule est ouverte !")), TITLE, unit * 0.075, (W / 2, H * 0.085), (255, 214, 120), W * 0.9)
        pw, ph = int(W * (0.66 if W > H else 0.86)), int(H * 0.72)
        sheet = _textured(_gradient(pw, ph, (252, 244, 222), (238, 224, 190)), rng, 10).convert("RGBA")
        s = ImageDraw.Draw(sheet)
        paragraph(s, c["text"], HANDWRITING, unit * 0.085, (pw * 0.08, ph * 0.06, pw * 0.84, ph * 0.74), (60, 44, 36), spacing=1.1)
        written = t(N_("Écrit le {date}")).replace("{date}", _long_date(date.fromisoformat(c["written"]), t))
        _center(s, f"{c['who']} · {written}" if c["who"] else written, PLAIN, unit * 0.026, (pw / 2, ph * 0.91), (130, 104, 80), pw * 0.84)
        _paste_with_shadow(canvas, sheet.rotate(rng.uniform(-1.2, 1.2), resample=Image.BICUBIC, expand=True), (W // 2, int(H * 0.545)))
        return canvas.convert("RGB"), []
    c = sealed[0]
    opens = date.fromisoformat(c["opens"])
    _center(d, t(N_("Capsule temporelle")), TITLE, unit * 0.08, (W / 2, H * 0.1), (255, 255, 255), W * 0.9)
    from slideshow.live import _smooth
    bw, bh = int(unit * 0.5), int(unit * 0.4)

    def chest(p, k):  # petit coffre fermé
        def r(x0, y0, x1, y1):
            return [x0 * bw * k, y0 * bh * k, x1 * bw * k, y1 * bh * k]
        wood, dark, gold = (168, 104, 58, 255), (112, 66, 36, 255), (240, 190, 90, 255)
        p.rounded_rectangle(r(0.02, 0.02, 0.98, 0.7), bh * 0.28 * k, fill=dark)
        p.rectangle(r(0.02, 0.4, 0.98, 0.96), fill=dark)
        p.rounded_rectangle(r(0.04, 0.05, 0.96, 0.6), bh * 0.25 * k, fill=wood)
        p.rectangle(r(0.04, 0.42, 0.96, 0.9), fill=wood)
        p.rectangle(r(0.04, 0.4, 0.96, 0.46), fill=dark)
        for x in (0.14, 0.78):
            p.rectangle(r(x, 0.04, x + 0.08, 0.94), fill=gold)
        p.rounded_rectangle(r(0.42, 0.34, 0.58, 0.64), bh * 0.04 * k, fill=gold)
        p.ellipse(r(0.475, 0.41, 0.525, 0.48), fill=dark)
        p.polygon([(0.485 * bw * k, 0.46 * bh * k), (0.515 * bw * k, 0.46 * bh * k), (0.53 * bw * k, 0.58 * bh * k), (0.47 * bw * k, 0.58 * bh * k)], fill=dark)
    _paste_with_shadow(canvas, _smooth((bw, bh), chest), (W // 2, int(H * 0.42)))
    d = ImageDraw.Draw(canvas)
    days = (opens - today).days
    left = t(N_("Elle s'ouvre demain !")) if days == 1 else t(N_("Elle s'ouvrira dans {n} jours")).replace("{n}", str(days))
    _center(d, left, TITLE, unit * 0.07, (W / 2, H * 0.72), (255, 214, 120), W * 0.9)
    _center(d, _long_date(opens, t), HANDWRITING, unit * 0.06, (W / 2, H * 0.81), (255, 255, 255), W * 0.9)
    if c["who"]:
        _center(d, t(N_("Un mot de {name} attend à l'intérieur")).replace("{name}", c["who"]), PLAIN, unit * 0.032, (W / 2, H * 0.89), (210, 200, 230), W * 0.9)
    return canvas.convert("RGB"), []


# --- Écran du matin ---

def _weather_lines(config, now, t):
    """(icône, température, [lignes]) ou None."""
    from slideshow.weather import get_weather_and_forecast
    data = get_weather_and_forecast(config)
    if not data:
        return None
    current, today = data["current"], data.get("today") or {}
    weather = (current.get("weather") or [{}])[0]
    lines = [str(weather.get("description", "")).capitalize()]
    if today.get("max") is not None:
        lines.append(t(N_("Jusqu'à {n}° aujourd'hui")).replace("{n}", str(today["max"])))
    if today.get("rain"):
        lines.append(t(N_("Pluie prévue : prenez un parapluie")))
    return weather.get("icon"), round(current["main"]["temp"]), [line for line in lines if line]


def morning(media, W, H, rng, t, now=None):
    from utils import family_calendar, occasions
    config, now = _config(), now or datetime.now()
    today, unit, panels = now.date(), min(W, H), []
    weather = _weather_lines(config, now, t)
    events = [e for e in family_calendar.upcoming(config, today, 1) if e["when"].date() == today][:5]
    if events:
        panels.append((t(N_("Aujourd'hui")), [(t(N_("Toute la journée")) if e["all_day"] else e["when"].strftime("%H:%M")) + "  " + e["title"] for e in events]))
    meal = home_board.menu(home_board.monday(today))[today.weekday()]
    if meal:
        panels.append((t(N_("Au menu")), [meal]))
    soon = []
    for o in occasions.upcoming(config, today, 7):
        days, name = (o["date"] - today).days, o["name"]
        what = t(N_("Anniversaire de {name}")) if o["kind"] == "birthday" else t(N_("Anniversaire de mariage de {name}"))
        soon.append((days, what.replace("{name}", name)))
    soon += [(c["days"], c["title"]) for c in family_calendar.countdowns(config, today) if c["days"] <= 14]
    if soon:
        panels.append((t(N_("Bientôt")), [f"{_in_days(days, t)} : {what}" for days, what in sorted(soon)[:3]]))
    if not weather and not panels:
        return None
    canvas = _textured(_gradient(W, H, (255, 190, 120), (120, 176, 226)), rng, 5).convert("RGBA")
    sun = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    for k in range(5, 0, -1):
        r = unit * (0.16 + 0.07 * k)
        ImageDraw.Draw(sun).ellipse([W * 0.86 - r, H * 0.08 - r, W * 0.86 + r, H * 0.08 + r], fill=(255, 244, 200, 26 + 26 * (5 - k)))
    canvas.alpha_composite(sun)
    d = ImageDraw.Draw(canvas)
    _center(d, t(N_("Bonjour !")), TITLE, unit * 0.11, (W * 0.05, H * 0.125), (255, 255, 255), W * 0.6, anchor="lm")
    _center(d, f"{t(WEEKDAYS[today.weekday()])} {_long_date(today, t)}".capitalize(), BOLD, unit * 0.04, (W * 0.05, H * (0.215 if W > H else 0.17)), (70, 50, 60), W * 0.8, anchor="lm")
    ink, top, gap = (48, 52, 74), H * (0.28 if W > H else 0.21), unit * 0.03
    white = (255, 255, 255, 222)
    left, right, bottom = W * 0.05, W * 0.95, H * 0.95
    if weather:
        big = 1 if panels else 1.6
        icon, degrees, lines = weather
        x1, y1 = (W * 0.36, bottom) if W > H and panels else (right, bottom if not panels else top + H * 0.2)
        d = _soft_panel(canvas, [left, top, x1, y1], white, unit * 0.035)
        tall = y1 - top > x1 - left
        size = int(min((x1 - left) * (0.62 if tall else 0.3), (y1 - top) * (0.42 if tall else 0.84)))
        cx = (left + x1) / 2 if tall else left + unit * 0.04 + size / 2
        cy = top + size * 0.62 if tall else (top + y1) / 2
        path = ICONS / f"{icon}.png"
        if path.is_file():
            picture = Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)
            canvas.alpha_composite(picture, (int(cx - size / 2), int(cy - size / 2)))
            d = ImageDraw.Draw(canvas)
        if tall:
            _center(d, f"{degrees}°", BOLD, unit * 0.13 * big, (cx, top + (y1 - top) * 0.54), ink, x1 - left)
            paragraph(d, "\n".join(lines), PLAIN, unit * 0.034 * big, (left + gap, top + (y1 - top) * 0.63, x1 - left - 2 * gap, (y1 - top) * 0.34), ink, 1.4)
        else:
            tx = left + size + unit * 0.09
            _center(d, f"{degrees}°", BOLD, unit * 0.1 * big, (tx, top + (y1 - top) * 0.28), ink, x1 - tx, anchor="lm")
            paragraph(d, "\n".join(lines), PLAIN, unit * 0.034 * big, (tx, top + (y1 - top) * 0.46, x1 - tx - gap, (y1 - top) * 0.48), ink, 1.35, anchor="lm")
        if W > H and panels:
            left = x1 + gap
        else:
            top = y1 + gap
    weights = [1.2 + min(5, len(lines)) for _t, lines in panels]
    space = bottom - top - gap * (len(panels) - 1)
    for (title, lines), weight in zip(panels, weights):
        h = space * weight / sum(weights)
        d = _soft_panel(canvas, [left, top, right, top + h], white, unit * 0.035)
        head = min(unit * 0.045, h * 0.2)
        _center(d, title, TITLE, head, (left + unit * 0.035, top + head * 1.05), (214, 96, 60), (right - left) * 0.8, anchor="lm")
        line = min((h - head * 2) / len(lines), unit * 0.12)
        for i, text in enumerate(lines):
            size = min(unit * 0.042, line * 0.62)
            paragraph(d, text, PLAIN, size, (left + unit * 0.035, top + head * 1.8 + i * line, right - left - unit * 0.07, line * 0.96), ink, 1.15, anchor="lm")
        top += h + gap
    return canvas.convert("RGB"), []


def _in_days(days, t):
    return t(N_("Aujourd'hui")) if days == 0 else t(N_("Demain")) if days == 1 else t(N_("Dans {n} jours")).replace("{n}", str(days))


# --- Menu de la semaine ---

def menu(media, W, H, rng, t, today=None):
    today = today or date.today()
    days = home_board.menu(home_board.monday(today))
    if not any(days[today.weekday():]):
        return None
    unit = min(W, H)
    from utils.message_renderer import _chalkboard
    canvas = _chalkboard(W, H, rng).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    frame = unit * 0.022
    d.rectangle([0, 0, W - 1, H - 1], outline=(150, 104, 62, 255), width=int(frame))
    _center(d, t(N_("Au menu cette semaine")), TITLE, unit * 0.08, (W / 2, H * 0.095), (255, 236, 190), W * 0.86)
    top, line = H * 0.17, H * 0.79 / 7
    name_width = W * (0.2 if W > H else 0.3)
    for i, text in enumerate(days):
        y, current = top + i * line, i == today.weekday()
        if current:
            d.rounded_rectangle([W * 0.04, y + line * 0.06, W * 0.96, y + line * 0.94], line * 0.2, outline=(255, 214, 120, 255), width=max(3, unit // 240))
        ink = (255, 255, 255) if current else (172, 184, 176) if i < today.weekday() else (226, 232, 226)
        _center(d, t(WEEKDAYS[i]).capitalize(), TITLE, min(unit * 0.05, line * 0.5), (W * 0.06, y + line / 2), (255, 214, 120) if current else ink, name_width * 0.92, anchor="lm")
        if text:
            x = W * 0.06 + name_width
            paragraph(d, text, HANDWRITING, min(unit * 0.07, line * 0.62), (x, y + line * 0.08, W * 0.94 - x, line * 0.84), ink, 1.0, anchor="lm")
    return canvas.convert("RGB"), []


# --- Qui est à la maison ? ---

def whoshome(media, W, H, rng, t):
    from utils import family, presence
    from utils.story_scenes import _round
    config = _config()
    if not config.get("presence_enabled"):
        return None
    here = {}  # une personne peut avoir deux téléphones
    for device in presence.status(config.get("presence_devices") or []):
        name = str(device.get("name") or "").strip()[:30]
        if name:
            here[name] = here.get(name, False) or device["present"]
    if not here:
        return None
    unit, n = min(W, H), len(here)
    everyone = all(here.values())
    canvas = _vignette(_textured(_gradient(W, H, (250, 196, 130), (206, 108, 86)), rng, 7), 0.25).convert("RGBA")
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)  # silhouette de maison
    x0, x1 = (W * 0.1, W * 0.9) if W > H else (W * 0.05, W * 0.95)
    d.polygon([(x0 - unit * 0.05, H * 0.38), (W / 2, H * 0.155), (x1 + unit * 0.05, H * 0.38)], fill=(120, 56, 50, 150))
    d.rectangle([x0, H * 0.38, x1, H], fill=(255, 240, 214, 90))
    canvas.alpha_composite(layer)
    d = ImageDraw.Draw(canvas)
    _center(d, t(N_("Tout le monde est là !")) if everyone else t(N_("Qui est à la maison ?")), TITLE, unit * 0.08, (W / 2, H * 0.085), (255, 255, 255), W * 0.9)
    faces = {p["name"].casefold(): p for p in family.people() if p["faces"]}
    columns = min(n, 2 if H > W else 4 if n != 6 else 3)
    rows = math.ceil(n / columns)
    cw, ch = (x1 - x0) / columns, H * 0.56 / rows
    size = int(min(cw * 0.72, ch * 0.64, unit * 0.34))
    for i, (name, present) in enumerate(sorted(here.items(), key=lambda p: not p[1])):
        in_row = columns if i // columns < rows - 1 or n % columns == 0 else n % columns
        x, y = W / 2 + (i % columns - (in_row - 1) / 2) * cw, H * 0.41 + (i // columns + 0.42) * ch
        person = faces.get(name.casefold())
        face = family.face_image(person["faces"][0], size) if person else None
        if face is None:
            color = [(92, 140, 196), (206, 110, 130), (110, 168, 120), (170, 124, 196), (216, 150, 80)][i % 5]
            face = Image.new("RGB", (size, size), color)
            ImageDraw.Draw(face).text((size / 2, size / 2), name[:1].upper(), font=_font(BOLD, int(size * 0.5)), fill=(255, 255, 255), anchor="mm")
        disc = _round(face if present else face.convert("L").convert("RGB"), size, (120, 214, 120) if present else (190, 186, 182))
        if not present:
            disc.putalpha(disc.getchannel("A").point(lambda a: a * 0.6))
        canvas.alpha_composite(disc, (int(x - size / 2), int(y - size / 2)))
        d = ImageDraw.Draw(canvas)
        _center(d, name, TITLE, size * 0.17, (x, y + size * 0.62), (70, 40, 36), cw * 0.94)
        _center(d, t(N_("à la maison")) if present else t(N_("en balade")), HANDWRITING, size * 0.17, (x, y + size * 0.79), (70, 40, 36), cw * 0.9)
    return canvas.convert("RGB"), []


# --- Dodos avant… ---

MAX_SLEEPS = 60


def next_event(config, today):
    """(jours, titre, anniversaire ?) du prochain événement : comptes à rebours et anniversaires de la famille."""
    from utils import family_calendar, occasions
    found = [(c["days"], c["title"], False) for c in family_calendar.countdowns(config, today) if c["title"]]
    found += [((o["date"] - today).days, o["name"], True) for o in occasions.upcoming(config, today, MAX_SLEEPS) if o["kind"] == "birthday"]
    found = sorted(f for f in found if f[0] <= MAX_SLEEPS)
    return found[0] if found else None


def sleeps(media, W, H, rng, t, today=None):
    event = next_event(_config(), today or date.today())
    if event is None:
        return None
    days, title, birthday = event
    title = t(N_("l'anniversaire de {name}")).replace("{name}", title) if birthday else title
    unit = min(W, H)
    canvas = _textured(_gradient(W, H, (28, 34, 92), (72, 60, 132)), rng, 6).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    for _ in range(110):
        x, y, r = rng.uniform(0, W), rng.uniform(0, H), rng.choice([1, 1, 2, 3]) * unit / 1080
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 250, 220, 255))
    if days == 0:
        _center(d, t(N_("C'est aujourd'hui !")), TITLE, unit * 0.15, (W / 2, H * 0.4), (255, 220, 120), W * 0.92)
        paragraph(d, title, HANDWRITING, unit * 0.13, (W * 0.08, H * 0.52, W * 0.84, H * 0.26), (255, 255, 255))
        return canvas.convert("RGB"), []
    label = t(N_("Plus qu'un dodo avant")) if days == 1 else t(N_("Encore {n} dodos avant")).replace("{n}", str(days))
    _center(d, label, TITLE, unit * 0.085, (W / 2, H * 0.11), (255, 220, 120), W * 0.92)
    paragraph(d, title, HANDWRITING, unit * 0.12, (W * 0.06, H * 0.17, W * 0.88, H * 0.19), (255, 255, 255), 1.0)
    top, bottom, left, right = H * 0.4, H * 0.95, W * 0.06, W * 0.94  # une lune par nuit
    columns = max(range(1, days + 1), key=lambda c: min((right - left) / c, (bottom - top) / math.ceil(days / c)))
    rows = math.ceil(days / columns)
    cell = min((right - left) / columns, (bottom - top) / rows, unit * 0.34)
    size = int(cell * 0.78)
    moon = Image.new("RGBA", (size, size), (255, 226, 140, 0))  # croissant doré
    mask = Image.new("L", (size * 3, size * 3), 0)
    ImageDraw.Draw(mask).ellipse([size * 0.15, size * 0.15, size * 2.85, size * 2.85], fill=255)
    ImageDraw.Draw(mask).ellipse([size * 0.95, -size * 0.1, size * 3.3, size * 2.25], fill=0)
    moon.putalpha(mask.resize((size, size), Image.LANCZOS))
    for i in range(days):
        in_row = columns if i // columns < rows - 1 or days % columns == 0 else days % columns
        x = W / 2 + (i % columns - (in_row - 1) / 2) * cell
        y = (top + bottom) / 2 + (i // columns - (rows - 1) / 2) * cell
        canvas.alpha_composite(moon, (int(x - size / 2), int(y - size / 2)))
    return canvas.convert("RGB"), []


SCENES = {"kidwords": kidwords, "capsule": capsule, "morning": morning, "menu": menu, "whoshome": whoshome, "sleeps": sleeps}
