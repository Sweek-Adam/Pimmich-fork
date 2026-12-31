"""Accueil : santé du cadre, assistant de démarrage, ambiances, disposition immédiate, QR code des invités."""
from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from web.core import _, _send_slideshow_signal
import io
import qrcode
from flask import send_file
from utils import ambiances, health, layout_engine, now_playing, spotify
from utils.message_renderer import N_
from utils.platform_info import tmp_path

FORCE_LAYOUT_FILE = tmp_path("pimmich_force_layout.json")


def _tr(text, **params):
    """Traduit un texte marqué N_ ailleurs (appel indirect : l'extracteur ne doit pas prendre la clé du dict pour un texte)."""
    return _(text, **params) if params else _(text)


def _translated(items):
    """Traduit les textes (marqués N_) et insère leurs paramètres."""
    out = []
    for item in items:
        item = dict(item)
        params = {k: _tr(v) if isinstance(v, str) else v for k, v in (item.pop("params", {}) or {}).items()}
        item["title"] = _tr(item["title"])
        item["detail"] = _tr(item["detail"], **params)
        out.append(item)
    return out


@app.route('/api/health', methods=['GET'])
@login_required
def health_api():
    config = dict(load_config())
    config["_active_hours"] = is_display_expected(config)
    workers = {"Immich": immich_status_manager.get_status().get("status_message"),
               "Samba": samba_status_manager.get_status().get("status_message"),
               "Google Drive": gdrive_status_manager.get_status().get("status_message")}
    items = health.checks(config, is_slideshow_running(), is_admin(), proxy_host_ok=bool(request.host), worker_messages=workers)
    return jsonify({"success": True, "items": _translated(items)})


@app.route('/api/hardware', methods=['GET'])
@login_required
def hardware_api():
    from utils import hardware
    return jsonify({"success": True, **hardware.status()})


@app.route('/api/memories/today', methods=['GET'])
@login_required
def memories_today_api():
    """« Ce jour-là » : photos prises un jour comme aujourd'hui, les années précédentes."""
    from utils import photo_index
    today = datetime.now().date()
    items = [{"thumb": url_for("static", filename=f"prepared/{key}"), "year": taken.year, "years_ago": today.year - taken.year}
             for key, taken in photo_index.on_this_day(today)
             if (photo_index.PREPARED_DIR / key).is_file()]
    return jsonify({"success": True, "items": items[-24:]})


@app.route('/api/setup', methods=['GET'])
@login_required
def setup_api():
    config = load_config()
    steps = [dict(s, title=_tr(s["title"])) for s in health.setup_steps(config, is_admin())]
    return jsonify({"success": True, "steps": steps, "dismissed": bool(config.get("setup_dismissed")),
                    "done": sum(1 for s in steps if s["done"]), "total": len(steps)})


@app.route('/api/setup/dismiss', methods=['POST'])
@login_required
def setup_dismiss_api():
    config = dict(load_config())
    config["setup_dismissed"] = bool((request.get_json(silent=True) or {}).get("dismissed", True))
    save_config(config)
    return jsonify({"success": True})


SETUP_MARKS = {"guests"}  # étapes validées par une action de l'utilisateur (ex. lien des invités partagé)


@app.route('/api/setup/mark', methods=['POST'])
@login_required
def setup_mark_api():
    step = (request.get_json(silent=True) or {}).get("step")
    if step not in SETUP_MARKS:
        return jsonify({"success": False, "message": _("Étape inconnue.")}), 400
    config = dict(load_config())
    marks = set(config.get("setup_marks") or [])
    if step not in marks:
        config["setup_marks"] = sorted(marks | {step})
        save_config(config)
    return jsonify({"success": True})


@app.route('/api/ambiances', methods=['GET'])
@login_required
def ambiances_api():
    current = load_config().get("ambiance")
    items = [dict(a, label=_tr(a["label"]), description=_tr(a["description"])) for a in ambiances.listing(current)]
    return jsonify({"success": True, "ambiances": items, "current": current, "can_restore": bool(load_config().get("ambiance_backup"))})


