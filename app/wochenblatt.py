"""Menuepunkt "Woche" (0.40.0): die Unterrichtswoche als Doppelseite wie im Papier-Schulplaner.

Je Tag eine Zeile pro Block mit Stundenplan-Leiste (Stunden, Block, Klasse, Gruppe, Lernfeld), Thema aus der Planung,
Unterrichtsinhalt (derselbe Klassenbuch-Text wie im Stunden-Fenster, bei "Vertretung fuer andere" an der Aenderung)
und Merkern (auch in freien Bloecken). Ferien- und Feiertage stehen zusammengeklappt. Dazu das PDF: zwei A4-Seiten
hoch je Woche (Mo-Mi, Do-Fr und ggf. Sa).
"""

import datetime

from . import abos, db, exporte, planung, stundenplan
from .pdf import A4, MM, Seite, dokument, kuerzen, textbreite, umbrechen

WOCHENTAGE_LANG = ("Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag")


class WochenblattFehler(Exception):
    pass


def _zeilen_beschriften(zeilen):
    """Leiste wie im Planer: Block n der Schule = Stunden 2n-1/2n ("1./2. Std."), darunter Block und Beginn. Bloecke
    aus eigenen Rastern (z. B. FS 1 am Abend) behalten ihren Namen; Zeiten ausserhalb jedes Rasters zeigen die Uhrzeit."""
    n = 0
    for z in zeilen:
        if not z.get("raster") and not z.get("fremd"):
            n += 1
            z.update(stunden="%d./%d. Std." % (2 * n - 1, 2 * n), unter="Block %d · %s" % (n, z["beginn"]), immer=True)
        elif z.get("raster"):
            z.update(stunden=z["bezeichnung"] or z["beginn"],
                     unter="%s · %s" % ("Abend" if z["beginn"] >= "17:00" else z["raster"], z["beginn"]), immer=False)
        else:
            z.update(stunden=z["beginn"], unter="%s–%s" % (z["beginn"], z["ende"]), immer=False)
    return zeilen


def woche(con, lid, montag, jetzt=None):
    """Wochenplan (stundenplan.woche mit Themen) plus Unterrichtsinhalt je Block, beschriftete Zeilen, Feiertage,
    Termine ohne geteilte Klassentermine anderer und ggf. der Samstag (nur mit Terminen)."""
    w = planung.themen_der_woche(con, lid, stundenplan.woche(con, lid, montag, jetzt))
    mo = datetime.date.fromisoformat(w["montag"])
    fr = mo + datetime.timedelta(days=4)
    inhalte = {(z["datum"], z["beginn"]): z["inhalt"] for z in con.execute(
        "SELECT datum, beginn, inhalt FROM stunde_eintrag WHERE lehrkraft_id = ? AND datum BETWEEN ? AND ?",
        (lid, mo.isoformat(), fr.isoformat()))}
    for b in w["bloecke"]:
        if planung._gehalten_oder_weiter(b):
            b["inhalt"], b["inhalt_bearbeitbar"] = inhalte.get((b["datum"], b["beginn"]), ""), True
        elif b["art"] == "vertretung":
            b["inhalt"], b["inhalt_bearbeitbar"] = b.get("inhalt") or "", True
        else:   # Ausfall, vertreten mit eigenem Stoff, verschoben (alter Platz): wie auf der Startseite kein Inhalt
            b["inhalt"], b["inhalt_bearbeitbar"] = "", False
    sa = mo + datetime.timedelta(days=5)
    # ganztaegige Termine, die nur die Ferien bzw. den Feiertag wiederholen (Schulkalender-Abo), stehen schon im Tageskopf
    namen = {n.strip().lower() for n in list(stundenplan.ferien_tage(con, mo, sa).values()) + list(stundenplan.feiertage(mo, sa).values())}
    doppelt = lambda t: not t.get("beginn") and (t.get("titel") or "").strip().lower() in namen
    w["termine"] = [t for t in w["termine"] if not t.get("fremd") and not doppelt(t)]
    w["zeilen"] = _zeilen_beschriften(w["zeilen"])
    sa_termine = sorted([t for t in stundenplan._termine(con, lid, sa, sa) + abos.termine(con, lid, sa, sa)
                         if t["art"] != "merker" and not doppelt(t)], key=lambda t: (t["beginn"] or "", t["titel"]))
    w["samstag"] = {"datum": sa.isoformat(), "tag": "Sa", "termine": sa_termine} if sa_termine else None
    w["feiertag_sa"] = stundenplan.feiertage(sa, sa).get(sa.isoformat())
    return w


