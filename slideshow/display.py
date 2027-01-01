"""
Affichage : baisse de luminosité du soir (à chaque image), battement de cœur, GIF animés rejoués par-dessus l'image.
"""
import logging
import math
import os
import threading
from datetime import datetime
from pathlib import Path

import pygame
from PIL import Image, ImageChops

from utils import animated
from utils.config_manager import load_config

logger = logging.getLogger("pimmich.slideshow")
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PREPARED_BASE_DIR = Path(BASE_DIR) / "static" / "prepared"


# New function to perform a transition between two images
def _heartbeat(grace=0):
    """Le diaporama est vivant (surveillance : il est relancé s'il se fige)."""
    try:
        from utils import reliability
        reliability.beat(grace)
    except Exception:
        pass


# --- Luminosité du soir : les photos sont assombries au moment de l'affichage (tous écrans HDMI) ---
_DIM = {"level": 1.0, "tint": (1.0, 1.0, 1.0)}  # `tint` : teinte selon l'heure (utils/surprises.py)


_raw_flip = pygame.display.flip


def _light():
    """Couleur qui multiplie l'image (baisse du soir et teinte selon l'heure), None si rien à changer."""
    color = tuple(int(255 * _DIM["level"] * c) for c in _DIM["tint"])
    return None if min(color) >= 252 else color


def _dimmed_flip(*args):
    _heartbeat()
    color = _light()
    screen = pygame.display.get_surface()
    if color is None or screen is None:
        return _raw_flip()
    backup = screen.copy()  # l'image n'est assombrie ou teintée qu'à l'écran : les dessins suivants partent de l'original
    screen.fill(color, special_flags=pygame.BLEND_RGB_MULT)
    _raw_flip()
    screen.blit(backup, (0, 0))


pygame.display.flip = _dimmed_flip


def update_brightness(config):
    """Luminosité du moment (baisse du soir), d'après l'heure ou le coucher du soleil."""
    try:
        from utils import night, sky
        sunset = sky.today(config).get("sunset") if config.get("dim_start") == "sunset" else None
        _DIM["level"] = night.brightness(config, sunset=sunset)
        from utils import surprises
        if surprises.enabled(config, "daylight"):
            sun = sky.today(config)
            _DIM["tint"] = surprises.daylight_tint(config, datetime.now(), sun.get("sunrise"), sun.get("sunset"))
        else:
            _DIM["tint"] = (1.0, 1.0, 1.0)
    except Exception as e:
        logger.debug(f"Luminosité du soir : {e}")
        _DIM.update(level=1.0, tint=(1.0, 1.0, 1.0))
    return _DIM["level"]


