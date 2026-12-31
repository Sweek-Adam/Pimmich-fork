#!/bin/bash
# Active le HTTPS pour l'interface Pimmich (à lancer une fois : sudo ./utils/enable_https.sh)
#
# - Crée un certificat auto-signé (valable 10 ans) pour le nom et les adresses IP du cadre.
# - Configure nginx : l'interface d'administration passe en HTTPS (redirection automatique depuis HTTP) ;
#   la page d'envoi des invités reste aussi accessible en HTTP, pour ne pas leur afficher d'avertissement.
# - Corrige au passage la transmission des en-têtes Host / X-Real-IP à Pimmich.
# Le navigateur affichera un avertissement à la première visite en HTTPS (certificat non reconnu) :
# il suffit de l'accepter une fois sur chaque appareil.
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Ce script doit être lancé avec sudo : sudo $0" >&2
    exit 1
fi

CERT_DIR=/etc/ssl/pimmich
SITE=/etc/nginx/sites-available/pimmich
HOST=$(hostname)

# --- Certificat ---
mkdir -p "$CERT_DIR"
SAN="DNS:${HOST},DNS:${HOST}.local,DNS:localhost,IP:127.0.0.1"
# Noms donnés par la box (ex. cadre-photo.home chez Orange) : l'adresse reste valable si l'IP change
for domain in $(nmcli -t -f IP4.DOMAIN dev show 2> /dev/null | cut -d: -f2 | sort -u) home lan; do
    case ",$SAN," in *",DNS:${HOST}.${domain},"*) ;; *) SAN="${SAN},DNS:${HOST}.${domain}" ;; esac
done
for ip in $(hostname -I); do
    SAN="${SAN},IP:${ip}"
done
if [ ! -f "$CERT_DIR/pimmich.crt" ] || [ "${1:-}" = "--renew" ]; then
    echo "Création du certificat pour : $SAN"
    openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
        -keyout "$CERT_DIR/pimmich.key" -out "$CERT_DIR/pimmich.crt" \
        -subj "/CN=${HOST}/O=Pimmich" -addext "subjectAltName=${SAN}" 2>/dev/null
    chmod 600 "$CERT_DIR/pimmich.key"
else
    echo "Certificat existant conservé ($CERT_DIR/pimmich.crt). Pour le recréer (nouveau nom ou nouvelle adresse) : sudo $0 --renew"
fi

# --- Configuration nginx ---
[ -f "$SITE" ] && cp "$SITE" "$SITE.bak"
cat > "$SITE" <<'EOL'
# Configuration générée par utils/enable_https.sh
upstream pimmich_app { server 127.0.0.1:5000; }

server {
    listen 80;
    listen [::]:80;
    server_name _;
    client_max_body_size 200M;
    # Pimmich redémarre (mise à jour, nouveau réglage) : page d'attente qui se recharge, au lieu de « 502 Bad Gateway »
    error_page 502 503 504 /pimmich_restarting.html;
    location = /pimmich_restarting.html { root /var/www/pimmich; try_files /restarting.html =502; internal; }

    # Partage direct depuis Android : plusieurs vidéos d'un coup, transmises au fil de l'eau
    location = /upload/share {
        client_max_body_size 4G;
        proxy_request_buffering off;
        proxy_http_version 1.1;
        proxy_pass http://pimmich_app;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 1800s;
        proxy_send_timeout 1800s;
    }
    # Page d'envoi des invités (et ses ressources) : accessible aussi en HTTP
    location ~ ^/(upload|handle_upload|jeu|static/)  {
        proxy_pass http://pimmich_app;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
    }
    # Tout le reste (connexion, administration) : HTTPS obligatoire
    location / {
        return 301 https://$host$request_uri;
    }
}

server {
    listen 443 ssl;
    listen [::]:443 ssl;
    server_name _;
    client_max_body_size 200M;

    ssl_certificate     /etc/ssl/pimmich/pimmich.crt;
    ssl_certificate_key /etc/ssl/pimmich/pimmich.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    # Pimmich redémarre (mise à jour, nouveau réglage) : page d'attente qui se recharge, au lieu de « 502 Bad Gateway »
    error_page 502 503 504 /pimmich_restarting.html;
    location = /pimmich_restarting.html { root /var/www/pimmich; try_files /restarting.html =502; internal; }

    # Partage direct depuis Android : plusieurs vidéos d'un coup, transmises au fil de l'eau
    location = /upload/share {
        client_max_body_size 4G;
        proxy_request_buffering off;
        proxy_http_version 1.1;
        proxy_pass http://pimmich_app;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 1800s;
        proxy_send_timeout 1800s;
    }

    location / {
        proxy_pass http://pimmich_app;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_http_version 1.1;
        proxy_buffering off;                 # flux de progression (imports, mises à jour)
        proxy_connect_timeout 600s;
        proxy_read_timeout 600s;
        proxy_send_timeout 600s;
    }
}
EOL
# Page d'attente copiée hors du dossier personnel (nginx n'a pas forcément le droit d'y lire)
install -D -m 644 "$(cd "$(dirname "$0")/.." && pwd)/static/errors/restarting.html" /var/www/pimmich/restarting.html
ln -sf "$SITE" /etc/nginx/sites-enabled/pimmich

if nginx -t 2>/dev/null; then
    systemctl reload nginx
    echo "✅ HTTPS activé : https://$(hostname -I | awk '{print $1}')  (ou https://${HOST}.local, https://${HOST}.home)"
else
    echo "❌ Configuration nginx invalide, retour à la configuration précédente." >&2
    nginx -t || true
    [ -f "$SITE.bak" ] && cp "$SITE.bak" "$SITE" && systemctl reload nginx
    exit 1
fi
