"""Halbjahresplan im Menuepunkt "Woche" (0.46.0): ein Schulhalbjahr in Monatsspalten, je Tag eine Zeile (Vorbild:
Halbjahreskalender in TrackingDRS).

Je Tag: Ferien, Feiertage und Wochenende grau; eigene Dienst- und Privattermine, Termine aus den Kalender-Abos und die
eigenen Pruefungen (Termin, getrennte Gruppentermine, Zeitfenster). Merker gehoeren zu einer Stunde und bleiben in der
Woche. Halbjahre: Schuljahresbeginn bis 31. Januar und 1. Februar bis Schuljahresende; ohne Schuljahr in den Grunddaten
August-Januar bzw. Februar-Juli. Dazu das PDF: ein Halbjahr auf einer A4-Seite quer, private Termine nur auf Wunsch.
"""

import datetime

from . import abos, db, exporte, grunddaten, kollegium, stundenplan
from .pdf import A4, BLAU, DRS_GRUEN, DRS_PINK, LEISE, MM, Seite, dokument, kuerzen, textbreite

MONATE = ("Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember")
TAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
REIHENFOLGE = {"pruefung": 0, "dienst": 1, "schule": 2, "abo": 3, "privat": 4}


class HalbjahrFehler(Exception):
    pass


def _tag(wert):
    if isinstance(wert, datetime.date):
        return wert
    try:
        return datetime.date.fromisoformat(str(wert or "")[:10])
    except ValueError:
        raise HalbjahrFehler("Bitte ein gültiges Datum angeben.")


def _monatsende(d):
    return (d.replace(day=28) + datetime.timedelta(days=4)).replace(day=1) - datetime.timedelta(days=1)


def grenzen(con, datum):
    """(von, bis, titel) des Halbjahrs, in dem datum liegt."""
    d = _tag(datum)
    sj = grunddaten.schuljahr_zum(con, d)
    if sj:
        beginn, ende = _tag(sj["beginn"]), _tag(sj["ende"])
        mitte = datetime.date(beginn.year + (1 if beginn.month >= 2 else 0), 1, 31)
        if not beginn <= mitte < ende:          # sehr kurzes Schuljahr: dann ist es ein Halbjahr
            return beginn, ende, "Schuljahr " + sj["name"]
        if d <= mitte:
            return beginn, mitte, "1. Halbjahr " + sj["name"]
        return mitte + datetime.timedelta(days=1), ende, "2. Halbjahr " + sj["name"]
    if d.month >= 8 or d.month == 1:
        j = d.year if d.month >= 8 else d.year - 1
        return datetime.date(j, 8, 1), datetime.date(j + 1, 1, 31), "1. Halbjahr %d/%02d" % (j, (j + 1) % 100)
    return datetime.date(d.year, 2, 1), datetime.date(d.year, 7, 31), "2. Halbjahr %d/%02d" % (d.year - 1, d.year % 100)


def _nachbar(con, von, bis, richtung):
    """Ein Tag im vorigen bzw. naechsten Halbjahr; Sommerferien zwischen zwei Schuljahren werden uebersprungen."""
    if richtung < 0:
        tag = von - datetime.timedelta(days=1)
        if not grunddaten.schuljahr_zum(con, tag):
            z = con.execute("SELECT ende FROM schuljahr WHERE ende < ? AND ende >= ? ORDER BY ende DESC LIMIT 1",
                            (von.isoformat(), (von - datetime.timedelta(days=100)).isoformat())).fetchone()
            if z:
                tag = _tag(z["ende"])
    else:
        tag = bis + datetime.timedelta(days=1)
        if not grunddaten.schuljahr_zum(con, tag):
            z = con.execute("SELECT beginn FROM schuljahr WHERE beginn > ? AND beginn <= ? ORDER BY beginn LIMIT 1",
                            (bis.isoformat(), (bis + datetime.timedelta(days=100)).isoformat())).fetchone()
            if z:
                tag = _tag(z["beginn"])
    nv, nb, _ = grenzen(con, tag)
    if (richtung < 0 and nb >= von) or (richtung > 0 and nv <= bis):    # Kalender-Halbjahr ueberlappt: weiter springen
        tag = (nv - datetime.timedelta(days=1)) if richtung < 0 else (nb + datetime.timedelta(days=1))
    return tag.isoformat()


