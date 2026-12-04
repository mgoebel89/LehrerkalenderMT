"""Fotos aus einer Fotoliste (PDF) uebernehmen (0.30.0).

Kolleginnen und Kollegen geben oft nicht einzelne Fotos weiter, sondern eine Fotoliste als PDF (z. B. aus einem
Schulprogramm). Der Server holt die Bilder heraus, sucht zu jedem Bild den Namen, der in der Naehe steht (darunter,
daneben oder darueber), und schlaegt den passenden Schueler der Klasse vor. Die Lehrkraft prueft die Zuordnung in
einer Vorschau und uebernimmt dann alle auf einmal (fotos.setzen je Schueler).

Ablauf ohne Zwischenspeicher: analysieren() liefert je Bild schon das fertige Foto (Hochformat 4:5, 400 x 500 JPEG,
als data-URL) und den Vorschlag; uebernehmen() bekommt die bestaetigten Paare {schueler_id, bild} zurueck.

Uebersprungen werden kleine Bilder (Logos, Symbole), sehr breite oder sehr hohe Bilder und Bilder, die auf einer Seite
mehrfach vorkommen (Platzhalter "kein Foto"). Braucht pypdf und Pillow (Paketquellen: python3-pypdf, python3-pil).
"""
import base64
import io
import re

from . import fotos, schuelerliste

MAX_PDF = 12 * 1024 * 1024
MAX_SEITEN = 40
MAX_BILDER = 200
MIN_KANTE = 30.0                 # kleinste Breite/Hoehe auf der Seite in pt (darunter: Symbol, Logo-Rest)
SEITENVERHAELTNIS = (0.45, 1.6)  # Breite/Hoehe eines Fotos (Hochformat bis leicht quer)
AUS_B, AUS_H = 400, 500


class ImportFehler(Exception):
    """Fehler mit einer Meldung, die direkt in der Oberflaeche erscheinen darf."""


def _bibliotheken():
    try:
        import pypdf
        from PIL import Image
        return pypdf, Image
    except ImportError:
        raise ImportFehler("Für den Foto-Import fehlen auf dem Server die Pakete python3-pypdf bzw. python3-pil (Admin: Update ausführen).")


