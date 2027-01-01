import os
import random
import time
import threading
os.environ["PYGAME_BLEND_ALPHA_SDL2"] = "1"
import pygame
import traceback
import requests
from PIL import Image, ImageChops, ImageOps, ImageFilter, ImageDraw
import signal
import re
import socket
import subprocess, sys
import glob
import collections
import math
from datetime import date, datetime, timedelta
import json
import qrcode
import psutil
import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path
from utils.text_drawer import draw_text_with_outline
from utils.metadata_utils import get_photo_metadata, load_photo_metadata_cache # Import from new utility
from utils.config_manager import load_config
from utils import captions
from utils.audio_output import apply_audio_output
from utils.security import internal_headers
from utils.dedup import hashes_for, remove_duplicates
from utils.messages_manager import pop_priority, list_messages
from utils import animated, compositions, layout_engine
from slideshow import compositions as slideshow_compositions
from slideshow.compositions import _ahead, _composition, apply_priority, prepare_composition, publish_queue, take_composition, upcoming_compositions  # noqa: F401
from slideshow.display import GifPlayer, KenBurns, _DIM, _heartbeat, _raw_flip, show_regions, update_brightness  # noqa: F401
from slideshow.weather import get_tides, get_weather_and_forecast, load_icon
from utils import play_queue
from utils import now_playing
from utils import music_remote
from utils import photo_index
from utils.platform_info import tmp_path

# Helper minimal pour l'extraction des traductions (Pybabel)
_TRANSLATIONS = {}


def _(text, **kwargs):
    """Texte affiché sur le cadre, dans la langue choisie (réglage « language » ; catalogues de l'interface)."""
    try:
        lang = (load_config().get("language") or "fr")[:2]
    except Exception:
        lang = "fr"
    if lang != "fr":
        if lang not in _TRANSLATIONS:
            import gettext
            _TRANSLATIONS[lang] = gettext.translation("messages", localedir=str(Path(__file__).resolve().parent / "translations"),
                                                      languages=[lang], fallback=True)
        text = _TRANSLATIONS[lang].gettext(text)
    try:
        return text % kwargs if kwargs else text
    except (KeyError, TypeError, ValueError):
        return text

# Définition des chemins
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PREPARED_BASE_DIR = Path(BASE_DIR) / 'static' / 'prepared'
STATUS_FILE = str(tmp_path("pimmich_slideshow_status.json"))
SOUNDS_DIR = Path(BASE_DIR) / 'static' / 'sounds'
CUSTOM_PLAYLIST_FILE = str(tmp_path("pimmich_custom_playlist.json"))
NEW_POSTCARD_FLAG = Path(BASE_DIR) / 'cache' / 'new_postcard.flag'
CURRENT_PHOTO_FILE = str(tmp_path("pimmich_current_photo.txt"))
CONFIG_PATH = os.path.join(BASE_DIR, 'config', 'config.json')
FAVORITES_PATH = os.path.join(BASE_DIR, 'config', 'favorites.json')
FILTER_STATES_PATH = os.path.join(BASE_DIR, 'config', 'filter_states.json')
_envelope_blink_end_time = None # Pour gérer le clignotement de l'icône
_postcard_count_cache = 0
_last_postcard_count_check = 0

# --- Variables globales pour le contrôle du diaporama ---
paused = False
next_photo_requested = False
previous_photo_requested = False

# État interne pour le fichier de statut
_current_status = {"paused": False, "is_custom": False}

_current_background_music = None # Pour rejouer après une vidéo
# Chemin et cache pour les codes pays ISO 3166 (drapeaux)
COUNTRY_CODES_PATH = Path(BASE_DIR) / 'static' / 'flags' / 'country_codes.json'
_country_codes_cache = None  # Cache chargé une fois

LOGS_DIR = Path(__file__).resolve().parent / "logs"
LOGS_DIR.mkdir(exist_ok=True)

class EmojiFormatter(logging.Formatter):
    """Formatter personnalisé avec émojis selon le niveau."""
    EMOJI_MAP = {
        "DEBUG": "🔍",
        "INFO": "ℹ️",
        "WARNING": "😒",
        "ERROR": "❌",
        "CRITICAL": "🔥"
    }
    
    def format(self, record):
        emoji = self.EMOJI_MAP.get(record.levelname, "")
        record.emoji = emoji
        return super().format(record)

config = load_config()

file_handler = RotatingFileHandler(
    LOGS_DIR / "pimmich.log",
    maxBytes=10 * 1024 * 1024,
    backupCount=3,
    encoding="utf-8"
)
level_name = config.get("level_log", "INFO")
level = getattr(logging, level_name.upper(), logging.INFO)

file_handler.setLevel(level)

file_formatter = EmojiFormatter(
    '%(emoji)s🟦%(asctime)s %(message)s',
    datefmt='%d-%m %H:%M:%S'
)
file_handler.setFormatter(file_formatter)

logging.basicConfig(
    level=level,  # niveau global
    # La console seulement en mode interactif : lancé par Pimmich, la sortie va déjà dans pimmich.log (pas de doublons)
    handlers=[file_handler] + ([logging.StreamHandler()] if sys.stderr is not None and sys.stderr.isatty() else []),
    force=True
)

logger = logging.getLogger(__name__)

# Messages de démarrage
logger.debug("----------------Initialisation local_Slideshow  ----------------")



def load_country_codes():
    """Charge le mapping ISO → nom pays (pour lookup inverse)"""
    global _country_codes_cache
    if _country_codes_cache is None:
        try:
            with open(COUNTRY_CODES_PATH, 'r', encoding='utf-8') as f:
                codes = json.load(f)
                # Inverse : nom_pays → iso (ex: "France" → "fr")
                _country_codes_cache = {name.lower(): iso for iso, name in codes.items()}
        except FileNotFoundError:
            logger.info(f"⚠️  country_codes.json manquant dans config/")
            _country_codes_cache = {}
        except Exception as e:
            logger.info(f"❌ Erreur chargement country_codes.json: {e}")
            _country_codes_cache = {}
    return _country_codes_cache

def update_status_file(new_fields):
    """Met à jour le fichier de statut JSON en préservant les autres champs."""
    global _current_status
    _current_status.update(new_fields)
    try:
        with open(STATUS_FILE, "w") as f:
            json.dump(_current_status, f)
    except IOError as e:
        logger.info(f"Erreur écriture fichier statut : {e}")

def signal_handler_next(signum, frame):
    global next_photo_requested
    next_photo_requested = True

def signal_handler_previous(signum, frame):
    global previous_photo_requested
    previous_photo_requested = True

def signal_handler_pause_toggle(signum, frame):
    global paused
    paused = not paused
    update_status_file({"paused": paused})

# NOUVELLE FONCTION POUR GERER LES EVENEMENTS (QUIT, TACTILE)
def handle_slideshow_events(screen_width):
    """Gère les événements Pygame comme QUIT et les clics de souris pour le contrôle tactile."""
    _heartbeat()
    global paused, next_photo_requested, previous_photo_requested
    from utils import slideshow_commands
    command = slideshow_commands.pop()  # Windows : commandes par fichier (pas de signaux Unix)
    if command == "next":
        next_photo_requested = True
    elif command == "previous":
        previous_photo_requested = True
    elif command == "pause":
        paused = not paused
    for event in pygame.event.get():
        if event.type == pygame.QUIT:
            pygame.quit()
            sys.exit()
        elif event.type == pygame.KEYDOWN:  # ordinateur : flèches, espace (pause), Échap (quitter le plein écran)
            if event.key in (pygame.K_RIGHT, pygame.K_PAGEDOWN):
                next_photo_requested = True
            elif event.key in (pygame.K_LEFT, pygame.K_PAGEUP):
                previous_photo_requested = True
            elif event.key == pygame.K_SPACE:
                paused = not paused
            elif event.key == pygame.K_ESCAPE:
                from utils.platform_info import desktop
                if desktop():
                    pygame.display.iconify()
        # --- NOUVEAU : Gestion des clics pour le contrôle tactile ---
        elif event.type == pygame.MOUSEBUTTONDOWN:
            # On ne gère que le clic gauche (bouton 1), qui correspond à un appui sur l'écran tactile
            if event.button == 1:
                pos = event.pos  # position du toucher lui-même (pas celle, parfois en retard, du pointeur caché)
                if pos[0] < screen_width / 3:
                    logger.info("📸 Zone gauche de l'écran touchée -> Photo précédente")
                    previous_photo_requested = True
                elif pos[0] > screen_width * 2 / 3:
                    logger.info("📸 Zone droite de l'écran touchée -> Photo suivante")
                    next_photo_requested = True
                else:
                    logger.info("📸 Zone centrale de l'écran touchée -> Pause/Reprise")
                    paused = not paused
                    update_status_file({"paused": paused})

_beat = {"info": None, "file": None}


def _analyse_beat(path, filename):
    """Tempo de la musique de fond (en arrière-plan, mis en cache) pour caler les changements de photo."""
    try:
        from utils import beat
        info = beat.analyse(path)
        if _beat["file"] == filename:
            _beat["info"] = info
            if info:
                logger.info(f"🎵 Tempo de « {filename} » : {info['bpm']} BPM")
    except Exception as e:
        logger.debug(f"Tempo de la musique : {e}")


def beat_sync(config):
    """Infos de tempo si le rythme doit suivre la musique de fond en ce moment, sinon None."""
    info = _beat.get("info")
    if not info or not config.get("beat_sync", True) or _background_music_state.get("paused"):
        return None
    try:
        return info if pygame.mixer.get_init() and pygame.mixer.music.get_busy() else None
    except pygame.error:
        return None


def wait_for_beat(info):
    """Attend le prochain temps de la musique (au plus un temps)."""
    from utils import beat
    position = pygame.mixer.music.get_pos() / 1000
    delay = beat.until_next_beat(info, position)
    if 0 < delay < beat.beat_seconds(info) + 0.01:
        time.sleep(delay)


def play_background_music(filename):
    """Charge et joue une musique de fond en boucle."""
    if not filename: return
    music_path = Path(BASE_DIR) / 'static' / 'music' / filename
    if music_path.exists():
        try:
            if not pygame.mixer.get_init(): pygame.mixer.init()
            pygame.mixer.music.load(str(music_path))
            try:
                pygame.mixer.music.set_volume(max(0, min(100, int(load_config().get("music_volume", 80)))) / 100)
            except (TypeError, ValueError):
                pass
            pygame.mixer.music.play(-1) # -1 pour boucler à l'infini
            _background_music_state["paused"] = False
            _beat["info"], _beat["file"] = None, filename
            from slideshow import live
            live.MUSIC["path"] = str(music_path)
            threading.Thread(target=_analyse_beat, args=(music_path, filename), daemon=True, name="beat").start()
            now_playing.update("pimmich", state="playing", title=now_playing.pretty_title(filename), artist="", album="", cover=None, changed=time.time())
            logger.info(f"🎵 Musique de fond lancée : {filename}")
        except Exception as e:
            logger.error(f"❌ Erreur lors de la lecture de la musique : {e}")

VIDEO_EXTENSIONS = ('.mp4', '.mov', '.avi', '.mkv')

def duck_music(on, config, previous=None):
    """Baisse la musique pendant une vidéo (musique du diaporama et sources extérieures), puis la rétablit."""
    level = max(0, min(100, int(config.get("music_duck_percent", 20)))) / 100
    try:
        if on:
            volume = pygame.mixer.music.get_volume() if pygame.mixer.get_init() else None
            if volume is not None:
                pygame.mixer.music.set_volume(volume * level)
            threading.Thread(target=lambda: __import__("utils.music_remote", fromlist=["duck"]).duck(True, level), daemon=True).start()
            return volume if volume is not None else -1  # -1 : rien à rétablir côté diaporama, mais les autres sources oui
        if previous is not None and previous >= 0 and pygame.mixer.get_init():
            pygame.mixer.music.set_volume(previous)
        threading.Thread(target=lambda: __import__("utils.music_remote", fromlist=["duck"]).duck(False), daemon=True).start()
    except Exception as e:
        logger.debug(f"Baisse de la musique : {e}")
    return None


def wayland_native(config):
    """Réglage « display_backend » : le diaporama s'affiche directement en Wayland (sinon en X11, via Xwayland)."""
    return config.get("display_backend", "x11") == "wayland" and bool(os.environ.get("WAYLAND_DISPLAY"))


def reinit_pygame():
    """Quitte et réinitialise complètement Pygame et les ressources associées."""
    logger.debug(f"📸 Réinitialisation complète de Pygame...")
    pygame.display.quit()  # le son (musique de fond) n'est pas coupé
    pygame.display.init()
    pygame.font.init()

    from slideshow import weather as slideshow_weather
    slideshow_weather._icon_cache.clear()  # icônes à recharger pour le nouvel affichage
    logger.debug(f"📸 Cache des icônes météo vidé.")

    from slideshow.display import open_screen
    screen, width, height = open_screen(load_config())
    pygame.mouse.set_visible(False)
    logger.debug(f"📸 Pygame entièrement réinitialisé à {width}x{height}.")
    return screen, width, height

def load_filter_states():
    """Charge les états des filtres depuis un fichier JSON."""
    if not os.path.exists(FILTER_STATES_PATH):
        return {}
    try:
        with open(FILTER_STATES_PATH, 'r') as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        logger.info(f"Avertissement: Impossible de lire le fichier d'état des filtres '{FILTER_STATES_PATH}'.")
        return {}

def load_favorites():
    """Charge la liste des photos favorites et la retourne comme un ensemble (set) pour des recherches rapides."""
    if not os.path.exists(FAVORITES_PATH):
        return set()
    try:
        with open(FAVORITES_PATH, 'r') as f:
            # On s'attend à une liste de chemins dans le JSON
            favorites_list = json.load(f)
            if isinstance(favorites_list, list):
                return set(favorites_list)
            else:
                logger.info(f"Avertissement: Le fichier des favoris '{FAVORITES_PATH}' ne contient pas une liste. Il sera ignoré.")
                return set()
    except (json.JSONDecodeError, IOError):
        logger.info(f"Avertissement: Impossible de lire le fichier des favoris '{FAVORITES_PATH}'.")
        return set()

def get_local_ip():
    """Tente de récupérer l'adresse IP locale de la machine de manière robuste."""
    # Méthode 1: Utiliser `hostname -I` (plus fiable sur Linux/RPi ; sous Windows, hostname donne le nom de la machine)
    try:
        if not sys.platform.startswith("linux"):
            raise FileNotFoundError
        result = subprocess.run(
            ['hostname', '-I'],
            capture_output=True, text=True, check=True, timeout=2
        )
        # Prend la première adresse IP de la liste
        ip = result.stdout.strip().split()[0]
        if ip:
            return ip
    except (FileNotFoundError, subprocess.CalledProcessError, IndexError, subprocess.TimeoutExpired):
        pass # La commande a échoué, on passe à la méthode suivante

    # Méthode 2: Méthode socket (fallback)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        # Cette IP n'a pas besoin d'être joignable
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
    except Exception:
        ip = "xxx.xxx.xxx.xxx" # Fallback
    finally:
        s.close()
    return ip

# NOUVELLE FONCTION
def get_pi_model():
    """Détecte le modèle du Raspberry Pi pour un décodage vidéo optimal."""
    try:
        with open('/proc/device-tree/model', 'r') as f:
            model_str = f.read()
            if 'Raspberry Pi 4' in model_str:
                return 4
            if 'Raspberry Pi 5' in model_str:
                return 5
            if 'Raspberry Pi 3' in model_str:
                return 3
            if 'Raspberry Pi 2' in model_str:
                return 2
            if 'Zero' in model_str:
                return 1
            if 'Raspberry Pi' in model_str:
                return 1
    except FileNotFoundError:
        # Pas un Raspberry Pi ou un système où ce fichier n'existe pas
        return None
    except Exception as e:
        logger.info(f"[Pi Detect] Erreur lors de la détection du modèle de Pi : {e}")
        return None
    return None # Modèle non reconnu

# Helper function to parse hex colors (including alpha)
def parse_color(hex_color):
    hex_color = str(hex_color).lstrip('#')
    if len(hex_color) == 6: # RRGGBB
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4))
    elif len(hex_color) == 8: # RRGGBBAA
        return tuple(int(hex_color[i:i+2], 16) for i in (0, 2, 4, 6))
    else:
        return (255, 255, 255) # Default to white if invalid











def _long_date(now, config):
    """« dimanche 11 octobre » dans la langue du cadre."""
    try:
        from babel.dates import format_date
        return format_date(now, "EEEE d MMMM", locale=config.get("language", "fr") or "fr")
    except Exception:
        return now.strftime("%d/%m/%Y")


_jukebox = {"skip": None}


def jukebox_track(config):
    """Morceau à montrer en grand (mode jukebox ou karaoké), ou None : musique extérieure qui joue."""
    if config.get("jukebox_mode", "off") not in ("jukebox", "karaoke"):
        return None
    try:
        from utils import now_playing
        info = now_playing.current(("pimmich",))
    except Exception:
        return None
    if not info or info.get("state") != "playing" or not info.get("title"):
        return None
    if _jukebox["skip"] == (info.get("title"), info.get("artist")):
        return None  # « photo suivante » demandée pendant ce morceau : retour aux photos jusqu'au suivant
    return info


def run_jukebox(screen, screen_width, screen_height, config):
    """Pochette en grand (et paroles en karaoké) tant que la musique joue."""
    from utils import jukebox, lyrics, now_playing
    global next_photo_requested, previous_photo_requested
    shown_key, background, lines, last_render = None, None, [], 0
    state = {"lines": []}
    logger.info("🎵 Mode jukebox.")
    while True:
        config = load_config()
        info = jukebox_track(config)
        if info is None or not is_within_active_hours(config):
            return
        handle_slideshow_events(screen_width)
        if next_photo_requested or previous_photo_requested:
            next_photo_requested = previous_photo_requested = False
            _jukebox["skip"] = (info.get("title"), info.get("artist"))
            return
        key = (info.get("title"), info.get("artist"), info.get("cover"))
        mode = config.get("jukebox_mode")
        if key != shown_key:
            shown_key, last_render = key, 0
            background = jukebox.background(info, screen_width, screen_height)
            state["lines"] = []
            if mode == "karaoke":
                def load(title=info.get("title"), artist=info.get("artist", ""), album=info.get("album", ""),
                         duration=(info.get("duration_ms") or 0) / 1000):
                    state["lines"] = lyrics.fetch(title, artist, album, duration or None)
                threading.Thread(target=load, daemon=True, name="lyrics").start()
        t = now_playing.position(info)
        interval = 0.25 if mode == "karaoke" and state["lines"] and t is not None else 1.0
        if time.time() - last_render >= interval:
            image = jukebox.frame(background, info, screen_width, screen_height, mode, state["lines"] if t is not None else None, t)
            screen.blit(pygame.image.frombytes(image.tobytes(), image.size, "RGB"), (0, 0))
            pygame.display.flip()
            last_render = time.time()
        time.sleep(0.05)


def play_game_extract(question):
    """Blind test : joue l'extrait à la place de la musique de fond (None : la musique de fond reprend)."""
    try:
        if question:
            if not pygame.mixer.get_init():
                pygame.mixer.init()
            pygame.mixer.music.load(str(Path(BASE_DIR) / "static" / "music" / question["audio"]))
            pygame.mixer.music.set_volume(max(10, min(100, int(load_config().get("music_volume", 80)))) / 100)
            pygame.mixer.music.play(-1, start=float(question.get("from", 0)))
            return
        if pygame.mixer.get_init():
            pygame.mixer.music.stop()
        if _beat.get("file") and not _background_music_state.get("paused"):
            play_background_music(_beat["file"])
    except Exception as e:
        logger.warning(f"[Jeu] Extrait non joué : {e}")


def drawing_stamp(state, number, question):
    """Dernière modification du dessin en cours (« dessine et devine » : affiché en direct)."""
    if question.get("kind") != "dessin":
        return 0
    from utils import free_games
    try:
        return free_games.drawing_file(state, number, question["drawer"]).stat().st_mtime
    except OSError:
        return 0


def run_game(screen, screen_width, screen_height):
    """Jeu « Où et quand ? » : l'écran du jeu (rafraîchi chaque seconde) tant qu'une partie est ouverte."""
    from utils import family_game, game_screen
    logger.info("🎲 Partie « Où et quand ? »")
    ip = get_local_ip()
    from utils.platform_info import guest_base_url
    url = f"{guest_base_url(ip)}/jeu" if ip else "http://cadre-photo.local/jeu"
    shown = None
    playing = None  # extrait du blind test en cours
    while True:
        state = family_game.current()
        now = time.time()
        kind, number, left = family_game.phase(state, now)
        question = state["questions"][number] if state and number is not None else {}
        extract = (state["id"], number) if question.get("audio") and kind in ("question", "reveal") else None
        if extract != playing:
            play_game_extract(question if extract else None)
            playing = extract
        if kind == "over":
            return
        handle_slideshow_events(screen_width)
        key = (kind, number, int(left), len((state or {}).get("players", {})),
               len((state or {}).get("answers", {}).get(str(number), {})) if number is not None else 0,
               len((state or {}).get("votes", {}).get(str(number), {})) if number is not None else 0, (state or {}).get("moves", 0),
               drawing_stamp(state, number, question))
        if key != shown:
            try:
                image = game_screen.frame(state, now, screen_width, screen_height, url, _)
                screen.blit(pygame.image.frombytes(image.tobytes(), image.size, "RGB"), (0, 0))
                pygame.display.flip()
            except Exception as e:
                logger.warning(f"[Jeu] Écran non affiché : {e}")
            shown = key
        time.sleep(0.2)


