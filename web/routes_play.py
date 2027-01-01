"""À faire à plusieurs depuis le téléphone (page des invités, réseau de la maison) : duel de photos."""
from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from web.core import _
from utils import board, duel, evening, rate_limit, surprises, trusted_guests
from web.routes_guests import _guest_key


def _device():
    """Ce téléphone : son identifiant (cookie), sinon son adresse."""
    device = request.cookies.get(trusted_guests.COOKIE, "")
    return device if trusted_guests.valid(device) else f"ip:{_guest_key()[0]}"


def _too_many(what, count):
    if rate_limit.allow((what, _device()), count, 3600):
        return None
    return jsonify({"success": False, "message": _("Doucement ! Réessayez dans un moment.")}), 429


def _duel_state():
    config = load_config()
    state = duel.current()
    can_start = surprises.enabled(config, "duel") and is_slideshow_running()
    if not state or not all((BASE_DIR / "static" / p).is_file() for p in state["photos"]):
        return {"success": True, "duel": None, "can_start": can_start}
    mine = state["votes"].get(_device())
    return {"success": True, "can_start": can_start, "duel": {
        "id": state["id"], "photos": [url_for("static", filename=p) for p in state["photos"]], "mine": mine,
        "votes": duel.counts(state) if mine is not None else None}}  # résultats seulement après avoir voté


@app.route('/upload/duel', methods=['GET'])
def guest_duel():
    return jsonify(_duel_state())


@app.route('/upload/duel', methods=['POST'])
def guest_duel_vote():
    refused = _too_many("duel", 120)
    if refused:
        return refused
    data = request.get_json(silent=True) or {}
    side = data.get("side")
    if side not in (0, 1) or isinstance(side, bool):
        return jsonify({"success": False, "message": _("Choisissez une des deux photos.")}), 400
    if not duel.vote(str(data.get("id") or ""), side, _device()):
        return jsonify({"success": False, "message": _("Ce duel est terminé : voici le suivant."), **_without_success(_duel_state())}), 409
    return jsonify(_duel_state())


def _without_success(state):
    return {k: v for k, v in state.items() if k != "success"}


@app.route('/upload/duel/start', methods=['POST'])
def guest_duel_start():
    refused = _too_many("duel lancé", 12)
    if refused:
        return refused
    if not surprises.enabled(load_config(), "duel"):
        return jsonify({"success": False, "message": _("Les duels sont désactivés sur ce cadre.")}), 403
    if not is_slideshow_running():
        return jsonify({"success": False, "message": _("Le cadre est éteint pour le moment.")}), 409
    surprises.ask("duel")
    return jsonify({"success": True, "message": _("Le duel arrive sur le cadre, d'ici une minute.")})


# --- Question du soir et défi photo de la semaine ---

@app.route('/upload/question', methods=['GET'])
def guest_question():
    config = load_config()
    if not surprises.enabled(config, "question"):
        return jsonify({"success": True, "question": None})
    given = evening.answers()
    mine = next((a for a in given if a["device"] == _device()), None)
    return jsonify({"success": True, "question": _(evening.question()), "mine": mine["text"] if mine else "",
                    "answers": [{"name": a["name"], "text": a["text"]} for a in given] if mine else None, "count": len(given)})


@app.route('/upload/question', methods=['POST'])
def guest_question_answer():
    refused = _too_many("question", 20)
    if refused:
        return refused
    if not surprises.enabled(load_config(), "question"):
        return jsonify({"success": False, "message": _("La question du soir est désactivée sur ce cadre.")}), 403
    data = request.get_json(silent=True) or {}
    try:
        evening.answer(_device(), str(data.get("text") or ""), str(data.get("name") or ""))
    except ValueError:
        return jsonify({"success": False, "message": _("Écrivez d'abord une réponse.")}), 400
    return jsonify({"success": True, "message": _("Merci ! Votre réponse s'affichera ce soir sur le cadre.")})


@app.route('/upload/challenge', methods=['GET'])
def guest_challenge():
    on = surprises.enabled(load_config(), "challenge")
    return jsonify({"success": True, "challenge": _(evening.challenge()) if on else None, "count": len(evening.entries()) if on else 0})


