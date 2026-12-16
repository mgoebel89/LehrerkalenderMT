'use strict';
// Fragensammlung fuer Moodle-Tests und Papiertests (0.34.0, berechnete Fragen 0.35.0): Prüfungen → Fragensammlung (#pruefungen-fragen).
// Links Lernfelder mit Kategorien (wie in der Moodle-Fragensammlung), rechts die Aufgaben der gewaehlten Kategorie.
// Eine Aufgabe = Ausgangstext (mit Bildern) + Teilaufgaben (Multiple Choice, Numerisch mit Einheiten, Berechnet, Freitext).
// Berechnet: Variablen und Wertesaetze gelten fuer die ganze Aufgabe, die Rechnung ist mehrzeilig wie am Casio fx-991
// (der Server rechnet live: /api/formel/rechnen). Stufe 4a (0.43.0): Wahr/Falsch, Zuordnung, Lueckentext (Moodle gapselect/ddwtos).
// Andere Moodle-Fragetypen werden unveraendert wieder exportiert; Fragen der Stufe-4a-Typen lassen sich mit „Umwandeln“ bearbeitbar machen.
// Texte bearbeitet ein kleiner Editor (contenteditable); der Server bereinigt das HTML beim Speichern.
const Fragen = (() => {
  const el = L.el;
  const F = { daten: null, bg: null, kategorie: null, aufgaben: [] };
  let ort = null;

  const TYP = { multichoice: 'Multiple Choice', numerisch: 'Numerisch', berechnet: 'Berechnet', freitext: 'Freitext', wahrfalsch: 'Wahr/Falsch',
    zuordnung: 'Zuordnung', lueckentext: 'Lückentext', anordnung: 'Anordnung', berechnet_mc: 'Berechnete MC', bildziel: 'Bild beschriften',
    roh: 'aus Moodle' };
  const NEU = ['multichoice', 'wahrfalsch', 'zuordnung', 'lueckentext', 'anordnung', 'bildziel', 'numerisch', 'berechnet', 'berechnet_mc', 'freitext'];
  const UMWANDELBAR = ['truefalse', 'match', 'gapselect', 'ddwtos', 'ordering', 'ddimageortext'];
  const typArt = t => (t.typ === 'berechnet' && t.daten && t.daten.auswahl ? 'berechnet_mc' : t.typ);   // berechnete MC = berechnet mit Antwortliste   // Moodle-Typen, die „aus Moodle“ bearbeitbar werden koennen
  const RM = ['rm_richtig', 'rm_teilweise', 'rm_falsch'];             // Moodle-Rueckmeldungen: nur durchreichen
  const rueckmeldungen = d => Object.fromEntries(RM.filter(k => d[k]).map(k => [k, d[k]]));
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
  const esc = t => String(t ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const ansicht = (text, klasse) => html(el('div', { class: 'fr-ansicht ' + (klasse || '') }), Latex.imText(text));

  // --- Bilder: im Browser verkleinern (hoechstens 1600 Pixel, PNG oder bei grossen Bildern JPEG) ---

  // kasten = [Breite, Hoehe]: in diesen Rahmen einpassen (z. B. kleine Ziehelemente), sonst laengste Kante = kante
  async function verkleinern(blob, kante = 1600, kasten = null) {
    const url = URL.createObjectURL(blob);
    try {
      const bild = await new Promise((ok, fehler) => {
        const i = new Image();
        i.onload = () => ok(i);
        i.onerror = () => fehler(new Error('Das Bild lässt sich nicht lesen.'));
        i.src = url;
      });
      const f = kasten ? Math.min(1, kasten[0] / bild.naturalWidth, kasten[1] / bild.naturalHeight)
        : Math.min(1, kante / Math.max(bild.naturalWidth, bild.naturalHeight));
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

  async function bildHochladen(datei, kante = 1600, kasten = null) {
    if (!/^image\//.test(datei.type)) throw new Error('Bitte ein Bild wählen (PNG, JPEG oder GIF).');
    const bild = await verkleinern(datei, kante, kasten);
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
      latexZeigen();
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
    // Formeln ($$…$$) erscheinen unter dem Textfeld gesetzt, wie Moodle sie mit MathJax zeigt
    const latex = el('div', { class: 'fr-latex-vorschau', hidden: true, 'aria-live': 'polite' });
    let latexUhr = null;
    const latexZeigen = () => {
      const t = feld.innerHTML;
      latex.hidden = !Latex.hat(t);
      if (!latex.hidden) L.setzen(latex, el('span', { class: 'leise klein', text: 'Vorschau: ' }), html(el('div', { class: 'fr-ansicht' }), Latex.imText(t)));
    };
    feld.addEventListener('input', () => { clearTimeout(latexUhr); latexUhr = setTimeout(latexZeigen, 300); });
    const rahmen = el('div', { class: 'fr-editor' + (klein ? ' kompakt' : '') }, leiste, feld, latex);
    latexZeigen();
    return { element: rahmen, feld, wert: () => feld.innerHTML.trim(), einfuegen: t => { befehl('insertText', t); latexZeigen(); } };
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
    if (ort && ort.isConnected) zeichnen();   // auch aus dem Test einer Pruefung heraus aufrufbar (dann ohne Sammlung)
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
          [...new Set(a.typen)].map(t => el('span', { class: 'chip' + (t === 'berechnet' || t === 'berechnet_mc' ? ' blau' : t === 'roh' ? ' lila' : ''), text: TYP[t] || t })),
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
    const t = { id: null, typ, name: '', text: '', punkte: 1, abzug: typ === 'freitext' ? 0 : typ === 'wahrfalsch' ? 1 : v.abzug, feedback: '', daten: {} };
    if (typ === 'wahrfalsch') t.daten = { richtig: true, feedback_wahr: '', feedback_falsch: '' };
    if (typ === 'zuordnung') t.daten = { mischen: true, paare: [0, 1, 2].map(() => ({ frage: '', antwort: '' })), ablenker: [] };
    if (typ === 'anordnung') t.daten = { elemente: ['', '', ''], bewertung: 'ABSOLUTE_POSITION', layout: 'VERTICAL', auswahl: 'ALL', anzahl: 0, nummerierung: 'none' };
    if (typ === 'bildziel') t.daten = { bild: null, mischen: true, elemente: [{ text: '', bild: null, gruppe: 1, unbegrenzt: false }], ziele: [] };
    if (typ === 'lueckentext') t.daten = { darstellung: 'auswahl', mischen: true, unbegrenzt: false, gruppen: [], ablenker: [] };
    if (typ === 'multichoice') t.daten = { einzeln: true, mischen: true, nummerierung: 'abc',
      antworten: [0, 1, 2, 3].map(i => ({ text: '', anteil: i === 0 ? 100 : 0, feedback: '' })) };
    if (typ === 'numerisch') t.daten = { antworten: [{ wert: '', toleranz: v.toleranz, toleranzart: v.toleranzart, anteil: 100, feedback: '' }],
      einheiten: [], anzeige: 'auswahl', einheit_abzug: v.einheit_abzug, einheit_bewertung: 1, einheit_links: false };
    if (typ === 'berechnet') t.daten = { zeilen: [{ name: 'Ergebnis', formel: '', einheit: '' }], toleranz: v.toleranz, toleranzart: v.toleranzart,
      stellen: v.stellen, stellenart: v.stellenart, einheiten: [], anzeige: 'auswahl', einheit_abzug: v.einheit_abzug, einheit_bewertung: 1, einheit_links: false };
    if (typ === 'berechnet_mc') {
      t.typ = 'berechnet';
      t.daten = { zeilen: [{ name: 'Ergebnis', formel: '', einheit: '' }], toleranz: v.toleranz, toleranzart: v.toleranzart, stellen: v.stellen, stellenart: v.stellenart,
        auswahl: { einzeln: true, mischen: true, nummerierung: 'abc', antworten: [{ formel: 'Ergebnis', anteil: 100, einheit: '', feedback: '' },
          { formel: '', anteil: 0, einheit: '', feedback: '' }, { formel: '', anteil: 0, einheit: '', feedback: '' }] } };
    }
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

  // Aufgabe von woanders oeffnen (Test einer Pruefung): eigene bearbeiten, fremde ansehen; danach() nach dem Speichern
  async function oeffnen(id, danach) {
    let a;
    try {
      a = await L.api('GET', '/api/aufgabe/' + id);
      if (a.lernfeld && (!F.daten || F.bg !== a.lernfeld.bildungsgang_id)) {
        F.daten = await L.api('GET', '/api/fragen?bildungsgang=' + a.lernfeld.bildungsgang_id);
        F.bg = F.daten.bildungsgang_id;
      }
    } catch (e) { return L.meldung(e.message, true); }
    const r = a.darf ? await aufgabeEditor(a) : await aufgabeAnsehen(a);
    if (r && a.darf && danach) await danach();
  }

  function aufgabeAnsehen(a) {
    return L.dialog({ titel: a.name, breit: true, knopf: 'Übernehmen (eigene Kopie)', abbrechen: 'Schließen',
      inhalt: el('div', { class: 'stapel', style: 'gap:10px' },
        el('p', { class: 'leise klein', text: 'Von ' + (a.besitzer || 'unbekannt') + ' · ' + (a.kategorie_pfad || []).join(' › ') +
          '. Ändern kann nur, wer die Aufgabe angelegt hat. Mit „Übernehmen“ bekommst du eine eigene Kopie.' }),
        a.text ? ansicht(a.text) : null,
        a.teile.map((t, i) => el('div', { class: 'fr-teil-ansicht' },
          el('div', { class: 'zeile' }, a.teile.length > 1 ? el('span', { class: 'fr-bu', text: String.fromCharCode(65 + i) }) : null,
            el('span', { class: 'chip', text: TYP[typArt(t)] }), el('span', { class: 'leise rechts', text: zahlText(t.punkte) + ' P.' })),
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
    const R = rechenKontext(a);
    const teile = a.teile.map(t => teilEditor(t, R));
    R.teile = () => teile.map(t => t.rechner());
    R.struktur = () => neuZeichnen();
    R.ersetzen = (alt, t) => { const i = teile.indexOf(alt); if (i >= 0) { teile[i] = teilEditor(t, R); neuZeichnen(); } };
    const variablen = variablenFelder(R);
    const ausgangHilfe = R.textHilfe(ausgang);
    const ausgangWarnung = el('div', { class: 'banner', text: 'Variablen im Ausgangstext: Moodle setzt Werte nur in berechnete Fragen ein. Beim Export steht der Ausgangstext '
      + 'deshalb bei jeder Teilaufgabe; in Teilaufgaben anderer Art bleibt {…} stehen.' });
    const teilOrt = el('div', { class: 'stapel', style: 'gap:12px' });
    const ausgangOrt = el('div', { class: 'stapel', style: 'gap:6px' });
    const mehrOrt = el('div');
    const summe = el('span', { class: 'leise' });

    let mehr = !!a.text || teile.length !== 1;
    const mehrteilig = () => mehr || teile.length !== 1 || ausgang.wert() !== '';
    const neuZeichnen = () => {
      const mt = mehrteilig();
      const rechnen = teile.some(t => t.rechner());
      ausgangOrt.hidden = !mt;
      variablen.element.hidden = !rechnen;
      ausgangHilfe.hidden = !rechnen;
      ausgangWarnung.hidden = !rechnen || !/\{[A-Za-z][A-Za-z0-9_]*\}/.test(ausgang.wert());
      if (rechnen) R.aendern();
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
          NEU.map(typ => ['plus', TYP[typ], () => { teile.push(teilEditor(neuerTeil(typ), R)); mehr = true; neuZeichnen(); }])) },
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
    ausgangOrt.append(el('div', { class: 'fr-label', text: 'Ausgangstext (für alle Teilaufgaben)' }), ausgang.element, ausgangHilfe, ausgangWarnung);
    ausgang.feld.addEventListener('input', () => { ausgangWarnung.hidden = variablen.element.hidden || !/\{[A-Za-z][A-Za-z0-9_]*\}/.test(ausgang.wert()); });
    neuZeichnen();
    const inhalt = el('div', { class: 'stapel fr-bearbeiten', style: 'gap:14px' },
      el('div', { class: 'fr-zwei' }, L.feld('Name', name), L.feld('Kategorie', kat)),
      ausgangOrt, variablen.element, teilOrt, mehrOrt,
      a.quelle === 'moodle' ? el('p', { class: 'leise klein', text: 'Aus Moodle eingelesen.' }) : null);
    return L.dialog({ titel: a.id ? 'Aufgabe bearbeiten' : 'Neue Aufgabe', breit: true, inhalt, fokus: !a.id,
      weitere: a.id ? [{ text: 'Löschen', klasse: 'warnen', speichern: async () => {
        if (!confirm('Aufgabe „' + a.name + '“ löschen?')) throw new Error('Nicht gelöscht.');
        await L.api('POST', '/api/aufgabe/' + a.id + '/loeschen', {});
        return { kategorie_id: a.kategorie_id };
      } }] : [],
      speichern: async () => {
        const daten = { name: name.value, kategorie_id: Number(kat.value), bauart: bauart.value,
          text: mehrteilig() ? ausgang.wert() : '', teile: teile.map(t => t.wert()), rechnung: teile.some(t => t.rechner()) ? R.rechnung : null };
        const r = await L.api('POST', '/api/aufgabe' + (a.id ? '/' + a.id : ''), daten);
        L.meldung('Gespeichert.');
        return { id: r.id, kategorie_id: daten.kategorie_id };
      } });
  }

  // Editor einer Teilaufgabe: { element, punkte, setzeKopf(buchstabe, menue), wert() }
  function teilEditor(t, R) {
    const typWahl = t.id ? null : el('select', {}, NEU.map(x => el('option', { value: x, text: TYP[x], selected: x === typArt(t) ? true : null })));
    const text = t.typ === 'roh' ? null : editor(t.text, { platzhalter: 'Fragetext' });
    const punkte = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(t.punkte), class: 'fr-zahl', 'aria-label': 'Punkte' });
    const kopf = el('div', { class: 'fr-teil-kopf' });
    const fach = el('div', { class: 'stapel', style: 'gap:10px' });
    let typDaten = typFelder(t, R, text);
    const hilfeOrt = el('div');
    const hilfe = () => L.setzen(hilfeOrt, typDaten.rechenDaten && text ? R.textHilfe(text) : null);
    L.setzen(fach, typDaten.element);
    hilfe();
    if (typWahl) typWahl.addEventListener('change', () => {
      const neu = neuerTeil(typWahl.value);
      t.typ = neu.typ; t.daten = neu.daten; t.abzug = neu.abzug;
      typDaten = typFelder(t, R, text);
      L.setzen(fach, typDaten.element);
      hilfe();
      if (R.struktur) R.struktur();
    });
    const umwandelbar = t.typ === 'roh' && t.id && UMWANDELBAR.includes(t.daten.moodle_typ);
    const umwandeln = async knopf => {
      knopf.disabled = true;
      try {
        const r = await L.api('POST', '/api/aufgabenteil/' + t.id + '/umwandeln', {});
        r.teil.punkte = zahl(punkte.value, 'die Punkte');
        R.ersetzen(ich, r.teil);
        L.meldung('Umgewandelt. Mit „Speichern“ ersetzt sie die Frage aus Moodle.');
        (r.hinweise || []).forEach(h => L.meldung(h));
      } catch (e) { knopf.disabled = false; L.meldung(e.message, true); }
    };
    const element = el('fieldset', { class: 'fr-teil' }, kopf,
      t.typ === 'roh' ? el('div', { class: 'banner' }, 'Fragetyp „' + (t.daten.moodle_typ || '?') + '“ aus Moodle: wird unverändert wieder exportiert. ',
        umwandelbar ? 'Mit „Umwandeln“ wird daraus eine Frage, die du hier bearbeiten kannst. ' : 'Bearbeiten lassen sich hier nur die Punkte.',
        umwandelbar ? el('div', { class: 'zeile', style: 'margin:6px 0' }, el('button', { type: 'button', class: 'haupt',
          onclick: ev => umwandeln(ev.currentTarget) }, L.symbol('stift'), 'Umwandeln')) : null,
        ansicht(t.text)) : text.element, hilfeOrt, fach);
    const ich = {
      element, punkte,
      rechner: () => (typDaten.rechenDaten ? typDaten : null),
      setzeKopf(buchstabe, menue) {
        L.setzen(kopf, buchstabe ? el('span', { class: 'fr-bu', text: buchstabe }) : null,
          typWahl ? L.feld('Fragetyp', typWahl) : el('span', { class: 'chip' + (t.typ === 'berechnet' ? ' blau' : ''), text: TYP[typArt(t)] }),
          el('label', { class: 'fr-punkte' }, 'Punkte', punkte),
          menue.some(Boolean) ? el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Teilaufgabe verschieben oder entfernen',
            onclick: ev => L.menue(ev, 'Teilaufgabe', menue) }, L.symbol('mehr')) : null);
      },
      wert() {
        return { id: t.id, typ: t.typ, name: t.name || '', text: text ? text.wert() : '', punkte: zahl(punkte.value, 'die Punkte'),
          abzug: t.abzug, feedback: t.feedback || '', daten: typDaten.wert() };
      },
    };
    return ich;
  }

  function typFelder(t, R, text) {
    if (t.typ === 'multichoice') return mcFelder(t.daten);
    if (t.typ === 'wahrfalsch') return wfFelder(t.daten);
    if (t.typ === 'zuordnung') return zuordnungFelder(t.daten);
    if (t.typ === 'lueckentext') return lueckeFelder(t.daten, text);
    if (t.typ === 'anordnung') return anordnungFelder(t.daten);
    if (t.typ === 'bildziel') return bildzielFelder(t.daten);
    if (t.typ === 'numerisch') return numFelder(t.daten);
    if (t.typ === 'freitext') return freitextFelder(t.daten);
    if (t.typ === 'berechnet' && t.daten.zeilen) return berechnetFelder(t.daten, R);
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

  // --- Stufe 4a (0.43.0): Wahr/Falsch, Zuordnung, Lueckentext ---

  // Wahr/Falsch: eine Aussage je Frage (der Fragetext), richtig ist „wahr“ oder „falsch“; Rueckmeldung je Antwort
  function wfFelder(d) {
    let richtig = d.richtig !== false;
    const art = el('div', { class: 'segment', role: 'group', 'aria-label': 'Die Aussage ist' });
    const zeichnen = () => L.setzen(art, [[true, 'wahr'], [false, 'falsch']].map(([w, txt]) =>
      el('button', { type: 'button', class: richtig === w ? 'an' : null, 'aria-pressed': richtig === w ? 'true' : 'false',
        onclick: () => { richtig = w; zeichnen(); } }, txt)));
    zeichnen();
    const rmWahr = editor(d.feedback_wahr, { klein: true, platzhalter: 'Leer lassen = keine Rückmeldung' });
    const rmFalsch = editor(d.feedback_falsch, { klein: true, platzhalter: 'Leer lassen = keine Rückmeldung' });
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' },
        el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Die Aussage ist' }), art),
        el('details', { class: 'fr-rm', open: d.feedback_wahr || d.feedback_falsch ? true : null }, el('summary', { text: 'Rückmeldungen (optional)' }),
          el('div', { class: 'fr-zwei' }, L.feld('wenn „wahr“ gewählt', rmWahr.element), L.feld('wenn „falsch“ gewählt', rmFalsch.element)))),
      wert: () => ({ richtig, feedback_wahr: rmWahr.wert(), feedback_falsch: rmFalsch.wert() }),
    };
  }

  // Zuordnung (Moodle „match“): links Frage (Text, Formel, Bild), rechts die passende Antwort (nur Text), dazu Ablenker rechts
  function zuordnungFelder(d) {
    const paare = (d.paare || []).map(x => Object.assign({}, x));
    const ablenker = (d.ablenker || []).slice();
    const mischen = el('input', { type: 'checkbox', checked: d.mischen !== false ? true : null });
    const paarOrt = el('div', { class: 'fr-antworten' });
    const ablenkerOrt = el('div', { class: 'fr-antworten' });
    let editoren = [];
    const sichern = () => { editoren.forEach((ed, i) => { paare[i].frage = ed.wert(); }); };
    const zeichnen = () => {
      editoren = [];
      L.setzen(paarOrt, el('div', { class: 'fr-paar fr-paar-kopf' }, el('span'), el('span', { class: 'fr-label', text: 'Links (Frage)' }), el('span'),
        el('span', { class: 'fr-label', text: 'Rechts (passende Antwort)' }), el('span')),
      paare.map((x, i) => {
        const ed = editor(x.frage, { klein: true, platzhalter: 'Frage ' + (i + 1) });
        editoren.push(ed);
        return el('div', { class: 'fr-paar' }, el('span', { class: 'fr-nr', text: (i + 1) + '.' }), ed.element, el('span', { class: 'fr-pfeil', text: '→' }),
          el('input', { type: 'text', value: x.antwort, maxlength: 300, 'aria-label': 'Passende Antwort zu Frage ' + (i + 1), oninput: ev => { x.antwort = ev.target.value; } }),
          el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Paar entfernen', disabled: paare.length <= 2 ? true : null,
            onclick: () => { sichern(); paare.splice(i, 1); zeichnen(); } }, L.symbol('muell')));
      }));
      L.setzen(ablenkerOrt, ablenker.map((w, i) => el('div', { class: 'fr-ablenker' },
        el('input', { type: 'text', value: w, maxlength: 300, 'aria-label': 'Ablenker ' + (i + 1), placeholder: 'falsche Antwort', oninput: ev => { ablenker[i] = ev.target.value; } }),
        el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Ablenker entfernen', onclick: () => { ablenker.splice(i, 1); zeichnen(); } }, L.symbol('muell')))));
    };
    zeichnen();
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' }, paarOrt,
        el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => { sichern(); paare.push({ frage: '', antwort: '' }); zeichnen(); } }, L.symbol('plus'), 'Paar')),
        el('div', { class: 'fr-label', text: 'Zusätzliche falsche Antworten rechts (Ablenker)' }), ablenkerOrt,
        el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => { ablenker.push(''); zeichnen(); ablenkerOrt.querySelector('.fr-ablenker:last-child input').focus(); } },
          L.symbol('plus'), 'Ablenker'), el('label', { class: 'zeile' }, mischen, 'Antworten rechts mischen')),
        el('p', { class: 'leise klein', text: 'Moodle zeigt rechts nur reinen Text, deshalb gibt es dort keine Formatierung und keine Bilder. '
          + 'Links sind Text, Formeln und Bilder erlaubt. Bewertung: Jedes richtige Paar bringt seinen Anteil der Punkte.' })),
      wert: () => {
        sichern();
        return Object.assign({ mischen: mischen.checked, paare: paare.filter(x => x.frage || String(x.antwort).trim()),
          ablenker: ablenker.map(w => w.trim()).filter(Boolean) }, rueckmeldungen(d));
      },
    };
  }

  // Anordnung (Moodle „ordering“): Elemente in der richtigen Reihenfolge eingeben, Moodle und der Papiertest mischen sie
  const ANORDNUNG_BEWERTUNG = [['ABSOLUTE_POSITION', 'Jedes Element an der richtigen Stelle zählt'],
    ['RELATIVE_NEXT_EXCLUDE_LAST', 'Jeder richtige Nachfolger zählt'], ['ALL_OR_NOTHING', 'Alles oder nichts']];
  function anordnungFelder(d) {
    const elemente = (d.elemente && d.elemente.length ? d.elemente : ['', '', '']).slice();
    const ort = el('div', { class: 'fr-antworten' });
    let editoren = [];
    const sichern = () => { editoren.forEach((ed, i) => { elemente[i] = ed.wert(); }); };
    const bewertung = el('select', { 'aria-label': 'Bewertung' }, ANORDNUNG_BEWERTUNG.map(([w, t]) => el('option', { value: w, text: t })),
      ANORDNUNG_BEWERTUNG.some(([w]) => w === d.bewertung) || !d.bewertung ? null : el('option', { value: d.bewertung, text: 'aus Moodle: ' + d.bewertung }));
    bewertung.value = d.bewertung || 'ABSOLUTE_POSITION';
    const schieben = (i, j) => { sichern(); elemente.splice(j, 0, elemente.splice(i, 1)[0]); zeichnen(); };
    const zeichnen = () => {
      editoren = [];
      L.setzen(ort, elemente.map((x, i) => {
        const ed = editor(x, { klein: true, platzhalter: 'Element ' + (i + 1) });
        editoren.push(ed);
        return el('div', { class: 'fr-ordnung' }, el('span', { class: 'fr-nr', text: (i + 1) + '.' }), ed.element,
          el('span', { class: 'fr-ordnung-knoepfe' },
            el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Nach oben', disabled: i === 0 ? true : null, onclick: () => schieben(i, i - 1) }, L.symbol('hoch_pfeil')),
            el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Nach unten', disabled: i === elemente.length - 1 ? true : null, onclick: () => schieben(i, i + 1) }, L.symbol('runter_pfeil')),
            el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Element entfernen', disabled: elemente.length <= 2 ? true : null,
              onclick: () => { sichern(); elemente.splice(i, 1); zeichnen(); } }, L.symbol('muell'))));
      }));
    };
    zeichnen();
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' },
        el('div', { class: 'fr-label', text: 'Elemente in der richtigen Reihenfolge' }), ort,
        el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => { sichern(); elemente.push(''); zeichnen(); editoren[editoren.length - 1].feld.focus(); } },
          L.symbol('plus'), 'Element')),
        L.feld('Bewertung', bewertung),
        el('p', { class: 'leise klein', text: 'Moodle mischt die Elemente, die Lernenden ziehen sie in die richtige Reihenfolge. '
          + 'Auf Papier stehen sie gemischt untereinander, davor ein Kästchen für die Nummer.' })),
      wert: () => {
        sichern();
        return Object.assign({ elemente: elemente.filter(x => x && x.replace(/<[^>]*>|&nbsp;|\s/g, '') || /<img/.test(x || '')), bewertung: bewertung.value,
          layout: d.layout || 'VERTICAL', auswahl: d.auswahl || 'ALL', anzahl: d.anzahl || 0, nummerierung: d.nummerierung || 'none' }, rueckmeldungen(d));
      },
    };
  }

  // Bild beschriften (Moodle „ddimageortext“, Drag and Drop auf Bild): Hintergrundbild (max. 800 px breit), Ziehelemente als
  // Text oder kleines Bild (max. 150 × 100 px), Zielfelder per Klick ins Bild setzen und mit der Maus verschieben. Lage als
  // Anteil am Bild (0–1), die linke obere Ecke des Felds. Element ohne Zielfeld = Ablenker.
  const GRUPPENFARBE = ['#00639C', '#9fb400', '#D4005E', '#7B4FA0', '#e08a00', '#2a9d8f', '#5d6779', '#b5651d'];
  const bildAdresse = id => '/api/aufgabenbild/' + id;
  const masse = {};          // Bild-Id -> [Breite, Hoehe] (fuer die Feldgroesse)
  function bildMasse(id, fertig) {
    if (!id || masse[id]) return;
    const i = new Image();
    i.onload = () => { masse[id] = [i.naturalWidth, i.naturalHeight]; fertig(); };
    i.src = bildAdresse(id);
  }

  function bildzielFelder(d) {
    let hinten = d.bild || null;
    const elemente = (d.elemente && d.elemente.length ? d.elemente : [{ text: '' }]).map(e => ({
      text: e.text || '', bild: e.bild || null, gruppe: e.gruppe || 1, unbegrenzt: !!e.unbegrenzt }));
    const ziele = (d.ziele || []).map(z => ({ element: z.element, x: z.x, y: z.y }));
    let gewaehlt = 0;
    const mischen = el('input', { type: 'checkbox', checked: d.mischen !== false ? true : null });
    const flaeche = el('div', { class: 'fr-bz-flaeche', tabindex: 0, 'aria-label': 'Hintergrundbild: Klick setzt das Zielfeld des gewählten Elements, Strg+V fügt ein Bild ein' });
    const info = el('div', { class: 'fr-bz-info' });
    const bildZeile = el('div', { class: 'zeile' });
    const liste = el('div', { class: 'fr-bz-liste' });
    const datei = el('input', { type: 'file', accept: 'image/png,image/jpeg,image/gif', hidden: true });
    const elementDatei = el('input', { type: 'file', accept: 'image/png,image/jpeg,image/gif', hidden: true });
    let elementZiel = null;      // Index des Elements, das gerade ein Bild bekommt (null = neues Element)

    // Feldgroesse in Bildpixeln wie in Moodle: so gross wie das groesste Element der Gruppe
    const elementGroesse = e => {
      if (e.bild) return masse[e.bild] || [60, 40];
      return [Math.min(300, 18 + 8 * Math.max(3, e.text.length)), 30];
    };
    const feldGroesse = g => elemente.filter(e => e.gruppe === g).map(elementGroesse)
      .reduce((a, b) => [Math.max(a[0], b[0]), Math.max(a[1], b[1])], [20, 20]);
    const elementName = (e, i) => e.text || (e.bild ? 'Bild ' + (i + 1) : 'Element ' + (i + 1));
    const inhalt = (e, i, klein) => e.bild ? el('img', { src: bildAdresse(e.bild), alt: elementName(e, i), class: klein ? 'fr-bz-mini' : 'fr-bz-daumen' })
      : el('span', { text: e.text || '…' });

    const hochladen = async (blob, element) => {
      try {
        if (element === undefined) {
          const r = await bildHochladen(blob, 800, [800, 800]);
          hinten = r.id;
          bildMasse(hinten, zeichnen);
        } else {
          const r = await bildHochladen(blob, 150, [150, 100]);
          if (element === null) {
            // eigene Gruppe fuer Bilder: die der anderen Bilder, sonst die erste, die kein Text nutzt
            const bildGruppe = (elemente.find(e => e.bild) || {}).gruppe
              || [1, 2, 3, 4, 5, 6, 7, 8].find(g => !elemente.some(e => !e.bild && e.gruppe === g)) || 1;
            elemente.push({ text: '', bild: r.id, gruppe: bildGruppe, unbegrenzt: false });
            gewaehlt = elemente.length - 1;
          } else elemente[element].bild = r.id;
          bildMasse(r.id, zeichnen);
        }
        zeichnen();
      } catch (e) { L.meldung(e.message, true); }
    };
    datei.addEventListener('change', () => { if (datei.files[0]) hochladen(datei.files[0]); datei.value = ''; });
    elementDatei.addEventListener('change', () => { if (elementDatei.files[0]) hochladen(elementDatei.files[0], elementZiel); elementDatei.value = ''; });
    flaeche.addEventListener('paste', ev => {
      const f = [...(ev.clipboardData || {}).files || []].find(x => /^image\//.test(x.type));
      if (f) { ev.preventDefault(); hochladen(f); }
    });
    flaeche.addEventListener('dragover', ev => ev.preventDefault());
    flaeche.addEventListener('drop', ev => {
      const f = [...(ev.dataTransfer || {}).files || []].find(x => /^image\//.test(x.type));
      if (f) { ev.preventDefault(); hochladen(f); }
    });

    // Klick ins Bild: Zielfeld des gewaehlten Elements setzen bzw. dorthin verschieben; „beliebig oft“ legt ein weiteres an
    const lage = (ev, bild) => {
      const r = bild.getBoundingClientRect();
      return [Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height))];
    };
    const einpassen = z => {
      const b = masse[hinten];
      if (!b) return;
      const [w, h] = feldGroesse(elemente[z.element].gruppe);
      z.x = Math.round(Math.min(Math.max(0, z.x), Math.max(0, 1 - w / b[0])) * 10000) / 10000;
      z.y = Math.round(Math.min(Math.max(0, z.y), Math.max(0, 1 - h / b[1])) * 10000) / 10000;
    };
    const setzen = (x, y) => {
      if (!elemente[gewaehlt]) return;
      const vorhanden = ziele.filter(z => z.element === gewaehlt);
      let z;
      if (vorhanden.length && !elemente[gewaehlt].unbegrenzt) z = vorhanden[vorhanden.length - 1];
      else { z = { element: gewaehlt }; ziele.push(z); }
      const b = masse[hinten] || [1, 1];
      const [w, h] = feldGroesse(elemente[gewaehlt].gruppe);
      z.x = x - w / b[0] / 2;       // Klick = Mitte des Felds
      z.y = y - h / b[1] / 2;
      einpassen(z);
      zeichnen();
    };

    const zeichneFlaeche = () => {
      if (!hinten) {
        L.setzen(flaeche, el('div', { class: 'fr-bz-leer' }, 'Noch kein Hintergrundbild. ',
          el('button', { type: 'button', onclick: () => datei.click() }, L.symbol('plus'), 'Bild wählen'),
          el('span', { class: 'leise klein', text: ' oder hineinziehen bzw. mit Strg+V einfügen' })));
        return;
      }
      const bild = el('img', { src: bildAdresse(hinten), alt: 'Hintergrundbild', draggable: 'false' });
      const b = masse[hinten];
      const felder = ziele.map((z, zi) => {
        const e = elemente[z.element];
        const [w, h] = feldGroesse(e.gruppe);
        const farbe = GRUPPENFARBE[(e.gruppe - 1) % 8];
        const weg = el('button', { type: 'button', class: 'fr-bz-weg', 'aria-label': 'Zielfeld entfernen', title: 'Zielfeld entfernen',
          onclick: ev => { ev.stopPropagation(); ziele.splice(zi, 1); zeichnen(); } }, '×');
        const feld = el('div', { class: 'fr-bz-feld' + (z.element === gewaehlt ? ' gewaehlt' : ''), title: elementName(e, z.element),
          style: 'left:' + (z.x * 100) + '%;top:' + (z.y * 100) + '%;width:' + (b ? w / b[0] * 100 : 10) + '%;height:' + (b ? h / b[1] * 100 : 6)
            + '%;border-color:' + farbe }, el('span', { class: 'fr-bz-nr', style: 'background:' + farbe, text: String(z.element + 1) }),
          inhalt(e, z.element, true), weg);
        // mit der Maus verschieben; ein Klick ohne Bewegung waehlt das Element
        feld.addEventListener('pointerdown', ev => {
          if (ev.target === weg || ev.button !== 0) return;
          ev.preventDefault();
          ev.stopPropagation();
          const start = lage(ev, bild), x0 = z.x, y0 = z.y;
          let bewegt = false;
          feld.setPointerCapture(ev.pointerId);
          const ziehen = e2 => {
            const p = lage(e2, bild);
            if (!bewegt && Math.abs(p[0] - start[0]) + Math.abs(p[1] - start[1]) < 0.005) return;
            bewegt = true;
            z.x = x0 + p[0] - start[0];
            z.y = y0 + p[1] - start[1];
            einpassen(z);
            feld.style.left = z.x * 100 + '%';
            feld.style.top = z.y * 100 + '%';
          };
          const los = () => {
            feld.removeEventListener('pointermove', ziehen);
            feld.removeEventListener('pointerup', los);
            feld.removeEventListener('pointercancel', los);
            if (!bewegt) gewaehlt = z.element;
            zeichnen();
          };
          feld.addEventListener('pointermove', ziehen);
          feld.addEventListener('pointerup', los);
          feld.addEventListener('pointercancel', los);
        });
        return feld;
      });
      const rahmen = el('div', { class: 'fr-bz-bild', onclick: ev => { if (ev.target === bild || ev.target === rahmen) setzen(...lage(ev, bild)); } }, bild, felder);
      L.setzen(flaeche, rahmen);
    };

    const zeichneListe = () => {
      L.setzen(liste, el('div', { class: 'fr-bz-kopf' }, ['Nr', 'Inhalt', 'Gruppe', 'beliebig oft', 'Zielfelder', ''].map(x => el('span', { text: x }))),
        elemente.map((e, i) => {
          const anzahl = ziele.filter(z => z.element === i).length;
          const farbe = GRUPPENFARBE[(e.gruppe - 1) % 8];
          const textFeld = e.bild ? null : el('input', { type: 'text', value: e.text, maxlength: 100, placeholder: 'Begriff', 'aria-label': 'Begriff ' + (i + 1),
            oninput: ev => { e.text = ev.target.value; zeichneFlaeche(); } });
          const gruppe = el('select', { class: 'fr-gruppe', 'aria-label': 'Gruppe von Element ' + (i + 1),
            onchange: ev => { e.gruppe = Number(ev.target.value); ziele.forEach(einpassen); zeichnen(); } },
            [1, 2, 3, 4, 5, 6, 7, 8].map(g => el('option', { value: g, text: String(g), selected: g === e.gruppe ? true : null })));
          const oft = el('input', { type: 'checkbox', checked: e.unbegrenzt ? true : null, 'aria-label': 'Element ' + (i + 1) + ' beliebig oft verwendbar',
            onchange: ev => {
              e.unbegrenzt = ev.target.checked;
              if (!e.unbegrenzt) {   // ohne „beliebig oft“ hoechstens ein Zielfeld
                let erstes = true;
                for (let k = ziele.length - 1; k >= 0; k--) if (ziele[k].element === i) { if (!erstes) ziele.splice(k, 1); erstes = false; }
              }
              zeichnen();
            } });
          return el('div', { class: 'fr-bz-zeile' + (i === gewaehlt ? ' gewaehlt' : '') },
            el('span', { class: 'fr-bz-nr', style: 'background:' + farbe, text: String(i + 1) }),
            e.bild ? el('span', { class: 'zeile' }, inhalt(e, i), el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Bild von Element ' + (i + 1) + ' ersetzen',
              title: 'Bild ersetzen', onclick: () => { elementZiel = i; elementDatei.click(); } }, L.symbol('stift'))) : textFeld,
            gruppe, el('label', { class: 'zeile' }, oft),
            el('span', { class: 'klein' + (anzahl ? '' : ' leise'), text: anzahl ? anzahl + (anzahl === 1 ? ' Feld' : ' Felder') : 'Ablenker' }),
            el('span', { class: 'fr-bz-knoepfe' },
              el('button', { type: 'button', class: i === gewaehlt ? 'haupt' : '', 'aria-pressed': i === gewaehlt ? 'true' : 'false',
                onclick: () => { gewaehlt = i; zeichnen(); flaeche.focus(); } }, i === gewaehlt ? 'gewählt' : 'wählen'),
              el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Element ' + (i + 1) + ' entfernen', disabled: elemente.length <= 1 ? true : null,
                onclick: () => {
                  elemente.splice(i, 1);
                  for (let k = ziele.length - 1; k >= 0; k--) {
                    if (ziele[k].element === i) ziele.splice(k, 1);
                    else if (ziele[k].element > i) ziele[k].element--;
                  }
                  gewaehlt = Math.min(gewaehlt, elemente.length - 1);
                  zeichnen();
                } }, L.symbol('muell'))));
        }));
    };

    const zeichnen = () => {
      const b = masse[hinten];
      L.setzen(bildZeile, el('span', { class: 'fr-label', text: 'Hintergrundbild' }),
        hinten ? el('button', { type: 'button', onclick: () => datei.click() }, 'Bild ersetzen') : null,
        el('span', { class: 'leise klein', text: hinten ? (b ? b[0] + ' × ' + b[1] + ' px · ' : '') + 'Bild hineinziehen oder mit Strg+V einfügen' : '' }), datei, elementDatei);
      const e = elemente[gewaehlt];
      L.setzen(info, hinten && e ? el('span', {}, 'Gewählt: ', el('b', { text: (gewaehlt + 1) + ' ' + elementName(e, gewaehlt) }), '. Ein Klick ins Bild '
        + (e.unbegrenzt ? 'setzt ein weiteres Zielfeld. ' : 'setzt sein Zielfeld oder verschiebt es dorthin. ') + 'Felder lassen sich mit der Maus verschieben.') : null);
      info.hidden = !hinten;
      zeichneFlaeche();
      zeichneListe();
    };
    bildMasse(hinten, zeichnen);
    elemente.forEach(e => bildMasse(e.bild, zeichnen));
    zeichnen();
    return {
      element: el('div', { class: 'stapel', style: 'gap:10px' }, bildZeile, info, flaeche,
        el('div', { class: 'fr-label', text: 'Ziehelemente' }), liste,
        el('div', { class: 'zeile' },
          el('button', { type: 'button', onclick: () => { elemente.push({ text: '', bild: null, gruppe: 1, unbegrenzt: false }); gewaehlt = elemente.length - 1; zeichnen();
            const f = liste.querySelectorAll('input[type=text]'); if (f.length) f[f.length - 1].focus(); } }, L.symbol('plus'), 'Text'),
          el('button', { type: 'button', onclick: () => { elementZiel = null; elementDatei.click(); } }, L.symbol('plus'), 'Bild')),
        el('label', { class: 'zeile' }, mischen, 'Elemente mischen'),
        el('p', { class: 'leise klein', text: 'In Moodle heißt dieser Fragetyp „Drag and Drop auf Bild“. Ein Element ohne Zielfeld ist ein Ablenker. '
          + 'Ein Zielfeld nimmt nur Elemente seiner Gruppe an und ist so groß wie das größte Element dieser Gruppe – kleine Bilder kommen deshalb '
          + 'in eine eigene Gruppe. Jedes richtig belegte Feld bringt seinen Anteil der Punkte. Auf Papier steht im Bild an jedem Feld ein Kästchen '
          + 'für den Buchstaben, darunter die Begriffe.' })),
      wert: () => {
        const neu = [], alt = [];
        elemente.forEach((e, i) => { const leer = !e.bild && !e.text.trim(); alt.push(leer ? -1 : neu.length); if (!leer) neu.push(e); });
        return Object.assign({ bild: hinten, mischen: mischen.checked,
          elemente: neu.map(e => ({ text: e.bild ? e.text : e.text.trim(), bild: e.bild, gruppe: e.gruppe, unbegrenzt: e.unbegrenzt })),
          ziele: ziele.filter(z => alt[z.element] >= 0).map(z => ({ element: alt[z.element], x: z.x, y: z.y })) }, rueckmeldungen(d));
      },
    };
  }

  // Lueckentext (Moodle „gapselect“ = Auswahl in der Luecke, „ddwtos“ = Woerter in die Luecke ziehen). Die Luecken stehen im
  // Fragetext als [[Wort]]; Gruppen bestimmen, welche Woerter in einer Luecke zur Wahl stehen.
  const LUECKE = /\[\[([^[\]]{1,300}?)\]\]/g;
  const lueckenAus = html => { const t = document.createElement('template'); t.innerHTML = html || '';
    return [...(t.content.textContent || '').matchAll(LUECKE)].map(m => m[1].replace(/\s+/g, ' ').trim()); };

  function lueckeFelder(d, text) {
    let darstellung = d.darstellung === 'ziehen' ? 'ziehen' : 'auswahl';
    let luecken = lueckenAus(text.wert()).map((wort, i) => ({ wort, gruppe: (d.gruppen || [])[i] || 1 }));
    const ablenker = (d.ablenker || []).map(x => Object.assign({}, x));
    const mischen = el('input', { type: 'checkbox', checked: d.mischen !== false ? true : null });
    const unbegrenzt = el('input', { type: 'checkbox', checked: d.unbegrenzt ? true : null });
    const unbegrenztFeld = el('label', { class: 'zeile' }, unbegrenzt, 'Wörter beliebig oft verwendbar');
    const art = el('div', { class: 'segment', role: 'group', 'aria-label': 'Darstellung in Moodle' });
    const lueckenOrt = el('div');
    const ablenkerOrt = el('div', { class: 'fr-antworten' });
    const warnung = el('div', { class: 'banner warnung', hidden: true });
    const gruppenWahl = (wert, aendern, label) => el('select', { class: 'fr-gruppe', 'aria-label': label, onchange: ev => aendern(Number(ev.target.value)) },
      [1, 2, 3, 4, 5, 6, 7, 8].map(g => el('option', { value: g, text: String(g), selected: g === wert ? true : null })));
    const pruefen = () => {
      const fehlt = darstellung === 'auswahl' ? [...new Set(luecken.map(l => l.gruppe))].filter(g =>
        new Set(luecken.filter(l => l.gruppe === g).map(l => l.wort).concat(ablenker.filter(a => a.gruppe === g && a.wort.trim()).map(a => a.wort.trim()))).size < 2) : [];
      warnung.hidden = !fehlt.length;
      warnung.textContent = fehlt.length ? 'Gruppe ' + fehlt.join(', ') + ': In der Lücke stünde nur ein Wort zur Auswahl. Bitte einen Ablenker in dieser Gruppe ergänzen.' : '';
    };
    const zeichnen = () => {
      L.setzen(art, [['auswahl', 'Auswahl (Menü in der Lücke)'], ['ziehen', 'Ziehen (Wörter in die Lücke)']].map(([w, txt]) =>
        el('button', { type: 'button', class: darstellung === w ? 'an' : null, 'aria-pressed': darstellung === w ? 'true' : 'false',
          onclick: () => { darstellung = w; zeichnen(); } }, txt)));
      unbegrenztFeld.hidden = darstellung !== 'ziehen';
      L.setzen(lueckenOrt, luecken.length ? el('table', { class: 'fr-tab' },
        el('thead', {}, el('tr', {}, el('th', { text: 'Nr' }), el('th', { text: 'richtiges Wort' }), el('th', { text: 'Gruppe' }))),
        el('tbody', {}, luecken.map((l, i) => el('tr', {}, el('td', { text: String(i + 1) }), el('td', {}, el('b', { text: l.wort })),
          el('td', {}, gruppenWahl(l.gruppe, g => { l.gruppe = g; pruefen(); }, 'Gruppe der Lücke ' + (i + 1)))))))
        : el('p', { class: 'leise klein', text: 'Noch keine Lücke. Ein Wort im Text markieren und „Markiertes Wort → Lücke“ wählen oder [[Wort]] schreiben.' }));
      L.setzen(ablenkerOrt, ablenker.map((a, i) => el('div', { class: 'fr-ablenker' },
        el('input', { type: 'text', value: a.wort, maxlength: 200, placeholder: 'falsches Wort', 'aria-label': 'Ablenker ' + (i + 1),
          oninput: ev => { a.wort = ev.target.value; pruefen(); } }),
        el('label', { class: 'zeile leise klein' }, 'Gruppe', gruppenWahl(a.gruppe, g => { a.gruppe = g; pruefen(); }, 'Gruppe des Ablenkers ' + (i + 1))),
        el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Ablenker entfernen', onclick: () => { ablenker.splice(i, 1); zeichnen(); } }, L.symbol('muell')))));
      pruefen();
    };
    // Luecken neu lesen, wenn sich der Text aendert; Gruppen bleiben beim gleichen Wort erhalten
    const neuLesen = () => {
      const alt = luecken.slice();
      luecken = lueckenAus(text.wert()).map(wort => {
        const i = alt.findIndex(l => l.wort === wort);
        return { wort, gruppe: i >= 0 ? alt.splice(i, 1)[0].gruppe : 1 };
      });
      zeichnen();
    };
    let uhr = null;
    text.feld.addEventListener('input', () => { clearTimeout(uhr); uhr = setTimeout(neuLesen, 300); });
    const markieren = () => {
      const s = getSelection();
      const wort = s.rangeCount && text.feld.contains(s.anchorNode) ? s.toString().trim() : '';
      if (!wort) return L.meldung('Bitte zuerst im Text das Wort markieren, das zur Lücke werden soll.', true);
      if (/[[\]]/.test(wort) || wort.length > 200) return L.meldung('Das markierte Stück eignet sich nicht als Lücke.', true);
      text.einfuegen('[[' + wort + ']]');
      neuLesen();
    };
    zeichnen();
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' },
        el('div', { class: 'zeile' }, el('button', { type: 'button', onmousedown: ev => ev.preventDefault(), onclick: markieren }, '[[ ]] Markiertes Wort → Lücke'),
          el('span', { class: 'leise klein', text: 'oder im Text [[Wort]] schreiben' })),
        L.feld('Darstellung in Moodle', art, 'Auf Papier: Auswahl → Wörter an der Lücke zum Unterstreichen; Ziehen → nummerierte Lücken, Wortliste unter dem Text.'),
        el('div', { class: 'fr-label', text: 'Lücken' }), lueckenOrt,
        el('div', { class: 'fr-label', text: 'Falsche Wörter (Ablenker), je Gruppe' }), ablenkerOrt,
        el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => { ablenker.push({ wort: '', gruppe: 1 }); zeichnen(); ablenkerOrt.querySelector('.fr-ablenker:last-child input').focus(); } },
          L.symbol('plus'), 'Ablenker'), el('label', { class: 'zeile' }, mischen, 'Wörter mischen'), unbegrenztFeld),
        warnung,
        el('p', { class: 'leise klein', text: 'Bewertung: Jede richtig gefüllte Lücke bringt ihren Anteil der Punkte.' })),
      wert: () => {
        neuLesen();
        return Object.assign({ darstellung, mischen: mischen.checked, unbegrenzt: darstellung === 'ziehen' && unbegrenzt.checked,
          gruppen: luecken.map(l => l.gruppe), ablenker: ablenker.filter(a => a.wort.trim()).map(a => ({ wort: a.wort.trim(), gruppe: a.gruppe })) },
        rueckmeldungen(d));
      },
    };
  }

  // Numerisch: Antwort in der Grundeinheit, Toleranz, Einheiten als Auswahlmenue (Grundeinheit + Vorsatzzeichen)
  function numFelder(d) {
    const a0 = d.antworten[0] || { wert: '', toleranz: 1, toleranzart: 'relativ', anteil: 100 };
    const weitere = d.antworten.slice(1);
    const wert = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(a0.wert), required: true, placeholder: 'z. B. 0,001067' });
    const tol = toleranzFelder(a0.toleranz, a0.toleranzart);
    const einh = einheitenFelder(d, () => { try { return zahl(wert.value, 'die Antwort'); } catch (e) { return null; } });
    wert.addEventListener('change', einh.zeichnen);
    return {
      element: el('div', { class: 'stapel', style: 'gap:10px' },
        el('div', { class: 'fr-drei' }, L.feld('Richtige Antwort (in der Grundeinheit)', wert), tol.feld, L.feld('Einheit', einh.anzeige)),
        einh.element, tol.hinweis),
      wert: () => Object.assign({ antworten: [{ wert: zahl(wert.value, 'die richtige Antwort'), toleranz: tol.wert().toleranz,
        toleranzart: tol.wert().toleranzart, anteil: 100, feedback: a0.feedback || '' }].concat(weitere) }, einh.wert()),
    };
  }

  function toleranzFelder(wert, art) {
    const tol = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(wert), class: 'fr-zahl', 'aria-label': 'Toleranz' });
    const tolArt = el('select', { 'aria-label': 'Art der Toleranz' }, el('option', { value: 'relativ', text: '% relativ' }), el('option', { value: 'absolut', text: 'absolut' }));
    tolArt.value = art === 'relativ' ? 'relativ' : 'absolut';
    const hinweis = el('div', { class: 'banner', text: 'Toleranz 0: Nur der exakte Wert zählt. Bei gerundeten Ergebnissen besser eine kleine Toleranz (z. B. 1 %).' });
    const pruefen = () => { hinweis.hidden = Number(String(tol.value).replace(',', '.')) !== 0; };
    tol.addEventListener('input', pruefen);
    pruefen();
    return { feld: L.feld('Toleranz', el('span', { class: 'zeile' }, tol, tolArt), 'Moodle zählt Antworten in diesem Bereich als richtig.'),
      hinweis, wert: () => ({ toleranz: zahl(tol.value || 0, 'die Toleranz'), toleranzart: tolArt.value }) };
  }

  // Einheiten (numerisch und berechnet): Grundeinheit + Vorsatzzeichen, Faktoren fuer Moodle, „richtig wäre“ zum Wert wertFn()
  function einheitenFelder(d, wertFn) {
    let einheiten = (d.einheiten || []).map(e => Object.assign({}, e));
    const anzeige = el('select', {}, el('option', { value: 'auswahl', text: 'Auswahlmenü (Drop-down)' }),
      el('option', { value: 'eingabe', text: 'Eingabefeld' }), el('option', { value: 'keine', text: 'keine Einheit' }));
    anzeige.value = d.anzeige || 'auswahl';   // neue Fragen: Auswahlmenue; ohne Einheiten wird beim Speichern 'keine'
    const abzug = el('input', { type: 'text', inputmode: 'decimal', value: zahlText(Math.round((d.einheit_abzug ?? 0.1) * 1000) / 10), class: 'fr-zahl' });
    const einheitOrt = el('div', { class: 'stapel', style: 'gap:8px' });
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
      const w = wertFn();
      L.setzen(einheitOrt, anzeige.value === 'keine' ? null : [
        el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Grundeinheit' }), grundEingabe,
          GRUNDEINHEITEN.map(x => el('button', { type: 'button', class: 'chip' + (x === g ? ' blau' : ''),
            onclick: () => ausVorsaetzen(x, (F.daten.vorgaben.vorsaetze || {})[x] || ['']) }, x))),
        g ? el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Vorsatzzeichen' }),
          Object.keys(VORSATZ).map(v => el('button', { type: 'button', class: 'chip' + (aktiv.includes(v) ? ' blau' : ''), 'aria-pressed': aktiv.includes(v) ? 'true' : 'false',
            disabled: v === '' ? true : null,
            onclick: () => ausVorsaetzen(g, aktiv.includes(v) ? aktiv.filter(x => x !== v) : aktiv.concat([v])) }, v || 'ohne (' + g + ')')),
          vorgabe ? el('span', { class: 'leise klein', text: 'Standard für ' + g + ': ' + vorgabe.map(v => v + g).join(' · ') }) : null) : null,
        einheiten.length ? el('div', { class: 'fr-scroll' }, el('table', { class: 'fr-tab' }, el('thead', {}, el('tr', {}, el('th', { text: 'Einheit' }), el('th', { text: 'Faktor für Moodle' }),
          el('th', { text: 'richtig wäre' }), el('th'))),
        el('tbody', {}, einheiten.map((e, i) => el('tr', {},
          el('td', {}, el('input', { type: 'text', value: e.name, class: 'fr-einheit', 'aria-label': 'Einheit', onchange: ev => { e.name = ev.target.value.trim(); zeichnen(); } })),
          el('td', {}, el('input', { type: 'text', inputmode: 'decimal', value: zahlText(e.faktor), class: 'fr-faktor', readonly: i === 0 ? true : null,
            'aria-label': 'Faktor', onchange: ev => { try { e.faktor = zahl(ev.target.value, 'den Faktor'); } catch (f) { L.meldung(f.message, true); } zeichnen(); } })),
          el('td', { class: 'leise', text: w === null || w === undefined ? '' : zahlText(w * e.faktor) + ' ' + e.name }),
          el('td', {}, i ? el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Einheit entfernen', onclick: () => { einheiten.splice(i, 1); zeichnen(); } },
            L.symbol('muell')) : null)))))) : null,
        einheiten.length ? el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => { einheiten.push({ name: '', faktor: 1 }); zeichnen(); } },
          L.symbol('plus'), 'eigene Einheit'),
        el('label', { class: 'zeile' }, 'Abzug bei falscher Einheit', abzug, '%')) : null,
        einheiten.some(e => /ω$/.test(e.name)) ? el('div', { class: 'banner warnung', text: 'ω ist die Kreisfrequenz. Für Ohm bitte Ω verwenden.' }) : null,
        einheiten.some(e => /[$\\]/.test(e.name)) ? el('div', { class: 'banner warnung', text: 'LaTeX in Einheiten zeigt das Auswahlmenü in Moodle nicht als Formel. Besser einfache Zeichen (µ, Ω).' }) : null,
      ]);
    };
    anzeige.addEventListener('change', zeichnen);
    zeichnen();
    return {
      anzeige, element: einheitOrt, zeichnen, grund,
      // Einheit aus der Rechnung uebernehmen, solange noch keine Einheiten eingetragen sind (mit den Standard-Vorsaetzen)
      vorschlagen: g => {
        if (!g || einheiten.some(e => e.name) || anzeige.value === 'keine') return;
        ausVorsaetzen(g, (F.daten.vorgaben.vorsaetze || {})[g] || ['']);
      },
      wert: () => {
        const anz = anzeige.value;
        const liste = anz === 'keine' ? [] : einheiten.filter(e => e.name);
        return { einheiten: liste, anzeige: liste.length ? anz : 'keine', einheit_abzug: zahl(abzug.value || 0, 'den Abzug') / 100,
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

  // Berechnete Fragen aus Moodle, die sich nicht in eine Rechnung uebersetzen liessen: nur ansehen, Text und Punkte aenderbar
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
        el('div', { class: 'banner', text: 'Diese Frage ließ sich nicht in eine Rechnung übersetzen (z. B. mehrere Antworten oder Funktionen, die der Formel-Editor nicht kennt). '
          + 'Text und Punkte sind änderbar, beim Export bleibt die Formel wie aus Moodle.' })),
      wert: () => ({}),
    };
  }

  // --- Berechnete Fragen (0.35.0): Variablen der Aufgabe, mehrzeilige Rechnung wie am Casio fx-991, Probe ---

  // Gemeinsamer Zustand aller berechneten Teile einer Aufgabe: Variablen, Wertesaetze, Winkel, Live-Rechnung beim Server
  function rechenKontext(a) {
    const v = F.daten.vorgaben;
    const roh = a.rechnung && a.rechnung.variablen ? a.rechnung : { variablen: [], saetze: [], winkel: v.winkel || 'grad' };
    const R = { rechnung: JSON.parse(JSON.stringify(roh)), satz: 0, ergebnis: null, hoerer: [], teile: () => [] };
    R.rechnung.saetze = R.rechnung.saetze || [];
    let uhr = null, nr = 0;
    R.aendern = () => { clearTimeout(uhr); uhr = setTimeout(R.rechnen, 250); };
    R.rechnen = async () => {
      const teile = R.teile();
      if (!teile.some(Boolean)) return;
      const meine = ++nr;
      try {
        const res = await L.api('POST', '/api/formel/rechnen', { rechnung: R.rechnung, satz: R.satz, teile: teile.map(t => t ? t.rechenDaten() : null) });
        if (meine !== nr) return;
        R.ergebnis = res;
        res.teile.forEach((x, i) => { if (teile[i] && x) teile[i].zeigen(x); });
        R.hoerer.forEach(f => f(res));
      } catch (e) { /* naechste Eingabe versucht es wieder */ }
    };
    R.namen = () => R.rechnung.variablen.map(x => x.name).filter(Boolean);
    R.zeilenNamen = () => R.teile().filter(Boolean).flatMap(t => t.rechenDaten().zeilen.map(z => z.name)).filter(Boolean);
    const zufall = x => { const f = 10 ** (x.stellen || 0); return Math.round((x.von + Math.random() * (x.bis - x.von)) * f) / f; };
    R.fuellen = name => {
      const x = R.rechnung.variablen.find(y => y.name === name);
      if (!x) return;
      if (!R.rechnung.saetze.length) R.rechnung.saetze = Array.from({ length: v.wertesaetze || 20 }, () => ({}));
      R.rechnung.saetze.forEach(s => { s[name] = zufall(x); });
    };
    R.wuerfeln = anzahl => {
      R.rechnung.saetze = Array.from({ length: anzahl }, () => ({}));
      R.rechnung.variablen.forEach(x => R.rechnung.saetze.forEach(s => { s[x.name] = zufall(x); }));
      R.satz = 0;
    };
    R.wertText = name => {
      const x = R.rechnung.variablen.find(y => y.name === name);
      const s = R.rechnung.saetze[R.satz];
      if (!x || !s || s[name] === undefined) return null;
      return Number(s[name]).toFixed(x.stellen || 0).replace('.', ',');
    };
    // Knoepfe "{ur}" unter einem Texteditor und Vorschau des Textes mit den Werten des gewaehlten Satzes
    R.textHilfe = ed => {
      const knoepfe = el('div', { class: 'zeile fm-chips' });
      const probe = el('div', { class: 'fm-textprobe' });
      const zeichnen = () => {
        const namen = R.namen();
        L.setzen(knoepfe, namen.length ? [el('span', { class: 'leise klein', text: 'Variable in den Text:' }),
          namen.map(n => el('button', { type: 'button', class: 'chip', onmousedown: ev => ev.preventDefault(), onclick: () => ed.einfuegen('{' + n + '}') }, '{' + n + '}'))] : null);
        const t = ed.wert();
        const mit = /\{[A-Za-z][A-Za-z0-9_]*\}/.test(t);
        probe.hidden = !mit || !R.rechnung.saetze.length;
        if (!probe.hidden) L.setzen(probe, el('span', { class: 'leise klein', text: 'Mit Wertesatz ' + (R.satz + 1) + ': ' }),
          html(el('span'), t.replace(/\{([A-Za-z][A-Za-z0-9_]*)\}/g, (m, n) => { const w = R.wertText(n); return w === null ? m : '<b>' + w + '</b>'; })));
      };
      ed.feld.addEventListener('input', () => { clearTimeout(ed.uhr); ed.uhr = setTimeout(zeichnen, 400); });
      R.hoerer.push(zeichnen);
      zeichnen();
      return el('div', { class: 'stapel', style: 'gap:4px' }, knoepfe, probe);
    };
    return R;
  }

  // Variablen-Tabelle, Winkel, Wertesaetze (Anzahl, neu wuerfeln, Satz fuer die Anzeige, bearbeiten)
  function variablenFelder(R) {
    const ort = el('fieldset', { class: 'fr-teil fm-variablen' });
    const unbekanntOrt = el('div', { class: 'zeile' });
    let offen = false;
    const neueVariable = name => {
      const frei = name || 'abcdefghkmnpqrstuvwxyz'.split('').find(c => !R.namen().includes(c)) || 'x' + (R.rechnung.variablen.length + 1);
      R.rechnung.variablen.push({ name: frei, von: 1, bis: 10, stellen: 1 });
      R.fuellen(frei);
      zeichnen(); R.aendern();
    };
    const unbekanntZeichnen = () => {
      const u = R.ergebnis ? [...new Set(R.ergebnis.teile.filter(Boolean).flatMap(t => t.unbekannt))].filter(n => !R.namen().includes(n)) : [];
      L.setzen(unbekanntOrt, el('button', { type: 'button', onclick: () => neueVariable() }, L.symbol('plus'), 'Variable'),
        u.map(n => el('button', { type: 'button', class: 'chip blau', title: 'In der Rechnung benutzt, aber noch keine Variable',
          onclick: () => neueVariable(n) }, '+ ' + n + ' anlegen')));
    };
    R.hoerer.push(unbekanntZeichnen);
    const zahlFeld = (wert, titel, setzen) => el('input', { type: 'text', inputmode: 'decimal', value: zahlText(wert), class: 'fr-zahl', 'aria-label': titel,
      onchange: ev => { try { setzen(zahl(ev.target.value, titel)); } catch (f) { L.meldung(f.message, true); ev.target.value = zahlText(wert); } } });
    const zeichnen = () => {
      const r = R.rechnung;
      const winkel = el('div', { class: 'segment', role: 'group', 'aria-label': 'Winkel' }, [['grad', 'DEG (Grad)'], ['bogen', 'RAD']].map(([w, t]) =>
        el('button', { type: 'button', class: r.winkel === w ? 'an' : null, onclick: () => { r.winkel = w; zeichnen(); R.aendern(); } }, t)));
      const anzahl = el('input', { type: 'number', min: 1, max: 100, value: r.saetze.length || F.daten.vorgaben.wertesaetze || 20, class: 'fr-zahl', 'aria-label': 'Anzahl Wertesätze' });
      const satzWahl = el('select', { 'aria-label': 'Wertesatz für die Anzeige', onchange: ev => { R.satz = Number(ev.target.value); R.rechnen(); } },
        r.saetze.map((s, i) => el('option', { value: i, selected: i === R.satz ? true : null, text: 'Satz ' + (i + 1) })));
      L.setzen(ort, el('legend', { class: 'fm-legende' }, 'Variablen'),
        el('div', { class: 'zeile' }, el('span', { class: 'leise klein', text: 'Gelten für alle berechneten Teilaufgaben. Im Text als {name}, in der Rechnung einfach als name.' }),
          el('span', { class: 'rechts zeile' }, el('span', { class: 'fr-label', text: 'Winkel' }), winkel)),
        r.variablen.length ? el('div', { class: 'fm-rahmen' }, el('table', { class: 'fr-tab fm-vartab' },
          el('thead', {}, el('tr', {}, ['Variable', 'von', 'bis', 'Nachkommastellen', 'Werte', ''].map(x => el('th', { text: x })))),
          el('tbody', {}, r.variablen.map((x, i) => el('tr', {},
            el('td', {}, el('input', { type: 'text', value: x.name, class: 'fr-einheit fm-varname', 'aria-label': 'Name der Variable', spellcheck: 'false',
              onchange: ev => {
                const neu = ev.target.value.trim().replace(/[{}]/g, '');
                if (!/^[A-Za-z][A-Za-z0-9_]*$/.test(neu)) { L.meldung('Variablen wie in Moodle: Buchstaben, Ziffern und _, zuerst ein Buchstabe.', true); ev.target.value = x.name; return; }
                if (R.namen().includes(neu) && neu !== x.name) { L.meldung('Diese Variable gibt es schon.', true); ev.target.value = x.name; return; }
                r.saetze.forEach(s => { s[neu] = s[x.name]; if (neu !== x.name) delete s[x.name]; });
                x.name = neu; zeichnen(); R.aendern();
              } })),
            el('td', {}, zahlFeld(x.von, 'von', w => { x.von = w; R.fuellen(x.name); zeichnen(); R.aendern(); })),
            el('td', {}, zahlFeld(x.bis, 'bis', w => { x.bis = w; R.fuellen(x.name); zeichnen(); R.aendern(); })),
            el('td', {}, el('input', { type: 'number', min: 0, max: 10, value: x.stellen, class: 'fr-zahl', 'aria-label': 'Nachkommastellen',
              onchange: ev => { x.stellen = Math.max(0, Math.min(10, Number(ev.target.value) || 0)); R.fuellen(x.name); zeichnen(); R.aendern(); } })),
            el('td', { class: 'leise klein', text: r.saetze.slice(0, 4).map(s => zahlText(s[x.name])).join(' · ') + (r.saetze.length > 4 ? ' …' : '') }),
            el('td', {}, el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Variable entfernen', onclick: () => {
              r.variablen.splice(i, 1); r.saetze.forEach(s => delete s[x.name]); zeichnen(); R.aendern();
            } }, L.symbol('muell')))))))) : el('p', { class: 'leise klein', text: 'Noch keine Variable. Lege z. B. ur von 1 bis 10 mit 1 Nachkommastelle an; Moodle zieht für jede Person einen Wertesatz.' }),
        unbekanntOrt,
        r.variablen.length ? el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Wertesätze' }), anzahl,
          el('button', { type: 'button', onclick: () => {
            const n = Math.max(1, Math.min(100, Number(anzahl.value) || 20));
            if (r.saetze.length && !confirm('Alle ' + r.saetze.length + ' Wertesätze neu würfeln?')) return;
            R.wuerfeln(n); zeichnen(); R.aendern();
          } }, '🎲 Neu würfeln'),
          el('span', { class: 'fr-label', text: 'Anzeige mit' }), satzWahl,
          el('button', { type: 'button', class: 'fr-mini-text', onclick: () => { offen = !offen; zeichnen(); } }, offen ? 'Wertesätze ausblenden' : 'Wertesätze bearbeiten')) : null,
        offen && r.variablen.length ? el('div', { class: 'fm-saetze' }, el('table', { class: 'fr-tab' },
          el('thead', {}, el('tr', {}, el('th', { text: 'Satz' }), r.variablen.map(x => el('th', { text: x.name })))),
          el('tbody', {}, r.saetze.map((s, k) => el('tr', { class: k === R.satz ? 'aktiv' : null }, el('td', { text: String(k + 1) }),
            r.variablen.map(x => el('td', {}, zahlFeld(s[x.name], x.name + ' in Satz ' + (k + 1), w => { s[x.name] = w; R.aendern(); })))))))) : null);
      unbekanntZeichnen();
    };
    zeichnen();
    R.hoerer.push(() => { if (ort.querySelector('select[aria-label="Wertesatz für die Anzeige"]')?.options.length !== R.rechnung.saetze.length) zeichnen(); });
    return { element: ort, zeichnen };
  }

  // Tastenfeld wie am Taschenrechner: fuegt in das zuletzt benutzte Formelfeld ein
  function tastenfeld(ziel, namen) {
    const ort = el('div', { class: 'fm-tasten', role: 'group', 'aria-label': 'Tastenfeld' });
    const tun = (aktion) => {
      const f = ziel();
      if (!f) return;
      f.focus();
      const a = f.selectionStart ?? f.value.length, b = f.selectionEnd ?? a;
      if (aktion === '⌫') { if (a !== b) f.setRangeText('', a, b, 'end'); else if (a > 0) f.setRangeText('', a - 1, a, 'end'); }
      else if (aktion === '←') f.setSelectionRange(Math.max(0, a - 1), Math.max(0, a - 1));
      else if (aktion === '→') f.setSelectionRange(Math.min(f.value.length, b + 1), Math.min(f.value.length, b + 1));
      else f.setRangeText(aktion, a, b, 'end');
      f.dispatchEvent(new Event('input', { bubbles: true }));
    };
    const taste = (text, einfuegen, klasse, titel) => el('button', { type: 'button', class: 'fm-taste ' + (klasse || ''), title: titel || null,
      onmousedown: ev => ev.preventDefault(), onclick: () => tun(einfuegen ?? text) }, text);
    const zeichnen = () => L.setzen(ort,
      el('div', { class: 'fm-tasten-namen' }, namen().map(n => taste(n, n, 'name'))),
      el('div', { class: 'fm-tasten-raster' },
        taste('a/b', '/', 'fkt', 'Bruch (geteilt)'), taste('√', '√(', 'fkt', 'Wurzel'), taste('x²', '²', 'fkt'), taste('xʸ', '^', 'fkt', 'hoch'),
        taste('7'), taste('8'), taste('9'), taste('⌫', '⌫', 'loeschen', 'Zeichen löschen'),
        taste('sin', 'sin(', 'fkt'), taste('cos', 'cos(', 'fkt'), taste('tan', 'tan(', 'fkt'), taste('π', 'π', 'fkt'),
        taste('4'), taste('5'), taste('6'), taste('÷', '/', 'op'),
        taste('sin⁻¹', 'sin⁻¹(', 'fkt'), taste('cos⁻¹', 'cos⁻¹(', 'fkt'), taste('tan⁻¹', 'tan⁻¹(', 'fkt'), taste('×10ˣ', '·10^', 'fkt', 'mal Zehnerpotenz'),
        taste('1'), taste('2'), taste('3'), taste('×', '·', 'op'),
        taste('ln', 'ln(', 'fkt'), taste('log', 'log(', 'fkt'), taste('(', '(', 'fkt'), taste(')', ')', 'fkt'),
        taste('0'), taste(','), taste('−', '−', 'op'), taste('+', '+', 'op'),
        taste('←', '←', 'fkt', 'Cursor nach links'), taste('→', '→', 'fkt', 'Cursor nach rechts')));
    zeichnen();
    return { element: ort, zeichnen };
  }

  function berechnetFelder(d, R) {
    const zeilen = (d.zeilen && d.zeilen.length ? d.zeilen : [{ name: 'Ergebnis', formel: '', einheit: '' }]).map(z => Object.assign({}, z));
    const zeilenOrt = el('div', { class: 'fm-zeilen' });
    let ausgaben = [], felder = [], fokus = null, letzte = null, probeAlle = false;
    const stellen = el('input', { type: 'number', min: 0, max: 10, value: d.stellen ?? 4, class: 'fr-zahl', 'aria-label': 'Stellen' });
    const stellenArt = el('select', { 'aria-label': 'Art der Rundung' }, el('option', { value: 'signifikant', text: 'signifikante Stellen' }),
      el('option', { value: 'nachkomma', text: 'Nachkommastellen' }));
    stellenArt.value = d.stellenart === 'nachkomma' ? 'nachkomma' : 'signifikant';
    [stellen, stellenArt].forEach(x => x.addEventListener('change', R.aendern));
    const tol = toleranzFelder(d.toleranz ?? 1, d.toleranzart || 'relativ');
    const ergebnisWert = () => { const z = letzte && letzte.zeilen[letzte.zeilen.length - 1]; return z && z.wert !== undefined ? z.wert : null; };
    const einh = einheitenFelder(d, ergebnisWert);
    const moodleOrt = el('div', { class: 'fm-moodle' });
    const probeOrt = el('div', { class: 'stapel', style: 'gap:6px' });
    let tastenAn = gemerkt('tasten') === null ? matchMedia('(pointer: coarse)').matches : gemerkt('tasten') === '1';
    const tasten = tastenfeld(() => fokus || felder[felder.length - 1], () => [...new Set(R.namen().concat(R.zeilenNamen()))]);
    const tastenKnopf = el('button', { type: 'button', class: 'fr-mini-text', 'aria-pressed': tastenAn ? 'true' : 'false' }, 'Tastenfeld');
    tastenKnopf.addEventListener('click', () => { tastenAn = !tastenAn; merken('tasten', tastenAn ? '1' : '0'); tastenKnopf.setAttribute('aria-pressed', tastenAn ? 'true' : 'false'); tasten.element.hidden = !tastenAn; });
    tasten.element.hidden = !tastenAn;
    const freierName = () => { let k = 1; const n = R.zeilenNamen(); while (n.includes('Z' + k)) k++; return 'Z' + k; };
    const mc = d.auswahl ? auswahlFelder(d.auswahl, () => zeilen[zeilen.length - 1], R) : null;

    // Ersatzwerte: wer ein frueheres Ergebnis (z. B. I_B aus a) nicht hat, rechnet mit einem Ersatzwert weiter
    const ersatz = (d.ersatz || []).map(e => ({ name: e.name, formel: e.formel === e.name ? '' : e.formel, stellen: e.stellen ?? 2, einheit: e.einheit || '' }));
    const ersatzOrt = el('div', { class: 'stapel fm-ersatz', style: 'gap:6px' });
    const ersatzMeldung = el('div', { class: 'stapel', style: 'gap:4px' });
    let ersatzAusgaben = [], ersatzSchluessel = null, selbst = null;
    const frueher = () => {
      const alle = R.teile(), i = alle.indexOf(selbst);
      return i <= 0 ? [] : alle.slice(0, i).filter(Boolean).flatMap(t => t.rechenDaten().zeilen).filter(z => z.name);
    };
    const ersatzZeichnen = () => {
      const vorher = frueher();
      ersatzSchluessel = vorher.map(z => z.name + '|' + z.einheit).join(',');
      ersatzAusgaben = [];
      if (!vorher.length && !ersatz.length) return L.setzen(ersatzOrt, null);
      L.setzen(ersatzOrt,
        el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Ersatzwerte' }),
          el('span', { class: 'leise klein', text: 'Für alle, die ein früheres Ergebnis nicht haben: Der Wert steht als Hinweis im Text, und Moodle wertet die Rechnung mit dem Ersatzwert ebenfalls als richtig.' })),
        ersatz.map((e, i) => {
          const wahl = el('select', { 'aria-label': 'Früheres Ergebnis' }, el('option', { value: '', text: 'Ergebnis wählen …' }),
            vorher.map(z => el('option', { value: z.name, text: z.name + (z.einheit ? ' (' + z.einheit + ')' : ''), selected: z.name === e.name ? true : null })));
          wahl.addEventListener('change', () => {
            e.name = wahl.value;
            const z = vorher.find(x => x.name === e.name);
            e.einheit = z ? z.einheit || '' : '';
            ersatzZeichnen(); R.aendern();
          });
          const formel = el('input', { type: 'text', value: e.formel || '', class: 'fm-ein', spellcheck: 'false', autocomplete: 'off', 'aria-label': 'Formel für den Ersatzwert',
            placeholder: e.name ? e.name + '  (oder z. B. ' + e.name + '·1,2)' : 'Formel', oninput: ev => { e.formel = ev.target.value; R.aendern(); } });
          const stellen = el('input', { type: 'number', min: 1, max: 6, value: e.stellen, class: 'fr-zahl', 'aria-label': 'Signifikante Stellen',
            oninput: ev => { e.stellen = Number(ev.target.value) || 2; R.aendern(); } });
          const einheit = el('input', { type: 'text', value: e.einheit, class: 'fm-einheit-ein', placeholder: 'Einheit', 'aria-label': 'Einheit des Ersatzwerts',
            oninput: ev => { e.einheit = ev.target.value.trim(); R.aendern(); } });
          const aus = el('div', { class: 'fm-ausgabe' });
          ersatzAusgaben.push(aus);
          return el('div', { class: 'fm-zeile' },
            el('div', { class: 'fm-eingabe fm-ersatz-ein' }, wahl, el('span', { class: 'fm-gleich', text: '=' }), formel,
              el('span', { class: 'leise klein', text: 'auf' }), stellen, el('span', { class: 'leise klein', text: 'Stellen in' }), einheit,
              el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Ersatzwert entfernen', onclick: () => { ersatz.splice(i, 1); ersatzZeichnen(); R.aendern(); } }, L.symbol('muell'))),
            aus);
        }),
        ersatz.length < 3 && vorher.length ? el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => {
          ersatz.push({ name: '', formel: '', stellen: 2, einheit: '' }); ersatzZeichnen();
        } }, L.symbol('plus'), 'Ersatzwert')) : null,
        ersatzMeldung);
      ersatzFuellen();
    };
    const nameHtml = n => { const [a, b] = n.split(/_(.*)/s); return esc(a) + (b ? '<sub>' + esc(b.replace(/_/g, ' ')) + '</sub>' : ''); };
    const ersatzFuellen = () => {
      const info = (letzte && letzte.ersatz) || [];
      const gueltig = ersatz.filter(e => e.name);
      ersatz.forEach((e, i) => {
        const o = ersatzAusgaben[i];
        if (!o) return;
        const x = e.name ? info[gueltig.indexOf(e)] : null;
        if (!e.name) return L.setzen(o, el('span', { class: 'leise klein', text: 'Welches frühere Ergebnis soll ersetzt werden?' }));
        if (!x) return L.setzen(o, null);
        L.setzen(o, x.fehler ? el('span', { class: 'fm-fehler', text: x.fehler })
          : el('span', { class: 'fm-wert' }, e.name + ' = ', el('b', { text: x.text }), x.einheit ? ' ' + x.einheit : '', el('span', { class: 'leise' }, ' (Satz ' + (R.satz + 1) + ')')),
          x.gleich && x.gleich.length ? el('div', { class: 'fm-fehler' }, '⚠ Gleich dem richtigen Ergebnis in Wertesatz ' + x.gleich.slice(0, 8).join(', ') + (x.gleich.length > 8 ? ' …' : '') +
            '. Der Ersatzwert verrät so die Lösung der früheren Teilaufgabe. Formel ändern, z. B. „' + e.name + '·1,2“, oder weniger Stellen.') : null);
      });
      if (!letzte || !gueltig.length) return L.setzen(ersatzMeldung, null);
      const g = einh.grund();
      const z = zeilen[zeilen.length - 1];
      const ok = info.length === gueltig.length && info.every(x => !x.fehler && x.text);
      L.setzen(ersatzMeldung,
        letzte.ersatz_fehler ? el('div', { class: 'banner warnung', text: letzte.ersatz_fehler }) : null,
        !letzte.ersatz_fehler && ok ? el('div', { class: 'fm-textprobe' }, el('span', { class: 'leise klein', text: 'Hinweis im Test: ' }),
          html(el('i'), 'Falls Sie ' + gueltig.map(e => nameHtml(e.name)).join(' oder ') + ' nicht berechnen konnten, rechnen Sie mit ' +
            gueltig.map((e, i) => nameHtml(e.name) + ' = ' + esc(info[i].text) + (info[i].einheit ? ' ' + esc(info[i].einheit) : '')).join(' und ') + ' weiter.')) : null,
        letzte.mit_ersatz ? el('div', { class: 'leise klein' }, 'Mit Ersatzwert ergibt sich ', el('b', { text: letzte.mit_ersatz + (g || z.einheit ? ' ' + (g || z.einheit) : '') }),
          ' (Satz ' + (R.satz + 1) + '). Moodle wertet das ebenfalls als richtig.') : null,
        letzte.mit_ersatz_fehler ? el('div', { class: 'fm-fehler', text: 'Mit Ersatzwert: ' + letzte.mit_ersatz_fehler }) : null);
    };

    const ausgabeFuellen = i => {
      const o = ausgaben[i], z = zeilen[i], e = letzte && letzte.zeilen[i];
      if (!o) return;
      const ergebnis = i === zeilen.length - 1;
      if (!z.formel.trim()) return L.setzen(o, el('span', { class: 'leise klein', text: ergebnis ? 'Rechnung für das Ergebnis, z. B. U_LSB/0,1' : '' }));
      if (!e) return;
      L.setzen(o, e.html ? html(el('span', { class: 'fm-heft' }), e.html) : null,
        e.fehler ? el('span', { class: 'fm-fehler', text: e.fehler })
          : el('span', { class: 'fm-wert' }, ' = ', el('b', { text: e.text || '' }), z.einheit ? ' ' + z.einheit : '',
            ergebnis && letzte.probe[R.satz] && letzte.probe[R.satz].gerundet ? el('span', { class: 'leise' }, ' ≈ ' + letzte.probe[R.satz].gerundet + (z.einheit ? ' ' + z.einheit : '')) : null));
    };

    const zeichnen = () => {
      ausgaben = []; felder = [];
      L.setzen(zeilenOrt, zeilen.map((z, i) => {
        const ergebnis = i === zeilen.length - 1;
        const name = el('input', { type: 'text', value: z.name, class: 'fm-name-ein', 'aria-label': 'Name der Zeile ' + (i + 1), spellcheck: 'false', autocomplete: 'off',
          oninput: ev => { z.name = ev.target.value.trim(); R.aendern(); } });
        const formel = el('input', { type: 'text', value: z.formel, class: 'fm-ein', 'aria-label': 'Rechnung Zeile ' + (i + 1), spellcheck: 'false',
          autocomplete: 'off', autocapitalize: 'off', placeholder: i === 0 ? 'z. B. ur/(2^n − 1)' : '',
          oninput: ev => { z.formel = ev.target.value; R.aendern(); },
          onfocus: ev => { fokus = ev.target; tasten.zeichnen(); },
          onkeydown: ev => {
            if (ev.key !== 'Enter') return;
            ev.preventDefault();
            if (i < zeilen.length - 1) felder[i + 1].focus();
            else { zeilen.push({ name: freierName(), formel: '', einheit: '' }); zeichnen(); R.aendern(); felder[felder.length - 1].focus(); }
          } });
        felder.push(formel);
        const einheit = el('input', { type: 'text', value: z.einheit || '', class: 'fm-einheit-ein', 'aria-label': 'Einheit Zeile ' + (i + 1), placeholder: 'Einheit',
          oninput: ev => { z.einheit = ev.target.value.trim(); ausgabeFuellen(i); },
          onchange: () => { if (i === zeilen.length - 1) einh.vorschlagen(z.einheit); } });
        const menue = [
          i > 0 ? ['hoch_pfeil', 'Nach oben', () => { zeilen.splice(i - 1, 0, zeilen.splice(i, 1)[0]); zeichnen(); R.aendern(); }] : null,
          i < zeilen.length - 1 ? ['runter_pfeil', 'Nach unten', () => { zeilen.splice(i + 1, 0, zeilen.splice(i, 1)[0]); zeichnen(); R.aendern(); }] : null,
          zeilen.length > 1 ? ['muell', 'Zeile entfernen', () => { zeilen.splice(i, 1); zeichnen(); R.aendern(); }, 'warnen'] : null,
        ];
        const aus = el('div', { class: 'fm-ausgabe' });
        ausgaben.push(aus);
        return el('div', { class: 'fm-zeile' + (ergebnis ? ' ergebnis' : '') },
          el('div', { class: 'fm-eingabe' }, el('span', { class: 'fm-nr', text: ergebnis ? 'Erg.' : String(i + 1), title: ergebnis ? 'Die letzte Zeile ist das Ergebnis' : null }),
            name, el('span', { class: 'fm-gleich', text: '=' }), formel, einheit,
            menue.some(Boolean) ? el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Zeile verschieben oder entfernen', onclick: ev => L.menue(ev, 'Zeile', menue) }, L.symbol('mehr')) : el('span', { class: 'fr-mini-platz' })),
          aus);
      }));
      zeilen.forEach((z, i) => ausgabeFuellen(i));
    };

    const probeZeichnen = () => {
      if (!letzte || !letzte.probe.length) return L.setzen(probeOrt, letzte && letzte.ohne_variable ? el('div', { class: 'banner warnung', text: 'Das Ergebnis hängt von keiner Variable ab.' }) : null);
      const namen = R.namen(), g = einh.grund();
      const zeigen = probeAlle ? letzte.probe : letzte.probe.slice(0, 5);
      L.setzen(probeOrt,
        letzte.ohne_variable ? el('div', { class: 'banner warnung', text: 'Das Ergebnis hängt von keiner Variable ab. Dafür bitte eine numerische Frage nehmen.' }) : null,
        el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Probe' }),
          letzte.fehler_saetze ? el('span', { class: 'fm-fehler', text: '✕ ' + letzte.fehler_saetze + ' von ' + letzte.probe.length + ' Wertesätzen ergeben einen Fehler – Bereiche der Variablen ändern oder neu würfeln.' })
            : el('span', { class: 'fm-ok', text: '✓ alle ' + letzte.probe.length + ' Wertesätze rechnen ohne Fehler' })),
        el('table', { class: 'fr-tab fm-probe' },
          el('thead', {}, el('tr', {}, el('th', { text: 'Satz' }), namen.map(n => el('th', { text: n })), el('th', { text: 'Ergebnis' }),
            el('th', { text: 'gerundet (' + stellen.value + ' ' + (stellenArt.value === 'signifikant' ? 'sign. Stellen' : 'Nachkommast.') + ')' }))),
          el('tbody', {}, zeigen.map((p, k) => el('tr', { class: k === R.satz ? 'aktiv' : null }, el('td', { text: String(k + 1) }),
            namen.map(n => el('td', { text: zahlText((R.rechnung.saetze[k] || {})[n]) })),
            p.fehler ? el('td', { class: 'warn', colspan: 2, text: p.fehler }) : [el('td', { text: p.text }), el('td', {}, el('b', { text: p.gerundet + (g ? ' ' + g : '') }))])))),
        letzte.probe.length > 5 ? el('button', { type: 'button', class: 'fr-mini-text', onclick: () => { probeAlle = !probeAlle; probeZeichnen(); } },
          probeAlle ? 'Nur die ersten 5' : 'Alle ' + letzte.probe.length + ' Wertesätze zeigen') : null);
    };

    zeichnen();
    selbst = {
      element: el('div', { class: 'stapel', style: 'gap:10px' },
        el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Rechnung' }),
          el('span', { class: 'leise klein', text: 'Eine Zeile je Zwischenergebnis, spätere Zeilen benutzen frühere Namen. ↵ = nächste Zeile.' }),
          el('span', { class: 'rechts' }, tastenKnopf)),
        zeilenOrt,
        el('div', { class: 'zeile' }, el('button', { type: 'button', onclick: () => {
          zeilen.splice(zeilen.length - 1, 0, { name: freierName(), formel: '', einheit: '' }); zeichnen(); R.aendern(); felder[zeilen.length - 2].focus();
        } }, L.symbol('plus'), 'Zwischenergebnis')),
        tasten.element, moodleOrt,
        mc ? [el('div', { class: 'fr-drei' }, L.feld('Antworten runden auf', el('span', { class: 'zeile' }, stellen, stellenArt), 'So erscheinen die Werte in Moodle und auf Papier.')),
          mc.element, probeOrt]
          : [el('div', { class: 'fr-drei' },
            L.feld('Ergebnis runden auf', el('span', { class: 'zeile' }, stellen, stellenArt), 'Bewertung und Anzeige in Moodle, Lösung im Papiertest.'),
            tol.feld, L.feld('Einheit', einh.anzeige)),
          einh.element, tol.hinweis, probeOrt, ersatzOrt]),
      rechenDaten: () => {
        let tw = {};
        try { tw = tol.wert(); } catch (e) { /* ungueltige Toleranz: Vorgabe */ }
        return Object.assign({ zeilen: zeilen.map(z => ({ name: z.name, formel: z.formel, einheit: z.einheit || '' })), stellen: Number(stellen.value) || 0,
          stellenart: stellenArt.value, ersatz: mc ? [] : ersatz.filter(e => e.name).map(e => ({ name: e.name, formel: e.formel || e.name, stellen: e.stellen, einheit: e.einheit })),
          auswahl: mc ? mc.rechenDaten() : undefined }, tw);
      },
      zeigen(res) {
        letzte = res;
        if (frueher().map(z => z.name + '|' + z.einheit).join(',') !== ersatzSchluessel) ersatzZeichnen();
        else ersatzFuellen();
        zeilen.forEach((z, i) => ausgabeFuellen(i));
        L.setzen(moodleOrt, res.moodle ? [el('span', { class: 'leise klein', text: 'Für Moodle: ' }), el('code', { class: 'fr-formel', text: res.moodle })] : null);
        probeZeichnen();
        if (mc) mc.zeigen(res);
        if (!einh.element.contains(document.activeElement)) einh.zeichnen();
      },
      wert: () => mc ? { zeilen: zeilen.map(z => ({ name: z.name, formel: z.formel, einheit: z.einheit || '' })), stellen: Number(stellen.value),
        stellenart: stellenArt.value, toleranz: d.toleranz ?? 1, toleranzart: d.toleranzart || 'relativ', auswahl: mc.wert() } : Object.assign({ zeilen: zeilen.map(z => ({ name: z.name, formel: z.formel, einheit: z.einheit || '' })),
        stellen: Number(stellen.value), stellenart: stellenArt.value,
        ersatz: ersatz.filter(e => e.name).map(e => ({ name: e.name, formel: e.formel || e.name, stellen: e.stellen, einheit: e.einheit })) }, tol.wert(), einh.wert()),
    };
    if (!mc) ersatzZeichnen();
    return selbst;
  }

  // Berechnete Multiple Choice: jede Antwort ist eine Formel aus Variablen und Zeilen; Schnellknoepfe fuer typische Fehler
  const klammer = f => (/^[A-Za-z][A-Za-z0-9_]*$/.test(f) ? f : '(' + f + ')');
  const SCHNELL = [['×10', f => klammer(f) + '·10'], ['÷10', f => klammer(f) + '/10'], ['×1000', f => klammer(f) + '·1000'],
    ['÷1000', f => klammer(f) + '/1000'], ['Kehrwert', f => '1/' + klammer(f)]];
  function auswahlFelder(a, ergebnisZeile, R) {
    const antworten = (a.antworten || []).map(x => Object.assign({ einheit: '', feedback: '' }, x));
    let einzeln = a.einzeln !== false;
    const mischen = el('input', { type: 'checkbox', checked: a.mischen !== false ? true : null });
    const ort = el('div', { class: 'fr-antworten' });
    const meldung = el('div');
    let ausgaben = [], letzte = null;
    const gruppe = 'bmc' + Math.random().toString(36).slice(2);
    const artKnopf = el('div', { class: 'segment', role: 'group', 'aria-label': 'Richtige Antworten' });
    const artZeichnen = () => L.setzen(artKnopf, [[true, 'Eine richtig'], [false, 'Mehrere richtig']].map(([w, t]) =>
      el('button', { type: 'button', 'aria-pressed': einzeln === w ? 'true' : 'false', onclick: () => { einzeln = w; if (w) einzelnMachen(); artZeichnen(); zeichnen(); } }, t)));
    const einzelnMachen = () => { let erste = true; antworten.forEach(x => { if (x.anteil > 0 && erste) { x.anteil = 100; erste = false; } else x.anteil = 0; }); };
    const einheitVon = x => x.einheit || (ergebnisZeile().einheit || '');
    const ergebnisName = () => ergebnisZeile().name || 'Ergebnis';
    const fuellen = () => {
      const liste = (letzte && letzte.auswahl) || [];
      antworten.forEach((x, i) => {
        const o = ausgaben[i], e = liste[i];
        if (!o) return;
        if (!x.formel.trim()) return L.setzen(o, el('span', { class: 'leise klein', text: 'Formel, z. B. ' + ergebnisName() + '·10' }));
        L.setzen(o, !e ? null : e.fehler ? el('span', { class: 'fm-fehler', text: e.fehler })
          : e.text ? el('span', { class: 'fm-wert' }, '= ', el('b', { text: e.text }), einheitVon(x) ? ' ' + einheitVon(x) : '', el('span', { class: 'leise' }, ' (Satz ' + (R.satz + 1) + ')')) : null);
      });
      const gleich = (letzte && letzte.auswahl_gleich) || [];
      L.setzen(meldung, gleich.length ? el('div', { class: 'banner warnung' }, 'Zwei Antworten ergeben denselben Wert in Wertesatz ' + gleich.slice(0, 8).join(', ')
        + (gleich.length > 8 ? ' …' : '') + '. So kann Moodle sie nicht unterscheiden: eine falsche Antwort ändern oder mehr Stellen.') : null);
    };
    const zeichnen = () => {
      ausgaben = [];
      L.setzen(ort, antworten.map((x, i) => {
        const richtig = el('input', { type: einzeln ? 'radio' : 'checkbox', name: einzeln ? gruppe : null, checked: x.anteil > 0 ? true : null, 'aria-label': 'Antwort ' + (i + 1) + ' ist richtig',
          onchange: ev => {
            if (einzeln) antworten.forEach((y, k) => { y.anteil = k === i ? 100 : 0; });
            else x.anteil = ev.target.checked ? 100 : 0;
            zeichnen();
          } });
        const formel = el('input', { type: 'text', value: x.formel, class: 'fm-ein', spellcheck: 'false', autocomplete: 'off', autocapitalize: 'off',
          'aria-label': 'Formel Antwort ' + (i + 1), oninput: ev => { x.formel = ev.target.value; R.aendern(); } });
        const einheit = el('input', { type: 'text', value: x.einheit, class: 'fm-einheit-ein', 'aria-label': 'Einheit Antwort ' + (i + 1),
          placeholder: ergebnisZeile().einheit || 'Einheit', oninput: ev => { x.einheit = ev.target.value.trim(); R.aendern(); } });
        const aus = el('div', { class: 'fm-ausgabe' });
        ausgaben.push(aus);
        return el('div', { class: 'fm-zeile' + (x.anteil > 0 ? ' ergebnis' : '') },
          el('div', { class: 'fm-eingabe' }, el('label', { class: 'fr-richtig', title: 'richtig' }, richtig), formel, einheit,
            el('button', { type: 'button', class: 'fr-mini', 'aria-label': 'Antwort entfernen', disabled: antworten.length <= 2 ? true : null,
              onclick: () => { antworten.splice(i, 1); if (einzeln && !antworten.some(y => y.anteil > 0)) antworten[0].anteil = 100; zeichnen(); R.aendern(); } }, L.symbol('muell'))),
          aus);
      }));
      fuellen();
    };
    const dazu = f => { if (antworten.length >= 10) return L.meldung('Höchstens 10 Antworten.', true);
      const leer = antworten.find(x => !x.formel.trim() && !(x.anteil > 0));
      if (leer) leer.formel = f; else antworten.push({ formel: f, anteil: 0, einheit: '', feedback: '' });
      zeichnen(); R.aendern(); };
    artZeichnen();
    zeichnen();
    return {
      element: el('div', { class: 'stapel', style: 'gap:8px' },
        el('div', { class: 'zeile' }, el('span', { class: 'fr-label', text: 'Antworten' }), artKnopf,
          el('span', { class: 'leise klein', text: 'Jede Antwort ist eine Formel. Der Haken markiert die richtige.' })),
        ort, meldung,
        el('div', { class: 'zeile fm-chips' }, el('button', { type: 'button', onclick: () => dazu('') }, L.symbol('plus'), 'Antwort'),
          el('span', { class: 'leise klein', text: 'Typische Fehler:' }),
          SCHNELL.map(([t, f]) => el('button', { type: 'button', class: 'chip', title: 'Falsche Antwort ' + f(ergebnisName()), onclick: () => dazu(f(ergebnisName())) }, t))),
        el('label', { class: 'zeile' }, mischen, 'Antworten mischen')),
      rechenDaten: () => antworten.map(x => ({ formel: x.formel, einheit: einheitVon(x) })),
      zeigen(res) { letzte = res; fuellen(); },
      wert: () => ({ einzeln, mischen: mischen.checked, nummerierung: a.nummerierung || 'abc',
        antworten: antworten.filter(x => x.formel.trim()).map(x => ({ formel: x.formel.trim(), anteil: x.anteil, einheit: einheitVon(x), feedback: x.feedback || '' })) }),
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
    const saetze = el('input', { type: 'number', min: 1, max: 100, value: v.wertesaetze || 20, class: 'fr-zahl' });
    const winkel = el('select', {}, el('option', { value: 'grad', text: 'Grad (DEG)' }), el('option', { value: 'bogen', text: 'Bogenmaß (RAD)' }));
    winkel.value = v.winkel || 'grad';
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
          L.feld('Rundung berechneter Ergebnisse', el('span', { class: 'zeile' }, stellen, stellenArt), 'Für berechnete Fragen und den Papiertest.'),
          L.feld('Wertesätze je berechneter Aufgabe', saetze, 'Moodle zieht für jede Person einen davon.'), L.feld('Winkel bei sin, cos, tan', winkel),
          L.feld('Abzug bei falscher Einheit (%)', eAbzug), L.feld('Abzug je weiterem Versuch (%)', abzug, 'Moodle „Abzug für jeden falschen Versuch“.')),
        el('div', { class: 'fr-label', text: 'Vorsatzzeichen im Auswahlmenü je Grundeinheit' }), vsOrt),
      speichern: () => L.api('POST', '/api/fragen/vorgaben', { toleranz: tol.value, toleranzart: tolArt.value, stellen: stellen.value,
        stellenart: stellenArt.value, wertesaetze: saetze.value, winkel: winkel.value, einheit_abzug: zahl(eAbzug.value, 'den Abzug') / 100, abzug: zahl(abzug.value, 'den Abzug') / 100, vorsaetze: vs }) });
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

  return { zeigen, editor, verkleinern, oeffnen };
})();
