"""Envoi des photos du téléphone, fichier par fichier et par morceaux (voir utils/chunked_uploads.py)."""
import threading

from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from web.core import _
from utils import chunked_uploads, import_progress, members
from utils.prepare_all_photos import is_media

FOLDER = BASE_DIR / "cache" / "uploads"
PREPARE_AFTER = 180  # page fermée avant la fin : les fichiers reçus sont préparés après ce délai sans nouvel envoi
_guard = threading.Lock()
_running, _again, _timers, _waiting = set(), set(), {}, {}


def _paths():
    source = members.source_for(session.get("username"))
    return source, FOLDER / source, BASE_DIR / "static" / "photos" / source


def _prepare(source):
    """Prépare les photos reçues : une seule préparation à la fois par compte, relancée s'il en est arrivé entre-temps."""
    while True:
        try:
            config = load_config()
            if source not in config.get("display_sources", []):  # premier envoi de ce compte : sa source est affichée
                save_config(dict(config, display_sources=list(config.get("display_sources", [])) + [source]))
            for _event in import_progress.tracked(source, "prepare", prepare_all_photos_with_progress(
                    config.get("display_width", 1920), config.get("display_height", 1080), source_type=source)):
                pass
            if is_slideshow_running():
                restart_slideshow_for_update()
        except Exception as e:
            logger.warning(f"[Envois] Préparation de {source} : {e}")
        with _guard:
            if source not in _again:
                _running.discard(source)
                return
            _again.discard(source)


def start_prepare(source):
    with _guard:
        timer = _timers.pop(source, None)
        if timer:
            timer.cancel()
        _waiting.pop(source, None)
        if source in _running:
            _again.add(source)
            return
        _running.add(source)
    threading.Thread(target=_prepare, args=(source,), daemon=True).start()


def _postpone(source, new=False):
    """Repousse la préparation automatique tant que des morceaux arrivent."""
    with _guard:
        if new:
            _waiting[source] = _waiting.get(source, 0) + 1
        if not _waiting.get(source):
            return
        if source in _timers:
            _timers[source].cancel()
        timer = _timers[source] = threading.Timer(PREPARE_AFTER, start_prepare, args=(source,))
        timer.daemon = True
        timer.start()


@app.route('/api/uploads/<upload_id>', methods=['GET'])
@login_required
def upload_state_api(upload_id):
    if not chunked_uploads.valid_id(upload_id):
        return jsonify({"success": False, "message": _("Envoi introuvable.")}), 404
    _source, folder, target = _paths()
    return jsonify({"success": True, **chunked_uploads.state(folder, upload_id, target)})


@app.route('/api/uploads/<upload_id>', methods=['POST'])
@login_required
def upload_chunk_api(upload_id):
    size, offset = request.args.get("size", 0, type=int), request.args.get("offset", -1, type=int)
    filename = secure_filename(request.args.get("name", ""))
    if not chunked_uploads.valid_id(upload_id) or size <= 0 or offset < 0 or (request.content_length or 0) > chunked_uploads.CHUNK_MAX:
        return jsonify({"success": False, "message": _("Envoi incorrect.")}), 400
    if not is_media(filename):
        extension = Path(request.args.get("name", "")).suffix
        # Nom sans lettre latine (« 写真.jpg ») : secure_filename n'en garde que l'extension
        filename = f"photo_{upload_id[:8]}{extension.lower()}"
        if not is_media(filename):
            return jsonify({"success": False, "message": _("Ce type de fichier n'est pas pris en charge par le cadre.")}), 415
    source, folder, target = _paths()
    try:
        result = chunked_uploads.add_chunk(folder, upload_id, target, filename, size, offset, request.get_data())
    except chunked_uploads.UploadError as e:
        if e.code == "space":
            return jsonify({"success": False, "message": _("Plus assez de place sur le cadre.")}), 507
        if e.code == "offset":
            return jsonify({"success": False, "received": e.received, "message": _("Envoi à reprendre.")}), 409
        return jsonify({"success": False, "message": _("Envoi incorrect.")}), 400
    _postpone(source, new=result["new"])
    return jsonify({"success": True, **result})


@app.route('/api/uploads/finish', methods=['POST'])
@login_required
def upload_finish_api():
    """Fin de la file d'envoi : les photos reçues sont préparées en une fois."""
    source, _folder, target = _paths()
    count = (request.get_json(silent=True) or {}).get("count")
    if not target.is_dir():
        return jsonify({"success": False, "message": _("Aucun fichier reçu.")}), 400
    if isinstance(count, int) and count > 0:
        from web.routes_history import log
        log("upload", _("%(count)s photo(s) envoyée(s)", count=count))
    chunked_uploads.clean(FOLDER)
    start_prepare(source)
    return jsonify({"success": True})
