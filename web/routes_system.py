"""Système : arrêt, redémarrage, mises à jour, réseau, sauvegarde, logs et informations."""
from web.core import *  # noqa: F401,F403 (application, constantes et utilitaires partagés)
from utils import disk_monitor, drive_backup, messages_manager
from web.core import _


@app.route('/shutdown', methods=['POST'])
@admin_required
def shutdown():
    subprocess.run(['sudo', '-n', 'shutdown', 'now'], check=False)
    return back_to_interface("/maintenance", "tab-maintenance")


@app.route('/reboot', methods=['POST'])
@admin_required
def reboot():
    subprocess.run(['sudo', '-n', 'reboot'], check=False)
    return back_to_interface("/maintenance", "tab-maintenance")


@app.route('/system_reboot', methods=['POST'])
@admin_required
def system_reboot():
    """Affiche la page de redémarrage et lance le reboot après 1 seconde."""
    # Supprimer le fichier log si coché
    if request.form.get('delete_logs'):
        log_file = BASE_DIR / 'logs' / 'pimmich.log'
        if os.path.exists(log_file):
            try:
                os.remove(log_file)
                print("pimmich.log supprimé")
            except Exception as e:
                print(f"Erreur suppression log: {e}")    
    
    
    
    
    return render_template('rebooting.html.jinja')


@app.route('/update', methods=['GET'])
@admin_required
def update_view():
    """Affiche la page dédiée au processus de mise à jour."""
    return render_template('update.html.jinja')


@app.route('/rebooting', methods=['GET'])
def rebooting():
    """Affiche la page de redémarrage (accessible en GET pour les redirections)."""
    return render_template('rebooting.html.jinja')


@app.route('/api/trigger_reboot', methods=['POST'])
@admin_required
def trigger_reboot():
    """Lance la commande de redémarrage système."""
    try:
        # Lancer le reboot en arrière-plan pour que la réponse HTTP puisse être envoyée
        import threading
        def delayed_reboot():
            time.sleep(1)  # Attendre 1 seconde pour que la page se charge
            subprocess.run(['sudo', '-n', 'reboot'], check=False)
        
        reboot_thread = threading.Thread(target=delayed_reboot)
        reboot_thread.daemon = True
        reboot_thread.start()
        
        return jsonify({"success": True, "message": "Redémarrage initié"})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


def _write_home_file(path, text):
    """Réécrit un fichier du dossier personnel, même s'il appartient à root (créé par « sudo ./setup.sh ») :
    fichier temporaire puis remplacement, permis dans un dossier qui nous appartient."""
    tmp = f"{path}.pimmich-tmp"
    with open(tmp, 'w') as f:
        f.write(text)
    os.replace(tmp, path)


@app.route('/api/switch_to_desktop', methods=['POST'])
@admin_required
def switch_to_desktop():
    """Quitte le mode cadre photo et repasse sur le bureau Raspberry Pi OS au prochain démarrage.

    Annule les étapes 9 et 10 de setup.sh : démarrage en mode bureau (auto-login)
    au lieu de la console, et suppression du lancement automatique de Sway.
    """
    # Le bureau n'existe que sur Raspberry Pi OS "with desktop" (pas sur la version Lite)
    if not (shutil.which('lightdm') or os.path.exists('/usr/sbin/lightdm')):
        return jsonify({"success": False, "message": _("Aucun environnement de bureau détecté (Raspberry Pi OS Lite ?). Opération annulée.")}), 400

    bash_profile = os.path.join(os.path.expanduser('~'), '.bash_profile')
    original_profile = None
    try:
        # 1. Retirer le lancement automatique de Sway du .bash_profile
        if os.path.exists(bash_profile):
            with open(bash_profile, 'r') as f:
                original_profile = f.read()
            new_profile = re.sub(
                r'if \[\[ -z \$DISPLAY \]\] && \[\[ \$\(tty\) = /dev/tty1 \]\]; then\s*\n\s*exec sway\s*\n\s*fi\s*\n?',
                '', original_profile)
            if new_profile != original_profile:
                _write_home_file(bash_profile + '.pimmich.bak', original_profile)
                _write_home_file(bash_profile, new_profile)

        # 2. Démarrage en mode bureau avec auto-login (B4)
        result = subprocess.run(['sudo', '-n', 'raspi-config', 'nonint', 'do_boot_behaviour', 'B4'],
                                capture_output=True, text=True, timeout=60)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.strip() or "raspi-config a échoué")
    except Exception as e:
        # Restaurer le .bash_profile pour ne pas laisser le système dans un état intermédiaire
        if original_profile is not None:
            try:
                _write_home_file(bash_profile, original_profile)
            except OSError as restore_error:
                logger.error(f"Restauration de {bash_profile} impossible : {restore_error}")
        logger.error(f"Erreur lors du passage au bureau Raspberry Pi OS : {e}")
        return jsonify({"success": False, "message": _("Passage au bureau impossible : %(error)s", error=str(e))}), 500

    # Raccourci « Revenir au cadre Pimmich » dans le menu et sur le bureau, pour revenir facilement
    try:
        from utils import desktop_launcher
        desktop_launcher.install()
    except OSError as e:
        logger.warning(f"Raccourci de retour au cadre non créé : {e}")

    # 3. Redémarrer en arrière-plan pour que la réponse HTTP puisse être envoyée
    def delayed_reboot():
        time.sleep(2)
        subprocess.run(['sudo', '-n', 'reboot'], check=False)
    threading.Thread(target=delayed_reboot, daemon=True).start()

    return jsonify({"success": True, "message": _("Le système redémarre sur le bureau Raspberry Pi OS. Pimmich ne se lancera plus automatiquement.")})


