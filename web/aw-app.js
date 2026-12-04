// Abwesenheiten (WebUntis) als eigenes Programm: Rahmen um die Abwesenheitsliste (abwesenheiten.js) mit einer
// Fuehrung durch die drei Exporte aus WebUntis. Die Fuehrung ist zu Beginn an und laesst sich ausblenden (Knopf
// "Anleitung" oben rechts bzw. "Anleitung ausblenden"); die Einstellung bleibt gespeichert.
// Dateien lassen sich auch einfach ins Fenster ziehen: die Art (Schuelerliste, Unterricht der Klasse, Abwesenheiten)
// wird am Namen bzw. Inhalt erkannt.
'use strict';

const AW = (() => {
  const el = L.el;
  L.NAME = 'Abwesenheiten';
  const ort = document.getElementById('inhalt');
  let fuehrung = true;
  let aktuell = null;        // {A, K}: was gerade angezeigt wird
  let offen = null;          // in der fertigen Fuehrung aufgeklappter Schritt

  // Wege in WebUntis (Stand WebUntis 2026/27). wege: [Nummern im Bildschirmfoto, Text]; bild: web/aw-webuntis-*.png
  // (Bildschirmfotos ohne Namen, die roten Nummern entsprechen den Schritten).
  const SCHRITTE = [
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
  const WICHTIG = 'Wichtig: Bei allen drei Exporten in WebUntis als Zeitraum bzw. Schuljahr „Aktuelles Schuljahr“ einstellen.';

  const datum = iso => iso ? iso.slice(8, 10) + '.' + iso.slice(5, 7) + '.' + iso.slice(0, 4) : '';

  // --- Dateien ---

  async function textLesen(f) {
    const roh = await f.arrayBuffer();
    try { return new TextDecoder('utf-8', { fatal: true }).decode(roh); } catch (e) { return new TextDecoder('windows-1252').decode(roh); }
  }

  // 'schueler' | 'unterricht' | 'abwesenheiten' | null
  function erkennen(name, text) {
    const n = (name || '').toLowerCase();
    if (n.endsWith('.pdf') || n.startsWith('lesson')) return 'unterricht';
    if (n.startsWith('absencelist')) return 'abwesenheiten';
    if (text === null) return null;
    const kopf = (text.replace(/^﻿/, '').split(/\r?\n/, 1)[0] || '').toLowerCase();
    const spalten = kopf.split(/[;,\t]/).map(s => s.replace(/[^a-z0-9äöüß]/g, ''));
    const hat = (...xs) => xs.some(x => spalten.includes(x));
    if (hat('beginndatum', 'startdate', 'abwesenheitsgrund', 'absencereason', 'datumvon')) return 'abwesenheiten';
    if (hat('nachname', 'longname', 'familienname', 'vorname', 'forename', 'klassename', 'lastname')) return 'schueler';
    if (/\d{1,2}\.\d{1,2}\.\d{4}[ \t;,]+\d{1,2}:\d{2}/.test(text.slice(0, 20000)) || /unterricht der klasse/i.test(text.slice(0, 2000))) return 'unterricht';
    return null;
  }

  // Datei einlesen; erwartet: Art aus dem Schritt, in dem gewaehlt wurde (bei gezogenen Dateien null)
  async function verarbeiten(f, erwartet) {
    try {
      const pdf = f.name.toLowerCase().endsWith('.pdf');
      const text = pdf ? null : await textLesen(f);
      let art = erkennen(f.name, text);
      if (!art) {
        if (!erwartet) throw new Error('„' + f.name + '“ ist keine der drei WebUntis-Dateien (Klassenliste, Unterrichtstage, Abwesenheiten).');
        art = erwartet;
      } else if (erwartet && art !== erwartet) {
        L.meldung('„' + f.name + '“ ist die Datei für „' + SCHRITTE.find(s => s.id === art).titel + '“ – sie wird dort eingelesen.');
      }
      if (art === 'schueler') return await schuelerEinlesen(f, text);
      await ladeVorgang;   // nach dem vorigen Einlesen wird noch neu geladen
      if (!aktuell || !aktuell.A) throw new Error('Bitte zuerst die Klassenliste einlesen: Sie legt die Klasse an.');
      if (art === 'unterricht') return await Abwesenheiten.unterrichtEinlesen(f, aktuell.A, laden);
      return await Abwesenheiten.hochladen(f, aktuell.A.klasse.id, laden);
    } catch (e) {
      L.meldung(e.message, true);
    }
  }

  function waehlen(accept, erwartet) {
    const i = el('input', { type: 'file', accept, hidden: true, onchange: () => {
      const f = i.files[0];
      i.remove();
      if (f) verarbeiten(f, erwartet);
    } });
    document.body.appendChild(i);
    i.click();
  }

  async function schuelerEinlesen(f, text) {
    const P = await L.api('POST', '/api/aw/schueler/pruefen', { text });
    let inhalt, werte;
    if (!P.klassen.length) {
      const name = el('input', { type: 'text', maxlength: 30, required: true, placeholder: 'z. B. BSMT 24a' });
      inhalt = el('div', { class: 'stapel', style: 'gap:10px' },
        el('p', { class: 'leise klein', text: f.name }),
        el('p', { text: 'In der Datei steht keine Klasse. Wie heißt die Klasse?' }),
        L.feld('Klasse', name, 'Am besten genau wie in WebUntis.'));
      werte = () => {
        if (!name.value.trim()) throw new Error('Bitte den Namen der Klasse angeben.');
        return { neue_klasse: name.value.trim(), klassen: [] };
      };
    } else {
      const vor = P.klassen.length <= 3;
      const kaesten = P.klassen.map(k => el('input', { type: 'checkbox', value: k.name, checked: vor || k.vorhanden }));
      inhalt = el('div', { class: 'stapel', style: 'gap:10px' },
        el('p', { class: 'leise klein', text: f.name }),
        el('p', { text: P.klassen.length > 1 ? 'Welche Klassen möchtest du übernehmen?' : 'Diese Klasse wird übernommen:' }),
        el('div', { class: 'aw-klassenwahl' }, P.klassen.map((k, i) => el('label', { class: 'zeile' }, kaesten[i],
          el('b', { text: k.name }), el('span', { class: 'leise', text: k.schueler + ' Schüler*innen' + (k.vorhanden ? ' · schon vorhanden, wird aktualisiert' : '') })))),
        el('p', { class: 'leise klein', text: 'Neue Schüler*innen kommen dazu, wer nicht mehr in der Datei steht, wird als ausgetreten markiert. Abwesenheiten bleiben erhalten.' }));
      werte = () => {
        const klassen = kaesten.filter(k => k.checked).map(k => k.value);
        if (!klassen.length) throw new Error('Bitte mindestens eine Klasse auswählen.');
        return { klassen };
      };
    }
    const r = await L.dialog({ titel: 'Klassenliste einlesen', knopf: 'Einlesen', inhalt,
      speichern: () => L.api('POST', '/api/aw/schueler/einlesen', Object.assign({ text }, werte())) });
    if (!r) return;
    const k = r.klassen;
    L.meldung(k.map(x => x.name + ': ' + (x.neu + x.vorhanden) + ' Schüler*innen' + (x.ausgetreten ? ', ' + x.ausgetreten + ' ausgetreten' : '')).join(' · '));
    Abwesenheiten.zustand.klasse = k[0].id;
    await laden();
  }

  // --- Fuehrung ---

  function status(A) {
    return {
      schueler: A && A.schueler.some(s => !s.fremd) ? A.schueler.filter(s => !s.fremd && s.aktiv !== false).length + ' Schüler*innen in ' + A.klasse.name : null,
      unterricht: A && A.schultage ? A.schultage.tage + ' Schultage bis ' + datum(A.schultage.bis) : null,
      abwesenheiten: A && A.importe.length ? 'Stand ' + datum(A.importe[0].zeit.slice(0, 10)) + ' (bis ' + datum(A.importe[0].bis) + ')' : null,
    };
  }

  const nummer = n => el('span', { class: 'aw-marke', 'aria-hidden': 'true', text: String(n) });

  function bildGross(s) {
    L.dialog({ titel: s.titel + ' in WebUntis', knopf: null, abbrechen: 'Schließen', breit: true,
      inhalt: el('img', { class: 'aw-bild-gross', src: '/static/' + s.bild, alt: 'Bildschirmfoto aus WebUntis: ' + s.titel + ' exportieren' }) });
  }

  // Anleitung zu einem Schritt: nummerierte Wege wie im Bildschirmfoto, daneben das Bild (Klick vergroessert)
  function anleitung(s, i, jetzt) {
    return el('div', { class: 'aw-anleitung' },
      el('div', { class: 'aw-anleitung-text' },
        el('h3', { text: 'Schritt ' + (i + 1) + ': ' + s.titel + ' aus WebUntis' }),
        el('ol', { class: 'aw-wege' }, s.wege.map(([nr, text]) => el('li', {}, el('span', { class: 'aw-marken' }, nr.map(nummer)), el('span', { text })))),
        el('p', { class: 'aw-wichtig-klein' }, L.symbol('warnung'), 'Immer „Aktuelles Schuljahr“ einstellen.'),
        el('p', { class: 'leise klein', text: s.tipp }),
        el('div', { class: 'zeile' },
          el('button', { type: 'button', class: jetzt ? 'haupt' : null, onclick: () => waehlen(s.accept, s.id) }, L.symbol('hoch'), jetzt ? 'Datei wählen …' : 'Neu einlesen …'),
          el('span', { class: 'leise klein', text: 'oder die Datei einfach in dieses Fenster ziehen' }))),
      el('button', { type: 'button', class: 'aw-bild', title: 'Bild vergrößern', onclick: () => bildGross(s) },
        el('img', { src: '/static/' + s.bild, alt: 'Bildschirmfoto aus WebUntis: ' + s.titel + ' exportieren', loading: 'lazy' }),
        el('span', { class: 'aw-lupe' }, L.symbol('auge'), 'vergrößern')));
  }

  function fuehrungKarte(A) {
    const st = status(A);
    const dran = SCHRITTE.findIndex(s => !st[s.id]);
    const fertig = dran < 0;
    const zeigen = fertig ? SCHRITTE.findIndex(s => s.id === offen) : dran;   // Schritt mit ausfuehrlicher Anleitung
    const kopf = el('div', { class: 'zeile' },
      el('h2', { class: 'dreieck', text: fertig ? 'Alles eingelesen' : A ? 'In drei Schritten zur Liste von ' + A.klasse.name : 'In drei Schritten zur Abwesenheitsliste' }),
      A ? el('span', { class: 'rechts' }, el('button', { type: 'button', class: 'leicht klein', onclick: () => fuehrungSetzen(false) }, 'Anleitung ausblenden')) : null);
    const schritte = el('ol', { class: 'aw-schritte' }, SCHRITTE.map((s, i) => {
      const ok = !!st[s.id];
      const jetzt = i === dran;
      const auf = i === zeigen;
      return el('li', { class: 'aw-schritt' + (ok ? ' fertig' : '') + (jetzt ? ' dran' : '') + (!ok && !jetzt ? ' spaeter' : '') + (auf ? ' auf' : '') },
        el('div', { class: 'aw-nr', 'aria-hidden': 'true', text: ok ? '✓' : String(i + 1) }),
        el('div', { class: 'aw-schritt-inhalt' },
          el('div', {}, el('b', { text: (i + 1) + '. ' + s.titel }), ' ', el('span', { class: 'leise klein', text: s.datei })),
          ok ? el('div', { class: 'aw-ok klein', text: st[s.id] }) : el('div', { class: 'klein', text: s.wozu }),
          ok ? el('div', { class: 'zeile' },
            el('button', { type: 'button', class: 'klein', onclick: () => waehlen(s.accept, s.id) }, L.symbol('hoch'), 'Neu einlesen'),
            fertig ? el('button', { type: 'button', class: 'leicht klein', 'aria-expanded': auf ? 'true' : 'false',
              onclick: () => { offen = auf ? null : s.id; laden(); } }, auf ? 'Anleitung zu' : 'So geht’s') : null) : null));
    }));
    return el('section', { class: 'karte aw-fuehrung', 'aria-label': 'Anleitung' }, kopf,
      fertig ? el('p', { class: 'leise klein', text: 'Für einen neuen Stand die Abwesenheiten in WebUntis wieder exportieren und hier einlesen – oder die Datei einfach ins Fenster ziehen.' })
        : [el('p', { class: 'leise klein', text: 'Die Daten kommen aus drei Exporten in WebUntis. Sie bleiben nur auf diesem Rechner. Die Anwesenheit wird weiter in WebUntis geführt.' }),
          el('div', { class: 'banner warnung klein aw-wichtig' }, L.symbol('warnung'), el('span', { text: WICHTIG }))],
      schritte,
      zeigen >= 0 ? anleitung(SCHRITTE[zeigen], zeigen, zeigen === dran) : null);
  }

  async function fuehrungSetzen(an) {
    try {
      await L.api('POST', '/api/aw/fuehrung', { an });
    } catch (e) { L.meldung(e.message, true); }
    fuehrung = an;
    knopfAnleitung();
    if (!an) L.meldung('Anleitung ausgeblendet. Oben rechts lässt sie sich wieder einblenden.');
    await laden();
    if (an) window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  function knopfAnleitung() {
    const k = document.getElementById('anleitung');
    k.setAttribute('aria-pressed', fuehrung ? 'true' : 'false');
    k.title = fuehrung ? 'Anleitung ausblenden' : 'Anleitung einblenden: führt durch die Exporte aus WebUntis';
    k.classList.toggle('an', fuehrung);
  }

  // --- Ansicht ---

  const optionen = {
    eigen: true,
    get hinweise() { return !fuehrung; },   // mit Anleitung stehen die Hinweise dort
    leer: () => el('div', { class: 'stapel' },
      el('div', { class: 'aw-willkommen' },
        el('h1', { text: 'Willkommen!' }),
        el('p', { text: 'Dieses Programm zeigt die Abwesenheiten einer Klasse aus WebUntis als übersichtliche Liste – mit Verspätungen, Kommentaren und PDF-Bericht. Los geht’s mit der Klassenliste.' })),
      fuehrungKarte(null)),
    oben: (A, neu, K) => {
      aktuell = { A, K };
      return fuehrung ? fuehrungKarte(A) : null;
    },
    extra: () => el('button', { type: 'button', title: 'Klassenliste aus WebUntis (CSV): legt Klassen an bzw. aktualisiert sie', onclick: () => waehlen(SCHRITTE[0].accept, 'schueler') },
      L.symbol('klassen'), 'Klassenliste einlesen'),
  };

  let ladeVorgang = Promise.resolve();
  function laden() {
    ladeVorgang = (async () => {
      aktuell = null;   // setzt optionen.oben, sobald es eine Klasse gibt
      try {
        await Abwesenheiten.zeigen(ort, optionen);
      } catch (e) {
        L.setzen(ort, el('div', { class: 'leer', text: e.message }));
      }
      fussZeigen();
    })();
    return ladeVorgang;
  }

  let stand = {};
  function fussZeigen() {
    const fuss = document.getElementById('fuss');
    const A = aktuell && aktuell.A;
    L.setzen(fuss, el('span', { text: 'Version ' + (stand.version || '') + ' · Daten auf diesem Rechner: ' + (stand.daten || '') }),
      A ? el('button', { type: 'button', class: 'leicht klein', onclick: () => klasseEntfernen(A) }, 'Klasse ' + A.klasse.name + ' entfernen …') : null);
  }

  async function klasseEntfernen(A) {
    const ok = await L.dialog({
      titel: 'Klasse entfernen?', knopf: 'Entfernen', gefaehrlich: true,
      inhalt: el('p', { text: 'Die Klasse ' + A.klasse.name + ' wird mit Klassenliste, Unterrichtstagen und Abwesenheiten aus diesem Programm entfernt. In WebUntis bleibt alles erhalten.' }),
      speichern: () => L.api('POST', '/api/aw/klasse/loeschen', { klasse_id: A.klasse.id }),
    });
    if (!ok) return;
    Abwesenheiten.zustand.klasse = null;
    aktuell = null;
    L.meldung('Klasse ' + A.klasse.name + ' entfernt.');
    laden();
  }

  async function beenden() {
    const ok = await L.dialog({ titel: 'Programm beenden?', knopf: 'Beenden',
      inhalt: el('p', { text: 'Alle Daten bleiben gespeichert. Zum Weiterarbeiten das Programm wieder per Doppelklick starten.' }),
      speichern: () => L.api('POST', '/api/aw/beenden', {}) });
    if (!ok) return;
    document.querySelector('header .rechts').remove();
    document.getElementById('fuss').textContent = '';
    L.setzen(ort, el('div', { class: 'aw-willkommen' }, el('h1', { text: 'Beendet' }),
      el('p', { text: 'Das Programm ist beendet. Dieses Fenster kann geschlossen werden.' })));
  }

  // Dateien ins Fenster ziehen
  function ziehenEinrichten() {
    const z = document.getElementById('ziehen');
    let tiefe = 0;
    const mitDatei = ev => ev.dataTransfer && Array.from(ev.dataTransfer.types || []).includes('Files');
    window.addEventListener('dragenter', ev => { if (!mitDatei(ev)) return; ev.preventDefault(); tiefe++; z.hidden = false; });
    window.addEventListener('dragleave', ev => { if (!mitDatei(ev)) return; tiefe = Math.max(0, tiefe - 1); if (!tiefe) z.hidden = true; });
    window.addEventListener('dragover', ev => { if (mitDatei(ev)) ev.preventDefault(); });
    window.addEventListener('drop', async ev => {
      if (!mitDatei(ev)) return;
      ev.preventDefault();
      tiefe = 0;
      z.hidden = true;
      if (document.querySelector('dialog[open]')) return;
      // Schuelerliste zuerst, dann Unterricht, dann Abwesenheiten: so klappt auch alles auf einmal
      const reihe = { schueler: 0, unterricht: 1, abwesenheiten: 2 };
      const dateien = await Promise.all(Array.from(ev.dataTransfer.files).map(async f => {
        const pdf = f.name.toLowerCase().endsWith('.pdf');
        return { f, art: erkennen(f.name, pdf ? null : await textLesen(f).catch(() => null)) };
      }));
      dateien.sort((a, b) => (reihe[a.art] ?? 3) - (reihe[b.art] ?? 3));
      for (const d of dateien) await verarbeiten(d.f, null);
    });
  }

  async function start() {
    document.getElementById('anleitung').addEventListener('click', () => fuehrungSetzen(!fuehrung));
    document.getElementById('beenden').addEventListener('click', beenden);
    ziehenEinrichten();
    try {
      stand = await L.api('GET', '/api/aw/stand');
      fuehrung = stand.fuehrung !== false;
    } catch (e) {
      return L.setzen(ort, el('div', { class: 'leer', text: e.message }));
    }
    knopfAnleitung();
    await laden();
  }

  start();
  return { erkennen, SCHRITTE };
})();
