"""WireGuard je Lehrkraft (0.38.0): der Weg vom Lehrerkalender zum eigenen Paperless im Heimnetz.

Jede Lehrkraft kann (wenn der Admin es unter Admin › System erlaubt) eine WireGuard-Verbindung zu ihrem Heimnetz
hinterlegen, z. B. die Datei, die eine Fritzbox fuer "ein einzelnes Geraet" erzeugt. Der Lehrerkalender baut damit nur fuer
die Paperless-Aufrufe dieser Lehrkraft einen Tunnel auf.

Bauweise: je Lehrkraft ein eigener wireproxy-Prozess (https://github.com/whyvl/wireproxy, ISC-Lizenz; install.sh legt
ihn nach /usr/local/bin). wireproxy spricht WireGuard ganz im Benutzerraum: keine Root-Rechte, keine Netzschnittstelle im
Container, keine Routen. Er bietet nur auf 127.0.0.1 einen HTTP-Proxy (CONNECT) mit Zufallspasswort an; der
Lehrerkalender schickt die Paperless-Aufrufe dieser Lehrkraft durch genau diesen Proxy. Damit duerfen zwei Lehrkraefte
dasselbe Heimnetz haben (viele Fritzboxen: 192.168.178.0/24), und aus dem Heimnetz kommt niemand in den Container: der
Tunnel nimmt nichts an (kein TCPServerTunnel), er waehlt nur hinaus.

Die Konfiguration wird nie unveraendert an wireproxy gegeben: einlesen() nimmt aus der Datei nur die bekannten Werte
(Schluessel, Adressen, DNS, MTU, Gegenstelle), _config() schreibt daraus eine neue. Gespeichert wird sie zusammen mit
Adresse und Token von Paperless (verschluesselt, siehe app/paperless.py). Die Datei fuer wireproxy liegt nur waehrend des
Starts im Datenordner (tunnel/, nur fuer den Dienst lesbar) und wird danach geloescht.

Ein Tunnel startet beim ersten Paperless-Aufruf und endet nach LEERLAUF_S ohne Aufruf, bei geaenderter Konfiguration,
beim Trennen und wenn der Admin die Funktion ausschaltet.
"""
import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import urllib.request

from . import db

WIREPROXY = os.environ.get("LEHRERKALENDER_WIREPROXY", "/usr/local/bin/wireproxy")
BEFEHL = None            # Tests: [python, Attrappe] statt WIREPROXY
EINSTELLUNG = "paperless_wireguard"
LEERLAUF_S = 15 * 60
START_S = 8
MAX_TEXT = 8192
KEEPALIVE = 25           # haelt die Verbindung durch NAT offen, wenn die Datei nichts sagt


class TunnelFehler(Exception):
    def __init__(self, meldung, status=400):
        super().__init__(meldung)
        self.status = status


# --- Erlaubnis (Admin › System) ---

def erlaubt(con):
    return db.einstellung(con, EINSTELLUNG, "0") == "1"


def erlauben(con, an):
    db.einstellung_setzen(con, EINSTELLUNG, "1" if an else "0")
    if not an:
        alle_beenden()


# --- Konfiguration lesen ---

def _schluessel(wert, name):
    try:
        roh = base64.b64decode(wert or "", validate=True)
    except (ValueError, TypeError):
        roh = b""
    if len(roh) != 32:
        raise TunnelFehler("%s in der WireGuard-Datei sieht nicht richtig aus (44 Zeichen, endet auf =)." % name)
    return wert


def _liste(wert):
    return [t.strip() for t in (wert or "").split(",") if t.strip()]


def _netze(werte, name, als_adresse=False):
    aus = []
    for w in werte:
        try:
            netz = ipaddress.ip_interface(w) if als_adresse else ipaddress.ip_network(w, strict=False)
        except ValueError:
            raise TunnelFehler("%s in der WireGuard-Datei: „%s“ ist keine gültige Adresse." % (name, w[:60]))
        aus.append(str(netz))
    return aus


def _endpunkt(wert):
    wert = (wert or "").strip()
    treffer = re.fullmatch(r"\[([0-9A-Fa-f:.]{2,45})\]:(\d{1,5})|([A-Za-z0-9.-]{1,253}):(\d{1,5})", wert)
    if not treffer:
        raise TunnelFehler("Endpoint in der WireGuard-Datei fehlt oder ist ungültig (Adresse:Port, z. B. "
                           "abcdef.myfritz.net:51820).")
    host = treffer.group(1) or treffer.group(3)
    port = int(treffer.group(2) or treffer.group(4))
    if treffer.group(1):
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            raise TunnelFehler("Endpoint in der WireGuard-Datei: „%s“ ist keine gültige IPv6-Adresse." % host)
    if not 1 <= port <= 65535:
        raise TunnelFehler("Endpoint in der WireGuard-Datei: Port %d gibt es nicht." % port)
    return wert


