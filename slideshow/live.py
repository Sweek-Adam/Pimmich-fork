"""
Ambiances animées : aquarium, feu de cheminée, fenêtre sur un paysage, ciel du soir, petit train.

Chaque scène se prépare en arrière-plan (`prepare` : décor et éléments en images Pillow), puis se joue dans le
diaporama (`play`) : un générateur dessine une étape et donne les zones changées, seules renvoyées à l'écran.
La première image (`scene["first"]`) sert à la transition.
"""
import math
import random
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pygame
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from utils import compositions as base
from utils.message_renderer import N_, _font, _gradient, _paste_with_shadow, _textured, _vignette, soft_blur

SECONDS = 30


def _photos(media, rng, count, max_side):
    found = []
    for path in rng.sample(media, min(len(media), count * 3)):
        image = base.load_photo(path, max_side)
        if image is not None:
            found.append((path, image))
        if len(found) == count:
            break
    return found


def _surface(image):
    surface = pygame.image.frombytes(image.tobytes(), image.size, image.mode)
    return surface.convert_alpha() if image.mode == "RGBA" else surface.convert()


def _smooth(size, paint, scale=3):
    """Dessin lissé : peint en grand sur fond transparent, puis réduit."""
    big = Image.new("RGBA", (int(size[0] * scale), int(size[1] * scale)), (0, 0, 0, 0))
    paint(ImageDraw.Draw(big), scale)
    return big.resize((int(size[0]), int(size[1])), Image.LANCZOS)


def _soft_edges(image, radius):
    """Adoucit les bords d'un dessin d'une seule couleur (seule la transparence est floutée : pas de liseré sombre)."""
    pixels = np.asarray(image)
    color = tuple(int(c) for c in pixels.reshape(-1, 4)[pixels[:, :, 3].argmax()][:3])
    soft = Image.new("RGBA", image.size, color + (0,))
    soft.putalpha(soft_blur(image.getchannel("A"), max(1, radius)))
    return soft


class Sprites:
    """Éléments mobiles posés sur un décor fixe : efface, redessine, et donne les zones à rafraîchir."""

    def __init__(self, screen, background):
        self.screen, self.background, self.old = screen, background, []
        self.area = screen.get_rect()

    def draw(self, items):
        """`items` : [(surface, x, y)], du fond vers l'avant."""
        for rect in self.old:
            self.screen.blit(self.background, rect, rect)
        new = []
        for surface, x, y in items:
            rect = pygame.Rect(int(x), int(y), *surface.get_size()).clip(self.area)
            if rect.w and rect.h:
                self.screen.blit(surface, (int(x), int(y)))
                new.append(rect)
        dirty = []
        for rect in self.old + new:  # zones qui se touchent : réunies, envoyées une seule fois
            while (hit := rect.collidelist(dirty)) >= 0:
                rect = rect.union(dirty.pop(hit))
            dirty.append(rect)
        self.old = new
        return dirty


# --- Aquarium ---

def _fish(length, color, accent):
    def paint(d, s):
        w, h = length * s, length * 0.56 * s
        d.polygon([(w * 0.04, h * 0.1), (w * 0.3, h * 0.5), (w * 0.04, h * 0.9), (w * 0.12, h * 0.5)], fill=accent)
        d.polygon([(w * 0.42, h * 0.2), (w * 0.62, h * 0.02), (w * 0.72, h * 0.24)], fill=accent)
        d.ellipse([w * 0.22, h * 0.14, w * 0.97, h * 0.86], fill=color)
        d.ellipse([w * 0.34, h * 0.5, w * 0.88, h * 0.84], fill=tuple(min(255, c + 32) for c in color[:3]) + (255,))
        for k in (0.46, 0.62):
            d.chord([w * k - h * 0.1, h * 0.16, w * k + h * 0.1, h * 0.84], 0, 360, fill=accent)
        d.ellipse([w * 0.8, h * 0.34, w * 0.88, h * 0.34 + w * 0.08], fill=(255, 255, 255, 255))
        d.ellipse([w * 0.83, h * 0.34 + w * 0.02, w * 0.87, h * 0.34 + w * 0.06], fill=(20, 24, 34, 255))
    return _smooth((length, length * 0.56), paint)