@app.route('/api/display_mode', methods=['GET'])
@login_required
def display_mode_api():
    """Mode du Raspberry Pi : cadre photo (Pimmich plein écran) ou bureau Raspberry Pi OS (administration seule)."""
    from utils.slideshow_manager import desktop_mode
    return jsonify({"success": True, "desktop": desktop_mode()})


@app.route('/api/switch_to_pimmich', methods=['POST'])
@admin_required
def switch_to_pimmich():
    """Repasse du bureau Raspberry Pi OS au mode cadre photo (script du dépôt utils/switch_to_pimmich.sh), puis redémarre."""
    script = Path(app.root_path) / 'utils' / 'switch_to_pimmich.sh'

    def run():
        time.sleep(2)  # la réponse HTTP part d'abord
        subprocess.run(['/bin/bash', str(script), '--yes'], capture_output=True, timeout=120)
    threading.Thread(target=run, daemon=True).start()
    return jsonify({"success": True, "message": _("Le Raspberry Pi redémarre en mode cadre photo Pimmich.")})


@app.route('/api/ping', methods=['GET'])
def ping():
    """Endpoint simple pour vérifier que le serveur est disponible."""
    # Calcul de la plage d'activité pour informer la page d'update
    is_active = is_display_expected(load_config())

    return jsonify({
        "status": "ok",
        "instance": APP_INSTANCE_ID,
        "slideshow_running": is_slideshow_running(),
        "is_active_hours": is_active
    })


@app.route('/restart_app', methods=['POST'])
@admin_required
def restart_app():
    """Redémarre uniquement l'application web Flask."""
    # Code de sortie spécial pour indiquer au script shell de redémarrer l'application
    RESTART_EXIT_CODE = 42
    def do_restart():
        # Laisser le temps au navigateur de recevoir la réponse avant de tuer le processus
        time.sleep(2)
        print("[Restart] Redémarrage de l'application web demandé par l'utilisateur.")
        sys.exit(RESTART_EXIT_CODE)
        os._exit(RESTART_EXIT_CODE)

    # Lancer le redémarrage dans un thread pour ne pas bloquer la réponse HTTP
    restart_thread = threading.Thread(target=do_restart)
    restart_thread.start()
    
    flash(_("L'application web redémarre... La page sera inaccessible pendant quelques instants."), "success")
    return back_to_interface("/maintenance", "tab-maintenance")


# --- NOUVELLES ROUTES POUR LE CONTRÔLE VOCAL AVANCÉ ---

@app.route('/api/system/shutdown', methods=['POST'])
@login_or_internal_required
def system_shutdown():
    """Éteint le système (commande vocale ou administrateur)."""
    # Derrière nginx, toutes les requêtes semblent venir de 127.0.0.1 : on s'appuie sur le jeton interne ou le rôle
    if not is_internal_request(request) and not is_admin():
        return jsonify({"success": False, "message": _("Action réservée aux administrateurs.")}), 403
    logger.info("Arrêt du système demandé via API.")

    def halt():
        time.sleep(2)  # la réponse part d'abord
        subprocess.run(['sudo', '-n', 'shutdown', '-h', 'now'], check=False)
    threading.Thread(target=halt, daemon=True).start()
    return jsonify({"success": True, "message": _("Le Raspberry Pi s'éteint. Attendez que le voyant vert ne clignote plus avant de débrancher l'alimentation.")})


def _apply_wifi(ssid, password, country):
    """Enregistre et applique les réglages Wi-Fi : (succès, message)."""
    if not ssid or not country:  # le pays est obligatoire
        return False, _("Le SSID et le pays Wi-Fi sont obligatoires.")
    try:
        config = load_config()
        config['wifi_ssid'] = ssid
        config['wifi_password'] = password
        config['wifi_country'] = country
        save_config(config)
        set_wifi_config(ssid, password, country)
    except Exception as e:
        return False, _("Erreur lors de l'application des paramètres Wi-Fi : %(error)s", error=e)
    return True, _("Paramètres Wi-Fi appliqués. Le service réseau a été redémarré pour forcer la connexion. Veuillez patienter une minute et vérifier le statut.")


@app.route('/save_wifi_settings', methods=['POST'])
@admin_required
def save_wifi_settings():
    ok, message = _apply_wifi(request.form.get('wifi_ssid'), request.form.get('wifi_password'), request.form.get('wifi_country'))
    flash(message, "success" if ok else "danger")
    return redirect(url_for('configure'))


@app.route('/api/wifi', methods=['GET'])
@admin_required
def wifi_settings_api():
    """Réseau enregistré (le mot de passe n'est jamais renvoyé)."""
    config = load_config()
    return jsonify({"success": True, "ssid": config.get("wifi_ssid", ""), "country": config.get("wifi_country", "FR"),
                    "has_password": bool(config.get("wifi_password"))})


@app.route('/api/wifi', methods=['POST'])
@admin_required
def wifi_apply_api():
    data = request.get_json(silent=True) or {}
    password = data.get('password')
    if password is None:  # champ laissé vide : on garde le mot de passe enregistré
        password = load_config().get('wifi_password', '')
    ok, message = _apply_wifi(str(data.get('ssid') or '').strip(), password, str(data.get('country') or '').strip())
    return jsonify({"success": ok, "message": message}), (200 if ok else 400)


UUID = re.compile(r"^[0-9a-fA-F-]{36}$")


@app.route('/api/wifi/networks', methods=['GET'])
@admin_required
def wifi_networks_api():
    """Réseaux Wi-Fi mémorisés (du préféré au moins préféré) et point d'accès de secours (sans les mots de passe des réseaux)."""
    from utils import hotspot, wifi_networks
    config = load_config()
    current = hotspot.state()
    return jsonify({"success": True, "networks": wifi_networks.saved(), "country": config.get("wifi_country", "FR"),
                    "hotspot": {"enabled": bool(config.get("wifi_hotspot_fallback")), "active": bool(current),
                                "ssid": hotspot.SSID, "address": hotspot.ADDRESS,
                                "password": config.get("wifi_hotspot_password") or None}})


