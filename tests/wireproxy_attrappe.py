"""wireproxy-Attrappe fuer die Tests von app/tunnel.py (kein echtes WireGuard).

  python tests/wireproxy_attrappe.py -c <config> -i 127.0.0.1:<port>

Liest aus der Konfiguration [http] BindAddress, Username, Password und Endpoint und bietet dort wie wireproxy einen
HTTP-Proxy an, der nur CONNECT (und GET) kann. Statt durch einen Tunnel verbindet er direkt mit dem Ziel. Endpoint
"unerreichbar.example:51820" spielt einen Router, der nicht antwortet: kein Handshake, CONNECT schlaegt fehl.
/metrics auf der Info-Adresse liefert last_handshake_time_sec wie wireproxy.
Kopiert die gelesene Konfiguration nach <config>.gelesen, damit Tests sie pruefen koennen.
"""
import base64
import re
import shutil
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def lesen(pfad):
    werte, abschnitt = {}, ""
    with open(pfad) as f:
        for zeile in f:
            zeile = zeile.strip()
            if zeile.startswith("["):
                abschnitt = zeile.strip("[]").lower()
            elif "=" in zeile:
                name, _, wert = zeile.partition("=")
                werte[abschnitt + "." + name.strip().lower()] = wert.strip()
    return werte


def main():
    argumente = sys.argv[1:]
    pfad = argumente[argumente.index("-c") + 1]
    info = argumente[argumente.index("-i") + 1]
    shutil.copy(pfad, pfad + ".gelesen")
    w = lesen(pfad)
    tot = w.get("peer.endpoint", "").startswith("unerreichbar.")
    erwartet = "Basic " + base64.b64encode(("%s:%s" % (w["http.username"], w["http.password"])).encode()).decode()
    start = int(time.time())

    def weiterleiten(a, b):
        try:
            while True:
                teil = a.recv(65536)
                if not teil:
                    break
                b.sendall(teil)
        except OSError:
            pass
        finally:
            for s in (a, b):
                try:
                    s.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    class Proxy(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_CONNECT(self):
            if self.headers.get("Proxy-Authorization") != erwartet:
                self.send_response(407)
                self.end_headers()
                return
            if tot:
                self.close_connection = True   # wie wireproxy: Verbindung zu, keine Antwort
                return
            host, _, port = self.path.rpartition(":")
            try:
                ziel = socket.create_connection((host.strip("[]"), int(port)), timeout=5)
            except OSError:
                self.close_connection = True
                return
            self.wfile.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            self.wfile.flush()
            t = threading.Thread(target=weiterleiten, args=(ziel, self.connection), daemon=True)
            t.start()
            weiterleiten(self.connection, ziel)
            t.join(5)
            self.close_connection = True

        def do_POST(self):   # wireproxy kann ohne CONNECT nur GET
            self.send_response(405)
            self.end_headers()

    class Info(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            text = ("public_key=abc\nlast_handshake_time_sec=%d\nlast_handshake_time_nsec=0\n" % (0 if tot else start)).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(text)))
            self.end_headers()
            self.wfile.write(text)

    host, port = w["http.bindaddress"].rsplit(":", 1)
    ihost, iport = info.rsplit(":", 1)
    i = ThreadingHTTPServer((ihost, int(iport)), Info)
    threading.Thread(target=i.serve_forever, daemon=True).start()
    p = ThreadingHTTPServer((host, int(port)), Proxy)
    p.daemon_threads = True
    print("attrappe bereit auf %s" % w["http.bindaddress"], flush=True)
    p.serve_forever()


if __name__ == "__main__":
    main()
