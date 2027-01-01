"""
Petites touches vivantes sur une photo fixe : le fond flou qui dérive lentement de chaque côté d'une photo en hauteur,
et l'animal du cadre, qui pointe le bout de son nez de temps en temps et saute de joie à chaque ❤️.

`Alive.step()` s'appelle dans la boucle d'affichage, comme les GIF : il dessine ce qui a changé et donne les zones à
envoyer à l'écran. L'heure, la météo et les légendes restent par-dessus le fond qui bouge.
"""
import math
import random
import re
import time
from datetime import datetime
from pathlib import Path

import pygame
from PIL import Image, ImageChops, ImageDraw

from utils import surprises

DRIFT = 1.16  # agrandissement du fond flou : la marge dans laquelle il dérive
PERIOD = 100.0  # secondes pour un aller-retour
BAND_FPS = 3  # assez pour un flou qui glisse de un ou deux points par seconde, et léger pour un Raspberry Pi 3
FADE = 1.5
PET_CHANCE = 0.3  # une photo sur trois environ


def photo_box(path):
    """(x, y, largeur, hauteur) de la photo nette dans l'image préparée (noté à la préparation), ou None."""
    try:
        with Image.open(path) as image:
            comment = image.getexif().get_ifd(0x8769).get(0x9286) or b""
        text = comment.decode("latin-1") if isinstance(comment, bytes) else str(comment)
        found = re.search(r"pimmich_bbox:(-?\d+),(-?\d+),(\d+),(\d+)", text)
        return tuple(int(v) for v in found.groups()) if found else None
    except (OSError, ValueError, AttributeError):
        return None


# --- L'animal (un petit chat), dessiné une fois par posture ---

def _cat(size, pose):
    """Chat assis vu de face ; `pose` : calm, blink, happy, sleep."""
    scale = 3
    big = Image.new("RGBA", (size * scale, size * scale), (0, 0, 0, 0))
    d, u = ImageDraw.Draw(big), size * scale / 100
    fur, dark, cream, line = (238, 160, 84, 255), (206, 122, 56, 255), (255, 240, 220, 255), (74, 46, 34, 255)

    def ellipse(x0, y0, x1, y1, fill):
        d.ellipse([x0 * u, y0 * u, x1 * u, y1 * u], fill=fill)

    def arc(x0, y0, x1, y1, a, b, width=2.2):
        d.arc([x0 * u, y0 * u, x1 * u, y1 * u], a, b, fill=line, width=max(1, int(width * u)))
    low = 8 if pose == "sleep" else 0
    ellipse(22, 52, 78, 112, fur)
    ellipse(34, 62, 66, 112, cream)
    for x in (30, 56):
        ellipse(x, 88, x + 15, 101, cream)
    for side in (-1, 1):  # oreilles
        d.polygon([((50 + side * 31) * u, (6 + low) * u), ((50 + side * 9) * u, (20 + low) * u), ((50 + side * 33) * u, (38 + low) * u)], fill=fur)
        d.polygon([((50 + side * 28) * u, (13 + low) * u), ((50 + side * 15) * u, (21 + low) * u), ((50 + side * 29) * u, (32 + low) * u)], fill=(246, 178, 168, 255))
    ellipse(15, 14 + low, 85, 68 + low, fur)
    for x in (43, 50, 57):  # rayures
        d.line([x * u, (15 + low) * u, x * u, (25 + low) * u], fill=dark, width=int(3 * u))
    ellipse(34, 42 + low, 66, 64 + low, cream)
    for side in (-1, 1):
        x = 50 + side * 17
        if pose == "calm":
            ellipse(x - 5.5, 33 + low, x + 5.5, 46 + low, line)
            ellipse(x - 2.5, 35 + low, x + 1.5, 39 + low, (255, 255, 255, 255))
        elif pose == "happy":
            arc(x - 6, 35 + low, x + 6, 48 + low, 200, 340, 2.8)
        else:
            arc(x - 6, 32 + low, x + 6, 43 + low, 20, 160, 2.4)
        ellipse(50 + side * 25 - 5, 46 + low, 50 + side * 25 + 5, 53 + low, (244, 138, 104, 255))
        for k in (0, 1):
            d.line([(50 + side * 20) * u, (50 + k * 4 + low) * u, (50 + side * 40) * u, (47 + k * 8 + low) * u], fill=(255, 250, 240, 220), width=max(1, int(1.1 * u)))
    d.polygon([(46 * u, (46 + low) * u), (54 * u, (46 + low) * u), (50 * u, (51 + low) * u)], fill=(226, 110, 110, 255))
    if pose == "happy":
        d.pieslice([43 * u, (47 + low) * u, 57 * u, (61 + low) * u], 0, 180, fill=(190, 70, 74, 255))
    else:
        arc(42, 47 + low, 50, 55 + low, 10, 170)
        arc(50, 47 + low, 58, 55 + low, 10, 170)
    return big.resize((size, size), Image.LANCZOS)