@app.route('/api/wifi/networks', methods=['POST'])
@admin_required
def wifi_network_add_api():
    """Mémorise un réseau (même s'il n'est pas à portée en ce moment) ; le cadre s'y connectera tout seul."""
    from utils import wifi_networks
    data = request.get_json(silent=True) or {}
    ssid, password = str(data.get("ssid") or "").strip(), str(data.get("password") or "")
    problem = wifi_networks.check(ssid, password)
    if problem == "ssid":
        return jsonify({"success": False, "message": _("Nom de réseau invalide (1 à 32 caractères).")}), 400
    if problem == "password":
        return jsonify({"success": False, "message": _("Le mot de passe Wi-Fi doit faire de 8 à 63 caractères (ou rester vide pour un réseau ouvert).")}), 400
    ok, message = wifi_networks.add(ssid, password, bool(data.get("hidden")))
    if not ok:
        return jsonify({"success": False, "message": _("Réseau non enregistré : %(error)s", error=message)}), 500
    return jsonify({"success": True, "message": _("Réseau « %(ssid)s » mémorisé : le cadre s'y connectera dès qu'il sera à portée.", ssid=ssid)})


@app.route('/api/wifi/networks/<uuid>', methods=['DELETE'])
@admin_required
def wifi_network_delete_api(uuid):
    from utils import wifi_networks
    if not UUID.match(uuid):
        return jsonify({"success": False, "message": _("Réseau inconnu.")}), 400
    ok, message = wifi_networks.remove(uuid)
    return jsonify({"success": ok, "message": _("Réseau oublié.") if ok else message}), (200 if ok else 500)


@app.route('/api/wifi/networks/<uuid>/connect', methods=['POST'])
@admin_required
def wifi_network_connect_api(uuid):
    from utils import wifi_networks
    if not UUID.match(uuid):
        return jsonify({"success": False, "message": _("Réseau inconnu.")}), 400
    ok, message = wifi_networks.connect(uuid)
    if not ok:
        return jsonify({"success": False, "message": _("Connexion impossible : %(error)s", error=message)}), 500
    return jsonify({"success": True, "message": _("Connecté.")})


@app.route('/api/wifi/networks/order', methods=['POST'])
@admin_required
def wifi_network_order_api():
    from utils import wifi_networks
    uuids = (request.get_json(silent=True) or {}).get("uuids")
    if not isinstance(uuids, list) or not all(isinstance(u, str) and UUID.match(u) for u in uuids):
        return jsonify({"success": False, "message": _("Liste invalide.")}), 400
    ok, message = wifi_networks.reorder(uuids)
    return jsonify({"success": ok, "message": _("Ordre de préférence enregistré.") if ok else message}), (200 if ok else 500)


