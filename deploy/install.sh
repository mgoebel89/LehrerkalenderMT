#!/bin/bash
# Lehrerkalender MT im Container installieren oder aktualisieren (Ubuntu 24.04 / Debian 12). Als root aus dem Repo-Ordner:
#
#   git clone https://github.com/mgoebel89/LehrerkalenderMT /opt/lehrerkalender && bash /opt/lehrerkalender/deploy/install.sh
#
# Legt den Systembenutzer lehrerkalender an, Daten in /var/lib/lehrerkalender (Datenbank, Zertifikate, Sicherungen).
# Dienste: lehrerkalender (Webseite 80/443), lehrerkalender-tls.timer (Zertifikat), lehrerkalender-firewall (nur 22/80/443),
# lehrerkalender-update-pruefen.timer/.path und lehrerkalender-update-ausfuehren.path (Update aus dem Lehrerbereich),
# lehrerkalender-vpn-anfrage.path (VPN aus Admin > System), lehrerkalender-wiederherstellen.path (Sicherung einspielen).
# Befehle danach: lehrerkalender (Konsole, z.B. lehrerkalender einrichtungscode, lehrerkalender vpn status),
# lehrerkalender-update. Dazu /usr/local/bin/wireproxy (WireGuard je Lehrkraft fuer Paperless, app/tunnel.py).
#
# Betriebsart (bleibt bei Updates, die install.sh ohne Angaben aufrufen, wie sie ist):
#   install.sh                                         wie bisher eingestellt; beim ersten Mal: Schule
#   install.sh --schule                                Schulnetz: eigenes Zertifikat (CA), Ports 80/443, VPN moeglich
#   install.sh --internet <domain> <proxy-ip> [port]   im Internet hinter einem Proxy (wie TrackingDRS, siehe dort
#                                                      docs/ionos-server.md), z.B.
#                                                      install.sh --internet kalender.example.de 10.10.10.10 8080
#     Der Proxy macht HTTPS (Let's Encrypt) und leitet an http://<container>:<port> weiter (Vorgabe 8080). Nur er
#     kommt herein, Lehrkraefte brauchen den zweiten Faktor, kein eigenes Zertifikat, kein VPN, kein SSH.
#     Einstellungen in /etc/lehrerkalender/betrieb.env.
set -euo pipefail
ZIEL=/opt/lehrerkalender
DATEN=/var/lib/lehrerkalender
BETRIEB=/etc/lehrerkalender/betrieb.env
# WireGuard je Lehrkraft (Paperless im Heimnetz): wireproxy, feste Version mit Pruefsumme (https://github.com/whyvl/wireproxy)
WIREPROXY_VERSION=v1.1.3
WIREPROXY_SUMME_AMD64=e88c1d090740373fc606c1bafd81d9a5eadc642cce5667616e20e9d7a444f51c
WIREPROXY_SUMME_ARM64=370e00bd2167960d1ecd1c3c1439715bbaa94a0a110a2040468670c9af6021b6

cd "$(dirname "$(readlink -f "$0")")/.."
[ "$(pwd)" = "$ZIEL" ] || { echo "Bitte aus $ZIEL aufrufen (git clone ... $ZIEL)."; exit 1; }
[ "$(id -u)" = 0 ] || { echo "Bitte als root ausfuehren."; exit 1; }

case "${1:-}" in
  --internet)
    domain=$(echo "${2:-}" | tr 'A-Z' 'a-z'); proxy="${3:-}"; port="${4:-8080}"
    [[ $domain =~ ^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$ ]] \
      || { echo "Bitte die Adresse angeben, z.B. --internet kalender.example.de 10.10.10.10"; exit 1; }
    [ -n "$proxy" ] || { echo "Bitte die Adresse des Proxys angeben, z.B. 10.10.10.10"; exit 1; }
    for a in ${proxy//,/ }; do
      [[ $a =~ ^[0-9]{1,3}(\.[0-9]{1,3}){3}$ ]] || { echo "Proxy-Adresse $a ist keine IPv4-Adresse."; exit 1; }
    done
    [[ $port =~ ^[0-9]+$ ]] && [ "$port" -ge 1024 ] && [ "$port" -le 65535 ] || { echo "Port muss zwischen 1024 und 65535 liegen."; exit 1; }
    install -d -o root -g root -m 755 /etc/lehrerkalender
    printf 'LEHRERKALENDER_PROXY=%s\nLEHRERKALENDER_DOMAIN=%s\nLEHRERKALENDER_HTTP_PORT=%s\n' "$proxy" "$domain" "$port" > "$BETRIEB"
    chmod 644 "$BETRIEB"
    ;;
  --schule) rm -f "$BETRIEB" ;;
  "") ;;
  *) echo "Unbekannte Angabe: $1 (siehe Kopf von deploy/install.sh)"; exit 1 ;;
esac
INTERNET=""; PROXY=""; DOMAIN=""; PORT=""
if [ -s "$BETRIEB" ]; then
  PROXY=$(sed -n 's/^LEHRERKALENDER_PROXY=//p' "$BETRIEB"); DOMAIN=$(sed -n 's/^LEHRERKALENDER_DOMAIN=//p' "$BETRIEB")
  PORT=$(sed -n 's/^LEHRERKALENDER_HTTP_PORT=//p' "$BETRIEB"); [ -n "$PROXY" ] && INTERNET=1