@app.route('/api/ambiance', methods=['POST'])
@login_required
def apply_ambiance_api():
    key = (request.get_json(silent=True) or {}).get("ambiance")
    previous_config = dict(load_config())
    try:
        config = ambiances.apply(load_config(), key)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    save_config(config)
    restart_slideshow_process()
    spotify.play_linked_in_background((config.get("spotify_links") or {}).get(f"ambiance:{key}"), logger)  # musique associée
    label = _("Mes réglages") if key == ambiances.MINE else _tr(ambiances.AMBIANCES[key]["label"])
    from web.routes_history import log
    log("ambiance", _("Ambiance « %(name)s »", name=label), {"type": "restore_config", "data": previous_config})
    return jsonify({"success": True, "message": _("Ambiance « %(name)s » appliquée.", name=label)})


@app.route('/api/slideshow/layout/now', methods=['POST'])
@login_or_internal_required
def force_layout_now_api():
    """Affiche tout de suite une diapositive avec cette disposition (une seule fois), puis le diaporama reprend."""
    layout = (request.get_json(silent=True) or {}).get("layout")
    if not layout_engine.is_valid_choice(layout) or layout == layout_engine.AUTO:
        return jsonify({"success": False, "message": _("Disposition inconnue.")}), 400
    if not is_slideshow_running():
        return jsonify({"success": False, "message": _("Le diaporama n'est pas en cours.")}), 409
    FORCE_LAYOUT_FILE.write_text(json.dumps({"layout": layout, "requested": time.time()}))
    _send_slideshow_signal("next")  # passer tout de suite à la diapositive suivante
    return jsonify({"success": True, "message": _("Préparation de la disposition... elle s'affiche dans quelques secondes.")})


def _local_ip():
    """Adresse IP du cadre sur le réseau local."""
    import sys
    if sys.platform.startswith("linux"):
        try:
            return subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout.split()[0]
        except (OSError, subprocess.SubprocessError, IndexError):
            pass
    import socket
    try:  # ordinateur : l'adresse de la carte réseau qui mène à Internet (aucune donnée envoyée)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            return sock.getsockname()[0]
    except OSError:
        return request.host.split(":")[0] or "127.0.0.1"


@app.route('/api/guest_qr.png', methods=['GET'])
@login_required
def guest_qr_png():
    """QR code de la page invités (sur le Wi-Fi ; ?remote=1 : lien secret utilisable de partout), à afficher ou imprimer."""
    from utils.platform_info import guest_base_url
    url = f"{guest_base_url(_local_ip())}/upload"
    if request.args.get("remote") and is_admin():
        from utils import remote_guests
        config, status = load_config(), remote_guests.tailscale_status()
        if not (config.get("remote_guests_enabled") and config.get("guest_link_token") and status["dns_name"]):
            return "", 404
        url = f"https://{status['dns_name']}/upload?k={config['guest_link_token']}"
    qr = qrcode.QRCode(border=2, box_size=12)
    qr.add_data(url)
    qr.make(fit=True)
    buffer = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buffer, "PNG")
    buffer.seek(0)
    response = send_file(buffer, mimetype="image/png")
    response.headers["X-Guest-Url"] = url
    return response


# --- Son : musique de fond du diaporama, enceinte Spotify Connect / récepteur AirPlay ---

MUSIC_DIR = BASE_DIR / "static" / "music"


def _service_active(name):
    """Vrai si le service (utilisateur ou système) est actif."""
    for command in (["systemctl", "--user", "is-active", name], ["systemctl", "is-active", name]):
        try:
            if subprocess.run(command, capture_output=True, text=True, timeout=5).stdout.strip() == "active":
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False


@app.route('/api/sound', methods=['GET'])
@login_required
def sound_settings_api():
    config = load_config()
    files = sorted(f.name for f in MUSIC_DIR.iterdir() if f.suffix.lower() in (".mp3", ".wav")) if MUSIC_DIR.exists() else []
    return jsonify({"success": True, "background_music": config.get("background_music", ""), "music_volume": config.get("music_volume", 80),
                    "now_playing_display": config.get("now_playing_display", "change"),
                    "now_playing_position": config.get("now_playing_position", "bottom_left"),
                    "jukebox_mode": config.get("jukebox_mode", "off"),
                    "files": files, "receivers": {"spotify": _service_active("pimmich-spotify"), "airplay": _service_active("pimmich-airplay"),
                                  "bluetooth": _service_active("pimmich-bluetooth")}})


