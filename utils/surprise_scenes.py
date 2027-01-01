"""
Écrans « Surprises » composés en arrière-plan (Pillow) : musée, pêle-mêle par couleur, même saison, une du journal,
affiche de film, mosaïque géante. Chaque fonction renvoie (image, photos utilisées), ou None s'il n'y a pas de matière.
"""
import colorsys
import math
from datetime import date

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

from utils import compositions as base, photo_index
from utils.message_renderer import N_, SERIF_ITALIC, TYPEWRITER, _font, _gradient, _paste_with_shadow, _textured, _vignette, _wrap, soft_blur

SERIF, SERIF_BOLD, CONDENSED = "DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf", "DejaVuSansCondensed-Bold.ttf"
MONTHS = [N_("janvier"), N_("février"), N_("mars"), N_("avril"), N_("mai"), N_("juin"), N_("juillet"), N_("août"),
          N_("septembre"), N_("octobre"), N_("novembre"), N_("décembre")]
SEASONS = {"hiver": N_("Hiver"), "printemps": N_("Printemps"), "ete": N_("Été"), "automne": N_("Automne")}


def season_of(day):
    return ("hiver", "printemps", "ete", "automne")[day.month % 12 // 3]


def _dated(media):
    index = photo_index.load()
    found = [(p, photo_index.taken(p, index)) for p in media]
    return [(p, t) for p, t in found if t]


def _taken(path):
    return photo_index.taken(path, photo_index.load())


def _long_date(day, t):
    return f"{day.day} {t(MONTHS[day.month - 1])} {day.year}"


def _center(draw, text, font_name, size, xy, fill, max_width, anchor="mm"):
    """Texte centré, réduit s'il est trop large."""
    font = _font(font_name, int(size))
    while draw.textlength(text, font=font) > max_width and size > 10:
        size *= 0.93
        font = _font(font_name, int(size))
    draw.text(xy, text, font=font, fill=fill, anchor=anchor)
    return font


def _pick(media, rng, tries=8, max_side=1600, accept=lambda image: True):
    for path in rng.sample(media, min(tries, len(media))):
        image = base.load_photo(path, max_side)
        if image is not None and accept(image):
            return path, image
    return None, None


# --- Cadre de musée ---

def museum(media, W, H, rng, t):
    path, photo = _pick(media, rng, max_side=int(max(W, H) * 0.8))
    if photo is None:
        return None
    wall = rng.choice([((92, 38, 42), (58, 22, 28)), ((44, 66, 62), (26, 42, 40)), ((54, 60, 84), (32, 36, 54)), ((196, 188, 172), (160, 150, 134))])
    canvas = _textured(_gradient(W, H, *wall), rng, 9)
    light = Image.new("L", (W, H), 0)  # spot au plafond, dirigé vers le tableau
    ImageDraw.Draw(light).ellipse([W * 0.1, -H * 0.35, W * 0.9, H * 0.98], fill=120)
    canvas = Image.composite(ImageEnhance.Brightness(canvas).enhance(1.75), canvas, soft_blur(light, min(W, H) * 0.13)).convert("RGBA")
    unit = min(W, H)
    portrait = H > W
    photo = base.fit_inside(photo, W * (0.66 if portrait else 0.6), H * (0.5 if portrait else 0.66))
    mat, edge = int(unit * 0.05), int(unit * 0.03)
    w, h = photo.width + 2 * (mat + edge), photo.height + 2 * (mat + edge)
    tone = rng.choice([((198, 158, 84), (112, 78, 30)), ((64, 42, 28), (30, 18, 12)), ((40, 40, 42), (14, 14, 16))])
    frame = Image.new("RGBA", (w, h), tone[1] + (255,))
    draw = ImageDraw.Draw(frame)
    for k in range(edge):  # moulure : clair, sombre, clair
        shade = 0.5 + 0.5 * math.sin(k / edge * math.pi * 2.5)
        draw.rectangle([k, k, w - 1 - k, h - 1 - k], outline=tuple(int(b + (a - b) * shade) for a, b in zip(*tone)) + (255,))
    for k, color in ((edge, (150, 146, 136)), (edge + 2, (246, 243, 235))):  # passe-partout, avec l'ombre du cadre
        draw.rectangle([k, k, w - 1 - k, h - 1 - k], fill=color + (255,))
    bevel = max(2, unit // 260)
    draw.rectangle([edge + mat - bevel, edge + mat - bevel, w - edge - mat + bevel - 1, h - edge - mat + bevel - 1], fill=(206, 200, 186, 255))
    frame.paste(photo, (edge + mat, edge + mat))
    cx, cy = (W // 2, int(H * 0.42)) if portrait else (int(W * 0.44), int(H * 0.48))
    _paste_with_shadow(canvas, frame, (cx, cy))
    # Cartel
    taken = _taken(path)
    title = f"{t(SEASONS[season_of(taken)])} {taken.year}" if taken else t(N_("Sans titre"))
    lines = [(title, SERIF_BOLD_ITALIC_NAME, 0.027, (34, 32, 30)), (t(N_("Photographie")) + (f", {_long_date(taken, t)}" if taken else ""), SERIF, 0.0175, (80, 76, 72)),
             (t(N_("Collection de la famille")), SERIF, 0.0175, (80, 76, 72))]
    card_w, card_h = int(unit * 0.36), int(unit * 0.15)
    card = Image.new("RGBA", (card_w, card_h), (246, 244, 238, 255))
    cd = ImageDraw.Draw(card)
    y = card_h * 0.27
    for text, font, size, fill in lines:
        _center(cd, text, font, unit * size, (card_w * 0.08, y), fill, card_w * 0.86, anchor="lm")
        y += card_h * 0.25
    center = (W // 2, int(cy + h / 2 + card_h * 0.95)) if portrait else (min(int(cx + w / 2 + card_w * 0.68), int(W - card_w * 0.56)), int(cy + h / 2 - card_h * 0.6))
    if not portrait and center[0] - card_w / 2 < cx + w / 2 + 10:  # photo très large : cartel en dessous
        center = (cx, int(min(H - card_h * 0.6, cy + h / 2 + card_h * 0.7)))
    _paste_with_shadow(canvas, card, center)
    return _vignette(canvas.convert("RGB"), 0.35), [path]


SERIF_BOLD_ITALIC_NAME = "DejaVuSerif-BoldItalic.ttf"


# --- Pêle-mêle par couleur ---

def dominant_hue(image):
    """(teinte 0-1, intensité 0-1) de la couleur la plus présente, d'après les pixels colorés."""
    small = np.asarray(image.convert("RGB").resize((32, 32), Image.BILINEAR).convert("HSV"), dtype=np.float32).reshape(-1, 3) / 255
    weights = small[:, 1] * small[:, 2]
    hist, _edges = np.histogram(small[:, 0], bins=12, range=(0, 1), weights=weights)
    best = int(hist.argmax())
    return (best + 0.5) / 12, float(hist[best] / len(small))


def colors(media, W, H, rng, t):
    if len(media) < 30:
        return None
    groups = {}
    for path in rng.sample(media, min(90, len(media))):
        image = base.load_photo(path, 420)
        if image is None:
            continue
        hue, strength = dominant_hue(image)
        groups.setdefault(int(hue * 12), []).append((strength, path, image))
    usable = [(hue, sorted(g, key=lambda x: -x[0])[:12]) for hue, g in groups.items() if len(g) >= 8]
    if not usable:
        return None
    hue, chosen = rng.choice(usable)
    columns, rows = (3, 4) if H > W else (4, 3) if len(chosen) >= 12 else (4, 2)
    if H > W and len(chosen) < 12:
        columns, rows = 2, 4
    chosen = chosen[:columns * rows]
    rng.shuffle(chosen)
    tint = tuple(int(c * 255) for c in colorsys.hsv_to_rgb((hue + 0.5) / 12, 0.55, 0.3))
    canvas = _textured(Image.new("RGB", (W, H), tint), rng, 8)
    gap = max(6, min(W, H) // 90)
    cw, ch = (W - gap * (columns + 1)) / columns, (H - gap * (rows + 1)) / rows
    for i, (_s, _p, image) in enumerate(chosen):
        x, y = gap + (i % columns) * (cw + gap), gap + (i // columns) * (ch + gap)
        canvas.paste(base.cover(image, cw, ch), (int(x), int(y)))
    return canvas, [p for _s, p, _i in chosen]


# --- La même saison, d'année en année ---

def season(media, W, H, rng, t, today=None):
    today = today or date.today()
    by_year = {}
    for path, taken in _dated(media):
        if season_of(taken) == season_of(today):
            year = taken.year - 1 if taken.month in (1, 2) else taken.year  # un hiver commence en décembre
            by_year.setdefault(year, []).append(path)
    if len(by_year) < 2:
        return None
    years = sorted(by_year)
    years = sorted(rng.sample(years, min(4, len(years))))
    items = []
    for year in years:
        path, image = _pick(by_year[year], rng, tries=3, max_side=max(W, H) // 2)
        if image is not None:
            items.append((year, path, image))
    if len(items) < 2:
        return None
    look = {"hiver": ((34, 54, 84), (92, 124, 158)), "printemps": ((96, 138, 84), (178, 202, 132)),
            "ete": ((236, 150, 62), (250, 206, 112)), "automne": ((112, 54, 28), (190, 106, 44))}[season_of(today)]
    canvas = _textured(_gradient(W, H, *look), rng, 9).convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    titles = {"hiver": N_("Nos hivers"), "printemps": N_("Nos printemps"), "ete": N_("Nos étés"), "automne": N_("Nos automnes")}
    _center(draw, t(titles[season_of(today)]), "Caveat-Regular.ttf", H * 0.11, (W / 2, H * 0.09), (255, 255, 255), W * 0.9)
    n, gap = len(items), min(W, H) * 0.025
    for i, (year, _path, image) in enumerate(items):
        if H > W:
            w, h = W - 2 * gap, (H * 0.82 - gap * n) / n
            x, y = gap, H * 0.16 + i * (h + gap)
        else:
            w, h = (W - gap * (n + 1)) / n, H * 0.79
            x, y = gap + i * (w + gap), H * 0.18
        canvas.paste(base.cover(image, w, h), (int(x), int(y)))
        label = f"{year}-{year + 1}" if season_of(today) == "hiver" else str(year)
        font = _font(CONDENSED, int(min(W, H) * 0.045))
        pad = min(W, H) * 0.014
        tw = draw.textlength(label, font=font)
        draw.rectangle([x, y + h - pad * 5, x + tw + pad * 2.4, y + h], fill=look[0])
        draw.text((x + pad * 1.2, y + h - pad * 2.5), label, font=font, fill=(255, 255, 255), anchor="lm")
    return canvas.convert("RGB"), [p for _y, p, _i in items]


# --- La une du journal ---

HEADLINES = [
    (N_("Un moment historique"), N_("Les témoins sont formels : on ne s'était pas autant amusés depuis la veille.")),
    (N_("Bonheur en hausse"), N_("Les experts confirment une tendance durable, surtout autour du goûter.")),
    (N_("Ils l'ont fait !"), N_("Personne ne sait exactement quoi, mais tout le monde a applaudi.")),
    (N_("La photo que tout le monde attendait"), N_("Elle a nécessité douze essais et une négociation avec les plus jeunes.")),
    (N_("Exclusif : la journée parfaite existe"), N_("Notre reporter l'a retrouvée au fond de l'album de famille.")),
    (N_("Record battu"), N_("Jamais autant de bonne humeur n'avait tenu dans une seule image.")),
    (N_("Souriez, c'est dans la boîte"), N_("Un seul participant avait les yeux fermés : une enquête est ouverte.")),
    (N_("Rien à signaler, et c'est tant mieux"), N_("Une journée tout à fait ordinaire, donc inoubliable.")),
]
COLUMNS = [
    N_("Selon nos informations, la scène s'est déroulée dans une ambiance chaleureuse. Plusieurs personnes auraient ri, certaines deux fois."),
    N_("« Je m'en souviens comme si c'était hier », raconte un témoin, qui précise aussitôt ne plus savoir quel jour c'était."),
    N_("Météo : du soleil dans les cœurs toute la semaine, avec un risque de câlins en soirée."),
    N_("Petites annonces : cherche chaussette gauche, perdue entre la machine à laver et le canapé. Récompense en chocolat."),
    N_("Sport : la course vers la dernière part de gâteau s'est jouée à la photo-finish. Le podium reste contesté."),
    N_("Courrier des lecteurs : « Peut-on revoir cette photo ? » Oui, elle repassera bientôt sur votre cadre."),
]


def newspaper(media, W, H, rng, t):
    path, photo = _pick(media, rng, accept=lambda i: i.width >= i.height)
    if photo is None:
        return None
    paper = _textured(_gradient(W, H, (240, 233, 214), (226, 217, 194)), rng, 14)
    draw = ImageDraw.Draw(paper)
    ink, unit, m = (34, 30, 28), min(W, H), int(min(W, H) * 0.045)
    _center(draw, t(N_("La Gazette de la famille")), SERIF_BOLD, H * 0.1, (W / 2, m + H * 0.045), ink, W * 0.84)
    y = m + H * 0.105
    draw.line([m, y, W - m, y], fill=ink, width=max(2, unit // 300))
    taken = _taken(path)
    small = _font(SERIF, int(unit * 0.021))
    draw.text((m, y + unit * 0.02), _long_date(taken, t) if taken else t(N_("Édition spéciale")), font=small, fill=ink, anchor="lm")
    draw.text((W - m, y + unit * 0.02), t(N_("Prix : un bisou")), font=small, fill=ink, anchor="rm")
    y += unit * 0.04
    draw.line([m, y, W - m, y], fill=ink, width=max(1, unit // 500))
    headline, lead = rng.choice(HEADLINES)
    _center(draw, t(headline), SERIF_BOLD, H * 0.085, (W / 2, y + H * 0.065), ink, W - 2.4 * m)
    y += H * 0.13
    wide = W > H
    pw, ph = (W * 0.6, H - y - m * 1.4) if wide else (W - 2 * m, H * 0.4)
    picture = base.cover(photo, pw, ph)
    grey = ImageOps.grayscale(picture)  # impression journal : gris légèrement chaud, un peu de grain
    picture = Image.blend(ImageOps.colorize(grey, (26, 22, 20), (240, 232, 214)), picture, 0.12)
    picture = _textured(picture, rng, 12)
    paper.paste(picture, (m, int(y)))
    draw.rectangle([m, y, m + picture.width, y + picture.height], outline=ink, width=max(1, unit // 500))
    x, top, width = (m + pw + m * 0.8, y, W - m - (m + pw + m * 0.8)) if wide else (m, y + ph + m * 0.6, W - 2 * m)
    lead_font, body_font = _font(SERIF_ITALIC, int(unit * 0.034)), _font(SERIF, int(unit * 0.0245))
    for line in _wrap(draw, t(lead), lead_font, width):
        draw.text((x, top), line, font=lead_font, fill=ink)
        top += unit * 0.045
    top += unit * 0.015
    for paragraph in rng.sample(COLUMNS, len(COLUMNS)):
        lines = _wrap(draw, t(paragraph), body_font, width)
        if top + len(lines) * unit * 0.034 + unit * 0.02 > H - m:
            continue
        draw.line([x, top, x + width, top], fill=(120, 112, 100), width=1)
        top += unit * 0.014
        for line in lines:
            draw.text((x, top), line, font=body_font, fill=ink)
            top += unit * 0.034
        top += unit * 0.018
    return _vignette(paper, 0.18), [path]


# --- L'affiche de film ---

FILMS = [(N_("Le Grand Jour"), N_("Rien ne s'est passé comme prévu. Et c'était mieux.")),
         (N_("Une famille formidable"), N_("Ils reviennent. Et ils ont faim.")),
         (N_("Le Retour du goûter"), N_("Cette fois, il n'y en aura pas pour tout le monde.")),
         (N_("Mission : tout le monde dans le cadre"), N_("Une photo. Douze essais. Aucun plan B.")),
         (N_("Il était une photo"), N_("Certaines histoires tiennent dans un seul clic.")),
         (N_("Les Inséparables"), N_("Seuls, ils étaient bien. Ensemble, ils faisaient du bruit."))]


def movie(media, W, H, rng, t):
    path, photo = _pick(media, rng, tries=12, accept=lambda i: i.height >= i.width)
    if photo is None:
        path, photo = _pick(media, rng)
    if photo is None:
        return None
    ph = int(H * 0.94) if W > H else int(min(H * 0.94, W * 0.94 * 1.45))
    pw = int(ph / 1.45)
    poster = base.cover(photo, pw, ph)
    poster = ImageEnhance.Contrast(ImageEnhance.Color(poster).enhance(0.85)).enhance(1.12)
    shade = Image.new("L", (1, ph))  # bas et haut assombris, pour les textes
    for y in range(ph):
        k = y / ph
        shade.putpixel((0, y), int(255 * max(0, (k - 0.5) / 0.5) ** 0.8 * 0.94 + 90 * max(0, 1 - k / 0.16)))
    poster = Image.composite(Image.new("RGB", (pw, ph), (8, 9, 16)), poster, shade.resize((pw, ph)))
    draw = ImageDraw.Draw(poster)
    title, tagline = rng.choice(FILMS)
    _center(draw, t(tagline), SERIF_ITALIC, ph * 0.023, (pw / 2, ph * 0.045), (236, 232, 222), pw * 0.9)
    words, size = t(title).upper(), ph * 0.08
    lines = _wrap(draw, words, _font(CONDENSED, int(size)), pw * 0.88)
    y = ph * 0.86 - len(lines) * size * 1.02
    for line in lines:
        _center(draw, line, CONDENSED, size, (pw / 2, y + size / 2), (248, 214, 130), pw * 0.9)
        y += size * 1.02
    taken = _taken(path)
    _center(draw, t(N_("Avec toute la famille · Un film fait à la maison")), "DejaVuSansCondensed.ttf", ph * 0.019, (pw / 2, ph * 0.9), (206, 206, 214), pw * 0.9)
    _center(draw, (f"{t(MONTHS[taken.month - 1])} {taken.year}".upper() if taken else t(N_("Bientôt sur votre cadre")).upper()), CONDENSED, ph * 0.026, (pw / 2, ph * 0.945), (255, 255, 255), pw * 0.9)
    canvas = ImageEnhance.Brightness(base.blurred_fill(photo, W, H)).enhance(0.45).convert("RGBA")
    card = Image.new("RGBA", (pw + 8, ph + 8), (18, 18, 20, 255))
    card.paste(poster, (4, 4))
    _paste_with_shadow(canvas, card, (W // 2, H // 2))
    return canvas.convert("RGB"), [path]


# --- La photo de la semaine ---

def week_scores(now=None):
    """{photo (chemin relatif à static/): points} des sept derniers jours : réactions et votes des duels."""
    import time
    from utils import duel, reactions
    since = (now or time.time()) - 7 * 86400
    scores = duel.points(since)
    for event in reactions.recent(reactions.RECENT):
        if event["at"] >= since:
            scores[event["photo"]] = scores.get(event["photo"], 0) + 1
    return scores


def photo_week(media, W, H, rng, t):
    scores = week_scores()
    known = {}
    for path in media:
        parts = str(path).split("static/", 1)
        if len(parts) == 2 and parts[1] in scores:
            known[path] = scores[parts[1]]
    if not known:
        return None
    path = max(known, key=known.get)
    photo = base.load_photo(path, int(max(W, H) * 0.8))
    if photo is None:
        return None
    unit, points = min(W, H), known[path]
    canvas = _vignette(_textured(_gradient(W, H, (66, 30, 84), (24, 12, 44)), rng, 7), 0.5).convert("RGBA")
    rays = Image.new("L", (W, H), 0)  # rayons de fête derrière la photo
    d = ImageDraw.Draw(rays)
    for k in range(18):
        a = k * math.pi / 9
        reach = max(W, H)
        d.polygon([(W / 2, H * 0.52), (W / 2 + math.cos(a) * reach, H * 0.52 + math.sin(a) * reach), (W / 2 + math.cos(a + 0.17) * reach, H * 0.52 + math.sin(a + 0.17) * reach)], fill=46)
    canvas.paste((255, 214, 120, 255), (0, 0), soft_blur(rays, unit * 0.006))
    photo = base.fit_inside(photo, W * 0.8, H * 0.64)
    _paste_with_shadow(canvas, base.framed(photo, max(8, unit // 60), (244, 204, 104)), (W // 2, int(H * 0.52)))
    d = ImageDraw.Draw(canvas)
    _center(d, t(N_("La photo de la semaine")), "PermanentMarker-Regular.ttf", unit * 0.085, (W / 2, H * 0.095), (255, 226, 150), W * 0.9)
    text = t(N_("Votre préférée, avec 1 voix")) if points == 1 else t(N_("Votre préférée, avec {n} voix")).replace("{n}", str(points))
    _center(d, text, "DejaVuSans-Bold.ttf", unit * 0.036, (W / 2, H * 0.935), (255, 255, 255), W * 0.9)
    return canvas.convert("RGB"), [path]


# --- Question du soir, défi photo de la semaine ---

def _phone_invite(canvas, W, H, t, text):
    """QR code et invitation en bas de l'écran."""
    from slideshow.live import guest_qr
    unit = min(W, H)
    qr = guest_qr(int(unit * 0.15))
    d = ImageDraw.Draw(canvas)
    x = W / 2 if qr is None else W / 2 - unit * 0.1
    font = _center(d, t(text), "DejaVuSans-Bold.ttf", unit * 0.032, (x, H - unit * 0.115), (255, 255, 255), W * 0.66)
    if qr is not None:
        canvas.paste(qr.convert("RGB"), (int(x + d.textlength(t(text), font=font) / 2 + unit * 0.03), int(H - unit * 0.19)))


def question(media, W, H, rng, t):
    from utils import evening
    unit, given = min(W, H), evening.answers()
    canvas = _textured(_gradient(W, H, (38, 32, 84), (16, 14, 40)), rng, 6).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    for _ in range(70):  # nuit étoilée
        x, y, r = rng.uniform(0, W), rng.uniform(0, H * 0.6), rng.choice([1, 1, 2]) * unit / 1080
        d.ellipse([x - r, y - r, x + r, y + r], fill=(220, 224, 255, 150))
    _center(d, t(N_("La question du soir")), "DejaVuSans-Bold.ttf", unit * 0.034, (W / 2, H * 0.08), (255, 210, 120), W * 0.9)
    size = unit * (0.085 if not given else 0.066)
    font = _font("Caveat-Regular.ttf", int(size * 1.15))
    lines = _wrap(d, t(evening.question()), font, W * 0.84)
    y = H * (0.17 if given else 0.42 - 0.05 * len(lines))
    for line in lines:
        d.text((W / 2, y), line, font=font, fill=(255, 255, 255), anchor="mm")
        y += size * 1.2
    shown = given[-(6 if W > H else 7):]
    columns = 1 if H > W or len(shown) < 3 else 2
    rows = math.ceil(len(shown) / columns)
    top, bottom = y + unit * 0.02, H - unit * 0.24
    for i, item in enumerate(shown):
        cw = W * (0.84 if columns == 1 else 0.43)
        cx = W / 2 if columns == 1 else W * (0.27 if i % 2 == 0 else 0.73)
        cy = top + (bottom - top) * (i // columns + 0.5) / rows
        ch = min(unit * 0.16, (bottom - top) / rows * 0.88)
        color = [(255, 236, 170), (196, 232, 255), (212, 246, 206), (255, 212, 222), (230, 218, 255)][i % 5]
        d.rounded_rectangle([cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2], ch * 0.3, fill=color + (255,))
        text_font = _font("DejaVuSans.ttf", int(ch * 0.25))
        parts = _wrap(d, item["text"], text_font, cw * 0.9)[:2]
        if item["name"]:
            _center(d, item["name"], "DejaVuSans-Bold.ttf", ch * 0.2, (cx - cw * 0.45, cy - ch * 0.3), (96, 70, 40), cw * 0.9, anchor="lm")
        for k, part in enumerate(parts):
            d.text((cx - cw * 0.45, cy + ch * (0.02 + 0.28 * k if len(parts) > 1 else 0.14)), part, font=text_font, fill=(40, 36, 50), anchor="lm")
    _phone_invite(canvas, W, H, t, N_("Répondez avec votre téléphone"))
    return canvas.convert("RGB"), []


def challenge(media, W, H, rng, t):
    from utils import evening
    unit = min(W, H)
    entries = [(p, n, i) for p, n, i in ((p, n, base.load_photo(p, max(W, H) // 2)) for p, n in evening.entries()[:6]) if i is not None]
    canvas = _vignette(_textured(_gradient(W, H, (20, 120, 118), (10, 58, 76)), rng, 7), 0.35).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    _center(d, t(N_("Le défi photo de la semaine")), "DejaVuSans-Bold.ttf", unit * 0.036, (W / 2, H * 0.075), (255, 222, 130), W * 0.9)
    _center(d, t(evening.challenge()), "PermanentMarker-Regular.ttf", unit * (0.07 if entries else 0.12), (W / 2, H * (0.155 if entries else 0.42)), (255, 255, 255), W * 0.9)
    if entries:
        columns = min(len(entries), 2 if H > W else 3)
        rows = math.ceil(len(entries) / columns)
        top, bottom = H * 0.215, H - unit * 0.22
        cw, ch = W * 0.92 / columns, (bottom - top) / rows
        for i, (_path, name, image) in enumerate(entries):
            in_row = columns if i // columns < rows - 1 or len(entries) % columns == 0 else len(entries) % columns
            cx, cy = W / 2 + (i % columns - (in_row - 1) / 2) * cw, top + (i // columns + 0.5) * ch
            photo = base.framed(base.fit_inside(image, cw * 0.84, ch * (0.78 if name else 0.88)), max(5, unit // 110))
            _paste_with_shadow(canvas, photo, (int(cx), int(cy - (ch * 0.04 if name else 0))))
            if name:
                _center(ImageDraw.Draw(canvas), name, "Caveat-Regular.ttf", unit * 0.042, (cx, cy + photo.height / 2 + unit * 0.012), (255, 255, 255), cw * 0.8)
    else:
        _center(d, t(N_("Personne n'a encore osé : qui commence ?")), "DejaVuSans.ttf", unit * 0.036, (W / 2, H * 0.57), (220, 244, 240), W * 0.86)
    _phone_invite(canvas, W, H, t, N_("Envoyez votre photo"))
    return canvas.convert("RGB"), [p for p, _n, _i in entries]


# --- Mosaïque géante ---

def mosaic(media, W, H, rng, t):
    if len(media) < 60:
        return None
    path, target = _pick(media, rng, max_side=1200)
    if target is None:
        return None
    side = max(20, max(W, H) // 56)
    columns, rows = math.ceil(W / side), math.ceil(H / side)
    tiles, means = [], []
    for other in rng.sample(media, min(220, len(media))):
        image = base.load_photo(other, side * 3)
        if image is None:
            continue
        tile = base.cover(image, side, side)
        tiles.append(tile)
        means.append(np.asarray(tile, dtype=np.float32).mean(axis=(0, 1)))
    if len(tiles) < 40:
        return None
    means = np.array(means)
    goal = base.cell_photo(target, W, H)
    wanted = np.asarray(goal.resize((columns, rows), Image.BOX), dtype=np.float32)
    canvas = Image.new("RGB", (columns * side, rows * side))
    used = np.zeros(len(tiles), dtype=np.float32)
    noise, previous, above = np.random.default_rng(rng.randrange(1 << 30)), -1, [-1] * columns
    for y in range(rows):
        for x in range(columns):
            score = ((means - wanted[y, x]) ** 2).sum(axis=1) ** 0.5 + used * 1.5 + noise.uniform(0, 14, len(tiles))  # pas toujours les mêmes vignettes
            for near in (previous, above[x]):
                if near >= 0:
                    score[near] += 60
            best = int(score.argmin())
            used[best] += 1
            previous = above[x] = best
            shift = np.clip((wanted[y, x] - means[best]) * 0.45, -70, 70)  # un peu de la couleur voulue
            tile = np.clip(np.asarray(tiles[best], dtype=np.float32) + shift, 0, 255).astype(np.uint8)
            canvas.paste(Image.fromarray(tile), (x * side, y * side))
    return Image.blend(canvas.crop((0, 0, W, H)), goal, 0.3), [path]


SCENES = {"museum": museum, "colors": colors, "season": season, "newspaper": newspaper, "movie": movie, "mosaic": mosaic, "photo_week": photo_week,
          "question": question, "challenge": challenge}


def scenes():
    from utils import daily_scenes, home_scenes, story_scenes  # importent ce module : pas en tête de fichier
    return {**SCENES, **story_scenes.SCENES, **home_scenes.SCENES, **daily_scenes.SCENES}


def render(name, media, width, height, rng, translate=lambda text: text):
    return scenes()[name](media, width, height, rng, translate) if media else None
