"""Playlists et musiques de fond."""
from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from utils import layout_engine
from web.core import _


# --- API pour la gestion des Playlists ---

def playlist_owner_required(view):
    """Un compte (non administrateur) ne modifie que ses propres playlists ; celles sans propriétaire restent communes."""
    from functools import wraps

    @wraps(view)
    def wrapper(playlist_id, *args, **kwargs):
        playlist = next((p for p in load_playlists() if p.get("id") == playlist_id), None)
        owner = (playlist or {}).get("owner")
        if owner and not is_admin() and owner != session.get("username"):
            return jsonify({"success": False, "message": _("Cette playlist appartient à %(owner)s.", owner=owner)}), 403
        return view(playlist_id, *args, **kwargs)
    return wrapper


@app.route('/api/playlists', methods=['GET'])
@login_or_internal_required
def get_playlists():
    """Retourne la liste de toutes les playlists."""
    playlists = load_playlists()
    return jsonify(playlists)


@app.route('/api/playlists', methods=['POST'])
@login_required
def create_playlist():
    """Crée une nouvelle playlist."""
    data = request.get_json()
    name = data.get('name')
    music_file = data.get('music_file') # Cette ligne doit être en dehors du bloc 'if'
    if not name or not name.strip():
        return jsonify({"success": False, "message": "Le nom de la playlist est requis."}), 400

    playlists = load_playlists()
    
    # Vérifier si une playlist avec le même nom existe déjà
    if any(p['name'].lower() == name.strip().lower() for p in playlists):
        return jsonify({"success": False, "message": "Une playlist avec ce nom existe déjà."}), 409

    photos, error = _valid_photo_list(data.get('photos', []))
    if error:
        return jsonify({"success": False, "message": error}), 400
    new_playlist = {
        "id": secrets.token_hex(8),
        "name": name.strip(),
        "photos": photos,
        "music_file": music_file,
        "owner": session.get("username"),  # un compte par membre : chacun ses playlists
    }
    playlists.append(new_playlist)
    save_playlists(playlists)
    from web.routes_history import log
    log("playlist", _("Playlist « %(name)s » créée", name=new_playlist["name"]), {"type": "delete_playlist", "data": new_playlist["id"]})
    return jsonify({"success": True, "playlist": new_playlist}), 201


@app.route('/api/playlists/<playlist_id>/update_music', methods=['POST'])
@login_required
@playlist_owner_required
def update_playlist_music(playlist_id):
    """Met à jour le fichier musical d'une playlist existante."""
    data = request.get_json()
    music_file = data.get('music_file')

    playlists = load_playlists()
    found = False
    for playlist in playlists:
        if playlist.get('id') == playlist_id:
            playlist['music_file'] = music_file
            found = True
            break
    
    if not found:
        return jsonify({"success": False, "message": "Playlist non trouvée."}), 404

    save_playlists(playlists)
    return jsonify({"success": True, "message": "Musique de la playlist mise à jour."})


@app.route('/api/playlists/<playlist_id>/layout', methods=['POST'])
@login_or_internal_required
@playlist_owner_required
def update_playlist_layout(playlist_id):
    """Disposition propre à une playlist (« auto » : comme le diaporama)."""
    layout = (request.get_json(silent=True) or {}).get('layout', layout_engine.AUTO)
    if not layout_engine.is_valid_choice(layout):
        return jsonify({"success": False, "message": _("Disposition inconnue.")}), 400
    playlists = load_playlists()
    for playlist in playlists:
        if playlist.get('id') == playlist_id:
            playlist['layout'] = layout
            save_playlists(playlists)
            return jsonify({"success": True, "message": _("Disposition de la playlist enregistrée.")})
    return jsonify({"success": False, "message": "Playlist non trouvée."}), 404


@app.route('/api/music_files', methods=['GET'])
@login_required
def get_music_files():
    """Returns a list of available music files in static/music/."""
    music_dir = BASE_DIR / "static" / "music"
    music_files = []
    if music_dir.exists():
        for f in music_dir.iterdir():
            if f.is_file() and f.suffix.lower() in ['.mp3', '.wav']:
                music_files.append(f.name)
    return jsonify({"success": True, "files": sorted(music_files)})


@app.route('/api/music_files/<filename>', methods=['DELETE'])
@login_required
def delete_music_file(filename):
    """Supprime un fichier musical de static/music/."""
    # Le nom de fichier est déjà sécurisé lors de l'upload et est passé tel quel depuis la liste des fichiers.
    # secure_filename() est donc inutile ici et peut causer des problèmes si le nom de fichier
    # n'est pas exactement le même après sécurisation (ex: espaces vs underscores).
    music_path = BASE_DIR / "static" / "music" / filename
    
    if music_path.exists() and music_path.is_file():
        try:
            music_path.unlink()
            logger.info(f"🎵 Musique supprimée : {filename}")
            return jsonify({"success": True, "message": f"Fichier '{filename}' supprimé avec succès."})
        except Exception as e:
            return jsonify({"success": False, "message": f"Erreur lors de la suppression : {str(e)}"}), 500
    else:
        logger.warning(f"❌ Tentative de suppression de fichier introuvable: {music_path}")
        return jsonify({"success": False, "message": "Fichier introuvable."}), 404


