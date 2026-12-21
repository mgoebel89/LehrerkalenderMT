/* Unterrichtsbesuche — Anwärter-Akte (0.47.0): alles zu einer Person auf einer Seite.
 *
 * Kopf mit „+ Besuch“ (öffnet den Assistenten der Übersicht mit dieser Person), „+ Beratungsgespräch“ und „+ Notiz“;
 * darunter eine Zeitleiste (Besuche, Gespräche, Notizen, neueste zuerst, mit Filter) und rechts alle Vereinbarungen
 * aus Besuchen und Gesprächen (nur Text, nicht abhakbar). Gespräche und Notizen werden im Fenster bearbeitet.
 * 0.48.0: Gesprächsprotokoll (im Gesprächsfenster) und Gesamtbericht (im Kopf) als PDF oder ODT, mit Paperless-Ablage.
 */
(function () {
  'use strict';
  if (!window.DRS || !window.UB || !window.UBC) return;
  const { el, feld, modal, toast, confirmDanger, postJSON, getJSON } = DRS;
  const { fmtDatum, wochentag, chipWahl } = UBC;

  const U = window.UB;
  let A = U.anwaerter;
  let ZEIT = U.zeitleiste;
  let VER = U.vereinbarungen;
  let filter = 'alle';
  const ART = { besuch: 'Unterrichtsbesuch', gespraech: 'Beratungsgespräch', notiz: 'Notiz' };

  const tagText = iso => iso ? wochentag(iso) + ' ' + fmtDatum(iso) : 'ohne Datum';
  const zeitText = e => e.beginn ? e.beginn + (e.ende ? '–' + e.ende : '') + ' Uhr' : '';
  const absaetze = t => el('div', { class: 'akte-text' }, t || '');
  const chips = liste => liste && liste.length
    ? el('div', { class: 'akte-chips' }, liste.map(s => el('span', { class: 'akte-chip' }, s.text))) : null;

  async function neuLaden() {
    const r = await getJSON('/api/ub/anwaerter/' + A.id + '/akte');
    A = r.anwaerter; ZEIT = r.zeitleiste; VER = r.vereinbarungen;
    zeichnen();
  }

  // ── Kopf ──────────────────────────────────────────────────────────────

  function kopf() {
    document.title = A.name + ' · Anwärter';
    document.getElementById('akName').textContent = A.name;
    const zahl = (n, e, m) => n + ' ' + (n === 1 ? e : m);
    document.getElementById('akMeta').textContent = [A.faecher, A.seminar].filter(Boolean).concat([
      [zahl(A.besuche, 'Besuch', 'Besuche'), zahl(A.gespraeche, 'Gespräch', 'Gespräche'), zahl(A.notizen, 'Notiz', 'Notizen')].join(', ')]).join(' · ');
    document.getElementById('akStill').hidden = A.active;
    document.getElementById('akNeuBesuch').setAttribute('href', '/unterrichtsbesuche?besuch_fuer=' + A.id);
    document.getElementById('akEntfernen').textContent = A.active ? 'Stilllegen / Löschen' : 'Reaktivieren';
  }

  function bearbeiten() {
    const name = el('input', { type: 'text', value: A.name, maxlength: '120' });
    const faecher = el('input', { type: 'text', value: A.faecher || '', placeholder: 'z. B. Mechatronik / Physik' });
    const seminar = el('input', { type: 'text', value: A.seminar || '', placeholder: 'Studienseminar, Fachleiter …' });
    modal({
      title: 'Anwärter bearbeiten',
      body: el('div', {}, [feld('Name', name), feld('Fächer', faecher), feld('Seminar', seminar)]),
      actions: [
        { label: 'Abbrechen', kind: 'sec', onClick: c => c() },
        { label: 'Speichern', kind: 'primary', onClick: async c => {
          if (!name.value.trim()) { toast('Bitte einen Namen eintragen.'); return; }
          if (await anwaerterSpeichern({ name: name.value.trim(), faecher: faecher.value.trim(), seminar: seminar.value.trim() }, 'Gespeichert.')) c();
        } },
      ],
    });
  }

  async function anwaerterSpeichern(daten, meldung) {
    try {
      const r = await postJSON('/api/ub/anwaerter/' + A.id + '/save', daten);
      A = r.anwaerter;
      kopf();
      toast(meldung);
      return true;
    } catch (e) { toast(e.message); return false; }
  }

  function entfernen() {
    if (!A.active) { anwaerterSpeichern({ active: true }, 'Wieder aktiv.'); return; }
    const leer = !A.besuche && !A.gespraeche && !A.notizen;
    confirmDanger({
      title: A.name + ' entfernen?',
      facts: [{ wert: A.besuche, label: A.besuche === 1 ? 'Besuch' : 'Besuche' },
        { wert: A.gespraeche, label: A.gespraeche === 1 ? 'Beratungsgespräch' : 'Beratungsgespräche' },
        { wert: A.notizen, label: A.notizen === 1 ? 'Notiz' : 'Notizen' }],
      text: leer ? 'Noch nichts dokumentiert — die Person kann gelöscht oder stillgelegt werden.'
        : 'Weil schon etwas dokumentiert ist, kann die Person nur stillgelegt werden. Sie verschwindet dann aus der Auswahl, die Akte bleibt.',
      safe: 'Stilllegen',
      onSafe: async c => { c(); await anwaerterSpeichern({ active: false }, 'Stillgelegt.'); },
      danger: leer ? 'Löschen' : null,
      onDanger: leer ? async c => {
        try { await postJSON('/api/ub/anwaerter/' + A.id + '/delete', {}); c(); location.href = '/unterrichtsbesuche'; }
        catch (e) { toast(e.message); }
      } : null,
    });
  }

  // ── Zeitleiste ────────────────────────────────────────────────────────

  function filterLeiste() {
    const box = document.getElementById('akFilter');
    box.textContent = '';
    [['alle', 'Alle'], ['besuch', 'Besuche'], ['gespraech', 'Gespräche'], ['notiz', 'Notizen']].forEach(([wert, text]) => {
      box.appendChild(el('button', { type: 'button', class: filter === wert ? 'an' : '', 'aria-pressed': filter === wert ? 'true' : 'false',
        onClick: () => { filter = wert; zeichnen(); } }, text));
    });
  }

  function eintrag(e) {
    const kopfZeile = el('div', { class: 'akte-kopf' }, [
      el('span', { class: 'akte-art ' + e.art }, e.art === 'gespraech' && e.anlass ? e.anlass : ART[e.art]),
      el('span', { class: 'akte-datum' }, tagText(e.datum)),
      e.beginn ? el('span', { class: 'muted' }, zeitText(e)) : null,
      e.art === 'besuch' ? el('span', { class: 'ub-status ' + e.status }, e.status_label) : null,
    ]);
    let inhalt;
    if (e.art === 'besuch') {
      inhalt = [
        el('div', { class: 'akte-titel' }, (e.thema || 'ohne Thema') + (e.klasse ? ' · ' + e.klasse : '')),
        chips(e.schwerpunkte),
        e.vereinbarungen ? el('div', { class: 'akte-block' }, [el('b', {}, 'Vereinbarungen'), absaetze(e.vereinbarungen)]) : null,
      ];
    } else if (e.art === 'gespraech') {
      inhalt = [
        e.thema ? el('div', { class: 'akte-titel' }, e.thema) : null,
        e.besuch ? el('div', { class: 'muted akte-klein' }, 'zum Unterrichtsbesuch am ' + fmtDatum(e.besuch.datum) + (e.besuch.thema ? ' · ' + e.besuch.thema : '')) : null,
        chips(e.schwerpunkte),
        e.notizen ? el('div', { class: 'akte-block' }, [el('b', {}, 'Gesprächsnotizen'), absaetze(e.notizen)]) : null,
        e.vereinbarungen ? el('div', { class: 'akte-block' }, [el('b', {}, 'Vereinbarungen'), absaetze(e.vereinbarungen)]) : null,
      ];
    } else {
      inhalt = [
        e.text ? absaetze(e.text) : null,
        e.foto ? el('img', { class: 'akte-foto', src: e.foto, alt: 'Foto zur Notiz', loading: 'lazy' }) : null,
        chips(e.schwerpunkte),
      ];
    }
    const ziel = e.art === 'besuch' ? () => { location.href = '/unterrichtsbesuche/' + e.id; }
      : e.art === 'gespraech' ? () => gespraechFenster(e) : () => notizFenster(e);
    return el('button', { type: 'button', class: 'akte-eintrag ' + e.art, id: e.art + '-' + e.id, onClick: ziel,
      title: e.art === 'besuch' ? 'Besuch öffnen' : 'Bearbeiten' }, [kopfZeile].concat(inhalt));
  }

  function zeitleiste() {
    const box = document.getElementById('akZeitleiste');
    box.textContent = '';
    const liste = ZEIT.filter(e => filter === 'alle' || e.art === filter);
    if (!liste.length) {
      box.appendChild(el('p', { class: 'muted' }, filter === 'alle'
        ? 'Noch nichts dokumentiert. Oben legst du einen Besuch, ein Beratungsgespräch oder eine Notiz an.' : 'Nichts in dieser Auswahl.'));
      return;
    }
    liste.forEach(e => box.appendChild(eintrag(e)));
  }

  function vereinbarungen() {
    const box = document.getElementById('akVereinbarungen');
    box.textContent = '';
    if (!VER.length) { box.appendChild(el('p', { class: 'muted' }, 'Noch keine Vereinbarungen.')); return; }
    VER.forEach(v => box.appendChild(el('div', { class: 'akte-ver' }, [
      el('a', { href: v.art === 'besuch' ? '/unterrichtsbesuche/' + v.id : '#' + v.art + '-' + v.id, class: 'akte-ver-kopf',
        onClick: v.art === 'besuch' ? null : ev => { ev.preventDefault(); springen(v.art + '-' + v.id); } },
      fmtDatum(v.datum) + ' · ' + v.titel),
      absaetze(v.text),
    ])));
  }

  function springen(id) {
    if (filter !== 'alle') { filter = 'alle'; zeichnen(); }
    const z = document.getElementById(id);
    if (z) { z.scrollIntoView({ behavior: 'smooth', block: 'center' }); z.classList.add('blink'); setTimeout(() => z.classList.remove('blink'), 1500); }
  }

  function zeichnen() {
    kopf();
    filterLeiste();
    zeitleiste();
    vereinbarungen();
  }

  // ── Beratungsgespräch ─────────────────────────────────────────────────

  function gespraechFenster(g) {
    const neu = !g;
    g = g || { datum: U.heute, beginn: '', ende: '', anlass_id: null, besuch: null, thema: '', notizen: '', vereinbarungen: '', schwerpunkte: [] };
    const datum = el('input', { type: 'date', value: g.datum || '' });
    const beginn = el('input', { type: 'time', value: g.beginn || '' });
    const ende = el('input', { type: 'time', value: g.ende || '' });
    let anlass = g.anlass_id ? [g.anlass_id] : [];
    const anlassWahl = U.anlaesse.length ? chipWahl(U.anlaesse, anlass, false, w => { anlass = w; }) : el('p', { class: 'muted' }, 'Anlässe legst du in den Einstellungen an.');
    const besuche = ZEIT.filter(e => e.art === 'besuch');
    const besuch = el('select', {}, [el('option', { value: '' }, '— kein Besuch —')].concat(besuche.map(b =>
      el('option', { value: String(b.id), selected: g.besuch && g.besuch.id === b.id ? true : null }, fmtDatum(b.datum) + (b.thema ? ' · ' + b.thema : '')))));
    const thema = el('input', { type: 'text', value: g.thema || '', maxlength: '300', placeholder: 'worum es ging, kurz' });
    let sp = (g.schwerpunkte || []).map(s => s.id);
    const spWahl = U.schwerpunktKatalog.length ? chipWahl(U.schwerpunktKatalog, sp, true, w => { sp = w; }) : null;
    const notizen = el('textarea', { rows: '8' }); notizen.value = g.notizen || '';
    const verein = el('textarea', { rows: '4', placeholder: 'Was habt ihr vereinbart? Eine Vereinbarung je Zeile.' }); verein.value = g.vereinbarungen || '';
    const aktionen = [];
    if (!neu) aktionen.push({ label: 'Löschen', kind: 'danger', onClick: c => loeschen('Beratungsgespräch', '/api/ub/gespraeche/' + g.id + '/delete', c) });
    aktionen.push({ label: 'Abbrechen', kind: 'sec', onClick: c => c() });
    async function sichern() {
      if (!datum.value) { toast('Bitte ein Datum wählen.'); return null; }
      const daten = { datum: datum.value, beginn: beginn.value, ende: ende.value, anlass_id: anlass[0] || null, besuch_id: besuch.value || null,
        thema: thema.value.trim(), notizen: notizen.value, vereinbarungen: verein.value, schwerpunkte: sp };
      try {
        return (await postJSON(neu ? '/api/ub/anwaerter/' + A.id + '/gespraeche' : '/api/ub/gespraeche/' + g.id + '/save', daten)).gespraech;
      } catch (e) { toast(e.message); return null; }
    }
    // Protokoll: erst speichern, damit es zeigt, was im Fenster steht
    if (!neu) aktionen.push({ label: 'Protokoll …', kind: 'sec', onClick: async c => {
      const r = await sichern();
      if (!r) return;
      c(); await neuLaden();
      ausgabe({ titel: 'Gesprächsprotokoll ausgeben', url: '/unterrichtsbesuche/gespraech/' + g.id + '/protokoll', quelle: 'ub_gespraech', id: g.id });
    } });
    aktionen.push({ label: neu ? 'Anlegen' : 'Speichern', kind: 'primary', onClick: async c => {
      if (await sichern()) { c(); toast(neu ? 'Gespräch angelegt.' : 'Gespeichert.'); await neuLaden(); }
    } });
    modal({
      title: neu ? 'Neues Beratungsgespräch' : 'Beratungsgespräch',
      body: el('div', {}, [
        el('div', { class: 'form-2' }, [feld('Datum', datum), el('div', { class: 'form-2' }, [feld('Beginn', beginn), feld('Ende', ende)])]),
        el('div', { class: 'drs-field' }, [el('span', { class: 'drs-field-label' }, 'Anlass'), anlassWahl]),
        besuche.length ? feld('Zum Unterrichtsbesuch', besuch, 'z. B. bei Vor- oder Nachbesprechung') : null,
        feld('Thema', thema),
        spWahl ? el('div', { class: 'drs-field' }, [el('span', { class: 'drs-field-label' }, 'Beratungsschwerpunkte'), spWahl]) : null,
        feld('Gesprächsnotizen', notizen),
        feld('Vereinbarungen', verein),
      ]),
      actions: aktionen,
    });
  }

  function loeschen(was, url, schliessen) {
    confirmDanger({
      title: was + ' löschen?', text: 'Das lässt sich nicht rückgängig machen.',
      danger: 'Löschen',
      onDanger: async c => {
        try { await postJSON(url, {}); c(); schliessen(); toast('Gelöscht.'); await neuLaden(); } catch (e) { toast(e.message); }
      },
    });
  }

  // ── Notiz ─────────────────────────────────────────────────────────────

  async function verkleinere(datei) {
    const MAX = 1600;
    let bild;
    try { bild = await createImageBitmap(datei, { imageOrientation: 'from-image' }); }
    catch (_) {
      bild = await new Promise((ok, fehl) => { const i = new Image(); i.onload = () => ok(i); i.onerror = fehl; i.src = URL.createObjectURL(datei); });
    }
    const f = Math.min(1, MAX / Math.max(bild.width, bild.height));
    const c = document.createElement('canvas');
    c.width = Math.round(bild.width * f); c.height = Math.round(bild.height * f);
    c.getContext('2d').drawImage(bild, 0, 0, c.width, c.height);
    const blob = await new Promise(ok => c.toBlob(ok, 'image/jpeg', 0.82));
    return new Promise((ok, fehl) => { const r = new FileReader(); r.onload = () => ok(r.result); r.onerror = fehl; r.readAsDataURL(blob); });
  }

  function notizFenster(n) {
    const neu = !n;
    n = n || { datum: U.heute, text: '', foto: '', schwerpunkte: [] };
    const datum = el('input', { type: 'date', value: n.datum || '' });
    const text = el('textarea', { rows: '6', placeholder: 'Was ist dir aufgefallen?' }); text.value = n.text || '';
    let sp = (n.schwerpunkte || []).map(s => s.id);
    const spWahl = U.schwerpunktKatalog.length ? chipWahl(U.schwerpunktKatalog, sp, true, w => { sp = w; }) : null;
    let neuesFoto = null;      // Data-URL, erst beim Speichern hochgeladen
    let fotoWeg = false;
    const vorschau = el('div', { class: 'akte-foto-box' });
    const datei = el('input', { type: 'file', accept: 'image/*' });
    datei.addEventListener('change', async () => {
      if (!datei.files.length) return;
      try { neuesFoto = await verkleinere(datei.files[0]); fotoWeg = false; malFoto(); } catch (e) { toast('Das Bild ließ sich nicht lesen.'); }
    });
    function malFoto() {
      vorschau.textContent = '';
      const src = neuesFoto || (!fotoWeg && n.foto);
      if (!src) { vorschau.appendChild(el('span', { class: 'muted' }, 'Kein Foto.')); return; }
      vorschau.appendChild(el('img', { class: 'akte-foto', src: src, alt: 'Foto zur Notiz' }));
      vorschau.appendChild(el('button', { type: 'button', class: 'btn-sec btn-sm', onClick: () => { neuesFoto = null; fotoWeg = true; datei.value = ''; malFoto(); } }, 'Foto entfernen'));
    }
    malFoto();
    const aktionen = [];
    if (!neu) aktionen.push({ label: 'Löschen', kind: 'danger', onClick: c => loeschen('Notiz', '/api/ub/notizen/' + n.id + '/delete', c) });
    aktionen.push({ label: 'Abbrechen', kind: 'sec', onClick: c => c() });
    aktionen.push({ label: neu ? 'Anlegen' : 'Speichern', kind: 'primary', onClick: async c => {
      if (!datum.value) { toast('Bitte ein Datum wählen.'); return; }
      const mitFoto = !!neuesFoto || (!fotoWeg && !!n.foto);
      if (!text.value.trim() && !mitFoto) { toast('Bitte einen Text schreiben oder ein Foto wählen.'); return; }
      try {
        let id = n.id;
        const daten = { datum: datum.value, text: text.value, schwerpunkte: sp };
        if (neu) {
          id = (await postJSON('/api/ub/anwaerter/' + A.id + '/notizen', Object.assign({ foto_folgt: !!neuesFoto }, daten))).notiz.id;
          if (neuesFoto) await postJSON('/api/ub/notizen/' + id + '/foto', { datei: neuesFoto });
        } else {
          // erst das neue Foto, dann der Text (ein leerer Text geht nur mit Foto), zuletzt ein entferntes Foto (geht nur mit Text)
          if (neuesFoto) await postJSON('/api/ub/notizen/' + id + '/foto', { datei: neuesFoto });
          await postJSON('/api/ub/notizen/' + id + '/save', daten);
          if (fotoWeg && !neuesFoto && n.foto) await postJSON('/api/ub/notizen/' + id + '/foto/delete', {});
        }
        c(); toast(neu ? 'Notiz angelegt.' : 'Gespeichert.'); await neuLaden();
      } catch (e) { toast(e.message); await neuLaden().catch(() => {}); }
    } });
    modal({
      title: neu ? 'Neue Notiz' : 'Notiz',
      body: el('div', {}, [
        feld('Datum', datum),
        feld('Notiz', text),
        spWahl ? el('div', { class: 'drs-field' }, [el('span', { class: 'drs-field-label' }, 'Beratungsschwerpunkte (Schlagwörter)'), spWahl]) : null,
        el('div', { class: 'drs-field' }, [el('span', { class: 'drs-field-label' }, 'Foto (freiwillig)'), vorschau, datei]),
      ]),
      actions: aktionen,
    });
  }

  // ── Ausgabe: Gesprächsprotokoll und Gesamtbericht ─────────────────────

  // PDF öffnet im neuen Tab, ODT kommt als Download; mit verbundenem Paperless zusätzlich „In Paperless ablegen“.
  async function ausgabe({ titel, url, quelle, id, bericht }) {
    let paperless = false;
    try { paperless = (await getJSON('/api/dokumente/konfig')).verbunden; } catch (_) { /* ohne Paperless */ }
    let format = 'pdf';
    const formate = el('div', { class: 'ub-radios' }, [['pdf', 'PDF (zum Lesen und Drucken)'], ['odt', 'ODT (zum Weiterbearbeiten in LibreOffice/Word)']].map(([k, t]) => {
      const r = el('input', { type: 'radio', name: 'akFmt', value: k, checked: k === format });
      r.addEventListener('change', () => { if (r.checked) format = k; });
      return el('label', {}, [r, ' ' + t]);
    }));
    const notizen = el('input', { type: 'checkbox' });
    const fotos = el('input', { type: 'checkbox', checked: true });
    const von = el('input', { type: 'date' });
    const bis = el('input', { type: 'date' });
    // .sd-check setzt display, deshalb hier direkt statt über hidden
    const fotoZeile = el('label', { class: 'sd-check', style: 'margin-left:1.6rem;display:none' }, [fotos, ' Fotos der Notizen einbinden']);
    notizen.addEventListener('change', () => { fotoZeile.style.display = notizen.checked ? '' : 'none'; });
    const werte = () => bericht ? { notizen: notizen.checked ? 1 : 0, fotos: fotos.checked ? 1 : 0, von: von.value, bis: bis.value } : {};
    const abfrage = () => {
      const w = werte();
      const q = Object.keys(w).filter(x => w[x] !== '').map(x => x + '=' + encodeURIComponent(w[x])).join('&');
      return q ? '?' + q : '';
    };
    modal({
      title: titel,
      body: el('div', {}, [
        el('div', { class: 'drs-field' }, [el('span', { class: 'drs-field-label' }, 'Format'), formate]),
        bericht ? el('p', { class: 'muted', style: 'margin:.2rem 0 .6rem;font-size:13px' },
          'Enthält alle Unterrichtsbesuche (Kopfdaten, Reflexion, Vereinbarungen; den Verlauf zeigt das Besuchsprotokoll) und alle Beratungsgespräche, ältestes zuerst.') : null,
        bericht ? el('label', { class: 'sd-check' }, [notizen, ' Notizen aufnehmen']) : null,
        bericht ? fotoZeile : null,
        bericht ? el('div', { class: 'form-2', style: 'margin-top:.6rem' }, [feld('Von (freiwillig)', von), feld('Bis (freiwillig)', bis)]) : null,
      ]),
      actions: [{ label: 'Abbrechen', kind: 'sec', onClick: c => c() }].concat(paperless ? [{ label: 'In Paperless ablegen', kind: 'sec', onClick: async c => {
        try {
          const r = await postJSON('/api/dokumente/ablegen', Object.assign({ quelle, id }, werte()));
          toast('„' + r.titel + '“ geht als PDF an Paperless.');
          c();
        } catch (e) { toast(e.message); }
      } }] : []).concat([{ label: 'Ausgeben', kind: 'primary', onClick: c => {
        const ziel = url + '.' + format + abfrage();
        if (format === 'pdf') window.open(ziel, '_blank'); else location.href = ziel;
        c();
      } }]),
    });
  }

  document.getElementById('akBericht').addEventListener('click', () => ausgabe({
    titel: 'Gesamtbericht ausgeben', url: '/unterrichtsbesuche/anwaerter/' + A.id + '/bericht', quelle: 'ub_bericht', id: A.id, bericht: true }));
  document.getElementById('akNeuGespraech').addEventListener('click', () => gespraechFenster(null));
  document.getElementById('akNeuNotiz').addEventListener('click', () => notizFenster(null));
  document.getElementById('akBearbeiten').addEventListener('click', bearbeiten);
  document.getElementById('akEntfernen').addEventListener('click', entfernen);
  zeichnen();
  const sprung = (location.hash || '').slice(1);
  if (sprung) setTimeout(() => springen(sprung), 50);
})();