def _pruefungen(con, lid, von, bis):
    namen = {k["id"]: k["name"] for k in grunddaten.klassen(con)}
    gruppen = {}
    for z in con.execute("SELECT t.pruefung_id, t.datum, t.beginn, g.name FROM pruefung_termin t JOIN gruppe g ON g.id = t.gruppe_id "
                         "JOIN pruefung p ON p.id = t.pruefung_id WHERE p.lehrkraft_id = ? ORDER BY t.datum, t.beginn", (lid,)):
        gruppen.setdefault(z["pruefung_id"], []).append(z)
    aus = []
    for p in con.execute("SELECT * FROM pruefung WHERE lehrkraft_id = ?", (lid,)):
        grund = {"art": "pruefung", "id": p["id"], "klasse": namen.get(p["klasse_id"], "?"), "titel": p["titel"], "bis": None,
                 "beginn": None, "ende": None, "stand": p["stand"]}
        if p["form"] == "fenster":
            termine = [dict(grund, datum=p["fenster_von"], bis=p["fenster_bis"], fenster=True)] if p["fenster_von"] else []
        elif (p["teilung"] if "teilung" in p.keys() else "") == "getrennt" and gruppen.get(p["id"]):
            termine = [dict(grund, datum=g["datum"], beginn=g["beginn"], gruppe=g["name"]) for g in gruppen[p["id"]]]
        else:
            termine = [dict(grund, datum=p["datum"], beginn=p["beginn"])] if p["datum"] else []
        aus += [t for t in termine if t["datum"] <= bis.isoformat() and (t["bis"] or t["datum"]) >= von.isoformat()]
    return aus


def halbjahr(con, lid, datum=None):
    """Alles fuer die Ansicht: Grenzen, angezeigte Monate, freie Tage und Eintraege (sortiert)."""
    von, bis, titel = grenzen(con, datum or db.heute())
    anfang, schluss = von.replace(day=1), _monatsende(bis)
    fei, ferien = stundenplan.feiertage(anfang, schluss), stundenplan.ferien_tage(con, anfang, schluss)
    frei = {iso: {"name": name, "art": "ferien"} for iso, name in ferien.items()}
    frei.update({iso: {"name": name, "art": "feiertag"} for iso, name in fei.items()})
    namen = {n.strip().lower() for n in list(ferien.values()) + list(fei.values())}
    eintraege = []
    for t in stundenplan._termine(con, lid, anfang, schluss):
        if t["art"] != "merker":
            eintraege.append(dict(t, geteilt=bool(t["geteilt"])))
    for t in abos.termine(con, lid, anfang, schluss):
        # ganztaegige Abo-Termine, die nur Ferien oder Feiertag wiederholen, stehen schon als grauer Tag da
        if t.get("beginn") or (t.get("titel") or "").strip().lower() not in namen:
            # Termine aus einem privaten eigenen Abo zaehlen wie eigene Privattermine (lila, im PDF nur mit Haken)
            eintraege.append(dict(t, art="privat" if t.get("privat") else t["art"], privat=bool(t.get("privat"))))
    eintraege += _pruefungen(con, lid, anfang, schluss)
    eintraege.sort(key=lambda t: (t["datum"], REIHENFOLGE.get(t["art"], 9), t.get("beginn") or "", t.get("titel") or ""))
    monate = []
    m = anfang
    while m <= schluss:
        monate.append({"jahr": m.year, "monat": m.month, "name": MONATE[m.month - 1], "tage": _monatsende(m).day})
        m = _monatsende(m) + datetime.timedelta(days=1)
    return {"von": von.isoformat(), "bis": bis.isoformat(), "titel": titel, "heute": db.heute().isoformat(),
            "vorher": _nachbar(con, von, bis, -1), "nachher": _nachbar(con, von, bis, 1), "monate": monate,
            "frei": frei, "eintraege": eintraege, "teilen_klassen": kollegium.meine_klassen(con, lid)}


def kurztext(t):
    """Text eines Eintrags in der Tageszeile."""
    if t["art"] == "pruefung":
        return "%s · %s%s%s" % (t["klasse"], t["titel"], " (%s)" % t["gruppe"] if t.get("gruppe") else "", " (Zeitraum)" if t.get("fenster") else "")
    return ((t["beginn"] + " ") if t.get("beginn") else "") + (t.get("titel") or "")