class GifPlayer:
    """
    Rejoue les GIF animés d'une image affichée (photo seule ou composition, voir utils/animated.py) par-dessus
    l'image fixe : seules les zones des GIF sont redessinées, l'horloge et la météo restent par-dessus.
    Les images sont décodées en arrière-plan (la photo reste fixe le temps de les préparer).
    """
    BUDGET = 48 * 1024 * 1024  # mémoire des images décodées : selon le profil matériel (le Raspberry Pi 3 n'a que 1 Go)

    def __init__(self, display_path, base_surface, pil_image):
        from utils import hardware_profile
        self.budget = hardware_profile.value(load_config(), "gif_budget_mb") * 1024 * 1024
        self.base = base_surface
        self.tracks = []
        self.ready = False
        self.patches = None
        items = animated.read(display_path) if display_path else []
        self.expected = bool(items) and pil_image.size == base_surface.get_size()
        if self.expected:
            threading.Thread(target=self._load, args=(items, pil_image.copy()), daemon=True, name="gif").start()
        else:
            self.ready = True

    def _load(self, items, pil_image):
        try:
            items = [item for item in items if animated.matches(item, pil_image)]
            total = sum(item["box"][2] * item["box"][3] * 4 * min(animated.MAX_FRAMES, animated.frame_count(item["gif"])) for item in items)
            scale = min(1.0, math.sqrt(self.budget / total)) if total else 1.0
            tracks = []
            for item in items:
                images = animated.frames(item, scale)
                if len(images) < 2:
                    continue
                mode = "RGBA" if item.get("mask") else "RGB"
                surfaces = [[pygame.image.frombytes(image.tobytes(), image.size, mode), duration, False] for image, duration in images]
                box = pygame.Rect(item["box"])
                tracks.append({"box": box, "frames": surfaces, "index": 0, "due": 0.0, "alpha": mode == "RGBA",
                               "clip": box.clip(self.base.get_rect())})
            self.tracks = [t for t in tracks if t["clip"].width and t["clip"].height]
            if self.tracks:
                logger.info(f"[GIF] {len(self.tracks)} animation(s), {sum(len(t['frames']) for t in self.tracks)} images (échelle {scale:.2f})")
        except Exception as e:
            logger.warning(f"[GIF] Animation impossible : {e}")
            self.tracks = []
        self.ready = True

    def set_overlay(self, screen):
        """Ce que l'habillage (heure, météo, icônes) dessine sur les zones des GIF : redessiné par-dessus chaque image."""
        if not self.ready:
            self.patches = None  # calculé à la première image, d'après l'écran à ce moment-là
            return
        self.patches = []
        for track in self.tracks:
            clip = track["clip"]
            drawn = Image.frombytes("RGB", clip.size, pygame.image.tobytes(screen.subsurface(clip), "RGB"))
            plain = Image.frombytes("RGB", clip.size, pygame.image.tobytes(self.base.subsurface(clip), "RGB"))
            mask = ImageChops.difference(drawn, plain).convert("L").point(lambda v: 255 if v > 2 else 0)
            if mask.getbbox() is None:
                self.patches.append(None)
                continue
            drawn.putalpha(mask)
            self.patches.append(pygame.image.frombytes(drawn.tobytes(), drawn.size, "RGBA"))

    def step(self, screen, now):
        """Avance les GIF dont l'image suivante est due ; retourne les zones redessinées et le délai avant la suivante."""
        if not self.ready or not self.tracks:
            return [], 0.1
        if self.patches is None:
            self.set_overlay(screen)
        rects = []
        for number, track in enumerate(self.tracks):
            if now < track["due"]:
                continue
            frame = track["frames"][track["index"]]
            if not frame[2]:  # conversion au format de l'écran (blits rapides), une fois par image
                frame[0] = frame[0].convert_alpha() if track["alpha"] else frame[0].convert()
                frame[2] = True
            surface = frame[0]
            if surface.get_size() != track["box"].size:
                surface = pygame.transform.smoothscale(surface, track["box"].size)
            clip = track["clip"]
            screen.blit(self.base, clip.topleft, clip)
            screen.blit(surface, track["box"].topleft)
            patch = self.patches[number]
            if patch is not None:
                screen.blit(patch, clip.topleft)
            track["due"] = max(track["due"] + frame[1], now) if track["due"] else now + frame[1]
            track["index"] = (track["index"] + 1) % len(track["frames"])
            rects.append(clip)
        wait = max(0.0, min(t["due"] for t in self.tracks) - now)
        return rects, min(0.1, wait)


def show_regions(screen, rects):
    """Affiche seulement ces zones (avec la baisse de luminosité du soir), sans redessiner tout l'écran."""
    if not rects:
        return
    _heartbeat()
    color = _light()
    if color is None:
        pygame.display.update(rects)
        return
    rects = [pygame.Rect(r) for r in rects]
    if len(rects) > 1:  # zones qui se chevauchent : assombries une seule fois
        rects = [rects[0].unionall(rects[1:])] if any(r.collidelist(rects[i + 1:]) >= 0 for i, r in enumerate(rects)) else rects
    backups = [(rect, screen.subsurface(rect).copy()) for rect in rects]
    for rect in rects:
        screen.fill(color, rect, special_flags=pygame.BLEND_RGB_MULT)
    pygame.display.update(rects)
    for rect, backup in backups:  # l'image n'est assombrie qu'à l'écran
        screen.blit(backup, rect.topleft)