def _bubble_photo(image, size):
    photo = base.cover(image, size, size).convert("RGBA")
    mask = _smooth((size, size), lambda d, s: d.ellipse([s, s, (size - 1) * s, (size - 1) * s], fill=(255, 255, 255, 255))).getchannel("A")
    glass = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rim = _smooth((size, size), lambda d, s: d.ellipse([s, s, (size - 1) * s, (size - 1) * s], outline=(190, 235, 255, 255), width=int(size * 0.035 * s)))
    shine = _smooth((size, size), lambda d, s: (d.ellipse([size * 0.16 * s, size * 0.1 * s, size * 0.44 * s, size * 0.26 * s], fill=(255, 255, 255, 190)),
                                                d.ellipse([size * 0.76 * s, size * 0.74 * s, size * 0.83 * s, size * 0.8 * s], fill=(255, 255, 255, 130))))
    glass.alpha_composite(soft_blur(rim, size * 0.03))
    glass.alpha_composite(rim)
    glass.alpha_composite(shine.filter(ImageFilter.GaussianBlur(max(1, size // 70))))
    photo.alpha_composite(glass)
    photo.putalpha(ImageChops.multiply(photo.getchannel("A"), mask))
    return photo


def aquarium(media, W, H, rng, t, config):
    photos = _photos(media, rng, 5, 600)
    if len(photos) < 3:
        return None
    unit = min(W, H)
    water = _gradient(W, H, (38, 150, 190), (6, 36, 78)).convert("RGBA")
    rays = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(rays)
    for _ in range(7):
        x, w = rng.uniform(-0.1, 1) * W, rng.uniform(0.03, 0.1) * W
        d.polygon([(x, 0), (x + w, 0), (x + w * 2.6 + H * 0.3, H), (x + H * 0.3, H)], fill=(190, 240, 255, rng.randint(16, 34)))
    water.alpha_composite(_soft_edges(rays, unit * 0.02))
    sand = [(0, H)] + [(x, H * 0.91 + math.sin(x / W * 7 + 1) * H * 0.018) for x in range(0, W + 20, 20)] + [(W, H)]
    d = ImageDraw.Draw(water)
    d.polygon(sand, fill=(204, 178, 128, 255))
    for _ in range(500):
        x, y = rng.uniform(0, W), rng.uniform(0.935, 1) * H
        d.ellipse([x, y, x + 3, y + 2], fill=rng.choice([(170, 144, 98, 255), (232, 212, 168, 255)]))
    for _ in range(16):  # algues
        x, height, green = rng.choice([rng.uniform(0, 0.3), rng.uniform(0.7, 1)]) * W, rng.uniform(0.12, 0.36) * H, rng.randint(90, 165)
        lean, left, right = rng.uniform(-1, 1), [], []
        for k in range(21):
            u = k / 20
            cx = x + math.sin(u * 5 + lean * 3) * unit * 0.018 * u + lean * u * unit * 0.05
            half = unit * 0.009 * (1 - u) + 1
            left.append((cx - half, H * 0.95 - u * height))
            right.append((cx + half, H * 0.95 - u * height))
        d.polygon(left + right[::-1], fill=(24, green, 78, 255))
    for _ in range(7):
        x, r = rng.uniform(0, 1) * W, rng.uniform(0.015, 0.045) * unit
        grey = rng.randint(70, 120)
        d.ellipse([x - r * 1.5, H * 0.965 - r, x + r * 1.5, H * 0.965 + r], fill=(grey, grey + 6, grey + 14, 255))
    background = _vignette(water.convert("RGB"), 0.4)
    size = int(unit * (0.3 if W > H else 0.36))
    bubbles = [{"image": _bubble_photo(image, int(size * rng.uniform(0.85, 1.12))), "x": (i + 0.5) / len(photos) * W, "y": rng.random(),
                "speed": rng.uniform(0.022, 0.034), "phase": rng.uniform(0, 6)} for i, (_p, image) in enumerate(photos)]
    colors = [((246, 138, 46, 255), (255, 244, 230, 255)), ((250, 206, 60, 255), (60, 76, 150, 255)), ((226, 76, 92, 255), (255, 214, 160, 255)), ((96, 190, 230, 255), (30, 74, 150, 255))]
    fish = []
    for i in range(6):
        right = rng.random() < 0.5
        image = _fish(int(unit * rng.uniform(0.07, 0.13)), *rng.choice(colors))
        fish.append({"image": image if right else image.transpose(Image.FLIP_LEFT_RIGHT), "right": right, "x": rng.random(), "y": rng.uniform(0.12, 0.85),
                     "speed": rng.uniform(0.03, 0.065), "phase": rng.uniform(0, 6)})
    return {"background": background, "bubbles": bubbles, "fish": fish, "photos": [p for p, _i in photos]}


def _aquarium_items(scene, now, W, H):
    items = []
    for f in scene["fish"]:
        w, h = f["image"].size
        travel = (f["x"] + now * f["speed"]) % 1.0
        x = travel * (W + 2 * w) - w * 1.5
        items.append((f["image"], x if f["right"] else W - x - w, f["y"] * H + math.sin(now * 1.3 + f["phase"]) * H * 0.012))
    for b in scene["bubbles"]:
        size = b["image"].width
        y = H - ((b["y"] + now * b["speed"]) % 1.0) * (H + size)
        x = b["x"] - size / 2 + math.sin(now * 0.7 + b["phase"]) * W * 0.012
        items.append((b["image"], min(W - size, max(0, x)), y))
    return items


def play_aquarium(screen, scene, W, H, rng, seconds):
    for item in scene["bubbles"] + scene["fish"]:
        item["image"] = _Sprite(_surface(item["image"]))
    sprites, started = Sprites(screen, _surface(scene["background"])), time.time()
    while (now := time.time() - started) < seconds:
        yield sprites.draw([(i.surface, x, y) for i, x, y in _aquarium_items(scene, now, W, H)])


class _Sprite:
    """Surface qui se présente comme une image (size, width), pour partager le calcul des positions."""

    def __init__(self, surface):
        self.surface, self.size, self.width = surface, surface.get_size(), surface.get_width()


# --- Feu de cheminée ---

def _bricks(W, H, rng, tone=(112, 58, 44)):
    wall = Image.new("RGB", (W, H), (58, 42, 38))
    d = ImageDraw.Draw(wall)
    bh = max(18, H // 22)
    bw = int(bh * 2.6)
    for row in range(H // bh + 1):
        for col in range(-1, W // bw + 1):
            x, k = col * bw + (bw // 2 if row % 2 else 0), rng.uniform(0.8, 1.15)
            d.rounded_rectangle([x + 2, row * bh + 2, x + bw - 2, (row + 1) * bh - 2], 3, fill=tuple(min(255, int(c * k)) for c in tone))
    return _textured(wall, rng, 14)


def fireplace(media, W, H, rng, t, config):
    photos = _photos(media, rng, 3, 700)
    if not photos:
        return None
    unit = min(W, H)
    canvas = _bricks(W, H, rng).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    hw, hh = int(min(W * 0.72, unit * 0.86)), int(H * 0.37 if W > H else H * 0.27)
    hx, hy = (W - hw) // 2, int(H * 0.93) - hh
    shelf = int(hy - unit * 0.075)
    stone, edge = (150, 140, 126, 255), int(unit * 0.07)
    d.rectangle([hx - edge, shelf, hx + hw + edge, H], fill=stone)
    for k in range(0, hh + edge, max(1, int(unit * 0.09))):
        for x in (hx - edge, hx + hw):
            d.rectangle([x, shelf + k, x + edge, shelf + k + 3], fill=(112, 104, 94, 255))
    d.rectangle([hx - edge * 1.7, shelf - unit * 0.045, hx + hw + edge * 1.7, shelf], fill=(98, 62, 38, 255))  # tablette en bois
    d.rectangle([hx - edge * 1.7, shelf - unit * 0.045, hx + hw + edge * 1.7, shelf - unit * 0.035], fill=(140, 94, 60, 255))
    d.rectangle([0, int(H * 0.95), W, H], fill=(64, 42, 30, 255))
    canvas.paste(Image.blend(_bricks(hw, hh, rng, (54, 34, 30)), Image.new("RGB", (hw, hh)), 0.5), (hx, hy))
    top, slot = shelf - unit * 0.045, (hw + edge * 2) / len(photos)
    for i, (_path, image) in enumerate(photos):
        photo = base.fit_inside(image, slot * 0.84, min(top * 0.84, H * 0.42))
        frame = base.framed(photo, max(6, int(unit * 0.014)), rng.choice([(196, 156, 84), (60, 42, 32), (236, 230, 218)]))
        _paste_with_shadow(canvas, frame, (int(hx - edge + slot * (i + 0.5)), int(top - frame.height / 2)))
    logs = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ld = ImageDraw.Draw(logs)
    for y, x0, x1 in ((0.9, 0.2, 0.72), (0.91, 0.34, 0.82), (0.8, 0.27, 0.74)):
        r = hh * 0.065
        ld.rounded_rectangle([hx + hw * x0, hy + hh * y - r, hx + hw * x1, hy + hh * y + r], r, fill=(74, 44, 28, 255))
        ld.ellipse([hx + hw * x1 - r * 1.3, hy + hh * y - r, hx + hw * x1 + r * 0.5, hy + hh * y + r], fill=(150, 104, 66, 255))
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))  # lueur sur les murs, assombris autour
    ImageDraw.Draw(glow).ellipse([hx - hw * 0.25, hy - hh * 0.5, hx + hw * 1.25, H * 1.1], fill=(255, 130, 40, 70))
    canvas = _vignette(Image.blend(canvas.convert("RGB"), Image.new("RGB", (W, H), (16, 8, 6)), 0.22), 0.6).convert("RGBA")
    canvas.alpha_composite(_soft_edges(glow, unit * 0.09))
    background = canvas.copy()
    background.alpha_composite(logs)
    return {"background": background.convert("RGB"), "behind": canvas.crop((hx, hy, hx + hw, hy + hh)).convert("RGB"),
            "logs": logs.crop((hx, int(hy + hh * 0.7), hx + hw, hy + hh)), "hearth": (hx, hy, hw, hh), "photos": [p for p, _i in photos]}


class Flames:
    """Feu calculé sur une petite grille : la chaleur monte, se refroidit et ondule (effet classique, très léger)."""

    def __init__(self, columns=96, rows=56, seed=0):
        self.rng, self.heat = np.random.default_rng(seed), np.zeros((rows + 2, columns), dtype=np.float32)
        x = np.linspace(-1, 1, columns)
        self.source = np.clip(1.15 - np.abs(x) ** 2.4 * 1.5, 0, 1).astype(np.float32)
        ramp = np.linspace(0, 1, 256)
        self.palette = np.stack([np.clip(ramp * 2.6, 0, 1) * 255, np.clip(ramp * 1.9 - 0.45, 0, 1) * 235, np.clip(ramp * 2.4 - 1.55, 0, 1) * 190], axis=1).astype(np.uint8)
        for _ in range(rows * 2):
            self.step()

    def step(self):
        heat, columns = self.heat, self.heat.shape[1]
        embers = np.interp(np.arange(columns), np.linspace(0, columns - 1, 13), self.rng.uniform(0.25, 1.25, 13))
        heat[-2:] = np.clip(self.source * embers, 0, 1)
        below, lower = heat[1:-1], heat[2:]
        mixed = (below + np.roll(below, 1, axis=1) + np.roll(below, -1, axis=1) + lower) / 4
        heat[:-2] = np.maximum(0, mixed - self.rng.uniform(0.0, 0.045, mixed.shape).astype(np.float32))
        return self.palette[(np.clip(heat[:-2], 0, 1) * 255).astype(np.uint8)]


def play_fireplace(screen, scene, W, H, rng, seconds):
    hx, hy, hw, hh = scene["hearth"]
    area, logs = pygame.Rect(hx, hy, hw, hh), _surface(scene["logs"])
    behind, flames, started = _surface(scene["behind"]), Flames(seed=rng.randrange(1 << 30)), time.time()
    sparks = []
    while (now := time.time() - started) < seconds:
        small = pygame.surfarray.make_surface(flames.step().swapaxes(0, 1))
        screen.blit(behind, area)
        screen.blit(pygame.transform.smoothscale(small, area.size), area, special_flags=pygame.BLEND_RGB_ADD)
        screen.blit(logs, (hx, int(hy + hh * 0.7)))
        if rng.random() < 0.25:
            sparks.append([hx + hw * rng.uniform(0.3, 0.7), now, rng.uniform(-0.05, 0.05)])
        sparks = [s for s in sparks if now - s[1] < 1.4]
        for x, born, drift in sparks:
            u = (now - born) / 1.4
            pygame.draw.circle(screen, (255, int(190 - 110 * u), 60), (int(x + math.sin(u * 9) * hw * 0.01 + drift * hw * u), int(hy + hh * (0.72 - 0.68 * u))), max(1, int(hh * 0.008)))
        yield [area]


# --- Fenêtre sur un paysage ---

def _sky_colors(now, sunrise, sunset):
    minute = now.hour * 60 + now.minute
    rise = sunrise.hour * 60 + sunrise.minute if sunrise else 7 * 60
    down = sunset.hour * 60 + sunset.minute if sunset else 20 * 60
    night, dawn, day = ((8, 12, 34), (30, 40, 78)), ((96, 104, 160), (250, 178, 120)), ((84, 156, 222), (206, 230, 244))
    if minute < rise - 40 or minute > down + 40:
        return night, 0.22, "nuit"
    if abs(minute - rise) <= 45 or abs(minute - down) <= 45:
        return dawn, 0.62, "crepuscule"
    return day, 1.0, "jour"


def _weather_icon(config):
    try:
        from slideshow.weather import get_weather_and_forecast
        if config.get("show_weather"):
            return ((get_weather_and_forecast(config) or {}).get("current") or {}).get("weather", [{}])[0].get("icon") or ""
    except Exception:
        pass
    return ""


def window(media, W, H, rng, t, config, now=None, icon=None):
    from utils import sky
    photos = _photos(media, rng, 1, 700)
    now, icon = now or datetime.now(), _weather_icon(config) if icon is None else icon
    sun = sky.today(config)
    (top, low), light, moment = _sky_colors(now, sun.get("sunrise"), sun.get("sunset"))
    unit, code = min(W, H), icon[:2]
    grey = {"03": 0.25, "04": 0.55, "09": 0.7, "10": 0.6, "11": 0.8, "13": 0.5, "50": 0.6}.get(code, 0)
    flat = tuple(int(150 * light + 20) for _ in range(3))
    top, low = (tuple(int(a + (b - a) * grey) for a, b in zip(c, flat)) for c in (top, low))
    pw, ph = int(W * 0.66 if W > H else W * 0.84), int(H * 0.74 if W > H else H * 0.56)
    view = _gradient(pw, ph, top, low).convert("RGBA")
    d = ImageDraw.Draw(view)
    if moment == "nuit" and grey < 0.5:
        for _ in range(140):
            x, y, r = rng.uniform(0, pw), rng.uniform(0, ph * 0.6), rng.choice([0.6, 0.8, 1.3])
            d.ellipse([x - r, y - r, x + r, y + r], fill=(235, 238, 255, 255))
    if grey < 0.5:
        x, y, r = pw * 0.76, ph * (0.2 if moment != "crepuscule" else 0.5), unit * 0.05
        if moment == "nuit":
            moon = sky.moon_image(int(r * 2), sun["moon"]["age"] if isinstance(sun["moon"], dict) and "age" in sun["moon"] else 10)
            view.alpha_composite(moon, (int(x - r), int(y - r)))
        else:
            halo = Image.new("RGBA", view.size, (0, 0, 0, 0))
            ImageDraw.Draw(halo).ellipse([x - r * 2.4, y - r * 2.4, x + r * 2.4, y + r * 2.4], fill=(255, 236, 180, 150))
            view.alpha_composite(_soft_edges(halo, r))
            ImageDraw.Draw(view).ellipse([x - r, y - r, x + r, y + r], fill=(255, 246, 214, 255))
    snow = code == "13"
    if snow:  # la neige éclaire la nuit
        light = max(light, 0.42)
    hills = Image.new("RGBA", view.size, (0, 0, 0, 0))
    hd = ImageDraw.Draw(hills)
    month = now.month
    ground = (214, 224, 236) if snow else (150, 120, 56) if month in (10, 11) else (104, 128, 92) if month in (12, 1, 2) else (84, 146, 70)
    for k, (level, swing) in enumerate(((0.6, 0.07), (0.7, 0.05), (0.8, 0.035))):
        phase, mist = rng.uniform(0, 6), 0.5 - 0.22 * k
        color = tuple(int((c * (1 - mist) * (1 - 0.1 * k) + 190 * mist) * light) for c in ground)
        line = [(x, ph * level + math.sin(x / pw * (4 + k * 2) + phase) * ph * swing) for x in range(0, pw + 12, 12)]
        hd.polygon([(0, ph), *line, (pw, ph)], fill=color + (255,))
        if k == 1:
            hx = pw * 0.3  # petite maison, fenêtre allumée le soir
            hy = min(y for x, y in line if abs(x - hx) < unit * 0.07) + unit * 0.012
            s = unit * 0.055
            dim = lambda c: tuple(int(v * max(light, 0.4)) for v in c) + (255,)  # noqa: E731
            hd.rectangle([hx - s, hy - s, hx + s, hy + s * 0.5], fill=dim((226, 214, 196)))
            hd.polygon([(hx - s * 1.25, hy - s), (hx, hy - s * 1.9), (hx + s * 1.25, hy - s)], fill=dim((240, 244, 250) if snow else (150, 70, 54)))
            lit = (255, 214, 120, 255) if moment != "jour" else dim((90, 120, 150))
            hd.rectangle([hx - s * 0.6, hy - s * 0.6, hx - s * 0.15, hy - s * 0.15], fill=lit)
            hd.rectangle([hx + s * 0.15, hy - s * 0.6, hx + s * 0.6, hy - s * 0.15], fill=lit)
        for _ in range((0, 7, 9)[k]):  # arbres
            x = rng.choice([rng.uniform(0.02, 0.18), rng.uniform(0.42, 0.98), rng.uniform(0.42, 0.98)]) * pw  # la maison reste visible
            y = ph * level + math.sin(x / pw * (4 + k * 2) + phase) * ph * swing + unit * 0.01
            s = unit * (0.03 + 0.022 * k) * rng.uniform(0.8, 1.3)
            green = (230, 236, 244) if snow else rng.choice([(190, 104, 40), (206, 150, 50)]) if month in (10, 11) else (48, 94, 62)
            shade = light * rng.uniform(0.82, 1)
            green = tuple(int(c * shade) for c in green) + (255,)
            hd.rectangle([x - s * 0.1, y - s * 0.5, x + s * 0.1, y], fill=tuple(int(c * light) for c in (84, 60, 42)) + (255,))
            for j in range(3):
                hd.polygon([(x - s * (0.75 - j * 0.17), y - s * (0.4 + j * 0.55)), (x, y - s * (1.35 + j * 0.5)), (x + s * (0.75 - j * 0.17), y - s * (0.4 + j * 0.55))], fill=green)
    clouds = []
    for _ in range(3 if grey < 0.3 else 5):
        cw = unit * rng.uniform(0.2, 0.36)
        tone = int((250 - 90 * grey) * max(light, 0.35))
        cloud = _smooth((cw, cw * 0.45), lambda d, s: [d.ellipse([cw * s * a, cw * s * b, cw * s * c, cw * s * e], fill=(tone, tone, min(255, tone + 6), 215))
                                                       for a, b, c, e in ((0.02, 0.18, 0.4, 0.42), (0.2, 0.03, 0.62, 0.42), (0.45, 0.1, 0.86, 0.42), (0.68, 0.2, 0.98, 0.42))], 2)
        clouds.append({"image": _soft_edges(cloud, cw / 70), "x": rng.random(), "y": rng.uniform(0.03, 0.3) * ph, "speed": rng.uniform(0.004, 0.009)})
    wall = _textured(_gradient(W, H, *(((224, 214, 198), (200, 188, 170)) if light > 0.5 else ((96, 86, 84), (66, 58, 60)))), rng, 8).convert("RGBA")
    px, py, bar = (W - pw) // 2, int(H * 0.07), int(unit * 0.03)
    wood = (246, 244, 238, 255) if light > 0.5 else (150, 144, 140, 255)
    wd = ImageDraw.Draw(wall)
    wd.rectangle([px - bar * 1.6, py - bar * 1.6, px + pw + bar * 1.6, py + ph + bar * 1.6], fill=wood)
    sill = py + ph + bar * 1.6
    wd.rectangle([px - bar * 3.4, sill, px + pw + bar * 3.4, sill + bar * 1.7], fill=wood)
    wd.rectangle([px - bar * 3.4, sill + bar * 1.7, px + pw + bar * 3.4, sill + bar * 2.1], fill=(120, 112, 104, 255))
    cross = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))  # croisillons, devant le paysage
    cd = ImageDraw.Draw(cross)
    cd.rectangle([pw / 2 - bar * 0.45, 0, pw / 2 + bar * 0.45, ph], fill=wood)
    cd.rectangle([0, ph * 0.36 - bar * 0.3, pw, ph * 0.36 + bar * 0.3], fill=wood)
    if photos:  # photo encadrée, posée sur le rebord
        photo = base.fit_inside(photos[0][1], W * 0.3, H * 0.3)
        frame = base.framed(photo, max(6, int(unit * 0.014)), (92, 60, 38))
        cx, bottom = int(px + pw * 0.8), int(sill + bar * 0.9)
        _paste_with_shadow(wall, frame, (cx, bottom - frame.height // 2))
        corner = (cx - frame.width // 2 - px, bottom - frame.height - py)
        cross.alpha_composite(frame.crop((max(0, -corner[0]), max(0, -corner[1]), frame.width, max(1, ph - corner[1]))), (max(0, corner[0]), max(0, corner[1])))
    return {"wall": wall.convert("RGB"), "view": view.convert("RGB"), "hills": hills, "cross": cross, "clouds": clouds, "pane": (px, py, pw, ph),
            "fall": "snow" if snow else "rain" if code in ("09", "10", "11") else None, "photos": [p for p, _i in photos]}


def _window_first(scene):
    image, (px, py, _pw, _ph) = scene["wall"].copy(), scene["pane"]
    image.paste(_window_view(scene, 0), (px, py))
    return image


def _window_view(scene, now):
    view = scene["view"].convert("RGBA")
    for cloud in scene["clouds"]:
        x = ((cloud["x"] + now * cloud["speed"]) % 1.0) * (view.width + cloud["image"].width) - cloud["image"].width
        layer = Image.new("RGBA", view.size, (0, 0, 0, 0))
        layer.paste(cloud["image"], (int(x), int(cloud["y"])))
        view.alpha_composite(layer)
    view.alpha_composite(scene["hills"])
    view.alpha_composite(scene["cross"])
    return view.convert("RGB")


def play_window(screen, scene, W, H, rng, seconds):
    px, py, pw, ph = scene["pane"]
    view, front = _surface(scene["view"]), scene["hills"].copy()
    front.alpha_composite(scene["cross"])
    front, cross = _surface(front), _surface(scene["cross"])
    clouds = [dict(c, surface=_surface(c["image"])) for c in scene["clouds"]]
    low = int(max(c["y"] + c["image"].height for c in clouds)) + 4
    drops = [[rng.random(), rng.random(), rng.uniform(0.8, 1.2)] for _ in range({"snow": 90, "rain": 110}.get(scene["fall"], 0))]
    strip = pygame.Rect(0, 0, pw, ph if drops else min(ph, low))  # sans pluie, seul le haut du ciel bouge
    layer, started = pygame.Surface(strip.size).convert(), time.time()
    target = strip.move(px, py)
    while (now := time.time() - started) < seconds:
        layer.blit(view, (0, 0), strip)
        for c in clouds:
            w = c["surface"].get_width()
            layer.blit(c["surface"], (((c["x"] + now * c["speed"]) % 1.0) * (pw + w) - w, c["y"]))
        layer.blit(front, (0, 0), strip)
        for x, y, k in drops:
            if scene["fall"] == "snow":
                yy = (y + now * 0.07 * k) % 1.0
                pygame.draw.circle(layer, (244, 248, 255), (int((x + math.sin(now + y * 20) * 0.012) * pw), int(yy * ph)), max(1, int(pw * 0.0022 * k)))
            else:
                yy = (y + now * 1.1 * k) % 1.0
                pygame.draw.line(layer, (190, 206, 226), (int(x * pw), int(yy * ph)), (int(x * pw - 3), int(yy * ph + ph * 0.03)), 1)
        if drops:  # devant la pluie : croisillons et photo
            layer.blit(cross, (0, 0), strip)
        screen.blit(layer, target)
        yield [target]


# --- Ciel du soir ---

def stars(media, W, H, rng, t, config, now=None, asked=False):
    from utils import sky, star_map
    place = sky.location(config)
    now = (now or datetime.now()).astimezone()
    if place is None:
        return None
    sun = sky.today(config, now.replace(tzinfo=None))
    minute, rise, down = now.hour * 60 + now.minute, sun.get("sunrise"), sun.get("sunset")
    if rise and down and rise.hour * 60 + rise.minute - 30 < minute < down.hour * 60 + down.minute + 30:
        if not asked:
            return None  # il fait jour
        now = now.replace(hour=22, minute=0)  # « Voir » : le ciel de ce soir
    unit, horizon = min(W, H), int(H * 0.9)
    found = star_map.visible(*place, now, W, H, horizon)
    canvas = _gradient(W, H, (5, 8, 26), (28, 40, 84)).convert("RGBA")
    lines = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lines)
    for item in found["constellations"]:
        for line in item["lines"]:
            if len(line) > 1:
                d.line(line, fill=(130, 170, 235, 92), width=max(1, unit // 540))
    halo = Image.new("RGBA", (W, H), (205, 218, 255, 0))
    hd, sd = ImageDraw.Draw(halo), ImageDraw.Draw(lines)
    bright = []
    for x, y, mag, bv in found["stars"]:
        r = max(0.6, (5.6 - mag) * unit / 1000)
        color = (176, 204, 255) if bv < 0.1 else (255, 250, 240) if bv < 0.8 else (255, 222, 170) if bv < 1.3 else (255, 190, 140)
        if mag < 2.3:
            hd.ellipse([x - r * 3, y - r * 3, x + r * 3, y + r * 3], fill=color + (120,))
            bright.append((x, y, r, color))
        sd.ellipse([x - r, y - r, x + r, y + r], fill=color + (int(min(255, 330 - mag * 36)),))
    canvas.alpha_composite(soft_blur(halo, unit * 0.006))
    canvas.alpha_composite(lines)
    d, lang, used = ImageDraw.Draw(canvas), (config.get("language") or "fr")[:2], [(W * 0.5, unit * 0.36, H * 0.05)]
    font = _font("DejaVuSans.ttf" if lang != "ja" else "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf", int(unit * 0.021))
    for item in sorted(found["constellations"], key=lambda c: c["rank"]):
        name = item.get(lang) or item["fr"]
        half = d.textlength(name, font=font) / 2
        x, y = min(W - half - 8, max(half + 8, item["x"])), item["y"] + unit * 0.03
        if y < horizon - unit * 0.05 and all(abs(x - a) > half + b + 10 or abs(y - c) > unit * 0.035 for a, b, c in used):
            d.text((x, y), name, font=font, fill=(150, 176, 226, 190), anchor="mm")
            used.append((x, half, y))
    line = [(x, horizon - unit * 0.018 * (1 + math.sin(x / W * 9) + 0.5 * math.sin(x / W * 23 + 2))) for x in range(0, W + 8, 8)]
    d.polygon([(0, H), *line, (W, H)], fill=(4, 6, 14, 255))
    sides = (("E", 0.06), ("S", 0.5), ("O", 0.94)) if found["facing"] == 180 else (("O", 0.06), ("N", 0.5), ("E", 0.94))
    names = {"E": t(N_("Est")), "S": t(N_("Sud")), "O": t(N_("Ouest")), "N": t(N_("Nord"))}
    for side, x in sides:
        d.text((W * x, H * 0.955), names[side], font=font, fill=(120, 138, 180, 255), anchor="mm")
    title = _font("Caveat-Regular.ttf", int(unit * 0.055))
    d.text((W * 0.5, H * 0.05), t(N_("Le ciel au-dessus de chez vous")), font=title, fill=(206, 218, 250, 255), anchor="mm")
    return {"background": canvas.convert("RGB"), "bright": bright, "horizon": horizon, "photos": []}


def play_stars(screen, scene, W, H, rng, seconds):
    background, started, unit = _surface(scene["background"]), time.time(), min(W, H)
    twinkling = [(*s, rng.uniform(0, 6), rng.uniform(1.5, 3.5)) for s in scene["bright"]]
    shooting, due = None, rng.uniform(3, 7)
    while (now := time.time() - started) < seconds:
        dirty = []
        for x, y, r, color, phase, speed in twinkling:
            half = int(r * 2.2) + 2
            rect = pygame.Rect(int(x) - half, int(y) - half, half * 2, half * 2).clip(screen.get_rect())
            if not rect.w or not rect.h:
                continue
            screen.blit(background, rect, rect)
            k = 0.5 + 0.5 * math.sin(now * speed + phase)
            pygame.draw.circle(screen, color, (int(x), int(y)), max(1, int(r * (0.9 + 0.7 * k))))
            dirty.append(rect)
        if shooting is None and now > due:
            shooting = {"at": now, "x": rng.uniform(0.2, 0.9) * W, "y": rng.uniform(0.08, 0.35) * H, "rect": None}
        if shooting:
            u = (now - shooting["at"]) / 0.9
            if shooting["rect"]:
                screen.blit(background, shooting["rect"], shooting["rect"])
                dirty.append(shooting["rect"])
            if u >= 1:
                shooting, due = None, now + rng.uniform(5, 11)
            else:
                x, y, tail = shooting["x"] - u * unit * 0.5, shooting["y"] + u * unit * 0.2, unit * 0.14 * math.sin(u * math.pi)
                for k in range(8):
                    c = int(255 * (1 - k / 8) * math.sin(u * math.pi))
                    pygame.draw.line(screen, (c, c, min(255, c + 12)), (x + tail * k / 8, y - tail * 0.4 * k / 8), (x + tail * (k + 1) / 8, y - tail * 0.4 * (k + 1) / 8), 2)
                shooting["rect"] = pygame.Rect(int(x) - 4, int(y - tail * 0.4) - 4, int(tail) + 10, int(tail * 0.4) + 10).clip(screen.get_rect())
                dirty.append(shooting["rect"])
        yield [r for r in dirty if r.w and r.h]


# --- Petit train ---

def _wheel(size):
    def paint(d, s):
        r = size * s
        d.ellipse([0, 0, r - 1, r - 1], fill=(44, 40, 42, 255))
        d.ellipse([r * 0.12, r * 0.12, r * 0.88, r * 0.88], fill=(178, 52, 44, 255))
        for k in range(4):
            a = k * math.pi / 4
            d.line([r / 2 - math.cos(a) * r * 0.4, r / 2 - math.sin(a) * r * 0.4, r / 2 + math.cos(a) * r * 0.4, r / 2 + math.sin(a) * r * 0.4], fill=(70, 28, 26, 255), width=int(r * 0.07))
        d.ellipse([r * 0.38, r * 0.38, r * 0.62, r * 0.62], fill=(228, 190, 92, 255))
    return _smooth((size, size), paint)


def _locomotive(h):
    w = h * 1.35

    def paint(d, s):
        W, H = w * s, h * s
        body, dark, gold = (40, 104, 88, 255), (26, 64, 56, 255), (226, 186, 88, 255)
        d.rectangle([W * 0.04, H * 0.1, W * 0.4, H * 0.78], fill=body)
        d.rectangle([0, H * 0.04, W * 0.45, H * 0.12], fill=dark)
        d.rectangle([W * 0.1, H * 0.2, W * 0.32, H * 0.44], fill=(196, 226, 236, 255))
        d.rounded_rectangle([W * 0.36, H * 0.34, W * 0.92, H * 0.76], H * 0.12, fill=body)
        for x in (0.52, 0.7):
            d.rectangle([W * x, H * 0.34, W * (x + 0.02), H * 0.76], fill=gold)
        d.polygon([(W * 0.75, H * 0.36), (W * 0.72, H * 0.08), (W * 0.88, H * 0.08), (W * 0.85, H * 0.36)], fill=dark)
        d.ellipse([W * 0.53, H * 0.24, W * 0.64, H * 0.42], fill=gold)
        d.ellipse([W * 0.88, H * 0.44, W * 0.97, H * 0.58], fill=(255, 238, 170, 255))
        d.rectangle([W * 0.02, H * 0.76, W * 0.95, H * 0.84], fill=dark)
        d.polygon([(W * 0.9, H * 0.78), (W, H * 0.97), (W * 0.86, H * 0.97)], fill=(178, 52, 44, 255))
    return _smooth((w, h), paint)


def _wagon(image, h, color):
    photo = base.print_photo(image, h * 1.05, h * 0.7)
    photo = base.fit_inside(photo, h * 1.3, h * 0.72)
    border = int(h * 0.035)
    w = int(photo.width + border * 4)
    wagon = Image.new("RGBA", (w, int(h)), (0, 0, 0, 0))
    d = ImageDraw.Draw(wagon)
    top = int(h * 0.8 - photo.height - border * 2)
    d.rounded_rectangle([0, top, w - 1, int(h * 0.82)], border * 1.5, fill=color + (255,))
    d.rounded_rectangle([0, top, w - 1, int(h * 0.82)], border * 1.5, outline=tuple(int(c * 0.6) for c in color) + (255,), width=max(2, border // 3))
    d.rectangle([border * 2 - 3, top + border - 3, border * 2 + photo.width + 2, top + border + photo.height + 2], fill=(252, 248, 238, 255))
    wagon.paste(photo, (border * 2, top + border))
    d.rectangle([w * 0.03, h * 0.8, w * 0.97, h * 0.86], fill=(50, 44, 44, 255))
    return wagon


def train(media, W, H, rng, t, config):
    photos = _photos(media, rng, 5, 700)
    if len(photos) < 3:
        return None
    unit = min(W, H)
    canvas = _gradient(W, H, (132, 196, 234), (236, 240, 226)).convert("RGBA")
    d = ImageDraw.Draw(canvas)
    d.ellipse([W * 0.8, H * 0.08, W * 0.8 + unit * 0.13, H * 0.08 + unit * 0.13], fill=(255, 238, 176, 255))
    for _ in range(5):
        x, y, s = rng.uniform(0, 0.9) * W, rng.uniform(0.05, 0.26) * H, unit * rng.uniform(0.08, 0.15)
        for a, b, c in ((0, 0.3, 0.9), (0.5, 0, 1.1), (1.1, 0.25, 0.9)):
            d.ellipse([x + a * s, y + b * s * 0.6, x + (a + c) * s, y + (b + c * 0.62) * s * 0.9], fill=(255, 255, 255, 235))
    for level, color, swing, waves in ((0.44, (150, 190, 196), 0.1, 5), (0.56, (124, 178, 132), 0.06, 7), (0.66, (96, 160, 92), 0.03, 9)):
        phase = rng.uniform(0, 6)
        line = [(x, H * level + math.sin(x / W * waves + phase) * H * swing * 0.6 + math.sin(x / W * waves * 2.3 + phase) * H * swing * 0.25) for x in range(0, W + 10, 10)]
        d.polygon([(0, H), *line, (W, H)], fill=color + (255,))
    for _ in range(26):
        x, y, s = rng.uniform(0, W), rng.uniform(0.62, 0.68) * H, unit * rng.uniform(0.025, 0.05)
        d.rectangle([x - s * 0.1, y, x + s * 0.1, y + s], fill=(110, 78, 52, 255))
        d.ellipse([x - s * 0.7, y - s * 1.3, x + s * 0.7, y + s * 0.3], fill=(66, rng.randint(124, 150), 74, 255))
    height = int(H * 0.27 if W > H else H * 0.18)
    rail = int(H * 0.9)
    d.rectangle([0, rail + height * 0.02, W, rail + height * 0.15], fill=(150, 136, 120, 255))
    for x in range(-10, W + 40, max(24, int(height * 0.18))):
        d.rectangle([x, rail + height * 0.03, x + height * 0.07, rail + height * 0.12], fill=(104, 74, 52, 255))
    d.rectangle([0, rail, W, rail + max(4, height * 0.025)], fill=(92, 96, 104, 255))
    d.rectangle([0, rail + height * 0.15, W, H], fill=(110, 172, 96, 255))
    for _ in range(160):
        x, y = rng.uniform(0, W), rng.uniform(rail + height * 0.2, H)
        r = unit * 0.004
        d.ellipse([x - r, y - r, x + r, y + r], fill=rng.choice([(255, 244, 170, 255), (255, 255, 255, 255), (240, 130, 150, 255), (84, 146, 76, 255)]))
    colors = [(206, 82, 62), (70, 120, 176), (226, 166, 64), (122, 92, 150), (86, 150, 104)]
    wagons = [_wagon(image, height, colors[i % len(colors)]) for i, (_p, image) in enumerate(photos)]
    return {"background": canvas.convert("RGB"), "engine": _locomotive(height), "wagons": wagons, "wheel": _wheel(int(height * 0.24)), "rail": rail, "height": height,
            "smoke": _soft_edges(_smooth((height * 0.4, height * 0.4), lambda dr, s: dr.ellipse([height * 0.03 * s, height * 0.03 * s, height * 0.37 * s, height * 0.37 * s], fill=(252, 252, 252, 150))), height / 60),
            "photos": [p for p, _i in photos]}


def play_train(screen, scene, W, H, rng, seconds):
    background, height, rail = _surface(scene["background"]), scene["height"], scene["rail"]
    wheels = [_surface(scene["wheel"].rotate(-a, resample=Image.BICUBIC)) for a in range(0, 90, 15)]  # un quart de tour suffit : 4 doubles rayons
    wheel, gap = scene["wheel"].width, int(height * 0.08)
    cars, x = [], 0
    for image in [scene["engine"], *scene["wagons"]]:  # roues dessinées à part : elles tournent
        x -= image.width + (gap if cars else 0)
        cars.append((_surface(image), x))
    length, puff = -x, [_surface(scene["smoke"].resize((max(2, int(scene["smoke"].width * k)),) * 2)) for k in (0.4, 0.6, 0.8, 1.0)]
    speed = (W + length) / seconds
    strip = pygame.Rect(0, rail - height, W, height + int(height * 0.03)).clip(screen.get_rect())
    sky_strip = pygame.Rect(0, strip.top - int(height * 0.5), W, int(height * 0.5) + strip.h).clip(screen.get_rect())
    layer, smoke, started, next_puff = pygame.Surface(sky_strip.size).convert(), [], time.time(), 0.0
    while (now := time.time() - started) < seconds:
        front = now * speed
        layer.blit(background, (0, 0), sky_strip)
        top = strip.top - sky_strip.top + (1 if int(now * 6) % 2 else 0)  # petit cahot
        if now > next_puff and front < W + height:
            smoke.append((front - scene["engine"].width * 0.19, now))
            next_puff = now + 0.45
        smoke = [s for s in smoke if now - s[1] < 2.0]
        for sx, born in smoke:
            u = (now - born) / 2.0
            image = puff[min(3, int(u * 4))]
            image.set_alpha(int(255 * (1 - u)))
            layer.blit(image, (sx - u * height * 0.35 - image.get_width() / 2, top + height * 0.08 - u * height * 0.5 - image.get_height() / 2))
        turn = wheels[int(front / (math.pi * wheel) * 4 * len(wheels)) % len(wheels)]
        left, right = W, 0
        for surface, offset in cars:
            cx, w = front + offset, surface.get_width()
            if cx > W or cx + w < 0:
                continue
            layer.blit(surface, (cx, top))
            for k in (0.1, 0.42, 0.68) if surface is cars[0][0] else (0.14, 0.86 - wheel / w):
                layer.blit(turn, (cx + w * k, rail - sky_strip.top - wheel))
            left, right = min(left, cx), max(right, cx + w)
        screen.blit(layer, sky_strip)
        pad = int(speed * 0.4 + height * 0.6)
        area = pygame.Rect(int(left) - pad, sky_strip.top, int(right - left) + 2 * pad, sky_strip.h) if right else sky_strip
        yield [area.clip(sky_strip)] if area.clip(sky_strip).w else []


# --- Visualiseur de musique ---

MUSIC = {"path": None}  # musique de fond locale en cours (donnée par le diaporama) ; Spotify et les radios ne laissent pas lire le son
MUSIC_RATE, WINDOW, BARS = 11025, 1024, 56


def _levels(samples, position, edges):
    """Force de chaque bande de fréquences (0 à 1) à `position` secondes."""
    start = int(position * MUSIC_RATE) % max(1, len(samples) - WINDOW)
    spectrum = np.abs(np.fft.rfft(samples[start:start + WINDOW].astype(np.float32) / 32768 * np.hanning(WINDOW)))
    bands = np.array([spectrum[a:b].max() for a, b in zip(edges[:-1], edges[1:])])
    return np.clip(np.log1p(bands * np.linspace(1, 3.5, len(bands))) / 4.2, 0, 1)


def visualizer(media, W, H, rng, t, config):
    import subprocess
    if not MUSIC["path"]:
        return None
    photos = _photos(media, rng, 1, 900)
    if not photos:
        return None
    sound = subprocess.run(["ffmpeg", "-v", "quiet", "-t", "900", "-i", str(MUSIC["path"]), "-ac", "1", "-ar", str(MUSIC_RATE), "-f", "s16le", "-"],
                           capture_output=True, timeout=120).stdout
    samples = np.frombuffer(sound[:len(sound) // 2 * 2], dtype=np.int16)
    if len(samples) < MUSIC_RATE * 5:
        return None
    unit, image = min(W, H), photos[0][1]
    background = soft_blur(base.cover(image, W, H).convert("RGB"), unit * 0.05)
    background = _vignette(Image.blend(background, Image.new("RGB", (W, H), (6, 6, 16)), 0.66), 0.5).convert("RGBA")
    size = int(unit * 0.44)
    disc = base.cover(image, size, size).convert("RGBA")
    disc.putalpha(_smooth((size, size), lambda d, s: d.ellipse([s, s, (size - 1) * s, (size - 1) * s], fill=(255, 255, 255, 255))).getchannel("A"))
    ring = size + int(unit * 0.02)
    background.alpha_composite(_smooth((ring, ring), lambda d, s: d.ellipse([0, 0, ring * s - 1, ring * s - 1], fill=(246, 246, 250, 255))), ((W - ring) // 2, (H - ring) // 2))
    background.alpha_composite(disc, ((W - size) // 2, (H - size) // 2))
    return {"background": background.convert("RGB"), "samples": samples, "music": MUSIC["path"], "radius": ring / 2 + unit * 0.012, "photos": [photos[0][0]]}


def play_visualizer(screen, scene, W, H, rng, seconds):
    import colorsys
    unit, r0, samples = min(W, H), scene["radius"], scene["samples"]
    background, reach = _surface(scene["background"]), unit * 0.22
    edges = np.unique(np.geomspace(2, WINDOW // 2, BARS // 2 + 1).astype(int))
    count = len(edges) - 1  # graves en bas, aigus en haut, symétrique
    spokes = []
    for i in range(2 * count):
        k = i if i < count else 2 * count - 1 - i
        angle = math.pi / 2 + (i + 0.5) * math.pi / count
        color = tuple(int(c * 255) for c in colorsys.hsv_to_rgb((0.52 + 0.45 * k / count) % 1, 0.62, 1))
        spokes.append((k, math.cos(angle), math.sin(angle), color))
    half, width = int(r0 + reach) + 6, max(3, int(2 * math.pi * r0 / len(spokes) * 0.55))
    area = pygame.Rect(W // 2 - half, H // 2 - half, 2 * half, 2 * half).clip(screen.get_rect())
    shown, started, clock = np.zeros(count), time.time(), pygame.mixer.get_init()
    while time.time() - started < seconds:
        position = pygame.mixer.music.get_pos() / 1000 if clock else time.time() - started
        if MUSIC["path"] != scene["music"] or position < 0:
            return  # la musique a changé ou s'est arrêtée
        shown = np.maximum(_levels(samples, position, edges), shown * 0.8)  # monte d'un coup, redescend en douceur
        screen.blit(background, area, area)
        for k, cos, sin, color in spokes:
            r1 = r0 + reach * max(0.02, shown[k])
            dx, dy = -sin * width / 2, cos * width / 2
            x0, y0, x1, y1 = W / 2 + cos * r0, H / 2 + sin * r0, W / 2 + cos * r1, H / 2 + sin * r1
            pygame.draw.polygon(screen, color, [(x0 - dx, y0 - dy), (x1 - dx, y1 - dy), (x1 + dx, y1 + dy), (x0 + dx, y0 + dy)])
        yield [area]


# --- Duel de photos ---

DUEL_COLORS = ((236, 86, 92), (72, 142, 236))


def guest_qr(size):
    """QR code vers la page des invités, ou None si le cadre n'a pas d'adresse sur le réseau."""
    from utils.boot_screen import _qr
    from utils.platform_info import guest_base_url, local_ip
    ip = local_ip()
    return _qr(f"{guest_base_url(ip)}/upload", size) if ip else None


def _static_path(path):
    """Chemin relatif à static/ (comme dans les réactions), ou None."""
    parts = Path(path).parts
    return "/".join(parts[len(parts) - parts[::-1].index("static"):]) if "static" in parts else None


def duel(media, W, H, rng, t, config):
    photos = [(p, i) for p, i in _photos([m for m in media if _static_path(m)], rng, 8, 1000)]
    pair = next(((a, b) for n, a in enumerate(photos) for b in photos[n + 1:] if (a[1].width > a[1].height) == (b[1].width > b[1].height)), None)
    if pair is None:
        return None
    unit, tall = min(W, H), H > W
    canvas = Image.new("RGB", (W, H))
    halves = ((0, 0, W, H // 2), (0, H // 2, W, H)) if tall else ((0, 0, W // 2, H), (W // 2, 0, W, H))
    for box, color in zip(halves, DUEL_COLORS):
        canvas.paste(_gradient(box[2] - box[0], box[3] - box[1], tuple(int(c * 0.62) for c in color), tuple(int(c * 0.2) for c in color)), box[:2])
    canvas = _vignette(canvas, 0.4).convert("RGBA")
    centers, counters = [], []
    for n, ((_path, image), box) in enumerate(zip(pair, halves)):
        bw, bh = box[2] - box[0], box[3] - box[1]
        photo = base.fit_inside(image, bw * 0.78, bh * (0.54 if tall else 0.6))
        center = (box[0] + bw // 2, box[1] + int(bh * (0.5 if tall and n else 0.44)))
        _paste_with_shadow(canvas, base.framed(photo, max(6, unit // 90)), center)
        centers.append((center[0], center[1] - photo.height // 2))
        counters.append((box[0] + bw // 2, box[1] + int(bh * (0.9 if not tall or n else 0.82))))
    d = ImageDraw.Draw(canvas)
    r = unit * 0.075
    d.ellipse([W / 2 - r, H * (0.5 if tall else 0.4) - r, W / 2 + r, H * (0.5 if tall else 0.4) + r], fill=(250, 246, 236, 255))
    d.text((W / 2, H * (0.5 if tall else 0.4)), "VS", font=_font("PermanentMarker-Regular.ttf", int(r * 0.95)), fill=(40, 34, 44, 255), anchor="mm")
    _shrunk_text(d, t(N_("Votez avec votre téléphone")), (W / 2, H * 0.045), unit * 0.05, W * 0.8, (255, 255, 255, 255))
    qr = guest_qr(int(unit * 0.17))
    if qr is not None:
        x, y = (W - qr.width - int(unit * 0.03), H // 2 - qr.height // 2) if tall else ((W - qr.width) // 2, H - qr.height - int(unit * 0.03))
        canvas.paste(qr.convert("RGB"), (x, y))
    return {"background": canvas.convert("RGB"), "keys": [_static_path(p) for p, _i in pair], "photos": [p for p, _i in pair],
            "tops": centers, "counters": counters, "labels": (t(N_("Gagnante !")), t(N_("Égalité parfaite !")), t(N_("Le vote reste ouvert sur vos téléphones")))}


def _shrunk_text(draw, text, xy, size, width, fill, font="DejaVuSans-Bold.ttf"):
    while draw.textlength(text, font=_font(font, int(size))) > width and size > 10:
        size *= 0.94
    draw.text(xy, text, font=_font(font, int(size)), fill=fill, anchor="mm")


def _label(text, size, color=(255, 255, 255), back=(0, 0, 0, 150)):
    """Étiquette arrondie prête à poser."""
    font = _font("DejaVuSans-Bold.ttf", int(size))
    x0, y0, x1, y1 = font.getbbox(text)
    image = Image.new("RGBA", (int(x1 - x0 + size * 1.4), int(size * 1.7)), (0, 0, 0, 0))
    d = ImageDraw.Draw(image)
    d.rounded_rectangle([0, 0, image.width - 1, image.height - 1], image.height // 2, fill=back)
    d.text((image.width / 2, image.height / 2), text, font=font, fill=color, anchor="mm")
    return image


def play_duel(screen, scene, W, H, rng, seconds):
    from utils import duel as game
    state = game.start(scene["keys"])
    unit, background, sprites = min(W, H), _surface(scene["background"]), None
    sprites, started, last_vote, shown, checked, items = Sprites(screen, background), time.time(), 0.0, None, 0.0, []
    while True:
        now = time.time()
        end = max(started + seconds, min(last_vote + 15, started + 3 * seconds))  # on vote encore : le duel continue
        if now >= end:
            return
        if now - checked >= 0.5:
            checked, fresh = now, game.current()
            if not fresh or fresh["id"] != state["id"]:
                return
            votes, over = game.counts(fresh), end - now < 6
            if votes != (shown or [[0, 0]])[0]:
                last_vote = now
            if (votes, over) != shown:
                shown, items = (votes, over), []
                for (x, y), count, color in zip(scene["counters"], votes, DUEL_COLORS):
                    label = _surface(_label(str(count), unit * 0.06, back=color + (255,)))
                    items.append((label, x - label.get_width() / 2, y - label.get_height() / 2))
                if over:
                    best = game.winner(fresh)
                    text = scene["labels"][0 if best is not None else 1 if sum(votes) else 2]
                    x, y = scene["tops"][best] if best is not None else (W / 2, H * 0.58)
                    label = _surface(_label(text, unit * 0.045, (40, 30, 10), (255, 208, 84, 255)))
                    items.append((label, x - label.get_width() / 2, y - label.get_height() / 2))
                yield sprites.draw(items)
                continue
        yield []


# --- Dessin à plusieurs ---

def board(media, W, H, rng, t, config):
    unit = min(W, H)
    from utils import board as shared
    canvas = Image.new("RGB", (W, H), shared.PAPER)
    d = ImageDraw.Draw(canvas)
    _shrunk_text(d, t(N_("Dessinez tous ensemble avec vos téléphones")), (W / 2, H * 0.03), unit * 0.026, W * 0.7, (150, 150, 160), "DejaVuSans.ttf")
    qr = guest_qr(int(unit * 0.11))
    if qr is not None:
        canvas.paste(qr.convert("RGB"), (W - qr.width - int(unit * 0.015), H - qr.height - int(unit * 0.015)))
    return {"background": canvas, "photos": []}


def play_board(screen, scene, W, H, rng, seconds):
    from utils import board as shared
    unit, started = min(W, H), time.time()
    current = shared.read()[0] if shared.active() else shared.start()  # « Voir » depuis les réglages : tableau neuf
    drawn, pens = 0, [pygame.Color(c) for c in shared.COLORS]
    while shared.active() and time.time() - started < shared.MAX_SECONDS:
        found, strokes = shared.read()
        if found != current:
            return
        dirty = []
        for stroke in strokes[drawn:]:
            size = max(2, int(shared.WIDTHS[stroke["w"]] * unit))
            points = [(int(x * W), int(y * H)) for x, y in stroke["p"]]
            for a, b in zip(points, points[1:] or points):
                steps = max(1, int(math.dist(a, b) / max(1, size / 4)))
                for k in range(steps + 1):  # pinceau rond posé tout le long : traits lisses, sans angles cassés
                    pygame.draw.circle(screen, pens[stroke["c"]], (a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps), size / 2)
            xs, ys = [p[0] for p in points], [p[1] for p in points]
            dirty.append(pygame.Rect(min(xs) - size, min(ys) - size, max(xs) - min(xs) + 2 * size, max(ys) - min(ys) + 2 * size).clip(screen.get_rect()))
        drawn = len(strokes)
        yield dirty


# --- Folioscope (rafale de photos) ---

def flipbook(media, W, H, rng, t, config):
    from utils.story_scenes import bursts, spread
    runs = bursts(media)
    rng.shuffle(runs)
    unit = min(W, H)
    for run in runs:
        pages = [(p, base.load_photo(p, int(max(W, H) * 0.7))) for p in spread(run, 12)]
        pages = [(p, i) for p, i in pages if i is not None]
        if len(pages) < 3 or len({i.width > i.height for _p, i in pages}) > 1:
            continue
        canvas = _vignette(_textured(_gradient(W, H, (104, 74, 52), (62, 42, 30)), rng, 10), 0.4).convert("RGBA")
        photo = base.fit_inside(pages[0][1], W * 0.76, H * 0.72)
        bw, bh = photo.width + int(unit * 0.07), photo.height + int(unit * 0.12)
        x, y = (W - bw) // 2, int(H * 0.53 - bh / 2)
        d = ImageDraw.Draw(canvas)
        for k in range(9, 0, -1):  # pages du carnet, l'une sous l'autre
            d.rectangle([x + k * 2, y + k * 2, x + bw + k * 2, y + bh + k * 2], fill=(252, 249, 240, 255) if k % 2 else (214, 206, 190, 255))
        d.rectangle([x, y, x + bw, y + bh], fill=(253, 250, 242, 255))
        _shrunk_text(d, t(N_("Le petit film d'un instant")), (W / 2, H * 0.06), unit * 0.06, W * 0.9, (255, 236, 200), "PermanentMarker-Regular.ttf")
        frames = [base.cover(i, photo.width, photo.height) for _p, i in pages]
        corner = (x + (bw - photo.width) // 2, y + int(unit * 0.035))
        canvas.paste(frames[0], corner)
        return {"background": canvas.convert("RGB"), "frames": frames, "corner": corner, "photos": [p for p, _i in pages]}
    return None


def play_flipbook(screen, scene, W, H, rng, seconds):
    frames, started, shown = [_surface(f) for f in scene["frames"]], time.time(), None
    area, count = pygame.Rect(scene["corner"], frames[0].get_size()), len(frames)
    while (now := time.time() - started) < seconds:
        step = int(now * 6) % (count + 3)  # une courte pause sur la dernière page, puis on recommence
        number = min(step, count - 1)
        if number != shown:
            screen.blit(frames[number], area)
            shown = number
            yield [area]
        else:
            yield []


# --- Avant / maintenant ---

def _around(image, box, width, height):
    """Cadrage : autour du visage (buste), sinon l'image entière recadrée."""
    if box is None:
        return base.cover(image, width, height)
    x, y, w, h = box[0] * image.width, box[1] * image.height, box[2] * image.width, box[3] * image.height
    ch = min(image.height, h * 3.4, image.width * height / width)
    cw = ch * width / height
    left = min(image.width - cw, max(0, x + w / 2 - cw / 2))
    top = min(image.height - ch, max(0, y + h / 2 - ch * 0.42))
    return image.crop((int(left), int(top), int(left + cw), int(top + ch))).resize((int(width), int(height)), Image.LANCZOS)


def then_now(media, W, H, rng, t, config):
    from utils.story_scenes import then_now_pairs
    pairs = then_now_pairs(media, t)
    rng.shuffle(pairs)
    unit = min(W, H)
    for before, after, title in pairs:
        images = [base.load_photo(side[0], 1600) for side in (before, after)]
        if None in images:
            continue
        views = []
        for (_path, box, label), image, left in zip((before, after), images, (True, False)):
            view = _around(image, box, W, H).convert("RGBA")
            tag = _label(label, unit * 0.045)
            view.alpha_composite(tag, (int(unit * 0.03) if left else W - tag.width - int(unit * 0.03), H - tag.height - int(unit * 0.03)))
            head = _label(title, unit * 0.038)
            view.alpha_composite(head, ((W - head.width) // 2, int(unit * 0.03)))
            views.append(view.convert("RGB"))
        return {"background": views[0], "after": views[1], "photos": [before[0], after[0]]}
    return None


def play_then_now(screen, scene, W, H, rng, seconds):
    before, after, started = _surface(scene["background"]), _surface(scene["after"]), time.time()
    line, edge = max(4, min(W, H) // 200), W
    while (now := time.time() - started) < seconds:
        u = min(1.0, max(0.0, (now - 2) / (seconds - 7)))  # un aller, un retour, puis on reste sur maintenant
        place = 0.5 + 0.5 * math.cos(3 * math.pi * u)
        x = int(W * place)
        if x == edge:
            yield []
            continue
        left, right = max(0, min(x, edge) - line), min(W, max(x, edge) + line)
        if x > left:
            screen.blit(before, (left, 0), (left, 0, x - left, H))
        if right > x:
            screen.blit(after, (x, 0), (x, 0, right - x, H))
        if 0 < x < W:
            pygame.draw.rect(screen, (255, 255, 255), (x - line // 2, 0, line, H))
        edge = x
        yield [pygame.Rect(left, 0, right - left, H)]


# --- Photo en relief ---

CUT_SIDE = 400  # découpe calculée sur une petite copie


def cut_out(image, faces):
    """Masque (image L) des personnes, à partir de leurs visages ; None si la découpe n'est pas nette."""
    import cv2
    small = image.convert("RGB").copy()
    small.thumbnail((CUT_SIDE, CUT_SIDE))
    w, h = small.size
    marks = np.full((h, w), cv2.GC_BGD, np.uint8)
    sure = np.zeros((h, w), np.uint8)
    for x, y, fw, fh in faces:
        cx, fw, fh, top = (x + fw / 2) * w, fw * w, fh * h, y * h
        body = np.array([[cx - fw * 0.95, top - fh * 0.55], [cx + fw * 0.95, top - fh * 0.55], [cx + fw * 1.1, top + fh * 1.1],
                         [cx + fw * 2.4, top + fh * 1.9], [cx + fw * 2.6, h], [cx - fw * 2.6, h], [cx - fw * 2.4, top + fh * 1.9], [cx - fw * 1.1, top + fh * 1.1]])
        cv2.fillPoly(marks, [body.astype(np.int32)], cv2.GC_PR_FGD)
        cv2.ellipse(sure, (int(cx), int(top + fh * 0.36)), (max(1, int(fw * 0.57)), max(1, int(fh * 0.6))), 0, 0, 360, 1, -1)
        cv2.rectangle(sure, (int(cx - fw * 0.5), int(top + fh * 1.5)), (int(cx + fw * 0.5), h), 1, -1)
    marks[sure > 0] = cv2.GC_FGD
    cv2.grabCut(np.asarray(small)[:, :, ::-1].copy(), marks, None, np.zeros((1, 65)), np.zeros((1, 65)), 4, cv2.GC_INIT_WITH_MASK)
    found = np.isin(marks, (cv2.GC_FGD, cv2.GC_PR_FGD)).astype(np.uint8)
    found = cv2.morphologyEx(found, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    count, labels, _stats, _centers = cv2.connectedComponentsWithStats(found)  # seulement ce qui tient à un visage
    kept = np.zeros_like(found)
    for label in range(1, count):
        if sure[labels == label].any():
            kept[labels == label] = 1
    if not 0.06 <= kept.mean() <= 0.62:
        return None
    return Image.fromarray(cv2.GaussianBlur(kept * 255, (0, 0), 1.1))


def relief_layers(image, faces, W, H):
    """(décor sans les personnes, personnes détourées), un peu plus grands que l'écran."""
    import cv2
    mask = cut_out(image, faces)
    if mask is None:
        return None
    small = image.convert("RGB").resize(mask.size)
    hole = cv2.dilate((np.asarray(mask) > 20).astype(np.uint8), np.ones((13, 13), np.uint8))
    filled = Image.fromarray(cv2.inpaint(np.asarray(small).copy(), hole, 5, cv2.INPAINT_TELEA)).filter(ImageFilter.GaussianBlur(1))
    size = (int(W * (1 + 2 * RELIEF)) + 2, int(H * (1 + 2 * RELIEF)) + 2)
    left, top, right, bottom = _cover_box(image, size, faces)

    def view(picture):
        kx, ky = picture.width / image.width, picture.height / image.height
        return picture.resize(size, Image.BICUBIC, box=(max(0, left * kx), max(0, top * ky), min(picture.width, right * kx), min(picture.height, bottom * ky)))
    back, alpha = view(image), view(mask)  # le moins de grandes images à la fois : le Pi 3 a peu de mémoire
    box = alpha.getbbox()
    people = back.crop(box).convert("RGBA")
    people.putalpha(alpha.crop(box))
    del alpha
    back.paste(view(filled), (0, 0), view(Image.fromarray(hole * 255).filter(ImageFilter.GaussianBlur(2))))
    return back, people, box[:2]


def _cover_box(image, size, faces):
    from utils import faces as smart
    k = min(image.width / size[0], image.height / size[1])
    w, h = size[0] * k, size[1] * k
    left, top = smart.window(image.width, image.height, int(w), int(h), faces)
    return left, top, left + w, top + h


RELIEF = 0.014  # amplitude du mouvement, en proportion de l'écran


def relief(media, W, H, rng, t, config):
    from utils import faces as smart
    for path in rng.sample(media, min(14, len(media))):
        image = base.load_photo(path, 1600)
        if image is None or (image.width > image.height) != (W > H):
            continue
        faces = smart.for_file(path, image)
        if len(faces) not in (1, 2) or faces[0][3] > 0.5 or faces[-1][3] < 0.12:  # une ou deux personnes, assez proches
            continue
        layers = relief_layers(image, faces, W, H)
        if layers is None:
            continue
        del image
        back, people, place = layers
        scene = {"back": back, "people": people, "place": place, "photos": [path]}
        mx, my = (back.width - W) // 2, (back.height - H) // 2
        first = back.crop((mx, my, mx + W, my + H)).convert("RGB")
        first.paste(people, (place[0] - mx, place[1] - my), people)
        return dict(scene, background=first)
    return None


def play_relief(screen, scene, W, H, rng, seconds):
    back, people, (px, py) = _surface(scene["back"]), _surface(scene["people"]), scene["place"]
    mx, my = (back.get_width() - W) // 2, (back.get_height() - H) // 2
    started, last = time.time(), None
    while (now := time.time() - started) < seconds:
        angle = 2 * math.pi * now / 9
        dx, dy = math.sin(angle) * mx, (1 - math.cos(angle)) * my * 0.35
        place = (round(dx), round(dy))
        if place == last:
            yield []
            continue
        last = place
        screen.blit(back, (-mx - place[0], -my - place[1]))  # le décor et les personnes glissent en sens contraire
        screen.blit(people, (px - mx + round(dx * 0.55), py - my + round(dy * 0.4)))
        yield [screen.get_rect()]


SCENES = {"aquarium": (aquarium, play_aquarium, 30), "fireplace": (fireplace, play_fireplace, 30), "window": (window, play_window, 25),
          "stars": (stars, play_stars, 30), "train": (train, play_train, 24), "visualizer": (visualizer, play_visualizer, 30),
          "duel": (duel, play_duel, 40), "board": (board, play_board, 60),
          "flipbook": (flipbook, play_flipbook, 15), "then_now": (then_now, play_then_now, 22), "relief": (relief, play_relief, 18)}


def prepare(name, media, W, H, rng, t, config, asked=False):
    """Scène prête à jouer, ou None (pas assez de photos, il fait jour pour les étoiles...)."""
    scene = SCENES[name][0](media, W, H, rng, t, config, **({"asked": asked} if name == "stars" else {}))
    if scene is None:
        return None
    scene["name"] = name
    if name == "window":
        scene["first"] = _window_first(scene)
    elif name == "aquarium":
        scene["first"] = scene["background"].copy()
        for image, x, y in _aquarium_items(scene, 0, W, H):
            scene["first"].paste(image, (int(x), int(y)), image)
    else:
        scene["first"] = scene["background"]
    return scene


def play(scene, screen, W, H, show_regions, keep_going, rng=None, seconds=None):
    """Joue la scène (boucle commune : slideshow/reveals.run) ; renvoie les images par seconde."""
    from slideshow import reveals
    _prepare, player, length = SCENES[scene["name"]]
    screen.blit(_surface(scene["first"]), (0, 0))
    pygame.display.flip()
    return reveals.run(player(screen, scene, W, H, rng or random.Random(), seconds or length), show_regions, keep_going, 15)
