"""Anwaerter-Akte als Dokument (0.48.0): Protokoll eines Beratungsgespraechs und Gesamtbericht je Anwaerter.

Wie beim Besuchsprotokoll faellt die Entscheidung, was wo steht, EINMAL in `gespraech_bericht()` bzw.
`gesamtbericht()`: Sie liefern einen `Bericht` aus einfachen Bloecken. `pdf()` und `odt()` zeichnen nur noch
diese Bloecke, mit den Bausteinen (Schrift, Farben, Kopf mit Logo, ODT-Gerippe) des Besuchsprotokolls. So sehen
alle Dokumente des Moduls gleich aus.

Bloecke:  ("h2", Text) · ("h3", Text, Untertitel) · ("meta", Text) · ("abschnitt", Label, Text) · ("text", Text)
          ("tabelle", Kopfzeile, Zeilen, Anteile) · ("foto", Datei, Schluessel) · ("leer", Hinweis)

Der Gesamtbericht nimmt Besuche (ohne Verlauf: der steht im Besuchsprotokoll) und Gespraeche immer auf, Notizen nur
mit Haken; das ist die Entscheidung vom 2026-12-21 (Notizen sind oft nur fuer einen selbst).
"""
from __future__ import annotations

import datetime
import io
import zipfile
from dataclasses import dataclass, field
from xml.sax.saxutils import escape, quoteattr

from PIL import Image as PILImage
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer

from . import schule as schul_angaben
from . import ub
from .ub_protokoll import fmt_datum
from .ub_protokoll_odt import _FONTS, _NS, _Dok, _auto_styles, _styles_xml, _t, _zelle
from .ub_protokoll_pdf import (BLAU, BLAU_HELL, GELB_HELL, GRAU, LINIE, NUTZBREITE, S_H2, S_H3, S_KLEIN, S_LABEL,
                               S_TEXT, S_TITEL, S_UNTER, _OHNE_RAND, _RAND, _NummerCanvas, _p, _sauber, _stil, _tab)

WOCHENTAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")
ART = {"besuch": "Unterrichtsbesuch", "gespraech": "Beratungsgespräch", "notiz": "Notiz"}


@dataclass
class Bericht:
    titel: str
    schule: str
    kopf: list                      # [(Label, Text)]
    bloecke: list
    fusstext: str
    autor: str
    vorige: dict | None = None      # {titel, text}: Vereinbarungen vom letzten Mal
    mit_fotos: bool = True
    dateiname: str = "Bericht"
    extra: dict = field(default_factory=dict)


# ── Hilfen ────────────────────────────────────────────────────────────────

def _tag(iso: str) -> str:
    try:
        return "%s, %s" % (WOCHENTAGE[datetime.date.fromisoformat(iso).weekday()], fmt_datum(iso))
    except (TypeError, ValueError):
        return fmt_datum(iso)


def _zeit(e: dict) -> str:
    b, en = e.get("beginn") or "", e.get("ende") or ""
    if b and en:
        return "%s–%s Uhr" % (b, en)
    return (b + " Uhr") if b else ""


def _schwerpunkte(e: dict) -> list:
    return [s["text"] for s in e.get("schwerpunkte") or []]


def _titel_von(e: dict) -> str:
    if e["art"] == "besuch":
        return "Unterrichtsbesuch" + (" · " + e["thema"] if e.get("thema") else "")
    if e["art"] == "gespraech":
        return (e.get("anlass") or "Beratungsgespräch") + (" · " + e["thema"] if e.get("thema") else "")
    return "Notiz"


def _autor(k) -> str:
    return getattr(k, "full_name", "") or getattr(k, "username", "") or ""


def _dateiteil(text: str) -> str:
    import re
    return re.sub(r"[^A-Za-z0-9ÄÖÜäöüß_-]+", "_", text or "").strip("_")


def _foto_von(k, e: dict):
    teile = (e.get("foto") or "").split("/")      # /api/files/<uuid>/<name>
    return ub.datei(k, teile[3]) if len(teile) > 4 else None


# ── Aufbereiten ───────────────────────────────────────────────────────────