@app.route('/api/wifi/country', methods=['POST'])
@admin_required
def wifi_country_api():
    country = str((request.get_json(silent=True) or {}).get("country") or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{2}", country):
        return jsonify({"success": False, "message": _("Pays invalide.")}), 400
    result = subprocess.run(['sudo', '-n', '/usr/bin/raspi-config', 'nonint', 'do_wifi_country', country],
                            capture_output=True, text=True, timeout=30)
    if result.returncode != 0:
        return jsonify({"success": False, "message": result.stderr.strip() or "raspi-config"}), 500
    config = load_config()
    config["wifi_country"] = country
    save_config(config)
    return jsonify({"success": True, "message": _("Pays du Wi-Fi enregistré.")})


@app.route('/api/wifi_status')
@login_required
def get_wifi_status_api():
    """Retourne l'état actuel de la connexion Wi-Fi."""
    from utils import network_names
    status = get_wifi_status()
    return jsonify({"success": True, **status, "names": network_names.addresses()})


@app.route('/api/interface_status/<interface_name>')
@login_required
def get_interface_status_api(interface_name):
    """Retourne l'état d'une interface réseau spécifique."""
    # Valider le nom de l'interface pour la sécurité
    if not re.match(r'^[a-zA-Z0-9-]+$', interface_name):
        return jsonify({"success": False, "message": "Nom d'interface invalide."}), 400
    
    status = get_interface_status(interface_name)
    return jsonify({"success": True, **status})


@app.route('/api/set_interface_state', methods=['POST'])
@admin_required
def set_interface_state_api():
    """Active ou désactive une interface réseau."""
    data = request.get_json()
    interface_name = data.get('interface')
    state = data.get('state')

    if not interface_name or not state in ['up', 'down']:
        return jsonify({"success": False, "message": "Données invalides."}), 400
    
    if not re.match(r'^[a-zA-Z0-9-]+$', interface_name):
        return jsonify({"success": False, "message": "Nom d'interface invalide."}), 400

    try:
        set_interface_state(interface_name, state)
        return jsonify({"success": True, "message": f"L'interface {interface_name} a été passée à l'état '{state}'."})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


# --- Lancement de l'application ---

@app.route('/api/backup_settings')
@admin_required
def backup_settings_api():
    """Permet de télécharger le fichier de configuration actuel."""
    try:
        backup_name = f'pimmich_backup_{datetime.now().strftime("%Y-%m-%d")}.json'
        return send_from_directory('config', 'config.json', as_attachment=True, download_name=backup_name)
    except FileNotFoundError:
        flash(_("Le fichier de configuration n'a pas été trouvé."), "danger")
        return redirect(url_for('configure'))


@app.route('/api/restore_settings', methods=['POST'])
@admin_required
def restore_settings_api():
    """Restaure la configuration à partir d'un fichier de sauvegarde."""
    if 'backup_file' not in request.files:
        flash(_("Aucun fichier de sauvegarde sélectionné."), "warning")
        return back_to_interface("/maintenance", "tab-maintenance")

    file = request.files['backup_file']
    if file.filename == '':
        flash(_("Aucun fichier de sauvegarde sélectionné."), "warning")
        return back_to_interface("/maintenance", "tab-maintenance")

    try:
        # Lire et valider le contenu JSON
        content = file.stream.read().decode("utf-8")
        new_config_data = json.loads(content)

        # Sauvegarder la nouvelle configuration
        save_config(new_config_data)
        flash(_("Configuration restaurée avec succès ! Le diaporama va redémarrer pour appliquer les changements."), "success")
    except (json.JSONDecodeError, UnicodeDecodeError):
        flash(_("Fichier de sauvegarde invalide ou corrompu. Ce n'est pas un fichier JSON valide."), "danger")
    except Exception as e:
        flash(_("Erreur lors de la restauration : %(error)s", error=e), "danger")
    
    return back_to_interface("/maintenance", "tab-maintenance")


@app.route('/api/system_info')
@login_required
def get_system_info_api():
    """Retourne les informations système (température, CPU, RAM, stockage) en JSON."""
    try:
        # Obtenir l'heure une seule fois pour les deux mesures
        current_time_str = datetime.now().strftime("%H:%M:%S")

        # Température CPU
        current_temp_float = get_cpu_temperature()
        
        # Ajouter la mesure à l'historique si elle est valide
        if current_temp_float is not None:
            cpu_temp_history.append({
                "time": current_time_str,
                "temp": current_temp_float
            })
            cpu_temp_str = f"{current_temp_float:.1f}°C"
        else:
            cpu_temp_str = "N/A"

        # Utilisation CPU
        # interval=None le rend non-bloquant et compare à l'appel précédent. Idéal pour le polling.
        current_cpu_usage_float = psutil.cpu_percent(interval=None)
        cpu_usage_history.append({
            "time": current_time_str,
            "usage": current_cpu_usage_float
        })
        cpu_usage_str = f"{current_cpu_usage_float}%"

        # Utilisation RAM
        ram = psutil.virtual_memory()
        ram_usage_percent_float = ram.percent
        ram_usage_history.append({
            "time": current_time_str,
            "usage": ram_usage_percent_float
        })
        ram_usage_str = f"{ram.percent}% ({ram.used / (1024**3):.1f}GB / {ram.total / (1024**3):.1f}GB)"

        # Utilisation Disque
        disk = psutil.disk_usage('/')
        disk_usage_percent_float = disk.percent
        disk_usage_history.append({
            "time": current_time_str,
            "usage": disk_usage_percent_float
        })
        disk_usage_str = f"{disk.percent}% ({disk.used / (1024**3):.1f}GB / {disk.total / (1024**3):.1f}GB)"

        return jsonify({
            "success": True,
            "cpu_temp": cpu_temp_str,
            "cpu_usage": cpu_usage_str,
            "ram_usage": ram_usage_str,
            "disk_usage": disk_usage_str,
            "cpu_temp_history": list(cpu_temp_history),
            "cpu_usage_history": list(cpu_usage_history),
            "ram_usage_history": list(ram_usage_history),
            "disk_usage_history": list(disk_usage_history) # Ajouter l'historique pour le graphique
        })
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/list_logs', methods=['GET'])
@admin_required
def list_logs():
    """Retourne la liste des fichiers de log qui existent réellement."""
    available_logs = []
    # Itérer dans un ordre défini pour une interface utilisateur cohérente
    log_order = ["app", "voice_control_stdout", "voice_control_stderr"]
    for key in log_order:
        info = LOG_FILES_MAP.get(key)
        if info and os.path.exists(info["path"]):
            # Traduire la clé du nom pendant la requête
            available_logs.append({"key": key, "name": _(info["name_key"])})
    return jsonify({"success": True, "logs": available_logs})


@app.route('/api/logs')
@admin_required
def get_logs_api():
    """Retourne le contenu d'un fichier de log spécifié."""
    log_type = request.args.get('type', 'app')
    
    log_info = LOG_FILES_MAP.get(log_type)
    if not log_info:
        return jsonify({"success": False, "message": "Type de log invalide."})

    log_file_path = log_info['path']

    try:
        with open(log_file_path, 'r', encoding='utf-8', errors='ignore') as f:
            # Lire seulement les 500 dernières lignes pour améliorer les performances
            # sur les fichiers de log volumineux, ce qui rend l'interface plus réactive.
            lines = f.readlines()
            content = "".join(lines[-500:])
        return jsonify({"success": True, "content": content})
    except FileNotFoundError:
        # C'est un cas normal si le log n'a pas encore été créé. On retourne un contenu vide.
        return jsonify({"success": True, "content": ""})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)})


@app.route('/api/clear_logs', methods=['POST'])
@admin_required
def clear_logs_api():
    """Efface le contenu d'un fichier de log spécifié."""
    data = request.get_json()
    log_type = data.get('type')

    log_info = LOG_FILES_MAP.get(log_type)
    if not log_info:
        return jsonify({"success": False, "message": "Type de log invalide."}), 400
    log_file_path = log_info['path']

    try:
        if os.path.exists(log_file_path):
            with open(log_file_path, 'w') as f:
                f.truncate(0) # Efface le contenu du fichier
            return jsonify({"success": True, "message": f"Le log '{log_type}' a été effacé."})
        else:
            return jsonify({"success": False, "message": f"Fichier de log '{log_file_path}' non trouvé."})
    except Exception as e:
        return jsonify({"success": False, "message": str(e)}), 500