@app.route('/api/upload_music', methods=['POST'])
@login_required
def upload_music():
    """Télécharge un nouveau fichier musical vers static/music/."""
    if 'music_file' not in request.files:
        return jsonify({"success": False, "message": "Aucun fichier sélectionné."}), 400
    
    file = request.files['music_file']
    if file.filename == '':
        return jsonify({"success": False, "message": "Aucun fichier sélectionné."}), 400
    
    if file and file.filename.lower().endswith(('.mp3', '.wav')):
        filename = secure_filename(file.filename)
        music_dir = BASE_DIR / "static" / "music"
        music_dir.mkdir(parents=True, exist_ok=True)
        file.save(music_dir / filename)
        logger.info(f"🎵 Nouvelle musique importée : {filename}")
        return jsonify({"success": True, "message": f"Fichier '{filename}' téléchargé avec succès."})
    else:
        return jsonify({"success": False, "message": "Format de fichier non supporté. MP3 ou WAV uniquement."}), 400


@app.route('/api/playlists/<playlist_id>', methods=['DELETE'])
@login_or_internal_required
@playlist_owner_required
def delete_playlist(playlist_id):
    """Supprime une playlist."""
    playlists = load_playlists()
    removed = next((p for p in playlists if p.get('id') == playlist_id), None)
    if removed:
        from web.routes_history import log
        log("playlist", _("Playlist « %(name)s » supprimée", name=removed.get("name", "")), {"type": "restore_playlist", "data": removed})
    playlists = [p for p in playlists if p.get('id') != playlist_id]
    save_playlists(playlists)
    return jsonify({"success": True})


@app.route('/api/playlists/<playlist_id>/rename', methods=['POST'])
@login_or_internal_required
@playlist_owner_required
def rename_playlist(playlist_id):
    """Renomme une playlist."""
    data = request.get_json()
    new_name = data.get('name')
    if not new_name or not new_name.strip():
        return jsonify({"success": False, "message": "Le nouveau nom ne peut pas être vide."}), 400

    playlists = load_playlists()
    
    if any(p['name'].lower() == new_name.strip().lower() and p.get('id') != playlist_id for p in playlists):
        return jsonify({"success": False, "message": "Une autre playlist avec ce nom existe déjà."}), 409

    found = False
    for playlist in playlists:
        if playlist.get('id') == playlist_id:
            playlist['name'] = new_name.strip()
            found = True
            break
    
    save_playlists(playlists)
    return jsonify({"success": True, "message": "Playlist renommée."})


@app.route('/api/playlists/<playlist_id>/photos', methods=['POST'])
@login_or_internal_required
@playlist_owner_required
def add_photo_to_playlist(playlist_id):
    """Ajoute une photo à une playlist."""
    data = request.get_json()
    photo_path = data.get('photo_path')
    if not photo_path:
        return jsonify({"success": False, "message": "Chemin de la photo manquant."}), 400

    playlists = load_playlists()
    for playlist in playlists:
        if playlist.get('id') == playlist_id:
            if photo_path not in playlist['photos']:
                playlist['photos'].append(photo_path)
            save_playlists(playlists)
            return jsonify({"success": True})
    return jsonify({"success": False, "message": "Playlist non trouvée."}), 404


@app.route('/api/playlists/<playlist_id>/photos/<path:photo_path>', methods=['DELETE'])
@login_or_internal_required
@playlist_owner_required
def remove_photo_from_playlist(playlist_id, photo_path):
    """Retire une photo d'une playlist."""
    playlists = load_playlists()
    for playlist in playlists:
        if playlist.get('id') == playlist_id:
            if photo_path in playlist['photos']:
                playlist['photos'].remove(photo_path)
            save_playlists(playlists)
            return jsonify({"success": True})
    return jsonify({"success": False, "message": "Playlist non trouvée."}), 404


