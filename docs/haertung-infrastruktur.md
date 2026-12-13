# Härtung: Infrastruktur-Schritte (Nginx Proxy Manager / DNS)

Aus einem Sicherheitstest von `mechatronik-drs.de` am 2026-12-13. Die **App-seitige** Härtung ist im Code
umgesetzt (strenge Security-Header inkl. CSP, `Referrer-Policy: no-referrer`, 2FA, einzelner HSTS-Header mit
2 Jahren). Die folgenden Punkte liegen in der **Infrastruktur** (Nginx Proxy Manager, kurz NPM, und DNS) und
sind **nicht** Teil dieses Repos — sie werden im NPM-Admin bzw. beim DNS vorgenommen.

> Hinweis: Der Punkt „Team-Token im Log maskieren" betrifft nur die TrackingDRS-App (Team-Links `/t/<token>`
> in der Adresse). Der Lehrerkalender meldet sich per Cookie/2FA an und hat keine Token-Pfade in der URL.

---

## 1. Doppelten HSTS-Header vermeiden

Die App sendet seit dieser Änderung genau **einen** Header:
`Strict-Transport-Security: max-age=63072000`. Der NPM-Proxy darf **keinen** zweiten HSTS-Header hinzufügen,
sonst entsteht ein Duplikat (zwei `Strict-Transport-Security`-Zeilen; Browser nehmen dann nur die erste).

**Im Proxy Host `kalender.mechatronik-drs.de` → Details/SSL:** Schalter **„HSTS Enabled" ausschalten**
(und „HSTS Subdomains", falls aktiv). Wird HSTS per *Advanced → Custom Nginx Configuration* gesetzt, die
`add_header Strict-Transport-Security …`-Zeile entfernen.

Kontrolle:

```bash
curl -sSI https://kalender.mechatronik-drs.de/ | grep -i strict-transport
# erwartet: genau EINE Zeile, max-age=63072000
```

> `preload` wurde bewusst nicht in die App aufgenommen: eine schwer umkehrbare Selbstverpflichtung
> (HTTPS auf allen Subdomains + Eintrag in die Preload-Liste). Erst einrichten, wenn gewünscht.

---

## 2. Hauptdomain `mechatronik-drs.de` konfigurieren (geteilt, nur einmal nötig)

Betrifft die gesamte Domain, nicht nur den Lehrerkalender. Aktuell zeigt die Apex über HTTP die
NPM-Default-Seite, HTTPS hat kein Zertifikat (`unrecognized_name`), es gibt keinen HTTP→HTTPS-Redirect.

**Redirect Host in NPM anlegen:**

- NPM → **Hosts → Redirection Hosts → Add Redirection Host**
  - Domain Names: `mechatronik-drs.de` (optional `www.mechatronik-drs.de`)
  - Scheme: `https`, Forward Domain: eine echte Landingpage **oder** z. B. `kalender.mechatronik-drs.de`
  - HTTP Code: `301`
  - Reiter **SSL**: Let's-Encrypt-Zertifikat für die Apex, **Force SSL** + **HTTP/2** aktiv
- Damit verschwindet die Default-Seite, HTTPS funktioniert, HTTP wird auf HTTPS gezwungen.

**DNS:** `mechatronik-drs.de` (A/AAAA) muss auf dieselbe Proxy-IP wie die Subdomains zeigen, damit die
Let's-Encrypt-Challenge durchläuft.

Kontrolle:

```bash
curl -sSI http://mechatronik-drs.de/   | grep -iE "location|http/"
curl -sSI https://mechatronik-drs.de/  | grep -iE "location|http/"
```

---

Alle NPM-Schritte sind reversibel (Schalter zurück / Redirect Host löschen). Die App-Änderung betrifft nur den
HSTS-Wert und berührt keine Daten oder Migrationen.