@app.route('/api/update_app', methods=['GET'])
@admin_required
def update_app():
    """
    Met à jour l'application depuis GitHub et la redémarre.
    Utilise Server-Sent Events pour donner un feedback en direct.
    """
    @stream_with_context
    def generate():
        def stream_event(data):
            """Formate les données en événement Server-Sent Event (SSE)."""
            return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

        update_script_path = Path(app.root_path) / 'update_script.sh'

        if not update_script_path.exists():
            yield stream_event({"type": "error", "message": "Le script de mise à jour 'update_script.sh' est introuvable."})
            return

        try:
            os.chmod(update_script_path, 0o755)
        except OSError as e:
            yield stream_event({"type": "error", "message": f"Impossible de rendre le script de mise à jour exécutable : {e}"})
            return

        yield stream_event({"type": "info", "percent": 5, "message": "Lancement du script de mise à jour..."})

        process = subprocess.Popen(
            ['/bin/bash', str(update_script_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            universal_newlines=True,
            encoding='utf-8'
        )

        for line in iter(process.stdout.readline, ''):
            line = line.strip()
            if not line: continue

            if line.startswith("STEP:PULL:"):
                yield stream_event({"type": "info", "percent": 25, "message": line.replace("STEP:PULL:", "").strip()})
            elif line.startswith("STEP:PIP:"):
                yield stream_event({"type": "info", "percent": 75, "message": line.replace("STEP:PIP:", "").strip()})
            elif line.startswith("STEP:RESTART:"):
                yield stream_event({"type": "info", "percent": 95, "message": line.replace("STEP:RESTART:", "").strip()})
            else:
                yield stream_event({"type": "info", "message": line})

        process.stdout.close()
        return_code = process.wait()

        if return_code == 0:
            yield stream_event({"stage": "RESTART", "percent": 100, "message": "Mise à jour terminée. Redémarrage du système en cours..."})
            def restart_server():
                time.sleep(5)
                print("[Update] Redémarrage de Pimmich sur la nouvelle version...")
                os._exit(42)  # start_pimmich.sh relance l'application (et le diaporama) : pas besoin de redémarrer le Pi
            
            restart_thread = threading.Thread(target=restart_server)
            restart_thread.start()
        else:
            yield stream_event({"type": "error", "message": f"La mise à jour a échoué. Le script a retourné le code d'erreur {return_code}."})

    return Response(generate(), mimetype='text/event-stream', headers={"Cache-Control": "no-cache", "Connection": "keep-alive"})


@app.route('/api/update/check', methods=['GET'])
@admin_required
def update_check_api():
    """Version installée, mises à jour disponibles et liste des changements."""
    from utils import updater
    return jsonify(updater.check(fetch=request.args.get("fetch", "1") != "0"))


@app.route('/api/update/rollback', methods=['POST'])
@admin_required
def update_rollback_api():
    """Revient à la version d'avant la dernière mise à jour, puis redémarre Pimmich."""
    from utils import updater
    previous = updater.previous_version()
    if not previous:
        return jsonify({"success": False, "message": _("Aucune version précédente connue.")}), 409
    script = Path(app.root_path) / "update_script.sh"

    def run():
        subprocess.run(["/bin/bash", str(script), "--rollback", previous], capture_output=True, timeout=1800)
        time.sleep(2)
        os._exit(42)  # relance sur la version précédente
    threading.Thread(target=run, daemon=True).start()
    return jsonify({"success": True, "message": _("Retour à la version précédente en cours : Pimmich redémarre dans quelques minutes.")})


@app.route('/api/expand_filesystem', methods=['POST'])
@admin_required
def expand_filesystem():
    """
    Lance le script qui étend le système de fichiers racine.
    """
    @stream_with_context
    def generate():
        def stream_event(data):
            return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

        script_path = Path(app.root_path) / 'utils' / 'expand_filesystem.sh'

        if not script_path.exists():
            yield stream_event({"type": "error", "message": "Le script 'utils/expand_filesystem.sh' est introuvable."})
            return

        try:
            os.chmod(script_path, 0o755)
        except OSError as e:
            yield stream_event({"type": "error", "message": f"Impossible de rendre le script exécutable : {e}"})
            return

        command = ['/bin/bash', str(script_path)]

        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            universal_newlines=True,
            encoding='utf-8'
        )

        for line in iter(process.stdout.readline, ''):
            line = line.strip()
            if not line: continue

            parts = line.split(':', 2)
            if len(parts) == 3:
                yield stream_event({"type": parts[0], "stage": parts[1], "message": parts[2]})
            else:
                yield stream_event({"type": "raw", "message": line})

        process.stdout.close()
        process.wait()

    return Response(generate(), mimetype='text/event-stream', headers={"Cache-Control": "no-cache", "Connection": "keep-alive"})


@app.route('/api/filesystem', methods=['GET'])
@admin_required
def filesystem_api():
    """Taille de la partition système et place encore inutilisée sur la carte SD."""
    from utils import reliability
    return jsonify({"success": True, **reliability.rootfs_space()})


@app.route('/api/filesystem/expand', methods=['POST'])
@admin_required
def filesystem_expand_api():
    """Agrandit la partition système au prochain démarrage (seulement s'il reste de la place inutilisée)."""
    from utils import reliability
    if not reliability.rootfs_space().get("expandable"):
        return jsonify({"success": False, "message": _("La carte SD est déjà utilisée en entier : rien à agrandir.")}), 400
    script_path = Path(app.root_path) / 'utils' / 'expand_filesystem.sh'
    try:
        result = subprocess.run(['/bin/bash', str(script_path)], capture_output=True, text=True, timeout=180)
    except (OSError, subprocess.SubprocessError) as e:
        return jsonify({"success": False, "message": str(e)}), 500
    if result.returncode != 0:
        return jsonify({"success": False, "message": _("L'agrandissement n'a pas pu être programmé.")}), 500
    return jsonify({"success": True, "message": _("C'est programmé : la partition sera agrandie au prochain redémarrage du cadre.")})


@app.route('/api/scan_wifi', methods=['GET'])
@admin_required
def scan_wifi():
    """Scanne les réseaux Wi-Fi disponibles et les retourne en JSON."""
    try:
        # --- AMÉLIORATION POUR PI ZERO 2W ---
        # Étape 1: Forcer un nouveau scan de manière plus robuste.
        # Cette commande ne retourne rien mais déclenche le scan en arrière-plan.
        # On ignore les erreurs au cas où un scan serait déjà en cours.
        # C'est plus fiable sur du matériel moins performant comme le Pi Zero 2W.
        subprocess.run(['sudo', '-n', 'nmcli', 'device', 'wifi', 'rescan'], timeout=15, check=False)
        
        # Attendre un peu que le scan se termine. 5 secondes est un bon compromis.
        time.sleep(5)

        # Étape 2: Lister les résultats du scan qui vient d'être fait.
        cmd = ['sudo', '-n', 'nmcli', '--terse', '--fields', 'SSID,SIGNAL,SECURITY', 'dev', 'wifi', 'list']
        result = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=10)
        
        output = result.stdout.strip()
        
        # Éviter les doublons de SSID, ne garder que le plus fort signal
        seen_ssids = {}

        for line in output.split('\n'):
            if not line:
                continue
            
            # Gérer les SSID qui peuvent contenir des ':' en les échappant.
            # nmcli --terse échappe les ':' avec '\:'. On ne peut pas juste splitter.
            # La méthode la plus simple est de joindre toutes les parties sauf les deux dernières.
            parts = line.split(':')
            if len(parts) < 3:
                continue
            
            security = parts[-1]
            signal = int(parts[-2])
            ssid = ":".join(parts[:-2]).replace('\\:', ':')

            if not ssid: # Ignorer les SSID vides (réseaux cachés)
                continue

            # Si on a déjà vu ce SSID, on garde seulement celui avec le meilleur signal
            if ssid not in seen_ssids or signal > seen_ssids[ssid]['signal']:
                seen_ssids[ssid] = {
                    "ssid": ssid,
                    "signal": signal,
                    "security": security if security else "Open"
                }
        
        networks = sorted(seen_ssids.values(), key=lambda x: x['signal'], reverse=True)

        return jsonify({"success": True, "networks": networks})

    except FileNotFoundError:
        return jsonify({"success": False, "message": "La commande 'nmcli' est introuvable. NetworkManager est-il installé et actif ?"}), 500
    except subprocess.CalledProcessError as e:
        return jsonify({"success": False, "message": f"Erreur lors du scan Wi-Fi : {e.stderr}"}), 500
    except subprocess.TimeoutExpired:
        return jsonify({"success": False, "message": "Le scan Wi-Fi a pris trop de temps (timeout)."}), 500
    except Exception as e:
        return jsonify({"success": False, "message": f"Erreur inattendue : {str(e)}"}), 500


