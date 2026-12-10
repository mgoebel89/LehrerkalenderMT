// Abwesenheiten aus WebUntis (0.31.0): Uebersicht je Klasse, eine Zeile je Schueler, eine Spalte je Berufsschultag.
// Nur Anzeige: gefuehrt wird die Anwesenheit in WebUntis. Ein neuer Bericht (CSV) ersetzt den gewaehlten Zeitraum.
const Abwesenheiten = (() => {
  const el = L.el;
  const zustand = { von: '', bis: '', klasse: null };
  let eigen = false;     // im eigenstaendigen Programm (ohne Lehrerkalender): keine Fotos, keine Verlaeufe, keine Stundenplaene
  const MONATE = ['Januar', 'Februar', 'März', 'April', 'Mai', 'Juni', 'Juli', 'August', 'September', 'Oktober', 'November', 'Dezember'];
  const STATUS = { entschuldigt: 'entschuldigt', nicht_entschuldigt: 'nicht entschuldigt', offen: 'offen' };
  let pop = null;       // eingeblendeter Kommentar
  let fest = null;      // Zelle, deren Kommentar per Klick/Tippen festgehalten ist

  const datum = iso => iso.slice(8, 10) + '.' + iso.slice(5, 7) + '.' + iso.slice(0, 4);
  const kurzDatum = iso => iso.slice(8, 10) + '.' + iso.slice(5, 7) + '.';

  // --- Exporte aus WebUntis: Wege mit Bildschirmfoto (Stand WebUntis 2026/27) ---
  // wege: [Nummern im Bildschirmfoto, Text]; bild: web/aw-webuntis-*.png (ohne Namen; rote Nummern = Schritte).
  // Gemeinsam fuer den Lehrerkalender und das eigenstaendige Programm (dort auch in der Fuehrung).
  const EXPORTE = [
    { id: 'schueler', titel: 'Klassenliste', datei: 'CSV-Datei', accept: '.csv,.txt,text/csv,text/plain',
      wozu: 'Legt die Klasse mit allen Schüler*innen an. Nur Name, Vorname und Klasse werden übernommen.',
      bild: 'aw-webuntis-klassenliste.png',
      wege: [[[1, 2], 'Stammdaten → Schüler*innen öffnen.'],
        [[3], 'Oben bei „Klasse“ die Klasse wählen.'],
        [[4], 'Bei „Schuljahr“ „Aktuelles Schuljahr“ einstellen.'],
        [[5], 'Unten „Berichte“ → CSV wählen und die Datei speichern.']],
      tipp: 'Mehrere Klassen in einer Datei gehen auch: Beim Einlesen wählst du die Klassen aus.' },
    { id: 'unterricht', titel: 'Unterrichtstage', datei: 'PDF (Lesson_….pdf)', accept: '.pdf,.csv,.txt,application/pdf,text/csv,text/plain',
      wozu: 'Daraus entstehen die Spalten der Liste: jeder Tag, an dem die Klasse Unterricht hat, mit Beginn und Ende.',
      bild: 'aw-webuntis-unterricht.png',
      wege: [[[1, 2], 'Unterricht → Klasse öffnen.'],
        [[3], 'Oben bei „Klassen“ die Klasse wählen.'],
        [[4], 'Bei „Zeitraum“ „Aktuelles Schuljahr“ einstellen.'],
        [[5], 'Unten „Bericht“ anklicken, PDF wählen und die Datei speichern.']],
      tipp: 'Nur nötig, wenn sich der Stundenplan ändert – z. B. einmal pro Halbjahr.' },
    { id: 'abwesenheiten', titel: 'Abwesenheiten', datei: 'CSV (AbsenceList_….csv)', accept: '.csv,.txt,text/csv,text/plain',
      wozu: 'Die Fehlzeiten mit Grund und Status (entschuldigt, nicht entschuldigt, offen).',
      bild: 'aw-webuntis-abwesenheiten.png',
      wege: [[[1, 2], 'Klassenbuch → Abwesenheiten öffnen.'],
        [[3], 'Oben bei „Klasse“ die Klasse wählen.'],
        [[4], 'Bei „Zeitraum“ „Aktuelles Schuljahr“ einstellen.'],
        [[5], 'Bei „Status“ „- Alle -“ lassen.'],
        [[6], 'Unten „Berichte“ → CSV wählen und die Datei speichern.']],
      tipp: 'Für einen neuen Stand einfach wieder exportieren und einlesen: Der Zeitraum wird ersetzt.' },
  ];
  const nummer = n => el('span', { class: 'aw-marke', 'aria-hidden': 'true', text: String(n) });
  const wegeListe = s => el('ol', { class: 'aw-wege' }, s.wege.map(([nr, text]) => el('li', {}, el('span', { class: 'aw-marken' }, nr.map(nummer)), el('span', { text }))));
  const schuljahrHinweis = () => el('p', { class: 'aw-wichtig-klein' }, L.symbol('warnung'), 'Immer „Aktuelles Schuljahr“ einstellen.');

  function bildGross(s) {
    L.dialog({ titel: s.titel + ' in WebUntis', knopf: null, abbrechen: 'Schließen', breit: true,
      inhalt: el('img', { class: 'aw-bild-gross', src: '/static/' + s.bild, alt: 'Bildschirmfoto aus WebUntis: ' + s.titel + ' exportieren' }) });
  }

  // Bildschirmfoto als Knopf (Klick vergroessert)
  const bildKnopf = s => el('button', { type: 'button', class: 'aw-bild', title: 'Bild vergrößern', onclick: () => bildGross(s) },
    el('img', { src: '/static/' + s.bild, alt: 'Bildschirmfoto aus WebUntis: ' + s.titel + ' exportieren', loading: 'lazy' }),
    el('span', { class: 'aw-lupe' }, L.symbol('auge'), 'vergrößern'));

  // Vor dem Hochladen: Weg in WebUntis mit Bild, dann "Datei wählen …" oder die Datei in den Dialog ziehen.
  // Liefert die gewaehlte Datei oder null (abgebrochen).
  async function exportDialog(id) {
    const s = EXPORTE.find(x => x.id === id);
    let datei = null;
    const nehmen = (f, quelle) => {
      if (!f) return;
      datei = f;
      quelle.closest('dialog').dispatchEvent(new Event('cancel'));
    };
    const wahl = el('input', { type: 'file', accept: s.accept, hidden: true, onchange: () => nehmen(wahl.files[0], wahl) });
    const mitDatei = ev => ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes('Files');
    const zone = el('div', { class: 'aw-export' },
      el('div', { class: 'aw-anleitung-text' },
        el('p', { class: 'klein', text: s.wozu }),
        el('p', { class: 'leise klein' }, 'In WebUntis exportieren (', el('b', { text: s.datei }), '):'),
        wegeListe(s), schuljahrHinweis(),
        el('p', { class: 'leise klein', text: s.tipp }),
        el('div', { class: 'zeile' }, wahl,
          el('button', { type: 'button', class: 'haupt', onclick: () => wahl.click() }, L.symbol('hoch'), 'Datei wählen …'),
          el('span', { class: 'leise klein', text: 'oder die Datei hierher ziehen' }))),
      bildKnopf(s));
    const offen = L.dialog({ titel: s.titel + ' aus WebUntis einlesen', inhalt: zone, knopf: null, breit: true, fokus: false });
    const d = zone.closest('dialog');   // der ganze Dialog nimmt gezogene Dateien an
    d.addEventListener('dragover', ev => { if (mitDatei(ev)) { ev.preventDefault(); zone.classList.add('ziel'); } });
    d.addEventListener('dragleave', ev => { if (!d.contains(ev.relatedTarget)) zone.classList.remove('ziel'); });
    d.addEventListener('drop', ev => {
      if (!mitDatei(ev)) return;
      ev.preventDefault();
      ev.stopPropagation();
      zone.classList.remove('ziel');
      nehmen(ev.dataTransfer.files[0], zone);
    });
    await offen;
    return datei;
  }

  // --- Kommentar-Einblendung (Maus: darueberfahren; Tablet: antippen; Tastatur: Fokus) ---

  function schliessen() {
    if (pop) pop.remove();
    pop = null;
    fest = null;
  }

  // Kuerzel wie in der Tabelle: Minuten (Verspaetung, offene Teilzeit) klein darunter
  const muster = (klasse, kuerzel, minuten) => el('span', { class: 'aw-muster ' + klasse + (minuten !== null && minuten !== undefined && minuten !== '' ? ' zwei' : '') },
    minuten !== null && minuten !== undefined && minuten !== '' ? [el('span', { class: 'aw-k', text: kuerzel }), el('span', { class: 'aw-min', text: String(minuten) })] : kuerzel);

  function einblenden(td, info) {
    if (pop) pop.remove();
    const zeilen = info.eintraege.map(e => {
      const zeit = e.von_datum === e.bis_datum
        ? (e.von_zeit || e.bis_zeit ? e.von_zeit + '–' + e.bis_zeit : 'ganzer Tag')
        : kurzDatum(e.von_datum) + ' ' + e.von_zeit + ' bis ' + kurzDatum(e.bis_datum) + ' ' + e.bis_zeit;
      return el('div', { class: 'aw-pop-eintrag' },
        el('div', { class: 'zeile', style: 'gap:6px' }, muster(e.farbe, e.kuerzel, e.minuten),
          el('b', { text: e.verspaetung ? 'Verspätung' + (e.minuten !== null ? ' ' + e.minuten + ' Min.' : '')
            : 'Grund ' + (e.grund || '–') + (e.minuten !== null ? ' · ' + e.minuten + ' Min.' : '') }),
          el('span', { class: 'leise', text: STATUS[e.status] })),
        el('div', { class: 'leise klein', text: zeit + (e.teil ? ' · nur ein Teil des Tages' : '') }),
        e.text ? el('div', {}, el('span', { class: 'etikett', text: 'Text/Grund ' }), e.text) : null,
        e.entschuldigungstext ? el('div', {}, el('span', { class: 'etikett', text: 'Entschuldigung ' }), e.entschuldigungstext) : null,
        e.unterbrechungen ? el('div', { class: 'klein' }, el('span', { class: 'etikett', text: 'Unterbrechungen ' }), e.unterbrechungen) : null);
    });
    pop = el('div', { class: 'aw-pop', role: 'tooltip' }, el('div', { class: 'aw-pop-kopf' }, el('b', { text: info.name }), el('span', { class: 'leise', text: L.tag(info.datum, true) })), zeilen);
    document.body.appendChild(pop);
    const r = td.getBoundingClientRect();
    const b = pop.offsetWidth, h = pop.offsetHeight;
    let x = r.left + r.width / 2 - b / 2, y = r.bottom + 6;
    x = Math.max(8, Math.min(x, document.documentElement.clientWidth - b - 8));
    if (y + h > window.innerHeight - 8) y = Math.max(8, r.top - h - 6);
    pop.style.left = (x + window.scrollX) + 'px';
    pop.style.top = (y + window.scrollY) + 'px';
  }

  document.addEventListener('click', e => { if (pop && !e.target.closest('.aw-pop') && !e.target.closest('td.aw-z.mehr')) schliessen(); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && pop) schliessen(); });
  window.addEventListener('hashchange', schliessen);

  function ereignisse(tabelle, infos) {
    const zelle = e => e.target.closest && e.target.closest('td.aw-z.mehr');
    tabelle.addEventListener('pointerover', e => {
      const td = zelle(e);
      if (td && e.pointerType === 'mouse' && !fest) einblenden(td, infos[td.dataset.i]);
    });
    tabelle.addEventListener('pointerout', e => {
      const td = zelle(e);
      if (td && e.pointerType === 'mouse' && !fest && !td.contains(e.relatedTarget)) schliessen();
    });
    tabelle.addEventListener('click', e => {
      const td = zelle(e);
      if (!td) return;
      if (fest === td) return schliessen();
      einblenden(td, infos[td.dataset.i]);
      fest = td;
    });
    tabelle.addEventListener('focusin', e => { const td = zelle(e); if (td) einblenden(td, infos[td.dataset.i]); });
    tabelle.addEventListener('focusout', e => { if (zelle(e) && !fest) schliessen(); });
    tabelle.closest('.aw-rahmen').addEventListener('scroll', () => { if (pop) schliessen(); }, { passive: true });
  }

  // --- Tabelle ---

  function tabelle(A) {
    const infos = [];
    const tage = A.tage;
    const monatsanfang = tage.map((t, i) => i === 0 || t.datum.slice(0, 7) !== tage[i - 1].datum.slice(0, 7));
    const monate = [];
    tage.forEach((t, i) => { if (monatsanfang[i]) monate.push({ name: MONATE[Number(t.datum.slice(5, 7)) - 1] + ' ' + t.datum.slice(0, 4), n: 0 }); monate[monate.length - 1].n += 1; });
    const summen = [['fehltage', 'Fehl­tage', 'Tage mit Fehlzeit (ohne Verspätungen)'], ['unentschuldigt', 'unent­sch.', 'davon nicht entschuldigt'],
      ['offen', 'offen', 'davon noch offen'], ['verspaetungen', 'V', 'Verspätungen (Minuten im Kommentar der Zelle)']];
    const kopf1 = el('tr', {}, el('th', { class: 'aw-name', rowspan: 2, scope: 'col', text: 'Schüler' }),
      monate.map((m, i) => el('th', { class: 'aw-monat' + (i ? ' neu-monat' : ''), colspan: m.n }, el('span', { text: m.n > 2 ? m.name : m.name.slice(0, 3) }))),
      summen.map(([, t, titel], i) => el('th', { class: 'aw-summe' + (i ? '' : ' erste'), rowspan: 2, scope: 'col', title: titel, text: t })));
    const kopf2 = el('tr', {}, tage.map((t, i) => el('th', {
      class: 'aw-tag' + (monatsanfang[i] && i ? ' neu-monat' : '') + (t.datum === A.heute ? ' heute' : '') + (t.abgedeckt ? '' : ' unbekannt') + (t.extra ? ' extra' : ''),
      scope: 'col', title: L.tag(t.datum, true) + (t.beginn ? ' · ' + t.beginn + '–' + t.ende : '') + (t.abgedeckt ? '' : ' · von keinem eingelesenen Bericht abgedeckt')
        + (t.extra ? ' · kein regulärer Schultag, aber eine Abwesenheit eingetragen' : ''),
    }, el('span', { class: 'aw-wt', text: L.tag(t.datum).slice(0, 2) }), el('span', { text: t.datum.slice(8, 10) }))));
    const zeilen = A.schueler.map(s => {
      const name = s.id && !eigen && typeof Fotos !== 'undefined' ? el('a', { href: '#klassen-schueler-' + s.id }, Fotos.mitName(s, 22, false))
        : s.id ? el('span', { text: s.name }) : el('span', { class: 'aw-fremd', title: 'Steht im WebUntis-Bericht, aber nicht in der Schülerliste dieser Klasse', text: s.name });
      return el('tr', { class: s.aktiv ? null : 'inaktiv' }, el('th', { class: 'aw-name', scope: 'row' }, name),
        tage.map((t, i) => {
          const z = s.zellen[t.datum];
          const klasse = 'aw-z' + (monatsanfang[i] && i ? ' neu-monat' : '');
          if (z) {
            infos.push(Object.assign({ name: s.name, datum: t.datum }, z));
            return el('td', { class: klasse + ' mehr ' + z.farbe + (z.kommentar ? ' kommentar' : ''), tabindex: 0, 'data-i': infos.length - 1,
              'aria-label': s.name + ', ' + L.tag(t.datum) + ': ' + z.kuerzel + (z.minuten ? ' ' + z.minuten + ' Minuten' : '') + (z.kommentar ? ' (mit Kommentar)' : '') },
              z.minuten ? [el('span', { class: 'aw-k', text: z.kuerzel }), el('span', { class: 'aw-min', text: z.minuten })] : z.kuerzel);
          }
          if (t.abgedeckt && t.datum <= A.heute) return el('td', { class: klasse + ' da', title: 'anwesend' }, '·');
          return el('td', { class: klasse + (t.abgedeckt ? '' : ' unbekannt') });
        }),
        summen.map(([k], i) => {
          const n = s.summe[k];
          return el('td', { class: 'aw-summe' + (i ? '' : ' erste') + (n ? (k === 'unentschuldigt' ? ' rot' : '') : ' leise'),
            title: k === 'verspaetungen' && n ? s.summe.minuten + ' Minuten insgesamt' : null, text: n ? String(n) : '–' });
        }));
    });
    const t = el('table', { class: 'aw-tabelle' }, el('thead', {}, kopf1, kopf2), el('tbody', {}, zeilen));
    const rahmen = el('div', { class: 'aw-rahmen' }, t);
    ereignisse(t, infos);
    return rahmen;
  }

  function legende() {
    const leg = (klasse, text, erklaerung, minuten) => el('span', { class: 'aw-leg' }, muster(klasse, text, minuten), erklaerung);
    return el('div', { class: 'aw-legende' },
      leg('da', '·', 'den ganzen Tag da'), leg('offen', '|', 'Abwesenheit offen'), leg('offen', '|', 'offen, nur ein Teil des Tages (Minuten)', 45),
      leg('gelb', 'V', 'Verspätung in Minuten, entschuldigt', 12), leg('rot', 'V', 'Verspätung nicht entschuldigt', 12), leg('offen', 'V', 'Verspätung offen', 12),
      leg('gruen', 'K', 'entschuldigt (Kürzel aus WebUntis, längere Wörter auf 2 Buchstaben gekürzt)'), leg('rot', 'K', 'nicht entschuldigt'), leg('gruen', 'K', 'nur ein Teil des Tages (Fehlzeit in Minuten)', 45),
      leg('kommentar', '', 'mit Kommentar: darüberfahren oder antippen'), leg('unbekannt', '', 'kein Bericht für diesen Tag'));
  }

  // --- Bericht einlesen (zweistufig: pruefen, dann bestaetigen) ---

  async function hochladen(f, kid, fertig) {
    const roh = await f.arrayBuffer();
    let text;
    try { text = new TextDecoder('utf-8', { fatal: true }).decode(roh); } catch (e) { text = new TextDecoder('windows-1252').decode(roh); }
    const P = await L.api('POST', '/api/abwesenheiten/pruefen', { klasse_id: kid, text, dateiname: f.name });
    const von = el('input', { type: 'date', value: P.von, required: true });
    const bis = el('input', { type: 'date', value: P.bis, required: true });
    const anzahl = el('b', { text: String(P.eintraege) });
    let wahl = null;
    if (P.klassen.length && !P.passend) {
      wahl = el('select', { onchange: () => { anzahl.textContent = String(P.je_klasse[wahl.value] || 0); } },
        P.vorschlag ? null : el('option', { value: '', text: '– bitte wählen –' }),
        P.klassen.map(k => el('option', { value: k, text: k + ' (' + P.je_klasse[k] + ' Einträge)', selected: k === P.vorschlag ? true : null })));
    }
    const r = await L.dialog({
      titel: 'WebUntis-Bericht einlesen', knopf: 'Einlesen',
      inhalt: el('div', { class: 'stapel', style: 'gap:10px' },
        el('p', { class: 'leise klein', text: f.name + ' · ' + P.zeilen + ' Zeilen' + (P.klassen.length > 1 ? ' aus ' + P.klassen.length + ' Klassen' : '') }),
        wahl ? el('div', { class: 'banner warnung klein' }, (eigen ? 'Im Programm heißt die Klasse ' : 'Im Kalender heißt die Klasse '), el('b', { text: P.klasse }), ', in der Datei steht sie nicht genau so. Bitte prüfen, ob die richtige Klasse gewählt ist.') : null,
        wahl ? L.feld('Welche Klasse der Datei ist ' + P.klasse + '?', wahl) : el('p', {}, 'Klasse ', el('b', { text: P.klasse })),
        el('div', { class: 'zeile', style: 'flex-wrap:nowrap' }, L.feld('Zeitraum des Berichts von', von), L.feld('bis', bis)),
        el('p', { class: 'klein' }, anzahl, ' Einträge der Klasse. Was für diesen Zeitraum schon eingelesen ist, wird durch die Datei ersetzt. ',
          el('span', { class: 'leise', text: 'Der Zeitraum sollte dem des Berichts in WebUntis entsprechen; vorgeschlagen sind der erste Eintrag und das Exportdatum.' }))),
      speichern: () => {
        if (wahl && !wahl.value) throw new Error('Bitte die Klasse wählen.');
        if (!von.value || !bis.value) throw new Error('Bitte den Zeitraum angeben.');
        return L.api('POST', '/api/abwesenheiten/einlesen', { klasse_id: kid, text, dateiname: f.name, klasse_in_datei: wahl ? wahl.value : (P.passend || null), von: von.value, bis: bis.value });
      },
    });
    if (!r) return;
    L.meldung(r.eintraege + ' Einträge eingelesen' + (r.ersetzt ? ', ' + r.ersetzt + ' bisherige ersetzt' : '')
      + (r.ausserhalb ? ', ' + r.ausserhalb + ' außerhalb des Zeitraums übersprungen' : '')
      + (r.ohne_schueler.length ? '. Nicht in der Schülerliste: ' + r.ohne_schueler.join('; ') : '') + '.');
    fertig();
  }

  // Schultage aus dem WebUntis-Bericht "Unterricht der Klasse" (PDF oder CSV): gehen den Stundenplaenen vor
  async function unterrichtEinlesen(f, A, fertig) {
    const roh = await new Promise((ok, fehler) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = () => fehler(new Error('Datei nicht lesbar.')); r.readAsDataURL(f); });
    const P = await L.api('POST', '/api/abwesenheiten/schultage/pruefen', { klasse_id: A.klasse.id, datei: roh });
    const wochen = Object.entries(P.wochentage).map(([w, n]) => n + '× ' + w).join(', ');
    const r = await L.dialog({
      titel: P.passend ? 'Unterrichtstage übernehmen?' : 'Richtige Klasse?', knopf: P.passend ? 'Übernehmen' : 'Ja, übernehmen',
      inhalt: el('div', { class: 'stapel', style: 'gap:10px' },
        el('p', { class: 'leise klein', text: f.name }),
        P.passend ? null : el('div', { class: 'banner warnung klein' }, 'Der Bericht gehört zur Klasse ', el('b', { text: P.klasse_datei }),
          eigen ? ', im Programm heißt sie ' : ', im Kalender heißt sie ', el('b', { text: P.klasse }), '. Bist du sicher, dass das die richtige Klasse ist?'),
        el('p', {}, el('b', { text: P.tage + ' Schultage' }), ' (' + P.stunden + ' Stunden, ' + wochen + ') vom ' + datum(P.von) + ' bis ' + datum(P.bis) + '.'),
        el('p', { class: 'klein', text: 'In diesem Zeitraum zählen für die Abwesenheiten von ' + P.klasse + ' nur noch diese Tage, mit Beginn und Ende aus WebUntis. '
          + (P.vorher ? 'Die bisher eingelesenen Unterrichtstage werden ersetzt.' : eigen ? '' : 'Bisher kamen die Tage aus den Stundenplänen der Lehrkräfte.') })),
      speichern: () => L.api('POST', '/api/abwesenheiten/schultage/einlesen', { klasse_id: A.klasse.id, datei: roh, dateiname: f.name, bestaetigt: !P.passend }),
    });
    if (!r) return;
    L.meldung(r.tage + ' Schultage aus WebUntis übernommen.');
    fertig();
  }

  async function schultageEntfernen(A, fertig) {
    const ok = await L.dialog({
      titel: 'Unterrichtstage entfernen?', knopf: 'Entfernen', gefaehrlich: true,
      inhalt: el('p', { text: 'Die aus WebUntis eingelesenen Unterrichtstage von ' + A.klasse.name + ' werden entfernt.' + (eigen ? '' : ' Danach gelten wieder die Stundenpläne der Lehrkräfte.') }),
      speichern: () => L.api('POST', '/api/abwesenheiten/schultage/loeschen', { klasse_id: A.klasse.id }),
    });
    if (ok) fertig();
  }

  async function entfernen(A, fertig) {
    const ok = await L.dialog({
      titel: 'Abwesenheiten entfernen?', knopf: 'Entfernen', gefaehrlich: true,
      inhalt: el('p', { text: 'Alle eingelesenen Abwesenheiten der Klasse ' + A.klasse.name + ' werden gelöscht. In WebUntis bleibt alles erhalten; du kannst den Bericht jederzeit neu einlesen.' }),
      speichern: () => L.api('POST', '/api/abwesenheiten/loeschen', { klasse_id: A.klasse.id }),
    });
    if (ok) { L.meldung(ok.geloescht + ' Einträge entfernt.'); fertig(); }
  }

  // --- Ansicht ---

  // opt (eigenstaendiges Programm): { eigen: true, leer: () => Element ohne Klassen, oben: (A, neu) => Elemente ueber der
  // Ansicht (Fuehrung), extra: (A, neu) => weitere Knoepfe, hinweise: false (keine Hinweise zum Einlesen, die stehen in der Fuehrung),
  // einlesen: (datei, art) => Datei nach dem Export-Dialog selbst verarbeiten }
  async function zeigen(ort, opt = {}) {
    schliessen();
    eigen = !!opt.eigen;
    const K = (await L.api('GET', '/api/schueler/klassen')).klassen;
    if (!K.length) return L.setzen(ort, opt.leer ? opt.leer() : el('div', { class: 'leer', text: 'Du hast noch keine Klassen.' }));
    const z = typeof Beobachtungen !== 'undefined' ? Beobachtungen.zustand : zustand;
    if (!z.klasse || !K.some(k => k.id === z.klasse)) z.klasse = (K.find(k => k.meine) || K[0]).id;
    const q = 'klasse=' + z.klasse + (zustand.von ? '&von=' + zustand.von : '') + (zustand.bis ? '&bis=' + zustand.bis : '');
    let A;
    try { A = await L.api('GET', '/api/abwesenheiten?' + q); } catch (e) {
      zustand.von = zustand.bis = '';
      throw e;
    }
    const neu = () => zeigen(ort, opt);
    const auswahl = el('select', { 'aria-label': 'Klasse', style: 'width:auto', onchange: () => { z.klasse = Number(auswahl.value); neu(); } },
      K.map(k => el('option', { value: k.id, text: k.name, selected: k.id === z.klasse ? true : null })));
    const von = el('input', { type: 'date', value: A.von, 'aria-label': 'von', style: 'width:auto' });
    const bis = el('input', { type: 'date', value: A.bis, 'aria-label': 'bis', style: 'width:auto' });
    von.addEventListener('change', () => { zustand.von = von.value; neu(); });
    bis.addEventListener('change', () => { zustand.bis = bis.value; neu(); });
    // Hochladen: erst der Weg in WebUntis mit Bild, dann die Datei. Das Programm (opt.einlesen) erkennt die Art selbst.
    const einlesen = async art => {
      const f = await exportDialog(art);
      if (!f) return;
      try {
        if (opt.einlesen) await opt.einlesen(f, art);
        else if (art === 'unterricht') await unterrichtEinlesen(f, A, neu);
        else await hochladen(f, A.klasse.id, neu);
      } catch (e) { L.meldung(e.message, true); }
    };
    const st = A.schultage;
    const quelle = st
      ? el('span', {}, 'Schultage aus WebUntis („Unterricht der Klasse ' + (st.klasse_datei || A.klasse.name) + '“, ' + st.tage + ' Tage vom ' + kurzDatum(st.von) + ' bis ' + datum(st.bis)
        + ', eingelesen am ' + datum(st.zeit.slice(0, 10)) + (st.wer && !eigen ? ' von ' + st.wer : '') + ') · ',
        el('a', { href: '#', onclick: ev => { ev.preventDefault(); schultageEntfernen(A, neu); } }, 'entfernen'))
      : opt.hinweise === false ? null : el('span', { text: eigen ? 'Noch keine Unterrichtstage: In WebUntis unter Unterricht → Klasse die Klasse und „Aktuelles Schuljahr“ wählen, „Bericht“ als PDF speichern und mit „Unterrichtstage einlesen“ übernehmen – erst dann gibt es Spalten für die Schultage.'
        : 'Schultage aus den Stundenplänen der Lehrkräfte. Genauer: in WebUntis unter Unterricht → Klasse die Klasse und „Aktuelles Schuljahr“ wählen, „Bericht“ als PDF speichern und mit „Unterrichtstage einlesen“ übernehmen.' });
    const letzter = A.importe[0];
    const stand = letzter
      ? 'Stand: Bericht vom ' + datum(letzter.zeit.slice(0, 10)) + ' (' + kurzDatum(letzter.von) + '–' + datum(letzter.bis) + ')' + (letzter.wer && !eigen ? ', eingelesen von ' + letzter.wer : '')
      : null;
    const fehl = A.schueler.reduce((n, s) => n + s.summe.fehltage, 0);
    L.setzen(ort,
      opt.oben ? opt.oben(A, neu, K) : null,
      el('div', { class: 'zeile' }, auswahl, el('span', { class: 'zeile', style: 'flex-wrap:nowrap;gap:6px' }, von, el('span', { class: 'leise', text: '–' }), bis),
        (zustand.von || zustand.bis) ? el('button', { type: 'button', class: 'leicht klein', onclick: () => { zustand.von = zustand.bis = ''; neu(); } }, 'Schuljahr bis heute') : null,
        el('span', { class: 'rechts zeile' }, opt.extra ? opt.extra(A, neu) : null,
          el('button', { type: 'button', title: 'WebUntis: Unterricht → Klasse → Bericht (PDF, aktuelles Schuljahr): daraus werden die Schultage übernommen',
            onclick: () => einlesen('unterricht') }, L.symbol('kalender'), 'Unterrichtstage einlesen'),
          el('button', { type: 'button', disabled: A.tage.length ? null : true, title: 'Die Tabelle mit allen Kommentaren als PDF (A4 quer)',
            onclick: () => L.ansehen('/api/abwesenheiten/bericht.pdf?klasse=' + A.klasse.id + '&von=' + A.von + '&bis=' + A.bis).catch(e => L.meldung(e.message, true)) },
            L.symbol('formular'), 'PDF'),
          el('button', { type: 'button', class: 'haupt', title: 'WebUntis: Klassenbuch → Abwesenheiten → Berichte → CSV (aktuelles Schuljahr)', onclick: () => einlesen('abwesenheiten') }, L.symbol('hoch'), 'Abwesenheiten einlesen'))),
      el('p', { class: 'leise klein' }, stand ? stand + ' · ' : '', 'Nur zur Übersicht: Die Anwesenheit wird ausschließlich in WebUntis geführt. Ein neuer Bericht ersetzt den gewählten Zeitraum.'),
      quelle ? el('p', { class: 'leise klein', style: 'margin-top:-6px' }, quelle) : null,
      !A.importe.length && opt.hinweise !== false ? el('div', { class: 'banner klein' }, 'Für ', el('b', { text: A.klasse.name }), ' ist noch kein Bericht eingelesen. In WebUntis unter Klassenbuch → Abwesenheiten die Klasse und den Zeitraum „Aktuelles Schuljahr“ wählen, Status „- Alle -“, dann „Berichte“ → CSV (Datei AbsenceList_….csv) und hier mit „Abwesenheiten einlesen“ hochladen.') : null,
      !A.tage.length ? el('div', { class: 'leer', text: st ? 'In diesem Zeitraum hat die Klasse laut WebUntis keinen Unterricht.'
        : eigen ? 'Noch keine Schultage – bitte zuerst die Unterrichtstage aus WebUntis einlesen.' : 'In diesem Zeitraum hat die Klasse laut den Stundenplänen keinen Unterricht.' })
        : A.schueler.length ? tabelle(A) : el('div', { class: 'leer', text: 'Die Schülerliste der Klasse ist leer.' }),
      A.tage.length ? legende() : null,
      A.importe.length ? el('div', { class: 'zeile leise klein' }, A.tage.length + ' Schultage · ' + fehl + ' Fehltage in der Klasse',
        el('span', { class: 'rechts' }, el('button', { type: 'button', class: 'leicht klein', onclick: () => entfernen(A, neu) }, 'Eingelesene Daten entfernen …'))) : null);
    const rahmen = ort.querySelector('.aw-rahmen');
    if (rahmen) rahmen.scrollLeft = rahmen.scrollWidth;   // die juengsten Tage zuerst sichtbar
  }

  return { zeigen, hochladen, unterrichtEinlesen, zustand, EXPORTE, exportDialog, wegeListe, schuljahrHinweis, bildKnopf };
})();