@app.route('/api/playlists/<playlist_id>/reorder', methods=['POST'])
@login_or_internal_required
@playlist_owner_required
def reorder_playlist(playlist_id):
    """
    Réorganise les photos d'une playlist spécifique.
    Reçoit une liste de chemins de photos dans le nouvel ordre.
    """
    data = request.get_json()
    if not data or 'photos' not in data:
        return jsonify({"success": False, "message": "Données manquantes."}), 400

    new_photo_order = data['photos']

    try:
        playlists = load_playlists() 
        
        playlist_found = False
        for playlist in playlists:
            if playlist.get('id') == playlist_id:
                # Mesure de sécurité : on vérifie que le nouvel ordre contient
                # exactement les mêmes photos que l'ordre original, sans ajout ni suppression.
                original_photos_set = set(playlist['photos'])
                new_photos_set = set(new_photo_order)

                if original_photos_set != new_photos_set:
                     return jsonify({"success": False, "message": "Incohérence dans la liste des photos."}), 400

                playlist['photos'] = new_photo_order
                playlist_found = True
                break
        
        if not playlist_found:
            return jsonify({"success": False, "message": "Playlist non trouvée."}), 404

        save_playlists(playlists) 

        return jsonify({"success": True, "message": "Ordre de la playlist sauvegardé."})

    except Exception as e:
        logger.info(f"Erreur lors de la réorganisation de la playlist : {e}")
        return jsonify({"success": False, "message": "Erreur interne du serveur."}), 500



# --- Composition visuelle des playlists (sélection multiple, filtres) ---

LIBRARY_SKIP = {"messages", "compositions", "citation", "voyages", "voyages_recits"}


def _valid_photo_list(photos):
    """Liste de chemins « source/fichier » existants (jamais hors du dossier des photos préparées)."""
    if not isinstance(photos, list):
        return None, _("Liste de photos invalide.")
    base = PREPARED_DIR.resolve()
    clean, seen = [], set()
    for path in photos[:5000]:
        if not isinstance(path, str) or path in seen:
            continue
        full = (base / path).resolve()
        if base not in full.parents or not full.is_file():
            return None, _("Photo introuvable : %(name)s", name=path[:80])
        clean.append(path)
        seen.add(path)
    return clean, None


@app.route('/api/library', methods=['GET'])
@login_required
def library_api():
    """Toutes les photos et vidéos préparées, avec leur date (index des photos), pour composer une playlist."""
    from utils import people, photo_index
    index, favorites, who = photo_index.load(), set(load_favorites()), people.by_photo()
    items = []
    base = PREPARED_DIR
    for source in sorted(base.iterdir()) if base.exists() else []:
        if not source.is_dir() or source.name in LIBRARY_SKIP or source.name.startswith("."):
            continue
        for f in sorted(source.iterdir()):
            if not f.is_file() or f.name.endswith(("_polaroid.jpg", "_thumbnail.jpg", "_postcard.jpg")):
                continue
            is_video = f.suffix.lower() in VIDEO_EXTENSIONS
            if not is_video and f.suffix.lower() not in (".jpg", ".jpeg", ".png", ".webp"):
                continue
            rel = f"{source.name}/{f.name}"
            thumb = f"{source.name}/{f.stem}_thumbnail.jpg" if is_video else rel
            items.append({"path": rel, "thumb": url_for("static", filename=f"prepared/{thumb}"), "source": source.name,
                          "date": (index.get(rel) or {}).get("date"), "video": is_video, "favorite": rel in favorites,
                          "people": who.get(rel, [])})
    dated = sorted((i for i in items if i["date"]), key=lambda i: i["date"], reverse=True)  # les plus récentes d'abord
    items = dated + [i for i in items if not i["date"]]  # les photos sans date à la fin
    return jsonify({"success": True, "items": items})


@app.route('/api/playlists/<playlist_id>/photos', methods=['PUT'])
@login_required
@playlist_owner_required
def set_playlist_photos(playlist_id):
    """Enregistre en une fois les photos (et leur ordre) d'une playlist."""
    photos, error = _valid_photo_list((request.get_json(silent=True) or {}).get("photos"))
    if error:
        return jsonify({"success": False, "message": error}), 400
    playlists = load_playlists()
    for playlist in playlists:
        if playlist.get("id") == playlist_id:
            playlist["photos"] = photos
            save_playlists(playlists)
            return jsonify({"success": True, "count": len(photos)})
    return jsonify({"success": False, "message": _("Playlist non trouvée.")}), 404