def einlesen(text):
    """WireGuard-Datei (wg-quick-Format, z. B. aus der Fritzbox) -> dict mit den Werten, die der Tunnel braucht.
    Alles andere (PostUp, Table, ListenPort, ...) wird nicht uebernommen."""
    if not isinstance(text, str) or not text.strip():
        raise TunnelFehler("Bitte die WireGuard-Datei auswählen oder ihren Inhalt einfügen.")
    if len(text) > MAX_TEXT:
        raise TunnelFehler("Die WireGuard-Datei ist zu groß.")
    teile, abschnitt = {"interface": [], "peer": []}, None
    for zeile in text.splitlines():
        zeile = zeile.split("#", 1)[0].strip()
        if not zeile:
            continue
        kopf = re.fullmatch(r"\[\s*([A-Za-z]+)\s*\]", zeile)
        if kopf:
            abschnitt = kopf.group(1).lower()
            if abschnitt in teile:
                teile[abschnitt].append({})
            continue
        name, gleich, wert = zeile.partition("=")
        if not gleich or abschnitt not in teile or not teile[abschnitt]:
            continue
        name = name.strip().lower()
        wert = wert.strip()
        alt = teile[abschnitt][-1].get(name)
        teile[abschnitt][-1][name] = alt + "," + wert if alt and name in ("address", "dns", "allowedips") else wert
    if len(teile["interface"]) != 1 or len(teile["peer"]) != 1:
        raise TunnelFehler("Die WireGuard-Datei braucht genau einen Abschnitt [Interface] und einen [Peer] "
                           "(die Datei, die der Router für ein einzelnes Gerät erzeugt).")
    i, p = teile["interface"][0], teile["peer"][0]
    adressen = _netze(_liste(i.get("address")), "Address", als_adresse=True)
    if not adressen:
        raise TunnelFehler("In der WireGuard-Datei fehlt die eigene Adresse (Address unter [Interface]).")
    dns = []
    for w in _liste(i.get("dns")):   # wg-quick erlaubt hier auch Suchdomains (fritz.box): die bleiben weg
        try:
            dns.append(str(ipaddress.ip_address(w)))
        except ValueError:
            pass
    mtu = None
    if i.get("mtu"):
        try:
            mtu = int(i["mtu"])
        except ValueError:
            mtu = 0
        if not 1280 <= mtu <= 1500:
            raise TunnelFehler("MTU in der WireGuard-Datei muss zwischen 1280 und 1500 liegen.")
    keepalive = KEEPALIVE
    if p.get("persistentkeepalive"):
        if p["persistentkeepalive"].lower() == "off":
            keepalive = 0
        else:
            try:
                keepalive = int(p["persistentkeepalive"])
            except ValueError:
                keepalive = -1
            if not 0 <= keepalive <= 65535:
                raise TunnelFehler("PersistentKeepalive in der WireGuard-Datei ist ungültig.")
    return {
        "privat": _schluessel(i.get("privatekey"), "PrivateKey"),
        "adressen": adressen,
        "dns": dns,
        "mtu": mtu,
        "gegenstelle": _schluessel(p.get("publickey"), "PublicKey"),
        "psk": _schluessel(p["presharedkey"], "PresharedKey") if p.get("presharedkey") else "",
        "endpoint": _endpunkt(p.get("endpoint")),
        "erlaubt": _netze(_liste(p.get("allowedips")) or ["0.0.0.0/0"], "AllowedIPs"),
        "keepalive": keepalive,
    }


def pruefen(t):
    """Gespeicherte Konfiguration (aus der Datenbank) noch einmal pruefen, z. B. nach einer Sicherung von anderswo."""
    if not isinstance(t, dict):
        raise TunnelFehler("Die WireGuard-Verbindung ist beschädigt. Bitte die Datei neu hochladen.")
    text = "[Interface]\nPrivateKey=%s\nAddress=%s\n%s%s[Peer]\nPublicKey=%s\n%sEndpoint=%s\nAllowedIPs=%s\nPersistentKeepalive=%s\n" % (
        t.get("privat"), ",".join(t.get("adressen") or []), "DNS=%s\n" % ",".join(t["dns"]) if t.get("dns") else "",
        "MTU=%s\n" % t["mtu"] if t.get("mtu") else "", t.get("gegenstelle"),
        "PresharedKey=%s\n" % t["psk"] if t.get("psk") else "", t.get("endpoint"), ",".join(t.get("erlaubt") or []),
        t.get("keepalive", KEEPALIVE))
    return einlesen(text)