def inhalt_setzen(con, lid, daten):
    """Unterrichtsinhalt aus der Woche speichern: bei "Vertretung fuer andere" an der Aenderung, sonst wie im
    Stunden-Fenster an der gehaltenen Stunde (Notizen bleiben unberuehrt). Rueckgabe: gespeicherter Text."""
    text = daten.get("inhalt")
    if not isinstance(text, str):
        raise WochenblattFehler("Ungültige Eingabe.")
    text = text.replace("\r\n", "\n").strip()
    if len(text) > planung.INHALT_MAX:
        raise WochenblattFehler("Der Unterrichtsinhalt darf höchstens %d Zeichen haben." % planung.INHALT_MAX)
    aid = daten.get("aenderung_id")
    if aid:
        try:
            aid = int(aid)
        except (TypeError, ValueError):
            raise WochenblattFehler("Ungültige Auswahl.")
        if con.execute("SELECT 1 FROM aenderung WHERE id = ? AND lehrkraft_id = ? AND art = 'vertretung'", (aid, lid)).fetchone() is None:
            raise WochenblattFehler("Diese Vertretung gibt es nicht.")
        con.execute("UPDATE aenderung SET inhalt = ? WHERE id = ?", (text, aid))
        return text
    planung.eintrag_setzen(con, lid, daten.get("datum"), daten.get("beginn"), {"inhalt": text})
    return text


# --- PDF: zwei A4-Seiten hoch je Woche ---

TEXT = (0.11, 0.14, 0.2)
LEISE = (0.36, 0.40, 0.47)
BLAU = (0, 0.388, 0.612)
ROT = (0.831, 0.0, 0.369)
LINIE = (0.78, 0.78, 0.78)
KOPF_BG = (0.894, 0.902, 0.918)
BANDFARBE = {"ausfall": ROT, "vertreten": (0.85, 0.48, 0.0), "vertretung": (0.075, 0.54, 0.54), "verschoben": (0.42, 0.46, 0.52),
             "zusatz": BLAU, "pruefung": (0.48, 0.31, 0.63)}
RAND = 15 * MM
SP_LEISTE, SP_MERKER = 0.23, 0.21
PAD = 1.3 * MM


def _farbe(hexwert):
    h = hexwert.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _tag_text(iso):
    d = datetime.date.fromisoformat(iso)
    return "%s %s" % (WOCHENTAGE_LANG[d.weekday()], d.strftime("%d.%m."))


def _kurz(iso):
    d = datetime.date.fromisoformat(iso)
    return "%s %s" % (stundenplan.WOCHENTAGE[d.weekday()] if d.weekday() < 6 else "So", d.strftime("%d.%m."))


def _wo(w, iso, beginn):
    """'Do 10.12. 3./4. Std.' (Stunden wie in der Leiste, sonst die Uhrzeit)."""
    z = next((z for z in w["zeilen"] if z["beginn"] == beginn), None)
    return "%s %s" % (_kurz(iso), z["stunden"] if z else beginn)


def _band(b, w):
    """(art, Text) fuer Stunden, die nicht wie geplant laufen, oder None."""
    if b["zustand"] == "ausfall":
        return "ausfall", "Fällt aus" + (" – " + b["grund"] if b.get("grund") else "")
    if b["zustand"] == "vertreten":
        return "vertreten", "Vertreten" + (" durch " + b["wer"] if b.get("wer") else "") + (" · mit deinem Thema" if b.get("thema_weiter") else " · eigener Stoff")
    if b["zustand"] == "verschoben":
        return "verschoben", "Verschoben auf " + _wo(w, b["ziel"]["datum"], b["ziel"]["beginn"])
    if b["art"] == "vertretung":
        return "vertretung", "Vertretung" + (" für " + b["wer"] if b.get("wer") else "") + (" · " + b["grund"] if b.get("grund") else "")
    if b["art"] == "verschoben":
        return "verschoben", "Verschoben von " + _wo(w, b["herkunft"]["datum"], b["herkunft"]["beginn"])
    if b["art"] == "zusatz":
        return "zusatz", "Zusatzstunde" + (" – " + b["grund"] if b.get("grund") else "")
    if b.get("thema") and b["thema"].get("pruefung_id"):
        return "pruefung", "Prüfung"
    return None


def _termin_text(t):
    return (t["beginn"] + " " if t.get("beginn") else "") + t["titel"]