# --- Espace disque et sauvegarde automatique sur Google Drive ---

MAINTENANCE_SETTINGS = {
    "disk_alert_free_gb": float, "disk_auto_cleanup": bool, "backup_drive_enabled": bool,
    "backup_drive_folder": str, "backup_drive_interval_hours": float, "backup_drive_keep": int,
}


@app.route('/api/maintenance/status', methods=['GET'])
@admin_required
def maintenance_status():
    config = load_config()
    status = {"success": True, "disk": disk_monitor.disk_status(config), "backup": drive_backup.load_status(),
              "settings": {k: config.get(k) for k in MAINTENANCE_SETTINGS}}
    status["disk"]["cleanable_count"] = len(disk_monitor.cleanup_candidates())
    return jsonify(status)


@app.route('/api/maintenance/settings', methods=['POST'])
@admin_required
def maintenance_settings():
    data = request.get_json(silent=True) or {}
    config = dict(load_config())  # copie : load_config() renvoie le cache, qui ne doit pas garder une valeur refusée
    try:
        for key, kind in MAINTENANCE_SETTINGS.items():
            if key in data:
                config[key] = bool(data[key]) if kind is bool else kind(data[key])
        if config["disk_alert_free_gb"] < 0 or config["backup_drive_interval_hours"] < 1 or config["backup_drive_keep"] < 1:
            raise ValueError
        folder = str(config["backup_drive_folder"]).strip().strip("/")
        if not folder or ".." in folder or ":" in folder:
            raise ValueError
        config["backup_drive_folder"] = folder
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": _("Réglage invalide.")}), 400
    save_config(config)
    return jsonify({"success": True, "message": _("Réglages enregistrés.")})


@app.route('/api/backup/drive', methods=['POST'])
@admin_required
def backup_drive_now():
    try:
        status = drive_backup.backup_now(load_config())
    except Exception as e:
        return jsonify({"success": False, "message": _("Sauvegarde impossible : %(error)s", error=str(e))}), 500
    return jsonify({"success": True, "message": _("Sauvegarde envoyée sur Google Drive : %(name)s", name=status["last_name"])})


@app.route('/api/backup/drive/restore', methods=['POST'])
@admin_required
def backup_drive_restore():
    try:
        name, restored = drive_backup.restore_latest(load_config())
    except Exception as e:
        return jsonify({"success": False, "message": _("Restauration impossible : %(error)s", error=str(e))}), 500
    config = load_config()
    messages_manager.ensure_images(int(config.get("display_width", 1920)), int(config.get("display_height", 1080)))
    restart_slideshow_process()
    return jsonify({"success": True, "message": _("Sauvegarde %(name)s restaurée (%(count)s fichiers). Rechargez la page.", name=name, count=len(restored))})