def sicht(t):
    """Fuer die Oberflaeche: ohne Schluessel."""
    if not t:
        return None
    return {"endpoint": t["endpoint"], "adressen": t["adressen"], "erlaubt": t["erlaubt"], "dns": t["dns"],
            "gegenstelle": t["gegenstelle"][:8] + "…", "psk": bool(t.get("psk"))}


def _config(t, port, nutzer, passwort):
    zeilen = ["[Interface]", "PrivateKey = " + t["privat"], "Address = " + ", ".join(t["adressen"])]
    if t["dns"]:
        zeilen.append("DNS = " + ", ".join(t["dns"]))
    if t.get("mtu"):
        zeilen.append("MTU = %d" % t["mtu"])
    zeilen += ["", "[Peer]", "PublicKey = " + t["gegenstelle"]]
    if t.get("psk"):
        zeilen.append("PresharedKey = " + t["psk"])
    zeilen += ["Endpoint = " + t["endpoint"], "AllowedIPs = " + ", ".join(t["erlaubt"])]
    if t.get("keepalive"):
        zeilen.append("PersistentKeepalive = %d" % t["keepalive"])
    zeilen += ["", "[http]", "BindAddress = 127.0.0.1:%d" % port, "Username = " + nutzer, "Password = " + passwort, ""]
    return "\n".join(zeilen)


# --- Prozesse ---

class _Lauf:
    def __init__(self, prozess, port, info, nutzer, passwort, kennung, endpoint):
        self.prozess, self.port, self.info = prozess, port, info
        self.nutzer, self.passwort, self.kennung, self.endpoint = nutzer, passwort, kennung, endpoint
        self.zuletzt = time.time()
        self.gestartet = time.time()


_LAEUFE = {}
_SPERRE = threading.Lock()
_AUFRAEUMER = []


def _freier_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _befehl():
    return list(BEFEHL) if BEFEHL else [WIREPROXY]


def vorhanden():
    return bool(BEFEHL) or os.access(WIREPROXY, os.X_OK)


def _kennung(t):
    return hashlib.sha256(json.dumps(t, sort_keys=True).encode()).hexdigest()


def _stoppen(lauf):
    if lauf.prozess.poll() is None:
        lauf.prozess.terminate()
        try:
            lauf.prozess.wait(3)
        except subprocess.TimeoutExpired:
            lauf.prozess.kill()
            lauf.prozess.wait(3)


def _log_ende(pfad):
    try:
        with open(pfad, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 2000))
            zeilen = [z.strip() for z in f.read().decode("utf-8", "replace").splitlines() if z.strip()]
    except OSError:
        return ""
    return zeilen[-1][:200] if zeilen else ""


def _starten(lid, t, daten_dir, kennung):
    if not vorhanden():
        raise TunnelFehler("WireGuard ist im Container noch nicht eingerichtet (wireproxy fehlt). Der Admin kann es mit "
                           "„Jetzt aktualisieren“ unter Admin › System nachholen.", 500)
    ordner = os.path.join(daten_dir, "tunnel")
    os.makedirs(ordner, mode=0o700, exist_ok=True)
    port, info = _freier_port(), _freier_port()
    nutzer, passwort = "lk%d" % lid, secrets.token_urlsafe(18)
    pfad = os.path.join(ordner, "%d.conf" % lid)
    log = os.path.join(ordner, "%d.log" % lid)
    try:
        os.unlink(pfad)
    except FileNotFoundError:
        pass
    fd = os.open(pfad, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(_config(t, port, nutzer, passwort))
    try:
        with open(log, "wb") as ausgabe:
            prozess = subprocess.Popen(_befehl() + ["-c", pfad, "-i", "127.0.0.1:%d" % info], stdin=subprocess.DEVNULL,
                                       stdout=ausgabe, stderr=subprocess.STDOUT, start_new_session=True)
        ende = time.time() + START_S
        while True:
            if prozess.poll() is not None:
                grund = _log_ende(log)
                raise TunnelFehler("WireGuard startet nicht%s. Bitte die WireGuard-Datei prüfen." % (": " + grund if grund else ""), 502)
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.5).close()
                break
            except OSError:
                if time.time() > ende:
                    prozess.kill()
                    raise TunnelFehler("WireGuard startet nicht (keine Antwort nach %d s)." % START_S, 502)
                time.sleep(0.1)
    finally:
        try:
            os.unlink(pfad)   # der Schluessel liegt nur waehrend des Starts als Datei herum
        except FileNotFoundError:
            pass
    return _Lauf(prozess, port, info, nutzer, passwort, kennung, t["endpoint"])