# --- PDF: A4 quer ---

GRAU_WE = (0.93, 0.93, 0.93)
GRAU_FREI = (0.88, 0.88, 0.88)
ROT = DRS_PINK
LILA = (0.482, 0.31, 0.627)
GRUEN_DUNKEL = (0.42, 0.5, 0.0)
FARBE = {"pruefung": ROT, "dienst": BLAU, "schule": GRUEN_DUNKEL, "abo": GRUEN_DUNKEL, "privat": LILA}
LINIE = (0.78, 0.78, 0.78)
RAND = 15 * MM


def _kopf(s, h, kd):
    b, hoehe_seite = s.groesse
    oben = hoehe_seite - 10 * MM
    hoehe = 0
    if kd["logo"] and kd["masse"]:
        bp, hp = kd["masse"]
        hoehe = 11 * MM
        breite = hoehe * bp / hp
        if breite > 60 * MM:
            breite = 60 * MM
            hoehe = breite * hp / bp
        s.bild(kd["logo"], RAND, oben - hoehe, breite, hoehe)
    else:
        s.text(RAND, oben - 5 * MM, kuerzen(kd["name"], 12, 100 * MM, True), 12, True, BLAU)
        hoehe = 7 * MM
    zeile1 = "Halbjahresplan · " + h["titel"]
    v, bi = _tag(h["von"]), _tag(h["bis"])
    zeile2 = "%s–%s" % (v.strftime("%d.%m.%Y"), bi.strftime("%d.%m.%Y"))
    s.text(b - RAND - textbreite(zeile1, 11, True), oben - 4 * MM, zeile1, 11, True, BLAU)
    s.text(b - RAND - textbreite(zeile2, 8.5), oben - 9 * MM, zeile2, 8.5, farbe=LEISE)
    linie = oben - max(hoehe, 11 * MM) - 2 * MM
    s.linie(RAND, linie, b - RAND, linie, (0.88, 0.88, 0.88), 0.5)
    return linie - 2 * MM