# --- Orientation de l'écran (capteur et calibrage) ---

@app.route('/api/orientation', methods=['GET'])
@login_required
def orientation_api():
    from utils import screen_rotation
    config = load_config()
    live = dict(screen_rotation.LIVE)
    fresh = live.get("at", 0) > time.time() - 10
    state = screen_rotation.load_state()
    vector = live.get("vector") if fresh else None
    return jsonify({"success": True, "mode": config.get("screen_orientation", "landscape"), "current": screen_rotation.current(config),
                    "sensor": live.get("sensor") if fresh else None, "angle": screen_rotation.angle(vector) if vector else None,
                    "seen": screen_rotation.orientation_from(vector, state.get("calibration")) if vector else None,
                    "calibrated": sorted((state.get("calibration") or {}).keys())})


@app.route('/api/orientation/calibrate', methods=['POST'])
@login_required
def orientation_calibrate_api():
    """Mémorise la position actuelle du capteur pour l'orientation indiquée (cadre posé ainsi en ce moment)."""
    from utils import screen_rotation
    position = (request.get_json(silent=True) or {}).get("as")
    if position not in screen_rotation.TRANSFORMS:
        return jsonify({"success": False, "message": _("Orientation inconnue.")}), 400
    live = dict(screen_rotation.LIVE)
    vector = live.get("vector") if live.get("at", 0) > time.time() - 10 else None
    tilt = screen_rotation.angle(vector) if vector else None
    if tilt is None:
        return jsonify({"success": False, "message": _("Aucune mesure du capteur : vérifiez son branchement, et que le cadre est debout.")}), 400
    state = screen_rotation.load_state()
    calibration = dict(state.get("calibration") or {})
    if position == "landscape":
        calibration = {}  # nouveau montage : on repart de zéro
    calibration[position] = round(tilt, 1)
    state.update(calibration=calibration, orientation=position)
    screen_rotation.save_state(state)
    return jsonify({"success": True, "message": _("Position mémorisée.")})


# --- Sauvegarde complète (restaurable en un clic) ---

_full_backup = {"running": False}


def _backups_on_storages():
    from utils import full_backup, storage
    found = []
    for item in load_config().get("storages") or []:
        folder = storage.mountpoint(item) / "pimmich" / "sauvegardes"
        for path in sorted(folder.glob("pimmich-complet-*.zip"), reverse=True) if folder.is_dir() else []:
            meta = full_backup.info(path) or {}
            found.append({"storage": item["id"], "storage_label": item.get("label", item["id"]), "name": path.name,
                          "created": meta.get("created"), "photos": meta.get("photos"), "size": path.stat().st_size})
    return found


@app.route('/api/backup/full', methods=['GET'])
@admin_required
def full_backup_download_api():
    """Sauvegarde complète sans les photos, à télécharger."""
    from utils import full_backup
    target = BASE_DIR / "cache" / "pimmich-complet.zip"
    full_backup.build(target)
    name = f"pimmich-complet-{datetime.now():%Y-%m-%d}.zip"
    return send_from_directory(str(target.parent), target.name, as_attachment=True, download_name=name, max_age=0)


@app.route('/api/backup/full/restore', methods=['POST'])
@admin_required
def full_backup_restore_api():
    from utils import full_backup
    file = request.files.get("backup")
    if not file:
        return jsonify({"success": False, "message": _("Aucun fichier sélectionné.")}), 400
    target = BASE_DIR / "cache" / "restauration.zip"
    file.save(target)
    try:
        count = full_backup.restore(target)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    finally:
        target.unlink(missing_ok=True)
    restart_slideshow_process()
    return jsonify({"success": True, "message": _("%(count)s fichiers restaurés. Le cadre reprend avec la sauvegarde.", count=count)})


@app.route('/api/backup/full/storage', methods=['GET', 'POST'])
@admin_required
def full_backup_storage_api():
    """Sauvegarde complète AVEC les photos, enregistrée sur un disque USB ou un NAS (et liste de ces sauvegardes)."""
    from utils import full_backup, storage
    if request.method == 'GET':
        return jsonify({"success": True, "backups": _backups_on_storages(), "status": dict(_full_backup),
                        "storages": [{"id": s["id"], "label": s.get("label", s["id"])} for s in load_config().get("storages") or []]})
    storage_id = (request.get_json(silent=True) or {}).get("storage")
    ok, message = start_full_backup(storage_id)
    if not ok:
        return jsonify({"success": False, "message": message}), 409 if _full_backup.get("running") else 400
    return jsonify({"success": True, "message": _("Sauvegarde lancée : elle peut durer un moment avec beaucoup de photos.")})


