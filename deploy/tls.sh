#!/bin/bash
# HTTPS: eigene kleine Zertifizierungsstelle (CA) im Container und das Zertifikat der Webseite. Laeuft als root
# (install.sh legt es als /usr/local/sbin/lehrerkalender-tls ab; der Webdienst ruft es vor jedem Start auf, ein Timer
# jede Woche).
#
#   lehrerkalender-tls              CA anlegen, falls noch keine da ist; Webseiten-Zertifikat erneuern, wenn es fehlt,
#                                in weniger als 30 Tagen ablaeuft oder eine IP-Adresse des Containers nicht enthaelt
#   lehrerkalender-tls --neustart   dasselbe, und bei einem neuen Zertifikat den Webdienst neu starten (Timer)
#
# Die CA darf nur Zertifikate fuer das /16-Netz des Containers und seinen Namen ausstellen (Namensbeschraenkung).
# Wer ihr Stammzertifikat auf einem Geraet installiert, vertraut ihr also nur dafuer, nicht fuer fremde Webseiten -
# auch dann nicht, wenn jemand den Container uebernimmt. Die Adresse im VPN (wg0) zaehlt nicht mit. Weitere
# Adressen (z.B. die VPN-Adresse, falls gewuenscht) per
# LEHRERKALENDER_TLS_IPS="192.168.7.2 10.8.0.20" oder Datei /etc/lehrerkalender/tls-ips (eine Adresse je Zeile).
#
# Dateien in /var/lib/lehrerkalender/tls (Ordner root:lehrerkalender 750):
#   ca.key      Schluessel der CA          root 600 (verlaesst den Container nie)
#   ca.crt      Stammzertifikat der CA     644      (Download: http://<container>/ca.crt)
#   server.key  Schluessel der Webseite    root:lehrerkalender 640
#   server.crt  Zertifikat der Webseite    644      (397 Tage, wird vorher erneuert)
set -euo pipefail
# im Internet (install.sh --internet) macht der Proxy HTTPS: kein eigenes Zertifikat
if grep -qs '^LEHRERKALENDER_PROXY=.' /etc/lehrerkalender/betrieb.env; then exit 0; fi
DIR="${TLS_DIR:-/var/lib/lehrerkalender/tls}"
NAME="$(hostname -s)"
NEUSTART=""
[ "${1:-}" = "--neustart" ] && NEUSTART=1

install -d -o root -g lehrerkalender -m 750 "$DIR"
cd "$DIR"

extra=""
[ -r /etc/lehrerkalender/tls-ips ] && extra=$(grep -v '^#' /etc/lehrerkalender/tls-ips || true)
# Adressen des Containers ohne das VPN (wg0): die VPN-Adresse kommt nur ueber tls-ips hinein (lehrerkalender vpn
# einrichten --zertifikat), sonst entstuende beim ersten Start mit VPN still eine neue CA
eigene=$(ip -4 -o addr show scope global 2>/dev/null | awk '$2 != "wg0" {split($4, a, "/"); print a[1]}' || true)
[ -n "$eigene" ] || eigene=$(hostname -I)
ips=$(echo "${LEHRERKALENDER_TLS_IPS:-$eigene $extra}" | tr ' ' '\n' | grep -E '^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$' \
  | grep -v '^127\.' | sort -u || true)
[ -n "$ips" ] || { echo "lehrerkalender-tls: keine IPv4-Adresse gefunden" >&2; exit 1; }

# Container in ein anderes Netz umgezogen? Die alte CA darf dafuer nicht ausstellen: sichern und neu anlegen.
if [ -s ca.crt ]; then
  erlaubt_alt=$(openssl x509 -in ca.crt -noout -ext nameConstraints 2>/dev/null || true)
  for ip in $ips; do
    if ! printf '%s\n' "$erlaubt_alt" | grep -qF "IP:${ip%.*.*}.0.0/255.255.0.0"; then
      alt="ca-alt-$(date +%Y%m%d-%H%M%S)"
      mv ca.crt "$alt.crt"; mv ca.key "$alt.key"
      echo "lehrerkalender-tls: Adresse $ip liegt ausserhalb der bisherigen CA, alte CA gesichert als $alt.*;" \
           "die Geraete muessen das neue Stammzertifikat installieren"
      break
    fi
  done
fi

if [ ! -s ca.key ] || [ ! -s ca.crt ]; then
  netze=$(for ip in $ips; do echo "${ip%.*.*}.0.0"; done | sort -u)
  erlaubt="permitted;DNS:$NAME,permitted;DNS:$NAME.local"
  for n in $netze; do erlaubt="$erlaubt,permitted;IP:$n/255.255.0.0"; done
  ( umask 077; openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out ca.key 2>/dev/null )
  openssl req -x509 -new -key ca.key -sha256 -days 3650 -out ca.crt \
    -subj "/O=LehrerkalenderMT/CN=LehrerkalenderMT $NAME" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -addext "nameConstraints=critical,$erlaubt"
  chmod 600 ca.key; chmod 644 ca.crt
  rm -f server.crt
  echo "lehrerkalender-tls: neue Zertifizierungsstelle (erlaubt: $erlaubt)"
fi

erneuern=""
if [ ! -s server.key ] || [ ! -s server.crt ]; then
  erneuern="fehlt"
elif ! openssl x509 -in server.crt -noout -checkend $((30 * 86400)) >/dev/null; then
  erneuern="laeuft bald ab"
elif ! openssl verify -CAfile ca.crt server.crt >/dev/null 2>&1; then
  erneuern="passt nicht zur CA"
else
  for ip in $ips; do
    openssl x509 -in server.crt -noout -ext subjectAltName 2>/dev/null | grep -qE "IP Address:${ip//./\\.}(,|$)" \
      || erneuern="neue IP $ip"
  done
fi

if [ -n "$erneuern" ]; then
  san="DNS:$NAME,DNS:$NAME.local"
  for ip in $ips; do san="$san,IP:$ip"; done
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  ( umask 077; openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$tmp/server.key" 2>/dev/null )
  openssl req -new -key "$tmp/server.key" -subj "/O=LehrerkalenderMT/CN=$NAME" -out "$tmp/server.csr"
  printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\nsubjectAltName=%s\n' \
    "$san" > "$tmp/ext.cnf"
  openssl x509 -req -in "$tmp/server.csr" -CA ca.crt -CAkey ca.key -CAcreateserial -sha256 -days 397 \
    -extfile "$tmp/ext.cnf" -out "$tmp/server.crt" 2>/dev/null
  openssl verify -CAfile ca.crt "$tmp/server.crt" >/dev/null
  install -o root -g lehrerkalender -m 640 "$tmp/server.key" server.key
  install -o root -g root -m 644 "$tmp/server.crt" server.crt
  echo "lehrerkalender-tls: Zertifikat der Webseite neu ($erneuern): $san"
  if [ -n "$NEUSTART" ]; then
    systemctl try-restart lehrerkalender.service
  fi
fi
