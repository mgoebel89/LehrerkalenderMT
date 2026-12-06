'use strict';
// Fragensammlung fuer Moodle-Tests und Papiertests (0.34.0, Stufe 1): Prüfungen → Fragensammlung (#pruefungen-fragen).
// Links Lernfelder mit Kategorien (wie in der Moodle-Fragensammlung), rechts die Aufgaben der gewaehlten Kategorie.
// Eine Aufgabe = Ausgangstext (mit Bildern) + Teilaufgaben (Multiple Choice, Numerisch mit Einheiten, Freitext);
// berechnete und andere Moodle-Fragen kommen ueber den Import und werden unveraendert wieder exportiert.
// Texte bearbeitet ein kleiner Editor (contenteditable); der Server bereinigt das HTML beim Speichern.
const Fragen = (() => {
  const el = L.el;
  const F = { daten: null, bg: null, kategorie: null, aufgaben: [] };
  let ort = null;

  const TYP = { multichoice: 'Multiple Choice', numerisch: 'Numerisch', freitext: 'Freitext', berechnet: 'Berechnet', roh: 'aus Moodle' };
  const NEU = ['multichoice', 'numerisch', 'freitext'];
  const VORSATZ = { p: 1e12, n: 1e9, 'µ': 1e6, m: 1e3, '': 1, k: 1e-3, M: 1e-6, G: 1e-9 };
  const GRUNDEINHEITEN = ['A', 'V', 'Ω', 'W', 'VA', 'var', 'Hz', 's', 'm', 'N', 'Nm', 'F', 'H', 'J', 'Wh', 'Pa', 'S', 'T'];
  const ZEICHEN = ['Ω', 'µ', 'π', 'Δ', 'φ', 'ω', 'α', 'β', 'η', 'ϑ', '°', '±', '·', '√', '≈', '≤', '≥', '→', '²', '³', '∞'];

  const zahlText = x => (x === null || x === undefined || x === '' || Number.isNaN(x)) ? ''
    : String(Number(Number(x).toPrecision(12))).replace('.', ',');
  const zahl = (s, was) => {
    const t = String(s ?? '').replace(/\s/g, '').replace(',', '.');
    const z = Number(t);
    if (t === '' || !Number.isFinite(z)) throw new Error('Bitte ' + was + ' als Zahl angeben.');
    return z;
  };
  const merken = (k, v) => { try { localStorage.setItem('fragen-' + k, String(v)); } catch (e) { /* ohne Speicher */ } };
  const gemerkt = k => { try { return localStorage.getItem('fragen-' + k); } catch (e) { return null; } };

  // HTML vom Server (bereinigt) in ein Element setzen
  function html(ziel, text) {
    const t = document.createElement('template');
    t.innerHTML = text || '';
    ziel.replaceChildren(t.content);
    return ziel;
  }
  const ansicht = (text, klasse) => html(el('div', { class: 'fr-ansicht ' + (klasse || '') }), text);

  // --- Bilder: im Browser verkleinern (hoechstens 1600 Pixel, PNG oder bei grossen Bildern JPEG) ---

  async function verkleinern(blob, kante = 1600) {
    const url = URL.createObjectURL(blob);
    try {
      const bild = await new Promise((ok, fehler) => {
        const i = new Image();
        i.onload = () => ok(i);
        i.onerror = () => fehler(new Error('Das Bild lässt sich nicht lesen.'));
        i.src = url;
      });
      const f = Math.min(1, kante / Math.max(bild.naturalWidth, bild.naturalHeight));
      if (f === 1 && blob.size <= 400 * 1024 && /image\/(png|jpeg|gif)/.test(blob.type)) {
        return await new Promise(ok => { const r = new FileReader(); r.onload = () => ok(r.result); r.readAsDataURL(blob); });
      }
      const c = el('canvas', { width: Math.round(bild.naturalWidth * f), height: Math.round(bild.naturalHeight * f) });
      const g = c.getContext('2d');
      g.drawImage(bild, 0, 0, c.width, c.height);
      const png = c.toDataURL('image/png');
      if (png.length * 0.75 <= 450 * 1024) return png;
      g.globalCompositeOperation = 'destination-over';
      g.fillStyle = '#fff';
      g.fillRect(0, 0, c.width, c.height);
      return c.toDataURL('image/jpeg', 0.85);
    } finally { URL.revokeObjectURL(url); }
  }

  async function bildHochladen(datei) {
    if (!/^image\//.test(datei.type)) throw new Error('Bitte ein Bild wählen (PNG, JPEG oder GIF).');
    const bild = await verkleinern(datei);
    return L.api('POST', '/api/aufgabenbild', { bild, name: datei.name || 'bild' });
  }

  // grosse Bilder nach dem Import verkleinern (Adresse bleibt gleich)
  async function bilderVerkleinern(ids, melden) {
    let n = 0;
    for (const id of ids) {
      melden('Bilder verkleinern … ' + (++n) + ' von ' + ids.length);
      try {
        const blob = await (await fetch('/api/aufgabenbild/' + id, { credentials: 'same-origin' })).blob();
        await L.api('POST', '/api/aufgabenbild/' + id + '/ersetzen', { bild: await verkleinern(blob) });
      } catch (e) { /* dann bleibt das Original */ }
    }
  }

  // --- Texteditor ---

  function editor(text, { klein = false, platzhalter = '' } = {}) {
    const feld = el('div', { class: 'fr-text' + (klein ? ' klein' : ''), contenteditable: 'true', role: 'textbox',
      'aria-multiline': 'true', 'data-platzhalter': platzhalter });
    html(feld, text);
    let auswahl = null;
    const merkeAuswahl = () => {
      const s = getSelection();
      if (s.rangeCount && feld.contains(s.anchorNode)) auswahl = s.getRangeAt(0).cloneRange();
    };
    feld.addEventListener('keyup', merkeAuswahl);
    feld.addEventListener('mouseup', merkeAuswahl);
    feld.addEventListener('blur', merkeAuswahl);
    const zurueck = () => {
      feld.focus();
      if (auswahl) { const s = getSelection(); s.removeAllRanges(); s.addRange(auswahl); }
    };
    const befehl = (b, wert) => { zurueck(); document.execCommand(b, false, wert); merkeAuswahl(); };
    const knopf = (inhalt, titel, aktion) => el('button', { type: 'button', class: 'fr-wk', title: titel, 'aria-label': titel,
      onmousedown: ev => ev.preventDefault(), onclick: aktion }, inhalt);
    const datei = el('input', { type: 'file', accept: 'image/png,image/jpeg,image/gif', hidden: true });
    const bildEinfuegen = async dateien => {
      for (const d of dateien) {
        try {
          const r = await bildHochladen(d);
          zurueck();
          document.execCommand('insertHTML', false, '<img src="' + r.url + '" alt="" style="width:60%">');
          merkeAuswahl();
        } catch (e) { L.meldung(e.message, true); }
      }
    };
    datei.addEventListener('change', () => { bildEinfuegen([...datei.files]); datei.value = ''; });
    feld.addEventListener('paste', ev => {
      const bilder = [...(ev.clipboardData ? ev.clipboardData.files : [])].filter(f => /^image\//.test(f.type));
      if (bilder.length) { ev.preventDefault(); merkeAuswahl(); bildEinfuegen(bilder); }
    });
    feld.addEventListener('drop', ev => {
      const bilder = [...(ev.dataTransfer ? ev.dataTransfer.files : [])].filter(f => /^image\//.test(f.type));
      if (!bilder.length) return;
      ev.preventDefault();
      const r = document.caretRangeFromPoint ? document.caretRangeFromPoint(ev.clientX, ev.clientY) : null;
      if (r) auswahl = r;
      bildEinfuegen(bilder);
    });
    feld.addEventListener('click', ev => {
      const img = ev.target.closest('img');
      if (!img) return;
      L.menue(ev, 'Bild', [
        ...[25, 40, 60, 80, 100].map(p => ['spalten', 'Breite ' + p + ' %', () => { img.style.width = p + '%'; img.removeAttribute('width'); }]),
        ['muell', 'Bild entfernen', () => img.remove(), 'warnen'],
      ]);
    });
    const zeichen = ev => L.menue(ev, 'Zeichen einfügen', ZEICHEN.map(z => ['plus', z, () => befehl('insertText', z)]));
    const formel = () => {
      zurueck();
      const s = getSelection().toString();
      document.execCommand('insertText', false, '$$' + (s || 'U = R \\cdot I') + '$$');
    };
    const leiste = el('div', { class: 'fr-leiste', role: 'toolbar', 'aria-label': 'Formatierung' },
      knopf(el('b', { text: 'B' }), 'Fett', () => befehl('bold')),
      knopf(el('i', { text: 'I' }), 'Kursiv', () => befehl('italic')),
      knopf(el('span', {}, 'x', el('sup', { text: '2' })), 'Hochgestellt', () => befehl('superscript')),
      knopf(el('span', {}, 'x', el('sub', { text: '2' })), 'Tiefgestellt', () => befehl('subscript')),
      klein ? null : knopf('• Liste', 'Aufzählung', () => befehl('insertUnorderedList')),
      klein ? null : knopf('1. Liste', 'Nummerierte Liste', () => befehl('insertOrderedList')),
      knopf('Ω µ π', 'Sonderzeichen', zeichen),
      knopf('$$ Formel', 'Formel in LaTeX (Moodle zeigt sie mit MathJax)', formel),
      klein ? null : knopf('Bild', 'Bild einfügen (auch mit Strg+V oder durch Hineinziehen)', () => { merkeAuswahl(); datei.click(); }),
      knopf('⌫ Format', 'Formatierung entfernen', () => befehl('removeFormat')), datei);
    const rahmen = el('div', { class: 'fr-editor' + (klein ? ' kompakt' : '') }, leiste, feld);
    return { element: rahmen, feld, wert: () => feld.innerHTML.trim() };
  }

  // --- Sammlung ---

  async function zeigen(o) {
    ort = o;
    F.bg = F.bg || Number(gemerkt('bg')) || null;
    F.kategorie = F.kategorie || Number(gemerkt('kategorie')) || null;
    await laden();
  }

  async function laden() {
    F.daten = await L.api('GET', '/api/fragen' + (F.bg ? '?bildungsgang=' + F.bg : ''));
    F.bg = F.daten.bildungsgang_id;
    const alle = alleKategorien();
    if (!alle.some(k => k.id === F.kategorie)) F.kategorie = alle.length ? alle[0].id : null;
    F.aufgaben = F.kategorie ? (await L.api('GET', '/api/fragen/kategorie/' + F.kategorie)).aufgaben : [];
    zeichnen();
  }

  function alleKategorien() {
    return (F.daten ? F.daten.lernfelder : []).flatMap(lf => lf.kategorien.map(k => Object.assign({ lernfeld: lf }, k)));
  }

  function kategorieName(id) {
    const k = alleKategorien().find(x => x.id === id);
    if (!k) return '';
    const pfad = [];
    for (let x = k; x; x = alleKategorien().find(y => y.id === x.eltern_id)) pfad.unshift(x.name);
    return k.lernfeld.nummer + ' › ' + pfad.join(' › ');
  }

  function zeichnen() {
    const d = F.daten;
    if (!d.bildungsgaenge.length) {
      return L.setzen(ort, el('div', { class: 'leer', text: 'Es gibt noch keine Bildungsgänge. Die legt die Schulleitung bzw. ein Admin in den Grunddaten an.' }));
    }
    const kopf = el('div', { class: 'werkzeug' },
      d.bildungsgaenge.length > 1 ? el('div', { class: 'segment', role: 'group', 'aria-label': 'Bildungsgang' }, d.bildungsgaenge.map(b =>
        el('button', { type: 'button', class: b.id === F.bg ? 'an' : null, onclick: async () => { F.bg = b.id; merken('bg', b.id); F.kategorie = null; await laden(); } },
          b.kuerzel || b.name))) : el('b', { text: d.bildungsgaenge[0].name }),
      el('span', { class: 'rechts zeile' },
        el('button', { type: 'button', onclick: vorgabenDialog }, L.symbol('einstellungen'), 'Standardwerte'),
        el('button', { type: 'button', onclick: importDialog }, L.symbol('laden'), 'Moodle-XML einlesen')));
    const baum = el('nav', { class: 'fr-baum karte', 'aria-label': 'Kategorien' });
    if (!d.lernfelder.length) baum.append(el('p', { class: 'leise klein', text: 'In diesem Bildungsgang gibt es noch keine Lernfelder.' }));
    d.lernfelder.forEach(lf => {
      baum.append(el('div', { class: 'fr-lf' }, el('b', { text: lf.nummer + ' ' + lf.name }), el('small', { class: 'leise', text: String(lf.aufgaben) }),
        el('button', { type: 'button', class: 'fr-mini', title: 'Kategorie (Thema) anlegen', 'aria-label': 'Kategorie in ' + lf.nummer + ' anlegen',
          onclick: () => kategorieDialog({ lernfeld_id: lf.id }) }, L.symbol('plus'))));
      const ebene = (eltern, tiefe) => lf.kategorien.filter(k => (k.eltern_id || null) === eltern).forEach(k => {
        baum.append(el('button', { type: 'button', class: 'fr-kat' + (k.id === F.kategorie ? ' an' : ''), style: 'padding-left:' + (12 + tiefe * 16) + 'px',
          'aria-current': k.id === F.kategorie ? 'true' : null,
          onclick: async () => { F.kategorie = k.id; merken('kategorie', k.id); await laden(); } },
        el('span', { text: k.name }), el('small', { text: String(k.aufgaben) })));
        ebene(k.id, tiefe + 1);
      });
      ebene(null, 0);
      if (!lf.kategorien.length) baum.append(el('button', { type: 'button', class: 'fr-kat leise', style: 'padding-left:12px',
        onclick: () => kategorieDialog({ lernfeld_id: lf.id }) }, '+ Thema anlegen'));
    });
    L.setzen(ort, kopf, el('div', { class: 'fr-sammlung' }, baum, listeTeil()));
  }

  function listeTeil() {
    const k = alleKategorien().find(x => x.id === F.kategorie);
    if (!k) {
      return el('section', { class: 'karte' }, el('div', { class: 'leer' },
        'Lege links bei einem Lernfeld mit „+“ eine Kategorie (Thema) an oder lies Fragen aus Moodle ein (', el('b', { text: 'Moodle-XML einlesen' }), ').'));
    }
    const darfKat = F.daten.admin || k.besitzer_id === F.daten.ich;
    const kopf = el('div', { class: 'werkzeug' }, el('h2', { text: kategorieName(k.id) }),
      el('span', { class: 'rechts zeile' },
        el('button', { type: 'button', class: 'haupt', onclick: () => aufgabeOeffnen(null) }, L.symbol('plus'), 'Aufgabe'),
        el('button', { type: 'button', disabled: !F.aufgaben.length ? true : null, title: 'Alle Aufgaben dieser Kategorie (mit Unterkategorien) für den Import in Moodle',
          onclick: () => L.herunterladen('/api/fragen/export?kategorie=' + k.id).catch(e => L.meldung(e.message, true)) }, L.symbol('hoch'), 'Export (Moodle-XML)'),
        el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Weitere Aktionen', onclick: ev => L.menue(ev, k.name, [
          ['plus', 'Unterkategorie anlegen', () => kategorieDialog({ eltern_id: k.id })],
          darfKat ? ['stift', 'Umbenennen', () => kategorieDialog({ id: k.id, name: k.name })] : null,
          darfKat ? ['muell', 'Kategorie löschen', () => kategorieLoeschen(k), 'warnen'] : null,
        ]) }, L.symbol('mehr'))));
    const liste = F.aufgaben.length ? el('div', { class: 'fr-liste' }, F.aufgaben.map(a => {
      const zeile = el('button', { type: 'button', class: 'fr-aufgabe', onclick: () => aufgabeOeffnen(a.id) },
        el('span', { class: 'fr-a-text' }, el('b', { text: a.name }), a.vorschau ? el('span', { class: 'leise klein', text: a.vorschau }) : null),
        el('span', { class: 'fr-a-chips' },
          a.teile > 1 ? el('span', { class: 'chip blau', text: a.teile + ' Teile' }) : null,
          [...new Set(a.typen)].map(t => el('span', { class: 'chip' + (t === 'berechnet' ? ' blau' : t === 'roh' ? ' lila' : ''), text: TYP[t] || t })),
          !a.teile ? el('span', { class: 'chip', text: 'Beschreibung' }) : null,
          a.bilder ? el('span', { class: 'chip', text: a.bilder + ' Bild' + (a.bilder > 1 ? 'er' : '') }) : null,
          a.hinweise.map(h => el('span', { class: 'chip gelb', text: h })),
          a.darf ? null : el('span', { class: 'chip', text: a.besitzer })),
        el('span', { class: 'fr-pkt', text: a.teile ? zahlText(a.punkte) + ' P.' : '–' }));
      return L.kontext(zeile, ev => L.menue(ev, a.name, [
        ['stift', a.darf ? 'Bearbeiten' : 'Ansehen', () => aufgabeOeffnen(a.id)],
        ['kopie', a.darf ? 'Kopie anlegen' : 'Übernehmen (eigene Kopie)', () => kopieren(a)],
        ['hoch', 'Export (Moodle-XML)', () => L.herunterladen('/api/fragen/export?aufgabe=' + a.id).catch(e => L.meldung(e.message, true))],
        a.darf ? ['muell', 'Löschen', () => aufgabeLoeschen(a), 'warnen'] : null,
      ]));
    })) : el('div', { class: 'leer', text: 'Noch keine Aufgaben in dieser Kategorie.' });
    const summe = F.aufgaben.reduce((s, a) => s + a.punkte, 0);
    return el('section', { class: 'karte stapel', style: 'gap:12px' }, kopf, liste,
      F.aufgaben.length ? el('p', { class: 'leise klein', text: F.aufgaben.length + ' Aufgabe(n) · zusammen ' + zahlText(summe) +
        ' Punkte · Rechtsklick bzw. langes Antippen für weitere Aktionen' }) : null);
  }

  async function kategorieDialog(k) {
    const name = el('input', { type: 'text', value: k.name || '', maxlength: 100, required: true });
    const r = await L.dialog({ titel: k.id ? 'Kategorie umbenennen' : (k.eltern_id ? 'Unterkategorie anlegen' : 'Kategorie (Thema) anlegen'),
      inhalt: L.feld('Name', name, 'Wie in der Moodle-Fragensammlung, z. B. „Sensortechnik“.'),
      speichern: () => L.api('POST', '/api/fragen/kategorie' + (k.id ? '/' + k.id : ''), Object.assign({}, k, { name: name.value })) });
    if (r) { if (!k.id) F.kategorie = r.id; await laden(); }
  }

  async function kategorieLoeschen(k) {
    const r = await L.dialog({ titel: 'Kategorie löschen', gefaehrlich: true, knopf: 'Löschen',
      inhalt: el('p', {}, '„' + k.name + '“ mit allen Unterkategorien und ', el('b', { text: 'allen Aufgaben darin' }), ' löschen?'),
      speichern: () => L.api('POST', '/api/fragen/kategorie/' + k.id + '/loeschen', {}) });
    if (r) { F.kategorie = null; await laden(); }
  }

  async function aufgabeLoeschen(a) {
    const r = await L.dialog({ titel: 'Aufgabe löschen', gefaehrlich: true, knopf: 'Löschen', inhalt: el('p', { text: '„' + a.name + '“ löschen?' }),
      speichern: () => L.api('POST', '/api/aufgabe/' + a.id + '/loeschen', {}) });
    if (r) await laden();
  }

  async function kopieren(a) {
    try {
      const r = await L.api('POST', '/api/aufgabe/' + a.id + '/kopieren', {});
      L.meldung(a.darf ? 'Kopie angelegt.' : 'Übernommen – die Kopie gehört dir.');
      await laden();
      aufgabeOeffnen(r.id);
    } catch (e) { L.meldung(e.message, true); }
  }

  // --- Aufgabe bearbeiten ---

  function neuerTeil(typ) {
    const v = F.daten.vorgaben;
    const t = { id: null, typ, name: '', text: '', punkte: 1, abzug: typ === 'freitext' ? 0 : v.abzug, feedback: '', daten: {} };
    if (typ === 'multichoice') t.daten = { einzeln: true, mischen: true, nummerierung: 'abc',
      antworten: [0, 1, 2, 3].map(i => ({ text: '', anteil: i === 0 ? 100 : 0, feedback: '' })) };
    if (typ === 'numerisch') t.daten = { antworten: [{ wert: '', toleranz: v.toleranz, toleranzart: v.toleranzart, anteil: 100, feedback: '' }],
      einheiten: [], anzeige: 'auswahl', einheit_abzug: v.einheit_abzug, einheit_bewertung: 1, einheit_links: false };
    if (typ === 'freitext') t.daten = { format: 'editor', pflicht: true, zeilen: 10, anhaenge: 0, bewertungshinweis: '', vorlage: '' };
    return t;
  }

  async function aufgabeOeffnen(id) {
    let a;
    try {
      a = id ? await L.api('GET', '/api/aufgabe/' + id)
        : { id: null, name: '', text: '', bauart: '', kategorie_id: F.kategorie, darf: true, teile: [neuerTeil('multichoice')] };
    } catch (e) { return L.meldung(e.message, true); }
    if (!a.darf) return aufgabeAnsehen(a);
    const r = await aufgabeEditor(a);
    if (r) { F.kategorie = r.kategorie_id; await laden(); }
  }

  function aufgabeAnsehen(a) {
    return L.dialog({ titel: a.name, breit: true, knopf: 'Übernehmen (eigene Kopie)', abbrechen: 'Schließen',
      inhalt: el('div', { class: 'stapel', style: 'gap:10px' },
        el('p', { class: 'leise klein', text: 'Von ' + (a.besitzer || 'unbekannt') + ' · ' + (a.kategorie_pfad || []).join(' › ') +
          '. Ändern kann nur, wer die Aufgabe angelegt hat. Mit „Übernehmen“ bekommst du eine eigene Kopie.' }),
        a.text ? ansicht(a.text) : null,
        a.teile.map((t, i) => el('div', { class: 'fr-teil-ansicht' },
          el('div', { class: 'zeile' }, a.teile.length > 1 ? el('span', { class: 'fr-bu', text: String.fromCharCode(65 + i) }) : null,
            el('span', { class: 'chip', text: TYP[t.typ] }), el('span', { class: 'leise rechts', text: zahlText(t.punkte) + ' P.' })),
          ansicht(t.text)))),
      speichern: () => kopieren(Object.assign({ darf: false }, a)) });
  }

  function kategorieWahl(aktuell) {
    const w = el('select', { required: true });
    F.daten.lernfelder.forEach(lf => {
      const g = el('optgroup', { label: lf.nummer + ' ' + lf.name });
      const ebene = (eltern, tiefe) => lf.kategorien.filter(k => (k.eltern_id || null) === eltern).forEach(k => {
        g.append(el('option', { value: k.id, selected: k.id === aktuell ? true : null, text: '  '.repeat(tiefe) + k.name }));
        ebene(k.id, tiefe + 1);
      });
      ebene(null, 0);
      if (g.children.length) w.append(g);
    });
    return w;
  }

  function aufgabeEditor(a) {
    const name = el('input', { type: 'text', value: a.name, maxlength: 200, required: true, placeholder: 'z. B. Transistor mit Heizung' });
    const kat = kategorieWahl(a.kategorie_id);
    const bauart = el('select', {},
      el('option', { value: '', text: 'Beschreibung + Einzelfragen (Standard)' }),
      el('option', { value: 'einzeln', text: 'Ausgangstext bei jeder Teilaufgabe' }));
    bauart.value = a.bauart === 'einzeln' ? 'einzeln' : '';
    const ausgang = editor(a.text, { platzhalter: 'Ausgangssituation, gilt für alle Teilaufgaben (mit Bild)' });
    const teile = a.teile.map(t => teilEditor(t));
    const teilOrt = el('div', { class: 'stapel', style: 'gap:12px' });
    const ausgangOrt = el('div', { class: 'stapel', style: 'gap:6px' });
    const mehrOrt = el('div');
    const summe = el('span', { class: 'leise' });

    let mehr = !!a.text || teile.length !== 1;
    const mehrteilig = () => mehr || teile.length !== 1 || ausgang.wert() !== '';
    const neuZeichnen = () => {
      const mt = mehrteilig();
      ausgangOrt.hidden = !mt;
      L.setzen(teilOrt, teile.map((t, i) => {
        t.setzeKopf(mt ? String.fromCharCode(65 + i) : null, [
          i > 0 ? ['hoch_pfeil', 'Nach oben', () => { teile.splice(i - 1, 0, teile.splice(i, 1)[0]); neuZeichnen(); }] : null,
          i < teile.length - 1 ? ['runter_pfeil', 'Nach unten', () => { teile.splice(i + 1, 0, teile.splice(i, 1)[0]); neuZeichnen(); }] : null,
          teile.length > 1 || mt ? ['muell', 'Teilaufgabe entfernen', () => { teile.splice(i, 1); neuZeichnen(); }, 'warnen'] : null,
        ]);
        return t.element;
      }));
      L.setzen(mehrOrt, el('div', { class: 'zeile' },
        el('button', { type: 'button', onclick: ev => L.menue(ev, mt ? 'Teilaufgabe' : 'Weitere Teilaufgabe (mehrteilige Aufgabe)',
          NEU.map(typ => ['plus', TYP[typ], () => { teile.push(teilEditor(neuerTeil(typ))); mehr = true; neuZeichnen(); }])) },
        L.symbol('plus'), mt ? 'Teilaufgabe' : 'Teilaufgabe (mehrteilig)'),
        mt ? L.feld('Bauart in Moodle', bauart) : null, summe));
      punkteZeigen();
    };
    const punkteZeigen = () => {
      let s = 0;
      teile.forEach(t => { const p = Number(String(t.punkte.value).replace(',', '.')); if (Number.isFinite(p)) s += p; });
      summe.textContent = teile.length > 1 ? 'zusammen ' + zahlText(s) + ' Punkte' : '';
    };
    teilOrt.addEventListener('input', punkteZeigen);
    ausgangOrt.append(el('div', { class: 'fr-label', text: 'Ausgangstext (für alle Teilaufgaben)' }), ausgang.element);
    neuZeichnen();
    const inhalt = el('div', { class: 'stapel fr-bearbeiten', style: 'gap:14px' },
      el('div', { class: 'fr-zwei' }, L.feld('Name', name), L.feld('Kategorie', kat)),
      ausgangOrt, teilOrt, mehrOrt,
      a.quelle === 'moodle' ? el('p', { class: 'leise klein', text: 'Aus Moodle eingelesen.' }) : null);
    return L.dialog({ titel: a.id ? 'Aufgabe bearbeiten' : 'Neue Aufgabe', breit: true, inhalt, fokus: !a.id,
      weitere: a.id ? [{ text: 'Löschen', klasse: 'warnen', speichern: async () => {
        if (!confirm('Aufgabe „' + a.name + '“ löschen?')) throw new Error('Nicht gelöscht.');
        await L.api('POST', '/api/aufgabe/' + a.id + '/loeschen', {});
        return { kategorie_id: a.kategorie_id };
      } }] : [],
      speichern: async () => {
        const daten = { name: name.value, kategorie_id: Number(kat.value), bauart: bauart.value,
          text: mehrteilig() ? ausgang.wert() : '', teile: teile.map(t => t.wert()) };
        const r = await L.api('POST', '/api/aufgabe' + (a.id ? '/' + a.id : ''), daten);
        L.meldung('Gespeichert.');
        return { id: r.id, kategorie_id: daten.kategorie_id };
      } });
  }

  // Editor einer Teilaufgabe: { element, punkte, setzeKopf(buchstabe, menue), wert() }
  function teilEditor(t) {
    const typWahl = t.id ? null : el('select', {}, NEU.map(x => el('option', { value: x, text: TYP[x], selected: x === t.typ ? true : null })));
    const text = t.typ === 'roh' ? null : editor(t.text, { platzhalter: 'Fragetext' });
    const punkte = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(t.punkte), class: 'fr-zahl', 'aria-label': 'Punkte' });
    const kopf = el('div', { class: 'fr-teil-kopf' });
    const fach = el('div', { class: 'stapel', style: 'gap:10px' });
    let typDaten = typFelder(t);
    L.setzen(fach, typDaten.element);
    if (typWahl) typWahl.addEventListener('change', () => {
      const neu = neuerTeil(typWahl.value);
      t.typ = neu.typ; t.daten = neu.daten; t.abzug = neu.abzug;
      typDaten = typFelder(t);
      L.setzen(fach, typDaten.element);
    });
    const element = el('fieldset', { class: 'fr-teil' }, kopf,
      t.typ === 'roh' ? el('div', { class: 'banner' }, 'Fragetyp „' + (t.daten.moodle_typ || '?') + '“ aus Moodle: wird unverändert wieder exportiert. ',
        'Bearbeiten lassen sich hier nur die Punkte.', ansicht(t.text)) : text.element, fach);
    return {
      element, punkte,
      setzeKopf(buchstabe, menue) {
        L.setzen(kopf, buchstabe ? el('span', { class: 'fr-bu', text: buchstabe }) : null,
          typWahl ? L.feld('Fragetyp', typWahl) : el('span', { class: 'chip' + (t.typ === 'berechnet' ? ' blau' : ''), text: TYP[t.typ] }),
          el('label', { class: 'fr-punkte' }, 'Punkte', punkte),
          menue.some(Boolean) ? el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Teilaufgabe verschieben oder entfernen',
            onclick: ev => L.menue(ev, 'Teilaufgabe', menue) }, L.symbol('mehr')) : null);
      },
      wert() {
        return { id: t.id, typ: t.typ, name: t.name || '', text: text ? text.wert() : '', punkte: zahl(punkte.value, 'die Punkte'),
          abzug: t.abzug, feedback: t.feedback || '', daten: typDaten.wert() };
      },
    };
  }

  function typFelder(t) {
    if (t.typ === 'multichoice') return mcFelder(t.daten);
    if (t.typ === 'numerisch') return numFelder(t.daten);
    if (t.typ === 'freitext') return freitextFelder(t.daten);
    if (t.typ === 'berechnet') return berechnetAnsicht(t.daten);
    return { element: null, wert: () => ({}) };
  }

  // Multiple Choice: eine oder mehrere richtig; Anteile wie in Moodle (richtig 100 % bzw. 100/k, falsch 0 bzw. negativ)
  function mcFelder(d) {
    const antworten = d.antworten.map(x => Object.assign({}, x));
    let einzeln = d.einzeln !== false;
    const mischen = el('input', { type: 'checkbox', checked: d.mischen !== false ? true : null });
    const listeOrt = el('div', { class: 'fr-antworten' });
    const editoren = [];
    const art = el('div', { class: 'segment', role: 'group', 'aria-label': 'Richtige Antworten' });
    const anteileRechnen = () => {
      const richtig = antworten.filter(x => x.anteil > 0).length || 1;
      const falsch = antworten.length - richtig;
      antworten.forEach(x => { x.anteil = x.anteil > 0 ? (einzeln ? 100 : 100 / richtig) : (einzeln || !falsch ? 0 : -100 / falsch); });
    };
    const zeichnen = () => {
      L.setzen(art, [[true, 'eine richtig'], [false, 'mehrere richtig']].map(([w, txt]) =>
        el('button', { type: 'button', class: einzeln === w ? 'an' : null, onclick: () => {
          if (einzeln === w) return;
          einzeln = w;
          if (einzeln) { const i = antworten.findIndex(x => x.anteil > 0); antworten.forEach((x, j) => { x.anteil = j === Math.max(0, i) ? 100 : 0; }); }
          anteileRechnen(); zeichnen();
        } }, txt)));
      editoren.length = 0;
      L.setzen(listeOrt, antworten.map((x, i) => {
        const ed = editor(x.text, { klein: true, platzhalter: 'Antwort ' + String.fromCharCode(97 + i) });
        editoren.push(ed);
        const wahl = el('input', { type: einzeln ? 'radio' : 'checkbox', name: 'mc-richtig', checked: x.anteil > 0 ? true : null,
          'aria-label': 'Antwort ' + (i + 1) + ' ist richtig', onchange: () => {
            antworten.forEach((y, j) => { y.text = editoren[j].wert(); });
            if (einzeln) antworten.forEach((y, j) => { y.anteil = j === i ? 100 : 0; });
            else x.anteil = wahl.checked ? 1 : 0;
            anteileRechnen(); zeichnen();
          } });
        return el('div', { class: 'fr-antwort' + (x.anteil > 0 ? ' richtig' : '') },
          el('label', { class: 'fr-richtig', title: 'richtig' }, wahl), ed.element,
          el('span', { class: 'leise klein fr-anteil', text: (x.anteil > 0 ? '+' : '') + zahlText(Math.round(x.anteil * 100) / 100) + ' %' }),
          el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Antwort entfernen', disabled: antworten.length <= 2 ? true : null,
            onclick: () => { antworten.forEach((y, j) => { y.text = editoren[j].wert(); }); antworten.splice(i, 1); anteileRechnen(); zeichnen(); } },
          L.symbol('muell')));
      }));
    };
    zeichnen();
    const plus = el('button', { type: 'button', onclick: () => {
      antworten.forEach((y, j) => { y.text = editoren[j].wert(); });
      antworten.push({ text: '', anteil: 0, feedback: '' }); anteileRechnen(); zeichnen();
    } }, L.symbol('plus'), 'Antwort');
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' },
        el('div', { class: 'zeile' }, art, el('label', { class: 'zeile' }, mischen, 'Antworten mischen')),
        listeOrt, el('div', { class: 'zeile' }, plus, el('span', { class: 'leise klein', text: 'Haken = richtige Antwort' }))),
      wert: () => ({ einzeln, mischen: mischen.checked, nummerierung: d.nummerierung || 'abc',
        antworten: antworten.map((x, j) => ({ text: editoren[j].wert(), anteil: x.anteil, feedback: x.feedback || '' })) }),
    };
  }

  // Numerisch: Antwort in der Grundeinheit, Toleranz, Einheiten als Auswahlmenue (Grundeinheit + Vorsatzzeichen)
  function numFelder(d) {
    const a0 = d.antworten[0] || { wert: '', toleranz: 1, toleranzart: 'relativ', anteil: 100 };
    const weitere = d.antworten.slice(1);
    const wert = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(a0.wert), required: true, placeholder: 'z. B. 0,001067' });
    const tol = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(a0.toleranz), class: 'fr-zahl' });
    const tolArt = el('select', {}, el('option', { value: 'relativ', text: '% relativ' }), el('option', { value: 'absolut', text: 'absolut' }));
    tolArt.value = a0.toleranzart === 'relativ' ? 'relativ' : 'absolut';
    let einheiten = (d.einheiten || []).map(e => Object.assign({}, e));
    const anzeige = el('select', {}, el('option', { value: 'auswahl', text: 'Auswahlmenü (Drop-down)' }),
      el('option', { value: 'eingabe', text: 'Eingabefeld' }), el('option', { value: 'keine', text: 'keine Einheit' }));
    anzeige.value = d.anzeige || 'auswahl';   // neue Fragen: Auswahlmenue; ohne Einheiten wird beim Speichern 'keine'
    const abzug = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(Math.round((d.einheit_abzug ?? 0.1) * 1000) / 10), class: 'fr-zahl' });
    const einheitOrt = el('div', { class: 'stapel', style: 'gap:8px' });
    const tabelle = el('div');
    const grund = () => (einheiten[0] || {}).name || '';
    const vorsatzVon = name => { const g = grund(); return g && name.endsWith(g) ? name.slice(0, name.length - g.length) : null; };
    const ausVorsaetzen = (g, vs) => {
      const alte = Object.fromEntries(einheiten.map(e => [e.name, e]));
      einheiten = ['', ...Object.keys(VORSATZ).filter(v => v !== '' && vs.includes(v))].map(v => alte[v + g] || { name: v + g, faktor: VORSATZ[v] });
      zeichnen();
    };
    const zeichnen = () => {
      const g = grund();
      const vorgabe = (F.daten.vorgaben.vorsaetze || {})[g];
      const aktiv = einheiten.map(e => vorsatzVon(e.name)).filter(v => v !== null);
      const grundEingabe = el('input', { type: 'text', value: g, class: 'fr-einheit', 'aria-label': 'Grundeinheit', placeholder: 'z. B. A',
        onchange: ev => ausVorsaetzen(ev.target.value.trim(), aktiv) });
      let w;
      try { w = zahl(wert.value, 'die Antwort'); } catch (e) { w = null; }
      L.setzen(einheitOrt, anzeige.value === 'keine' ? null : [
        el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Grundeinheit' }), grundEingabe,
          GRUNDEINHEITEN.map(x => el('button', { type: 'button', class: 'chip' + (x === g ? ' blau' : ''),
            onclick: () => ausVorsaetzen(x, (F.daten.vorgaben.vorsaetze || {})[x] || ['']) }, x))),
        g ? el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Vorsatzzeichen' }),
          Object.keys(VORSATZ).map(v => el('button', { type: 'button', class: 'chip' + (aktiv.includes(v) ? ' blau' : ''), 'aria-pressed': aktiv.includes(v) ? 'true' : 'false',
            disabled: v === '' ? true : null,
            onclick: () => ausVorsaetzen(g, aktiv.includes(v) ? aktiv.filter(x => x !== v) : aktiv.concat([v])) }, v || 'ohne (' + g + ')')),
          vorgabe ? el('span', { class: 'leise klein', text: 'Standard für ' + g + ': ' + vorgabe.map(v => v + g).join(' · ') }) : null) : null,
        einheiten.length ? el('table', { class: 'fr-tab' }, el('thead', {}, el('tr', {}, el('th', { text: 'Einheit' }), el('th', { text: 'Faktor für Moodle' }),
          el('th', { text: 'richtig wäre' }), el('th'))),
        el('tbody', {}, einheiten.map((e, i) => el('tr', {},
          el('td', {}, el('input', { type: 'text', value: e.name, class: 'fr-einheit', 'aria-label': 'Einheit', onchange: ev => { e.name = ev.target.value.trim(); zeichnen(); } })),
          el('td', {}, el('input', { type: 'text', inputmode: 'decimal', value: zahlText(e.faktor), class: 'fr-faktor', readonly: i === 0 ? true : null,
            'aria-label': 'Faktor', onchange: ev => { try { e.faktor = zahl(ev.target.value, 'den Faktor'); } catch (f) { L.meldung(f.message, true); } zeichnen(); } })),
          el('td', { class: 'leise', text: w === null ? '' : zahlText(w * e.faktor) + ' ' + e.name }),
          el('td', {}, i ? el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Einheit entfernen', onclick: () => { einheiten.splice(i, 1); zeichnen(); } },
            L.symbol('muell')) : null))))) : null,
        einheiten.length ? el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => { einheiten.push({ name: '', faktor: 1 }); zeichnen(); } },
          L.symbol('plus'), 'eigene Einheit'),
        el('label', { class: 'zeile' }, 'Abzug bei falscher Einheit', abzug, '%')) : null,
        einheiten.some(e => /ω$/.test(e.name)) ? el('div', { class: 'banner warnung', text: 'ω ist die Kreisfrequenz. Für Ohm bitte Ω verwenden.' }) : null,
        einheiten.some(e => /[$\\]/.test(e.name)) ? el('div', { class: 'banner warnung', text: 'LaTeX in Einheiten zeigt das Auswahlmenü in Moodle nicht als Formel. Besser einfache Zeichen (µ, Ω).' }) : null,
      ]);
    };
    anzeige.addEventListener('change', zeichnen);
    wert.addEventListener('change', zeichnen);
    zeichnen();
    return {
      element: el('div', { class: 'stapel', style: 'gap:10px' },
        el('div', { class: 'fr-drei' }, L.feld('Richtige Antwort (in der Grundeinheit)', wert),
          L.feld('Toleranz', el('span', { class: 'zeile' }, tol, tolArt), 'Moodle zählt Antworten in diesem Bereich als richtig.'),
          L.feld('Einheit', anzeige)),
        tabelle, einheitOrt,
        Number(String(tol.value).replace(',', '.')) === 0 ? el('div', { class: 'banner', text: 'Toleranz 0: Nur der exakte Wert zählt. Bei gerundeten Ergebnissen besser eine kleine Toleranz (z. B. 1 %).' }) : null),
      wert: () => {
        const anz = anzeige.value;
        const liste = anz === 'keine' ? [] : einheiten.filter(e => e.name);
        return { antworten: [{ wert: zahl(wert.value, 'die richtige Antwort'), toleranz: zahl(tol.value || 0, 'die Toleranz'), toleranzart: tolArt.value,
          anteil: 100, feedback: a0.feedback || '' }].concat(weitere),
        einheiten: liste, anzeige: liste.length ? anz : 'keine', einheit_abzug: zahl(abzug.value || 0, 'den Abzug') / 100,
        einheit_bewertung: d.einheit_bewertung || 1, einheit_links: !!d.einheit_links };
      },
    };
  }

  function freitextFelder(d) {
    const zeilen = el('input', { type: 'number', min: 2, max: 60, value: d.zeilen || 10, class: 'fr-zahl' });
    const hinweis = editor(d.bewertungshinweis, { platzhalter: 'Musterlösung bzw. Erwartungshorizont (sehen nur Lehrkräfte)' });
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' },
        el('div', { class: 'fr-label', text: 'Bewertungshinweis' }), hinweis.element,
        el('label', { class: 'zeile' }, 'Antwortfeld', zeilen, 'Zeilen')),
      wert: () => ({ format: d.format || 'editor', pflicht: d.pflicht !== false, zeilen: Number(zeilen.value) || 10, anhaenge: d.anhaenge || 0,
        bewertungshinweis: hinweis.wert(), vorlage: d.vorlage || '' }),
    };
  }

  // Berechnete Fragen: in Stufe 1 nur ansehen (Formel-Editor mit Variablen folgt), Text und Punkte bleiben aenderbar
  function berechnetAnsicht(d) {
    const tol = a => a.toleranzart === 1 ? zahlText(a.toleranz * 100) + ' % relativ' : zahlText(a.toleranz) + (a.toleranzart === 2 ? ' absolut' : ' geometrisch');
    const rund = a => a.stellen + (a.format === 2 ? ' signifikante Stellen' : ' Nachkommastellen');
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' },
        d.antworten.map(a => el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Formel' }), el('code', { class: 'fr-formel', text: a.formel }),
          el('span', { class: 'leise klein', text: 'Toleranz ' + tol(a) + ' · Ergebnis auf ' + rund(a) }))),
        el('table', { class: 'fr-tab' }, el('thead', {}, el('tr', {}, ['Variable', 'von', 'bis', 'Nachkommastellen', 'Wertesätze', 'Beispiele'].map(x => el('th', { text: x })))),
          el('tbody', {}, d.variablen.map(v => el('tr', {}, el('td', {}, el('b', { text: '{' + v.name + '}' })), el('td', { text: zahlText(v.min) }),
            el('td', { text: zahlText(v.max) }), el('td', { text: String(v.stellen) }), el('td', { text: String(v.werte.length) }),
            el('td', { class: 'leise', text: v.werte.slice(0, 4).map(zahlText).join(' · ') }))))),
        d.einheiten && d.einheiten.length ? el('div', { class: 'leise klein', text: 'Einheiten: ' + d.einheiten.map(e => e.name).join(' · ') +
          (d.anzeige === 'auswahl' ? ' (Auswahlmenü)' : '') }) : null,
        el('div', { class: 'banner', text: 'Formel und Variablen bearbeiten kommt mit dem Formel-Editor (Stufe 2). Beim Export bleibt alles wie aus Moodle.' })),
      wert: () => ({}),
    };
  }

  // --- Standardwerte ---

  async function vorgabenDialog() {
    const v = F.daten.vorgaben;
    const tol = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(v.toleranz), class: 'fr-zahl' });
    const tolArt = el('select', {}, el('option', { value: 'relativ', text: '% relativ' }), el('option', { value: 'absolut', text: 'absolut' }));
    tolArt.value = v.toleranzart;
    const stellen = el('input', { type: 'number', min: 1, max: 10, value: v.stellen, class: 'fr-zahl' });
    const stellenArt = el('select', {}, el('option', { value: 'signifikant', text: 'signifikante Stellen' }), el('option', { value: 'nachkomma', text: 'Nachkommastellen' }));
    stellenArt.value = v.stellenart;
    const eAbzug = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(Math.round(v.einheit_abzug * 1000) / 10), class: 'fr-zahl' });
    const abzug = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(Math.round(v.abzug * 1000) / 10), class: 'fr-zahl' });
    const vs = JSON.parse(JSON.stringify(v.vorsaetze || {}));
    const vsOrt = el('div', { class: 'stapel', style: 'gap:6px' });
    const vsZeichnen = () => L.setzen(vsOrt, Object.keys(vs).map(g => el('div', { class: 'zeile' }, el('b', { class: 'fr-einheit', text: g }),
      Object.keys(VORSATZ).map(p => el('button', { type: 'button', class: 'chip' + (vs[g].includes(p) ? ' blau' : ''), 'aria-pressed': vs[g].includes(p) ? 'true' : 'false',
        onclick: () => { vs[g] = vs[g].includes(p) ? vs[g].filter(x => x !== p) : vs[g].concat([p]); vsZeichnen(); } }, p + g)),
      el('button', { type: 'button', class: 'fr-mini', 'aria-label': g + ' entfernen', onclick: () => { delete vs[g]; vsZeichnen(); } }, L.symbol('muell')))),
    el('div', { class: 'zeile' }, el('select', { 'aria-label': 'Grundeinheit hinzufügen', onchange: ev => { if (ev.target.value) { vs[ev.target.value] = ['']; vsZeichnen(); } } },
      el('option', { value: '', text: '+ Grundeinheit …' }), GRUNDEINHEITEN.filter(g => !vs[g]).map(g => el('option', { value: g, text: g })))));
    vsZeichnen();
    const r = await L.dialog({ titel: 'Standardwerte für neue Fragen', breit: true,
      inhalt: el('div', { class: 'stapel', style: 'gap:12px' },
        el('p', { class: 'leise klein', text: 'Gelten für deine neuen Fragen und lassen sich in jeder Frage ändern.' }),
        el('div', { class: 'fr-zwei' },
          L.feld('Toleranz numerischer Antworten', el('span', { class: 'zeile' }, tol, tolArt)),
          L.feld('Rundung berechneter Ergebnisse', el('span', { class: 'zeile' }, stellen, stellenArt), 'Für den Formel-Editor (Stufe 2) und den Papiertest.'),
          L.feld('Abzug bei falscher Einheit (%)', eAbzug), L.feld('Abzug je weiterem Versuch (%)', abzug, 'Moodle „Abzug für jeden falschen Versuch“.')),
        el('div', { class: 'fr-label', text: 'Vorsatzzeichen im Auswahlmenü je Grundeinheit' }), vsOrt),
      speichern: () => L.api('POST', '/api/fragen/vorgaben', { toleranz: tol.value, toleranzart: tolArt.value, stellen: stellen.value,
        stellenart: stellenArt.value, einheit_abzug: zahl(eAbzug.value, 'den Abzug') / 100, abzug: zahl(abzug.value, 'den Abzug') / 100, vorsaetze: vs }) });
    if (r) { F.daten.vorgaben = r.vorgaben; L.meldung('Standardwerte gespeichert.'); }
  }

  // --- Import aus Moodle ---

  async function importDialog() {
    let xml = null;
    const datei = el('input', { type: 'file', accept: '.xml,text/xml,application/xml' });
    const lfWahl = el('select', {}, el('option', { value: '', text: 'aus der Datei (Lernfeld im Kategoriepfad)' }),
      F.daten.lernfelder.map(lf => el('option', { value: lf.id, text: lf.nummer + ' ' + lf.name })));
    const doppelt = el('select', {}, el('option', { value: 'ueberspringen', text: 'überspringen' }), el('option', { value: 'neu', text: 'trotzdem neu anlegen' }));
    const vorschau = el('div', { class: 'stapel', style: 'gap:10px' });
    const pruefen = async () => {
      if (!xml) return;
      L.setzen(vorschau, el('p', { class: 'leise', text: 'Wird geprüft …' }));
      try {
        const v = await L.api('POST', '/api/fragen/import/pruefen', { xml, bildungsgang_id: F.bg, lernfeld_id: lfWahl.value || null });
        L.setzen(vorschau,
          el('div', { class: 'banner gruen' }, el('b', { text: v.fragen + ' Fragen → ' + v.aufgaben + ' Aufgaben' }),
            ' · ' + Object.entries(v.typen).map(([t, n]) => n + ' ' + t).join(' · ') +
            (v.bilder.anzahl ? ' · ' + v.bilder.anzahl + ' Bilder' + (v.bilder.gross ? ' (' + v.bilder.gross + ' große werden verkleinert)' : '') : '')),
          v.mehrteilig.length ? el('p', { class: 'klein' }, el('b', { text: 'Mehrteilige Aufgaben erkannt: ' }),
            v.mehrteilig.map(m => m.name + ' (' + m.teile + ' Teile)').join(' · ')) : null,
          el('table', { class: 'fr-tab' }, el('thead', {}, el('tr', {}, el('th', { text: 'Kategorie in Moodle' }), el('th', { text: 'kommt nach' }), el('th', { text: 'Aufgaben' }))),
            el('tbody', {}, v.kategorien.map(k => el('tr', {}, el('td', { text: (k.lernfeld_nummer ? 'Lernfeld ' + k.lernfeld_nummer + ' › ' : '') + k.pfad }),
              el('td', { class: k.lernfeld_id ? null : 'warn', text: k.lernfeld_id ? k.lernfeld + ' › ' + k.pfad : 'bitte Lernfeld wählen' }),
              el('td', { text: String(k.aufgaben) }))))),
          v.doppelt ? el('p', { class: 'klein' }, el('b', { text: v.doppelt + ' Aufgabe(n) gibt es dort schon' }), ' (gleicher Name in derselben Kategorie).') : null,
          v.hinweise.length ? el('div', { class: 'banner' }, el('b', { text: 'Hinweise' }), el('ul', { class: 'fr-hinweise' }, v.hinweise.map(h => el('li', { text: h })))) : null);
      } catch (e) {
        L.setzen(vorschau, el('div', { class: 'banner warnung', text: e.message }));
      }
    };
    datei.addEventListener('change', async () => {
      const f = datei.files[0];
      if (!f) return;
      xml = await f.text();
      await pruefen();
    });
    lfWahl.addEventListener('change', pruefen);
    const r = await L.dialog({ titel: 'Fragen aus Moodle einlesen', breit: true, knopf: 'Einlesen',
      inhalt: el('div', { class: 'stapel', style: 'gap:12px' },
        el('p', { class: 'klein' }, 'In Moodle im Kurs: ', el('b', { text: 'Fragensammlung → Export' }), ', Format ', el('b', { text: '„Moodle-XML-Format“' }),
          ', Kategorie wählen, „Kategorie in Datei schreiben“ angehakt lassen, exportieren. Die Datei hier auswählen.'),
        L.feld('Datei (.xml)', datei),
        el('div', { class: 'fr-zwei' }, L.feld('Lernfeld', lfWahl, 'Ohne Lernfeld im Pfad landen die Fragen hier.'), L.feld('Schon vorhandene Aufgaben', doppelt)),
        vorschau),
      speichern: async () => {
        if (!xml) throw new Error('Bitte zuerst die Datei wählen.');
        const e = await L.api('POST', '/api/fragen/import/einlesen', { xml, bildungsgang_id: F.bg, lernfeld_id: lfWahl.value || null, doppelte: doppelt.value });
        if (e.grosse_bilder.length) await bilderVerkleinern(e.grosse_bilder, t => L.setzen(vorschau, el('p', { class: 'leise', text: t })));
        return e;
      } });
    if (r) {
      L.meldung(r.aufgaben + ' Aufgabe(n) eingelesen' + (r.uebersprungen ? ', ' + r.uebersprungen + ' übersprungen' : '') + '.');
      F.kategorie = null;
      await laden();
    }
  }

  return { zeigen, editor, verkleinern };
})();