def _pdf_bytes(daten):
    if isinstance(daten, bytes):
        roh = daten
    else:
        m = re.fullmatch(r"data:[a-z/+.-]*;base64,([A-Za-z0-9+/=\s]+)", daten or "")
        if not m:
            raise ImportFehler("Bitte eine PDF-Datei wählen.")
        roh = base64.b64decode(m.group(1))
    if not roh.startswith(b"%PDF"):
        raise ImportFehler("Das ist keine PDF-Datei.")
    if len(roh) > MAX_PDF:
        raise ImportFehler("Die Datei ist zu groß (höchstens %d MB)." % (MAX_PDF // 1024 // 1024))
    return roh


# --- Bilder und Texte einer Seite mit ihrer Lage ---

def _mal(a, b):
    """Matrix-Produkt a x b fuer PDF-Matrizen [a b c d e f]."""
    return [a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5]]


def _bilder_der_seite(pypdf, seite):
    """[{schluessel, ref, box: (x0, y0, x1, y1)}] fuer jedes gezeichnete Bild (auch in Form-XObjects)."""
    from pypdf.generic import ContentStream
    gefunden = []

    def gehe(inhalt, ressourcen, ctm, pfad, tiefe):
        if tiefe > 4 or inhalt is None:
            return
        xobjekte = ressourcen.get("/XObject") if ressourcen else None
        xobjekte = xobjekte.get_object() if xobjekte is not None else {}
        stapel = []
        try:
            ops = ContentStream(inhalt, seite.pdf).operations
        except Exception:
            return
        for operanden, op in ops:
            if op == b"q":
                stapel.append(ctm)
            elif op == b"Q":
                ctm = stapel.pop() if stapel else ctm
            elif op == b"cm" and len(operanden) == 6:
                ctm = _mal([float(x) for x in operanden], ctm)
            elif op == b"Do" and operanden:
                name = operanden[0]
                if name not in xobjekte:
                    continue
                roh = xobjekte.raw_get(name) if hasattr(xobjekte, "raw_get") else xobjekte[name]
                ref = (roh.idnum, roh.generation) if hasattr(roh, "idnum") else (str(pfad), name)
                x = roh.get_object()
                art = x.get("/Subtype")
                if art == "/Image":
                    ecken = [(ctm[4], ctm[5]), (ctm[0] + ctm[4], ctm[1] + ctm[5]), (ctm[2] + ctm[4], ctm[3] + ctm[5]),
                             (ctm[0] + ctm[2] + ctm[4], ctm[1] + ctm[3] + ctm[5])]
                    xs, ys = [e[0] for e in ecken], [e[1] for e in ecken]
                    gefunden.append({"schluessel": pfad + [name], "ref": ref, "box": (min(xs), min(ys), max(xs), max(ys))})
                elif art == "/Form":
                    matrix = [float(v) for v in x.get("/Matrix", [1, 0, 0, 1, 0, 0])]
                    gehe(x, x.get("/Resources") or ressourcen, _mal(matrix, ctm), pfad + [name], tiefe + 1)

    gehe(seite.get_contents(), seite.get("/Resources").get_object() if seite.get("/Resources") else None,
         [1, 0, 0, 1, 0, 0], [], 0)
    return gefunden


def _texte_der_seite(seite):
    """Zeilen [{text, x0, x1, y}] aus den Textstuecken der Seite (gleiche Grundlinie, nah beieinander)."""
    stuecke = []

    def besucher(text, cm, tm, schrift, groesse):
        t = (text or "").strip()
        if not t:
            return
        m = _mal(tm, cm)
        breite = len(t) * (groesse or 10) * abs(m[0] or 1) * 0.5
        stuecke.append({"text": t, "x0": m[4], "x1": m[4] + breite, "y": m[5]})

    try:
        seite.extract_text(visitor_text=besucher)
    except Exception:
        return []
    zeilen = []
    for s in sorted(stuecke, key=lambda s: (-round(s["y"]), s["x0"])):
        z = next((z for z in zeilen if abs(z["y"] - s["y"]) < 2.5 and z["x0"] - 4 <= s["x0"] < z["x1"] + 40), None)
        if z:
            z["text"] += " " + s["text"]
            z["x1"] = max(z["x1"], s["x1"])
        else:
            zeilen.append(dict(s))
    return zeilen


# --- Namen den Bildern zuordnen ---

def _woerter(text):
    return {schuelerliste.normalisiert(w) for w in re.split(r"[\s,;/()]+", text or "") if len(schuelerliste.normalisiert(w)) > 1}


def _naehe(box, zeile):
    """Abstand einer Textzeile zum Bild; None, wenn sie nicht als Beschriftung in Frage kommt."""
    x0, y0, x1, y1 = box
    b, h = x1 - x0, y1 - y0
    mitte = (zeile["x0"] + zeile["x1"]) / 2
    ueberlappt = zeile["x1"] > x0 - b * 0.3 and zeile["x0"] < x1 + b * 0.3
    if ueberlappt and y0 - 2.2 * h / 3 <= zeile["y"] < y0 + 2:          # darunter
        return (y0 - zeile["y"]) + abs(mitte - (x0 + x1) / 2) * 0.2
    if ueberlappt and y1 - 2 < zeile["y"] <= y1 + h / 2:                # darueber
        return (zeile["y"] - y1) * 1.5 + 10
    if y0 - 2 <= zeile["y"] <= y1 + 2 and x1 - 2 <= zeile["x0"] <= x1 + 2.5 * b:   # rechts daneben
        return (zeile["x0"] - x1) + 5
    return None


def _vorschlag(bild, zeilen, schueler):
    """Bester Schueler fuer ein Bild: (punkte, schueler_id, gefundener Text, sicher). Es zaehlt die naechste
    Beschriftung, dazu hoechstens noch Zeilen direkt dahinter (z. B. Nachname und Vorname untereinander)."""
    nahe = sorted(((d, z) for z in zeilen for d in [_naehe(bild["box"], z)] if d is not None), key=lambda x: x[0])
    if not nahe:
        return (0, None, "", False)
    fenster = [(d, z) for d, z in nahe if d <= nahe[0][0] + 15][:3]
    text = " ".join(z["text"] for _, z in fenster)
    woerter = set().union(*(_woerter(z["text"]) for _, z in fenster))
    treffer = []
    for s in schueler:
        nach, vor = _woerter(s["nachname"]), _woerter(s["vorname"])
        if nach and nach <= woerter:
            treffer.append((bool(vor) and vor <= woerter, s["id"]))
    sicher = [t for t in treffer if t[0]]
    wahl = sicher if sicher else treffer
    if len(wahl) != 1:                 # keiner oder mehrdeutig (z. B. Geschwister): von Hand zuordnen
        return (0, None, text, False)
    punkte = (2.0 if wahl[0][0] else 1.0) / (1 + nahe[0][0] / 60)
    return (punkte, wahl[0][1], text, wahl[0][0])


def _zuschneiden(Image, bild):
    """Hochformat 4:5, Ausschnitt eher oben (Gesichter), 400 x 500, JPEG."""
    bild = bild.convert("RGB")
    b, h = bild.size
    if b / h > AUS_B / AUS_H:
        neu_b = int(h * AUS_B / AUS_H)
        bild = bild.crop(((b - neu_b) // 2, 0, (b - neu_b) // 2 + neu_b, h))
    else:
        neu_h = int(b * AUS_H / AUS_B)
        oben = int((h - neu_h) * 0.3)
        bild = bild.crop((0, oben, b, oben + neu_h))
    bild = bild.resize((AUS_B, AUS_H), Image.LANCZOS)
    puffer = io.BytesIO()
    bild.save(puffer, "JPEG", quality=85)
    return puffer.getvalue()


def analysieren(con, lid, kid, daten):
    """PDF auswerten: [{nr, seite, bild (data-URL), schueler_id, text, sicher}] plus Schuelerliste der Klasse."""
    pypdf, Image = _bibliotheken()
    try:
        schueler = schuelerliste.liste(con, lid, kid)
    except schuelerliste.SchuelerFehler as f:
        raise ImportFehler(str(f))
    if not schueler:
        raise ImportFehler("In dieser Klasse gibt es noch keine Schüler. Bitte zuerst die Schülerliste anlegen (z. B. Moodle-CSV).")
    try:
        leser = pypdf.PdfReader(io.BytesIO(_pdf_bytes(daten)))
        if leser.is_encrypted:
            leser.decrypt("")
        seiten = leser.pages[:MAX_SEITEN]
    except ImportFehler:
        raise
    except Exception:
        raise ImportFehler("Das PDF lässt sich nicht lesen.")
    kandidaten = []
    for nr, seite in enumerate(seiten, 1):
        try:
            bilder = _bilder_der_seite(pypdf, seite)
        except Exception:
            continue
        haeufig = {}
        for b in bilder:
            haeufig[b["ref"]] = haeufig.get(b["ref"], 0) + 1
        bilder = [b for b in bilder if haeufig[b["ref"]] == 1]                   # Platzhalter fallen weg
        try:
            seitenbreite = float(seite.mediabox.width)
        except Exception:
            seitenbreite = 595.0
        bilder = [b for b in bilder if b["box"][2] - b["box"][0] <= 0.6 * seitenbreite]       # ganze Seite (Scan), Banner
        bilder = [b for b in bilder if min(b["box"][2] - b["box"][0], b["box"][3] - b["box"][1]) >= MIN_KANTE
                  and SEITENVERHAELTNIS[0] <= (b["box"][2] - b["box"][0]) / max(1e-6, b["box"][3] - b["box"][1]) <= SEITENVERHAELTNIS[1]]
        if not bilder:
            continue
        zeilen = _texte_der_seite(seite)
        try:
            dateien = {tuple(k) if isinstance(k, (list, tuple)) else (k,): k for k in seite.images.keys()}
        except Exception:
            dateien = {}
        for b in sorted(bilder, key=lambda b: (-round(b["box"][3] / 20), b["box"][0])):   # Lesereihenfolge
            schluessel = dateien.get(tuple(b["schluessel"])) or dateien.get((b["schluessel"][-1],))
            if schluessel is None:
                continue
            try:
                pil = seite.images[schluessel].image
                jpeg = _zuschneiden(Image, pil)
            except Exception:
                continue
            punkte, sid, text, sicher = _vorschlag(b, zeilen, schueler)
            kandidaten.append({"punkte": punkte, "schueler_id": sid, "text": text, "sicher": sicher, "seite": nr,
                               "bild": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()})
            if len(kandidaten) >= MAX_BILDER:
                break
    if not kandidaten:
        raise ImportFehler("In diesem PDF wurden keine einzelnen Fotos gefunden (z. B. weil die Seite eingescannt ist).")
    # jeder Schueler hoechstens einmal: das Bild mit den meisten Punkten behaelt den Vorschlag
    besetzt = {}
    for i, k in sorted(enumerate(kandidaten), key=lambda x: -x[1]["punkte"]):
        if k["schueler_id"] is None:
            continue
        if k["schueler_id"] in besetzt:
            k["schueler_id"], k["sicher"] = None, False
        else:
            besetzt[k["schueler_id"]] = i
    for nr, k in enumerate(kandidaten, 1):
        k["nr"] = nr
        k.pop("punkte")
    return {"kandidaten": kandidaten,
            "schueler": [{"id": s["id"], "name": s["name"], "aktiv": s["aktiv"], "foto": s["foto"]} for s in schueler]}


def uebernehmen(con, lid, kid, zuordnung):
    """Bestaetigte Paare [{schueler_id, bild}] speichern (nur Schueler dieser Klasse, jeder hoechstens einmal)."""
    if not isinstance(zuordnung, list) or not zuordnung:
        raise ImportFehler("Es ist kein Foto zum Übernehmen ausgewählt.")
    try:
        erlaubt = {s["id"] for s in schuelerliste.liste(con, lid, kid)}
    except schuelerliste.SchuelerFehler as f:
        raise ImportFehler(str(f))
    gesehen = set()
    for z in zuordnung:
        try:
            sid = int(z.get("schueler_id"))
        except (TypeError, ValueError, AttributeError):
            raise ImportFehler("Ungültige Zuordnung.")
        if sid not in erlaubt:
            raise ImportFehler("Dieser Schüler gehört nicht zur Klasse.")
        if sid in gesehen:
            raise ImportFehler("Ein Schüler ist mehreren Fotos zugeordnet.")
        gesehen.add(sid)
        fotos.setzen(con, lid, sid, z.get("bild"))
    return len(gesehen)
