"""
Où tourne Pimmich ? Un Raspberry Pi (cadre photo) ou un ordinateur Mac / Windows / Linux (édition « événement » :
un portable qui affiche le diaporama sur un écran ou un vidéoprojecteur, pour un mariage par exemple).

  - tmp_path(nom) : fichiers d'échange en mémoire entre l'interface et le diaporama (/tmp sur le Raspberry Pi,
    le dossier temporaire du système ailleurs) ;
  - desktop() : édition ordinateur, « événement » (pas de Wi-Fi géré, pas de sudo, pas de sway) ;
  - web_port() / guest_base_url() : adresse donnée aux invités (avec le port sur un ordinateur).
"""
import os
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

WINDOWS = sys.platform.startswith("win")
MAC = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")


def desktop():
    """
    Édition ordinateur : demandée par le lanceur pimmich_event.py (PIMMICH_EDITION=event), ou tout système autre que
    Linux. À ne pas confondre avec PIMMICH_DESKTOP=1 : bureau Raspberry Pi OS (administration seule, sans diaporama).
    """
    return os.environ.get("PIMMICH_EDITION") == "event" or not LINUX


def tmp_dir():
    if LINUX:
        return Path("/tmp")
    folder = Path(tempfile.gettempdir()) / "pimmich"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def tmp_path(name):
    """Fichier d'échange : /tmp/<nom> sur Linux (inchangé pour les scripts du cadre), sinon le dossier temporaire."""
    return tmp_dir() / name


def web_port():
    try:
        return int(os.environ.get("PIMMICH_PORT") or (8080 if desktop() else 80))
    except ValueError:
        return 8080 if desktop() else 80


def guest_base_url(host):
    """« http://adresse » pour les invités (QR codes), avec le port quand ce n'est pas 80."""
    port = web_port()
    return f"http://{host}" + ("" if port == 80 else f":{port}")


def local_ip():
    """Adresse de cet appareil sur le réseau local, ou None."""
    if LINUX:
        try:
            out = subprocess.run(["hostname", "-I"], capture_output=True, text=True, check=True, timeout=2).stdout.split()
            if out:
                return out[0]
        except (OSError, subprocess.SubprocessError):
            pass
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("8.8.8.8", 80))  # rien n'est envoyé : le système choisit seulement l'adresse de départ
            return s.getsockname()[0]
        except OSError:
            return None