def start_full_backup(storage_id, auto=False, wait=False):
    """Sauvegarde complète avec les photos vers ce support (en arrière-plan, ou attendue si wait) : (lancée, message).
    auto : sauvegarde de la semaine (nom à part, les plus anciennes effacées au-delà du nombre choisi)."""
    from utils import auto_backup, full_backup, storage
    item = next((s for s in load_config().get("storages") or [] if s.get("id") == storage_id), None)
    if item is None:
        return False, _("Support inconnu.")
    if _full_backup.get("running"):
        return False, _("Une sauvegarde est déjà en cours.")
    ok, message = storage.mount(item)
    if not ok:
        return False, _("Impossible d'utiliser ce support : %(error)s", error=message)
    folder = storage.mountpoint(item) / "pimmich" / "sauvegardes"
    target = folder / (auto_backup.target_name() if auto else f"pimmich-complet-{datetime.now():%Y-%m-%d-%H%M}.zip")
    if auto:
        needed = auto_backup.photos_size(BASE_DIR / "static" / "photos")
        free = shutil.disk_usage(storage.mountpoint(item)).free
        if free < needed * 1.05 + 50 * 1024 * 1024:
            return False, _("Pas assez de place sur « %(name)s » : %(free)s Go libres, %(needed)s Go nécessaires.",
                            name=item.get("label", item["id"]), free=round(free / 1e9, 1), needed=round(needed / 1e9, 1))
    _full_backup.clear()
    _full_backup.update(running=True, done=0, total=0, auto=auto)

    def run():
        try:
            from utils import busy
            with busy.working(_("Sauvegarde complète")):
                count, size = full_backup.build(target, with_photos=True, progress=lambda d, t: _full_backup.update(done=d, total=t))
            if auto:
                auto_backup.prune(folder, auto_backup.settings(load_config())["keep"])
            _full_backup.update(message=_("Sauvegarde terminée : %(count)s fichiers.", count=count), ok=True)
        except Exception as e:
            target.unlink(missing_ok=True)  # sauvegarde incomplète : inutilisable
            _full_backup.update(message=str(e)[:300], ok=False)
        finally:
            _full_backup["running"] = False

    def run_in_context():
        with app.app_context():
            run()
    if wait:
        run_in_context()
        return bool(_full_backup.get("ok")), _full_backup.get("message", "")
    threading.Thread(target=run_in_context, daemon=True, name="full-backup").start()
    return True, ""


@app.route('/api/backup/full/auto', methods=['GET', 'PUT'])
@admin_required
def full_backup_auto_api():
    """Sauvegarde complète automatique de la semaine : réglages et dernier résultat."""
    from utils import auto_backup
    if request.method == 'PUT':
        data = request.get_json(silent=True) or {}
        config = dict(load_config())
        wanted = auto_backup.settings(dict(config, auto_full_backup=dict(config.get("auto_full_backup") or {}, **{
            k: data[k] for k in ("enabled", "storage", "weekday", "keep") if k in data})))
        wanted["enabled"] = bool(wanted["enabled"])
        if wanted["enabled"] and not any(s.get("id") == wanted["storage"] for s in config.get("storages") or []):
            return jsonify({"success": False, "message": _("Support inconnu.")}), 400
        config["auto_full_backup"] = wanted
        save_config(config)
        return jsonify({"success": True, "message": _("Sauvegarde automatique activée.") if wanted["enabled"] else _("Sauvegarde automatique désactivée."),
                        "settings": wanted})
    return jsonify({"success": True, "settings": auto_backup.settings(load_config()), "state": auto_backup.load_state()})


@app.route('/api/backup/full/storage/restore', methods=['POST'])
@admin_required
def full_backup_storage_restore_api():
    from utils import full_backup, storage
    data = request.get_json(silent=True) or {}
    item = next((s for s in load_config().get("storages") or [] if s.get("id") == data.get("storage")), None)
    name = str(data.get("name") or "")
    if item is None or Path(name).name != name or not name.startswith("pimmich-complet-"):
        return jsonify({"success": False, "message": _("Sauvegarde introuvable.")}), 404
    path = storage.mountpoint(item) / "pimmich" / "sauvegardes" / name
    if not path.is_file():
        return jsonify({"success": False, "message": _("Sauvegarde introuvable.")}), 404
    try:
        count = full_backup.restore(path)
    except ValueError as e:
        return jsonify({"success": False, "message": str(e)}), 400
    if (full_backup.info(path) or {}).get("photos"):  # photos d'origine restaurées : on refait les photos préparées
        from web.workers import reprepare_all_sources
        threading.Thread(target=reprepare_all_sources, daemon=True, name="reprepare").start()
    restart_slideshow_process()
    return jsonify({"success": True, "message": _("%(count)s fichiers restaurés. Le cadre reprend avec la sauvegarde.", count=count)})


# --- Administration en HTTPS sans avertissement, depuis n'importe où (Tailscale, dans le tailnet seulement) ---

@app.route('/api/admin_https', methods=['GET'])
@admin_required
def admin_https_status_api():
    from utils import remote_guests
    status = remote_guests.tailscale_status()
    enabled = remote_guests.admin_https_status() if status["installed"] else False
    link = f"https://{status['dns_name']}:{remote_guests.ADMIN_PORT}" if status["dns_name"] else None
    return jsonify({"success": True, "installed": status["installed"], "connected": status["connected"],
                    "enabled": enabled, "link": link if enabled else None})


@app.route('/api/admin_https', methods=['POST'])
@admin_required
def admin_https_toggle_api():
    from utils import remote_guests
    enabled = bool((request.get_json(silent=True) or {}).get("enabled"))
    ok, output = remote_guests.set_admin_https(enabled)
    if not ok:
        activation = re.search(r"https://login\.tailscale\.com/\S+", output or "")
        if activation:  # certificats HTTPS pas encore autorisés sur le compte Tailscale
            return jsonify({"success": False, "activation_url": activation.group(0),
                            "message": _("Autorisez d'abord les certificats HTTPS sur votre compte Tailscale (page qui s'ouvre), puis réessayez.")}), 409
        return jsonify({"success": False, "message": _("Tailscale refuse la publication : %(detail)s", detail=(output or "")[-400:])}), 502
    return jsonify({"success": True, "message": _("L'administration est accessible en HTTPS, sans avertissement, depuis vos appareils Tailscale.") if enabled
                    else _("Accès HTTPS par Tailscale retiré.")})


@app.route('/api/sd_protection', methods=['GET'])
@admin_required
def sd_protection_api():
    from utils import reliability
    return jsonify({"success": True, **reliability.sd_protection()})