@app.route('/api/library/search', methods=['GET'])
@login_required
def library_search_api():
    """Recherche : ?q=texte&from=AAAA-MM-JJ&to=...&source=...&person=...&fav=1&media=photos|videos&order=most|least"""
    from utils import library_search
    args = request.args
    date = lambda v: v if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v or "") else None
    from utils import immich_search, stats
    favorites = load_favorites()
    shown = stats.per_image()
    favorite_set = set(favorites)
    config = load_config()
    smart = None
    if args.get("smart") == "1" and args.get("q") and immich_search.available(config):
        try:  # recherche par contenu : l'analyse des images d'Immich
            smart = immich_search.smart_search(config, args.get("q"))
        except Exception as e:
            return jsonify({"success": False, "message": _("Immich ne répond pas : %(error)s", error=str(e)[:120])}), 502
    items, total = library_search.search(favorites, "" if smart is not None else args.get("q", "")[:120], date(args.get("from")), date(args.get("to")),
                                         args.get("source", ""), args.get("person", ""), args.get("fav") == "1", args.get("media", ""), smart=smart,
                                         order=args.get("order", ""), views=shown["views"])
    from utils import auto_captions, photo_voice
    voices = photo_voice.load()
    proposed = auto_captions.load()
    results = []
    for item in items:
        thumb = item["path"].rsplit(".", 1)[0] + "_thumbnail.jpg" if item["video"] else item["path"]
        results.append({"path": item["path"], "date": item["date"], "place": item.get("place"), "people": item["people"], "caption": item["caption"],
                        "video": item["video"], "favorite": item["path"] in favorite_set, "source": item["path"].split("/", 1)[0],
                        "thumb": url_for("static", filename=f"prepared/{thumb}"),
                        "url": url_for("static", filename=f"prepared/{item['path']}"),
                        "voice": (voices.get(photo_voice.key_for(item["path"])) or {}).get("seconds"),
                        "views": shown["views"].get(item["path"], 0), "last_shown": shown["last"].get(item["path"]),
                        "suggestion": proposed.get(item["path"])})
    return jsonify({"success": True, "total": total, "views_since": shown["since"], "items": results, "smart_available": immich_search.available(config)})


# --- Souvenirs vocaux : l'histoire d'une photo, racontée de vive voix ---

def _voice_key(path):
    from utils import photo_voice
    path = str(path or "")
    if not path or ".." in Path(path).parts or not (PREPARED_DIR / path).is_file():
        return None
    return photo_voice.key_for(path)


@app.route('/api/photo_voice', methods=['POST', 'DELETE'])
@login_required
def photo_voice_api():
    from utils import photo_voice
    if request.method == 'DELETE':
        key = _voice_key((request.get_json(silent=True) or {}).get("path"))
        if not key or not photo_voice.delete(key):
            return jsonify({"success": False, "message": _("Aucun souvenir vocal sur cette photo.")}), 404
        return jsonify({"success": True, "message": _("Souvenir vocal supprimé.")})
    key = _voice_key(request.form.get("path"))
    file = request.files.get("voice")
    if not key or not file:
        return jsonify({"success": False, "message": _("Photo ou enregistrement manquant.")}), 400
    try:
        seconds = photo_voice.save(key, file.read(), author=session.get("username") or "")
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    return jsonify({"success": True, "seconds": seconds,
                    "message": _("Souvenir vocal enregistré (%(seconds)s s) : il sera lu quand la photo passera sur le cadre.", seconds=seconds)})


@app.route('/api/photo_voice/listen')
@login_required
def photo_voice_listen_api():
    from utils import photo_voice
    key = _voice_key(request.args.get("path"))
    path = photo_voice.path_for(key) if key else None
    if not path:
        abort(404)
    return send_from_directory(str(path.parent), path.name, mimetype="audio/ogg", max_age=0)


@app.route('/api/stats/photos', methods=['GET'])
@login_required
def photo_stats_api():
    """Photos les plus vues et les plus aimées, répartition par source, affichages par jour."""
    from utils import reactions, stats
    stats.collect()
    data = stats.summary()
    thumb = lambda rel: url_for("static", filename="prepared/" + (rel.rsplit(".", 1)[0] + "_thumbnail.jpg" if rel.lower().endswith(".mp4") else rel))
    data["top"] = [{"path": p, "views": n, "thumb": thumb(p)} for p, n in data["top"]]
    loved = [(p[len("prepared/"):], n) for p, n in reactions.most_loved(12) if p.startswith("prepared/")]
    data["loved"] = [{"path": p, "reactions": n, "thumb": thumb(p)} for p, n in loved if (PREPARED_DIR / p).exists()]
    return jsonify(dict(data, success=True))


@app.route('/api/stats/reset', methods=['POST'])
@login_required
@admin_required
def stats_reset_api():
    """Remet à zéro les affichages et/ou les réactions de toutes les images : {"views": bool, "reactions": bool}. Annulable."""
    from utils import reactions, stats
    from web.routes_history import log
    data = request.get_json(silent=True) or {}
    views, loved = data.get("views") is True, data.get("reactions") is True
    if not views and not loved:
        return jsonify({"success": False, "message": _("Choisissez ce qu'il faut remettre à zéro.")}), 400
    saved = {"views": stats.reset() if views else None, "reactions": reactions.reset() if loved else None}
    done = _("Vues et réactions remises à zéro") if views and loved else _("Vues remises à zéro") if views else _("Réactions remises à zéro")
    log("settings", done, undo={"type": "restore_stats", "data": saved})
    return jsonify({"success": True, "message": done})