@app.route('/api/sound', methods=['POST'])
@login_required
def save_sound_settings_api():
    data = request.get_json(silent=True) or {}
    config = dict(load_config())
    music = data.get("background_music", config.get("background_music", "")) or ""
    if music and not (MUSIC_DIR / Path(music).name).is_file():
        return jsonify({"success": False, "message": _("Musique introuvable.")}), 400
    try:
        volume = max(0, min(100, int(data.get("music_volume", config.get("music_volume", 80)))))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": _("Volume invalide.")}), 400
    display = data.get("now_playing_display", config.get("now_playing_display", "change"))
    position = data.get("now_playing_position", config.get("now_playing_position", "bottom_left"))
    if display not in NOW_PLAYING_MODES or position not in CORNERS:
        return jsonify({"success": False, "message": _("Réglage invalide.")}), 400
    music_changed = (Path(music).name if music else "", volume) != (config.get("background_music", ""), config.get("music_volume", 80))
    config["background_music"], config["music_volume"] = Path(music).name if music else "", volume
    config["now_playing_display"], config["now_playing_position"] = display, position
    if data.get("jukebox_mode") in ("off", "jukebox", "karaoke"):
        config["jukebox_mode"] = data["jukebox_mode"]
    save_config(config)
    if music_changed:  # l'affichage du lecteur est relu en direct par le diaporama
        restart_slideshow_process()
    return jsonify({"success": True, "message": _("Réglages du son enregistrés.")})


NOW_PLAYING_MODES = ("off", "change", "always")
CORNERS = ("bottom_left", "bottom_right", "top_left", "top_right")
SOURCE_LABELS = {"spotify": "Spotify", "airplay": "AirPlay", "bluetooth": "Bluetooth", "radio": "Radio", "pimmich": N_("Musique du diaporama")}


@app.route('/api/now_playing', methods=['GET'])
@login_required
def now_playing_api():
    """Morceau en cours (Spotify, AirPlay ou musique du diaporama), pour l'accueil et l'onglet Son."""
    info = now_playing.current(exclude=() if is_slideshow_running() else ("pimmich",))
    if not info:
        return jsonify({"success": True, "playing": None})
    cover = info.get("cover")
    has_cover = bool(cover) and Path(cover).parent == now_playing.COVER_DIR and Path(cover).is_file()
    return jsonify({"success": True, "playing": {
        "title": info.get("title", ""), "artist": info.get("artist", ""), "album": info.get("album", ""),
        "source": info["source"], "source_label": _tr(SOURCE_LABELS.get(info["source"], info["source"])),
        "cover": url_for("now_playing_cover", v=Path(cover).name) if has_cover else None}})


@app.route('/api/now_playing/cover', methods=['GET'])
@login_required
def now_playing_cover():
    info = now_playing.latest(exclude=() if is_slideshow_running() else ("pimmich",))  # aussi en pause (télécommande)
    cover = Path(info["cover"]) if info and info.get("cover") else None
    if not cover or cover.parent != now_playing.COVER_DIR or not cover.is_file():  # uniquement le dossier des pochettes
        return "", 404
    return send_file(cover, mimetype="image/jpeg", max_age=3600)


# --- Présence : téléphones de la famille sur le Wi-Fi ---

@app.route('/api/presence', methods=['GET'])
@login_required
def presence_api():
    """Téléphones suivis (présents ou non) et appareils vus en ce moment sur le réseau."""
    from utils import presence
    config = load_config()
    devices = config.get("presence_devices") or []
    known = {d.get("mac", "").lower() for d in devices}
    detected = [dict(n, name=presence.hostname(n["ip"])) for n in presence.neighbors() if n["mac"] not in known]
    return jsonify({"success": True, "enabled": bool(config.get("presence_enabled")), "devices": presence.status(devices),
                    "detected": detected[:40]})


@app.route('/api/presence', methods=['POST'])
@login_required
def presence_save_api():
    from utils import presence
    data = request.get_json(silent=True) or {}
    devices = []
    for d in data.get("devices") or []:
        mac = str(d.get("mac", "")).lower().strip()
        if not presence.MAC.match(mac):
            return jsonify({"success": False, "message": _("Adresse d'appareil invalide.")}), 400
        devices.append({"mac": mac, "name": str(d.get("name", "")).strip()[:40], "playlist": str(d.get("playlist") or "")[:40] or None})
    config = dict(load_config())
    config["presence_enabled"] = bool(data.get("enabled"))
    config["presence_devices"] = devices
    save_config(config)
    return jsonify({"success": True, "message": _("Réglages de présence enregistrés.")})


# --- Notifications sur le téléphone (ntfy) ---

