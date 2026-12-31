"""Écran du cadre pour les jeux sans photos : dessine la description donnée par free_games.screen()."""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from utils import free_games
from utils import game_screen as base

EMOJI_FONT = Path("/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf")  # paquet fonts-noto-color-emoji
PALETTE = ["#1d2130", "#e53935", "#1e6fe0", "#2e9e4f", "#f5c518", "#8e44ad", "#8d5a2b", "#ffffff"]  # mêmes couleurs que le téléphone
BUBBLES = [(229, 57, 53), (30, 111, 224), (46, 158, 79), (245, 197, 24), (142, 68, 173), (245, 124, 0), (0, 172, 193), (216, 27, 96)]


def render_drawing(strokes, width, height):
    """Dessin sur fond blanc ; les coordonnées vont de 0 à 1000 dans les deux sens (dessin en 4:3)."""
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    for stroke in strokes:
        points = [(x * width / 1000, y * height / 1000) for x, y in zip(stroke["p"][::2], stroke["p"][1::2])]
        size, color = max(2, stroke["w"] * width / 1000), PALETTE[stroke["c"]]
        if len(points) > 1:
            draw.line(points, fill=color, width=round(size), joint="curve")
        for x, y in (points[0], points[-1]):
            draw.ellipse([x - size / 2, y - size / 2, x + size / 2, y + size / 2], fill=color)
    return image