def gespraech_bericht(k, gid: int) -> Bericht:
    """Protokoll eines Beratungsgespraechs: Kopfdaten, Vereinbarungen vom letzten Mal, Notizen, Vereinbarungen."""
    g = ub.gespraech_dict(k, ub._gespraech_zeile(k, gid))
    a = ub._anwaerter_mit_zahlen(k, g["anwaerter_id"])
    kopf = [("Anwärter/in", a["name"] + (" (" + a["faecher"] + ")" if a.get("faecher") else "")),
            ("Datum", _tag(g["datum"]) + (" · " + _zeit(g) if _zeit(g) else ""))]
    if g["anlass"]:
        kopf.append(("Anlass", g["anlass"]))
    if g["besuch"]:
        kopf.append(("Zum Unterrichtsbesuch", fmt_datum(g["besuch"]["datum"]) + (" · " + g["besuch"]["thema"] if g["besuch"]["thema"] else "")))
    if g["thema"]:
        kopf.append(("Thema", g["thema"]))
    sp = _schwerpunkte(g)
    if sp:
        kopf.append(("Beratungsschwerpunkte", "\n".join("%d. %s" % (i, n) for i, n in enumerate(sp, 1))))
    kopf.append(("Gesprächsführung", _autor(k)))

    # Vereinbarungen vom letzten Mal: juengster frueherer Besuch oder frueheres Gespraech mit Vereinbarungen. Der
    # verknuepfte Besuch zaehlt nicht mit, er ist ja Gegenstand dieses Gespraechs.
    vorige = None
    schluessel = (g["datum"] or "", g["beginn"] or "")
    verkn = g["besuch"]["id"] if g["besuch"] else None
    for e in ub.akte(k, g["anwaerter_id"])["zeitleiste"]:     # neueste zuerst
        if e["art"] not in ("besuch", "gespraech") or (e["art"] == "gespraech" and e["id"] == gid):
            continue
        if e["art"] == "besuch" and e["id"] == verkn:
            continue
        if (e["datum"] or "", e.get("beginn") or "") < schluessel and (e.get("vereinbarungen") or "").strip():
            vorige = {"titel": "Vereinbarungen aus %s am %s" % ("dem Unterrichtsbesuch" if e["art"] == "besuch" else "dem Gespräch",
                                                             fmt_datum(e["datum"])), "text": e["vereinbarungen"].strip()}
            break

    bloecke = []
    if (g["notizen"] or "").strip():
        bloecke += [("h2", "Gesprächsnotizen"), ("text", g["notizen"])]
    if (g["vereinbarungen"] or "").strip():
        bloecke += [("h2", "Vereinbarungen"), ("text", g["vereinbarungen"])]
    if not bloecke:
        bloecke.append(("leer", "Zu diesem Gespräch ist noch nichts notiert."))
    titel = "Protokoll Beratungsgespräch"
    return Bericht(titel=titel, schule=schul_angaben.angaben(k.con)["name"], kopf=kopf, bloecke=bloecke, vorige=vorige,
                   fusstext="Beratungsgespräch · %s · %s" % (a["name"], fmt_datum(g["datum"])), autor=_autor(k),
                   dateiname="Beratungsgespraech_%s_%s" % (g["datum"], _dateiteil(a["name"])), extra={"datum": g["datum"]})