def _tage_der_seiten(w):
    """Zwei Seiten: Mo-Mi und Do-Fr (+ Sa mit Terminen)."""
    tage = w["tage"]
    zweite = list(tage[3:])
    if w.get("samstag"):
        zweite.append({"datum": w["samstag"]["datum"], "tag": "Sa", "frei": w.get("feiertag_sa"), "feiertag": w.get("feiertag_sa"),
                       "ferien": None, "samstag": True})
    return [("Montag – Mittwoch", list(tage[:3])), ("Donnerstag – " + ("Samstag" if w.get("samstag") else "Freitag"), zweite)]


class _Zeile:
    """Eine Zeile im PDF: Leiste, Inhalt, Merker (je als Zeilen mit Schrift), natuerliche Hoehe, Gewicht fuer Platz."""

    def __init__(self, z, b, merker, breiten, w):
        bl, bi, bm = breiten
        self.b, self.z = b, z
        self.farbe = _farbe(w["farben"].get(str(b["klasse"]["id"]), "#9aa3b2")) if b and b.get("klasse") else None
        self.aus = bool(b and b["zustand"] in ("ausfall", "verschoben"))
        links = [(z["stunden"], 8.5, True, TEXT)]
        if b:
            links.append((z["unter"], 6.5, False, LEISE))
            name = b["klasse"]["name"] if b.get("klasse") else (b.get("klasse_text") or "Vertretung")
            teile = [name] + ([b["gruppe"]["name"]] if b.get("gruppe") else []) + \
                ([b["thema"]["lernfeld"]] if b.get("thema") and b["thema"].get("lernfeld") else [])
            links += [(x, 8, True, TEXT) for x in umbrechen(" · ".join(teile), 8, bl - 2 * PAD - 1.5 * MM, True)]
        self.links = links
        mitte = []
        if b:
            band = _band(b, w)
            if band:
                mitte += [(x, 7.5, True, BANDFARBE[band[0]]) for x in umbrechen(band[1], 7.5, bi - 2 * PAD, True)]
            if b.get("thema"):
                t = b["thema"]
                text = t["titel"] + (" · " + t["ls"] if t.get("ls") else "") + (" · %s/%s" % (t["teil"], t["von"]) if t.get("von", 1) > 1 else "")
                mitte += [(x, 7.5, False, LEISE) for x in umbrechen(text, 7.5, bi - 2 * PAD)[:2]]
            if b["zustand"] == "ausfall" and b.get("thema"):
                mitte.append(("Thema rückt in die nächste Stunde der Klasse", 7.5, False, ROT))
            elif b.get("inhalt"):
                mitte += [(x, 9, False, TEXT) for x in umbrechen(b["inhalt"], 9, bi - 2 * PAD)]
        else:
            mitte.append(("frei · " + z["unter"], 7, False, (0.6, 0.63, 0.68)))
        self.mitte = mitte
        rechts = []
        for m in merker:
            zeilen = umbrechen(m["text"], 7.5, bm - 2 * PAD - 2 * MM)
            rechts += [(("• " if i == 0 else "   ") + x, 7.5, False, (0.42, 0.29, 0.0)) for i, x in enumerate(zeilen)]
        self.rechts = rechts
        hoehe = max(sum(_zh(g) for _, g, _, _ in teil) for teil in (self.links[:1] if not b else self.links, self.mitte, self.rechts or [("", 7.5, False, TEXT)]))
        self.natur = hoehe + 2 * PAD
        self.gewicht = 3 if b else 1
        self.hoehe = self.natur


def _zh(groesse):
    return groesse * 1.22


def _schraffur(seite, x0, y0, b, h, abstand=5.0, farbe=(0.88, 0.88, 0.88)):
    """Diagonale Schraffur in einem Rechteck (ohne Beschneiden: Linien werden auf das Rechteck gekuerzt)."""
    x1, y1 = x0 + b, y0 + h
    c = y0 - x1
    while c < y1 - x0:
        xs, xe = max(x0, y0 - c), min(x1, y1 - c)
        if xs < xe:
            seite.linie(xs, xs + c, xe, xe + c, farbe, 0.4)
        c += abstand


