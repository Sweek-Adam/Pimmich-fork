"""
Jeu « Où et quand ? » : page /jeu pour les téléphones (Wi-Fi de la maison), comme la page des invités.
Le cadre affiche la partie (local_slideshow.run_game) ; ici, on crée la partie, on s'inscrit et on répond.
"""
from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from web.core import _
from utils import family_game, rate_limit

COOKIE = "pimmich_player"


def _labels():
    from utils import members, user_manager
    names = [u["username"] for u in user_manager.list_users()]
    return {source: members.label(source, names) for source in members.sources()}


def _disabled():
    if not load_config().get("family_game_enabled", True):
        return jsonify({"success": False, "message": _("Le jeu est désactivé sur ce cadre.")}), 403
    return None


@app.route('/jeu')
def game_page():
    return render_template('game.html.jinja', enabled=load_config().get("family_game_enabled", True))


@app.route('/jeu/state')
def game_state_api():
    translate = _  # appel indirect : textes déjà marqués dans utils/family_game.py
    view = family_game.public_view(family_game.current(), request.cookies.get(COOKIE), translate=translate)
    view["max_year"] = datetime.now().year
    return jsonify({"success": True, **view})


@app.route('/jeu/new', methods=['POST'])
def game_new_api():
    disabled = _disabled()
    if disabled:
        return disabled
    if not rate_limit.allow(("game", request.remote_addr), 6, 3600):
        return jsonify({"success": False, "message": _("Trop de parties lancées : réessayez dans un moment.")}), 429
    if family_game.running():
        return jsonify({"success": False, "message": _("Une partie est déjà en cours.")}), 409
    from utils import people, photo_index
    data = request.get_json(silent=True) or {}
    config = load_config()
    try:
        rounds = max(1, min(15, int(data.get("rounds", config.get("game_rounds", 6)))))
    except (TypeError, ValueError):
        rounds = 6
    mode = data.get("mode") if data.get("mode") in family_game.MODES else "classique"
    try:
        who = people.by_photo() if mode in ("qui", "melange") else {}
    except Exception:
        who = {}
    state = family_game.new_game(photo_index.load(), _labels(), rounds, mode=mode, people=who, timing=family_game.timing_from(config))
    if not state:
        if mode == "blind":
            return jsonify({"success": False, "message": _("Il faut au moins 4 musiques sur le cadre (page Son) pour le blind test.")}), 400
        return jsonify({"success": False, "message": _("Pas assez de photos pour ce jeu (dates, lieux ou personnes manquants).")}), 400
    return jsonify({"success": True, "message": _("Partie créée : entrez votre prénom pour jouer.")})


@app.route('/jeu/join', methods=['POST'])
def game_join_api():
    disabled = _disabled()
    if disabled:
        return disabled
    data = request.get_json(silent=True) or {}
    player = family_game.join(data.get("name"), request.cookies.get(COOKIE))
    if not player:
        return jsonify({"success": False, "message": _("Impossible de rejoindre la partie (prénom manquant ou partie complète).")}), 400
    response = jsonify({"success": True})
    response.set_cookie(COOKIE, player, max_age=6 * 3600, httponly=True, samesite="Lax")
    return response


def _cannot_start():
    needed = family_game.min_players(family_game.current())
    message = _("Il faut au moins %(count)s joueurs pour ce jeu.", count=needed) if needed > 1 else _("La partie ne peut pas commencer (aucun joueur ?).")
    return jsonify({"success": False, "message": message}), 400


@app.route('/jeu/start', methods=['POST'])
def game_start_api():
    if not family_game.start():
        return _cannot_start()
    return jsonify({"success": True})


@app.route('/jeu/answer', methods=['POST'])
def game_answer_api():
    data = request.get_json(silent=True) or {}
    if not family_game.answer(request.cookies.get(COOKIE), data.get("value")):
        return jsonify({"success": False, "message": _("Réponse non prise en compte (trop tard ou déjà répondu).")}), 400
    return jsonify({"success": True})


@app.route('/jeu/act', methods=['POST'])
def game_act_api():
    """Jeux sans photos : réponse, vote, lettre, dessin... (selon l'étape en cours)."""
    if (request.content_length or 0) > 300_000:
        return jsonify({"success": False}), 413
    translate = _
    result = family_game.act(request.cookies.get(COOKIE), (request.get_json(silent=True) or {}).get("value"))
    message = translate(result["message"]) if result.get("message") else ""
    if not result.get("ok"):
        return jsonify({"success": False, "message": message or _("Réponse non prise en compte (trop tard ou déjà répondu).")}), 400
    return jsonify({"success": True, "message": message})