def gesamtbericht(k, aid: int, mit_notizen: bool = False, mit_fotos: bool = True, von: str = "", bis: str = "",
                  heute: str = "") -> Bericht:
    """Alle Besuche und Gespraeche eines Anwaerters (Notizen nur mit Haken), aeltestes zuerst, im Zeitraum von-bis."""
    von, bis = ub.datum(von) or "", ub.datum(bis) or ""
    d = ub.akte(k, aid)
    a = d["anwaerter"]
    arten = ("besuch", "gespraech", "notiz") if mit_notizen else ("besuch", "gespraech")
    eintraege = [e for e in reversed(d["zeitleiste"]) if e["art"] in arten
                 and (not von or (e["datum"] or "") >= von) and (not bis or (e["datum"] or "") <= bis)]

    zahl = {x: sum(1 for e in eintraege if e["art"] == x) for x in arten}
    umfang = ", ".join("%d %s" % (zahl[x], {"besuch": ("Unterrichtsbesuch", "Unterrichtsbesuche"),
                                            "gespraech": ("Beratungsgespräch", "Beratungsgespräche"),
                                            "notiz": ("Notiz", "Notizen")}[x][zahl[x] != 1]) for x in arten)
    if von or bis:
        zeitraum = "%s bis %s" % (fmt_datum(von) if von else "Beginn", fmt_datum(bis) if bis else "heute")
    elif eintraege:
        zeitraum = "%s bis %s" % (fmt_datum(eintraege[0]["datum"]), fmt_datum(eintraege[-1]["datum"]))
    else:
        zeitraum = "–"
    kopf = [("Anwärter/in", a["name"])]
    if a.get("faecher"):
        kopf.append(("Fächer", a["faecher"]))
    if a.get("seminar"):
        kopf.append(("Seminar", a["seminar"]))
    kopf += [("Zeitraum", zeitraum), ("Umfang", umfang), ("Erstellt von", _autor(k) + (" am " + fmt_datum(heute) if heute else ""))]

    bloecke = []
    if not eintraege:
        bloecke.append(("leer", "In diesem Zeitraum gibt es keine Einträge."))
    else:
        # Uebersicht
        zeilen = []
        for e in eintraege:
            if e["art"] == "besuch":
                was = (e.get("thema") or "") + (" (" + e["klasse"] + ")" if e.get("klasse") else "")
                zusatz = e.get("status_label") or ""
            elif e["art"] == "gespraech":
                was = e.get("thema") or ""
                zusatz = e.get("anlass") or ""
            else:
                was = " ".join((e.get("text") or "").split())
                was = was if len(was) <= 70 else was[:69].rstrip() + "…"
                zusatz = ""
            zeilen.append([fmt_datum(e["datum"]), ART[e["art"]] + ("\n" + zusatz if zusatz else ""), was, ", ".join(_schwerpunkte(e))])
        bloecke += [("h2", "Übersicht"), ("tabelle", ["Datum", "Art", "Thema", "Beratungsschwerpunkte"], zeilen, [0.13, 0.2, 0.37, 0.3])]

        # Schwerpunkte im Verlauf: wie oft kam welcher Schwerpunkt vor
        reihenfolge, zaehler = [], {}
        for e in eintraege:
            for n in _schwerpunkte(e):
                if n not in zaehler:
                    reihenfolge.append(n)
                    zaehler[n] = {x: 0 for x in arten}
                zaehler[n][e["art"]] += 1
        if reihenfolge:
            kopfzeile = ["Beratungsschwerpunkt", "Besuche", "Gespräche"] + (["Notizen"] if mit_notizen else [])
            tz = [[n] + [str(zaehler[n][x] or "–") for x in arten] for n in reihenfolge]
            anteile = [0.55, 0.15, 0.15, 0.15] if mit_notizen else [0.6, 0.2, 0.2]
            bloecke += [("h2", "Beratungsschwerpunkte"), ("tabelle", kopfzeile, tz, anteile)]

        # Verlauf
        bloecke.append(("h2", "Verlauf"))
        for e in eintraege:
            meta = [ART[e["art"]]] if e["art"] == "gespraech" else []    # sonst steht die Art schon im Titel
            if _zeit(e):
                meta.append(_zeit(e))
            if e["art"] == "besuch":
                if e.get("klasse"):
                    meta.append(e["klasse"])
                meta.append(e.get("status_label") or "")
            if e["art"] == "gespraech" and e.get("besuch"):
                meta.append("zum Unterrichtsbesuch am " + fmt_datum(e["besuch"]["datum"]))
            titel = _titel_von(e) if e["art"] != "notiz" else "Notiz"
            bloecke.append(("h3", "%s · %s" % (_tag(e["datum"]), titel), " · ".join(x for x in meta if x)))
            if _schwerpunkte(e):
                bloecke.append(("meta", "Beratungsschwerpunkte: " + ", ".join(_schwerpunkte(e))))
            if e["art"] == "besuch":
                for label, feld in (("Reflexionsgespräch", "reflexion"), ("Vereinbarungen", "vereinbarungen")):
                    if (e.get(feld) or "").strip():
                        bloecke.append(("abschnitt", label, e[feld]))
            elif e["art"] == "gespraech":
                for label, feld in (("Gesprächsnotizen", "notizen"), ("Vereinbarungen", "vereinbarungen")):
                    if (e.get(feld) or "").strip():
                        bloecke.append(("abschnitt", label, e[feld]))
            else:
                if (e.get("text") or "").strip():
                    bloecke.append(("text", e["text"]))
                f = _foto_von(k, e) if mit_fotos else None
                if f:
                    bloecke.append(("foto", f, "notiz_%d" % e["id"]))
    return Bericht(titel="Gesamtbericht", schule=schul_angaben.angaben(k.con)["name"], kopf=kopf, bloecke=bloecke,
                   fusstext="Gesamtbericht · %s" % a["name"], autor=_autor(k), mit_fotos=mit_fotos,
                   dateiname="Gesamtbericht_%s" % _dateiteil(a["name"]), extra={"datum": heute})


