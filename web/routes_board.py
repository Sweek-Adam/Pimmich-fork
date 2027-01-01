"""Tableau familial : mots d'enfants, capsules temporelles, menus de la semaine (utils/home_board.py)."""
from datetime import timedelta

from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from web.core import _
from utils import home_board


def _board_state():
    monday = home_board.monday()
    weeks = [monday, monday + timedelta(days=7)]
    return {"success": True, "words": home_board.load()["words"][::-1], "capsules": home_board.capsules(),
            "menus": [{"week": w.isoformat(), "days": home_board.menu(w)} for w in weeks]}


@app.route('/api/family_board', methods=['GET'])
@login_required
def family_board_api():
    return jsonify(_board_state())


@app.route('/api/family_board', methods=['POST'])
@login_required
def family_board_save_api():
    data = request.get_json(silent=True) or {}
    kind = data.get("kind")
    try:
        if not all(isinstance(data.get(k, ""), str) for k in ("text", "who", "date", "week", "delete")):
            raise ValueError
        if data.get("delete") and kind in ("words", "capsules"):
            if not home_board.delete(kind, data["delete"]):
                return jsonify({"success": False, "message": _("Déjà supprimé.")}), 404
            message = _("Supprimé.")
        elif kind == "words":
            home_board.add_word(data.get("text"), data.get("who"), data.get("date") or None)
            message = _("C'est noté.")
        elif kind == "capsules":
            home_board.add_capsule(data.get("text"), data.get("who"), data.get("date", ""))
            message = _("Capsule scellée : rendez-vous le jour venu.")
        elif kind == "menus":
            home_board.set_menu(data.get("week", ""), data.get("days"))
            message = _("Menu enregistré.")
        else:
            raise ValueError
    except ValueError:
        return jsonify({"success": False, "message": _("Il manque quelque chose, ou la date ne convient pas.")}), 400
    return jsonify({**_board_state(), "message": message})