fi

echo "==> Pakete"
fehlt=""
for befehl in python3 openssl nft git; do command -v "$befehl" >/dev/null || fehlt=1; done
[ -e /usr/share/zoneinfo/Europe/Berlin ] || fehlt=1
python3 -c 'import icalendar, recurring_ical_events' 2>/dev/null || fehlt=1   # Schulkalender-Abo (ICS)
python3 -c 'import reportlab, pypdf, PIL' 2>/dev/null || fehlt=1   # PDF (Formulare, Feedbackboegen, Protokolle)
python3 -c 'import cryptography' 2>/dev/null || fehlt=1   # Paperless-Zugaenge verschluesselt (Dokumente)
[ -e /usr/share/fonts/truetype/crosextra/Carlito-Regular.ttf ] || fehlt=1   # Papiertest-PDF (wie Calibri)
[ -e /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf ] || fehlt=1            # Sonderzeichen im Papiertest
if [ -n "$fehlt" ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -q >/dev/null
  apt-get install -y -q python3 openssl nftables git ca-certificates tzdata python3-icalendar \
    python3-recurring-ical-events python3-reportlab python3-pypdf python3-pil python3-cryptography \
    fonts-crosextra-carlito fonts-dejavu-core >/dev/null
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Lehrerkalender MT braucht Python 3.11 oder neuer."; exit 1; }

echo "==> WireGuard fuer Paperless (wireproxy $WIREPROXY_VERSION)"
wireproxy_einrichten() {
  local arch summe tmp
  case "$(uname -m)" in
    x86_64) arch=amd64; summe=$WIREPROXY_SUMME_AMD64 ;;
    aarch64) arch=arm64; summe=$WIREPROXY_SUMME_ARM64 ;;
    *) echo "    WireGuard: Prozessor $(uname -m) wird nicht unterstuetzt, uebersprungen"; return 0 ;;
  esac
  if [ -x /usr/local/bin/wireproxy ] && [ "$(cat /usr/local/lib/lehrerkalender/wireproxy.sha256 2>/dev/null)" = "$summe" ]; then
    echo "    WireGuard: bereit"; return 0
  fi
  tmp=$(mktemp -d)
  if python3 - "https://github.com/whyvl/wireproxy/releases/download/$WIREPROXY_VERSION/wireproxy_linux_$arch.tar.gz" \
      "$tmp/wireproxy.tar.gz" 2>/dev/null <<'LADEN'
import sys, urllib.request
with urllib.request.urlopen(sys.argv[1], timeout=120) as r, open(sys.argv[2], "wb") as f:
    f.write(r.read())
LADEN
  then
    if [ "$(sha256sum "$tmp/wireproxy.tar.gz" | cut -d' ' -f1)" = "$summe" ] && tar -xzf "$tmp/wireproxy.tar.gz" -C "$tmp" wireproxy; then
      install -o root -g root -m 755 "$tmp/wireproxy" /usr/local/bin/wireproxy
      install -d -o root -g root -m 755 /usr/local/lib/lehrerkalender
      echo "$summe" > /usr/local/lib/lehrerkalender/wireproxy.sha256
      echo "    WireGuard: wireproxy $WIREPROXY_VERSION installiert"
    else
      echo "    WireGuard: Pruefsumme stimmt nicht, nicht installiert (alles andere laeuft)"
    fi
  else
    echo "    WireGuard: Download fehlgeschlagen, alles andere laeuft (das naechste Update versucht es erneut)"
  fi
  rm -rf "$tmp"
}
wireproxy_einrichten

echo "==> Benutzer und Ordner"
id lehrerkalender >/dev/null 2>&1 || useradd --system --home-dir "$DATEN" --shell /usr/sbin/nologin lehrerkalender
install -d -o lehrerkalender -g lehrerkalender -m 750 "$DATEN" "$DATEN/update" "$DATEN/sicherungen" "$DATEN/vpn" "$DATEN/wiederherstellung"
install -d -o root -g root -m 755 /var/lib/lehrerkalender-update /var/lib/lehrerkalender-vpn /var/lib/lehrerkalender-wiederherstellung   # Ergebnisse von root, fuer den Webdienst nur lesbar
find "$DATEN" -maxdepth 1 -name 'lehrerkalender.sqlite*' -exec chmod 640 {} +
install -d -o root -g root -m 755 /etc/lehrerkalender
# der Code gehoert root: der Webdienst kann ihn nicht veraendern
chown -R root:root "$ZIEL"
chmod -R go-w "$ZIEL"