# ── PDF ───────────────────────────────────────────────────────────────────

S_META = _stil("b_meta", fontSize=8.5, leading=11, textColor=GRAU)
S_ZELLE = _stil("b_zelle", fontSize=8.5, leading=11)
S_ZKOPF = _stil("b_zkopf", fontName="Helvetica-Bold", fontSize=8.5, leading=11, textColor=GRAU)


def _pdf_kopf(k, br: Bericht) -> list:
    logo_bytes = schul_angaben.logo(k.con)
    links = [Paragraph(_p(br.titel), S_TITEL), Paragraph(_p(br.schule), S_UNTER)]
    rechts = ""
    if logo_bytes:
        try:
            with PILImage.open(io.BytesIO(logo_bytes)) as im:
                w, h = im.size
            rechts = Image(io.BytesIO(logo_bytes), width=14 * mm * w / h, height=14 * mm)
        except Exception:
            rechts = ""
    t = _tab([[links, rechts]], [NUTZBREITE - 45 * mm, 45 * mm], _OHNE_RAND + [
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("ALIGN", (1, 0), (1, 0), "RIGHT"),
        ("LINEBELOW", (0, 0), (-1, 0), 1.2, BLAU), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)])
    zeilen = [[Paragraph(_p(l), S_LABEL), Paragraph(_p(v), S_TEXT)] for l, v in br.kopf]
    kd = _tab(zeilen, [42 * mm, NUTZBREITE - 42 * mm], [
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINIE)])
    out = [t, Spacer(1, 5 * mm), kd, Spacer(1, 4 * mm)]
    if br.vorige:
        out += [_tab([[[Paragraph(_p(br.vorige["titel"]), S_LABEL), Paragraph(_p(br.vorige["text"]), S_TEXT)]]], [NUTZBREITE], [
            ("BACKGROUND", (0, 0), (-1, -1), GELB_HELL), ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]), Spacer(1, 3 * mm)]
    return out


def _pdf_foto(datei) -> Image | None:
    try:
        with PILImage.open(datei.oeffnen()) as im:
            w, h = im.size
    except Exception:
        return None
    breite = min(NUTZBREITE * 0.6, 100 * mm, w)
    hoehe = breite * h / w
    if hoehe > 80 * mm:
        hoehe = 80 * mm
        breite = hoehe * w / h
    bild = Image(datei.oeffnen(), width=breite, height=hoehe)
    bild.hAlign = "LEFT"
    return bild


def pdf(k, br: Bericht) -> bytes:
    story = _pdf_kopf(k, br)
    i = 0
    while i < len(br.bloecke):
        b = br.bloecke[i]
        if b[0] == "h2":
            story.append(Paragraph(_p(b[1]), S_H2))
        elif b[0] == "h3":
            # Ueberschrift nie allein am Seitenende: mit dem naechsten Block zusammenhalten
            kopf = [Spacer(1, 2 * mm), _tab([[[Paragraph(_p(b[1]), S_H3)] + ([Paragraph(_p(b[2]), S_META)] if b[2] else [])]],
                                            [NUTZBREITE], [("BACKGROUND", (0, 0), (-1, -1), BLAU_HELL),
                                                           ("LEFTPADDING", (0, 0), (-1, -1), 5), ("TOPPADDING", (0, 0), (-1, -1), 4),
                                                           ("BOTTOMPADDING", (0, 0), (-1, -1), 5)])]
            if i + 1 < len(br.bloecke) and br.bloecke[i + 1][0] in ("meta", "abschnitt", "text"):
                story.append(KeepTogether(kopf + _pdf_block(br.bloecke[i + 1])))
                i += 1
            else:
                story += kopf
        else:
            story += _pdf_block(b)
        i += 1

    puffer = io.BytesIO()
    doc = SimpleDocTemplate(puffer, pagesize=A4, leftMargin=_RAND, rightMargin=_RAND, topMargin=15 * mm, bottomMargin=18 * mm,
                            title=_sauber(br.fusstext), author=_sauber(br.autor))

    class _Canvas(_NummerCanvas):
        fusstext = _sauber(br.fusstext)

    doc.build(story, canvasmaker=_Canvas)
    return puffer.getvalue()


