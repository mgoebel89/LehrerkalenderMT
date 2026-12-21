'use strict';
// Halbjahresplan im Menuepunkt "Woche" (0.46.0, Vorbild: Halbjahreskalender in TrackingDRS): ein Schulhalbjahr in
// Monatsspalten, je Tag eine Zeile. Ferien, Feiertage und Wochenende grau; Termine (dienstlich, privat, Kalender-Abos,
// ohne Merker) und Pruefungen: der erste Eintrag als Kurztext, weitere als "+2", alles im Tooltip; mehrtaegige Termine
// mit Balken. Klick auf einen Tag: Menue mit "Woche öffnen", "Termin eintragen" und den Eintraegen des Tages.
// PDF: ein Halbjahr auf einer A4-Seite quer. Der Haken "private Termine zeigen" gilt fuer Bildschirm und PDF (0.46.2),
// das Geraet merkt ihn sich; anfangs aus.
const Halbjahr = (() => {
  const el = L.el;
  const TAGE = ['So', 'Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa'];
  const ART_TEXT = { pruefung: 'Prüfung', dienst: 'dienstlich', privat: 'privat', schule: 'Schultermin', abo: 'Abo-Termin' };
  let ort = null;
  let H = null;
  let datum = null;          // ein Tag im angezeigten Halbjahr (null = heute)
  const SPEICHER = 'halbjahr-privat';
  let privat = (() => { try { return localStorage.getItem(SPEICHER) === '1'; } catch (e) { return false; } })();   // private Termine zeigen
  function privatSetzen(wert) {
    privat = wert;
    try { localStorage.setItem(SPEICHER, wert ? '1' : '0'); } catch (e) { /* ohne Speicher */ }
    zeichnen();
  }

  const iso = (j, m, t) => j + '-' + String(m).padStart(2, '0') + '-' + String(t).padStart(2, '0');
  const kw = d => { const x = new Date(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate())); const t = x.getUTCDay() || 7;
    x.setUTCDate(x.getUTCDate() + 4 - t); return Math.ceil(((x - Date.UTC(x.getUTCFullYear(), 0, 1)) / 864e5 + 1) / 7); };
  const kurz = t => t.art === 'pruefung'
    ? t.klasse + ' · ' + t.titel + (t.gruppe ? ' (' + t.gruppe + ')' : '') + (t.fenster ? ' (Zeitraum)' : '')
    : (t.beginn ? t.beginn + ' ' : '') + (t.titel || '');
  const mehrtaegig = t => t.bis && t.bis !== t.datum;
  const langText = t => (ART_TEXT[t.art] || t.art) + ': ' + kurz(t) + (mehrtaegig(t) ? ' (' + L.tag(t.datum).trim() + ' – ' + L.tag(t.bis).trim() + ')' : '');

  // Umschalter Woche | Halbjahr, auch im Wochenblatt
  function umschalter(aktiv) {
    const a = (id, hash, text, sym) => el('a', { class: 'knopf' + (aktiv === id ? ' an' : ''), href: '#' + hash }, L.symbol(sym), text);
    return el('div', { class: 'segment', role: 'group', 'aria-label': 'Ansicht' },
      a('woche', 'woche', 'Woche', 'kalender'), a('halbjahr', 'woche-halbjahr', 'Halbjahr', 'uebersicht'));
  }

  async function zeigen(ortEl) {
    ort = ortEl;
    await laden();
  }

  async function laden() {
    H = await L.api('GET', '/api/halbjahr' + (datum ? '?datum=' + datum : ''));
    zeichnen();
  }

  function blaettern(ziel) {
    datum = ziel;
    laden().catch(e => L.meldung(e.message, true));
  }

  function zeichnen() {
    const haken = el('input', { type: 'checkbox', checked: privat ? true : null, onchange: ev => privatSetzen(ev.target.checked) });
    L.setzen(ort,
      el('div', { class: 'werkzeug' }, el('h1', { class: 'dreieck', text: 'Woche' }), umschalter('halbjahr')),
      el('div', { class: 'zeile wp-werkzeug' },
        el('button', { type: 'button', 'aria-label': 'Voriges Halbjahr', onclick: () => blaettern(H.vorher) }, L.symbol('links')),
        el('b', { text: H.titel }),
        el('span', { class: 'leise klein', text: L.tag(H.von, true) + ' – ' + L.tag(H.bis, true) }),
        el('button', { type: 'button', 'aria-label': 'Nächstes Halbjahr', onclick: () => blaettern(H.nachher) }, L.symbol('rechts')),
        el('button', { type: 'button', onclick: () => blaettern(null) }, L.symbol('heute'), 'Heute'),
        el('span', { class: 'wb-rechts zeile' },
          el('label', { class: 'haken klein', title: 'Gilt für die Ansicht und das PDF' }, haken, 'private Termine zeigen'),
          el('button', { type: 'button', title: 'Dieses Halbjahr als PDF auf einer A4-Seite quer, öffnet in einem neuen Tab',
            onclick: () => L.ansehen('/api/halbjahr/pdf?datum=' + H.von + (privat ? '&privat=1' : '')).catch(e => L.meldung(e.message, true)) },
          L.symbol('laden'), 'PDF'))),
      el('div', { class: 'hj-raster', style: 'grid-template-columns:repeat(' + H.monate.length + ', minmax(130px, 1fr))' },
        H.monate.map(spalte)),
      legende());
    const heute = ort.querySelector('.hj-z.heute');
    if (heute && heute.scrollIntoView && ort.querySelector('.hj-raster').scrollWidth > ort.querySelector('.hj-raster').clientWidth) {
      heute.scrollIntoView({ block: 'nearest', inline: 'center' });
    }
  }

  function spalte(m) {
    const zeilen = [];
    for (let t = 1; t <= m.tage; t++) zeilen.push(zeile(new Date(m.jahr, m.monat - 1, t, 12)));
    return el('div', { class: 'hj-spalte' }, el('div', { class: 'hj-kopf', text: m.name + ' ' + m.jahr }), zeilen);
  }

  // Eintraege eines Tages: was an dem Tag beginnt zuerst (sonst verdeckt ein wochenlanges Pruefungsfenster die Klassenarbeit)
  const REIHE = { pruefung: 0, dienst: 1, schule: 2, abo: 3, privat: 4 };
  function amTag(tag) {
    return H.eintraege.filter(t => (privat || t.art !== 'privat') && t.datum <= tag && (t.bis || t.datum) >= tag).sort((a, b) =>
      (a.datum === tag ? 0 : 1) - (b.datum === tag ? 0 : 1) || (REIHE[a.art] || 0) - (REIHE[b.art] || 0)
      || (a.beginn || '').localeCompare(b.beginn || ''));
  }

  function zeile(d) {
    const tag = iso(d.getFullYear(), d.getMonth() + 1, d.getDate());
    const wt = d.getDay();
    const frei = H.frei[tag];
    const liste = amTag(tag);
    const vortag = new Date(d); vortag.setDate(d.getDate() - 1);
    const vortagFrei = H.frei[iso(vortag.getFullYear(), vortag.getMonth() + 1, vortag.getDate())];
    const klassen = ['hj-z'];
    if (wt === 0 || wt === 6) klassen.push('we');
    if (frei) klassen.push(frei.art);
    if (tag < H.von || tag > H.bis) klassen.push('aussen');
    if (tag === H.heute) klassen.push('heute');
    const erster = liste[0];
    const balken = liste.find(mehrtaegig);
    let text = null;
    if (erster) {
      const weiter = mehrtaegig(erster) && erster.datum < tag && d.getDate() !== 1 && wt !== 1;
      text = el('span', { class: 'hj-text ' + erster.art }, erster.art === 'pruefung' ? el('b', { class: 'hj-raute', text: '◆' }) : null,
        weiter ? '…' : kurz(erster));
    } else if (frei && (d.getDate() === 1 || wt === 1 || !vortagFrei)) {   // Name am ersten Tag, Monatsersten und montags
      text = el('span', { class: 'hj-text frei-name ' + frei.art, text: frei.name });
    }
    const titel = [L.tag(tag, true) + (frei ? ' · ' + frei.name : '')].concat(liste.map(langText)).join('\n');
    return el('button', { type: 'button', class: klassen.join(' '), title: titel, 'aria-label': titel.replace(/\n/g, '; '),
      onclick: ev => menue(ev, tag, liste) },
      el('span', { class: 'hj-tag' + (wt === 1 ? ' mo' : ''), text: TAGE[wt] + ' ' + d.getDate() }),
      balken ? el('span', { class: 'hj-balken ' + balken.art }) : null,
      text || el('span', { class: 'hj-text' }),
      liste.length > 1 ? el('span', { class: 'hj-mehr', text: '+' + (liste.length - 1) }) : null,
      wt === 1 ? el('span', { class: 'hj-kw', text: String(kw(d)) }) : null);
  }

  function menue(ev, tag, liste) {
    const A = Woche.aktionen({ teilen_klassen: H.teilen_klassen, farben: {} }, laden);
    const punkte = [
      ['kalender', 'Woche öffnen', () => Wochenblatt.springen(tag)],
      ['plus', 'Termin eintragen …', () => A.terminBearbeiten(null, tag)],
    ];
    liste.forEach(t => {
      if (t.art === 'pruefung') punkte.push(['pruefung', kurz(t), () => { location.hash = '#pruefung-' + t.id; }]);
      else if (t.link) punkte.push(['auge', kurz(t), () => { location.href = t.link; }]);   // Besuch/Gespraech: in die Anwaerter-Akte
      else if (t.quelle) punkte.push(['kalender', kurz(t), () => A.aboTermin(t)]);   // aus einem Kalender-Abo
      else if (t.art === 'dienst' || t.art === 'privat') punkte.push(['stift', kurz(t), () => A.terminBearbeiten(t, t.datum)]);
      else punkte.push(['kalender', kurz(t), () => A.aboTermin(t)]);
    });
    L.menue(ev, L.tag(tag, true), punkte);
  }

  function legende() {
    const p = (klasse, text) => el('span', { class: 'zeile', style: 'gap:6px' }, el('i', { class: 'hj-leg ' + klasse }), text);
    return el('div', { class: 'zeile leise klein hj-legende' },
      p('pruefung', 'Prüfung'), p('dienst', 'dienstlich'), p('schule', 'Schul- und Abo-Termine'), privat ? p('privat', 'privat') : null,
      p('ferien', 'Ferien'), p('feiertag', 'Feiertag'),
      el('span', { text: '„+2“ = zwei weitere Einträge · Zahl rechts am Montag = Kalenderwoche · Klick auf einen Tag für Woche und Termine' }));
  }

  return { zeigen, umschalter };
})();