echo "==> Befehle, Dienste, Firewall"
install -o root -g root -m 755 deploy/tls.sh /usr/local/sbin/lehrerkalender-tls
install -o root -g root -m 755 deploy/update.sh /usr/local/sbin/lehrerkalender-update
install -o root -g root -m 755 deploy/selbstupdate.sh /usr/local/sbin/lehrerkalender-selbstupdate
install -o root -g root -m 755 deploy/vpn.sh /usr/local/sbin/lehrerkalender-vpn
install -o root -g root -m 755 deploy/wiederherstellen.sh /usr/local/sbin/lehrerkalender-wiederherstellen
install -o root -g root -m 755 deploy/lehrerkalender-cli.sh /usr/local/bin/lehrerkalender
if [ -n "$INTERNET" ]; then
  sed -e "s/@PROXY@/${PROXY//,/, }/" -e "s/@PORT@/$PORT/" deploy/firewall-internet.nft > /etc/lehrerkalender/firewall.nft
  chmod 644 /etc/lehrerkalender/firewall.nft
  UPDATE_EINHEITEN="lehrerkalender-update-pruefen.path lehrerkalender-update-pruefen.timer lehrerkalender-update-ausfuehren.path lehrerkalender-wiederherstellen.path"
  NUR_SCHULE="lehrerkalender-tls.timer lehrerkalender-vpn-anfrage.path"
  # ein VPN aus dem Schulbetrieb (z.B. mit einer Sicherung umgezogen) gibt es hier nicht
  systemctl disable --now wg-quick@wg0 2>/dev/null || true
else
  install -o root -g root -m 644 deploy/firewall.nft /etc/lehrerkalender/firewall.nft
  UPDATE_EINHEITEN="lehrerkalender-update-pruefen.path lehrerkalender-update-pruefen.timer lehrerkalender-update-ausfuehren.path lehrerkalender-vpn-anfrage.path lehrerkalender-wiederherstellen.path lehrerkalender-tls.timer"
  NUR_SCHULE=""
fi
for einheit in lehrerkalender.service lehrerkalender-tls.service lehrerkalender-tls.timer lehrerkalender-firewall.service \
    lehrerkalender-update-pruefen.service lehrerkalender-update-ausfuehren.service lehrerkalender-vpn-anfrage.service \
    lehrerkalender-wiederherstellen.service lehrerkalender-update-pruefen.path lehrerkalender-update-pruefen.timer \
    lehrerkalender-update-ausfuehren.path lehrerkalender-vpn-anfrage.path lehrerkalender-wiederherstellen.path; do
  install -o root -g root -m 644 "deploy/$einheit" "/etc/systemd/system/$einheit"
done
systemctl daemon-reload
[ -n "$INTERNET" ] || /usr/local/sbin/lehrerkalender-tls
# was es nur in der Schule gibt (eigenes Zertifikat, VPN), im Internet ausschalten
[ -z "$NUR_SCHULE" ] || systemctl disable -q --now $NUR_SCHULE 2>/dev/null || true
systemctl enable -q lehrerkalender-firewall.service lehrerkalender.service $UPDATE_EINHEITEN
systemctl restart lehrerkalender-firewall.service   # Regeln neu laden (auch nach einem Update)
systemctl start $UPDATE_EINHEITEN
systemctl restart lehrerkalender.service

for _ in $(seq 1 20); do
  systemctl is-active --quiet lehrerkalender.service && PORT="$PORT" python3 - 2>/dev/null <<'PRUEFEN' && break
import os, ssl, urllib.request
if os.environ.get("PORT"):   # im Internet: HTTP hinter dem Proxy
    urllib.request.urlopen("http://127.0.0.1:%s/api/status" % os.environ["PORT"], timeout=3).read()
else:
    kontext = ssl.create_default_context(cafile="/var/lib/lehrerkalender/tls/ca.crt")
    kontext.check_hostname = False
    urllib.request.urlopen("https://127.0.0.1/api/status", context=kontext, timeout=3).read()
PRUEFEN
  sleep 1
done
if ! systemctl is-active --quiet lehrerkalender.service; then
  journalctl -u lehrerkalender.service -n 30 --no-pager
  echo "Der Dienst lehrerkalender laeuft nicht (siehe oben)."
  exit 1
fi

# einmal nach einer neueren Version suchen (im Hintergrund, damit die Einstellungen gleich den Stand zeigen)
systemctl start --no-block lehrerkalender-update-pruefen.service

ip=$(hostname -I | awk '{print $1}')
code=$(/usr/local/bin/lehrerkalender einrichtungscode 2>/dev/null || true)
echo
if [ -n "$INTERNET" ]; then
  echo "Lehrerkalender MT laeuft hinter dem Proxy: https://$DOMAIN"
  echo "  Im Proxy (Nginx Proxy Manager) eintragen: $DOMAIN -> http://$ip:$PORT (mit Let's-Encrypt-Zertifikat, Force SSL)"
  echo "  Herein darf nur: $PROXY"
  basis="https://$DOMAIN"
else
  echo "Lehrerkalender MT laeuft: https://$ip"
  echo "  Stammzertifikat fuer die Lehrer-Geraete: http://$ip/ca.crt"
  basis="https://$ip"
fi
if [ -n "$code" ] && [ "${code#Die Einrichtung}" = "$code" ]; then
  echo "  Erstes Admin-Konto anlegen: $basis/einrichtung   Einrichtungscode: $code"
fi