def run_night_clock(screen, screen_width, screen_height, config):
    """Horloge de nuit : l'heure seule, en grand et en couleur douce, jusqu'au retour des heures d'affichage."""
    from utils import night
    global next_photo_requested, previous_photo_requested
    _DIM["level"] = 1.0  # l'horloge a sa propre luminosité
    font_path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
    size = int(screen_height * 0.28)
    try:
        big = pygame.font.Font(str(font_path), size) if font_path.exists() else pygame.font.SysFont("dejavusans", size)
        small = pygame.font.Font(str(font_path), size // 6) if font_path.exists() else pygame.font.SysFont("dejavusans", size // 6)
    except Exception:
        big, small = pygame.font.Font(None, size), pygame.font.Font(None, size // 6)
    logger.info("🌙 Horloge de nuit.")
    shown = None
    while True:
        config = load_config()
        if is_within_active_hours(config) or not night.clock_at_night(config):
            return
        handle_slideshow_events(screen_width)
        next_photo_requested = previous_photo_requested = False
        now = datetime.now()
        stamp = now.strftime("%H:%M")
        if stamp != shown:
            color = night.clock_color(config)
            text = big.render(stamp, True, color)
            date_text = small.render(_long_date(now, config), True, color) if config.get("night_show_date", True) else None
            box_h = text.get_height() + (date_text.get_height() if date_text else 0)
            x, y = night.drift(now, screen_width, screen_height, text.get_width(), box_h)
            screen.fill((0, 0, 0))
            screen.blit(text, (x, y))
            if date_text:
                screen.blit(date_text, (x + (text.get_width() - date_text.get_width()) // 2, y + text.get_height()))
            _raw_flip()
            shown = stamp
        time.sleep(1)


def fit_to_screen(pil_image, screen_width, screen_height):
    """Photo préparée pour une autre taille d'écran (ex. avant le changement d'orientation) : centrée sur fond noir."""
    if pil_image.size == (screen_width, screen_height):
        return pil_image
    fitted = ImageOps.contain(pil_image, (screen_width, screen_height))
    canvas = Image.new("RGB", (screen_width, screen_height), (0, 0, 0))
    canvas.paste(fitted, ((screen_width - fitted.width) // 2, (screen_height - fitted.height) // 2))
    return canvas


EXTRA_TRANSITIONS = ("push_left", "push_up", "wipe", "blinds", "iris", "fade_black", "zoom")
RANDOM_TRANSITIONS = ("fade", "slide_left", "slide_up") + EXTRA_TRANSITIONS
_IRIS_KEY = (255, 0, 255)


def draw_extra_transition(target, old, new, kind, t, width, height):
    """Une image de transition (t de 0 à 1) dessinée sur `target` (l'écran, ou une surface réduite sur Pi 3)."""
    if kind == "push_left":  # la nouvelle photo pousse l'ancienne
        target.blit(old, (-int(width * t), 0))
        target.blit(new, (width - int(width * t), 0))
    elif kind == "push_up":
        target.blit(old, (0, -int(height * t)))
        target.blit(new, (0, height - int(height * t)))
    elif kind == "wipe":  # rideau qui découvre la nouvelle photo
        target.blit(old, (0, 0))
        target.blit(new, (0, 0), pygame.Rect(0, 0, int(width * t), height))
    elif kind == "blinds":  # stores qui s'ouvrent
        target.blit(old, (0, 0))
        stripes = 10
        stripe = height / stripes
        for k in range(stripes):
            top = int(k * stripe)
            target.blit(new, (0, top), pygame.Rect(0, top, width, math.ceil(stripe * t)))
    elif kind == "iris":  # un cercle qui s'ouvre au centre
        target.blit(new, (0, 0))
        layer = old.copy()
        layer.set_colorkey(_IRIS_KEY)
        radius = int(math.hypot(width, height) / 2 * t)
        if radius > 0:
            pygame.draw.circle(layer, _IRIS_KEY, (width // 2, height // 2), radius)
        target.blit(layer, (0, 0))
    elif kind == "fade_black":  # l'ancienne s'éteint, la nouvelle s'allume
        target.fill((0, 0, 0))
        surface, alpha = (old, int(255 * (1 - 2 * t))) if t < 0.5 else (new, int(255 * (2 * t - 1)))
        surface.set_alpha(alpha)
        target.blit(surface, (0, 0))
        surface.set_alpha(None)
    elif kind == "zoom":  # la nouvelle photo arrive en grandissant légèrement
        target.blit(old, (0, 0))
        scale = 0.85 + 0.15 * t
        size = (max(1, int(width * scale)), max(1, int(height * scale)))
        grown = pygame.transform.scale(new, size)
        grown.set_alpha(int(255 * min(1.0, t * 1.4)))
        target.blit(grown, ((width - size[0]) // 2, (height - size[1]) // 2))


def perform_transition(screen, old_image_surface, new_image_path, duration, screen_width, screen_height, main_font, config, transition_type):
    clock = pygame.time.Clock()
    fps_config = config.get("transition_fps", "auto")
    if fps_config == "30":
        fps = 30
    elif fps_config == "60":
        fps = 60
    else: # "auto"
        fps = 30 if get_pi_model() in [1, 2, 3] else 60
    num_frames = int(duration * fps)
    if num_frames == 0: # Avoid division by zero if duration is too small
        num_frames = 1

    # Load and prepare new image
    try:
        new_pil_image = Image.open(new_image_path)
    except (FileNotFoundError, Image.UnidentifiedImageError) as e:
        logger.info(f"[Transition] ERREUR: Impossible de charger l'image '{new_image_path}': {e}")
        return None # Retourner None pour signaler l'échec
    if new_pil_image.mode != 'RGB': # type: ignore
        new_pil_image = new_pil_image.convert('RGB')
    new_pil_image = fit_to_screen(new_pil_image, screen_width, screen_height)

    # Scale new image to fit the screen (maintain aspect ratio, center)
    # This is the base image for the transition, not the pan/zoom scaled one
    new_pil_image_scaled = new_pil_image.copy()
    new_pil_image_scaled.thumbnail((screen_width, screen_height), Image.Resampling.LANCZOS)
    
    # Optimisation majeure : convert() pour aligner le format de pixels sur celui de l'écran
    new_surface_scaled = pygame.Surface((screen_width, screen_height)).convert()
    new_surface_scaled.fill((0,0,0)) # Black background for new image
    
    img_x = (screen_width - new_pil_image_scaled.width) // 2
    img_y = (screen_height - new_pil_image_scaled.height) // 2
    
    # Optimisation majeure : convert() pour aligner le format de pixels de l'image sur celui de l'écran
    temp_surf = pygame.image.frombytes(new_pil_image_scaled.tobytes(), new_pil_image_scaled.size, new_pil_image_scaled.mode).convert()
    new_surface_scaled.blit(temp_surf, (img_x, img_y))

    # Récupérer les métadonnées pour l'image en cours de transition
    photo_metadata = display_metadata(new_image_path)

    # Pré-calculer l'overlay pour ne pas le redessiner à chaque frame (optimisation performances)
    overlay_surface = pygame.Surface((screen_width, screen_height), pygame.SRCALPHA)
    draw_overlay(overlay_surface, screen_width, screen_height, config, main_font, photo_metadata)

    # Pi 1, 2, 3 downscaling optimization for transitions
    is_low_end_pi = (get_pi_model() in [1, 2, 3])
    if is_low_end_pi:
        small_width, small_height = screen_width // 2, screen_height // 2
        old_image_small = pygame.transform.scale(old_image_surface, (small_width, small_height)).convert()
        new_surface_small = pygame.transform.scale(new_surface_scaled, (small_width, small_height)).convert()
        temp_surface_small = pygame.Surface((small_width, small_height)).convert()

    if transition_type == "random":  # une transition différente à chaque photo
        transition_type = random.choice(RANDOM_TRANSITIONS)
    width, height = screen_width, screen_height
    if transition_type in ("iris", "zoom") and is_low_end_pi:
        layer = pygame.Surface((small_width, small_height)).convert()

    for i in range(num_frames + 1):
        progress = i / num_frames # 0.0 to 1.0
        eased = progress * progress * (3 - 2 * progress)  # départ et arrivée en douceur

        if transition_type in EXTRA_TRANSITIONS:
            if is_low_end_pi and transition_type in ("iris", "zoom"):
                draw_extra_transition(layer, old_image_small, new_surface_small, transition_type, eased, small_width, small_height)
                pygame.transform.scale(layer, (screen_width, screen_height), screen)
            else:
                draw_extra_transition(screen, old_image_surface, new_surface_scaled, transition_type, eased, width, height)
        elif transition_type == "fade":
            alpha = int(255 * progress)
            if is_low_end_pi:
                new_surface_small.set_alpha(alpha)
                temp_surface_small.blit(old_image_small, (0, 0))
                temp_surface_small.blit(new_surface_small, (0, 0))
                pygame.transform.scale(temp_surface_small, (screen_width, screen_height), screen)
            else:
                # Optimisation majeure : on modifie l'alpha directement sur la surface d'origine sans faire de copie lourde
                new_surface_scaled.set_alpha(alpha)
                screen.blit(old_image_surface, (0, 0))
                screen.blit(new_surface_scaled, (0, 0))
        elif transition_type.startswith("slide_"):
            # Determine slide direction
            direction = transition_type.split("_")[1]
            
            # Calculate offset for the new image (mouvement adouci au départ et à l'arrivée)
            offset_x, offset_y = 0, 0
            if direction == "left":
                offset_x = int(screen_width * (1 - eased)) # New image starts off-screen right, slides left
            elif direction == "right":
                offset_x = int(-screen_width * (1 - eased)) # New image starts off-screen left, slides right
            elif direction == "up":
                offset_y = int(screen_height * (1 - eased)) # New image starts off-screen bottom, slides up
            elif direction == "down":
                offset_y = int(-screen_height * (1 - eased)) # New image starts off-screen top, slides down
            
            screen.blit(old_image_surface, (0, 0)) # Draw old image first
            screen.blit(new_surface_scaled, (offset_x, offset_y)) # Draw new image sliding in
        else: # Fallback to fade if unknown type
            screen.blit(old_image_surface, (0, 0))
            screen.blit(new_surface_scaled, (0, 0)) # Just blit new image directly
        
        # Draw overlay during transition
        screen.blit(overlay_surface, (0, 0))

        pygame.display.flip()
        clock.tick(fps)

    # Ensure the new image is fully blitted at the end of the transition
    screen.blit(new_surface_scaled, (0, 0))
    draw_overlay(screen, screen_width, screen_height, config, main_font, photo_metadata)
    pygame.display.flip()

    return new_pil_image

# Vérifie si on est dans les heures actives
def is_within_active_hours(config):
    """Montrer les photos (et non l'horloge de nuit) : heures d'affichage, horaires désactivés, ou affichage demandé à la main."""
    from utils import night_work
    return config.get("manual_override") == "start" or night_work.active_now(config)


def draw_pause_icon(screen, screen_width, screen_height):
    """Affiche une icône de pause en bas au centre de l'écran."""
    icon_size = 50 # Taille de l'icône de pause réduite
    # On utilise load_icon qui gère le cache et le chemin static/icons
    pause_icon = load_icon("pause", icon_size, is_weather_icon=False)
    if pause_icon:
        # Positionnée en bas au centre avec une marge de 40 pixels (10 + 30) du bord
        rect = pause_icon.get_rect(centerx=screen_width // 2, bottom=screen_height - 40)
        screen.blit(pause_icon, rect)

def draw_postcard_notification_icon(screen, screen_width, screen_height, count, font):
    """Affiche une icône de notification de carte postale avec un compteur en bas au centre."""
    icon_size = 50 
    # Charge postale.png dans static/icons
    postale_icon = load_icon("postale", icon_size, is_weather_icon=False)
    if postale_icon and font:
        text_str = str(count)
        text_color = (255, 255, 255)
        outline_color = (0, 0, 0)
        
        # Calcul de la largeur totale pour centrer le bloc [Icône + Nombre]
        text_surf = font.render(text_str, True, text_color)
        spacing = 10
        total_width = icon_size + spacing + text_surf.get_width()
        
        start_x = (screen_width - total_width) // 2
        icon_rect = postale_icon.get_rect(left=start_x, bottom=screen_height - 40)
        screen.blit(postale_icon, icon_rect)
        
        # Dessin du texte à côté de l'icône (centré verticalement sur l'icône)
        text_y = icon_rect.top + (icon_size - text_surf.get_height()) // 2
        draw_text_with_outline(screen, text_str, font, text_color, outline_color, (icon_rect.right + spacing, text_y), anchor="topleft")

def get_today_postcard_count():
    """Compte le nombre de cartes postales reçues aujourd'hui."""
    global _postcard_count_cache, _last_postcard_count_check
    if time.time() - _last_postcard_count_check < 60:
        return _postcard_count_cache

    count = 0
    today_date = datetime.now().date()
    telegram_dir = PREPARED_BASE_DIR / 'telegram'

    if not telegram_dir.is_dir():
        return 0

    # On ne compte que les fichiers de cartes postales pour éviter les doublons
    for f in telegram_dir.glob('*_postcard.jpg'):
        # Utilise une regex pour extraire le timestamp du nom de fichier
        match = re.search(r'telegram_(\d+)_', f.name)
        if match:
            try:
                timestamp = int(match.group(1))
                photo_date = datetime.fromtimestamp(timestamp).date()
                if photo_date == today_date:
                    count += 1
            except (ValueError, OSError):
                continue # Ignorer les fichiers avec un timestamp invalide
    
    _postcard_count_cache = count
    _last_postcard_count_check = time.time()
    
    return count

def get_path_to_display(photo_path_obj, source, filter_states):
    """
    Détermine le chemin de fichier correct à afficher en fonction de la source et des filtres.
    """
    relative_path_str = f"{source}/{photo_path_obj.name}"
    active_filter = filter_states.get(relative_path_str, 'none')
    
    # Par défaut, on affiche l'image de base
    path_to_display = str(photo_path_obj)

    # Priorité 1: Filtre explicite de l'utilisateur
    if active_filter == 'polaroid':
        polaroid_path = photo_path_obj.with_name(f"{photo_path_obj.stem}_polaroid.jpg")
        if polaroid_path.exists():
            path_to_display = str(polaroid_path)
    elif active_filter == 'postcard':
        postcard_path = photo_path_obj.with_name(f"{photo_path_obj.stem}_postcard.jpg")
        if postcard_path.exists():
            path_to_display = str(postcard_path)
    # Priorité 2: Comportement par défaut pour la source Telegram (si aucun filtre n'est actif)
    elif source == 'telegram' and active_filter in ['none', 'original'] and not animated.sidecar(photo_path_obj).exists():  # GIF : animé tel quel
        postcard_path = photo_path_obj.with_name(f"{photo_path_obj.stem}_postcard.jpg")
        if postcard_path.exists():
            path_to_display = str(postcard_path)
            
    return path_to_display

_photo_index_cache = {}
_memories = {"path": None, "photos": 0, "shown_at": 0, "day": None}
MEMORIES_EVERY = 30 * 60  # « Ce jour-là » : toutes les 30 minutes par défaut (réglage memories_every_minutes)


def prepare_memories(config, width, height):
    """Compose en arrière-plan « Ce jour-là » (photos prises un jour comme aujourd'hui, les années précédentes)."""
    today = date.today()
    if not config.get("memories_composition", True) or _memories["day"] == today:
        return
    _memories.update(day=today, path=None, photos=0)

    def work():
        try:
            from utils.themed_compositions_extra import memories_board
            found = photo_index.on_this_day(today, photo_index.load())
            by_year = {}
            for key, taken in found:  # une photo par année (la diversité des années fait le charme)
                by_year.setdefault(taken.year, (key, taken))
            chosen = list(by_year.values())[-5:] if len(by_year) >= 2 else found[:5]
            items = []
            for key, taken in chosen:
                image = compositions.load_photo(str(PREPARED_BASE_DIR / key), max_side=max(width, height) // 2)
                if image is not None:
                    items.append((image, taken))
            if len(items) < 2:
                return
            path = compositions.OUTPUT_DIR / "memories_today.jpg"
            compositions.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            memories_board(items, width, height, random.Random(), today).save(path, "JPEG", quality=88)
            _memories.update(path=str(path), photos=len(items))
            logger.info(f"[Ce jour-là] {len(items)} souvenir(s) du {today.strftime('%d/%m')} prêts")
        except Exception as e:
            logger.warning(f"[Ce jour-là] Composition impossible : {e}")
    threading.Thread(target=work, daemon=True).start()


_agenda = {"path": None, "photos": 4, "shown_at": time.time() - 25 * 60, "built": 0, "building": False}
AGENDA_EVERY = 30 * 60  # « Cette semaine » : toutes les 30 minutes par défaut (réglage agenda_every_minutes)
AGENDA_REFRESH = 10 * 60


def prepare_agenda(config, width, height):
    """Compose en arrière-plan « Cette semaine » (agenda familial et comptes à rebours), rafraîchie toutes les 10 min."""
    if not config.get("agenda_slide", True) or _agenda["building"] or time.time() - _agenda["built"] < AGENDA_REFRESH:
        return
    if not (config.get("calendar_ics_url") or config.get("countdowns")):
        _agenda["path"] = None
        return
    _agenda["building"] = True

    def work():
        try:
            from utils import family_calendar
            from utils.themed_compositions_extra import week_board
            events, countdowns = family_calendar.upcoming(config), family_calendar.countdowns(config)
            if not events and not countdowns:
                _agenda["path"] = None
                return
            path = compositions.OUTPUT_DIR / "agenda_week.jpg"
            compositions.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            week_board(events, countdowns, width, height, random.Random()).save(path, "JPEG", quality=88)
            _agenda["path"] = str(path)
        except Exception as e:
            logger.warning(f"[Cette semaine] Diapositive impossible : {e}")
        finally:
            _agenda.update(built=time.time(), building=False)
    threading.Thread(target=work, daemon=True).start()


_recap = {"path": None, "photos": 5, "shown_at": 0, "built": 0, "building": False}
RECAP_REFRESH = 60 * 60
LIBRARY_SOURCES = {"gdrive", "immich", "samba", "usb", "cloud", "icloud", "personnes"}  # pas des personnes : pas de « merci »


def prepare_recap(config, width, height):
    """Compose en arrière-plan « Votre semaine sur le cadre » (le dimanche soir), rafraîchie toutes les heures."""
    from utils import week_recap
    if not config.get("weekly_recap_slide", True) or not week_recap.showing():
        _recap["path"] = None
        return
    if _recap["building"] or time.time() - _recap["built"] < RECAP_REFRESH:
        return
    _recap["building"] = True

    def work():
        try:
            from utils import import_progress, members, reactions
            from utils.prepare_all_photos import is_media, prepared_name
            from utils.themed_compositions_extra import week_recap_board
            stats = week_recap.collect(Path(BASE_DIR) / "static" / "photos", PREPARED_BASE_DIR, list_messages(),
                                       reactions.recent(200), prepared_name, is_media)
            if stats["photos"] < week_recap.MIN_PHOTOS:
                _recap["path"] = None
                return
            senders = []
            for source, count in stats["by_source"].most_common():
                if source in LIBRARY_SOURCES:
                    continue
                label = members.label(source) if members.is_member_source(source) else import_progress.SOURCE_LABELS.get(source, source)
                senders.append((_(label), count))
            images = [compositions.load_photo(p, max_side=max(width, height) // 2)
                      for p in week_recap.pick_photos(stats, Path(BASE_DIR) / "static")]
            images = [i for i in images if i is not None]
            path = compositions.OUTPUT_DIR / "week_recap.jpg"
            compositions.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
            week_recap_board(images, dict(stats, senders=senders), width, height, random.Random()).save(path, "JPEG", quality=88)
            _recap.update(path=str(path), photos=len(images))
            logger.info(f"[Votre semaine] {stats['photos']} photo(s), {stats['messages']} message(s), {stats['hearts']} cœur(s)")
        except Exception as e:
            logger.warning(f"[Votre semaine] Diapositive impossible : {e}")
        finally:
            _recap.update(built=time.time(), building=False)
    threading.Thread(target=work, daemon=True).start()


def special_every(config, key, default_minutes=30):
    """Intervalle (secondes) entre deux passages d'une diapositive spéciale, réglable (1 min à 24 h)."""
    try:
        minutes = int((config or {}).get(key, default_minutes))
    except (TypeError, ValueError):
        minutes = default_minutes
    return max(1, min(24 * 60, minutes)) * 60


def pop_memories_slide(config=None, width=1920, height=1080):
    """Diapositive spéciale à montrer maintenant (« Ce jour-là », « Cette semaine », « Votre semaine »), sinon None."""
    memories_every = special_every(config, "memories_every_minutes")
    agenda_every = special_every(config, "agenda_every_minutes")
    if _memories["path"] and time.time() - _memories["shown_at"] > memories_every and os.path.exists(_memories["path"]):
        _memories["shown_at"] = time.time()
        gap = min(10 * 60, agenda_every / 2)  # jamais l'une juste après l'autre
        _agenda["shown_at"] = max(_agenda["shown_at"], time.time() - agenda_every + gap)
        return _memories["path"]
    if config is not None:
        prepare_agenda(config, width, height)
    if _agenda["path"] and time.time() - _agenda["shown_at"] > agenda_every and os.path.exists(_agenda["path"]):
        _agenda["shown_at"] = time.time()
        return _agenda["path"]
    if config is not None:
        prepare_recap(config, width, height)
    recap_every = special_every(config, "weekly_recap_every_minutes", 45)
    if _recap["path"] and time.time() - _recap["shown_at"] > recap_every and os.path.exists(_recap["path"]):
        _recap["shown_at"] = time.time()
        return _recap["path"]
    if config is not None:
        from utils import surprises
        return surprises.pop(config, width, height, _)
    return None


def reveal_photo(screen, photo_path, config, width, height):
    """Photo qui se dévoile (puzzle, polaroïd, grattage...) à la place de la transition : image finale, ou None."""
    from utils import surprises
    if animated.read(photo_path):  # GIF et photos animées : ils bougent déjà
        return None
    name = surprises.pick_reveal(config, photo_path)
    if name is None:
        return None
    from slideshow import reveals

    def keep_going():
        handle_slideshow_events(width)
        return not (next_photo_requested or previous_photo_requested or paused or NEW_POSTCARD_FLAG.exists())
    try:
        image = fit_to_screen(Image.open(photo_path).convert("RGB"), width, height)
        if image.size != (width, height):  # photo plus petite que l'écran : centrée sur du noir
            canvas = Image.new("RGB", (width, height))
            canvas.paste(image, ((width - image.width) // 2, (height - image.height) // 2))
            image = canvas
        final, fps = reveals.play(name, screen, image, width, height, show_regions, keep_going,
                                 original=compositions.load_photo(photo_path) if name == "polaroid" else None)
        logger.info(f"[Surprises] « {name} » : {fps:.0f} images/s")
        return final
    except Exception as e:
        logger.warning(f"[Surprises] « {name} » impossible : {e}")
        return None


def play_scene(screen, scene, width, height):
    """Ambiance animée (aquarium, feu de cheminée...) ; s'arrête dès qu'on demande autre chose."""
    from slideshow import live

    def keep_going():
        handle_slideshow_events(width)
        return not (next_photo_requested or previous_photo_requested or paused or NEW_POSTCARD_FLAG.exists())
    try:
        fps = live.play(scene, screen, width, height, show_regions, keep_going)
        logger.info(f"[Surprises] « {scene['name']} » : {fps:.0f} images/s")
        return not paused  # en pause : l'image reste affichée
    except Exception as e:
        logger.warning(f"[Surprises] « {scene['name']} » impossible : {e}")
        return False


def refresh_photo_index(config=None):
    """Met l'index des photos à jour en arrière-plan (dates, GPS) : « Ce jour-là », carte, légendes..."""
    def work():
        global _photo_index_cache
        try:
            read = photo_index.update()
            _photo_index_cache = photo_index.load()
            if read:
                logger.info(f"[Index] {read} photo(s) ajoutée(s) à l'index ({len(_photo_index_cache)} au total)")
            if config and config.get("geocode_enabled"):  # noms des lieux (OpenStreetMap), par petits lots
                from utils import geocode
                asked = geocode.fill_places(_photo_index_cache, config.get("language", "fr"))
                if asked:
                    logger.info(f"[Lieux] {asked} lieu(x) demandé(s) à OpenStreetMap")
        except Exception as e:
            logger.warning(f"[Index] Mise à jour impossible : {e}")
    threading.Thread(target=work, daemon=True).start()


def build_playlist(media_list, config, favorites):
    """
    Construit la playlist finale en appliquant les boosts pour les favoris et les photos récentes.
    """
    favorite_boost = int(config.get("favorite_boost_factor", 2))
    telegram_boost_enabled = config.get("telegram_boost_enabled", True)
    telegram_boost_factor = int(config.get("telegram_boost_factor", 4))
    telegram_boost_duration_days = int(config.get("telegram_boost_duration_days", 7))
    anniversary_boost_enabled = config.get("anniversary_boost_enabled", False)
    anniversary_boost_factor = int(config.get("anniversary_boost_factor", 2))

    playlist = []
    for media_path in media_list:
        playlist.append(media_path)
        relative_path = str(Path(media_path).relative_to(PREPARED_BASE_DIR))
        normalized_relative_path = re.sub(r'(_polaroid|_postcard)\.jpg$', '.jpg', relative_path)

        if telegram_boost_enabled and 'telegram' in media_path:
            match = re.search(r'telegram_(\d+)_', Path(media_path).name)
            if match and (datetime.now() - datetime.fromtimestamp(int(match.group(1)))).days < telegram_boost_duration_days:
                for _ in range(telegram_boost_factor): playlist.append(media_path)
        if normalized_relative_path in favorites:
            for _ in range(favorite_boost): playlist.append(media_path)

        # --- Boost d'anniversaire (« Ce jour-là ») : date de l'index des photos, toutes sources ---
        if anniversary_boost_enabled:
            taken = photo_index.taken(media_path, _photo_index_cache)
            if taken:
                if taken.month == datetime.now().month and taken.day == datetime.now().day and taken.year < datetime.now().year:
                    for _ in range(anniversary_boost_factor): playlist.append(media_path)
                continue
            photo_metadata = get_photo_metadata(media_path)
            if photo_metadata:
                date_priority = [
                    "subSecDateTimeOriginal", "dateTimeOriginal", "SubSecDateTimeOriginal", "DateTimeOriginal",
                    "subSecCreateDate", "createDate", "SubSecCreateDate", "CreateDate",
                    "subSecModifyDate", "modifyDate", "SubSecModifyDate",
                    "mediaCreateDate", "dateTimeCreated", "MediaCreateDate", "DateTimeCreated",
                    "fileModifiedAt", "fileCreatedAt"
                ]
                date_taken_str = next((photo_metadata.get(field) for field in date_priority if photo_metadata.get(field)), None)
                
                if date_taken_str:
                    try:
                        photo_date = datetime.fromisoformat(date_taken_str.replace('Z', '+00:00'))
                        if photo_date.month == datetime.now().month and photo_date.day == datetime.now().day:
                            logger.debug(f"📸 Boost anniversaire pour {Path(media_path).name} (prise le {photo_date.strftime('%d/%m')})")
                            for _ in range(anniversary_boost_factor): playlist.append(media_path)
                    except Exception as e:
                        logger.debug(f"Erreur lors de la lecture de la date pour le boost anniversaire: {e}")
    return playlist


def arrange_playlist(playlist):
    """Les photos vues il y a le plus longtemps d'abord (voir utils/rotation.py)."""
    from utils import rotation, stats
    try:
        last = stats.per_image()["last"]
    except Exception as e:
        logger.warning(f"[Diaporama] Derniers affichages illisibles, ordre au hasard : {e}")
        last = {}
    return rotation.arrange(playlist, lambda p: last.get(stats.image_of(str(Path(p).relative_to(PREPARED_BASE_DIR))), 0),
                            layout_engine.is_message)

try:
    import RPi.GPIO as GPIO
    GPIO.setmode(GPIO.BCM) # Utiliser la numérotation BCM des pins
    GPIO_AVAILABLE = True
except ImportError:
    logger.debug(f"RPi.GPIO non disponible. Le contrôle du ventilateur est désactivé.")
    GPIO_AVAILABLE = False

def set_gpio_output(pin, state):
    """
    Définit l'état (HIGH/True ou LOW/False) d'un pin GPIO en sortie.

    Args:
        pin (int): Le numéro du pin GPIO (en numérotation BCM).
        state (bool): True pour HIGH (3.3V), False pour LOW (0V).

    Returns:
        None
    """
    if GPIO_AVAILABLE:
        try:
            GPIO.setup(pin, GPIO.OUT)
            GPIO.output(pin, GPIO.HIGH if state else GPIO.LOW)
        except Exception as e:
            logger.info(f"Erreur lors de la manipulation du GPIO {pin}: {e}")

def control_fan(temperature, threshold=55, pin=14):
    if temperature >= threshold:
        set_gpio_output(pin, True)
        # logger.info(f"Ventilateur activé (température : {temperature}°C, seuil : {threshold}°C)") # Commenté pour réduire le bruit dans les logs
    else:
        set_gpio_output(pin, False)

# --- Dispositions : compositions préparées en arrière-plan pour ne jamais ralentir le diaporama ---
# Une composition est préparée pour un emplacement précis de la playlist (les photos qui suivent, dans l'ordre).
RELOAD_FLAG = tmp_path("pimmich_reload.flag")  # voir utils/slideshow_manager.restart_slideshow_for_update
_live_arrivals = set()  # photos de la fête tout juste arrivées : montrées seules, en grand


FORCE_LAYOUT_FILE = tmp_path("pimmich_force_layout.json")


def pop_forced_layout():
    """Disposition demandée « maintenant » depuis l'interface (valable une fois, 2 minutes au plus)."""
    try:
        data = json.loads(FORCE_LAYOUT_FILE.read_text())
        FORCE_LAYOUT_FILE.unlink(missing_ok=True)
        if time.time() - data.get("requested", 0) < 120:
            return data.get("layout")
    except (OSError, ValueError):
        pass
    return None


















# --- QR code permanent vers la page invités (envoi de photos et de messages) ---
_guest_qr_cache = {"ip": None, "ip_time": 0, "key": None, "surface": None}


def _guest_qr_surface(size, caption):
    """Surface du QR code (avec sa légende), régénérée seulement si l'adresse IP ou la taille changent."""
    cache = _guest_qr_cache
    if time.time() - cache["ip_time"] > 300:  # l'adresse IP est relue toutes les 5 minutes
        cache["ip"], cache["ip_time"] = get_local_ip(), time.time()
    if not cache["ip"]:
        return None
    key = (cache["ip"], size, caption)
    if cache["key"] != key:
        qr = qrcode.QRCode(border=2)
        from utils.platform_info import guest_base_url
        qr.add_data(f"{guest_base_url(cache['ip'])}/upload")
        qr.make(fit=True)
        modules = qr.modules_count + 2 * qr.border
        qr.box_size = max(3, size // modules)  # nombre entier de pixels par case : QR net, facile à lire
        qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        size = qr_img.size[0]
        caption_font = pygame.font.Font(None, max(18, size // 6))
        text = caption_font.render(caption, True, (255, 255, 255))
        pad = max(6, size // 20)
        surface = pygame.Surface((max(size, text.get_width()) + 2 * pad, size + text.get_height() + 3 * pad), pygame.SRCALPHA)
        pygame.draw.rect(surface, (0, 0, 0, 150), surface.get_rect(), border_radius=pad * 2)
        surface.blit(pygame.image.frombytes(qr_img.tobytes(), qr_img.size, "RGB"), ((surface.get_width() - size) // 2, pad))
        surface.blit(text, ((surface.get_width() - text.get_width()) // 2, size + 2 * pad))
        cache["key"], cache["surface"] = key, surface
    return cache["surface"]


def draw_guest_qr(screen, screen_width, screen_height, config):
    from utils import party
    if party.active(config):
        return draw_party(screen, screen_width, screen_height, config)
    if not config.get("show_guest_qr", True):
        return
    try:
        size = max(90, int(min(screen_width, screen_height) * 0.12))
        surface = _guest_qr_surface(size, _("Photos & messages"))
        if surface is None:
            return
        margin = 15
        corner = config.get("guest_qr_position", "bottom_right")
        x = margin if corner.endswith("left") else screen_width - surface.get_width() - margin
        y = margin if corner.startswith("top") else screen_height - surface.get_height() - margin
        screen.blit(surface, (x, y))
    except Exception as e:
        logger.debug(f"QR code invités non affiché : {e}")


# --- Mode fête : QR code en grand, nom de la fête, prénom de l'invité qui vient d'envoyer la photo ---
CURRENT_SLIDE = {"path": None}
_party_cache = {"key": None, "surface": None}


_wifi_qr_cache = {"read": 0, "height": None, "surface": None}


def _wifi_qr_surface(height):
    """QR code « rejoindre le Wi-Fi » (mode fête), relu toutes les 10 minutes ; le mot de passe n'est gardé que dans
    l'image du QR code, en mémoire."""
    cache = _wifi_qr_cache
    if time.time() - cache["read"] < 600 and cache["height"] == height:
        return cache["surface"]
    cache.update(read=time.time(), height=height, surface=None)
    try:
        from utils import wifi_networks
        found = wifi_networks.join_payload()
        if not found:
            return None
        ssid, payload = found
        qr = qrcode.QRCode(border=2)
        qr.add_data(payload)
        qr.make(fit=True)
        caption_font = pygame.font.Font(None, max(18, height // 8))
        text = caption_font.render(_("Wi-Fi : %(name)s", name=ssid), True, (255, 255, 255))
        pad = max(6, height // 24)
        side = height - text.get_height() - 3 * pad
        qr.box_size = max(3, side // (qr.modules_count + 2 * qr.border))
        image = qr.make_image(fill_color="black", back_color="white").convert("RGB")
        surface = pygame.Surface((max(image.size[0], text.get_width()) + 2 * pad, image.size[1] + text.get_height() + 3 * pad), pygame.SRCALPHA)
        pygame.draw.rect(surface, (0, 0, 0, 150), surface.get_rect(), border_radius=pad * 2)
        surface.blit(pygame.image.frombytes(image.tobytes(), image.size, "RGB"), ((surface.get_width() - image.size[0]) // 2, pad))
        surface.blit(text, ((surface.get_width() - text.get_width()) // 2, image.size[1] + 2 * pad))
        cache["surface"] = surface
    except Exception as e:
        logger.debug(f"QR code Wi-Fi non affiché : {e.__class__.__name__}")
    return cache["surface"]


def draw_party(screen, screen_width, screen_height, config):
    from utils import party
    try:
        size = max(120, int(min(screen_width, screen_height) * 0.17))
        qr = _guest_qr_surface(size, _("Envoyez vos photos !"))
        margin = 18
        if qr is not None:
            screen.blit(qr, (screen_width - qr.get_width() - margin, screen_height - qr.get_height() - margin))
            wifi = _wifi_qr_surface(qr.get_height()) if party.state(config).get("wifi_qr") else None
            if wifi is not None:  # à gauche du QR code d'envoi : d'abord le Wi-Fi, puis les photos
                screen.blit(wifi, (screen_width - qr.get_width() - wifi.get_width() - 2 * margin, screen_height - wifi.get_height() - margin))
        author = party.author_of(CURRENT_SLIDE["path"])
        name = party.state(config).get("name") or ""
        key = (author, name, screen_width)
        if _party_cache["key"] != key:
            font = pygame.font.Font(None, max(28, screen_height // 18))
            lines = [text for text in ((_("Photo de %(name)s", name=author) if author else ""), name) if text]
            if lines:
                renders = [font.render(text, True, (255, 255, 255)) for text in lines[:1]]
                pad = max(10, screen_height // 80)
                width = max(r.get_width() for r in renders) + 2 * pad
                height = sum(r.get_height() for r in renders) + 2 * pad
                surface = pygame.Surface((width, height), pygame.SRCALPHA)
                pygame.draw.rect(surface, (120, 40, 160, 190), surface.get_rect(), border_radius=pad * 2)
                surface.blit(renders[0], (pad, pad))
                _party_cache["surface"] = surface
            else:
                _party_cache["surface"] = None
            _party_cache["key"] = key
        if _party_cache["surface"] is not None:
            screen.blit(_party_cache["surface"], (margin, screen_height - _party_cache["surface"].get_height() - margin))
    except Exception as e:
        logger.debug(f"Mode fête : bandeau non affiché ({e})")


# --- Point d'accès de secours (aucun réseau Wi-Fi connu) : comment s'y connecter ---
_hotspot_cache = {"read": 0, "state": None, "key": None, "surface": None}


def _hotspot_surface(state, width):
    from utils import hotspot
    qr = qrcode.QRCode(border=2)
    qr.add_data(hotspot.qr_payload(state["ssid"], state["password"]))
    qr.make(fit=True)
    side = max(120, int(width * 0.11))
    qr.box_size = max(3, side // (qr.modules_count + 4))
    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    title_font = pygame.font.Font(None, max(26, width // 42))
    font = pygame.font.Font(None, max(22, width // 56))
    lines = [(title_font, _("Pas de réseau Wi-Fi connu"), (255, 214, 120)),
             (font, _("1. Connectez votre téléphone au Wi-Fi « %(ssid)s »", ssid=state["ssid"]), (255, 255, 255)),
             (font, _("Mot de passe : %(password)s", password=state["password"]), (255, 255, 255)),
             (font, _("2. Ouvrez http://%(address)s puis Système > Réseau", address=state["address"]), (255, 255, 255))]
    rendered = [f.render(text, True, color) for f, text, color in lines]
    pad = max(12, width // 120)
    text_w = max(r.get_width() for r in rendered)
    text_h = sum(r.get_height() + pad // 2 for r in rendered)
    surface = pygame.Surface((qr_img.size[0] + text_w + 3 * pad, max(qr_img.size[1], text_h) + 2 * pad), pygame.SRCALPHA)
    pygame.draw.rect(surface, (0, 0, 0, 190), surface.get_rect(), border_radius=pad)
    surface.blit(pygame.image.frombytes(qr_img.tobytes(), qr_img.size, "RGB"), (pad, (surface.get_height() - qr_img.size[1]) // 2))
    y = (surface.get_height() - text_h) // 2
    for r in rendered:
        surface.blit(r, (qr_img.size[0] + 2 * pad, y))
        y += r.get_height() + pad // 2
    return surface


def draw_hotspot_card(screen, screen_width, screen_height):
    """Point d'accès de secours ouvert : son nom, son mot de passe et un QR code pour s'y connecter."""
    cache = _hotspot_cache
    if time.time() - cache["read"] > 5:
        from utils import hotspot
        cache["read"], cache["state"] = time.time(), hotspot.state()
    state = cache["state"]
    if not state:
        return
    try:
        key = (state.get("ssid"), state.get("password"), screen_width)
        if cache["key"] != key:
            cache["key"], cache["surface"] = key, _hotspot_surface(state, screen_width)
        surface = cache["surface"]
        screen.blit(surface, ((screen_width - surface.get_width()) // 2, screen_height - surface.get_height() - 20))
    except Exception as e:
        logger.debug(f"Instructions du point d'accès non affichées : {e}")


# --- Morceau en cours (Spotify, AirPlay, musique du diaporama) ---
_background_music_state = {"paused": False, "checked": 0, "held": False}
_now_playing_cache = {"read": 0, "info": None, "key": None, "surface": None}
NOW_PLAYING_SECONDS = 12  # mode « à chaque nouveau morceau » : durée d'affichage


def sync_background_music():
    """Met la musique du diaporama en pause pendant que Spotify ou AirPlay joue, puis la reprend."""
    state = _background_music_state
    if time.time() - state["checked"] < 1 or not pygame.mixer.get_init():
        return
    state["checked"] = time.time()
    try:
        command = music_remote.pop_command()  # télécommande de l'interface
        if command == "pause" and pygame.mixer.music.get_busy():
            pygame.mixer.music.pause()
            state["held"] = True
        elif command == "play" and state.get("held"):
            pygame.mixer.music.unpause()
            state["held"] = False
        if state.get("held"):
            return  # mise en pause depuis l'interface : on ne la reprend pas automatiquement
        external = now_playing.external_playing()
        if external and not state["paused"] and pygame.mixer.music.get_busy():
            pygame.mixer.music.pause()
            state["paused"] = True
            now_playing.update("pimmich", state="paused")
        elif not external and state["paused"]:
            pygame.mixer.music.unpause()
            state["paused"] = False
            now_playing.update("pimmich", state="playing")
    except Exception as e:
        logger.debug(f"Musique de fond : synchronisation impossible : {e}")


def _now_playing_info():
    cache = _now_playing_cache
    if time.time() - cache["read"] > 0.5:  # fichier relu au plus deux fois par seconde
        cache["read"], cache["info"] = time.time(), now_playing.current()
    return cache["info"]


def now_playing_visible(config):
    """Morceau à afficher maintenant (selon le réglage), sinon None."""
    mode = config.get("now_playing_display", "change")
    info = _now_playing_info()
    if mode == "off" or not info:
        return None
    if mode == "change" and time.time() - info.get("changed", 0) > NOW_PLAYING_SECONDS:
        return None
    return info


def now_playing_key(config):
    """Change quand le lecteur doit être redessiné (nouveau morceau, apparition, disparition)."""
    info = now_playing_visible(config)
    return (info.get("title"), info.get("artist"), info.get("cover")) if info else None


def _np_font(size, bold=False):
    path = f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf"
    return pygame.font.Font(path if os.path.exists(path) else None, size)


def _ellipsize(font, text, max_width):
    if font.size(text)[0] <= max_width:
        return text
    while text and font.size(text + "…")[0] > max_width:
        text = text[:-1]
    return text.rstrip() + "…"


def _now_playing_surface(info, screen_width, screen_height):
    cache = _now_playing_cache
    key = (info.get("title"), info.get("artist"), info.get("cover"), screen_width, screen_height)
    if cache["key"] == key:
        return cache["surface"]
    unit = max(48, int(min(screen_width, screen_height) * 0.06))  # hauteur de la pochette
    pad = max(8, unit // 6)
    title_font, artist_font = _np_font(max(14, int(unit * 0.32)), bold=True), _np_font(max(12, int(unit * 0.27)))
    max_text = int(screen_width * 0.28)
    title = title_font.render(_ellipsize(title_font, info.get("title", ""), max_text), True, (255, 255, 255))
    artist_text = info.get("artist") or ""
    artist = artist_font.render(_ellipsize(artist_font, artist_text, max_text), True, (215, 215, 215)) if artist_text else None
    text_width = max(title.get_width(), artist.get_width() if artist else 0)
    surface = pygame.Surface((unit + text_width + 3 * pad, unit + 2 * pad), pygame.SRCALPHA)
    pygame.draw.rect(surface, (0, 0, 0, 140), surface.get_rect(), border_radius=unit // 3)
    cover = None
    if info.get("cover") and os.path.exists(info["cover"]):
        try:
            cover_img = Image.open(info["cover"]).convert("RGB")
            cover_img = ImageOps.fit(cover_img, (unit, unit))
            cover = pygame.image.frombytes(cover_img.tobytes(), cover_img.size, "RGB")
        except Exception:
            cover = None
    if cover:
        surface.blit(cover, (pad, pad))
    else:  # pas de pochette : petite note de musique dessinée
        box = pygame.Rect(pad, pad, unit, unit)
        pygame.draw.rect(surface, (79, 70, 229, 230), box, border_radius=unit // 5)
        cx, cy, r = box.x + unit * 0.42, box.y + unit * 0.68, max(3, unit // 9)
        pygame.draw.circle(surface, (255, 255, 255), (int(cx), int(cy)), r)
        pygame.draw.line(surface, (255, 255, 255), (int(cx + r - 1), int(cy)), (int(cx + r - 1), int(box.y + unit * 0.25)), max(2, unit // 22))
        pygame.draw.line(surface, (255, 255, 255), (int(cx + r - 1), int(box.y + unit * 0.25)), (int(cx + r + unit * 0.2), int(box.y + unit * 0.33)), max(2, unit // 22))
    x = unit + 2 * pad
    if artist:
        top = pad + (unit - title.get_height() - artist.get_height()) // 2
        surface.blit(title, (x, top))
        surface.blit(artist, (x, top + title.get_height()))
    else:
        surface.blit(title, (x, pad + (unit - title.get_height()) // 2))
    cache["key"], cache["surface"] = key, surface
    return surface


def draw_now_playing(screen, screen_width, screen_height, config):
    """Petit lecteur discret : pochette, titre et artiste du morceau en cours."""
    try:
        info = now_playing_visible(config)
        if not info:
            return
        surface = _now_playing_surface(info, screen_width, screen_height)
        margin = 15
        corner = config.get("now_playing_position", "bottom_left")
        x = margin if corner.endswith("left") else screen_width - surface.get_width() - margin
        y = margin if corner.startswith("top") else screen_height - surface.get_height() - margin
        qr = _guest_qr_cache.get("surface")
        if config.get("show_guest_qr", True) and qr is not None and corner == config.get("guest_qr_position", "bottom_right"):
            y += (qr.get_height() + margin) * (1 if corner.startswith("top") else -1)  # au-dessus (ou en dessous) du QR code
        screen.blit(surface, (x, y))
    except Exception as e:
        logger.debug(f"Lecteur non affiché : {e}")


# New function to draw the overlay elements (clock, date, weather)
_caption_overlay_cache = {}


def _caption_overlay(text, style, width, height):
    """Calque pygame transparent portant la légende (mis en cache : le même texte revient souvent)."""
    key = (text, json.dumps(style, sort_keys=True), width, height)
    if key not in _caption_overlay_cache:
        if len(_caption_overlay_cache) > 8:
            _caption_overlay_cache.clear()
        image = captions.overlay(text, style, width, height)
        _caption_overlay_cache[key] = pygame.image.frombytes(image.tobytes(), image.size, "RGBA").convert_alpha()
    return _caption_overlay_cache[key]


def display_metadata(path):
    """Métadonnées affichées : celles d'Immich, complétées par l'index des photos (date et GPS, toutes sources)."""
    meta = dict(get_photo_metadata(path) or {})
    entry = photo_index.info(path, _photo_index_cache or None)
    if entry.get("date") and not any(meta.get(k) for k in ("dateTimeOriginal", "DateTimeOriginal", "subSecDateTimeOriginal", "createDate", "CreateDate")):
        meta["dateTimeOriginal"] = entry["date"]
    if entry.get("lat") is not None and meta.get("latitude") is None:
        meta["latitude"], meta["longitude"] = entry["lat"], entry["lon"]
    if not meta.get("city") and meta.get("latitude") is not None:  # lieu connu (cache OpenStreetMap), toutes sources
        from utils import geocode
        place = geocode.cached(meta["latitude"], meta["longitude"])
        if place:
            meta["city"], meta["country"] = place.get("city", ""), place.get("country", "")
    return meta


_memory_banner_cache = {"key": None, "surface": None}


def memory_years(photo_metadata, today=None):
    """Photo prise un jour comme aujourd'hui, les années précédentes : (années, date), sinon None."""
    raw = next((photo_metadata.get(k) for k in ("dateTimeOriginal", "DateTimeOriginal", "subSecDateTimeOriginal", "createDate", "CreateDate")
                if photo_metadata and photo_metadata.get(k)), None)
    if not raw:
        return None
    try:
        taken = datetime.fromisoformat(str(raw).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None
    today = today or datetime.now()
    if taken.month == today.month and taken.day == today.day and taken.year < today.year:
        return today.year - taken.year, taken
    return None


def draw_memory_banner(screen, screen_width, screen_height, config, photo_metadata):
    """Ruban « Il y a 5 ans · 10 octobre 2021 » sur les photos prises un jour comme aujourd'hui."""
    if not config.get("memories_banner", True):
        return
    found = memory_years(photo_metadata)
    if not found:
        return
    years, taken = found
    try:
        key = (years, taken.date(), screen_width)
        cache = _memory_banner_cache
        if cache["key"] != key:
            unit = max(40, int(min(screen_width, screen_height) * 0.05))
            big, small = _np_font(int(unit * 0.62), bold=True), _np_font(int(unit * 0.4))
            title = big.render((_("Il y a %(num)d an") if years == 1 else _("Il y a %(num)d ans")) % {"num": years}, True, (60, 36, 6))
            months = [_("janvier"), _("février"), _("mars"), _("avril"), _("mai"), _("juin"), _("juillet"), _("août"),
                      _("septembre"), _("octobre"), _("novembre"), _("décembre")]
            sub = small.render(f"{taken.day} {months[taken.month - 1]} {taken.year}", True, (90, 60, 20))
            pad = unit // 3
            width = max(title.get_width(), sub.get_width()) + unit + 3 * pad
            surface = pygame.Surface((width, title.get_height() + sub.get_height() + 2 * pad), pygame.SRCALPHA)
            pygame.draw.rect(surface, (255, 214, 120, 235), surface.get_rect(), border_radius=surface.get_height() // 2)
            star_r = unit // 2.6
            cx, cy = pad + unit // 2, surface.get_height() // 2
            points = [(cx + (star_r if i % 2 == 0 else star_r * 0.45) * math.cos(-math.pi / 2 + i * math.pi / 5),
                       cy + (star_r if i % 2 == 0 else star_r * 0.45) * math.sin(-math.pi / 2 + i * math.pi / 5)) for i in range(10)]
            pygame.draw.polygon(surface, (200, 120, 10), points)
            x = unit + 2 * pad
            surface.blit(title, (x, pad))
            surface.blit(sub, (x, pad + title.get_height()))
            cache["key"], cache["surface"] = key, surface
        surface = _memory_banner_cache["surface"]
        screen.blit(surface, ((screen_width - surface.get_width()) // 2, int(screen_height * 0.03)))
    except Exception as e:
        logger.debug(f"Ruban « Ce jour-là » non affiché : {e}")


_moon_icon_cache = {}


def _sun_icon(size, rising):
    """Petit soleil à l'horizon, avec une flèche vers le haut (lever) ou vers le bas (coucher)."""
    surface = pygame.Surface((size, size), pygame.SRCALPHA)
    color = (255, 200, 80) if rising else (255, 140, 60)
    cx, horizon, r = size // 2, int(size * 0.72), max(3, size // 4)
    pygame.draw.circle(surface, color, (cx, horizon), r, draw_top_right=True, draw_top_left=True)
    pygame.draw.line(surface, color, (1, horizon), (size - 2, horizon), max(1, size // 14))
    tip, base = (int(size * 0.08), int(size * 0.32)) if rising else (int(size * 0.32), int(size * 0.08))
    pygame.draw.polygon(surface, color, [(cx, tip), (cx - size // 7, base), (cx + size // 7, base)])
    return surface


def _moon_icon(size, age):
    key = (size, round(age))
    if key not in _moon_icon_cache:
        from utils import sky
        image = sky.moon_image(size, age)
        _moon_icon_cache.clear()
        _moon_icon_cache[key] = pygame.image.frombytes(image.tobytes(), image.size, "RGBA")
    return _moon_icon_cache[key]


def sun_moon_elements(config, main_font, separator):
    """Éléments du bandeau : ☀ lever, coucher, et la lune du jour."""
    from utils import sky
    info = sky.today(config)
    size = main_font.get_height()
    elements = [{'type': 'text', 'text': separator}]
    for key, rising in (("sunrise", True), ("sunset", False)):
        moment = info.get(key)
        if moment:
            elements.append({'type': 'icon', 'surface': _sun_icon(size, rising), 'padding': 6})
            elements.append({'type': 'text', 'text': " " + moment.strftime("%H:%M") + " "})
    elements.append({'type': 'icon', 'surface': _moon_icon(int(size * 0.8), info["moon"]["age"]), 'padding': 8})
    return elements


_scaled_fonts = {}


def _scaled_font(config, main_font, ratio):
    """Police de l'heure à une autre taille (seconde ligne : date et météo)."""
    size = max(10, int(main_font.get_height() * ratio * 0.85))
    path = config.get("clock_font_path", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    key = (path, size)
    if key not in _scaled_fonts:
        try:
            _scaled_fonts[key] = pygame.font.Font(path, size)
        except Exception:
            _scaled_fonts[key] = pygame.font.SysFont("Arial", size)
    return _scaled_fonts[key]


def _render_clock_row(row, font, text_color, outline_color):
    """Une ligne de l'horloge (textes avec contour, icônes à la hauteur du texte) sur une surface transparente."""
    height = font.get_height()
    parts = []
    for el in row:
        if el['type'] == 'text':
            surface = font.render(el['text'], True, text_color)
            parts.append(('text', el, surface.get_width() + 4, surface.get_height() + 4))
        else:
            icon = el['surface']
            if icon.get_height() != height:
                icon = pygame.transform.smoothscale(icon, (max(1, int(icon.get_width() * height / icon.get_height())), height))
            parts.append(('icon', dict(el, surface=icon), icon.get_width() + el.get('padding', 0), icon.get_height()))
    width = sum(p[2] for p in parts) or 1
    row_height = max([p[3] for p in parts] + [height]) or 1
    surface = pygame.Surface((width, row_height), pygame.SRCALPHA)
    x = 0
    for kind, el, w, h in parts:
        if kind == 'text':
            if el.get('visible', True):
                draw_text_with_outline(surface, el['text'], font, text_color, outline_color, (x + 2, (row_height - h) // 2 + 2), anchor="topleft")
        else:
            x += el.get('padding', 0)
            if el.get('visible', True):
                surface.blit(el['surface'], (x, (row_height - el['surface'].get_height()) // 2))
            x -= el.get('padding', 0)
        x += w
    return surface


def bingo_key():
    """Change quand le bingo commence, finit ou a un nouveau gagnant (l'écran est alors redessiné)."""
    try:
        from utils import family_game
        state = family_game.current()
        if family_game.phase(state)[0] != "bingo":
            return None
        fresh = any(time.time() - w["at"] < 15 for w in state.get("winners", []))
        return (len(state.get("winners", [])), fresh)
    except Exception:
        return None


def draw_bingo(screen, screen_width, screen_height):
    try:
        from utils import family_game, game_screen
        state = family_game.current()
        if family_game.phase(state)[0] != "bingo":
            return
        banner = game_screen.bingo_banner(state, time.time(), screen_width, screen_height, _)
        surface = pygame.image.frombytes(banner.tobytes(), banner.size, "RGBA")
        screen.blit(surface, ((screen_width - surface.get_width()) // 2, 12))
    except Exception as e:
        logger.debug(f"Bingo : bandeau non affiché ({e})")


def draw_overlay(screen, screen_width, screen_height, config, main_font, photo_metadata=None):
    draw_guest_qr(screen, screen_width, screen_height, config)
    draw_bingo(screen, screen_width, screen_height)
    draw_hotspot_card(screen, screen_width, screen_height)
    draw_memory_banner(screen, screen_width, screen_height, config, photo_metadata)
    sync_background_music()
    draw_now_playing(screen, screen_width, screen_height, config)
    now = datetime.now()
    text_color = parse_color(config.get("clock_color", "#FFFFFF"))
    outline_color = parse_color(config.get("clock_outline_color", "#000000"))
    display_telegram_notification_overlay = config.get("display_telegram_notification_overlay", True)
    country_codes = load_country_codes()


    # --- Météo et Prévisions ---
    weather_and_forecast = None
    if config.get("show_weather", False):
        weather_and_forecast = get_weather_and_forecast(config)

    if config.get("show_clock", False):
        separator = "  |  "
        icon_padding = 10

        # --- Préparation des éléments à afficher ---
        elements = []

        # Heure
        time_str = now.strftime(config.get("clock_format", "%H:%M"))
        elements.append({'type': 'text', 'text': time_str})

        # Date
        if config.get("show_date", False):
            date_str = now.strftime(config.get("date_format", "%A %d %B %Y"))
            elements.append({'type': 'text', 'text': separator + date_str})

        # Météo Actuelle (utilisant les données déjà récupérées)
        if weather_and_forecast and weather_and_forecast.get('current'):
            try:
                current_weather = weather_and_forecast['current']
                icon_code = current_weather['weather'][0]['icon']
                icon_surface = load_icon(icon_code, main_font.get_height(), is_weather_icon=True)
                if icon_surface:
                    elements.append({'type': 'icon', 'surface': icon_surface, 'padding': icon_padding})

                temp = round(current_weather['main']['temp'])
                description = current_weather['weather'][0]['description'].capitalize()
                weather_str = f"{temp}°C, {description}"
                elements.append({'type': 'text', 'text': " " + weather_str})
            except Exception as e:
                logger.info(f"[Display] Erreur préparation météo actuelle: {e}")

        # Lever / coucher du soleil et phase de la lune (calculés sur le cadre)
        if config.get("show_sun_moon", False):
            try:
                elements.extend(sun_moon_elements(config, main_font, separator))
            except Exception as e:
                logger.debug(f"[Display] Soleil et lune : {e}")

        # --- Prévisions sur 3 jours ---
        if weather_and_forecast and weather_and_forecast.get('forecast'):
            for forecast_day in weather_and_forecast.get('forecast', []):
                try:
                    elements.append({'type': 'text', 'text': separator})

                    # Icône pour le jour de prévision
                    icon_code = forecast_day.get('icon')
                    if icon_code:
                        icon_surface = load_icon(icon_code, main_font.get_height(), is_weather_icon=True)
                        if icon_surface:
                            elements.append({'type': 'icon', 'surface': icon_surface, 'padding': icon_padding})

                    # Texte de la prévision
                    day_name = forecast_day.get('day', '')
                    temp_str = f"{forecast_day['max_temp']}°/{forecast_day['min_temp']}°"
                    weather_str = f"{day_name}: {temp_str}"
                    elements.append({'type': 'text', 'text': " " + weather_str})
                except (IndexError, KeyError) as e:
                    logger.info(f"[Display] Erreur préparation météo pour un jour: {e}")

        if display_telegram_notification_overlay:
            # --- Compteur de cartes postales du jour ---
            today_postcard_count = get_today_postcard_count()
            if today_postcard_count > 0:
                elements.append({'type': 'text', 'text': separator})

                # --- Logique de clignotement ---
                global _envelope_blink_end_time
                is_blinking = _envelope_blink_end_time and datetime.now() < _envelope_blink_end_time
                
                icon_surface = load_icon("postale", main_font.get_height(), is_weather_icon=False)
                if icon_surface:
                    # On ajoute toujours l'icône à la liste pour la largeur, mais on contrôle sa visibilité
                    should_draw_icon = not is_blinking or (is_blinking and datetime.now().second % 2 == 0)
                    elements.append({'type': 'icon', 'surface': icon_surface, 'padding': icon_padding, 'visible': should_draw_icon})
                
                # Texte du compteur
                elements.append({'type': 'text', 'text': f" {today_postcard_count}"})


        # --- Mise en page : une ligne, ou l'heure en grand puis le reste en dessous ; jamais plus large que l'écran ---
        stacked = config.get("clock_layout", "line") == "stacked" and len(elements) > 1
        rows = [elements[:1], elements[1:]] if stacked else [elements]
        if stacked and rows[1] and rows[1][0].get('type') == 'text' and rows[1][0]['text'].startswith(separator):
            rows[1][0] = dict(rows[1][0], text=rows[1][0]['text'][len(separator):])  # pas de « | » en début de ligne
        try:
            second_ratio = max(0.3, min(1.0, int(config.get("clock_second_line_percent", 55)) / 100))
        except (TypeError, ValueError):
            second_ratio = 0.55
        margin = 20
        row_surfaces = []
        for index, row in enumerate(rows):
            if not row:
                continue
            font = main_font
            if stacked and index == 1:
                font = _scaled_font(config, main_font, second_ratio)
            row_surfaces.append(_render_clock_row(row, font, text_color, outline_color))
        widest = max((r.get_width() for r in row_surfaces), default=0)
        available = screen_width - 2 * margin
        if widest > available:  # trop large (météo, prévisions...) : tout est réduit pour tenir dans l'écran
            factor = available / widest
            row_surfaces = [pygame.transform.smoothscale(r, (max(1, int(r.get_width() * factor)), max(1, int(r.get_height() * factor))))
                            for r in row_surfaces]
        total_height = sum(r.get_height() for r in row_surfaces) + 4 * max(0, len(row_surfaces) - 1)
        block_width = max((r.get_width() for r in row_surfaces), default=0)

        offset_x = int(config.get("clock_offset_x", 0))
        offset_y = int(config.get("clock_offset_y", 0))
        position = config.get("clock_position", "center")

        def row_x(width):
            if position == "left":
                x = margin + offset_x
            elif position == "right":
                x = screen_width - margin - width + offset_x
            else:  # center
                x = (screen_width - width) // 2 + offset_x
            return max(0, min(screen_width - width, x))

        # Positionner le bloc en haut de l'écran avec un padding de 15px
        block_y = 15 + offset_y

        # --- Fond : bandeau sur toute la largeur, ou cadre arrondi autour du texte ---
        if config.get("clock_background_enabled", False) and row_surfaces:
            bg_color_rgba = parse_color(config.get("clock_background_color", "#00000080"))
            if len(bg_color_rgba) == 3:
                bg_color_rgba = bg_color_rgba + (128,)  # semi-transparence par défaut
            if config.get("clock_background_style", "band") == "box":
                pad = 14
                box = pygame.Surface((block_width + 2 * pad, total_height + 2 * pad), pygame.SRCALPHA)
                pygame.draw.rect(box, bg_color_rgba, box.get_rect(), border_radius=18)
                screen.blit(box, (row_x(block_width) - pad, block_y - pad))
            else:
                bg_surface = pygame.Surface((screen_width, total_height + 20), pygame.SRCALPHA)
                bg_surface.fill(bg_color_rgba)
                screen.blit(bg_surface, (0, block_y - 10))

        # --- Dessin des lignes ---
        current_y = block_y
        for row_surface in row_surfaces:
            x = row_x(row_surface.get_width()) if position != "center" or not stacked else (screen_width - row_surface.get_width()) // 2 + offset_x
            screen.blit(row_surface, (x, current_y))
            current_y += row_surface.get_height() + 4

        # --- Bloc du bas pour les marées ---
        if config.get("show_tides", False):
            tides_data = get_tides(config)
            tide_text = None
            font_to_use = main_font

            if tides_data:
                tide_parts = []
                today = datetime.now().date()
                tomorrow = today + timedelta(days=1)
                day_map = {'Mon':'Lun', 'Tue':'Mar', 'Wed':'Mer', 'Thu':'Jeu', 'Fri':'Ven', 'Sat':'Sam', 'Sun':'Dim'}

                # Afficher les 4 prochaines marées pour avoir une bonne visibilité sur les jours à venir
                for tide in tides_data[:4]:
                    tide_dt = datetime.fromisoformat(tide['time']).astimezone()
                    tide_date = tide_dt.date()

                    if tide_date == today: day_str = "Auj."
                    elif tide_date == tomorrow: day_str = "Dem."
                    else: day_str = day_map.get(tide_dt.strftime('%a'), tide_dt.strftime('%a'))

                    type_str = "PM" if tide['type'] == 'high' else "BM"
                    time_str = tide_dt.strftime('%H:%M')
                    
                    tide_parts.append(f"{day_str} {type_str}: {time_str}")
                
                if tide_parts:
                    tide_text = " | ".join(tide_parts)
            else:
                # Afficher un message si les données ne sont pas disponibles mais que la fonction est activée
                tide_text = _("Données de marée non disponibles")
                try:
                    # Utiliser une police légèrement plus petite pour le message d'erreur
                    font_path = config.get("clock_font_path", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
                    font_size = int(main_font.get_height() * 0.8) # 80% de la taille de la police principale
                    font_to_use = pygame.font.Font(font_path, font_size)
                except Exception as e:
                    logger.info(f"[Display] Erreur chargement police pour message marée: {e}")
                    font_to_use = main_font # Fallback

            if tide_text:
                tide_offset_x = int(config.get("tide_offset_x", 0))
                tide_offset_y = int(config.get("tide_offset_y", 0))

                tide_surface = font_to_use.render(tide_text, True, text_color)
                tide_rect = tide_surface.get_rect(centerx=(screen_width // 2) + tide_offset_x, bottom=(screen_height - 15) + tide_offset_y)

                # --- Ajout du fond pour les marées ---
                if config.get("clock_background_enabled", False):
                    bg_color_hex = config.get("clock_background_color", "#00000080")
                    bg_color_rgba = parse_color(bg_color_hex)

                    if len(bg_color_rgba) == 3:
                        bg_color_rgba = bg_color_rgba + (128,)

                    # Créer une surface de fond sur toute la largeur de l'écran
                    bg_height = tide_rect.height + 10  # Ajouter 5px de padding en haut et en bas
                    bg_surface = pygame.Surface((screen_width, bg_height), pygame.SRCALPHA)
                    bg_surface.fill(bg_color_rgba)
                    # Positionner le fond verticalement pour qu'il encadre le texte
                    screen.blit(bg_surface, (0, tide_rect.top - 5))

                draw_text_with_outline(screen, tide_text, font_to_use, text_color, outline_color, tide_rect.topleft, anchor="topleft")


    # --- Modification Sigalou 25/01/2026 - Affichage des métadonnées photo en bas de l'écran ---
    # Ce bloc affiche la date de prise de vue et/ou la localisation de la photo
    # si ces informations sont disponibles dans les métadonnées Immich
    has_any_date = False
    if photo_metadata is not None:
        has_any_date = any(photo_metadata.get(field) for field in [
            "SubSecDateTimeOriginal", "DateTimeOriginal", "SubSecCreateDate", 
            "CreateDate", "SubSecModifyDate", "MediaCreateDate", "DateTimeCreated", 
            "subSecDateTimeOriginal", "dateTimeOriginal", "subSecCreateDate", "createDate",
            "subSecModifyDate", "modifyDate", "mediaCreateDate", "dateTimeCreated",
            "fileModifiedAt", "fileCreatedAt"
        ])

    if photo_metadata and (has_any_date or config.get("show_photo_location", False)):
    
    
    
        metadata_elements = []
        metadata_separator = "  •  "

        # Extraction de la date de prise de vue (priorité 16 champs)
        date_priority = [
            "subSecDateTimeOriginal", "dateTimeOriginal", "SubSecDateTimeOriginal", "DateTimeOriginal",
            "subSecCreateDate", "createDate", "SubSecCreateDate", "CreateDate",
            "subSecModifyDate", "modifyDate", "SubSecModifyDate",
            "mediaCreateDate", "dateTimeCreated", "MediaCreateDate", "DateTimeCreated",
            "fileModifiedAt", "fileCreatedAt"
        ]
        date_candidates = [photo_metadata.get(field) for field in date_priority]
        date_taken_str = next((d for d in date_candidates if d), None)

        # Affichage de la date de prise de vue
        if config.get("show_photo_date", False) and date_taken_str:
            try:
                photo_date = datetime.fromisoformat(date_taken_str.replace('Z', '+00:00'))
                photo_date_format = config.get("photo_date_format", "%d %B %Y")
                metadata_elements.append(photo_date.strftime(photo_date_format))
            except Exception as e:
                logger.info(f"[Display] Erreur formatage date : {e}")

        # Mention "Anniversaire" (Il y a X ans)
        if config.get("anniversary_boost_enabled", True) and date_taken_str and not config.get("memories_banner", True):
            try:
                p_date = datetime.fromisoformat(date_taken_str.replace('Z', '+00:00'))
                now = datetime.now()
                if p_date.month == now.month and p_date.day == now.day:
                    years_ago = now.year - p_date.year
                    if years_ago > 0:
                        msg = _("(Anniversaire) Il y a %(num)d an") if years_ago == 1 else _("(Anniversaire) Il y a %(num)d ans")
                        metadata_elements.append(msg % {"num": years_ago})
            except:
                pass

        # Localisation
        if config.get("show_photo_location", False):
            location_format = config.get("photo_location_format", "city_country")

            if location_format == "city":
                location_str = photo_metadata.get("city", "")
            elif location_format == "country":
                location_str = photo_metadata.get("country", "")
            else:  # city_country (par défaut)
                city = photo_metadata.get("city", "")
                country = photo_metadata.get("country", "")
                if city and country:
                    location_str = f"{city}, {country}"
                else:
                    location_str = city or country

            if location_str:
                metadata_elements.append(location_str)

        # Assembler et afficher les métadonnées
        if metadata_elements:
            metadata_text = metadata_separator.join(metadata_elements)
            # Style des infos réglé dans l'éditeur de légendes (police, fond, contour, position...)
            screen.blit(_caption_overlay(metadata_text, captions.style_for(config, "metadata"), screen_width, screen_height), (0, 0))
    # --- Fin Modification Sigalou 25/01/2026 ---

        # --- DRAPEAU PAYS en haut à droite (ajout Sigalou 29/01/2026) ---
        if photo_metadata and config.get("show_country_flag", True):
            
            if country:
                iso_code = country_codes.get(country.lower())
                iso_code_country_flag_url = None   

                if iso_code:
                    iso_code_country_flag_url = f"{iso_code}.png"
                #else:
                    #flag_url = None A VOIR SI ON AJOUTE UN DRAPEAU QUI DIT QUE C EST INCONNU
                    try:
                        import requests
                        from PIL import Image
                        from io import BytesIO
                        
                        flag_size = config.get("country_flag_size", "128x96")
                        flag_url = f"https://flagcdn.com/{flag_size}/{iso_code_country_flag_url}"
                            
                        response = requests.get(flag_url, timeout=1.5)
                        if response.status_code == 200:
                            flag_pil = Image.open(BytesIO(response.content)).convert('RGBA')
                            
                            
                            # --- AJOUT : Appliquer une opacité au drapeau ---
                            opacity = config.get("country_flag_opacity", 0.7)
                            # Séparer les canaux RGBA
                            r, g, b, a = flag_pil.split()
                            # Réduire l'opacité du canal alpha
                            a = a.point(lambda p: int(p * opacity))
                            # Recombiner les canaux
                            flag_pil = Image.merge('RGBA', (r, g, b, a))
                            # --- FIN AJOUT ---
                            
                            flag_surf = pygame.image.frombytes(
                                flag_pil.tobytes(), flag_pil.size, flag_pil.mode
                            )
                            
                            # Positionnement du drapeau
                            flag_position = config.get("country_flag_position", "top_right")
                            flag_offset_x = int(config.get("country_flag_offset_x", 15))
                            flag_offset_y = int(config.get("country_flag_offset_y", 15))

                            if flag_position == "top_left":
                                flag_rect = flag_surf.get_rect(topleft=(flag_offset_x, flag_offset_y))
                            elif flag_position == "bottom_left":
                                flag_rect = flag_surf.get_rect(bottomleft=(flag_offset_x, screen_height - flag_offset_y))
                            elif flag_position == "bottom_right":
                                flag_rect = flag_surf.get_rect(bottomright=(screen_width - flag_offset_x, screen_height - flag_offset_y))
                            else: # top_right (default)
                                flag_rect = flag_surf.get_rect(topright=(screen_width - flag_offset_x, flag_offset_y))
                            
                            screen.blit(flag_surf, flag_rect)
                            
                    except ImportError:
                        logger.info(f"[Display] pip install requests pillow")
                    except Exception as e:
                        pass  # Silencieux
        # --- Fin DRAPEAU ---

def display_title_slide(screen, screen_width, screen_height, title, duration, config, photos_for_slide=None):
    """Affiche un écran titre avec le nom de la playlist et un pêle-mêle de photos."""
    logger.info(f"📸 Affichage de l'écran titre : '{title}'")
 
    # --- NOUVEAU: Charger les images des punaises en tant qu'images PIL ---
    thumbtack_pil_images = []
    try:
        icons_dir = Path(BASE_DIR) / 'static' / 'icons'
        # On cherche des punaises de différentes couleurs
        thumbtack_paths = list(icons_dir.glob('thumbtack_*.png'))
        if thumbtack_paths:
            for tack_path in thumbtack_paths:
                tack_img = Image.open(str(tack_path)).convert("RGBA")
                # Redimensionner à une taille raisonnable (ex: 40x40 pixels)
                tack_img.thumbnail((40, 40), Image.Resampling.LANCZOS)
                thumbtack_pil_images.append(tack_img)
        else:
            logger.info(f"[Title Slide] Avertissement: Aucune image de punaise (thumbtack_*.png) trouvée dans static/icons/.")
    except Exception as e:
        logger.info(f"[Title Slide] Avertissement: Impossible de charger les punaises: {e}")

    # Créer une surface temporaire pour dessiner tous les éléments avant de les afficher
    # Cela évite les problèmes de rafraîchissement et garantit que tout est dessiné dans le bon ordre.
    temp_surface = pygame.Surface((screen_width, screen_height))

    try:
        cork_bg_path = Path(BASE_DIR) / 'static' / 'backgrounds' / 'cork_background.jpg'
        if cork_bg_path.exists():
            cork_bg_img = pygame.image.load(str(cork_bg_path)).convert()
            # --- NOUVEAU: Logique de redimensionnement et de centrage du fond ---
            screen_height_percent = int(config.get("screen_height_percent", "100"))
            
            # Calculer la hauteur utile pour le fond
            new_bg_height = int(screen_height * (screen_height_percent / 100.0))

            # Redimensionner l'image de fond pour qu'elle remplisse la zone utile sans être déformée.
            original_bg_width, original_bg_height = cork_bg_img.get_size()
            bg_aspect_ratio = original_bg_width / original_bg_height
            
            # On scale pour que la largeur corresponde à la largeur de l'écran
            scaled_w = screen_width
            scaled_h = int(scaled_w / bg_aspect_ratio)
            
            # Si l'image est devenue moins haute que la zone utile, on la scale par la hauteur
            if scaled_h < new_bg_height:
                scaled_h = new_bg_height
                scaled_w = int(scaled_h * bg_aspect_ratio)

            scaled_cork_bg = pygame.transform.smoothscale(cork_bg_img, (scaled_w, scaled_h))

            # On va rogner l'image de fond si elle est plus grande que la zone utile
            crop_area = pygame.Rect(
                (scaled_w - screen_width) // 2,
                (scaled_h - new_bg_height) // 2,
                screen_width,
                new_bg_height
            )

            # Position de la zone utile sur l'écran final
            bg_y = (screen_height - new_bg_height) // 2
            
            temp_surface.fill((0, 0, 0)) # Remplir le fond de l'écran en noir (pour les bords)
            temp_surface.blit(scaled_cork_bg, (0, bg_y), crop_area) # Dessiner la partie rognée et centrée
        else:
            # Fallback sur une couleur unie si l'image n'est pas trouvée
            logger.info(f"[Title Slide] Avertissement: Image de fond non trouvée à {cork_bg_path}. Utilisation d'une couleur unie.")
            temp_surface.fill((181, 136, 99)) # Une couleur proche du liège
    except Exception as e:
        logger.info(f"[Title Slide] Erreur lors du chargement du fond : {e}. Utilisation d'une couleur unie.")
        temp_surface.fill((181, 136, 99))

    # --- Pêle-mêle de photos ---
    if photos_for_slide:
        num_photos = min(len(photos_for_slide), 4)
        if num_photos > 0:
            selected_paths = random.sample(photos_for_slide, num_photos)

            photo_surfaces = []
            for path in selected_paths:
                try:
                    # Charger l'image avec PIL
                    img = Image.open(path)
                    # Créer une miniature
                    img.thumbnail((400, 400), Image.Resampling.LANCZOS)
                    # Ajouter une bordure blanche pour l'effet polaroid
                    img_with_border = ImageOps.expand(img, border=20, fill='white')
                    
                    image_to_rotate = img_with_border.convert("RGBA")

                    # --- NOUVEAU: Ajouter la punaise sur une toile plus grande AVANT la rotation ---
                    if thumbtack_pil_images:
                        tack_img = random.choice(thumbtack_pil_images)
                        
                        # Créer une nouvelle toile plus grande pour inclure la punaise qui dépasse
                        new_height = image_to_rotate.height + tack_img.height // 2
                        composite_canvas = Image.new('RGBA', (image_to_rotate.width, new_height), (0, 0, 0, 0))
                        
                        # Coller la photo sur la toile, en laissant de l'espace en haut
                        composite_canvas.paste(image_to_rotate, (0, tack_img.height // 2))
                        
                        # Coller la punaise en haut au centre
                        tack_x = (composite_canvas.width - tack_img.width) // 2
                        composite_canvas.paste(tack_img, (tack_x, 0), tack_img)
                        
                        image_to_rotate = composite_canvas
                        
                    # Inclinaison aléatoire
                    angle = random.uniform(-15, 15)
                    rotated_img = image_to_rotate.rotate(angle, expand=True, resample=Image.Resampling.BICUBIC, fillcolor=(0, 0, 0, 0))
                    
                    py_surface = pygame.image.frombytes(rotated_img.tobytes(), rotated_img.size, rotated_img.mode).convert_alpha()
                    photo_surfaces.append(py_surface)
                except Exception as e:
                    logger.info(f"[Title Slide] Erreur lors de la préparation de l'image {path}: {e}")

            # Ligne de débogage pour vérifier si des photos ont été traitées
            logger.info(f"[Title Slide] DEBUG: Nombre de surfaces photos préparées : {len(photo_surfaces)}")

            # Positionner les photos de manière aléatoire mais répartie
            base_positions = [
                (screen_width * 0.25, screen_height * 0.25),
                (screen_width * 0.75, screen_height * 0.35),
                (screen_width * 0.30, screen_height * 0.75),
                (screen_width * 0.70, screen_height * 0.80)
            ]
            random.shuffle(base_positions)

            for i, surface in enumerate(photo_surfaces):
                pos_x = base_positions[i][0] + random.randint(-50, 50)
                pos_y = base_positions[i][1] + random.randint(-50, 50)
                rect = surface.get_rect(center=(pos_x, pos_y))
                temp_surface.blit(surface, rect)

    # --- Titre de la playlist ---
    text_color = parse_color(config.get("clock_color", "#FFFFFF"))
    outline_color = parse_color(config.get("clock_outline_color", "#000000"))

    try:
        # Utiliser une police cursive et plus grande pour le titre
        font_path = str(Path(BASE_DIR) / "static" / "fonts" / "Caveat-Regular.ttf")
        # Augmenter la taille de la police pour un meilleur impact visuel
        title_font_size = int(config.get("clock_font_size", 72) * 2.5)
        title_font = pygame.font.Font(font_path, title_font_size)
    except Exception as e:
        logger.info(f"Erreur chargement police pour l'écran titre: {e}")
        title_font = pygame.font.SysFont("Arial", 150, bold=True)

    # Dessiner le titre au centre, par-dessus les photos
    draw_text_with_outline(temp_surface, title, title_font, text_color, outline_color, (screen_width // 2, screen_height // 2), anchor="center")

    # Afficher la surface finale sur l'écran principal
    screen.blit(temp_surface, (0, 0))
    pygame.display.flip()

    # Boucle d'attente pour rester réactif aux signaux (ex: QUIT)
    start_sleep = time.time()
    while time.time() - start_sleep < duration:
        handle_slideshow_events(screen_width)
        time.sleep(0.1)

# Fonction pour afficher une image et l'heure                        

def _reaction_shape(surface, kind, center, size):
    x, y = center
    if kind == "love":  # cœur
        points = []
        for k in range(40):
            t = 2 * math.pi * k / 40
            px = 16 * math.sin(t) ** 3
            py = 13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)
            points.append((x + px * size / 34, y - py * size / 34))
        pygame.draw.polygon(surface, (235, 50, 80), points)
    elif kind in ("laugh", "wow"):  # visage
        pygame.draw.circle(surface, (255, 205, 60), (int(x), int(y)), int(size / 2))
        eye = max(2, int(size / 12))
        pygame.draw.circle(surface, (60, 40, 20), (int(x - size / 6), int(y - size / 8)), eye)
        pygame.draw.circle(surface, (60, 40, 20), (int(x + size / 6), int(y - size / 8)), eye)
        if kind == "laugh":
            pygame.draw.arc(surface, (60, 40, 20), (x - size / 4, y - size / 8, size / 2, size / 3), math.pi, 2 * math.pi, max(2, int(size / 14)))
        else:
            pygame.draw.circle(surface, (60, 40, 20), (int(x), int(y + size / 6)), max(3, int(size / 9)))
    else:  # étoile (bravo)
        points = []
        for k in range(10):
            r = size / 2 if k % 2 == 0 else size / 5
            a = -math.pi / 2 + k * math.pi / 5
            points.append((x + r * math.cos(a), y + r * math.sin(a)))
        pygame.draw.polygon(surface, (255, 200, 40), points)


def reaction_burst(screen, background, kind, seconds=2.5):
    """Une réaction d'invité s'envole sur la photo (une dizaine de symboles qui montent)."""
    width, height = screen.get_size()
    rng = random.Random()
    items = [{"x": rng.uniform(width * 0.55, width * 0.95), "y": height + rng.uniform(0, height * 0.3), "size": rng.uniform(height * 0.04, height * 0.09),
              "speed": rng.uniform(height * 0.25, height * 0.45), "phase": rng.uniform(0, 6.28)} for _ in range(12)]
    start = last = time.time()
    while time.time() - start < seconds:
        now = time.time()
        dt, last = now - last, now
        screen.blit(background, (0, 0))
        for item in items:
            item["y"] -= item["speed"] * dt
            _reaction_shape(screen, kind, (item["x"] + math.sin(now * 2 + item["phase"]) * 20, item["y"]), item["size"])
        pygame.display.flip()
        time.sleep(1 / 25)
    screen.blit(background, (0, 0))
    pygame.display.flip()


def check_reaction(screen, photo_path, since):
    """Réaction d'un invité arrivée pour la photo affichée : animation. Renvoie l'horodatage de la dernière vérification."""
    try:
        from utils import reactions
        event = reactions.latest_event(since)
        if event and photo_path and str(Path(photo_path)).endswith(event["photo"]):
            reaction_burst(screen, screen.copy(), event["kind"])
            return event["at"]
    except Exception as e:
        logger.debug(f"Réaction : {e}")
    return since


def comment_banner(screen, background, text, name="", seconds=6.0, quoted=True):
    """Commentaire d'un invité en bandeau au bas de la photo (fondu à l'entrée et à la sortie)."""
    width, height = screen.get_size()
    big = pygame.font.Font(None, max(24, int(height * 0.055)))
    small = pygame.font.Font(None, max(18, int(height * 0.038)))
    line = big.render(f"« {text} »" if quoted else text, True, (255, 255, 255))
    if line.get_width() > width * 0.86:
        line = pygame.transform.smoothscale(line, (int(width * 0.86), int(line.get_height() * width * 0.86 / line.get_width())))
    signature = small.render(f"— {name}", True, (255, 214, 190)) if name else None
    pad = int(height * 0.025)
    box_w = max(line.get_width(), signature.get_width() if signature else 0) + 2 * pad
    box_h = line.get_height() + (signature.get_height() + pad // 2 if signature else 0) + 2 * pad
    box = pygame.Surface((box_w, box_h), pygame.SRCALPHA)
    pygame.draw.rect(box, (0, 0, 0, 165), box.get_rect(), border_radius=pad)
    box.blit(line, (pad, pad))
    if signature:
        box.blit(signature, (box_w - pad - signature.get_width(), pad + line.get_height() + pad // 2))
    position = ((width - box_w) // 2, int(height * 0.94) - box_h)
    start = time.time()
    while time.time() - start < seconds:
        elapsed = time.time() - start
        alpha = min(1.0, elapsed / 0.4, (seconds - elapsed) / 0.6)
        screen.blit(background, (0, 0))
        box.set_alpha(int(255 * max(0.0, alpha)))
        screen.blit(box, position)
        pygame.display.flip()
        handle_slideshow_events(width)
        if next_photo_requested or previous_photo_requested:
            break
        time.sleep(1 / 20)
    screen.blit(background, (0, 0))
    pygame.display.flip()


def check_thinking(screen, since):
    """« Je pense à toi » reçu d'un autre cadre : des cœurs s'envolent, avec le nom de l'expéditeur. Renvoie l'horodatage."""
    try:
        from utils import thinking
        event = thinking.pending(since)
        if event:
            background = screen.copy()
            reaction_burst(screen, background, "love", seconds=3.5)
            text = _("%(name)s pense à vous", name=event["name"]) if event.get("name") else _("On pense à vous")
            comment_banner(screen, background, text, seconds=5.0, quoted=False)
            return event["at"]
    except Exception as e:
        logger.debug(f"Je pense à toi : {e}")
    return since


_thinking_since = [time.time() - 12 * 3600]  # au démarrage (réveil du cadre) : un message arrivé pendant la veille est montré


def _static_key(photo_path):
    """Chemin d'une photo relatif à static/ (prepared/..., compositions/...), comme dans les commentaires et réactions."""
    text = str(photo_path or "")
    for marker in ("prepared/", "compositions/"):
        if marker in text:
            return text[text.index(marker):]
    return None


def check_comment(screen, photo_path, since, replayed, started, config):
    """Commentaire d'invité : celui qui arrive pour la photo affichée, ou le dernier laissé sur elle (une fois, au bout de
    quelques secondes). Renvoie (horodatage de la dernière vérification, dernier commentaire déjà montré)."""
    try:
        from utils import photo_comments
        key = _static_key(photo_path)
        event = photo_comments.latest_event(since)
        if event and key and event["photo"] == key:
            comment_banner(screen, screen.copy(), event["text"], event.get("name", ""))
            return event["at"], True
        if not replayed and key and time.time() - started > 2.5 and config.get("photo_comments_replay", True):
            last = photo_comments.latest(key)
            if last:
                comment_banner(screen, screen.copy(), last["text"], last.get("name", ""), seconds=5.0)
            return since, True
    except Exception as e:
        logger.debug(f"Commentaire : {e}")
    return since, replayed


_voice_played = {}


VOICE_REPLAY_SECONDS = 20 * 60  # un même message vocal est relu au plus toutes les 20 minutes


def _voice_length(path):
    """Durée d'un message vocal (secondes)."""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                             capture_output=True, text=True, timeout=10).stdout.strip()
        return float(out)
    except (OSError, ValueError, subprocess.SubprocessError):
        return 10.0


def play_voice_message(photo_path, config):
    """Carte d'un message vocal à l'écran : le cadre lit le message (mpv, même sortie que les vidéos), toute la musique
    s'efface derrière la voix puis revient. Renvoie la durée de lecture (la carte reste affichée le temps de l'écouter)."""
    try:
        path = Path(str(photo_path or ""))
        if path.parent.name == "messages":
            if not config.get("voice_messages_enabled", True):
                return 0
            voice, played_key = Path(BASE_DIR) / "cache" / "voice" / f"{path.stem}.ogg", path.stem
        else:  # souvenir vocal enregistré sur cette photo (utils/photo_voice.py)
            if not config.get("photo_voices_enabled", True) or not photo_path:
                return 0
            from utils import photo_voice
            played_key = photo_voice.key_for(path)
            voice = photo_voice.path_for(played_key)
            if voice is None:
                return 0
        if not voice.exists() or time.time() - _voice_played.get(played_key, 0) < VOICE_REPLAY_SECONDS:
            return 0
        _voice_played[played_key] = time.time()
        lead = 0.7  # silence au début : la sortie HDMI se réveille sans manger les premiers mots
        length = _voice_length(voice) + lead
        volume = max(0, min(100, int(config.get("voice_volume", 100))))
        apply_audio_output(config.get("video_audio_output", "auto"))
        ducked = duck_music(True, config)  # musique du diaporama, radio, Spotify...
        proc = subprocess.Popen(["mpv", "--no-video", "--no-terminal", "--really-quiet", f"--volume={volume}",
                                 f"--af=lavfi=[adelay={int(lead * 1000)}:all=1]", str(voice)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def restore():
            try:
                proc.wait(timeout=length + 30)
            except subprocess.TimeoutExpired:
                proc.kill()
            duck_music(False, config, ducked)
        threading.Thread(target=restore, daemon=True).start()
        logger.info(f"🎤 Message vocal lu ({length:.0f} s).")
        return length
    except Exception as e:
        logger.info(f"🎤 Message vocal illisible : {e}")
        return 0


def weather_particles(config, screen_width, screen_height):
    """Particules de pluie / neige si le temps actuel s'y prête (et si l'animation est activée)."""
    if config.get("weather_animation", "start") == "off" or not config.get("show_weather", False):
        return None
    try:
        from utils import weather_fx
        data = get_weather_and_forecast(config)
        effect = weather_fx.effect_for(((data or {}).get('current') or {}).get('weather', [{}])[0].get('icon'))
        return weather_fx.Particles(effect, screen_width, screen_height) if effect else None
    except Exception as e:
        logger.debug(f"Météo animée : {e}")
        return None


def weather_fx_wanted(config, elapsed):
    from utils import weather_fx
    return weather_fx.wanted(config, elapsed)


def draw_weather_frame(screen, background, particles):
    screen.blit(background, (0, 0))
    if particles.effect == "snow":
        for _kind, center, radius in particles.shapes():
            pygame.draw.circle(screen, (250, 250, 255), center, radius)
    else:
        color = (205, 215, 235)
        width = max(1, round(screen.get_height() / 700))  # 2 px en 1080p : visible sans masquer la photo
        for _kind, start, end in particles.shapes():
            pygame.draw.line(screen, color, start, end, width)
        if particles.flash > 0.6:
            flash = pygame.Surface(screen.get_size())
            flash.fill((255, 255, 255))
            flash.set_alpha(int(90 * particles.flash))
            screen.blit(flash, (0, 0))
    pygame.display.flip()






def display_photo_with_pan_zoom(screen, pil_image, screen_width, screen_height, config, main_font, photo_path=None, ignore_postcard_flag=False):
    """
    Affiche une image préparée avec un effet de pan/zoom et gère les contrôles (pause, suivant, précédent).
    """
    global paused, next_photo_requested, previous_photo_requested
    # Modification Sigalou 25/01/2026 - Récupération des métadonnées de la photo
    photo_metadata = display_metadata(photo_path) if photo_path else None
    # Fin Modification Sigalou 25/01/2026

    # Préparer l'image et les métadonnées dès le début pour éviter les erreurs de définition (NameError)
    if pil_image.mode != 'RGB':
        pil_image = pil_image.convert('RGB')
    pygame_image_base = pygame.image.frombytes(pil_image.tobytes(), pil_image.size, pil_image.mode)


    # Boucle de pause : si le diaporama est en pause, on attend ici.
    while paused:
        config = load_config() # Recharger pour réagir au changement de notification immédiat
        handle_slideshow_events(screen_width)
        if next_photo_requested or previous_photo_requested: return
        
        ticks = pygame.time.get_ticks()
        p_count = get_today_postcard_count() if config.get("display_telegram_notification_overlay", True) else 0
        if (ticks // 500) % 2 == 0:
            draw_pause_icon(screen, screen_width, screen_height)
        elif p_count > 0:
            draw_postcard_notification_icon(screen, screen_width, screen_height, p_count, main_font)
            
        pygame.display.flip()
        time.sleep(0.1) # Évite de surcharger le CPU pendant la pause

    """Affiche une image préparée et l'heure sur l'écran."""
    try:
        # Ensure it's in a compatible mode for Pygame (RGB is generally safe)
        if pil_image.mode != 'RGB':
            pil_image = pil_image.convert('RGB')

        pan_zoom_enabled = config.get("pan_zoom_enabled", False)
        display_duration = config.get("display_duration", 10)
        voice_seconds = play_voice_message(photo_path, config)
        if voice_seconds:  # la carte reste le temps d'écouter le message
            display_duration = max(float(display_duration), voice_seconds + 2)
        logger.info(f"⏳ Pause de {display_duration} secondes.") # Debug print
        
        # Always blit the base image first (this will be overwritten by animation if enabled)
        pygame_image_base = pygame.image.frombytes(pil_image.tobytes(), pil_image.size, pil_image.mode)
        screen.blit(pygame_image_base, (0, 0))
        gifs = GifPlayer(photo_path, pygame_image_base, pil_image)
        if gifs.expected:
            pan_zoom_enabled = False  # GIF animé : l'animation remplace le zoom lent

        if not pan_zoom_enabled: # If pan/zoom is disabled, just show static image
            # Affichage statique : blit une fois et attendre la durée
            draw_overlay(screen, screen_width, screen_height, config, main_font, photo_metadata)
            pygame.display.flip()
            gifs.set_overlay(screen)
            shown_music_key = (now_playing_key(config), bingo_key())
            weather_fx = weather_particles(config, screen_width, screen_height)
            fx_background = screen.copy() if weather_fx else None
            from slideshow.alive import Alive
            alive = None if gifs.expected or weather_fx else Alive(photo_path, pygame_image_base, pil_image, config)
            if alive:
                alive.set_overlay(screen)
            last_frame = time.time()
            reaction_since = time.time()
            comment_since, comment_shown = time.time(), False
            # Boucle d'attente pour rester réactif aux signaux
            start_sleep = time.time()
            while time.time() - start_sleep < display_duration:
                handle_slideshow_events(screen_width)
                # Vérification en temps réel de l'arrivée d'une nouvelle carte postale
                if not ignore_postcard_flag and NEW_POSTCARD_FLAG.exists(): return

                if next_photo_requested or previous_photo_requested: return
                was_paused = False
                while paused:
                    config = load_config() # Recharger pour réaction immédiate au bouton
                    was_paused = True
                    handle_slideshow_events(screen_width)
                    if next_photo_requested or previous_photo_requested: return

                    # Redessiner le fond pour effacer l'icône de la phase précédente
                    screen.blit(pygame_image_base, (0, 0))
                    draw_overlay(screen, screen_width, screen_height, config, main_font, photo_metadata)

                    # Logique de clignotement/alternance (Pause / Nouvelle Postale)
                    ticks = pygame.time.get_ticks()
                    # Vérifier l'option de notification même en pause
                    p_count = get_today_postcard_count() if config.get("display_telegram_notification_overlay", True) else 0
                    if (ticks // 500) % 2 == 0: draw_pause_icon(screen, screen_width, screen_height)
                    elif p_count > 0: draw_postcard_notification_icon(screen, screen_width, screen_height, p_count, main_font)
                    
                    pygame.display.flip()
                    time.sleep(0.1)
                    start_sleep += 0.1

                # Gestion du clignotement de l'icône postale pendant la lecture statique
                config = load_config() # Rafraîchir la config ici aussi
                ticks = pygame.time.get_ticks()
                p_count = get_today_postcard_count() if config.get("display_telegram_notification_overlay", True) else 0
                sync_background_music()
                music_key = (now_playing_key(config), bingo_key())  # nouveau morceau, gagnant du bingo : on redessine
                music_changed = music_key != shown_music_key
                shown_music_key = music_key
                if was_paused or p_count > 0 or music_changed:
                    screen.blit(pygame_image_base, (0, 0))
                    draw_overlay(screen, screen_width, screen_height, config, main_font, photo_metadata)
                    if p_count > 0 and (ticks // 500) % 2 != 0:
                        draw_postcard_notification_icon(screen, screen_width, screen_height, p_count, main_font)
                    if weather_fx:
                        fx_background = screen.copy()
                    pygame.display.flip()
                    gifs.set_overlay(screen)
                    if alive:
                        alive.set_overlay(screen)

                # Réaction d'un invité (❤️...) sur cette photo : elle s'envole à l'écran
                reaction_since = check_reaction(screen, photo_path, reaction_since)
                comment_since, comment_shown = check_comment(screen, photo_path, comment_since, comment_shown, start_sleep, config)
                _thinking_since[0] = check_thinking(screen, _thinking_since[0])

                # Météo animée : pluie ou neige sur la photo (au début de l'affichage, ou tout le temps)
                if weather_fx and weather_fx_wanted(config, time.time() - start_sleep):
                    now_frame = time.time()
                    weather_fx.step(min(0.2, now_frame - last_frame))
                    last_frame = now_frame
                    draw_weather_frame(screen, fx_background, weather_fx)
                    time.sleep(max(0.0, 1 / 20 - (time.time() - now_frame)))
                    continue
                if weather_fx and fx_background is not None:
                    screen.blit(fx_background, (0, 0))  # fin de l'animation : la photo nette
                    pygame.display.flip()
                    fx_background = None

                # GIF animés : image suivante de chacun, dès qu'elle est due
                begin = time.time()
                rects, wait = gifs.step(screen, begin) if alive is None else alive.step(screen, begin)
                show_regions(screen, rects)
                time.sleep(wait if alive is None else max(0.01, wait - (time.time() - begin)))
        elif config.get("pan_zoom_style", "kenburns") == "kenburns":
            ken_burns(screen, pygame_image_base, pil_image, photo_path, config, display_duration, main_font, photo_metadata,
                      screen_width, ignore_postcard_flag)
        else:
            # Logique de l'effet Pan/Zoom
            zoom_factor = float(config.get("pan_zoom_factor", 1.15)) # Récupérer le facteur de zoom de la config
            
            # Calculate scaled image dimensions
            scaled_width = int(screen_width * zoom_factor)
            scaled_height = int(screen_height * zoom_factor)

            # Scale the image once using PIL for quality, then convert to Pygame surface
            scaled_pil_image = pil_image.resize((scaled_width, scaled_height), Image.Resampling.LANCZOS)
            scaled_pygame_image = pygame.image.frombytes(scaled_pil_image.tobytes(), scaled_pil_image.size, scaled_pil_image.mode)

            # --- NOUVELLE LOGIQUE DE PANNING AMÉLIORÉE ---
            max_x_offset = scaled_width - screen_width
            max_y_offset = scaled_height - screen_height

            # S'assurer que les offsets ne sont pas négatifs (si l'image est plus petite que l'écran)
            max_x_offset = max(0, max_x_offset)
            max_y_offset = max(0, max_y_offset)

            def get_random_edge_point(max_x, max_y):
                """Génère un point aléatoire sur l'un des quatre bords du rectangle de rognage."""
                edge = random.choice(['top', 'bottom', 'left', 'right'])
                if edge == 'top':
                    return (random.randint(0, max_x), 0)
                elif edge == 'bottom':
                    return (random.randint(0, max_x), max_y)
                elif edge == 'left':
                    return (0, random.randint(0, max_y))
                else: # right
                    return (max_x, random.randint(0, max_y))

            # Générer un point de départ et un point d'arrivée qui ne sont pas identiques
            start_offset = get_random_edge_point(max_x_offset, max_y_offset)
            end_offset = get_random_edge_point(max_x_offset, max_y_offset)
            while end_offset == start_offset:
                end_offset = get_random_edge_point(max_x_offset, max_y_offset)

            start_x, start_y = start_offset
            end_x, end_y = end_offset

            clock = pygame.time.Clock()
            start_animation_time = time.time()

            while time.time() - start_animation_time < display_duration:
                elapsed_animation_time = time.time() - start_animation_time

                handle_slideshow_events(screen_width)
                # Vérification en temps réel de l'arrivée d'une nouvelle carte postale
                if not ignore_postcard_flag and NEW_POSTCARD_FLAG.exists(): return

                # Vérifier les signaux à chaque image de l'animation
                if next_photo_requested or previous_photo_requested: return
                
                # Appliquer une fonction d'accélération/décélération (ease-in-out) pour un mouvement plus doux
                raw_progress = min(1.0, elapsed_animation_time / display_duration)
                eased_progress = 0.5 * (1 - math.cos(raw_progress * math.pi))

                # Calculate current pan position
                current_x = int(start_x + (end_x - start_x) * eased_progress)
                current_y = int(start_y + (end_y - start_y) * eased_progress)

                # Blit the portion of the scaled image onto the screen
                screen.blit(scaled_pygame_image, (0, 0), (current_x, current_y, screen_width, screen_height))

                # Draw overlay (clock/date/weather)
                draw_overlay(screen, screen_width, screen_height, config, main_font, photo_metadata)

                # Gestion de la pause et des notifications (Enveloppe / Pause)
                ticks = pygame.time.get_ticks()
                p_count = get_today_postcard_count() if config.get("display_telegram_notification_overlay", True) else 0
                
                if paused:
                    # En pause : Alternance entre l'icône de pause et l'enveloppe
                    config = load_config() # Recharger pendant la pause de l'animation
                    p_count = get_today_postcard_count() if config.get("display_telegram_notification_overlay", True) else 0
                    if (ticks // 500) % 2 == 0:
                        draw_pause_icon(screen, screen_width, screen_height)
                    elif p_count > 0:
                        draw_postcard_notification_icon(screen, screen_width, screen_height, p_count, main_font)
                    
                    pygame.display.flip()
                    time.sleep(0.1)
                    start_animation_time += 0.1 # On décale le temps pour ne pas "sauter" l'animation
                    continue # On recommence la boucle sans avancer l'image

                # En lecture : Clignotement de l'enveloppe seule si p_count > 0
                if p_count > 0 and (ticks // 500) % 2 != 0:
                    draw_postcard_notification_icon(screen, screen_width, screen_height, p_count, main_font)

                pygame.display.flip()
                clock.tick(60) # Limit frame rate to 60 FPS for smoother animation
                
    except Exception as e:
        logger.info(f"Erreur affichage photo avec pan/zoom : {e}")
        traceback.print_exc()

def show_wall_tile(screen, tile, width, height):
    """Mur de cadres : le morceau s'affiche exactement à son heure (mêmes horloges sur tous les cadres), jusqu'à la fin."""
    from PIL import ImageOps
    from utils import frame_wall
    path, show_at, until = tile
    try:
        with Image.open(path) as image:
            image = ImageOps.fit(image.convert("RGB"), (width, height), Image.LANCZOS)
        surface = pygame.image.frombytes(image.tobytes(), image.size, "RGB")
    except (OSError, ValueError) as e:
        logger.warning(f"[Mur] Morceau illisible : {e}")
        frame_wall.done(path)
        return
    while time.time() < show_at - 0.02:
        handle_slideshow_events(width)
        time.sleep(min(0.05, max(0.0, show_at - time.time() - 0.02)))
    while time.time() < show_at:
        pass  # dernières millisecondes : attente active, pour que tous les écrans changent ensemble
    screen.blit(surface, (0, 0))
    pygame.display.flip()
    CURRENT_SLIDE["path"] = str(path)
    while time.time() < until - 0.05:
        handle_slideshow_events(width)
        time.sleep(0.05)
    frame_wall.done(path)


def ken_burns(screen, base, pil_image, photo_path, config, duration, main_font, photo_metadata, screen_width, ignore_postcard_flag):
    """Affichage avec l'effet Ken Burns (zoom lent vers les visages), à la cadence que permet le Raspberry Pi."""
    global paused
    from utils import hardware_profile
    faces = []
    try:
        from utils import faces as face_detection
        faces = face_detection.for_file(photo_path, pil_image) if photo_path else []
    except Exception:
        pass
    effect = KenBurns(base.get_size(), float(config.get("pan_zoom_factor", 1.15)), faces)
    fps = hardware_profile.value(config, "kenburns_fps")
    start = time.time()
    while time.time() - start < duration:
        frame_start = time.time()
        handle_slideshow_events(screen_width)
        if not ignore_postcard_flag and NEW_POSTCARD_FLAG.exists():
            return
        if next_photo_requested or previous_photo_requested:
            return
        if paused:
            draw_pause_icon(screen, *screen.get_size())
            pygame.display.flip()
            time.sleep(0.1)
            start += 0.1  # le mouvement reprend là où il s'était arrêté
            continue
        effect.draw(screen, base, (time.time() - start) / duration)
        draw_overlay(screen, *screen.get_size(), config, main_font, photo_metadata)
        pygame.display.flip()
        time.sleep(max(0.0, 1 / fps - (time.time() - frame_start)))


def fade_to_black(screen, previous_surface, duration, clock):
    """Effectue un fondu au noir sur la surface donnée."""
    num_frames = int(duration * 60)
    if num_frames == 0: num_frames = 1
    
    black_surface = pygame.Surface(screen.get_size()).convert()
    black_surface.fill((0, 0, 0))

    for i in range(num_frames + 1):
        progress = i / num_frames
        alpha = int(255 * progress)
        black_surface.set_alpha(alpha)
        
        screen.blit(previous_surface, (0, 0))
        screen.blit(black_surface, (0, 0))
        pygame.display.flip()
        clock.tick(60)

def draw_loading_banner(screen, text, width, height, font):
    """Affiche un écran noir avec un message au centre pour informer l'utilisateur."""
    try:
        screen.fill((0, 0, 0))
        text_surface = font.render(text, True, (255, 255, 255))
        text_rect = text_surface.get_rect(center=(width // 2, height // 2))
        screen.blit(text_surface, text_rect)
        pygame.display.flip()
    except Exception as e:
        logger.warning(f"Erreur lors du dessin du bandeau : {e}")

VIDEO_HANDOVER_SECONDS = 0.4  # le temps que Wayland passe l'écran du diaporama à mpv (et inversement)


_excerpts_computing = set()


def video_excerpt_for(video_path, config):
    """Extrait à lire pour cette vidéo, ou None (vidéo courte, réglage coupé, ou extrait pas encore calculé : il l'est
    alors en arrière-plan, pour la prochaine fois)."""
    if not config.get("video_excerpts_enabled", True):
        return None
    from utils import video_excerpt
    wanted = float(config.get("video_excerpt_seconds", 20))
    data = video_excerpt.read(video_path)
    if data and abs(data["length"] - wanted) < 0.5:
        return data
    if video_path not in _excerpts_computing:
        _excerpts_computing.add(video_path)

        def work():
            from utils.prepare_all_photos import make_excerpt
            make_excerpt(video_path, config)
        threading.Thread(target=work, daemon=True, name="video-excerpt").start()
    return None


_video_durations = {}


def video_time_limit(video_path, excerpt=None):
    """Temps laissé au lecteur vidéo, en secondes : la durée de ce qui est lu, avec une marge (90 s au moins)."""
    if excerpt:
        return max(90.0, excerpt["length"] + 45)
    if video_path not in _video_durations:  # lue une seule fois par vidéo
        from utils.prepare_all_photos import video_duration
        _video_durations[video_path] = video_duration(video_path) or 0
    return max(90.0, _video_durations[video_path] + 45)


def display_video(screen, video_path, screen_width, screen_height, config, main_font, previous_surface, clock):
    """Affiche une vidéo en plein écran en utilisant le lecteur externe mpv."""
    global _current_background_music
    audio_enabled = config.get("video_audio_enabled", False)
    audio_output = config.get("video_audio_output", "auto")
    audio_volume = int(config.get("video_audio_volume", 100))
    transition_duration = float(config.get("transition_duration", 1.0))
    hwdec_enabled = config.get("video_hwdec_enabled", True)
    pi_model = get_pi_model()

    # Pas de bandeau « Chargement » : l'image précédente reste affichée jusqu'au lancement de la vidéo

    # Pour éviter les conflits de surface graphique (CMA et Wayland scanout) entre Pygame et mpv,
    # on ferme proprement Pygame avant le lancement de mpv sur TOUS les modèles de Raspberry Pi (1/2/3/4/5).
    # Sur ces cartes, laisser Pygame ouvert crée un conflit de ressources EGL sur le GPU, bloquant mpv indéfiniment.
    # On ajoute une pause de 0.8 seconde après la fermeture pour laisser le temps au compositeur Wayland
    # de libérer la surface d'affichage.
    if pi_model in [1, 2, 3, 4, 5]:
        logger.info(f"📸 [Pi {pi_model}] Closing Pygame to release graphics overlay context for mpv.")
        pygame.display.quit()  # l'affichage seulement : la musique de fond continue pendant la vidéo
        time.sleep(VIDEO_HANDOVER_SECONDS)
    elif audio_enabled:
        if pygame.mixer.get_init(): pygame.mixer.quit()

    _heartbeat(grace=900)  # la vidéo bloque le diaporama le temps du film : la surveillance patiente
    ducked = None
    if audio_enabled and config.get("music_duck_videos", True):  # le son de la vidéo passe devant la musique
        ducked = duck_music(True, config)
    try:
        # 1. Fondu au noir avant de lancer la vidéo (Uniquement si Pygame n'est pas déjà fermé)
        if previous_surface and pi_model not in [1, 2, 3, 4, 5]:
            fade_to_black(screen, previous_surface, transition_duration / 2, clock)
        
        logger.info(f"📸 Lancement de la vidéo avec mpv : {video_path}")
        # On réaffiche la souris au cas où l'utilisateur voudrait interagir avec mpv (barre de progression, etc.)
        if pi_model not in [1, 2, 3, 4, 5]:
            pygame.mouse.set_visible(True)
        
        # --- NOUVELLE APPROCHE : Retour à MPV avec une configuration robuste ---
        command = [
            'mpv',
            '--no-config',
            '--no-terminal',
            '--fs', '--no-osc', '--no-osd-bar', '--loop=no'
        ]
        
        # Si on est sur Pi 3, on ne met pas --ontop (bug Wayland). 
        # Pour tous les autres modèles (Pi 1/2 où Pygame tourne en dessous, ou Pi 4/5), on force --ontop au premier plan.
        if pi_model != 3:
            command.append('--ontop')

        from utils.platform_info import desktop
        if not desktop():
            command.append('--input-cursor=no')  # écran tactile : un double toucher ne fait pas sortir la vidéo du plein écran
        if desktop():
            # Ordinateur : décodage matériel du système, sur l'écran choisi pour le diaporama
            from slideshow.display import desktop_screen
            command.extend(['--hwdec=auto', f'--screen={desktop_screen(config)}', f'--fs-screen={desktop_screen(config)}'])
        elif hwdec_enabled:
            # Pour tous les modèles de Raspberry Pi (1/2/3/4/5), on essaie en premier le mode DMABUF Haute Performance.
            # C'est le seul mode matériel direct (zéro-copie) qui évite les saccades de bande passante et l'écran noir de 15s.
            if pi_model in [1, 2, 3, 4, 5]:
                logger.info(f"[Video Playback] Raspberry Pi {pi_model} détecté. Mode DMABUF Haute Performance.")
                command.extend(['-v', '--hwdec=v4l2m2m', '--vo=dmabuf-wayland', '--wayland-app-id=mpv', '--log-file=/tmp/mpv_pimmich.log'])
            else:
                # Fallback pour les autres systèmes ou si la détection échoue
                logger.info(f"[Video Playback] Modèle de Pi non spécifique détecté. Utilisation de '--hwdec=auto'.")
                command.extend(['--hwdec=auto', '--vo=gpu'])
            # --- FIN MODIFICATION ---
        else:
            # Mode logiciel par défaut (plus stable sur certains systèmes mais plus lent)
            logger.info(f"[Video Playback] Décodage matériel désactivé. Utilisation du mode logiciel.")
            # MODIFICATION: Sur Pi 4/5, x11 est trop lent. On utilise gpu même en mode logiciel.
            if pi_model in [4, 5]:
                command.extend(['--hwdec=no', '--vo=gpu'])
            elif wayland_native(config):
                command.extend(['--hwdec=no', '--vo=wlshm'])  # sans Xwayland : sortie Wayland logicielle
            else:
                command.extend(['--hwdec=no', '--vo=x11'])

        # Légende de la vidéo : sous-titres au style choisi (mêmes polices que les photos)
        subtitle_args = []
        try:
            subtitle_file = captions.video_subtitles(video_path, config, str(tmp_path("pimmich_caption.ass")))
            if subtitle_file:
                subtitle_args = [f'--sub-file={subtitle_file}', f'--sub-fonts-dir={os.path.join(BASE_DIR, "static", "fonts")}']
        except Exception as e:
            logger.info(f"[Video Playback] Légende ignorée : {e}")
        if _DIM["level"] < 0.99:  # baisse du soir : la vidéo aussi (là où le rendu de mpv le permet)
            subtitle_args.append(f'--brightness={-int((1 - _DIM["level"]) * 60)}')
        command.extend(subtitle_args)
        excerpt = video_excerpt_for(video_path, config)
        if excerpt:  # longue vidéo : seulement son passage le plus animé
            command.extend([f"--start={excerpt['start']:.1f}", f"--length={excerpt['length']:.1f}"])
            logger.info(f"[Vidéo] Extrait de {excerpt['length']:.0f} s à partir de {excerpt['start']:.0f} s")
        command.append(video_path)

        if audio_enabled:
            # Régler le volume système avec amixer pour une meilleure compatibilité
            try:
                subprocess.run(['amixer', 'sset', 'Master', f'{audio_volume}%', 'unmute'], check=False, capture_output=True, text=True)
                logger.info(f"[Audio] Volume système réglé à {audio_volume}% via amixer.")
            except FileNotFoundError:
                logger.info(f"[Audio] AVERTISSEMENT: 'amixer' non trouvé. Le volume ne peut pas être réglé.")
                   # Passer le volume à mpv également
            command.extend([f'--volume={audio_volume}', '--no-mute'])
        else:
             command.append('--no-audio')

        
        # Si on est sur un Raspberry Pi (1/2/3/4/5), on essaie d'abord le mode DMABUF Haute Performance.
        # Si cela échoue, on se rabat sur le mode de compatibilité GPU (avec cache de shaders).
        commands_to_try = [command]
        if hwdec_enabled and pi_model in [1, 2, 3, 4, 5]:
            shader_cache_dir = os.path.join(BASE_DIR, "cache", "mpv_shaders")
            os.makedirs(shader_cache_dir, exist_ok=True)
            cmd_fallback = [
                'mpv',
                '--no-config',
                '--no-terminal',
                '--fs', '--no-osc', '--no-osd-bar', '--loop=no',
                '-v',
                '--profile=fast',
                '--hwdec=v4l2m2m-copy',
                '--vo=gpu',
                '--gpu-context=wayland',
                '--gpu-shader-cache=yes',
                f'--gpu-shader-cache-dir={shader_cache_dir}',
                '--scale=bilinear',
                '--cscale=bilinear',
                '--dscale=bilinear',
                '--vd-lavc-dr=yes',
                '--wayland-app-id=mpv',
                '--log-file=/tmp/mpv_pimmich.log',
                *subtitle_args,
                video_path
            ]
            if pi_model != 3:
                cmd_fallback.append('--ontop')
            if audio_enabled:
                cmd_fallback.extend([f'--volume={audio_volume}', '--no-mute'])
            else:
                cmd_fallback.append('--no-audio')
            
            commands_to_try = [command, cmd_fallback]
        
        success = False
        last_error = None
        
        # Lecteur figé : arrêté pour ne pas bloquer le diaporama (jamais avant la fin prévue de la vidéo)
        timeout_limit = video_time_limit(video_path, excerpt)

        for idx, cmd_to_run in enumerate(commands_to_try):
            logger.info(f"📸 Executing mpv command (try {idx+1}/{len(commands_to_try)}): {' '.join(cmd_to_run)}")
            # Très courte pause pour laisser le système se caler
            time.sleep(0.1)
            
            try:
                result = subprocess.run(
                    cmd_to_run, 
                    check=True, 
                    env=os.environ.copy(), 
                    stdout=subprocess.PIPE, 
                    stderr=subprocess.STDOUT, 
                    text=True,
                    timeout=timeout_limit
                )
                success = True
                break
            except subprocess.TimeoutExpired:
                logger.warning(f"⏱️ Le lecteur vidéo mpv a dépassé la limite de temps de sécurité ({timeout_limit}s). Processus tué.")
                break
            except subprocess.CalledProcessError as e:
                last_error = e
                logger.info(f"⚠️ Échec du mode d'affichage de l'essai {idx+1}. Tentative suivante...")
                
        if not success:
            logger.info(f"Erreur lors de l'exécution de mpv pour la vidéo {video_path}. mpv a retourné un code d'erreur.")
            
            # Extraction du log de diagnostic réel
            log_content = ""
            if os.path.exists(str(tmp_path("mpv_pimmich.log"))):
                try:
                    with open(str(tmp_path("mpv_pimmich.log")), "r") as f:
                        # On ne prend que les 50 dernières lignes pour ne pas saturer le log Pimmich
                        log_content = "".join(f.readlines()[-50:])
                except Exception: 
                    pass
            
            combined_output = last_error.stdout if (last_error and last_error.stdout and last_error.stdout.strip()) else (log_content if log_content.strip() else "Aucun message d'erreur capturé.")
            logger.info(f"Détails de l'erreur mpv :\n{combined_output}")
    except Exception as e:
        logger.info(f"Erreur inattendue lors de la lecture de la vidéo {video_path}: {e}")
    finally:
        # --- Ré-initialiser le mixer de Pygame après la lecture vidéo ---
        # C'est crucial pour que Pygame puisse potentiellement jouer des sons plus tard,
        # et pour maintenir un état cohérent.
        if audio_enabled and pi_model not in [1, 2, 3, 4, 5]:
            logger.info(f"📸 Re-initializing pygame.mixer.")
            try:
                pygame.mixer.init()
            except pygame.error as e:
                logger.info(f"AVERTISSEMENT: Impossible de réinitialiser pygame.mixer: {e}")
        
        # Relancer la musique de fond de la playlist si nécessaire
        if _current_background_music and pi_model not in [1, 2, 3, 4, 5]:
            play_background_music(_current_background_music)
        if ducked is not None:
            duck_music(False, config, ducked)


# Boucle principale du diaporama
def start_slideshow():
    from utils import hardware_profile
    slideshow_compositions.AHEAD_MAX = hardware_profile.value(load_config(), "compositions_ahead")  # compositions d'avance (mémoire)
    pi_model = get_pi_model()
    global _current_background_music
    try:
        logger.debug(f"📸 Starting slideshow initialization.")
        config = load_config()
        logger.debug(f"📸 Config loaded. show_clock: {config.get('show_clock')}, show_weather: {config.get('show_weather')}")
        
      
        
        time.sleep(2)
        logger.debug(f"📸 Attente de 2s pour stabilisation ")
        
        # Orientation de l'écran (paysage, portrait...) : l'affichage pivote avant la création de la fenêtre
        try:
            from utils import screen_rotation
            from utils.platform_info import desktop
            if not desktop() and not screen_rotation.apply(screen_rotation.current(load_config())):
                logger.warning("😒 Impossible de faire pivoter l'écran (wlr-randr/swaymsg).")
        except Exception as e:
            logger.warning(f"😒 Orientation de l'écran : {e}")

        # Affichage en Wayland natif (sans Xwayland : environ 85 Mo de mémoire en moins) ou en X11 (via Xwayland)
        if wayland_native(config):
            os.environ["SDL_VIDEODRIVER"] = "wayland"
            os.environ["SDL_VIDEO_WAYLAND_WMCLASS"] = "pimmich"  # app_id de la fenêtre (règle plein écran de Sway)
            os.environ["SDL_APP_ID"] = "pimmich"
        # ✅ NOUVEAU : Initialiser uniquement les modules d'affichage et de police pour économiser du CPU (éviter d'init le mixer)
        pygame.display.init()
        pygame.font.init()
        logger.debug(f"📸 Pygame display and font modules initialized.")
        
        # ✅ FORCER l'initialisation du module display
        pygame.display.init()
        logger.debug(f"📸 pygame.display.init() appelé explicitement")
        
        # Vérifier les infos d'environnement
        logger.debug(f"📸 Environment check:")
        logger.debug(f"   DISPLAY={os.environ.get('DISPLAY', 'NOT SET')}")
        logger.debug(f"   WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', 'NOT SET')}")
        logger.debug(f"   XDG_RUNTIME_DIR={os.environ.get('XDG_RUNTIME_DIR', 'NOT SET')}")
        logger.debug(f"   SDL_VIDEODRIVER={os.environ.get('SDL_VIDEODRIVER', 'NOT SET')}")
        
        # ✅ NOUVEAU : Vérifier que pygame.display.get_driver() fonctionne
        try:
            driver = pygame.display.get_driver()
            logger.debug(f"📸 Driver vidéo détecté: {driver}")
        except Exception as e:
            logger.error(f"❌ Impossible de détecter le driver: {e}")
        
        info = pygame.display.Info()
        SCREEN_WIDTH, SCREEN_HEIGHT = info.current_w, info.current_h
        logger.debug(f"📸 Screen resolution detected: {SCREEN_WIDTH}x{SCREEN_HEIGHT}")
        
        # Si résolution invalide, forcer 1920x1080
        if SCREEN_WIDTH == 0 or SCREEN_HEIGHT == 0:
            logger.warning(f"❌ Résolution invalide détectée (0x0), utilisation de 1920x1080 par défaut")
            SCREEN_WIDTH, SCREEN_HEIGHT = 1920, 1080
        
        # Création de l'écran
        logger.debug(f"📸 Tentative de création de l'écran {SCREEN_WIDTH}x{SCREEN_HEIGHT}...")
        from slideshow.display import open_screen
        screen, SCREEN_WIDTH, SCREEN_HEIGHT = open_screen(config, SCREEN_WIDTH, SCREEN_HEIGHT)
        logger.info(f"✅ Écran créé avec succès : {screen.get_size()}")
        
        pygame.mouse.set_visible(False)
        logger.debug(f"📸 Mouse cursor hidden.")       

        # Juste après l'allumage : l'image de l'écran de démarrage reste affichée jusqu'à la première photo
        try:
            from utils import boot_screen
            boot_image = boot_screen.boot_background(SCREEN_WIDTH, SCREEN_HEIGHT)
            if boot_image is not None:
                screen.blit(boot_image, (0, 0))
                pygame.display.flip()
        except Exception as e:
            logger.debug(f"Écran de démarrage non repris : {e}")


        # --- Enregistrement des gestionnaires de signaux ---
        if hasattr(signal, "SIGUSR1"):  # Windows : commandes par fichier (utils/slideshow_commands.py)
            signal.signal(signal.SIGUSR1, signal_handler_next)      # Pour "suivant"
            signal.signal(signal.SIGUSR2, signal_handler_previous)   # Pour "précédent"
            signal.signal(signal.SIGTSTP, signal_handler_pause_toggle) # Pour "pause/reprendre"
        logger.debug(f"📸 Signal handlers registered.")

        # Initialiser le fichier de statut
        update_status_file({"paused": False})

        try:
            import locale
            locale.setlocale(locale.LC_TIME, 'fr_FR.UTF-8')
            logger.debug(f"📸 Locale set to fr_FR.UTF-8.")
        except locale.Error:
            logger.warning(f"Avertissement: locale fr_FR.UTF-8 non disponible. Les dates seront en anglais.")

        # Bouton physique : surveillé par l'application web (utils/gpio_button.py), pour pouvoir aussi réveiller le cadre

        logger.debug(f"📸 Entering main slideshow loop.")
        
        # --- Initialisation de la surface précédente pour la transition ---
        previous_photo_surface = None

        # --- Vérification et chargement de la playlist personnalisée (une seule fois) ---
        custom_playlist = None
        playlist_name = None
        custom_layout = None  # disposition propre à la playlist (None : comme le diaporama)
        now_playing.update("pimmich", state="stopped")  # état laissé par une exécution précédente
        # Musique de fond du diaporama principal (une playlist peut avoir la sienne)
        if not os.path.exists(CUSTOM_PLAYLIST_FILE) and config.get("background_music"):
            _current_background_music = config.get("background_music")
            play_background_music(_current_background_music)
        is_custom_run = False # Drapeau pour indiquer un cycle de playlist unique
        if os.path.exists(CUSTOM_PLAYLIST_FILE):
            try:
                with open(CUSTOM_PLAYLIST_FILE, 'r') as f:
                    playlist_data = json.load(f)
                
                if isinstance(playlist_data, dict) and 'name' in playlist_data and 'photos' in playlist_data:
                    playlist_name = playlist_data['name']
                    custom_playlist_paths = playlist_data['photos']
                else:
                    # Fallback pour l'ancienne structure (juste une liste de chemins)
                    custom_playlist_paths = playlist_data
                
                # Convertir les chemins relatifs en chemins absolus
                custom_playlist = [str(Path(BASE_DIR) / 'static' / 'prepared' / p) for p in custom_playlist_paths]
                
                if isinstance(playlist_data, dict):
                    custom_layout = playlist_data.get('layout')

                # Gestion de la musique
                _current_background_music = playlist_data.get('music_file')
                if _current_background_music:
                    play_background_music(_current_background_music)

                logger.info(f"📸 Playlist personnalisée '{playlist_name or 'Sans nom'}' chargée avec {len(custom_playlist)} photos.")
                is_custom_run = True # On active le drapeau pour le premier passage
                update_status_file({"is_custom": True})
                os.remove(CUSTOM_PLAYLIST_FILE) # Supprimer pour ne pas la réutiliser au prochain démarrage
            except Exception as e:
                logger.info(f"📸 Erreur chargement playlist personnalisée: {e}. Utilisation de la playlist par défaut.")

        # Afficher l'écran titre si une playlist personnalisée est lancée
        if playlist_name:
            # Utiliser une durée spécifique pour les écrans d'info, configurable
            info_duration = int(config.get("info_display_duration", 5))
            display_title_slide(screen, SCREEN_WIDTH, SCREEN_HEIGHT, playlist_name, info_duration, config, photos_for_slide=custom_playlist)
            previous_photo_surface = screen.copy() # Capturer l'écran titre pour la première transition

        while True:
            config = load_config() # Recharger la config à chaque itération

            # Nuit : horloge discrète (si choisie) au lieu des photos ; soir : luminosité réduite
            if not is_within_active_hours(config):
                from utils import night
                if night.clock_at_night(config):
                    run_night_clock(screen, SCREEN_WIDTH, SCREEN_HEIGHT, config)
                    previous_photo_surface = None
                    continue
            update_brightness(config)

            # Partie du jeu « Où et quand ? » ouverte : l'écran du jeu à la place des photos
            from utils import family_game
            if family_game.running():
                run_game(screen, SCREEN_WIDTH, SCREEN_HEIGHT)
                previous_photo_surface = None
                continue

            # Musique en cours et mode jukebox / karaoké : la pochette (et les paroles) à la place des photos
            if jukebox_track(config):
                run_jukebox(screen, SCREEN_WIDTH, SCREEN_HEIGHT, config)
                previous_photo_surface = None
                continue

            # --- CORRECTION: Charger les paramètres de transition ici pour qu'ils soient toujours définis ---
            # Auparavant, ils n'étaient définis que si aucune playlist personnalisée n'était utilisée.
            transition_type = config.get("transition_type", "fade")
            transition_enabled = config.get("transition_enabled", True)
            transition_duration = float(config.get("transition_duration", 1.0))

            # --- Vérification et affichage immédiat de nouvelle carte postale ---
            if NEW_POSTCARD_FLAG.exists():
                logger.info(f"📸 Nouvelle carte postale détectée.")
                
                # Déclencher le clignotement de l'icône pour 30 secondes
                global _envelope_blink_end_time
                _envelope_blink_end_time = datetime.now() + timedelta(seconds=30)

                new_postcard_path_str = ""
                try:
                    # 1. Lire le chemin de la nouvelle photo
                    with open(NEW_POSTCARD_FLAG, 'r') as f:
                        new_postcard_path_str = f.read().strip()
                    
                    new_postcard_path = Path(new_postcard_path_str)

                    if new_postcard_path.exists():
                        # 2. Jouer le son
                        lang = config.get('language', 'fr') # Récupérer la langue, avec 'fr' comme défaut
                        
                        # Construire le chemin du son spécifique à la langue
                        lang_sound_path = SOUNDS_DIR / f'notification_{lang}.wav'
                        
                        # Utiliser le son spécifique s'il existe, sinon le son par défaut
                        notification_sound_path = lang_sound_path if lang_sound_path.exists() else SOUNDS_DIR / 'notification.wav'
                        
                        if notification_sound_path.exists():
                            if not pygame.mixer.get_init(): # S'assurer que le mixer est initialisé
                                pygame.mixer.init()
                            # Appliquer le volume configuré
                            volume = int(config.get('notification_sound_volume', 80)) / 100.0
                            pygame.mixer.music.set_volume(volume)
                            notification_sound = pygame.mixer.Sound(str(notification_sound_path))
                            notification_sound.play()
                        
                        # 3. Afficher immédiatement la nouvelle carte postale
                        logger.info(f"📸 Affichage immédiat de la nouvelle carte postale : {new_postcard_path}")
                        
                        # Recharger la police pour l'overlay
                        font_path_config = config.get("clock_font_path", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
                        clock_font_size_config = int(config.get("clock_font_size", 72))
                        try:
                            main_font_loaded = pygame.font.Font(font_path_config, clock_font_size_config)
                        except Exception as e:
                            main_font_loaded = pygame.font.SysFont("Arial", clock_font_size_config)

                        pil_image = Image.open(new_postcard_path)

                        # Afficher avec pan/zoom pour la durée configurée
                        display_photo_with_pan_zoom(screen, pil_image, SCREEN_WIDTH, SCREEN_HEIGHT, config, main_font_loaded, ignore_postcard_flag=True, photo_path=None)
                        
                        # Mettre à jour la surface précédente pour la transition suivante
                        previous_photo_surface = screen.copy()
                    else:
                        logger.info(f"📸 Erreur: le chemin '{new_postcard_path_str}' dans le fichier drapeau n'existe pas.")

                except Exception as e:
                    logger.info(f"📸 Erreur lors du traitement de la nouvelle carte postale: {e}")
                    traceback.print_exc()
                finally:
                    # 4. Supprimer le drapeau pour ne pas rejouer
                    if NEW_POSTCARD_FLAG.exists():
                        NEW_POSTCARD_FLAG.unlink()

            # --- Construction de la playlist ---
            if is_custom_run:
                playlist = custom_playlist
            else:
                # Construction de la playlist par défaut
                filter_states = load_filter_states()
                favorites = load_favorites()
                display_sources = config.get("display_sources", ["immich"])
                videos_only = config.get("media_mode") == "videos"  # mode « Vidéos seulement » : les vidéos s'enchaînent
                slideshow_video_enabled = config.get("slideshow_video_enabled", True) or videos_only
                
                candidates = []  # (source, photo de base)
                for source in display_sources:
                    source_dir = PREPARED_BASE_DIR / source
                    if source_dir.is_dir():
                        base_photos = sorted(f for f in source_dir.iterdir() if f.is_file() and (f.suffix.lower() in ('.jpg', '.jpeg', '.png') or f.suffix.lower() in VIDEO_EXTENSIONS) and not f.name.endswith(('_polaroid.jpg', '_thumbnail.jpg', '_postcard.jpg')))
                        for photo_path_obj in base_photos:
                            # Filtrer les vidéos si l'option est désactivée
                            if photo_path_obj.suffix.lower() in VIDEO_EXTENSIONS and not slideshow_video_enabled:
                                continue
                            candidates.append((source, photo_path_obj))

                # Même photo reçue par plusieurs sources : n'en garder qu'une (de préférence celle mise en favori)
                if config.get("hide_duplicates", True):
                    candidates.sort(key=lambda c: f"{c[0]}/{c[1].name}" not in favorites)  # tri stable : favoris d'abord
                    kept = set(remove_duplicates([str(p) for _, p in candidates]))
                    candidates = [c for c in candidates if str(c[1]) in kept]

                if not _photo_index_cache:
                    _photo_index_cache.update(photo_index.load())  # index déjà construit : utilisable tout de suite
                # Tri automatique : photos floues, très sombres, captures d'écran, rafales (sauf photos remises à la main)
                if config.get("auto_filter_enabled", True) and _photo_index_cache:
                    try:
                        from utils import photo_quality
                        hashes = None
                        if config.get("filter_bursts", True):
                            paths = [str(p) for _, p in candidates]
                            hashes = {photo_index.key_for(p): h for p, h in hashes_for(paths).items() if h is not None}
                        rejected = photo_quality.excluded(_photo_index_cache, config, hashes)
                        if rejected:
                            before = len(candidates)
                            candidates = [c for c in candidates if f"{c[0]}/{c[1].name}" not in rejected]
                            logger.info(f"[Tri automatique] {before - len(candidates)} photo(s) écartée(s) du diaporama")
                    except Exception as e:
                        logger.warning(f"[Tri automatique] Ignoré : {e}")

                if videos_only:
                    videos = [c for c in candidates if c[1].suffix.lower() in VIDEO_EXTENSIONS]
                    if videos:
                        candidates = videos
                    else:
                        videos_only = False
                        logger.warning("[Vidéos seulement] Aucune vidéo dans les sources affichées : diaporama normal.")

                all_media = [get_path_to_display(photo_path_obj, source, filter_states) for source, photo_path_obj in candidates]

                refresh_photo_index(config)
                if videos_only:
                    playlist = list(all_media)  # chaque vidéo une fois par tour, dans un ordre au hasard
                    logger.info(f"[Vidéos seulement] {len(playlist)} vidéo(s) à enchaîner")
                else:
                    prepare_memories(config, SCREEN_WIDTH, SCREEN_HEIGHT)
                    playlist = build_playlist(all_media, config, favorites)
                playlist = arrange_playlist(playlist)
                from utils import surprises
                surprises.set_media(all_media, layout_engine.is_message)

                # Médias tout juste publiés (nouveaux messages) : affichés en premier, le plus récent d'abord
                playlist = apply_priority(playlist, all_media, pop_priority())
            
            # --- Chargement de la police à chaque itération ---
            # C'est plus robuste, surtout après une réinitialisation de l'affichage.
            font_path_config = config.get("clock_font_path", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
            clock_font_size_config = int(config.get("clock_font_size", 72))
            try:
                main_font_loaded = pygame.font.Font(font_path_config, clock_font_size_config)
            except Exception as e:
                logger.info(f"Erreur chargement police : {e}. Utilisation de la police système.")
                main_font_loaded = pygame.font.SysFont("Arial", clock_font_size_config)
            # --- Fin du chargement de la police ---
            
            if not playlist:
                logger.info(f"Aucune photo trouvée dans les sources activées. Vérification dans 60 secondes.")
                
                screen.fill((0, 0, 0))
                
                text_color = parse_color(config.get("clock_color", "#FFFFFF"))
                outline_color = parse_color(config.get("clock_outline_color", "#000000"))
                
                try:
                    font_path = config.get("clock_font_path", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
                    font_size = int(config.get("clock_font_size", 72) * 0.6) # Augmenté de 0.5
                    message_font = pygame.font.Font(font_path, font_size)
                    ip_font_size = int(config.get("clock_font_size", 72) * 0.8) # Augmenté de 0.65
                    ip_font = pygame.font.Font(font_path, ip_font_size)
                    small_font_size = int(config.get("clock_font_size", 72) * 0.4) # Augmenté de 0.35
                    small_font = pygame.font.Font(font_path, small_font_size)
                except Exception:
                    message_font = pygame.font.SysFont("Arial", 48)
                    ip_font = pygame.font.SysFont("Arial", 64)
                    small_font = pygame.font.SysFont("Arial", 32)

                # --- Logo ---
                logo_surface, logo_height, logo_spacing = None, 0, 30
                try:
                    logo_path = Path(BASE_DIR) / 'static' / 'pimmich_logo.png'
                    if logo_path.exists():
                        logo_img = pygame.image.load(str(logo_path)).convert_alpha()
                        original_width, original_height = logo_img.get_size()
                        new_width = 300
                        new_height = int(new_width * (original_height / original_width))
                        logo_surface = pygame.transform.smoothscale(logo_img, (new_width, new_height))
                        logo_height = logo_surface.get_height()
                except Exception as e:
                    logger.info(f"Erreur chargement du logo : {e}")

                # --- Génération du QR Code ---
                qr_surface, qr_height, qr_spacing = None, 0, 30
                try:
                    ip_address_for_qr = get_local_ip()
                    from utils.platform_info import guest_base_url
                    url = guest_base_url(ip_address_for_qr)
                    qr_img_pil = qrcode.make(url, box_size=8).convert('RGB')
                    qr_surface = pygame.image.frombytes(qr_img_pil.tobytes(), qr_img_pil.size, qr_img_pil.mode)
                    qr_height = qr_surface.get_height()
                except Exception as e:
                    logger.info(f"Erreur génération QR code : {e}")

                ip_address = get_local_ip()
                messages = [
                    (message_font, _("Aucune photo trouvée.")),
                    (ip_font, _("Configurez sur : http://%(ip)s", ip=ip_address)),
                    (small_font, _("(Identifiants dans credentials.json à la racine de la SD)")),
                    (message_font, _("Résolution de l'écran : [%(w)s x %(h)s]", w=SCREEN_WIDTH, h=SCREEN_HEIGHT)),
                    (message_font, _("Nouvelle tentative dans 60 secondes..."))
                ]
                
                line_spacing = 20
                text_block_height = sum(font.get_height() for font, _ in messages) + (len(messages) - 1) * line_spacing
                
                # Calcul de la hauteur totale pour un centrage parfait
                total_height = text_block_height
                if logo_surface: total_height += logo_height + logo_spacing
                if qr_surface: total_height += qr_height + qr_spacing + small_font.get_height() + 10
                current_y = (SCREEN_HEIGHT - total_height) // 2

                if logo_surface:
                    logo_rect = logo_surface.get_rect(centerx=SCREEN_WIDTH // 2, top=current_y)
                    screen.blit(logo_surface, logo_rect)
                    current_y += logo_height + logo_spacing

                for font, txt in messages:
                    text_surface = font.render(txt, True, text_color)
                    text_rect = text_surface.get_rect(centerx=SCREEN_WIDTH // 2, top=current_y)
                    draw_text_with_outline(screen, txt, font, text_color, outline_color, text_rect.topleft, anchor="topleft")
                    current_y += font.get_height() + line_spacing

                # Affichage du QR Code
                if qr_surface:
                    current_y += qr_spacing - line_spacing # Ajuster l'espacement avant le QR
                    qr_title_text = _("Scannez pour configurer")
                    qr_title_surface = small_font.render(qr_title_text, True, text_color)
                    qr_title_rect = qr_title_surface.get_rect(centerx=SCREEN_WIDTH // 2, top=current_y)
                    draw_text_with_outline(screen, qr_title_text, small_font, text_color, outline_color, qr_title_rect.topleft, anchor="topleft")
                    current_y += qr_title_surface.get_height() + 10
                    qr_rect = qr_surface.get_rect(centerx=SCREEN_WIDTH // 2, top=current_y)
                    screen.blit(qr_surface, qr_rect)
                
                pygame.display.flip()

                time.sleep(60)
                continue

            # Messages espacés : chacun est suivi d'assez de photos pour être affiché dans une composition
            playlist = layout_engine.spread_messages(playlist, layout_engine.resolve(config, custom_layout if is_custom_run else None),
                                                     config.get("compositions_include_messages", True))
            playlist_index = 0
            while 0 <= playlist_index < len(playlist):
                # Vérifier si une carte postale est arrivée pour sortir de la boucle et la traiter immédiatement
                if NEW_POSTCARD_FLAG.exists():
                    break
                from utils import family_game
                if family_game.running():  # une partie commence : l'écran du jeu (boucle principale)
                    break
                if RELOAD_FLAG.exists() and not is_custom_run:  # nouveaux médias : liste refaite, sans redémarrer (playlist : à sa fin)
                    RELOAD_FLAG.unlink(missing_ok=True)
                    logger.info("🔄 Nouveaux médias : liste du diaporama refaite")
                    break

                # Ordre demandé depuis l'interface (onglet « À suivre ») : appliqué avant le média suivant
                playlist, playlist_index = play_queue.apply_requested_order(playlist, playlist_index)

                # Mode fête : les photos tout juste envoyées passent tout de suite, en grand (sans redémarrer)
                from utils import party
                arrived = party.pop_live()
                if arrived:
                    playlist = party.inject(playlist, playlist_index, [item["path"] for item in arrived])
                    _live_arrivals.update(os.path.realpath(item["path"]) for item in arrived)
                    logger.info(f"[Fête] {len(arrived)} nouvelle(s) photo(s) affichée(s) tout de suite")
                arrival = os.path.realpath(playlist[playlist_index]) in _live_arrivals

                # Mur de cadres : un morceau de la grande photo partagée, affiché à l'heure dite (sans décaler la playlist)
                from utils import frame_wall
                wall_tile = frame_wall.pending()
                if wall_tile:
                    show_wall_tile(screen, wall_tile, SCREEN_WIDTH, SCREEN_HEIGHT)
                    continue

                # Disposition de cette diapositive : photo unique ou composition des photos suivantes
                layout_plan = layout_engine.resolve(config, custom_layout if is_custom_run else None)
                update_brightness(config)  # baisse du soir et teinte selon l'heure
                forced_layout = pop_forced_layout()  # « afficher maintenant » depuis l'interface (une fois)
                slide_plan = layout_engine.resolve(config, forced_layout) if forced_layout else layout_plan
                composition_path, composition_used = None, 0
                include_messages = config.get("compositions_include_messages", True)
                if forced_layout is not None:
                    wanted = bool(slide_plan.formats)
                else:  # un message arrive : affiché dans une disposition qui accepte les messages, plutôt que seul
                    wanted, slide_plan = layout_engine.plan_for_slide(slide_plan, playlist[playlist_index], _composition["counter"], include_messages)
                    wanted = wanted and bool(slide_plan.formats) and not arrival  # photo de la fête qui arrive : en grand
                _live_arrivals.discard(os.path.realpath(playlist[playlist_index]))
                memories_slide = None if forced_layout is not None or config.get("media_mode") == "videos" \
                    else pop_memories_slide(config, SCREEN_WIDTH, SCREEN_HEIGHT)
                if memories_slide:  # « Ce jour-là » : une diapositive en plus, sans décaler la playlist
                    composition_path, composition_used, wanted = memories_slide, 0, False
                if wanted and not layout_engine.is_video(playlist[playlist_index]):
                    prepare_composition(config, slide_plan, playlist, playlist_index, SCREEN_WIDTH, SCREEN_HEIGHT, force=forced_layout is not None, base_plan=layout_plan)
                    # On attend la composition préparée pour cette diapositive (l'écran garde l'image précédente) :
                    # sinon, quand la préparation dure plus que l'affichage d'une photo, les compositions ne passent jamais
                    composition_path, composition_used = take_composition(playlist, playlist_index, wait_seconds=40)

                photo_path = composition_path or playlist[playlist_index]
                CURRENT_SLIDE["path"] = photo_path

                # Préparer dès maintenant la composition suivante, pendant l'affichage de celle-ci
                next_index = (playlist_index + (composition_used if composition_path else 1)) % len(playlist)
                next_counter = 0 if composition_path else _composition["counter"] + 1
                publish_queue(playlist=playlist, index=playlist_index, override=composition_path,
                              consumed=composition_used if composition_path else 1,
                              plan=layout_plan, next_index=next_index, next_counter=next_counter, include_messages=include_messages)
                next_wanted, next_plan = layout_engine.plan_for_slide(layout_plan, playlist[next_index], next_counter, include_messages)
                if next_wanted and next_plan.formats:
                    prepare_composition(config, next_plan, playlist, next_index, SCREEN_WIDTH, SCREEN_HEIGHT, base_plan=layout_plan)
                
                # Réinitialiser les requêtes de changement de photo
                global next_photo_requested, previous_photo_requested
                next_photo_requested = False
                previous_photo_requested = False

                logger.info(f"🖼️ Affichage de la photo: {photo_path}")
                
                # --- Contrôle du ventilateur ---
                if GPIO_AVAILABLE:
                    try:
                        temp = psutil.sensors_temperatures()['cpu_thermal'][0].current
                        control_fan(temp)
                    except Exception as e:
                        logger.debug(f"Erreur lors de la lecture de la température ou du contrôle du ventilateur : {e}")

                # --- CORRECTIF: Vérifier si le fichier existe avant de tenter de l'afficher ---
                if not os.path.exists(photo_path):
                    logger.warning(f"🖼️ Fichier non trouvé (probablement supprimé) : {photo_path}. Passage au suivant.")
                    playlist_index += 1
                    continue

                # Vérifier si le fichier est une vidéo ou une image
                is_video = any(photo_path.lower().endswith(ext) for ext in VIDEO_EXTENSIONS)

                # Écrire le chemin de la photo actuelle dans le fichier d'état
                try:
                    with open(CURRENT_PHOTO_FILE, "w") as f:
                        path_to_write = Path(photo_path)
                        if is_video:
                            # Pour une vidéo, on écrit le chemin de sa vignette pour l'aperçu live
                            thumbnail_path = path_to_write.with_name(f"{path_to_write.stem}_thumbnail.jpg")
                            if thumbnail_path.exists():
                                path_to_write = thumbnail_path

                        # Convertir le chemin absolu en chemin relatif au dossier 'static'
                        relative_path = path_to_write.relative_to(Path(BASE_DIR) / 'static')
                        f.write(str(relative_path))
                    try:
                        from utils import history
                        shown = [playlist[(playlist_index + k) % len(playlist)] for k in range(composition_used)] if composition_path else []
                        if composition_path and not shown:
                            from utils import surprises
                            shown = surprises.photos_of(composition_path)
                        history.displayed(Path(CURRENT_PHOTO_FILE).read_text().strip(),
                                          [str(Path(p).relative_to(Path(BASE_DIR) / 'static')) for p in shown])  # en mémoire vive : pas d'écriture SD
                    except Exception:
                        pass
                except Exception as e:
                    logger.info(f"Erreur écriture fichier photo actuelle : {e}")

                if is_video:
                    display_video(screen, photo_path, SCREEN_WIDTH, SCREEN_HEIGHT, config, main_font_loaded, previous_photo_surface, pygame.time.Clock())
                    
                    # Si Pygame a été fermé pour la vidéo (sur tous les Raspberry Pi), on ré-initialise l'affichage.
                    # On laisse 0.8 seconde de pause pour laisser Wayland détruire la surface mpv avant de relancer Pygame.
                    if pi_model in [1, 2, 3, 4, 5]:
                        time.sleep(VIDEO_HANDOVER_SECONDS)  # Wayland libère la surface de mpv
                        screen, SCREEN_WIDTH, SCREEN_HEIGHT = reinit_pygame()
                        # Recharger la police car pygame.quit() l'a invalidée
                        font_path_config = config.get("clock_font_path", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
                        clock_font_size_config = int(config.get("clock_font_size", 72))
                        try:
                            main_font_loaded = pygame.font.Font(font_path_config, clock_font_size_config)
                        except Exception:
                            main_font_loaded = pygame.font.SysFont("Arial", clock_font_size_config)
                        # Relancer la musique si elle était active
                        if _current_background_music:
                            play_background_music(_current_background_music)
                    else:
                        # Cas général (PC de bureau)
                        from slideshow.display import open_screen
                        screen, SCREEN_WIDTH, SCREEN_HEIGHT = open_screen(config, SCREEN_WIDTH, SCREEN_HEIGHT)
                        pygame.mouse.set_visible(False)
                        
                    # Pas de bandeau « Reprise » : le média suivant s'affiche directement (sans transition depuis une image périmée)
                    previous_photo_surface = None
                else: # C'est une image
                    current_pil_image = None # Initialize to None to ensure it's always defined
                    try:
                        plain = not composition_path and not arrival and not layout_engine.is_message(photo_path)
                        revealed = reveal_photo(screen, photo_path, config, SCREEN_WIDTH, SCREEN_HEIGHT) if plain else None
                        # Perform transition if it's not the first photo and transition is enabled
                        if revealed is not None:
                            current_pil_image = revealed
                        elif previous_photo_surface is not None and transition_enabled and transition_duration > 0 and transition_type != "none": # Added transition_type check
                            rhythm = beat_sync(config)
                            if rhythm:  # musique de fond : la transition part sur un temps et dure un nombre entier de temps
                                from utils import beat
                                transition_duration = beat.transition_seconds(rhythm, transition_duration)
                                wait_for_beat(rhythm)
                            current_pil_image = perform_transition(screen, previous_photo_surface, photo_path, transition_duration, SCREEN_WIDTH, SCREEN_HEIGHT, main_font_loaded, config, transition_type)
                            # Si la transition a échoué (ex: fichier non trouvé), on passe au suivant
                            if current_pil_image is None:
                                previous_photo_surface = None # Réinitialiser pour ne pas tenter de transitionner depuis une surface vide
                                playlist_index += 1
                                continue
                        else:
                            # For the first image or no transition, just load and blit it directly
                            current_pil_image = Image.open(photo_path)
                            if current_pil_image.mode != 'RGB': current_pil_image = current_pil_image.convert('RGB')
                            current_pil_image = fit_to_screen(current_pil_image, SCREEN_WIDTH, SCREEN_HEIGHT)
                            # For the first image, we need to blit it directly before pan/zoom takes over
                            # This blit is only for the initial display, not part of pan/zoom animation
                            screen.blit(pygame.image.frombytes(current_pil_image.tobytes(), current_pil_image.size, current_pil_image.mode), (0,0)) # type: ignore
                            draw_overlay(screen, SCREEN_WIDTH, SCREEN_HEIGHT, config, main_font_loaded, None)
                            pygame.display.flip()
                    except Exception as e:
                        logger.info(f"🖼️ Error loading or transitioning to photo {photo_path}: {e}")
                        traceback.print_exc()
                        current_pil_image = None # Explicitly set to None on error
                        playlist_index += 1
                        continue

                    if current_pil_image: # Only proceed if image was successfully loaded
                        slide_config = config
                        if composition_path:  # plusieurs photos à regarder : durée allongée si besoin
                            slide_config = dict(config, display_duration=layout_engine.composition_seconds(config, composition_used or 4))
                        rhythm = beat_sync(config)
                        if rhythm:  # musique de fond : la photo reste un nombre entier de mesures
                            from utils import beat
                            slide_config = dict(slide_config, display_duration=beat.snap_duration(rhythm, float(slide_config.get("display_duration", 10))))
                        from utils import surprises
                        scene = surprises.take_scene(composition_path) if composition_path else None
                        if not (scene and play_scene(screen, scene, SCREEN_WIDTH, SCREEN_HEIGHT)):
                            display_photo_with_pan_zoom(screen, current_pil_image, SCREEN_WIDTH, SCREEN_HEIGHT, slide_config, main_font_loaded, photo_path)
                        previous_photo_surface = screen.copy()
                    else:
                        logger.info(f"🖼️ Skipping photo {photo_path} due to loading error.")

                # --- Logique de navigation ---
                if composition_path:
                    # Une composition regroupe les diapositives qu'elle a utilisées
                    _composition["counter"] = 0
                    if previous_photo_requested:
                        playlist_index -= 1
                    else:
                        playlist_index += composition_used
                elif next_photo_requested:
                    _composition["counter"] += 1
                    playlist_index += 1
                elif previous_photo_requested:
                    playlist_index -= 1
                else: # Comportement normal
                    _composition["counter"] += 1
                    playlist_index += 1

                # Gérer le bouclage de la playlist
                if playlist_index >= len(playlist):
                    from utils import rotation
                    if not is_custom_run and len(playlist) >= rotation.MIN_REBUILD:
                        logger.info("🔄 Toutes les photos sont passées : nouvel ordre pour le tour suivant")
                        break
                    playlist_index %= len(playlist)  # une composition peut dépasser la fin
                if playlist_index < 0: playlist_index = len(playlist) - 1

            # --- Logique de fin de playlist personnalisée ---
            if is_custom_run:
                logger.info(f"🖼️ Playlist personnalisée terminée. Retour au diaporama standard.")
                if pygame.mixer.get_init() and pygame.mixer.music.get_busy():
                    pygame.mixer.music.fadeout(2000)
                _current_background_music = None
                now_playing.update("pimmich", state="stopped")
                is_custom_run = False # Le prochain tour de boucle while True construira la playlist par défaut.
                update_status_file({"is_custom": False})
                playlist = [] # Vider la playlist pour forcer la reconstruction.
    except KeyboardInterrupt:
        logger.info(f"Arrêt manuel du diaporama.")
    except Exception as e:
        logger.info(f"FATAL ERROR IN SLIDESHOW: {e}")
        traceback.print_exc() # Print full traceback for any unhandled error
    finally:
        # --- MODIFICATION SIGALOU 30/01/2026 ---
        # La gestion de l'alimentation de l'écran est maintenant centralisée dans le `slideshow_manager`.
        # On retire l'appel ici pour éviter les doubles appels et les conditions de concurrence
        # qui pouvaient empêcher la prise connectée de s'éteindre correctement.
        # from utils.display_manager import set_display_power
        # set_display_power(False)
        # Nettoyer le fichier d'état à la sortie
        if os.path.exists(CURRENT_PHOTO_FILE):
            os.remove(CURRENT_PHOTO_FILE)
        if os.path.exists(STATUS_FILE):
            os.remove(STATUS_FILE)
        pygame.quit()
        if GPIO_AVAILABLE:
            GPIO.cleanup()
        logger.info(f"🖼️ Pygame exited cleanly.")

if __name__ == "__main__":
    # Titres des compositions à thème traduits dans la langue du cadre
    from utils import themed_compositions
    themed_compositions.set_translator(_)
    # Appliquer la sortie audio choisie (HDMI / jack) avant de lancer vidéos et musique
    apply_audio_output(load_config().get("video_audio_output", "auto"))
    start_slideshow()
