"""
Écrans qui racontent la famille à partir des photos : frise des années, « il était une fois » (une journée), et avec les
prénoms (utils/family.py) grandir, premières fois, arbre de famille. Même forme que utils/surprise_scenes.py : chaque
fonction renvoie (image, photos utilisées), ou None s'il n'y a pas de matière.
"""
import math
from pathlib import Path

from PIL import Image, ImageDraw

from utils import compositions as base, photo_index
from utils.message_renderer import N_, _font, _gradient, _paste_with_shadow, _textured, _vignette
from utils.surprise_scenes import _center, _dated, _long_date

TITLE, HANDWRITING, BOLD, PLAIN = "PermanentMarker-Regular.ttf", "Caveat-Regular.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans.ttf"


def spread(items, count):
    """`count` éléments répartis du premier au dernier."""
    if len(items) <= count:
        return list(items)
    return [items[round(i * (len(items) - 1) / (count - 1))] for i in range(count)]


# --- La frise des années ---

def timeline(media, W, H, rng, t):
    years = {}
    for path, taken in _dated(media):
        years.setdefault(taken.year, []).append(path)
    if len(years) < 3:
        return None
    tall, unit = H > W, min(W, H)
    found = []
    for year in spread(sorted(years), 6 if tall else 8):
        for path in rng.sample(years[year], min(3, len(years[year]))):
            image = base.load_photo(path, max(W, H) // 2)
            if image is not None:
                found.append((year, path, image))
                break
    if len(found) < 3:
        return None
    canvas = _vignette(_textured(_gradient(W, H, (34, 52, 74), (18, 26, 42)), rng, 7), 0.35).convert("RGBA")
    d, n = ImageDraw.Draw(canvas), len(found)
    _center(d, t(N_("Nos années")), TITLE, unit * 0.075, (W / 2, H * (0.045 if tall else 0.07)), (255, 226, 160), W * 0.8)
    gold, r = (240, 190, 90, 255), unit * 0.014
    for i, (year, _path, image) in enumerate(found):
        if tall:
            x, y = W / 2, H * 0.1 + (i + 0.5) * H * 0.88 / n
            size, side = (W * 0.4, H * 0.88 / n * 0.92), -1 if i % 2 else 1
            center, label = (x + side * W * 0.25, y), (x - side * W * 0.13, y)
        else:
            x, y = W * 0.03 + (i + 0.5) * W * 0.94 / n, H * 0.55
            size, side = (W * 0.94 / n * 1.5, H * 0.3), -1 if i % 2 else 1
            center, label = (min(W - size[0] * 0.5, max(size[0] * 0.5, x)), y + side * H * 0.235), (x, y - side * H * 0.055)
        if i == 0:
            d.line([(x, H * 0.1), (x, H * 0.985)] if tall else [(0, y), (W, y)], fill=gold, width=max(3, unit // 240))
        photo = base.framed(base.fit_inside(image, *size), max(5, unit // 120))
        near = (center[0] - side * photo.width / 2, y) if tall else (x, center[1] - side * photo.height / 2)
        d.line([(x, y), near], fill=gold, width=max(2, unit // 400))
        _paste_with_shadow(canvas, photo, (int(center[0]), int(center[1])))
        d = ImageDraw.Draw(canvas)
        d.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, 255), outline=gold, width=max(2, unit // 300))
        d.text(label, str(year), font=_font(BOLD, int(unit * 0.038)), fill=(255, 255, 255), anchor="mm")
    return canvas.convert("RGB"), [p for _y, p, _i in found]


# --- Il était une fois (une journée) ---

STEPS = [N_("Ce jour-là, tout a commencé comme ça…"), N_("Un peu plus tard…"), N_("Et soudain…"), N_("Personne ne voulait rentrer."), N_("La journée filait doucement."),
         N_("Et ils s'en souvinrent longtemps.")]


def story(media, W, H, rng, t):
    days = {}
    for path, taken in _dated(media):
        if (taken.hour, taken.minute, taken.second) != (0, 0, 0):  # date sans heure : l'ordre de la journée est inconnu
            days.setdefault(taken.date(), []).append((taken, path))
    full = {}
    for day, photos in days.items():
        kept = []
        for taken, path in sorted(photos):  # une seule photo par rafale
            if not kept or (taken - kept[-1][0]).total_seconds() > 60:
                kept.append((taken, path))
        if len(kept) >= 4:
            full[day] = kept
    if not full:
        return None
    day = rng.choice(sorted(full))
    kept = full[day]
    items = [(taken, path, base.load_photo(path, max(W, H) // 2)) for taken, path in spread(kept, 6)]
    items = [i for i in items if i[2] is not None]
    if len(items) < 4:
        return None
    unit, tall = min(W, H), H > W
    canvas = _textured(_gradient(W, H, (250, 240, 214), (238, 222, 184)), rng, 10)
    d = ImageDraw.Draw(canvas)
    ink = (54, 40, 30)
    _center(d, t(N_("Il était une fois…")), HANDWRITING, unit * 0.11, (W / 2, H * 0.065), ink, W * 0.6)
    _center(d, _long_date(day, t), PLAIN, unit * 0.026, (W / 2, H * (0.108 if tall else 0.135)), (130, 104, 80), W * 0.6)
    columns = 2 if tall else (len(items) + 1) // 2
    rows = math.ceil(len(items) / columns)
    top, gap = H * (0.13 if tall else 0.165), unit * 0.022
    ch = (H - top - gap) / rows
    captions = STEPS[:len(items) - 1] + STEPS[-1:]
    for i, ((taken, _path, image), text) in enumerate(zip(items, captions)):
        in_row = columns if (i // columns < rows - 1 or len(items) % columns == 0) else len(items) % columns
        cw = (W - gap) / in_row
        x, y = gap + (i % columns) * cw, top + (i // columns) * ch
        w, h, band = cw - gap, ch - gap, unit * 0.055
        canvas.paste(base.cover(image, w, h - band), (int(x), int(y)))
        d.rectangle([x, y, x + w, y + h], outline=ink, width=max(3, unit // 270))
        d.rectangle([x, y + h - band, x + w, y + h], fill=(255, 252, 240), outline=ink, width=max(3, unit // 270))
        _center(d, t(text), HANDWRITING, unit * 0.043, (x + w / 2, y + h - band / 2), ink, w * 0.94)
        label, font = f"{taken.hour:02d}:{taken.minute:02d}", _font(BOLD, int(unit * 0.022))
        d.rectangle([x, y, x + d.textlength(label, font=font) + unit * 0.022, y + unit * 0.038], fill=ink)
        d.text((x + unit * 0.011, y + unit * 0.019), label, font=font, fill=(255, 252, 240), anchor="lm")
    return canvas, [p for _t, p, _i in items]


# --- Avec les prénoms ---

def moments(person, media=None):
    """Photos datées d'une personne, de la plus ancienne à la plus récente : [(date, chemin, visage, cadre)]."""
    from utils import family
    faces, index, allowed = family.all_faces(), photo_index.load(), {str(p) for p in media} if media is not None else None
    found = []
    for face in person["faces"]:
        path = str(photo_index.PREPARED_DIR / faces[face]["key"])
        taken = photo_index.taken(path, index)
        if taken and (allowed is None or path in allowed):
            found.append((taken, path, face, faces[face]["box"]))
    return sorted(found)


def _round(image, size, ring=(255, 255, 255)):
    from slideshow.live import _smooth
    border = max(3, size // 26)
    big = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    disc = _smooth((size, size), lambda d, s: d.ellipse([s, s, (size - 1) * s, (size - 1) * s], fill=ring + (255,)))
    big.alpha_composite(disc)
    inner = size - 2 * border
    photo = image.convert("RGB").resize((inner, inner), Image.LANCZOS).convert("RGBA")
    photo.putalpha(_smooth((inner, inner), lambda d, s: d.ellipse([s, s, (inner - 1) * s, (inner - 1) * s], fill=(255, 255, 255, 255))).getchannel("A"))
    big.alpha_composite(photo, (border, border))
    return big


def age_label(person, taken, t):
    """« 3 ans », « 8 mois », ou l'année sans date de naissance."""
    from utils import family
    years = family.age_at(person, taken)
    if years is None:
        return str(taken.year)
    if years >= 2:
        return t(N_("{n} ans")).replace("{n}", str(years))
    from datetime import date
    birth = date.fromisoformat(person["birth"])
    months = (taken.year - birth.year) * 12 + taken.month - birth.month - (taken.day < birth.day)
    return t(N_("{n} mois")).replace("{n}", str(max(0, months)))


def growing(media, W, H, rng, t):
    """La même personne au fil des années."""
    from utils import family
    people = family.people()
    rng.shuffle(people)
    for person in people:
        found = []
        for moment in moments(person, media):
            if not found or (moment[0] - found[-1][0]).days > 90:
                found.append(moment)
        if len(found) >= 3 and (found[-1][0] - found[0][0]).days > 365:
            break
    else:
        return None
    unit, tall = min(W, H), H > W
    faces = [(taken, path, family.face_image(face, int(unit * 0.5))) for taken, path, face, _box in spread(found, 5 if tall else 6)]
    faces = [f for f in faces if f[2] is not None]
    if len(faces) < 3:
        return None
    canvas = _vignette(_textured(_gradient(W, H, (92, 150, 128), (38, 84, 86)), rng, 7), 0.3).convert("RGBA")
    d, n = ImageDraw.Draw(canvas), len(faces)
    _center(d, t(N_("{name} grandit")).replace("{name}", person["name"]), TITLE, unit * 0.085, (W / 2, H * 0.085), (255, 255, 255), W * 0.9)
    points, sizes = [], []
    for i in range(n):  # de plus en plus grand, le long d'un chemin qui monte
        k = i / (n - 1)
        if tall:
            points.append((W * (0.3 if i % 2 else 0.68), H * (0.24 + 0.63 * k)))
            sizes.append(int(min(H * 0.63 / (n - 1) * 1.05, W * (0.26 + 0.16 * k))))
        else:
            points.append((W * (0.1 + 0.76 * k), H * (0.72 - 0.16 * k)))
            sizes.append(int(min(W * 0.76 / (n - 1) * 0.96, H * (0.2 + 0.22 * k))))
    d.line(points, fill=(255, 255, 255, 120), width=max(3, unit // 200), joint="curve")
    for (taken, _path, image), (x, y), size in zip(faces, points, sizes):
        disc = _round(image, size)
        canvas.alpha_composite(disc, (int(x - size / 2), int(y - size / 2)))
        _center(ImageDraw.Draw(canvas), age_label(person, taken, t), HANDWRITING, unit * 0.058, (x, y + size / 2 + unit * 0.03), (255, 244, 200), size * 1.2)
    return canvas.convert("RGB"), [p for _t, p, _i in faces]


def firsts(media, W, H, rng, t):
    """Première photo d'une personne, ou de deux personnes ensemble."""
    from utils import family
    seen = {p["id"]: moments(p, media) for p in family.people()}
    names = {p["id"]: p["name"] for p in family.people()}
    options = [(found[0], t(N_("La toute première photo de {name}")).replace("{name}", names[p])) for p, found in seen.items() if len(found) >= 3]
    ids = sorted(seen)
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            both = {m[1] for m in seen[b]}
            shared = [m for m in seen[a] if m[1] in both]
            if len(shared) >= 2:
                options.append((shared[0], t(N_("{a} et {b}, leur première photo ensemble")).replace("{a}", names[a]).replace("{b}", names[b])))
    rng.shuffle(options)
    for (taken, path, _face, _box), title in options:
        image = base.load_photo(path, int(max(W, H) * 0.8))
        if image is None:
            continue
        unit = min(W, H)
        canvas = _vignette(_textured(_gradient(W, H, (222, 154, 128), (150, 82, 92)), rng, 8), 0.35).convert("RGBA")
        photo = base.framed(base.fit_inside(image, W * 0.8, H * 0.63), max(10, unit // 45), bottom=max(24, unit // 14))
        _paste_with_shadow(canvas, photo.rotate(rng.uniform(-2, 2), resample=Image.BICUBIC, expand=True) if photo.mode == "RGBA" else photo, (W // 2, int(H * 0.525)))
        d = ImageDraw.Draw(canvas)
        _center(d, title, TITLE, unit * 0.066, (W / 2, H * 0.085), (255, 250, 236), W * 0.92)
        _center(d, _long_date(taken, t), HANDWRITING, unit * 0.06, (W / 2, H * 0.945), (255, 244, 214), W * 0.8)
        return canvas.convert("RGB"), [path]
    return None


def generations(people):
    """Lignes de l'arbre : [[foyer]], un foyer étant une liste d'une ou deux personnes ; None sans lien de parenté."""
    known = {p["id"]: p for p in people}
    parents = {p["id"]: [q for q in p.get("parents") or [] if q in known] for p in people}
    partner = {p["id"]: p.get("partner") if p.get("partner") in known else None for p in people}
    if not any(parents.values()):
        return None
    for child in people:  # deux parents d'un même enfant : un foyer
        if len(parents[child["id"]]) == 2:
            a, b = parents[child["id"]]
            partner[a], partner[b] = partner[a] or b, partner[b] or a
    level = {p: 0 for p in known}
    for _ in range(len(known) + 1):  # les liens contradictoires (boucles) n'empêchent pas de finir
        for p in known:
            wanted = max([level[q] + 1 for q in parents[p]] + [level[partner[p]] if partner[p] else 0, level[p]])
            level[p] = min(wanted, 6)
    linked = {q for p in known for q in parents[p]} | {p for p in known if parents[p] or partner[p]}
    rows, done = [], set()
    for depth in sorted(set(level.values())):
        row = []
        for p in known:
            if level[p] == depth and p in linked and p not in done:
                home = [p] + ([partner[p]] if partner[p] and partner[p] not in done and level[partner[p]] == depth else [])
                done.update(home)
                row.append(home)
        if row:
            rows.append(row)
    for above, row in zip(rows, rows[1:]):  # les enfants sous leurs parents
        place = {p: i for i, home in enumerate(above) for p in home}
        row.sort(key=lambda home: min([place[q] for p in home for q in parents[p] if q in place] or [len(above)]))
    return rows


def tree(media, W, H, rng, t):
    from utils import family
    people = family.people()
    rows, known = generations(people), {p["id"]: p for p in people}
    if not rows:
        return None
    unit = min(W, H)
    canvas = _vignette(_textured(_gradient(W, H, (226, 236, 206), (166, 194, 150)), rng, 8), 0.25).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    _center(d, t(N_("Notre famille")), TITLE, unit * 0.085, (W / 2, H * 0.075), (64, 84, 48), W * 0.9)
    top, height = H * 0.15, H * 0.83 / len(rows)
    places, brown = {}, (112, 84, 54, 255)
    widest = max(sum(len(home) for home in row) + 0.6 * len(row) for row in rows)
    size = int(min(height * 0.62, W * 0.94 / widest * 0.98, unit * 0.26))
    for k, row in enumerate(rows):
        total = sum(len(home) + 0.6 for home in row)
        x = W / 2 - total / 2 * size
        for home in row:
            x += 0.3 * size
            for p in home:
                places[p] = (x + size / 2, top + (k + 0.42) * height)
                x += size
            x += 0.3 * size
    for row in rows:
        for home in row:
            for p in home:
                above = [places[q] for q in known[p].get("parents") or [] if q in places]
                if above:
                    px, py = sum(a[0] for a in above) / len(above), above[0][1]
                    x, y = places[p]
                    middle = (py + y) / 2 + size * 0.08
                    d.line([(px, py), (px, middle), (x, middle), (x, y)], fill=brown, width=max(4, unit // 180), joint="curve")
            if len(home) == 2:
                d.line([places[home[0]], places[home[1]]], fill=brown, width=max(4, unit // 180))
    for p, (x, y) in places.items():
        person = known[p]
        face = family.face_image(person["faces"][0], size) if person["faces"] else None
        if face is None:
            face = Image.new("RGB", (size, size), (196, 184, 160))
            ImageDraw.Draw(face).text((size / 2, size / 2), person["name"][:1].upper(), font=_font(BOLD, int(size * 0.5)), fill=(255, 255, 255), anchor="mm")
        disc = _round(face, int(size * 0.86))
        canvas.alpha_composite(disc, (int(x - disc.width / 2), int(y - disc.width / 2)))
        d = ImageDraw.Draw(canvas)
        _center(d, person["name"], HANDWRITING, size * 0.26, (x, y + size * 0.55), (54, 44, 30), size * 1.1)
    return canvas.convert("RGB"), []


SCENES = {"timeline": timeline, "story": story, "growing": growing, "firsts": firsts, "tree": tree}


def bursts(media, smallest=3, gap=3):
    """Rafales : suites de photos prises à moins de `gap` secondes d'écart."""
    found, current = [], []
    for taken, path in sorted((taken, path) for path, taken in _dated(media)):
        if current and (Path(path).parent != Path(current[-1][1]).parent or not 0 <= (taken - current[-1][0]).total_seconds() <= gap):
            found.append(current)
            current = []
        current.append((taken, path))
    return [[p for _t, p in run] for run in found + [current] if len(run) >= smallest and len({t for t, _p in run}) > 1]


def then_now_pairs(media, t):
    """Couples (avant, maintenant) : [((chemin, visage ou None, étiquette), (…), titre)]."""
    from utils import family
    pairs = []
    for person in family.people():
        found = moments(person, media)
        if len(found) >= 2 and (found[-1][0] - found[0][0]).days > 365:
            pairs.append(tuple((m[1], m[3], age_label(person, m[0], t)) for m in (found[0], found[-1])) + (person["name"],))
    if pairs:
        return pairs
    by_day = {}  # sans prénoms : le même jour de l'année, le plus loin possible
    for path, taken in _dated(media):
        by_day.setdefault((taken.month, taken.day), []).append((taken, path))
    for found in by_day.values():
        found.sort()
        years = found[-1][0].year - found[0][0].year
        if years:
            title = t(N_("Un an plus tard, jour pour jour")) if years == 1 else t(N_("{n} ans plus tard, jour pour jour")).replace("{n}", str(years))
            pairs.append(((found[0][1], None, str(found[0][0].year)), (found[-1][1], None, str(found[-1][0].year)), title))
    return pairs