@app.route('/jeu/drawing')
def game_drawing_api():
    """Un dessin de la partie en cours (traits), pour les téléphones."""
    from utils import free_games
    state = family_game.current()
    number, seat = request.args.get("q", -1, type=int), request.args.get("s", -1, type=int)
    if not state or number < 0 or seat < 0:
        return jsonify({"success": False}), 404
    return jsonify({"success": True, "strokes": free_games.load_drawing(state, number, seat)})


@app.route('/jeu/photo', methods=['POST'])
def game_photo_api():
    """Défi photo : la photo prise par le joueur."""
    file = request.files.get("photo")
    data = file.read(15 * 1024 * 1024 + 1) if file else b""
    player = request.cookies.get(COOKIE)
    if not data or len(data) > 15 * 1024 * 1024 or not family_game.answer_photo(player, data):
        return jsonify({"success": False, "message": _("Photo non prise en compte (trop tard, déjà envoyée ou illisible).")}), 400
    if load_config().get("game_keep_challenge_photos", False):
        threading.Thread(target=_keep_challenge_photo, args=(player,), daemon=True, name="game-photo").start()
    return jsonify({"success": True})


def _keep_challenge_photo(player):
    """Photo du défi gardée : dans l'album de la fête (mode fête) ou dans la source « jeux », puis préparée."""
    from utils import party
    from utils import prepare_all_photos as prep
    state = family_game.current()
    kind, number, _left = family_game.phase(state)
    name = (state or {}).get("answers", {}).get(str(number), {}).get(player) if number is not None else None
    if not name:
        return
    config = load_config()
    source = party.state(config).get("source") if party.active(config) else "jeux"
    folder = BASE_DIR / "static" / "photos" / source
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(str(family_game.PHOTOS_DIR / name), str(folder / name))
    try:
        prep.prepare_media(source, name, int(config.get("display_width", 1920)), int(config.get("display_height", 1080)))
    except Exception as e:
        logger.warning(f"[Jeu] Photo du défi non préparée : {e}")
        return
    if source not in config.get("display_sources", []):
        save_config(dict(config, display_sources=list(config.get("display_sources", [])) + [source]))


@app.route('/jeu/vote', methods=['POST'])
def game_vote_api():
    data = request.get_json(silent=True) or {}
    if not family_game.vote(request.cookies.get(COOKIE), data.get("choice")):
        return jsonify({"success": False, "message": _("Vote non pris en compte (trop tard, déjà voté, ou c'est votre proposition).")}), 400
    return jsonify({"success": True})


@app.route('/jeu/bingo', methods=['POST'])
def game_bingo_api():
    data = request.get_json(silent=True) or {}
    result = family_game.check_bingo(request.cookies.get(COOKIE), data.get("cell"))
    if result is None:
        return jsonify({"success": False, "message": _("Pas de bingo en cours.")}), 400
    return jsonify({"success": True, **result})


@app.route('/jeu/modes')
def game_modes_api():
    from utils import free_games
    translate = _
    return jsonify({"success": True, "modes": [{"key": k, "label": translate(v), "photos": k not in free_games.MODES} for k, v in family_game.MODES.items()]})


@app.route('/api/game/status')
@login_required
def game_status_api():
    translate = _
    return jsonify({"success": True, **family_game.admin_view(family_game.current(), translate=translate)})


@app.route('/api/game/start', methods=['POST'])
@login_required
def game_admin_start_api():
    if not family_game.start():
        return _cannot_start()
    return jsonify({"success": True, "message": _("C'est parti !")})


@app.route('/api/game/skip', methods=['POST'])
@login_required
def game_skip_api():
    if not family_game.skip():
        return jsonify({"success": False, "message": _("Rien à passer.")}), 400
    return jsonify({"success": True, "message": _("Étape suivante.")})


@app.route('/api/game/stop', methods=['POST'])
@login_required
def game_stop_api():
    family_game.stop()
    return jsonify({"success": True, "message": _("Partie arrêtée : le diaporama reprend.")})
