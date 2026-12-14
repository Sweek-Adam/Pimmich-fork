"""
Écran tactile : toucher l'écran pilote le cadre, et le réveille quand il est en veille.

Pendant le diaporama, les touchers lui arrivent comme des clics (local_slideshow.handle_slideshow_events) :
tiers gauche photo précédente, tiers droit photo suivante, milieu pause / reprise. En veille, le diaporama n'est pas
lancé : l'application web, toujours lancée, lit alors l'écran tactile elle-même pour réveiller le cadre. Elle ne le
réserve pas (pas d'EVIOCGRAB) : le diaporama doit continuer à recevoir les touchers.

L'écran tactile se reconnaît à sa propriété « INPUT_PROP_DIRECT » (on touche là où l'image s'affiche), quel que soit
son nom ; sur un écran portable, il faut relier son second port USB-C au Raspberry Pi par un câble de données.
"""
import re
import time
from pathlib import Path

from utils.tv_remote import DEVICES_FILE, listen

BTN_LEFT, BTN_TOUCH = 272, 330
TOUCH_CODES = (BTN_TOUCH, BTN_LEFT)
INPUT_PROP_DIRECT = 1     # bit de « P: PROP=… »
WAKE_COOLDOWN = 15        # secondes : les touchers pendant le démarrage du diaporama ne le relancent pas
STATE = {"device": None, "name": None, "last_touch": None, "error": None}  # pour le journal et l'interface


def find_device(devices_file=DEVICES_FILE):
    """Écran tactile (/dev/input/eventN, nom), ou (None, None)."""
    try:
        text = Path(devices_file).read_text()
    except OSError:
        return None, None
    for block in text.split("\n\n"):
        name = re.search(r'^N: Name="([^"]*)"', block, re.M)
        prop = re.search(r"^B: PROP=([0-9a-fA-F]+)", block, re.M)
        handler = re.search(r"^H: Handlers=.*\b(event\d+)\b", block, re.M)
        if prop and handler and int(prop.group(1), 16) >> INPUT_PROP_DIRECT & 1:
            return f"/dev/input/{handler.group(1)}", name.group(1) if name else ""
    return None, None


def is_touch(code):
    """Code de touche lu sur l'écran tactile : un doigt vient de se poser."""
    return code in TOUCH_CODES


def listen_touches(path, on_touch):
    """Lit l'écran tactile jusqu'à une erreur (écran débranché) : on_touch() à chaque doigt posé."""
    def on_key(code):
        if is_touch(code):
            STATE["last_touch"] = time.time()
            on_touch()
    listen(path, on_key, grab=False)