@app.route('/api/notify', methods=['GET'])
@admin_required
def notify_settings_api():
    from utils import notify
    config = load_config()
    events = config.get("notify_events") or {}
    url = notify.topic_url(config)
    return jsonify({"success": True, "enabled": bool(config.get("notify_enabled")), "url": url,
                    "app_url": url.replace("https://", "ntfy://", 1) if url else None,
                    "server": config.get("notify_server") or notify.DEFAULT_SERVER,
                    "events": [{"key": k, "label": _tr(v["label"]), "on": bool(events.get(k, v["default"]))} for k, v in notify.EVENTS.items()]})


@app.route('/api/notify', methods=['POST'])
@admin_required
def notify_save_api():
    from utils import notify
    data = request.get_json(silent=True) or {}
    config = dict(load_config())
    server = (data.get("server") or config.get("notify_server") or notify.DEFAULT_SERVER).strip().rstrip("/")
    if not server.startswith(("https://", "http://")):
        return jsonify({"success": False, "message": _("Adresse du serveur ntfy invalide.")}), 400
    config["notify_server"] = server
    config["notify_enabled"] = bool(data.get("enabled", config.get("notify_enabled")))
    if config["notify_enabled"] and not config.get("notify_topic"):
        config["notify_topic"] = notify.new_topic()
    events = dict(config.get("notify_events") or {})
    for key, on in (data.get("events") or {}).items():
        if key in notify.EVENTS:
            events[key] = bool(on)
    config["notify_events"] = events
    save_config(config)
    return jsonify({"success": True, "message": _("Notifications enregistrées.")})


@app.route('/api/notify/test', methods=['POST'])
@admin_required
def notify_test_api():
    from utils import notify
    config = load_config()
    if not notify.send(config, "health", _("Pimmich"), _("Ceci est une notification de test du cadre photo."), force=True):
        return jsonify({"success": False, "message": _("Activez d'abord les notifications.")}), 409
    return jsonify({"success": True, "message": _("Notification de test envoyée.")})


@app.route('/api/notify/new_topic', methods=['POST'])
@admin_required
def notify_new_topic_api():
    from utils import notify
    config = dict(load_config())
    config["notify_topic"] = notify.new_topic()
    save_config(config)
    return jsonify({"success": True, "message": _("Nouveau canal créé : abonnez de nouveau vos téléphones.")})


@app.route('/api/notify/qr.png', methods=['GET'])
@admin_required
def notify_qr_png():
    from utils import notify
    url = notify.topic_url(load_config())
    if not url:
        return "", 404
    qr = qrcode.QRCode(border=2, box_size=10)
    qr.add_data(url)
    qr.make(fit=True)
    buffer = io.BytesIO()
    qr.make_image(fill_color="black", back_color="white").save(buffer, "PNG")
    buffer.seek(0)
    return send_file(buffer, mimetype="image/png")


# --- Agenda familial et comptes à rebours ---

@app.route('/api/calendar', methods=['GET'])
@login_required
def calendar_api():
    from utils import family_calendar
    config = load_config()
    events = family_calendar.upcoming(config) if request.args.get("preview") else []
    return jsonify({"success": True, "url": config.get("calendar_ics_url", ""), "slide": bool(config.get("agenda_slide", True)),
                    "countdowns": config.get("countdowns") or [],
                    "preview": [{"title": e["title"], "when": e["when"].isoformat(), "all_day": e["all_day"]} for e in events[:8]]})


@app.route('/api/calendar', methods=['POST'])
@login_required
def calendar_save_api():
    data = request.get_json(silent=True) or {}
    config = dict(load_config())
    if "url" in data:
        url = (data.get("url") or "").strip()
        if url and not url.startswith(("https://", "http://", "webcal://")):
            return jsonify({"success": False, "message": _("Adresse d'agenda invalide (elle commence par https:// ou webcal://).")}), 400
        config["calendar_ics_url"] = url[:1000]
    if "slide" in data:
        config["agenda_slide"] = bool(data["slide"])
    if "countdowns" in data:
        clean = []
        for c in data.get("countdowns") or []:
            try:
                when = datetime.strptime(str(c.get("date", "")), "%Y-%m-%d").date().isoformat()
            except ValueError:
                return jsonify({"success": False, "message": _("Date invalide.")}), 400
            title = str(c.get("title", "")).strip()[:80]
            if title:
                clean.append({"title": title, "date": when, "yearly": bool(c.get("yearly"))})
        config["countdowns"] = clean[:20]
    save_config(config)
    return jsonify({"success": True, "message": _("Agenda enregistré.")})