def desktop_screen(config):
    """Numéro de l'écran choisi (édition ordinateur), borné aux écrans branchés."""
    try:
        count = len(pygame.display.get_desktop_sizes())
    except (AttributeError, pygame.error):
        count = 1
    try:
        index = int(config.get("desktop_display", 0))
    except (TypeError, ValueError):
        index = 0
    return max(0, min(index, count - 1))


def open_screen(config, width=None, height=None):
    """
    Ouvre l'écran du diaporama : plein écran sur le Raspberry Pi ; sur un ordinateur, l'écran choisi au lancement
    (portable, télé, vidéoprojecteur), en plein écran ou dans une fenêtre (réglage « desktop_windowed »).
    Retourne (écran, largeur, hauteur).
    """
    from utils.platform_info import desktop
    if desktop():
        index = desktop_screen(config)
        try:
            width, height = pygame.display.get_desktop_sizes()[index]
        except (AttributeError, IndexError, pygame.error):
            info = pygame.display.Info()
            width, height = info.current_w or 1920, info.current_h or 1080
        pygame.display.set_caption(config.get("party", {}).get("name") or "Pimmich")
        if config.get("desktop_windowed"):
            width, height = int(width * 0.7) // 2 * 2, int(height * 0.7) // 2 * 2
            screen = pygame.display.set_mode((width, height), 0, display=index)
        else:
            screen = pygame.display.set_mode((width, height), pygame.FULLSCREEN, display=index)
        return screen, width, height
    if not width or not height:
        info = pygame.display.Info()
        width, height = info.current_w or 1920, info.current_h or 1080
    return pygame.display.set_mode((width, height), pygame.FULLSCREEN), width, height


class KenBurns:
    """
    Effet « Ken Burns » : pendant l'affichage, la photo grandit (ou recule) lentement en glissant vers les visages.
    `faces` : visages en coordonnées relatives (x, y, largeur, hauteur), voir utils/faces.py ; sans visage, le
    mouvement va vers le haut du centre (là où sont souvent les sujets).
    """

    def __init__(self, size, zoom=1.15, faces=(), rng=None, zoom_in=None):
        import random
        rng = rng or random.Random()
        self.width, self.height = size
        self.zoom = max(1.02, float(zoom))
        if faces:
            left = min(f[0] for f in faces)
            top = min(f[1] for f in faces)
            right = max(f[0] + f[2] for f in faces)
            bottom = max(f[1] + f[3] for f in faces)
            target = ((left + right) / 2, (top + bottom) / 2)
        else:
            target = (0.5 + rng.uniform(-0.12, 0.12), 0.42 + rng.uniform(-0.06, 0.06))
        zoom_in = rng.random() < 0.6 if zoom_in is None else zoom_in
        middle = (0.5, 0.5)
        # Zoom avant : de la photo entière vers les visages ; zoom arrière : l'inverse
        self.start = (1.0, middle) if zoom_in else (self.zoom, target)
        self.end = (self.zoom, target) if zoom_in else (1.0, middle)

    def rect(self, progress):
        """Partie de la photo à montrer (x, y, largeur, hauteur) à cet instant (0 à 1, avec accélération douce)."""
        p = 0.5 * (1 - math.cos(max(0.0, min(1.0, progress)) * math.pi))
        (z0, (x0, y0)), (z1, (x1, y1)) = self.start, self.end
        z = z0 + (z1 - z0) * p
        w, h = self.width / z, self.height / z
        cx, cy = (x0 + (x1 - x0) * p) * self.width, (y0 + (y1 - y0) * p) * self.height
        left = min(max(0.0, cx - w / 2), self.width - w)
        top = min(max(0.0, cy - h / 2), self.height - h)
        return left, top, w, h

    def draw(self, screen, base, progress):
        left, top, w, h = self.rect(progress)
        area = pygame.Rect(int(left), int(top), max(1, int(round(w))), max(1, int(round(h)))).clip(base.get_rect())
        pygame.transform.smoothscale(base.subsurface(area), screen.get_size(), screen)