@app.route('/upload/challenge', methods=['POST'])
def guest_challenge_photo():
    """Photo pour le défi : reçue comme toute photo d'invité (à valider, sauf appareil de confiance)."""
    from utils import prepare_all_photos as prep
    from web.routes_guests import guest_photos_received, pending_name
    refused = _too_many("défi", 10)
    if refused:
        return refused
    if not surprises.enabled(load_config(), "challenge"):
        return jsonify({"success": False, "message": _("Le défi photo est désactivé sur ce cadre.")}), 403
    file = request.files.get("photo")
    name = (request.form.get("name") or "").strip()[:60]
    filename = secure_filename(file.filename or "") if file else ""
    if not filename or not prep.is_media(filename) or prep.is_video(filename):
        return jsonify({"success": False, "message": _("Choisissez une photo.")}), 400
    PENDING_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    path = PENDING_UPLOADS_DIR / pending_name(filename)
    file.save(path)
    trusted_guests.remember(path.name, request.cookies.get(trusted_guests.COOKIE, ""), name)
    evening.enter(path.name, name)
    return jsonify({"success": True, "message": guest_photos_received([path], request.cookies.get(trusted_guests.COOKIE, ""), name)})


# --- Dessin à plusieurs ---

@app.route('/upload/board', methods=['GET'])
def guest_board():
    """Traits arrivés depuis le numéro `from` (celui que le téléphone connaît déjà)."""
    current, strokes = board.read()
    start = request.args.get("from", 0, type=int) if request.args.get("id") == current else 0
    live = board.active()
    can_start = surprises.enabled(load_config(), "board") and is_slideshow_running()
    return jsonify({"success": True, "id": current if live or strokes else None, "live": live, "can_start": can_start,
                    "from": start, "strokes": strokes[max(0, start):] if current else []})


@app.route('/upload/board', methods=['POST'])
def guest_board_draw():
    refused = _too_many("tableau", 12000)
    if refused:
        return refused
    data = request.get_json(silent=True) or {}
    strokes = data.get("strokes")
    try:
        if not isinstance(strokes, list) or not 0 < len(strokes) <= 60:
            raise ValueError
        done = board.active() and board.add(str(data.get("id") or ""), strokes)
    except (ValueError, TypeError, KeyError):
        return jsonify({"success": False, "message": _("Dessin refusé.")}), 400
    return (jsonify({"success": True}) if done else (jsonify({"success": False, "message": _("Ce tableau est fermé : ouvrez-en un nouveau.")}), 409))


@app.route('/upload/board/start', methods=['POST'])
def guest_board_start():
    refused = _too_many("tableau ouvert", 12)
    if refused:
        return refused
    if not surprises.enabled(load_config(), "board"):
        return jsonify({"success": False, "message": _("Le dessin à plusieurs est désactivé sur ce cadre.")}), 403
    if not is_slideshow_running():
        return jsonify({"success": False, "message": _("Le cadre est éteint pour le moment.")}), 409
    if not board.active():
        board.start()
        surprises.ask("board")
    return jsonify({"success": True, "message": _("Le tableau arrive sur le cadre : vous pouvez déjà dessiner.")})


@app.route('/upload/board/keep', methods=['POST'])
def guest_board_keep():
    """Garde le dessin commun : publié comme un dessin d'invité."""
    from utils import messages_manager
    refused = _too_many("tableau gardé", 6)
    if refused:
        return refused
    config = load_config()
    if not config.get("guest_messages_enabled", True):
        return jsonify({"success": False, "message": _("Les messages des invités sont désactivés.")}), 403
    strokes = board.read()[1]
    if not strokes:
        return jsonify({"success": False, "message": _("Le tableau est vide.")}), 400
    size = int(config.get("display_width", 1920)), int(config.get("display_height", 1080))
    try:
        message = messages_manager.create_drawing(board.picture(strokes, *size), _("Dessiné ensemble"), _("Invité"), *size)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    if messages_manager.SOURCE_NAME not in config.get("display_sources", []):
        save_config(dict(config, display_sources=config.get("display_sources", []) + [messages_manager.SOURCE_NAME]))
    from web.routes_history import log
    log("drawing", _("Dessin d'invité"), {"type": "delete_message", "data": message["id"]}, who=_("Invité"))
    return jsonify({"success": True, "message": _("Le dessin est gardé : il repassera sur le cadre (jusqu'au %(date)s).", date=message["expires"])})
