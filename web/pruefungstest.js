'use strict';
// Test einer Pruefung aus der Fragensammlung (0.36.0, Reiter "Test" im Pruefungs-Detail): Aufgaben und Themen in
// Reihenfolge, Punkte als Aufgabenstruktur, Moodle-XML mit Schlagwort, Papiertest als PDF (Varianten, Loesung, je Person).
const PruefungsTest = (() => {
  const el = L.el;
  const fmt = z => (Math.abs(z - Math.round(z)) < 1e-9 ? String(Math.round(z)) : z.toFixed(2).replace(/0+$/, '').replace('.', ','));
  const ANTWORT = [['eigenes', 'eigenes Papier'], ['linien:4', '4 Linien'], ['linien:8', '8 Linien'], ['linien:12', '12 Linien'],
    ['kaestchen:4', 'Kästchen 4 cm'], ['kaestchen:8', 'Kästchen 8 cm'], ['kaestchen:12', 'Kästchen 12 cm'], ['frei:3', 'Platz 3 cm'], ['frei:6', 'Platz 6 cm']];
  const antwortText = w => (ANTWORT.find(a => a[0] === w) || [w, w.replace(':', ' ')])[1];
  let T = null;          // Daten des Tests
  let P = null;          // Pruefung
  let ort = null;
  let strukturGeaendert = null;

  function ansicht(pruefung, nachStruktur) {
    P = pruefung;
    strukturGeaendert = nachStruktur;
    ort = el('div', { class: 'stapel' }, el('p', { class: 'leise', text: 'Lade …' }));
    L.api('GET', '/api/pruefung/' + P.id + '/test').then(t => { T = t; zeichnen(); })
      .catch(e => L.setzen(ort, el('div', { class: 'banner warnung', text: e.message })));
    return ort;
  }

  async function uebernehmen(t, neuZeichnen = true) {
    T = t;
    if (t.struktur_geaendert && strukturGeaendert) { await strukturGeaendert(); return; }
    if (neuZeichnen) zeichnen();
  }

  async function speichern(daten, neuZeichnen = true) {
    try {
      await uebernehmen(await L.api('POST', '/api/pruefung/' + P.id + '/test', daten), neuZeichnen);
    } catch (e) { L.meldung(e.message, true); }
  }

  const eintraegeDaten = liste => liste.map(e => e.art === 'thema' ? { art: 'thema', text: e.text }
    : Object.assign({ art: 'aufgabe', aufgabe_id: e.aufgabe_id, antwort: e.antwort }, e.werte && Object.keys(e.werte).length ? { werte: e.werte } : {}));
  const zahlKomma = x => (x === null || x === undefined ? '' : String(x).replace('.', ','));

  // Eigene Werte statt Wertesatz (nur Papiertest): alle Variablen der Aufgabe, vorbelegt mit dem gewaehlten Satz
  async function werteDialog(i) {
    const e = T.eintraege[i];
    const eigen = Object.keys(e.werte || {}).length > 0;
    const felder = e.variablen.map(v => el('input', { type: 'text', inputmode: 'decimal', class: 'fr-zahl', 'aria-label': v.name,
      value: zahlKomma(eigen ? e.werte[v.name] : v.satz) }));
    // Fehler (z. B. Division durch 0 mit diesen Werten) bleiben im Dialog stehen
    const senden = werte => {
      const liste = T.eintraege.slice();
      liste[i] = Object.assign({}, e, { werte });
      return L.api('POST', '/api/pruefung/' + P.id + '/test', { eintraege: eintraegeDaten(liste) });
    };
    const r = await L.dialog({ titel: 'Werte für „' + e.name + '“',
      inhalt: el('div', { class: 'stapel' },
        el('p', { class: 'leise klein', text: 'Eigene Werte gelten für den Papiertest in allen Gruppen und auf allen Blättern je Schüler. Die Lösung rechnet mit genau diesen Werten. Für Moodle bleiben die Wertesätze.' }),
        el('div', { class: 'pt-werte' }, e.variablen.map((v, k) => L.feld('{' + v.name + '}', felder[k])))),
      weitere: eigen ? [{ text: 'Wertesatz nehmen', speichern: () => senden({}) }] : [],
      speichern: () => {
        const w = {};
        e.variablen.forEach((v, k) => { w[v.name] = felder[k].value.trim(); });
        return senden(w);
      } });
    if (r) await uebernehmen(r);
  }

  function verschieben(i, d) {
    const liste = T.eintraege.slice();
    const [x] = liste.splice(i, 1);
    liste.splice(i + d, 0, x);
    speichern({ eintraege: eintraegeDaten(liste) });
  }

  function entfernen(i) {
    const liste = T.eintraege.slice();
    liste.splice(i, 1);
    speichern({ eintraege: eintraegeDaten(liste) });
  }

  async function themaDialog(i) {
    const alt = i === null ? '' : T.eintraege[i].text;
    const ed = Fragen.editor(alt, { klein: true, platzhalter: 'z. B. In einer Gärtnerei soll eine Zuleitung für einen Häcksler installiert werden …' });
    const r = await L.dialog({ titel: i === null ? 'Thema einfügen' : 'Thema', breit: true,
      inhalt: el('div', { class: 'stapel' }, el('p', { class: 'leise klein', text: 'Ein Thema ist der Ausgangstext für die folgenden Aufgaben (im PDF ein Kasten „Thema“, in Moodle eine Beschreibung). Bilder kommen am besten über eine Aufgabe der Sammlung.' }), ed.element),
      weitere: i === null ? [] : [{ text: 'Entfernen', klasse: 'warnen', speichern: () => 'weg' }],
      speichern: () => ed.wert() });
    if (r === null || r === undefined) return;
    const liste = T.eintraege.slice();
    if (r === 'weg') liste.splice(i, 1);
    else if (i === null) liste.push({ art: 'thema', text: r });
    else liste[i] = Object.assign({}, liste[i], { text: r });
    speichern({ eintraege: eintraegeDaten(liste) });
  }

  // --- Aufgaben aus der Sammlung waehlen ---
  async function auswahlDialog() {
    let daten;
    try { daten = await L.api('GET', '/api/fragen' + (T.bildungsgang_id ? '?bildungsgang=' + T.bildungsgang_id : '')); }
    catch (e) { return L.meldung(e.message, true); }
    const schon = new Set(T.eintraege.filter(e => e.art === 'aufgabe').map(e => e.aufgabe_id));
    const gewaehlt = new Map();
    const kategorien = daten.lernfelder.flatMap(lf => lf.kategorien.map(k => Object.assign({ lf }, k)));
    if (!kategorien.length) return L.meldung('In der Fragensammlung dieses Bildungsgangs gibt es noch keine Aufgaben.', true);
    const pfad = k => { const t = []; for (let x = k; x; x = kategorien.find(y => y.id === x.eltern_id)) t.unshift(x.name); return t.join(' › '); };
    const start = kategorien.find(k => k.lf.id === T.lernfeld_id && k.aufgaben) || kategorien.find(k => k.aufgaben) || kategorien[0];
    const wahl = el('select', { 'aria-label': 'Kategorie' }, daten.lernfelder.map(lf => el('optgroup', { label: lf.nummer + ' ' + lf.name },
      lf.kategorien.map(k => el('option', { value: k.id, text: pfad(Object.assign({ lf }, k)) + ' (' + k.aufgaben + ')' })))));
    wahl.value = String(start.id);
    const liste = el('div', { class: 'pt-auswahl' });
    const zaehler = el('span', { class: 'leise klein', text: '' });
    const zaehlen = () => { zaehler.textContent = gewaehlt.size ? gewaehlt.size + ' gewählt' : ''; };
    const laden = async () => {
      L.setzen(liste, el('p', { class: 'leise', text: 'Lade …' }));
      const a = (await L.api('GET', '/api/fragen/kategorie/' + wahl.value)).aufgaben;
      if (!a.length) return L.setzen(liste, el('p', { class: 'leise', text: 'In dieser Kategorie gibt es keine Aufgaben.' }));
      L.setzen(liste, a.map(x => {
        const box = el('input', { type: 'checkbox', checked: gewaehlt.has(x.id), disabled: schon.has(x.id) });
        box.addEventListener('change', () => { if (box.checked) gewaehlt.set(x.id, x); else gewaehlt.delete(x.id); zaehlen(); });
        return el('label', { class: 'pt-wahl' + (schon.has(x.id) ? ' aus' : '') }, box,
          el('span', { class: 'stapel eng' }, el('b', { text: x.name }),
            el('span', { class: 'leise klein', text: (schon.has(x.id) ? 'schon im Test · ' : '') + fmt(x.punkte) + ' P. · ' + (x.teile > 1 ? x.teile + ' Teilaufgaben · ' : '') + x.vorschau })),
          el('button', { type: 'button', class: 'fr-mini', title: 'Ansehen', 'aria-label': x.name + ' ansehen', onclick: ev => { ev.preventDefault(); Fragen.oeffnen(x.id); } }, L.symbol('auge')));
      }));
    };
    wahl.addEventListener('change', laden);
    await laden();
    const r = await L.dialog({ titel: 'Aufgaben aus der Sammlung', breit: true, knopf: 'Hinzufügen', fuss: zaehler,
      inhalt: el('div', { class: 'stapel' }, L.feld('Kategorie', wahl), liste), speichern: () => [...gewaehlt.keys()] });
    if (!r || !r.length) return;
    const neu = T.eintraege.concat(r.map(id => ({ art: 'aufgabe', aufgabe_id: id, antwort: {} })));
    speichern({ eintraege: eintraegeDaten(neu) });
  }

  function antwortMenue(ev, i, teil) {
    const e = T.eintraege[i];
    const setzen = w => {
      const liste = T.eintraege.slice();
      const antwort = Object.assign({}, e.antwort);
      if (w === null) delete antwort[teil.id]; else antwort[teil.id] = w;
      liste[i] = Object.assign({}, e, { antwort });
      speichern({ eintraege: eintraegeDaten(liste) });
    };
    L.menue(ev, 'Antwortplatz', [['zu', 'Standard (' + antwortText(T.druck.antwort) + ')', () => setzen(null)]]
      .concat(ANTWORT.map(([w, t]) => [e.antwort[teil.id] === w ? 'ok' : 'liste', t, () => setzen(w)])));
  }

  function eintragZeile(e, i) {
    const n = T.eintraege.length;
    const pfeile = el('span', { class: 'pt-pfeile' },
      el('button', { type: 'button', class: 'fr-mini', title: 'Nach oben', 'aria-label': 'Nach oben', disabled: i === 0, onclick: () => verschieben(i, -1) }, '↑'),
      el('button', { type: 'button', class: 'fr-mini', title: 'Nach unten', 'aria-label': 'Nach unten', disabled: i === n - 1, onclick: () => verschieben(i, 1) }, '↓'));
    if (e.art === 'thema') {
      const vorschau = el('div', { class: 'pt-thema-text' });
      vorschau.innerHTML = e.text || '<i>leer</i>';
      return el('div', { class: 'pt-eintrag pt-thema' }, pfeile,
        el('button', { type: 'button', class: 'pt-rumpf', onclick: () => themaDialog(i) }, el('b', { text: 'Thema' }), vorschau),
        el('button', { type: 'button', class: 'fr-mini', title: 'Entfernen', 'aria-label': 'Thema entfernen', onclick: () => entfernen(i) }, L.symbol('muell')));
    }
    const teile = e.teile.length > 1 || e.teile.some(t => e.antwort[t.id]) ? el('div', { class: 'zeile pt-teile' }, e.teile.map(t =>
      el('button', { type: 'button', class: 'chip klein' + (e.antwort[t.id] ? ' blau' : ''), title: t.typname + ' · Antwortplatz wählen',
        onclick: ev => antwortMenue(ev, i, t) }, (t.buchstabe ? t.buchstabe + ') ' : '') + fmt(t.punkte) + ' P. · ' + antwortText(e.antwort[t.id] || T.druck.antwort)))) :
      el('div', { class: 'zeile pt-teile' }, e.teile.map(t => el('button', { type: 'button', class: 'chip klein', title: t.typname + ' · Antwortplatz wählen',
        onclick: ev => antwortMenue(ev, i, t) }, t.typname + ' · ' + antwortText(T.druck.antwort))));
    return el('div', { class: 'pt-eintrag' }, pfeile,
      el('span', { class: 'pt-nr', text: e.nr ? String(e.nr) : '–' }),
      el('div', { class: 'pt-rumpf stapel eng' },
        el('div', { class: 'zeile' }, el('button', { type: 'button', class: 'link', onclick: () => Fragen.oeffnen(e.aufgabe_id, neuLaden) }, el('b', { text: e.name })),
          el('span', { class: 'leise klein', text: fmt(e.punkte) + ' P.' + (e.saetze ? ' · ' + e.saetze + ' Wertesätze' : '') }),
          e.variablen && e.variablen.length ? el('button', { type: 'button', class: 'chip klein' + (Object.keys(e.werte || {}).length ? ' blau' : ''),
            title: 'Werte im Papiertest', onclick: () => werteDialog(i) },
          Object.keys(e.werte || {}).length ? 'eigene Werte: ' + e.variablen.map(v => v.name + ' = ' + zahlKomma(e.werte[v.name])).join(', ') : 'Werte: Wertesatz') : null),
        el('span', { class: 'leise klein', text: e.kategorie + (e.vorschau ? ' · ' + e.vorschau : '') }), teile),
      el('button', { type: 'button', class: 'fr-mini', title: 'Aus dem Test nehmen', 'aria-label': e.name + ' aus dem Test nehmen', onclick: () => entfernen(i) }, L.symbol('muell')));
  }

  async function neuLaden() {
    T = await L.api('GET', '/api/pruefung/' + P.id + '/test');
    zeichnen();
  }

  function strukturHinweis() {
    if (!T.eintraege.some(e => e.art === 'aufgabe')) return null;
    if (T.struktur_passt) return el('div', { class: 'leise klein' }, L.symbol('ok'), ' Die Bewertungstabelle der Prüfung hat dieselben Teilaufgaben und Punkte.');
    if (T.abgeschlossen) return el('div', { class: 'banner klein', text: 'Die Prüfung ist abgeschlossen; die Aufgabenstruktur bleibt, wie sie ist.' });
    return el('div', { class: 'banner warnung klein' },
      el('span', { text: T.erfassung === 'aufgaben' ? 'Die Bewertungstabelle passt nicht zum Test. ' : 'Die Prüfung erfasst „' + ({ gesamt: 'Gesamtpunkte', bogen: 'Feedbackbogen', checkliste: 'Checkliste' }[T.erfassung] || T.erfassung) + '“. ' }),
      el('button', { type: 'button', class: 'klein', onclick: async () => {
        if (T.erfassung !== 'aufgaben' && !await L.dialog({ titel: 'Aufgabenstruktur übernehmen?', knopf: 'Übernehmen',
          inhalt: el('p', { text: 'Die Prüfung erfasst danach „Punkte je Aufgabe“ mit einer Spalte je Teilaufgabe des Tests. Schon eingetragene Bewertungen der bisherigen Erfassung zählen dann nicht mehr.' }) })) return;
        try { T = await L.api('POST', '/api/pruefung/' + P.id + '/test/struktur', {}); if (strukturGeaendert) await strukturGeaendert(); else zeichnen(); }
        catch (e) { L.meldung(e.message, true); }
      } }, 'Punkte als Aufgabenstruktur übernehmen'));
  }

  function aufgabenKarte() {
    return el('div', { class: 'karte stapel' },
      el('div', { class: 'zeile' }, el('h3', { text: 'Aufgaben' }),
        el('span', { class: 'leise klein', text: T.eintraege.filter(e => e.art === 'aufgabe').length + ' Aufgaben · ' + fmt(T.summe) + ' Punkte' })),
      T.entfernt ? el('div', { class: 'banner warnung klein', text: T.entfernt + ' Aufgabe(n) gibt es in der Sammlung nicht mehr; sie fehlen im Test.' }) : null,
      T.eintraege.length ? el('div', { class: 'pt-liste' }, T.eintraege.map(eintragZeile))
        : el('p', { class: 'leise', text: 'Noch leer. Wähle Aufgaben aus der Fragensammlung; ein Thema ist ein Ausgangstext für mehrere Aufgaben.' }),
      el('div', { class: 'zeile' },
        el('button', { type: 'button', class: 'haupt', onclick: auswahlDialog }, L.symbol('plus'), 'Aufgaben aus der Sammlung'),
        el('button', { type: 'button', onclick: () => themaDialog(null) }, L.symbol('plus'), 'Thema')),
      strukturHinweis(),
      el('p', { class: 'leise klein', text: 'Die Aufgaben bleiben in der Sammlung; Änderungen dort gelten auch hier. Die Bewertung hängt an der Aufgabe, nicht an der Position: Umsortieren und Varianten verschieben keine Punkte.' }));
  }

  async function laden(pfad, knopf) {
    knopf.disabled = true;
    const url = '/api/pruefung/' + P.id + '/test/' + pfad;
    try { await (pfad.startsWith('papier') ? L.ansehen(url) : L.herunterladen(url)); } catch (e) { L.meldung(e.message, true); }
    knopf.disabled = false;
  }

  function knopf(text, sym, pfad, klasse) {
    const b = el('button', { type: 'button', class: klasse || null }, sym ? L.symbol(sym) : null, text);
    b.addEventListener('click', () => laden(pfad, b));
    return b;
  }

  function moodleKarte() {
    const leer = !T.eintraege.some(e => e.art === 'aufgabe');
    const wort = el('input', { value: T.schlagwort, maxlength: 60, 'aria-label': 'Schlagwort' });
    wort.addEventListener('change', () => speichern({ schlagwort: wort.value }, false));
    return el('div', { class: 'karte stapel' }, el('h3', { text: 'Moodle-Test' }),
      L.feld('Schlagwort', wort, 'Steht an jeder Frage; damit findest du sie in Moodle wieder.'),
      el('div', { class: 'zeile' }, leer ? el('span', { class: 'leise klein', text: 'Erst Aufgaben wählen.' }) : knopf('Moodle-XML herunterladen', 'hoch', 'moodle.xml', 'haupt')),
      el('details', { class: 'pt-anleitung' }, el('summary', { text: 'So kommt der Test in Moodle 4.5' }),
        el('ol', {},
          el('li', { text: 'Im Kurs: Mehr → Fragensammlung → Import. Format „Moodle-XML“, unter „Allgemein“ den Haken „Kategorie aus Datei“ setzen, Datei hochladen, Import.' }),
          el('li', { text: 'Die Fragen liegen in der Kategorie „Prüfungen › Klasse Titel“, nummeriert in der Reihenfolge des Tests (01, 02 …). Teilaufgaben heißen „… A“, „… B“, Themen „… (Thema)“.' }),
          el('li', { text: 'Test anlegen bzw. öffnen → Fragen → Hinzufügen → „aus der Fragensammlung“. Kategorie wählen, Filter „Schlagwort“ = ' + (T.schlagwort || '…') + ', alle markieren, hinzufügen.' }),
          el('li', { text: 'Reihenfolge prüfen (nach Name sortiert = Testreihenfolge) und die Höchstpunktzahl des Tests auf ' + fmt(T.summe) + ' setzen.' }),
          el('li', { text: 'Berechnete Teilaufgaben einer Aufgabe nutzen gemeinsame Werte. Bei erneutem Import entstehen Kopien: alte Fragen vorher löschen oder in eine neue Kategorie importieren.' }))));
  }

  function papierKarte() {
    const d = T.druck;
    const leer = !T.eintraege.some(e => e.art === 'aufgabe');
    const haken = (k, text) => {
      const i = el('input', { type: 'checkbox', checked: !!d[k] });
      i.addEventListener('change', () => speichern({ druck: { [k]: i.checked } }, false));
      return el('label', { class: 'pt-haken' }, i, text);
    };
    const text = (k, attrs) => {
      const i = el('input', Object.assign({ value: d[k] || '' }, attrs));
      i.addEventListener('change', () => speichern({ druck: { [k]: i.value } }, false));
      return i;
    };
    const hinweise = el('textarea', { rows: 5, maxlength: 2000 });
    hinweise.value = d.hinweise || '';
    hinweise.addEventListener('change', () => speichern({ druck: { hinweise: hinweise.value } }, false));
    const zahl = (k, max, werte) => {
      const s = el('select', {}, (werte || Array.from({ length: max }, (_, i) => i + 1)).map(w => el('option', { value: w, text: String(w) })));
      s.value = String(d[k]);
      s.addEventListener('change', () => speichern({ druck: { [k]: Number(s.value) } }));
      return s;
    };
    const antwort = el('select', {}, ANTWORT.map(([w, t]) => el('option', { value: w, text: t })));
    antwort.value = d.antwort;
    antwort.addEventListener('change', () => speichern({ druck: { antwort: antwort.value } }));
    const gruppen = d.varianten > 1 ? Array.from({ length: d.varianten }, (_, i) => String.fromCharCode(65 + i)) : [];
    const satzMax = Math.max(1, T.saetze || 1);
    return el('div', { class: 'karte stapel' }, el('h3', { text: 'Papiertest (PDF)' }),
      el('div', { class: 'felder zwei' },
        L.feld('Bearbeitungszeit', text('zeit', { maxlength: 40, placeholder: 'z. B. 90 Minuten' })),
        L.feld('Hilfsmittel', text('hilfsmittel', { maxlength: 200 })),
        L.feld('Werte (berechnete Aufgaben)', zahl('satz', satzMax), T.saetze ? 'Wertesatz für Gruppe A; B nimmt den nächsten usw.' : 'Keine berechneten Aufgaben im Test.'),
        L.feld('Varianten (Gruppen)', zahl('varianten', 6), 'A, B, C … mit eigenen Werten'),
        L.feld('Antwortplatz (Standard)', antwort, 'Je Teilaufgabe änderbar (Chips links).')),
      L.feld('Hinweise auf dem Deckblatt', hinweise),
      el('div', { class: 'pt-haken-liste' },
        haken('deckblatt', 'Deckblatt mit Bewertung und Notenspiegel'), haken('betrieb', 'Feld „Kenntnisnahme des Betriebes“'),
        haken('tauschen', 'Reihenfolge der Aufgaben ab Gruppe B tauschen (innerhalb eines Themas)'),
        haken('mischen', 'Antworten bei Multiple Choice ab Gruppe B mischen'), haken('thema_seite', 'Jedes Thema auf einer neuen Seite')),
      leer ? el('p', { class: 'leise klein', text: 'Erst Aufgaben wählen.' }) : el('div', { class: 'stapel eng' },
        el('div', { class: 'zeile' }, knopf(gruppen.length ? 'Test (alle Gruppen)' : 'Test', 'formular', 'papier.pdf?art=test', 'haupt'),
          gruppen.map(g => knopf('Gruppe ' + g, null, 'papier.pdf?art=test&variante=' + g))),
        el('div', { class: 'zeile' }, knopf(gruppen.length ? 'Lösung (alle Gruppen)' : 'Lösung', 'haken', 'papier.pdf?art=loesung'),
          gruppen.map(g => knopf('Lösung ' + g, null, 'papier.pdf?art=loesung&variante=' + g))),
        el('div', { class: 'zeile' }, knopf('Blatt je Schüler', 'klassen', 'papier.pdf?art=personen'), knopf('Lösungsliste je Schüler', 'liste', 'papier.pdf?art=liste')),
        el('p', { class: 'leise klein', text: '„Blatt je Schüler“: Name im Kopf, eigene Werte (Wertesatz der Reihe nach), Gruppe abwechselnd. Die Einstellungen gelten auch für deinen nächsten Test.' })));
  }

  function zeichnen() {
    L.setzen(ort, el('div', { class: 'zwei-spalten pt' }, aufgabenKarte(), el('div', { class: 'stapel' }, moodleKarte(), papierKarte())));
  }

  return { ansicht };
})();