def _tag_bauen(w, t, breiten):
    """Kopf (mit Terminen, ggf. mehrzeilig) und Zeilen eines Tages fuer das PDF."""
    breite = sum(breiten)
    links = _tag_text(t["datum"])
    termine = [_termin_text(x) for x in w["termine"] if x["datum"] <= t["datum"] <= (x.get("bis") or x["datum"])] \
        if not t.get("samstag") else [_termin_text(x) for x in w["samstag"]["termine"]]
    platz = breite - textbreite(links, 9, True) - 45 * MM
    term_zeilen = umbrechen(" · ".join(termine), 7.5, max(platz, 50 * MM)) if termine else []
    kopf_h = max(5.2 * MM, len(term_zeilen) * _zh(7.5) + 1.6 * MM)
    tag = {"t": t, "links": links, "termine": term_zeilen, "kopf_h": kopf_h, "zeilen": [], "frei_h": 0}
    if t.get("frei") or t.get("samstag"):
        tag["frei_h"] = 7 * MM if t.get("frei") else 0
        return tag
    hier = [b for b in w["bloecke"] if b["datum"] == t["datum"]]
    for z in w["zeilen"]:
        bs = [b for b in hier if b["beginn"] == z["beginn"]]
        if not bs and not z.get("immer"):
            continue
        frei_merker = [m for m in w["merker"] if m["datum"] == t["datum"] and m["beginn"] == z["beginn"]] if not bs else []
        for b in bs or [None]:
            tag["zeilen"].append(_Zeile(z, b, b["merker"] if b else [{"text": m["titel"]} for m in frei_merker], breiten, w))
    return tag


def _verteilen(tage, verfuegbar, luecke):
    """Tage auf Seiten verteilen; nur bei sehr langen Inhalten reicht eine Seite nicht. Dann geht es mit der naechsten
    Zeile auf einer Folgeseite weiter (der Tag steht dort noch einmal mit "(Fortsetzung)")."""
    seiten, aktuell, summe = [], [], 0
    for tag in tage:
        kopf = tag["kopf_h"] + tag["frei_h"]
        erste = tag["zeilen"][0].natur if tag["zeilen"] else 0
        if aktuell and summe + luecke + kopf + erste > verfuegbar:
            seiten.append(aktuell)
            aktuell, summe = [], 0
        stueck = dict(tag, zeilen=[])
        summe += (luecke if aktuell else 0) + kopf
        aktuell.append(stueck)
        for z in tag["zeilen"]:
            if stueck["zeilen"] and summe + z.natur > verfuegbar:
                seiten.append(aktuell)
                stueck = dict(tag, zeilen=[], links=tag["links"] + " (Fortsetzung)", termine=[], kopf_h=5.2 * MM, frei_h=0)
                aktuell, summe = [stueck], stueck["kopf_h"]
            stueck["zeilen"].append(z)
            summe += z.natur
    seiten.append(aktuell)
    return seiten


def _tag_hoehe(tag, natur=True):
    return tag["kopf_h"] + tag["frei_h"] + sum((z.natur if natur else z.hoehe) for z in tag["zeilen"])


def _kopf(seite, w, wann, kd):
    b, h = A4
    oben = h - 12 * MM
    hoehe = 0
    if kd["logo"] and kd["masse"]:
        bp, hp = kd["masse"]
        hoehe = 13 * MM
        breite = hoehe * bp / hp
        if breite > 65 * MM:
            breite = 65 * MM
            hoehe = breite * hp / bp
        seite.bild(kd["logo"], RAND, oben - hoehe, breite, hoehe)
    else:
        seite.text(RAND, oben - 5 * MM, kuerzen(kd["name"], 12, 100 * MM, True), 12, True, BLAU)
        hoehe = 7 * MM
    rechts = b - RAND
    fr = datetime.date.fromisoformat(w["montag"]) + datetime.timedelta(days=5 if w.get("samstag") else 4)
    mo = datetime.date.fromisoformat(w["montag"])
    zeile1 = "Woche KW %d · %s" % (w["kw"], wann)
    zeile2 = "%s–%s · %s-Woche" % (mo.strftime("%d.%m."), fr.strftime("%d.%m.%Y"), w["ab"])
    seite.text(rechts - textbreite(zeile1, 11, True), oben - 4 * MM, zeile1, 11, True, BLAU)
    seite.text(rechts - textbreite(zeile2, 8.5), oben - 9 * MM, zeile2, 8.5, farbe=LEISE)
    linie = oben - max(hoehe, 11 * MM) - 3 * MM
    seite.linie(RAND, linie, b - RAND, linie, (0.88, 0.88, 0.88), 0.5)
    return linie - 3 * MM