def aufraeumen_einmal():
    """Tunnel ohne Aufruf seit LEERLAUF_S (und abgestuerzte) beenden."""
    with _SPERRE:
        grenze = time.time() - LEERLAUF_S
        for lid, lauf in list(_LAEUFE.items()):
            if lauf.zuletzt < grenze or lauf.prozess.poll() is not None:
                _stoppen(lauf)
                del _LAEUFE[lid]


def _aufraeumen():
    while True:
        time.sleep(60)
        aufraeumen_einmal()


def proxy(lid, t, daten_dir):
    """Proxy fuer die Paperless-Aufrufe dieser Lehrkraft: (port, nutzer, passwort). Startet den Tunnel bei Bedarf."""
    kennung = _kennung(t)
    with _SPERRE:
        lauf = _LAEUFE.get(lid)
        if lauf and (lauf.prozess.poll() is not None or lauf.kennung != kennung):
            _stoppen(lauf)
            lauf = None
            del _LAEUFE[lid]
        if lauf is None:
            lauf = _starten(lid, t, daten_dir, kennung)
            _LAEUFE[lid] = lauf
            if not _AUFRAEUMER:
                faden = threading.Thread(target=_aufraeumen, daemon=True)
                faden.start()
                _AUFRAEUMER.append(faden)
        lauf.zuletzt = time.time()
        return lauf.port, lauf.nutzer, lauf.passwort


def zustand(lid):
    """Laeuft der Tunnel, und wann war der letzte Handshake mit der Gegenstelle? (aus wireproxy /metrics)"""
    with _SPERRE:
        lauf = _LAEUFE.get(lid)
        if lauf is None or lauf.prozess.poll() is not None:
            return {"laeuft": False}
        info, gestartet = lauf.info, lauf.gestartet
    aus = {"laeuft": True, "seit_s": int(time.time() - gestartet), "handshake_vor_s": None}
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                "http://127.0.0.1:%d/metrics" % info, timeout=1) as r:
            text = r.read(65536).decode("utf-8", "replace")
    except (OSError, ValueError):
        return aus
    treffer = re.findall(r"last_handshake_time_sec=(\d+)", text)
    zeit = max((int(x) for x in treffer), default=0)
    if zeit:
        aus["handshake_vor_s"] = max(0, int(time.time()) - zeit)
    return aus


def beenden(lid):
    with _SPERRE:
        lauf = _LAEUFE.pop(lid, None)
    if lauf:
        _stoppen(lauf)


def alle_beenden():
    with _SPERRE:
        laeufe = list(_LAEUFE.values())
        _LAEUFE.clear()
    for lauf in laeufe:
        _stoppen(lauf)


# --- HTTP durch den Tunnel ---

def _basis(nutzer, passwort):
    return "Basic " + base64.b64encode(("%s:%s" % (nutzer, passwort)).encode()).decode("ascii")


class _HttpDurchTunnel(urllib.request.HTTPHandler):
    """http://... ueber CONNECT (wireproxy reicht ohne CONNECT nur GET weiter, Paperless braucht auch POST/PATCH)."""

    def __init__(self, zugang):
        super().__init__()
        self.zugang = zugang

    def http_open(self, req):
        return self.do_open(self._verbindung, req)

    def _verbindung(self, host, timeout=None, **_mehr):
        import http.client
        port, nutzer, passwort = self.zugang
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
        c.set_tunnel(host, headers={"Proxy-Authorization": _basis(nutzer, passwort)})
        return c


class _HttpsDurchTunnel(urllib.request.HTTPSHandler):
    def __init__(self, zugang):
        super().__init__()
        self.zugang = zugang

    def https_open(self, req):
        return self.do_open(self._verbindung, req, context=self._context)

    def _verbindung(self, host, timeout=None, context=None, **_mehr):
        import http.client
        port, nutzer, passwort = self.zugang
        c = http.client.HTTPSConnection("127.0.0.1", port, timeout=timeout, context=context)
        c.set_tunnel(host, headers={"Proxy-Authorization": _basis(nutzer, passwort)})   # TLS danach mit dem Namen von Paperless
        return c


def oeffner(zugang):
    """urllib-Opener, der alles durch den Tunnel schickt (keine Proxys aus der Umgebung)."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _HttpDurchTunnel(zugang), _HttpsDurchTunnel(zugang))