def _pdf_block(b) -> list:
    if b[0] == "meta":
        return [Spacer(1, 1.5 * mm), Paragraph(_p(b[1]), S_META)]
    if b[0] == "abschnitt":
        return [Spacer(1, 2 * mm), Paragraph(_p(b[1]), S_LABEL), Paragraph(_p(b[2]), S_TEXT)]
    if b[0] == "text":
        return [Spacer(1, 1.5 * mm), Paragraph(_p(b[1]), S_TEXT)]
    if b[0] == "leer":
        return [Paragraph(_p(b[1]), S_KLEIN)]
    if b[0] == "foto":
        bild = _pdf_foto(b[1])
        return [Spacer(1, 2 * mm), bild] if bild else []
    if b[0] == "tabelle":
        _, kopf, zeilen, anteile = b
        daten = [[Paragraph(_p(x), S_ZKOPF) for x in kopf]] + [[Paragraph(_p(x), S_ZELLE) for x in z] for z in zeilen]
        return [_tab(daten, [NUTZBREITE * a for a in anteile], [
            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 3), ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("LINEBELOW", (0, 0), (-1, 0), 0.8, BLAU), ("LINEBELOW", (0, 1), (-1, -1), 0.4, LINIE)], repeatRows=1), Spacer(1, 2 * mm)]
    return []


# ── ODT ───────────────────────────────────────────────────────────────────

BREITE_CM = 17.4


def _odt_block(dok: _Dok, b, n: int) -> str:
    if b[0] == "h2":
        return '<text:h text:style-name="Heading_20_2" text:outline-level="2">%s</text:h>' % escape(b[1])
    if b[0] == "h3":
        unter = ('<text:line-break/><text:span text:style-name="TGrau">%s</text:span>' % escape(b[2])) if b[2] else ""
        return '<text:h text:style-name="Heading_20_3" text:outline-level="3">%s%s</text:h>' % (escape(b[1]), unter)
    if b[0] in ("meta", "leer"):
        return '<text:p text:style-name="PMeta">%s</text:p>' % _t(b[1])
    if b[0] == "abschnitt":
        return ('<text:p text:style-name="PLabelAbstand">%s</text:p><text:p text:style-name="PText">%s</text:p>'
                % (escape(b[1]), _t(b[2])))
    if b[0] == "text":
        return '<text:p text:style-name="PTextAbstand">%s</text:p>' % _t(b[1])
    if b[0] == "foto":
        try:
            with PILImage.open(b[1].oeffnen()) as im:
                w, h = im.size
                png = im.format == "PNG"
        except Exception:
            return ""
        breite = min(10.0, BREITE_CM)
        hoehe = breite * h / w
        if hoehe > 8.0:
            hoehe, breite = 8.0, 8.0 * w / h
        rahmen = dok.bild(b[1].read_bytes(), "png" if png else "jpg", "image/png" if png else "image/jpeg", breite, hoehe, schluessel=b[2])
        return '<text:p text:style-name="PFoto">%s</text:p>' % rahmen
    if b[0] == "tabelle":
        _, kopf, zeilen, anteile = b
        spalten = "".join('<table:table-column table:style-name="SpB%d"/>' % round(a * 100) for a in anteile)
        dok.spalten.update(round(a * 100) for a in anteile)
        reihen = "<table:table-header-rows><table:table-row>" + "".join(
            _zelle('<text:p text:style-name="PLabel">%s</text:p>' % escape(x), "ZKopf") for x in kopf) + "</table:table-row></table:table-header-rows>"
        reihen += "".join("<table:table-row>" + "".join(_zelle('<text:p text:style-name="PZelle">%s</text:p>' % _t(x)) for x in z)
                          + "</table:table-row>" for z in zeilen)
        return '<table:table table:name="Tabelle%d" table:style-name="TabBreit">%s%s</table:table>' % (n, spalten, reihen)
    return ""