@lru_cache(maxsize=16)
def emoji_image(text, height):
    """Suite d'émojis en couleur, ou None si la police n'est pas installée."""
    try:
        font = ImageFont.truetype(str(EMOJI_FONT), 109)  # seule taille de cette police
        probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
        image = Image.new("RGBA", (max(1, int(probe.textlength(text, font=font))), 136), (0, 0, 0, 0))
        ImageDraw.Draw(image).text((0, 4), text, font=font, embedded_color=True)
        return image.resize((max(1, image.width * height // image.height), height), Image.LANCZOS)
    except (OSError, ValueError):
        return None


def _fit_block(draw, text, font_name, size, width, height, spacing=1.2, smallest=0.4):
    """Police et lignes les plus grandes qui tiennent dans la zone."""
    start = size
    while True:
        font = base._font(font_name, int(size))
        lines = base._wrap(draw, text, font, width)
        fits = len(lines) * size * spacing <= height and all(draw.textlength(line, font=font) <= width for line in lines)
        if fits or size <= start * smallest or size <= 12:
            return font, lines, size * spacing
        size *= 0.92


def _balloons(draw, count, W, y, radius):
    gap = radius * 2.6
    x = (W - gap * (free_games.BALLOONS - 1)) / 2
    for i in range(free_games.BALLOONS):
        cx = x + i * gap
        if i < count:
            draw.line([cx, y + radius, cx, y + radius * 2.4], fill=(220, 220, 235), width=2)
            draw.ellipse([cx - radius, y - radius * 1.15, cx + radius, y + radius * 1.15], fill=BUBBLES[i])
        else:
            draw.ellipse([cx - 4, y - 4, cx + 4, y + 4], fill=(120, 110, 150))


def _cards(canvas, items, top, bottom):
    """Réponses proposées, numérotées par une lettre, sur une ou deux colonnes."""
    W, _H = canvas.size
    cols = 1 if len(items) == 1 else 2
    rows = (len(items) + cols - 1) // cols
    gap = int(W * 0.015)
    cell_w, cell_h = (W * 0.92 - gap * (cols - 1)) / cols, min((bottom - top - gap * (rows - 1)) / rows, W * 0.12)
    draw = ImageDraw.Draw(canvas)
    for i, item in enumerate(items):
        row, col = divmod(i, cols)
        x, y = W * 0.04 + col * (cell_w + gap), top + row * (cell_h + gap)
        draw.rounded_rectangle([x, y, x + cell_w, y + cell_h], radius=int(cell_h * 0.2), fill=(92, 60, 150))
        font, lines, step = _fit_block(draw, item, base.BOLD, cell_h * 0.38, cell_w * 0.92, cell_h * 0.9)
        for k, line in enumerate(lines):
            draw.text((x + (cell_w - draw.textlength(line, font=font)) / 2, y + (cell_h - len(lines) * step) / 2 + k * step), line, font=font, fill=base.WHITE)


def _text(canvas, text, top, height, size, font_name=base.TITLE, fill=base.GOLD):
    """Texte centré dans une bande ; retourne le bas du texte."""
    W, _H = canvas.size
    draw = ImageDraw.Draw(canvas)
    font, lines, step = _fit_block(draw, text, font_name, size, W * 0.9, height)
    y = top + max(0, (height - len(lines) * step) / 2)
    for line in lines:
        base._center(draw, line, y, font, fill, shadow=isinstance(fill, tuple))
        y += step
    return y


def frame(state, number, phase, left, W, H, translate):
    duration = dict(free_games.steps(state, number)).get(phase) or 1
    view = free_games.screen(state, number, phase, 1 - max(0.0, left) / duration, translate)
    canvas = base._gradient(W, H, (14, 18, 52), (3, 4, 14)).convert("RGB") if view.get("night") else base._backdrop(W, H)
    total = len(state["questions"])
    count = "" if state["mode"] in ("telephone", "loup") else f"{number + 1}/{total} · "
    base._header(canvas, count + view["title"], None if phase in ("reveal", "show") else left)
    draw = ImageDraw.Draw(canvas)
    top, bottom = H * 0.16, H * 0.88
    if view.get("points"):  # réponse en haut, classement en bas
        if view.get("big"):
            top = _text(canvas, view["big"], top, H * 0.16, H * 0.12) + H * 0.01
        if view["lines"]:
            each = min(H * 0.06, (H * 0.5 - top) / len(view["lines"]))
            for line in view["lines"]:
                base._center(draw, line, top, base._fit_font(draw, line, base.BOLD, int(each * 0.72), W * 0.94), base.WHITE, shadow=False)
                top += each
        ranking = [(n, s) for n, s, _p in base.game.scores(state, number)]
        gained = {state["players"][p]: g for p, g in free_games.points(state, number).items() if p in state["players"]}
        y = max(H * 0.53, top + H * 0.02)
        base._band(canvas, y - H * 0.02, H - y + H * 0.02, 120)
        if view.get("drawing"):
            side = int(min(H * 0.4, W * 0.27))
            canvas.paste(render_drawing(view["drawing"], side * 4 // 3, side), (int(W * 0.03), int(y)))
        base._ranking(ImageDraw.Draw(canvas), ranking, W * (0.42 if view.get("drawing") else 0.3), y, W, H, gained, limit=max(3, int((H * 0.97 - y) / (H * 0.065))))
        return canvas
    if view.get("drawing") is not None:
        if view.get("big"):  # la phrase au-dessus du dessin qu'elle a inspiré
            _text(canvas, view["big"], H * 0.14, H * 0.13, H * 0.07)
            top = H * 0.285
        height = int(bottom - top)
        width = min(int(W * 0.94), height * 4 // 3)
        height = width * 3 // 4
        canvas.paste(render_drawing(view["drawing"], width, height), ((W - width) // 2, int(top + (bottom - top - height) / 2)))
    if view.get("balloons") is not None:
        _balloons(draw, view["balloons"], W, H * 0.3, H * 0.055)
        top = H * 0.46
    items, lines = view.get("items") or [], view["lines"]
    if view.get("big") and view.get("drawing") is None:
        height = (bottom - top) * (0.42 if items or len(lines) > 2 else 0.6 if lines else 1)
        picture = emoji_image(view["big"], int(H * 0.2)) if view.get("emoji") else None
        if picture:
            if picture.width > W * 0.9:
                picture = picture.resize((int(W * 0.9), int(picture.height * W * 0.9 / picture.width)))
            canvas.paste(picture, ((W - picture.width) // 2, int(top + (height - picture.height) / 2)), picture)
        elif view["big"] == "♪":  # dessinée : toutes les polices ne l'ont pas
            r, x, y = H * 0.05, W / 2, top + height * 0.72
            stem = int(r * 0.35)
            draw.ellipse([x - r * 1.3, y - r, x + r * 1.3, y + r], fill=base.GOLD)
            draw.rectangle([x + r * 1.3 - stem, y - r * 4, x + r * 1.3, y], fill=base.GOLD)
            draw.polygon([(x + r * 1.3, y - r * 4), (x + r * 2.8, y - r * 2.4), (x + r * 2.8, y - r * 1.5), (x + r * 1.3, y - r * 2.8)], fill=base.GOLD)
        elif view.get("emoji"):
            _text(canvas, translate(base.N_("Regardez les émojis sur votre téléphone")), top, height, H * 0.08)
        else:
            _text(canvas, view["big"], top, height, H * (0.3 if len(view["big"]) <= 3 else 0.12), fill=view.get("color") or base.GOLD,
                  font_name=base.BOLD if view.get("balloons") is not None or view.get("color") else base.TITLE)
        top += height + H * 0.01
    if lines:
        each = min(H * 0.075, (bottom - top) / len(lines) * (0.35 if items else 1))
        for line in lines:
            base._center(draw, line, top, base._fit_font(draw, line, base.BOLD, int(each * 0.7), W * 0.94), base.WHITE, shadow=False)
            top += each
        top += H * 0.01
    if items:
        if not view.get("big"):  # rien au-dessus : les réponses au milieu de l'écran
            top += (bottom - top) * 0.25
        _cards(canvas, items, top, bottom)
    if view.get("info"):
        base._footer(canvas, view["info"])
    return canvas
