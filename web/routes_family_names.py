"""Prénoms (voir utils/family.py) : groupes de visages à nommer, personnes, corrections. Tout reste sur le cadre."""
import io

from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from web.core import _
from utils import family

FACE = re.compile(r"^[0-9a-f]{14}$")
SHOWN = 12  # visages montrés par groupe


def _faces(data):
    faces = (data or {}).get("faces")
    return faces if isinstance(faces, list) and 0 < len(faces) <= 2000 and all(isinstance(f, str) and FACE.match(f) for f in faces) else None


def _refused(message, status=400):
    return jsonify({"success": False, "message": message}), status


@app.route('/api/family_names', methods=['GET'])
@login_required
def family_names_api():
    state = {"success": True, "installed": family.installed(), "install": dict(family.INSTALL), "index": family.progress(),
             "people": [], "groups": []}
    if state["installed"]:
        state["people"] = [{"id": p["id"], "name": p["name"], "birth": p.get("birth"), "parents": p.get("parents") or [], "partner": p.get("partner"), "count": len(p["faces"]),
                            "manual": p["manual"], "face": p["faces"][0] if p["faces"] else None} for p in family.people()]
        state["groups"] = family.groups()
    return jsonify(state)


@app.route('/api/family_names/install', methods=['POST'])
@admin_required
def family_names_install_api():
    from utils import faces
    if family.INSTALL["running"]:
        return _refused(_("Installation déjà en cours."), 409)
    if not faces.available():
        return _refused(_("La détection des visages n'est pas disponible sur ce cadre (OpenCV manque)."), 409)
    family.INSTALL.update(running=True, error=None)

    def work():
        try:
            if not family.installed():
                family.install()
            family.start_index()
        except Exception as e:
            logger.warning(f"[Prénoms] Installation : {e}")
        finally:
            family.INSTALL["running"] = False
    threading.Thread(target=work, daemon=True, name="family-install").start()
    return jsonify({"success": True, "message": _("Téléchargement (37 Mo), puis lecture des visages : comptez environ 25 minutes pour 400 photos sur un Raspberry Pi 3.")})


@app.route('/api/family_names/index', methods=['POST'])
@login_required
def family_names_index_api():
    if not family.start_index():
        return _refused(_("La lecture des visages est déjà en cours."), 409)
    return jsonify({"success": True, "message": _("Lecture des nouvelles photos…")})


@app.route('/api/family_names/face/<face>', methods=['GET'])
@login_required
def family_names_face_api(face):
    image = family.face_image(face) if FACE.match(face) else None
    if image is None:
        abort(404)
    data = io.BytesIO()
    image.save(data, "JPEG", quality=85)
    response = Response(data.getvalue(), mimetype="image/jpeg")
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


@app.route('/api/family_names/name', methods=['POST'])
@login_required
def family_names_name_api():
    data = request.get_json(silent=True) or {}
    faces = _faces(data)
    try:
        if not faces or not isinstance(data.get("name"), str):
            raise ValueError
        person = family.name_faces(faces, data["name"])
    except ValueError:
        return _refused(_("Donnez un prénom."))
    return jsonify({"success": True, "person": person, "message": _("C'est noté.")})


@app.route('/api/family_names/ignore', methods=['POST'])
@login_required
def family_names_ignore_api():
    faces = _faces(request.get_json(silent=True))
    if not faces:
        return _refused(_("Aucun visage choisi."))
    family.ignore_faces(faces)
    return jsonify({"success": True, "message": _("Ces visages ne seront plus proposés.")})


@app.route('/api/family_names/people/<person>', methods=['GET'])
@login_required
def family_names_person_api(person):
    found = next((p for p in family.people() if p["id"] == person), None)
    if found is None:
        abort(404)
    named = family.recognized()
    return jsonify({"success": True, "faces": [{"id": f, "manual": named[f][1]} for f in found["faces"]]})


@app.route('/api/family_names/people/<person>', methods=['POST'])
@login_required
def family_names_person_edit_api(person):
    data = request.get_json(silent=True) or {}
    try:
        if data.get("delete") is True:
            family.delete_person(person)
            return jsonify({"success": True, "message": _("Prénom supprimé. Ses visages seront de nouveau proposés.")})
        if "reject" in data:
            faces = _faces({"faces": data["reject"]})
            if not faces:
                raise ValueError
            family.reject(person, faces)
            return jsonify({"success": True, "message": _("Corrigé.")})
        if "parents" in data:
            parents, partner = data["parents"], data.get("partner") or None
            if not isinstance(parents, list) or not all(isinstance(p, str) for p in parents) or not isinstance(partner, (str, type(None))):
                raise ValueError
            family.set_links(person, parents, partner)
        name, birth = data.get("name"), data.get("birth")
        if not all(v is None or isinstance(v, str) for v in (name, birth)) or (name is birth is None and "parents" not in data):
            raise ValueError
        family.edit_person(person, name, birth)
    except KeyError:
        abort(404)
    except ValueError:
        return _refused(_("Valeur invalide."))
    return jsonify({"success": True, "message": _("Enregistré.")})


@app.route('/api/family_names/forget', methods=['POST'])
@admin_required
def family_names_forget_api():
    family.forget_everything()
    return jsonify({"success": True, "message": _("Tous les prénoms et les visages ont été effacés du cadre.")})