def odt(k, br: Bericht) -> bytes:
    dok = _Dok()
    dok.spalten = set()
    body = []
    logo, logo_frame = schul_angaben.logo(k.con), ""
    if logo:
        try:
            with PILImage.open(io.BytesIO(logo)) as im:
                w, h = im.size
                endung = "png" if im.format == "PNG" else "jpg"
            logo_frame = dok.bild(logo, endung, "image/png" if endung == "png" else "image/jpeg", 1.4 * w / h, 1.4, schluessel="logo")
        except Exception:
            logo_frame = ""
    body.append('<table:table table:name="Kopf" table:style-name="TabBreit">'
                '<table:table-column table:style-name="SpWert2"/><table:table-column table:style-name="SpLabel"/><table:table-row>'
                + _zelle('<text:h text:style-name="Heading_20_1" text:outline-level="1">%s</text:h>'
                         '<text:p text:style-name="PMeta">%s</text:p>' % (escape(br.titel), escape(br.schule)), "ZOhne")
                + _zelle('<text:p text:style-name="PText">%s</text:p>' % logo_frame, "ZOhne") + "</table:table-row></table:table>")
    body.append('<text:p text:style-name="PUnter"/>')
    body.append('<table:table table:name="Kopfdaten" table:style-name="TabBreit">'
                '<table:table-column table:style-name="SpLabel"/><table:table-column table:style-name="SpWert2"/>'
                + "".join("<table:table-row>" + _zelle('<text:p text:style-name="PLabel">%s</text:p>' % escape(l))
                          + _zelle('<text:p text:style-name="PText">%s</text:p>' % _t(v)) + "</table:table-row>" for l, v in br.kopf)
                + "</table:table>")
    if br.vorige:
        dok.farben.add("#666666")
        body.append('<text:p text:style-name="PVorige"><text:span text:style-name="TF_666666">%s</text:span><text:line-break/>%s</text:p>'
                    % (escape(br.vorige["titel"]), _t(br.vorige["text"])))
    for n, b in enumerate(br.bloecke):
        body.append(_odt_block(dok, b, n))

    zusatz = "".join('<style:style style:name="SpB%d" style:family="table-column"><style:table-column-properties '
                     'style:column-width="%.2fcm"/></style:style>' % (p, BREITE_CM * p / 100) for p in sorted(dok.spalten))
    zusatz += ('<style:style style:name="PZelle" style:family="paragraph" style:parent-style-name="Standard">'
               '<style:text-properties fo:font-size="8.5pt"/></style:style>'
               '<style:style style:name="PLabelAbstand" style:family="paragraph" style:parent-style-name="Standard">'
               '<style:paragraph-properties fo:margin-top="0.2cm"/>'
               '<style:text-properties fo:font-size="8.5pt" fo:font-weight="bold" fo:color="#666666"/></style:style>'
               '<style:style style:name="PTextAbstand" style:family="paragraph" style:parent-style-name="Standard">'
               '<style:paragraph-properties fo:margin-top="0.15cm"/></style:style>')
    auto = _auto_styles(dok).replace("</office:automatic-styles>", zusatz + "</office:automatic-styles>")
    content = ('<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content %s>%s%s<office:body><office:text>%s'
               '</office:text></office:body></office:document-content>' % (_NS, _FONTS, auto, "".join(body)))
    meta = ('<?xml version="1.0" encoding="UTF-8"?>\n<office:document-meta %s><office:meta><dc:title>%s</dc:title>'
            '<meta:initial-creator>%s</meta:initial-creator><meta:generator>Lehrerkalender MT</meta:generator>'
            '</office:meta></office:document-meta>' % (_NS, escape(br.fusstext), escape(br.autor)))
    manifest = ('<?xml version="1.0" encoding="UTF-8"?>\n'
                '<manifest:manifest xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
                '<manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="application/vnd.oasis.opendocument.text"/>'
                '<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>'
                '<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>'
                '<manifest:file-entry manifest:full-path="meta.xml" manifest:media-type="text/xml"/>'
                + "".join('<manifest:file-entry manifest:full-path=%s manifest:media-type=%s/>' % (quoteattr(p), quoteattr(m))
                          for p, (_, m) in dok.bilder.items()) + "</manifest:manifest>")
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(zipfile.ZipInfo("mimetype"), "application/vnd.oasis.opendocument.text", compress_type=zipfile.ZIP_STORED)
        z.writestr("content.xml", content)
        z.writestr("styles.xml", _styles_xml(br.fusstext))
        z.writestr("meta.xml", meta)
        z.writestr("META-INF/manifest.xml", manifest)
        for pfad, (daten, _) in dok.bilder.items():
            z.writestr(pfad, daten, compress_type=zipfile.ZIP_STORED)
    return puffer.getvalue()


def erzeuge(k, br: Bericht, fmt: str) -> bytes:
    return pdf(k, br) if fmt == "pdf" else odt(k, br)