def pdf(con, lid, datum=None, privat=False, lehrkraft=""):
    """Ein Halbjahr auf einer A4-Seite quer: Monatsspalten, je Tag eine Zeile mit dem ersten Eintrag und "+n"."""
    h = halbjahr(con, lid, datum)
    if not privat:
        h["eintraege"] = [t for t in h["eintraege"] if t["art"] != "privat"]
    kd = exporte._kopfdaten(con)
    s = Seite((A4[1], A4[0]))
    b, _ = s.groesse
    oben = _kopf(s, h, kd)
    unten = 24 * MM                             # darunter Legende und DRS-Fuss
    luecke = 2 * MM
    n = len(h["monate"])
    sb = (b - 2 * RAND - luecke * (n - 1)) / n
    kopf_h = 5.5 * MM
    zh = (oben - unten - kopf_h) / 31
    groesse = min(7.0, zh / MM * 1.25)
    tb = 9.5 * MM                               # Spalte "Mo 12"
    von, bis = h["von"], h["bis"]
    for i, m in enumerate(h["monate"]):
        x = RAND + i * (sb + luecke)
        s.rechteck(x, oben - kopf_h, sb, kopf_h, BLAU)
        titel = "%s %d" % (m["name"], m["jahr"])
        s.text(x + (sb - textbreite(titel, 9, True)) / 2, oben - kopf_h + 1.6 * MM, titel, 9, True, (1, 1, 1))
        for tag in range(1, m["tage"] + 1):
            d = datetime.date(m["jahr"], m["monat"], tag)
            iso = d.isoformat()
            y = oben - kopf_h - tag * zh
            frei = h["frei"].get(iso)
            aussen = iso < von or iso > bis
            if d.weekday() >= 5:
                s.rechteck(x, y, sb, zh, GRAU_WE)
            elif frei:
                s.rechteck(x, y, sb, zh, GRAU_FREI if frei["art"] == "ferien" else (0.98, 0.9, 0.94))
            grau = LEISE if aussen or d.weekday() >= 5 else (0.11, 0.14, 0.2)
            s.text(x + 0.8 * MM, y + zh * 0.28, "%s %d" % (TAGE[d.weekday()], tag), groesse, d.weekday() == 0, grau)
            if d.weekday() == 0:
                kw = "%d" % d.isocalendar()[1]
                s.text(x + sb - 0.8 * MM - textbreite(kw, groesse - 1.5), y + zh * 0.3, kw, groesse - 1.5, farbe=LEISE)
            liste = sorted([t for t in h["eintraege"] if t["datum"] <= iso <= (t.get("bis") or t["datum"])],
                           key=lambda t: (t["datum"] != iso, REIHENFOLGE.get(t["art"], 9), t.get("beginn") or ""))
            tx, rest = x + tb, sb - tb - (3.5 * MM if d.weekday() == 0 else 1 * MM)
            for t in liste:                     # mehrtaegig: Strich am linken Rand der Textspalte
                if t.get("bis") and t["bis"] != t["datum"]:
                    s.rechteck(tx - 1.2 * MM, y + 0.3 * MM, 0.7 * MM, zh - 0.6 * MM, FARBE.get(t["art"], BLAU))
                    break
            if liste:
                t = liste[0]
                mehr = "+%d" % (len(liste) - 1) if len(liste) > 1 else ""
                platz = rest - (textbreite(mehr, groesse, True) + 1 * MM if mehr else 0)
                weiter = t.get("bis") and t["datum"] < iso and tag != 1 and d.weekday() != 0
                text = "…" if weiter else kurztext(t)
                if t["art"] == "pruefung":
                    s.rechteck(tx, y + zh * 0.3, 1.4 * MM, 1.4 * MM, ROT)
                    tx2, platz = tx + 2 * MM, platz - 2 * MM
                else:
                    tx2 = tx
                s.text(tx2, y + zh * 0.28, kuerzen(text, groesse, platz, t["art"] == "pruefung"), groesse, t["art"] == "pruefung",
                       FARBE.get(t["art"], BLAU))
                if mehr:
                    s.text(x + tb + rest - textbreite(mehr, groesse, True), y + zh * 0.28, mehr, groesse, True, LEISE)
            elif frei and (tag == 1 or d.weekday() == 0 or h["frei"].get((d - datetime.timedelta(days=1)).isoformat()) is None):
                farbe = ROT if frei["art"] == "feiertag" else LEISE
                s.text(tx, y + zh * 0.28, kuerzen(frei["name"], groesse, rest), groesse, False, farbe)
            s.linie(x, y, x + sb, y, LINIE, 0.3)
        s.rahmen(x, oben - kopf_h - m["tage"] * zh, sb, m["tage"] * zh + kopf_h, (0.55, 0.55, 0.55), gestrichelt=False, staerke=0.6)
    # Legende
    ly = unten - 5 * MM
    lx = RAND
    for text, farbe in (("Prüfung", ROT), ("dienstlich", BLAU), ("Schul- und Abo-Termine", GRUEN_DUNKEL)) + ((("privat", LILA),) if privat else ()):
        s.rechteck(lx, ly + 0.3 * MM, 2 * MM, 2 * MM, farbe)
        s.text(lx + 3 * MM, ly + 0.5 * MM, text, 7, farbe=LEISE)
        lx += 3 * MM + textbreite(text, 7) + 5 * MM
    s.rechteck(lx, ly, 4 * MM, 2.6 * MM, GRAU_FREI)
    s.text(lx + 5 * MM, ly + 0.5 * MM, "Ferien", 7, farbe=LEISE)
    lx += 5 * MM + textbreite("Ferien", 7) + 5 * MM
    s.rechteck(lx, ly, 4 * MM, 2.6 * MM, (0.98, 0.9, 0.94))
    s.text(lx + 5 * MM, ly + 0.5 * MM, "Feiertag", 7, farbe=LEISE)
    lx += 5 * MM + textbreite("Feiertag", 7) + 5 * MM
    s.text(lx, ly + 0.5 * MM, "„+2“ = zwei weitere Einträge an dem Tag · Zahl rechts am Montag = Kalenderwoche", 7, farbe=LEISE)
    exporte._fuss(s, 1, 1, lehrkraft, kd)
    name = "Halbjahresplan %s.pdf" % h["titel"].replace("/", "-")
    return dokument([s], "Halbjahresplan " + h["titel"]), name