def _tag_zeichnen(s, tag, x, y, breiten):
    """Zeichnet einen Tag ab der Oberkante y; Rueckgabe: neue Unterkante."""
    bl, bi, bm = breiten
    breite = bl + bi + bm
    t = tag["t"]
    oben = y
    s.rechteck(x, y - tag["kopf_h"], breite, tag["kopf_h"], KOPF_BG)
    s.text(x + PAD, y - 3.8 * MM, tag["links"], 9, True)
    px = x + PAD + textbreite(tag["links"], 9, True) + 2 * MM
    if t.get("feiertag"):
        s.text(px, y - 3.8 * MM, kuerzen(t["feiertag"], 8.5, 50 * MM, True), 8.5, True, ROT)
        px += textbreite(kuerzen(t["feiertag"], 8.5, 50 * MM, True), 8.5, True) + 2 * MM
    if t.get("ferien"):
        s.text(px, y - 3.8 * MM, kuerzen(t["ferien"], 8, 40 * MM), 8, farbe=LEISE)
    for i, zeile in enumerate(tag["termine"]):
        s.text(x + breite - PAD - textbreite(zeile, 7.5), y - 3.6 * MM - i * _zh(7.5), zeile, 7.5, farbe=BLAU)
    y -= tag["kopf_h"]
    if tag["frei_h"]:
        h = tag["frei_h"]
        _schraffur(s, x, y - h, breite, h)
        text = (t.get("ferien") or t.get("feiertag") or t["frei"]) + " · unterrichtsfrei"
        s.text(x + (breite - textbreite(text, 8)) / 2, y - h / 2 - 1, text, 8, farbe=LEISE)
        y -= h
    for z in tag["zeilen"]:
        h = z.hoehe
        if z.aus:
            _schraffur(s, x + bl, y - h, bi, h, 4.0, (0.96, 0.85, 0.9))
        if z.farbe:
            s.rechteck(x, y - h, 1.2 * MM, h, z.farbe)
        for spalte, sx in ((z.links, x + PAD + (1.2 * MM if z.farbe else 0)), (z.mitte, x + bl + PAD), (z.rechts, x + bl + bi + PAD)):
            yy = y - PAD
            for text, groesse, fett, farbe in spalte:
                yy -= _zh(groesse)
                s.text(sx, yy + 0.22 * groesse, text, groesse, fett, farbe)
        s.linie(x, y - h, x + breite, y - h, LINIE, 0.4)
        y -= h
    s.rahmen(x, y, breite, oben - y, (0.6, 0.6, 0.6), gestrichelt=False, staerke=0.6)
    for sx in (x + bl, x + bl + bi):
        if tag["zeilen"]:
            s.linie(sx, oben - tag["kopf_h"], sx, y, LINIE, 0.4)
    return y


def pdf(con, lid, montag, lehrkraft=""):
    """PDF der angezeigten Woche: zwei A4-Seiten hoch (Mo-Mi, Do-Fr/Sa), Zeilen wachsen mit dem Inhalt, der Rest der
    Seite wird auf die Zeilen verteilt (Platz zum Schreiben von Hand)."""
    w = woche(con, lid, montag)
    kd = exporte._kopfdaten(con)
    b, _ = A4
    breite = b - 2 * RAND
    breiten = (breite * SP_LEISTE, breite * (1 - SP_LEISTE - SP_MERKER), breite * SP_MERKER)
    luecke = 2.5 * MM
    unten = 22 * MM
    seiten = []
    for wann, tage in _tage_der_seiten(w):
        gebaut = [_tag_bauen(w, t, breiten) for t in tage]
        verfuegbar = _kopf(Seite(), w, wann, kd) - unten
        gruppen = _verteilen(gebaut, verfuegbar, luecke)
        for nr, gruppe in enumerate(gruppen):
            s = Seite()
            y = _kopf(s, w, wann + (" (Fortsetzung)" if nr else ""), kd)
            platz = y - unten - sum(_tag_hoehe(t) for t in gruppe) - luecke * (len(gruppe) - 1)
            gewichte = sum(z.gewicht for t in gruppe for z in t["zeilen"])
            if platz > 0 and gewichte:
                for t in gruppe:
                    for z in t["zeilen"]:
                        z.hoehe = z.natur + platz * z.gewicht / gewichte
            for t in gruppe:
                y = _tag_zeichnen(s, t, RAND, y, breiten) - luecke
            seiten.append(s)
    for i, s in enumerate(seiten, 1):
        exporte._fuss(s, i, len(seiten), lehrkraft, kd)
    name = "Woche KW %02d %s.pdf" % (w["kw"], w["montag"][:4])
    return dokument(seiten, "Woche KW %d" % w["kw"]), name


def montag_aus(text, heute=None):
    """Montag zur Abfrage ?montag= (leer: diese Woche, am Wochenende schon die naechste)."""
    if not text:
        tag = heute or db.heute()
        if tag.isoweekday() > 5:
            tag += datetime.timedelta(days=8 - tag.isoweekday())
        return stundenplan.montag_von(tag)
    try:
        return stundenplan.montag_von(datetime.date.fromisoformat(text))
    except ValueError:
        raise WochenblattFehler("Ungültiges Datum.")
