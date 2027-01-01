"""
Photos qui se dévoilent : puzzle qui s'assemble, polaroïd qui se développe, carte à gratter, tableau peint coup de
pinceau par coup de pinceau, noir et blanc dont les couleurs reviennent.

Chaque effet est un générateur : il dessine une étape et donne les zones changées (None : tout l'écran). Seules ces
zones sont envoyées à l'écran, pour rester fluide sur un Raspberry Pi 3. L'effet finit sur l'image renvoyée par
`final()`, que le diaporama garde ensuite affichée.
"""
import math
import random
import time

import pygame

from slideshow.display import _heartbeat
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps


def _surface(image):
    return pygame.image.frombytes(image.tobytes(), image.size, image.mode)


def _plain(image):
    return _surface(image.convert("RGB")).convert()


def _ease(t):
    return 1 - (1 - t) ** 3


def _clip(rect, W, H):
    return rect.clip(pygame.Rect(0, 0, W, H))


def puzzle(screen, image, W, H, rng, seconds):
    columns, rows = (4, 6) if H > W else (6, 4)
    cw, ch = W // columns, H // rows
    knob = int(min(cw, ch) * 0.16)
    across = [[rng.choice((-1, 1)) for _ in range(columns)] for _ in range(rows)]  # tenon à droite de la pièce (x, y)
    down = [[rng.choice((-1, 1)) for _ in range(columns)] for _ in range(rows)]  # tenon en bas
    photo = image.convert("RGB")
    pieces = []
    for y in range(rows):
        for x in range(columns):
            left, top = x * cw - 2 * knob, y * ch - 2 * knob
            right_edge, low_edge = (W if x == columns - 1 else (x + 1) * cw), (H if y == rows - 1 else (y + 1) * ch)
            w, h = right_edge - left + 2 * knob, low_edge - top + 2 * knob
            mask = Image.new("L", (w, h), 0)
            d = ImageDraw.Draw(mask)
            d.rectangle([2 * knob, 2 * knob, w - 2 * knob - 1, h - 2 * knob - 1], fill=255)

            def tab(cx, cy, dx, dy, out):  # `out` : tenon vers l'extérieur de la pièce, sinon creux
                px, py = cx + dx * knob * 0.7 * (1 if out else -1), cy + dy * knob * 0.7 * (1 if out else -1)
                d.ellipse([px - knob, py - knob, px + knob, py + knob], fill=255 if out else 0)
            if x < columns - 1:
                tab(w - 2 * knob, h / 2, 1, 0, across[y][x] > 0)
            if x > 0:
                tab(2 * knob, h / 2, -1, 0, across[y][x - 1] < 0)
            if y < rows - 1:
                tab(w / 2, h - 2 * knob, 0, 1, down[y][x] > 0)
            if y > 0:
                tab(w / 2, 2 * knob, 0, -1, down[y - 1][x] < 0)
            piece = photo.crop((left, top, left + w, top + h))
            edge = ImageChops.subtract(mask, mask.filter(ImageFilter.MinFilter(5))).point(lambda a: a * 0.4)  # bord découpé
            piece.paste((20, 16, 14), (0, 0), edge)
            piece = piece.convert("RGBA")
            piece.putalpha(mask)
            pieces.append((left, top, w, h, _surface(piece).convert_alpha()))
    table = pygame.Surface((W, H)).convert()
    table.fill((46, 40, 36))
    screen.blit(table, (0, 0))
    yield None
    rng.shuffle(pieces)
    each, gap = 0.9, max(0.05, (seconds - 0.9) / len(pieces))
    started, moving, waiting = time.time(), [], list(enumerate(pieces))
    while waiting or moving:
        now = time.time() - started
        while waiting and waiting[0][0] * gap <= now:
            i, piece = waiting.pop(0)
            side = rng.choice(((-1, 0), (1, 0), (0, -1), (0, 1)))
            origin = (piece[0] + side[0] * W if side[0] else piece[0], piece[1] + side[1] * H if side[1] else piece[1])
            moving.append({"piece": piece, "from": origin, "start": i * gap, "rect": None})
        dirty = []
        for item in moving:
            if item["rect"]:
                screen.blit(table, item["rect"], item["rect"])
                dirty.append(item["rect"])
        still = []
        for item in moving:
            left, top, w, h, surface = item["piece"]
            k = min(1, (now - item["start"]) / each)
            x = item["from"][0] + (left - item["from"][0]) * _ease(k)
            y = item["from"][1] + (top - item["from"][1]) * _ease(k)
            if k >= 1:
                table.blit(surface, (left, top))  # posée : fait partie du fond
                x, y = left, top
            item["rect"] = _clip(pygame.Rect(int(x), int(y), w, h), W, H)
            screen.blit(surface, (int(x), int(y)))
            if item["rect"].w and item["rect"].h:
                dirty.append(item["rect"])
            else:
                item["rect"] = None
            if k < 1:
                still.append(item)
        moving = still
        yield dirty
    screen.blit(_plain(image), (0, 0))  # les découpes disparaissent
    yield None