def _heart(size, color=(236, 64, 92)):
    big = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
    d, u = ImageDraw.Draw(big), size * 4
    d.ellipse([u * 0.06, u * 0.12, u * 0.54, u * 0.58], fill=color + (255,))
    d.ellipse([u * 0.46, u * 0.12, u * 0.94, u * 0.58], fill=color + (255,))
    d.polygon([(u * 0.1, u * 0.45), (u * 0.9, u * 0.45), (u * 0.5, u * 0.92)], fill=color + (255,))
    return big.resize((size, size), Image.LANCZOS)


def _surface(image):
    surface = pygame.image.frombytes(image.tobytes(), image.size, image.mode)
    return surface.convert_alpha() if image.mode == "RGBA" else surface.convert()


_sprites = {}  # {taille: postures et cœur}, dessinés une fois


def _pet_sprites(size):
    if size not in _sprites:
        _sprites.clear()
        _sprites[size] = {**{pose: _surface(_cat(size, pose)) for pose in ("calm", "blink", "happy", "sleep")}, "heart": _surface(_heart(max(10, size // 5)))}
    return _sprites[size]


class Alive:
    def __init__(self, path, base_surface, pil_image, config, rng=None, now=None):
        self.base, self.size, self.rng = base_surface, base_surface.get_size(), rng or random.Random()
        self.started = now or time.time()
        self.bands, self.patches, self.bands_due = [], None, 0.0
        self.pet, self.under, self.shown = None, None, None
        W, H = self.size
        prepared = "prepared" in Path(str(path or "")).parts  # pas sur les messages ni les écrans composés
        if prepared and surprises.enabled(config, "backdrop") and pil_image.size == self.size:
            self._find_bands(path, pil_image)
        self.wanted = prepared and surprises.enabled(config, "pet")
        if self.wanted:
            size = int(min(W, H) * 0.17)
            self.pet = {"size": size, "until": 0.0, "from": None, "happy": 0.0, "hearts": [], "checked": 0.0, "since": self.started,
                        "blink": self.started + 2, "box": None}
            if self.rng.random() < PET_CHANCE:
                self.pet.update({"from": self.started + 1.0, "until": self.started + 7.5})

    def _find_bands(self, path, image):
        box, (W, H) = photo_box(path), self.size
        if not box or box[0] < W * 0.04 or box[0] + box[2] > W or box[3] < H * 0.9:
            return
        for x, width, way in ((0, box[0], 1), (box[0] + box[2], W - box[0] - box[2], -1)):
            strip = image.crop((x, 0, x + width, H))
            large = strip.resize((int(width * DRIFT), int(H * DRIFT)), Image.BILINEAR)
            self.bands.append({"box": pygame.Rect(x, 0, width, H), "image": _surface(large), "way": way, "at": None})

    def set_overlay(self, screen):
        """À appeler quand l'écran vient d'être redessiné : retient l'habillage posé sur les bandes (heure, légende...)."""
        self.under, self.shown, self.patches, self.bands_due = None, None, [], 0.0
        for band in self.bands:
            band["at"] = None
            drawn, plain = (Image.frombytes("RGB", band["box"].size, pygame.image.tobytes(s.subsurface(band["box"]), "RGB")) for s in (screen, self.base))
            mask = ImageChops.difference(drawn, plain).convert("L").point(lambda v: 255 if v > 2 else 0)
            zone = mask.getbbox()
            if zone is None:
                self.patches.append(None)
                continue
            drawn.putalpha(mask)
            self.patches.append((_surface(drawn.crop(zone)), zone[:2]))
        if self.pet:
            self.pet["box"] = self._pet_place(screen)

    def _pet_place(self, screen):
        """Coin du bas libre (sans heure ni légende), sinon None : l'animal ne cache jamais l'habillage."""
        W, H = self.size
        size = self.pet["size"]
        for x in (int(W * 0.03), W - int(W * 0.03) - size):
            box = pygame.Rect(x, H - int(size * 1.6), size, int(size * 1.6))
            drawn, plain = (Image.frombytes("RGB", box.size, pygame.image.tobytes(s.subsurface(box), "RGB")) for s in (screen, self.base))
            if ImageChops.difference(drawn, plain).convert("L").point(lambda v: 255 if v > 12 else 0).getbbox() is None:
                return box
        return None

    def step(self, screen, now=None):
        """Zones redessinées et délai avant la prochaine étape."""
        now = now or time.time()
        if self.patches is None:
            self.set_overlay(screen)
        moves = []
        if now >= self.bands_due:
            moves = [(b, p, at) for b, p in zip(self.bands, self.patches) if (at := self._offset(b, now)) != b["at"]]
            self.bands_due = now + 1 / BAND_FPS
        frame = self._pet_frame(now)
        if not moves and frame == self.shown:
            return [], 0.1
        rects = []
        if self.under is not None:  # retire l'animal avant de redessiner dessous
            screen.blit(self.under, self.pet["box"])
            rects.append(self.pet["box"])
            self.under = None
        for band, patch, at in moves:
            self._draw_band(screen, band, patch, at)
            rects.append(band["box"])
        self.shown = frame
        if frame:
            self.under = screen.subsurface(self.pet["box"]).copy()
            self._draw_pet(screen, frame)
            rects.append(self.pet["box"])
        merged = []
        for rect in rects:
            while (hit := rect.collidelist(merged)) >= 0:
                rect = rect.union(merged.pop(hit))
            merged.append(rect)
        return merged, 0.07 if frame else 0.1

    def _offset(self, band, now):
        """Position (x, y, fondu) du fond agrandi ; au début, le fond fixe se fond dans celui qui bouge."""
        age = now - self.started
        w, h = band["box"].size
        room_x, room_y = band["image"].get_width() - w, band["image"].get_height() - h
        turn = 2 * math.pi * age / PERIOD
        return (int(room_x * (0.5 + 0.5 * band["way"] * math.sin(turn))), int(room_y * (0.5 - 0.5 * band["way"] * math.sin(turn * 0.7))),
                min(8, int(age / FADE * 8)))

    def _draw_band(self, screen, band, patch, at):
        x, y, fade = at
        area = pygame.Rect(x, y, *band["box"].size)
        if fade < 8:
            screen.blit(self.base, band["box"], band["box"])
            band["image"].set_alpha(fade * 32)
        else:
            band["image"].set_alpha(None)
        screen.blit(band["image"], band["box"], area)
        if patch:
            screen.blit(patch[0], (band["box"].x + patch[1][0], band["box"].y + patch[1][1]))
        band["at"] = at

    def _pet_frame(self, now):
        """Ce que fait l'animal : (posture, hauteur visible, cœurs) ; None s'il est caché."""
        pet = self.pet
        if not pet or not pet["box"]:
            return None
        if now - pet["checked"] > 0.5:  # un ❤️ vient d'arriver, sur n'importe quelle photo
            from utils import reactions
            pet["checked"] = now
            event = reactions.latest_event(pet["since"])
            if event:
                pet["since"] = event["at"]
                hidden = pet["from"] is None or now > pet["until"] or now < pet["from"]
                pet.update({"from": now if hidden else pet["from"], "until": now + 6, "happy": now + 5,
                            "hearts": [(now + 0.35 * i, self.rng.uniform(0.15, 0.75), self.rng.uniform(0, 6)) for i in range(7)]})
        if pet["from"] is None or not pet["from"] <= now <= pet["until"]:
            return None
        up = min(1.0, (now - pet["from"]) / 0.6, (pet["until"] - now) / 0.6)
        up = 1 - (1 - max(0.0, up)) ** 2
        hour = datetime.fromtimestamp(now).hour
        if now < pet["happy"]:
            pose, jump = "happy", abs(math.sin((now - pet["from"]) * 6)) * 0.14
        elif hour >= 22 or hour < 7:
            pose, jump = "sleep", 0.0
        else:
            if now > pet["blink"] + 0.16:
                pet["blink"] = now + self.rng.uniform(1.5, 3.5)
            pose, jump = "blink" if now >= pet["blink"] else "calm", 0.0
        lift = int(pet["size"] * (0.94 * up + jump * up))
        hearts = tuple((int(pet["size"] * (x + 0.06 * math.sin((now - at) * 4 + phase))), int(pet["size"] * (0.75 - 0.72 * (now - at) / 1.6)))
                       for at, x, phase in pet["hearts"] if 0 <= now - at < 1.6)
        return pose, lift, hearts

    def _draw_pet(self, screen, frame):
        pose, lift, hearts = frame
        box, sprites = self.pet["box"], _pet_sprites(self.pet["size"])
        screen.set_clip(box)
        screen.blit(sprites[pose], (box.x, box.bottom - lift))
        for x, y in hearts:
            screen.blit(sprites["heart"], (box.x + x, box.y + y))
        screen.set_clip(None)
