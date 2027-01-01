"""À faire à plusieurs depuis le téléphone (page des invités, réseau de la maison) : duel de photos."""
from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from web.core import _
from utils import duel, rate_limit, surprises, trusted_guests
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