def polaroid_image(image, W, H, rng):
    """Le polaroïd posé sur une table : (image complète, zone de la photo)."""
    from utils import compositions
    from utils.message_renderer import _gradient, _textured, soft_blur
    photo = compositions.fit_inside(image, W * 0.72, H * 0.72)
    border = int(min(W, H) * 0.03)
    table = _textured(_gradient(W, H, (104, 74, 52), (70, 48, 34)), rng, 16).convert("RGBA")
    w, h = photo.width + 2 * border, photo.height + border * 5
    x, y = (W - w) // 2, (H - h) // 2
    shade = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle([x + 8, y + 14, x + w + 8, y + h + 14], fill=(0, 0, 0, 150))
    table.alpha_composite(soft_blur(shade, 18))
    ImageDraw.Draw(table).rectangle([x, y, x + w, y + h], fill=(250, 248, 242, 255))
    table.paste(photo, (x + border, y + border))
    return table.convert("RGB"), pygame.Rect(x + border, y + border, photo.width, photo.height)


def polaroid(screen, prepared, W, H, rng, seconds):
    full, area = prepared
    done = _plain(full)
    photo = done.subsurface(area).copy()
    faded = Image.blend(ImageOps.colorize(ImageOps.grayscale(full.crop((area.x, area.y, area.right, area.bottom))), (70, 62, 58), (176, 160, 138)), Image.new("RGB", area.size, (88, 78, 72)), 0.35)
    faded = _plain(faded)
    blank = pygame.Surface(area.size).convert()
    blank.fill((52, 47, 46))
    screen.blit(done, (0, 0))
    screen.blit(blank, area)
    yield None
    started = time.time()
    while (k := (time.time() - started) / seconds) < 1:
        under, over, part = (blank, faded, k / 0.45) if k < 0.45 else (faded, photo, (k - 0.45) / 0.55)
        over.set_alpha(int(255 * part))
        screen.blit(under, area)
        screen.blit(over, area)
        over.set_alpha(None)
        yield [area]


def scratch(screen, image, W, H, rng, seconds):
    photo = _plain(image)
    radius = int(min(W, H) * 0.085)
    foil = Image.linear_gradient("L").rotate(90).resize((W, H))
    foil = ImageOps.colorize(foil, (150, 152, 158), (206, 208, 214))
    d = ImageDraw.Draw(foil)
    step = max(40, min(W, H) // 12)
    for i in range(-H // step, W // step + 1):  # motif de diagonales, comme un ticket
        d.line([i * step, 0, i * step + H, H], fill=(184, 186, 194), width=3)
    screen.blit(_plain(foil), (0, 0))
    yield None
    coin = Image.new("L", (radius * 2, radius * 2), 0)
    ImageDraw.Draw(coin).ellipse([0, 0, radius * 2 - 1, radius * 2 - 1], fill=255)
    mask = pygame.Surface(coin.size, pygame.SRCALPHA)
    mask.blit(_surface(Image.merge("RGBA", (Image.new("L", coin.size, 255),) * 3 + (coin,))), (0, 0))
    points, lines = [], math.ceil(H / (radius * 1.35)) + 1  # allers-retours, un peu irréguliers
    for i in range(lines):
        y = i * radius * 1.35
        ends = [(-radius * 0.2, y + rng.uniform(-0.12, 0.12) * radius), (W + radius * 0.2, y + rng.uniform(-0.12, 0.12) * radius)]
        points += ends if i % 2 == 0 else ends[::-1]
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    total, spacing = sum(lengths), radius * 0.45
    started, done = time.time(), 0.0
    patch = pygame.Surface(coin.size, pygame.SRCALPHA)
    while done < total:
        goal = min(total, total * (time.time() - started) / seconds)
        dirty = []
        while done < goal:
            done = min(total, done + spacing)
            rest, k = done, 0
            while k < len(lengths) - 1 and rest > lengths[k]:
                rest -= lengths[k]
                k += 1
            a, b, part = points[k], points[k + 1], rest / max(1, lengths[k])
            x, y = int(a[0] + (b[0] - a[0]) * part) - radius, int(a[1] + (b[1] - a[1]) * part) - radius
            patch.fill((0, 0, 0, 255))
            patch.blit(photo, (0, 0), pygame.Rect(x, y, radius * 2, radius * 2)) if x >= 0 and y >= 0 else patch.blit(photo, (-min(0, x), -min(0, y)), pygame.Rect(max(0, x), max(0, y), radius * 2, radius * 2))
            patch.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MULT)
            screen.blit(patch, (x, y))
            rect = _clip(pygame.Rect(x, y, radius * 2, radius * 2), W, H)
            if rect.w and rect.h:
                dirty.append(rect)
        yield [dirty[0].unionall(dirty[1:])] if dirty else []
    screen.blit(photo, (0, 0))  # dernières traces effacées
    yield None


def painting(screen, image, W, H, rng, seconds):
    small = image.convert("RGB").resize((max(1, W // 8), max(1, H // 8)), Image.BOX)
    pixels = small.load()
    grey = ImageOps.grayscale(small).load()
    screen.fill((244, 239, 228))  # papier
    yield None
    unit = min(W, H)
    strokes = []
    for size, count in ((0.17, 520), (0.08, 1500), (0.032, 4200)):  # du gros pinceau au plus fin
        layer = []
        for _ in range(count):
            x, y = rng.randrange(W), rng.randrange(H)
            sx, sy = min(small.width - 2, max(1, x // 8)), min(small.height - 2, max(1, y // 8))
            gx, gy = grey[sx + 1, sy] - grey[sx - 1, sy], grey[sx, sy + 1] - grey[sx, sy - 1]
            angle = math.atan2(gx, -gy) if abs(gx) + abs(gy) > 6 else rng.uniform(-0.6, 0.6)  # le long des contours
            color = tuple(max(0, min(255, c + rng.randint(-9, 9))) for c in pixels[sx, sy])
            length, width = unit * size * rng.uniform(0.8, 1.6), unit * size * rng.uniform(0.4, 0.6)
            layer.append((x, y, angle, length, width, color))
        layer.sort(key=lambda s: s[1] + rng.uniform(-0.35, 0.35) * H)  # à peu près de haut en bas
        strokes.append(layer)
    started, budget = time.time(), (0.25, 0.3, 0.45)
    for layer, share in zip(strokes, budget):
        begin, drawn = time.time(), 0
        while drawn < len(layer):
            goal = min(len(layer), int(len(layer) * (time.time() - begin) / (seconds * share)) + 1)
            dirty = []
            for x, y, angle, length, width, color in layer[drawn:goal]:
                c, s = math.cos(angle), math.sin(angle)
                points = [(x + c * u * length / 2 - s * v * width / 2, y + s * u * length / 2 + c * v * width / 2)
                          for u, v in ((-1, -0.3), (-0.75, -1), (0.7, -0.9), (1, 0.1), (0.75, 0.9), (-0.8, 1))]
                rect = _clip(pygame.draw.polygon(screen, color, points), W, H)
                if rect.w and rect.h:
                    dirty.append(rect)
            drawn = goal
            yield [dirty[0].unionall(dirty[1:])] if len(dirty) > 12 else dirty
    time.sleep(0.4)
    painted, photo, begin = screen.copy(), _plain(image), time.time()
    while (k := (time.time() - begin) / 2.0) < 1:  # le tableau devient la photo
        screen.blit(painted, (0, 0))
        photo.set_alpha(int(255 * k))
        screen.blit(photo, (0, 0))
        yield None


def recolor(screen, image, W, H, rng, seconds):
    color = _plain(image)
    grey = _plain(ImageOps.grayscale(image).convert("RGB"))
    screen.blit(grey, (0, 0))
    yield None
    started = time.time()
    while (k := (time.time() - started) / seconds) < 1:
        if k > 0.2:  # un moment en noir et blanc, puis les couleurs montent
            screen.blit(grey, (0, 0))
            color.set_alpha(int(255 * (k - 0.2) / 0.8))
            screen.blit(color, (0, 0))
            yield None
        else:
            yield []


EFFECTS = {"puzzle": (puzzle, 7), "polaroid": (polaroid, 7), "scratch": (scratch, 7), "painting": (painting, 9), "recolor": (recolor, 6)}
MAX_FPS = 24


def run(steps, show_regions, keep_going, max_fps):
    """Joue un générateur d'étapes jusqu'au bout, ou jusqu'à ce que `keep_going()` refuse ; images par seconde."""
    frames, started = 0, time.time()
    for rects in steps:
        begin = time.time()
        if not rects and rects is not None:  # rien de neuf à l'écran, mais le diaporama est bien vivant
            _heartbeat()
        if rects is None:
            pygame.display.flip()
        else:
            show_regions(pygame.display.get_surface(), rects)
        frames += 1
        if not keep_going():
            break
        time.sleep(max(0.0, 1 / max_fps - (time.time() - begin)))
    return frames / max(0.1, time.time() - started)


def play(name, screen, image, W, H, show_regions, keep_going, rng=None, original=None):
    """
    Joue l'effet ; renvoie (image finale, images par seconde). `keep_going()` est appelée à chaque étape et arrête
    l'effet si elle renvoie False (photo suivante demandée, message qui arrive...). `original` : photo sans ses bandes floues.
    """
    rng = rng or random.Random()
    effect, seconds = EFFECTS[name]
    final, source = image, image
    if name == "polaroid":
        source = polaroid_image(original or image, W, H, rng)
        final = source[0]
    return final, run(effect(screen, source, W, H, rng, seconds), show_regions, keep_going, MAX_FPS)
