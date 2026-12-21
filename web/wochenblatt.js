'use strict';
// Menuepunkt "Woche" (0.40.0): die Unterrichtswoche als Doppelseite wie im Papier-Schulplaner. Links Mo-Mi, rechts
// Do-Fr (Sa nur mit Terminen). Je Tag eine Zeile pro Block: Stundenplan-Leiste (Stunden, Block, Klasse, Gruppe,
// Lernfeld), Thema klein in einer Zeile, darunter der Unterrichtsinhalt zum direkten Eintippen (derselbe Text wie im
// Stunden-Fenster, speichert beim Verlassen), rechts die Merker. Ausfall, Vertretung, Verschieben ueber das Menue
// wie im Wochenplan (woche.js: Woche.aktionen). Am Handy (unter 768 px) gibt es die Ansicht nicht.
const Wochenblatt = (() => {
  const el = L.el;
  const SCHMAL = 768;
  const TAGE_LANG = { Mo: 'Montag', Di: 'Dienstag', Mi: 'Mittwoch', Do: 'Donnerstag', Fr: 'Freitag', Sa: 'Samstag' };
  let ort = null;
  let W = null;
  let montag = null;
  let A = null;            // Aktionen und Dialoge des Wochenplans auf dieser Woche
  let laufend = Promise.resolve();   // Speichern der Inhalte nacheinander; Neuladen wartet darauf

  const plusTage = (iso, n) => { const d = new Date(iso + 'T12:00:00'); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10); };
  const ddmm = iso => iso.slice(8, 10) + '.' + iso.slice(5, 7) + '.';
  const farbe = k => (k && W.farben[String(k.id)]) || '#9aa3b2';
  const zeileZu = beginn => W.zeilen.find(z => z.beginn === beginn);
  const stdText = (iso, beginn) => { const z = zeileZu(beginn); return L.tag(iso).trim().split(' ')[0] + ' ' + (z ? z.stunden : beginn); };
  const jetztUhr = () => new Date().toTimeString().slice(0, 5);
  const vergangen = b => b.datum < W.heute || (b.datum === W.heute && b.ende <= jetztUhr());
  const istOffen = b => A.gehalten(b) && b.thema && !b.zustand && !b.ist && vergangen(b);

  async function zeigen(ortEl) {
    ort = ortEl;
    if (innerWidth < SCHMAL) {
      L.setzen(ort, el('div', { class: 'karte stapel', style: 'max-width:34rem' },
        el('div', { class: 'werkzeug' }, el('h1', { class: 'dreieck', text: 'Woche' }), Halbjahr.umschalter('woche')),
        el('p', { text: 'Die Wochenansicht wie im Schulplaner gibt es auf Tablet und PC. Am Handy findest du deine Stunden, Merker und Inhalte auf der Startseite.' }),
        el('div', {}, el('a', { class: 'knopf haupt', href: '#start' }, L.symbol('start'), 'Zur Startseite'))));
      return;
    }
    await laden();
  }

  async function laden() {
    await laufend;
    W = await L.api('GET', '/api/wochenblatt' + (montag ? '?montag=' + montag : ''));
    A = Woche.aktionen(W, laden);
    zeichnen();
  }

  function blattern(tage) {
    montag = plusTage(W.montag, tage);
    laden().catch(e => L.meldung(e.message, true));
  }

  // --- Zeichnen ---

  function zeichnen() {
    const ende = plusTage(W.montag, W.samstag ? 5 : 4);
    const offen = W.bloecke.filter(istOffen).length;
    const teile = [
      el('div', { class: 'werkzeug' }, el('h1', { class: 'dreieck', text: 'Woche' }), Halbjahr.umschalter('woche')),
      el('div', { class: 'zeile wp-werkzeug' },
        el('button', { type: 'button', 'aria-label': 'Vorige Woche', onclick: () => blattern(-7) }, L.symbol('links')),
        el('b', { text: 'KW ' + W.kw + ' · ' + ddmm(W.montag) + '–' + ddmm(ende) + ende.slice(0, 4) }),
        el('span', { class: 'chip', title: 'A/B-Woche nach Kalenderwoche', text: W.ab + '-Woche' }),
        W.sonderplan ? el('span', { class: 'chip blau' }, L.symbol('kalender'), W.sonderplan) : null,
        el('button', { type: 'button', 'aria-label': 'Nächste Woche', onclick: () => blattern(7) }, L.symbol('rechts')),
        el('button', { type: 'button', onclick: () => { montag = null; laden(); } }, L.symbol('heute'), 'Heute'),
        offen ? el('button', { type: 'button', class: 'chip gelb wb-offen-chip', title: 'Zur ersten Stunde, die noch nicht abgehakt ist',
          onclick: () => { const x = ort.querySelector('.wb-ist.offen'); if (x) { x.scrollIntoView({ block: 'center' }); x.focus(); } } },
        L.symbol('offen'), offen + (offen === 1 ? ' Stunde' : ' Stunden') + ' noch nicht abgehakt') : null,
        el('span', { class: 'wb-rechts' },
          el('button', { type: 'button', title: 'Diese Woche als PDF: zwei A4-Seiten (Mo–Mi, Do–Fr), öffnet in einem neuen Tab',
            onclick: () => L.ansehen('/api/wochenblatt/pdf?montag=' + W.montag).catch(e => L.meldung(e.message, true)) }, L.symbol('laden'), 'PDF'))),
    ];
    if (!W.hat_stundenplan) {
      teile.push(el('div', { class: 'banner' }, el('b', { text: 'Noch kein Stundenplan. ' }),
        'Trag zuerst deinen Grundstundenplan ein, dann erscheinen hier deine Stunden. ',
        el('a', { href: '#einstellungen', text: 'Stundenplan einrichten' })));
    }
    const rechts = W.tage.slice(3).slice();
    if (W.samstag) rechts.push({ datum: W.samstag.datum, tag: 'Sa', frei: null, feiertag: W.feiertag_sa, ferien: null, heute: W.samstag.datum === W.heute, samstag: true });
    teile.push(el('div', { class: 'wb-doppel' },
      el('div', { class: 'wb-seite' }, W.tage.slice(0, 3).map(tag)),
      el('div', { class: 'wb-bund', 'aria-hidden': 'true' }, [1, 2, 3, 4].map(() => el('i'))),
      el('div', { class: 'wb-seite' }, rechts.map(tag))));
    teile.push(legende());
    L.setzen(ort, teile);
    ort.querySelectorAll('textarea.wb-ui').forEach(wachsen);
  }

  function termineAm(t) {
    if (t.samstag) return W.samstag.termine;
    return W.termine.filter(x => x.datum <= t.datum && (x.bis || x.datum) >= t.datum);
  }

  function tag(t) {
    const kopf = el('div', { class: 'wb-tk' + (t.heute ? ' heute' : '') },
      el('b', { text: TAGE_LANG[t.tag] || t.tag }), el('span', { class: 'd', text: ddmm(t.datum) }),
      t.heute ? el('span', { class: 'chip blau', text: 'heute' }) : null,
      t.feiertag ? el('span', { class: 'fei', text: t.feiertag }) : null,
      t.ferien ? el('span', { class: 'chip gelb', text: t.ferien }) : null,
      el('span', { class: 'ter' },
        termineAm(t).map(x => {
          const abo = x.art === 'schule' || x.art === 'abo';
          // 0.49.0: Unterrichtsbesuch oder Beratungsgespraech fuehrt in die Anwaerter-Akte
          return el('button', { type: 'button', class: 'wb-termin ' + x.art, title: x.link ? x.titel + ' – öffnet die Anwärter-Akte' : (abo ? x.quelle + ': ' : '') + x.titel,
            onclick: () => (x.link ? (location.href = x.link) : abo ? A.aboTermin(x) : A.terminBearbeiten(x)) },
          L.symbol(x.link ? 'auge' : x.art === 'schule' ? 'klassen' : x.art === 'abo' ? 'extern' : x.art === 'dienst' ? 'kalender' : 'konto'),
          el('span', { text: (x.beginn ? x.beginn + ' ' : '') + x.titel }));
        }),
        el('button', { type: 'button', class: 'leicht klein wb-plus', 'aria-label': 'Termin am ' + L.tag(t.datum).trim(),
          title: 'Termin an diesem Tag', onclick: () => A.terminBearbeiten(null, t.datum) }, L.symbol('plus'))));
    if (t.frei) {
      return el('section', { class: 'wb-tag' }, kopf, el('div', { class: 'wb-ferien', text: (t.ferien || t.feiertag || t.frei) + ' · unterrichtsfrei' }));
    }
    if (t.samstag) return el('section', { class: 'wb-tag' }, kopf);
    const zeilen = [];
    const hier = W.bloecke.filter(b => b.datum === t.datum);
    W.zeilen.forEach(z => {
      const bs = hier.filter(b => b.beginn === z.beginn);
      if (!bs.length && !z.immer) return;
      if (bs.length) bs.forEach(b => zeilen.push(zeileBlock(z, b)));
      else zeilen.push(zeileFrei(t, z));
    });
    return el('section', { class: 'wb-tag', 'aria-label': (TAGE_LANG[t.tag] || t.tag) + ' ' + ddmm(t.datum) }, kopf, zeilen);
  }

  function band(b) {
    if (b.zustand === 'ausfall') return ['aus', '✕ fällt aus', b.grund || ''];
    if (b.zustand === 'vertreten') return ['vtn', 'vertreten', [b.wer ? 'durch ' + b.wer : '', b.thema_weiter ? 'mit deinem Thema' : 'eigener Stoff', b.grund || ''].filter(Boolean).join(' · ')];
    if (b.zustand === 'verschoben') return ['ver', 'verschoben', 'auf ' + stdText(b.ziel.datum, b.ziel.beginn)];
    if (b.art === 'vertretung') return ['vtg', 'Vertretung', [b.wer ? 'für ' + b.wer : '', b.grund || ''].filter(Boolean).join(' · ')];
    if (b.art === 'verschoben') return ['ver', 'verschoben', 'von ' + stdText(b.herkunft.datum, b.herkunft.beginn)];
    if (b.art === 'zusatz') return ['zus', 'Zusatzstunde', b.grund || ''];
    if (b.thema && b.thema.pruefung_id) return ['pr', 'Prüfung', ''];
    return null;
  }

  function istKnopf(b) {
    if (!A.gehalten(b) || !b.thema || b.zustand || !vergangen(b)) return null;
    const text = { ok: '✓ gehalten', mehr: '+ 1 Block mehr', fertig: '✓ Thema fertig' }[b.ist] || '☐ Stunde gehalten';
    return el('button', { type: 'button', class: 'wb-ist ' + (b.ist ? 'ok' : 'offen'), title: 'Stunde abhaken',
      onclick: ev => { ev.stopPropagation(); istMenue(ev.currentTarget, b); } }, text);
  }

  function menueAn(knopf, kopf, punkte) {
    const alt = document.getElementById('wp-menue');
    if (alt) alt.remove();
    const m = el('div', { class: 'wp-menue', id: 'wp-menue', role: 'menu' }, el('div', { class: 'mk', text: kopf }),
      punkte.map(([sym, text, aktion, klasse]) => el('button', { type: 'button', role: 'menuitem', class: klasse || null,
        onclick: () => { m.remove(); aktion(); } }, L.symbol(sym), text)));
    document.body.appendChild(m);
    const r = knopf.getBoundingClientRect();
    const breite = m.offsetWidth || 250;
    m.style.left = Math.max(8, Math.min(r.left + scrollX, document.documentElement.clientWidth + scrollX - breite - 8)) + 'px';
    m.style.top = Math.max(8, Math.min(r.bottom + scrollY + 4, scrollY + innerHeight - m.offsetHeight - 8)) + 'px';
    const erstes = m.querySelector('button');
    if (erstes) erstes.focus();
  }

  function istMenue(knopf, b) {
    const setzen = stand => L.api('POST', '/api/ist', { datum: b.datum, beginn: b.beginn, stand }).then(laden).catch(e => L.meldung(e.message, true));
    const punkte = [['ok', 'wie geplant gehalten', () => setzen('ok')], ['plus', '1 Block mehr gebraucht', () => setzen('mehr')],
      ['haken', 'Thema fertig', () => setzen('fertig')]];
    if (b.ist) punkte.push(['undo', 'Abhaken zurücknehmen', () => setzen(null), 'warnen']);
    menueAn(knopf, 'Stunde gehalten? · ' + A.blockName(b) + ' · ' + stdText(b.datum, b.beginn), punkte);
  }

  function zeileBlock(z, b) {
    const bd = band(b);
    const aus = b.zustand === 'ausfall' || b.zustand === 'verschoben';
    const name = b.klasse ? b.klasse.name : (b.klasse_text || 'Vertretung');
    const leiste = el('button', { type: 'button', class: 's', title: A.gehalten(b) ? 'Stunde öffnen' : 'Aktionen',
      onclick: ev => { ev.stopPropagation(); if (A.gehalten(b)) Stunde.oeffnen(b.datum, b.beginn, laden); else zeigeMenue(ev.currentTarget, b); } },
    el('span', { class: 'bl' }, el('b', { text: z.stunden }), el('span', { text: z.unter })),
    el('span', { class: 'kl' }, el('span', { class: 'n', text: name }),
      b.gruppe ? el('span', { class: 'chip', text: b.gruppe.name }) : null,
      b.thema && b.thema.lernfeld ? el('span', { class: 'chip', text: b.thema.lernfeld }) : null,
      b.woche && b.woche !== 'alle' ? el('span', { class: 'chip', title: 'nur in ' + b.woche + '-Wochen', text: b.woche }) : null));
    const t = b.thema;
    const themaText = t ? t.titel + (t.ls ? ' · ' + t.ls : '') + (t.von > 1 ? ' · ' + t.teil + '/' + t.von : '') : '';
    const th = el('div', { class: 'th', title: [bd ? bd[1] + (bd[2] ? ' ' + bd[2] : '') : '', themaText].filter(Boolean).join(' · ') || null },
      bd ? el('span', { class: 'band b-' + bd[0], text: bd[1] }) : null,
      bd && bd[2] ? el('span', { class: 'info', text: bd[2] }) : null,
      b.jetzt ? el('span', { class: 'jetzt' }, L.symbol('jetzt'), 'jetzt') : null,
      istKnopf(b),
      t ? el('b', { text: t.titel }) : null,
      t && t.ls ? el('span', { text: t.ls }) : null,
      t && t.von > 1 ? el('span', { class: 'mono', text: t.teil + '/' + t.von }) : null,
      t && t.nachholen && t.nachholen.length ? el('span', { class: 'nach', text: 'holt nach: ' + t.nachholen.map(n => n.ls || n.thema).join(', ') }) : null);
    let inhalt;
    if (b.zustand === 'ausfall') inhalt = el('div', { class: 'ui wb-hinweis', text: t ? 'Thema rückt in die nächste Stunde der Klasse' : 'Die Stunde fällt aus.' });
    else if (b.zustand === 'verschoben') inhalt = el('div', { class: 'ui wb-hinweis leise', text: 'Die Stunde findet ' + stdText(b.ziel.datum, b.ziel.beginn) + ' statt.' });
    else if (!b.inhalt_bearbeitbar) inhalt = el('div', { class: 'ui wb-hinweis leise', text: 'Die Vertretung bringt eigenen Stoff mit.' });
    else inhalt = inhaltFeld(b);
    const mehr = el('button', { type: 'button', class: 'leicht klein wb-mehr', 'aria-label': 'Aktionen für ' + name + ' ' + stdText(b.datum, b.beginn), 'aria-haspopup': 'menu',
      onclick: ev => { ev.stopPropagation(); zeigeMenue(ev.currentTarget, b); } }, L.symbol('mehr'));
    const zeile = el('div', { class: 'wb-z' + (aus ? ' aus' : '') + (b.jetzt ? ' jetzt' : ''), style: '--kl:' + farbe(b.klasse) },
      leiste, el('div', { class: 'i' }, th, inhalt, mehr),
      el('div', { class: 'm' }, b.merker.map(m => merkerKnopf(m, b.datum, b.beginn, b.klasse ? b.klasse.id : null)),
        aus ? null : merkerFeld(b.datum, b.beginn, b.klasse ? b.klasse.id : null)));
    zeile.addEventListener('contextmenu', ev => { if (ev.target.closest('textarea, input')) return; ev.preventDefault(); zeigeMenue(mehr, b, ev); });
    return zeile;
  }

  function zeigeMenue(knopf, b, ev) {
    const r = knopf.getBoundingClientRect();
    A.menue(ev ? ev.pageX : r.right + scrollX - 240, ev ? ev.pageY : r.bottom + scrollY + 4, b);
  }

  function zeileFrei(t, z) {
    const merker = W.merker.filter(m => m.datum === t.datum && m.beginn === z.beginn);
    const frei = el('button', { type: 'button', class: 'i frei-knopf', title: 'Zusatzstunde, Vertretung oder Termin',
      onclick: ev => { ev.stopPropagation(); A.menueFrei(ev.pageX || 0, ev.pageY || 0, t, z); } }, 'frei · ' + z.unter);
    return el('div', { class: 'wb-z frei' },
      el('div', { class: 's' }, el('span', { class: 'bl' }, el('b', { text: z.stunden }))),
      frei,
      el('div', { class: 'm' }, merker.map(m => merkerKnopf({ id: m.id, text: m.titel }, t.datum, z.beginn, m.klasse_id)),
        merkerFeld(t.datum, z.beginn, null)));
  }

  // --- Unterrichtsinhalt direkt in der Zeile ---

  function wachsen(feld) {
    feld.style.height = 'auto';
    feld.style.height = feld.scrollHeight + 2 + 'px';
  }

  function inhaltFeld(b) {
    const feld = el('textarea', { class: 'ui wb-ui', rows: 1, maxlength: 2000, placeholder: 'Unterrichtsinhalt eintragen …',
      'aria-label': 'Unterrichtsinhalt ' + A.blockName(b) + ' ' + stdText(b.datum, b.beginn) });
    feld.value = b.inhalt || '';
    const speichern = async () => {
      const wert = feld.value.trim();
      if (wert === (b.inhalt || '')) return;
      const daten = { datum: b.datum, beginn: b.beginn, inhalt: wert };
      if (b.art === 'vertretung') daten.aenderung_id = b.aenderung_id;
      feld.classList.remove('gespeichert');
      try {
        const r = await L.api('POST', '/api/wochenblatt/inhalt', daten);
        b.inhalt = r.inhalt;
        feld.classList.add('gespeichert');
        setTimeout(() => feld.classList.remove('gespeichert'), 1600);
      } catch (e) {
        L.meldung(e.message, true);
      }
    };
    // speichert beim Verlassen, beim Springen mit Tab und nach kurzer Tipp-Pause (falls der Tab geschlossen wird)
    let beiFokus = feld.value;
    let pause = null;
    const sichern = () => { clearTimeout(pause); laufend = laufend.then(speichern); };
    feld.addEventListener('focus', () => { beiFokus = feld.value; });
    feld.addEventListener('input', () => { wachsen(feld); clearTimeout(pause); pause = setTimeout(sichern, 1500); });
    feld.addEventListener('blur', sichern);
    feld.addEventListener('keydown', ev => {
      if (ev.key === 'Escape') {   // letzte Aenderung im Feld verwerfen
        ev.preventDefault();
        ev.stopPropagation();
        feld.value = beiFokus;
        wachsen(feld);
        sichern();
        feld.blur();
      } else if (ev.key === 'Tab') {   // von Stunde zu Stunde
        const alle = [...ort.querySelectorAll('textarea.wb-ui')];
        const ziel = alle[alle.indexOf(feld) + (ev.shiftKey ? -1 : 1)];
        if (ziel) { ev.preventDefault(); sichern(); ziel.focus(); }
      }
    });
    return feld;
  }

  // --- Merker (schmale Spalte) ---

  function merkerKnopf(m, datum, beginn, klasseId) {
    return el('button', { type: 'button', class: 'mk', title: 'Merker ändern oder entfernen',
      onclick: ev => { ev.stopPropagation(); merkerBearbeiten(m, datum, beginn, klasseId); } }, m.text);
  }

  function merkerFeld(datum, beginn, klasseId) {
    const feld = el('input', { class: 'wb-mfeld', maxlength: 200, placeholder: '+ zu merken', 'aria-label': 'Neuer Merker ' + stdText(datum, beginn) });
    // Enter speichert, danach zeichnet laden() neu; dabei verliert das Feld den Fokus und "blur" feuert ein
    // zweites Mal mit demselben Text. Der Schalter verhindert, dass der Merker doppelt angelegt wird.
    let laeuft = false;
    const anlegen = async () => {
      const text = feld.value.trim();
      if (!text || laeuft) return;
      laeuft = true;
      feld.disabled = true;
      try {
        await L.api('POST', '/api/termin', { art: 'merker', titel: text, datum, beginn, klasse_id: klasseId });
        feld.value = '';
        await laden();
      } catch (e) {
        laeuft = false;
        feld.disabled = false;
        L.meldung(e.message, true);
      }
    };
    feld.addEventListener('keydown', ev => {
      if (ev.key === 'Enter') { ev.preventDefault(); anlegen(); }
      if (ev.key === 'Escape') { feld.value = ''; feld.blur(); }
    });
    feld.addEventListener('blur', () => { if (feld.value.trim()) anlegen(); });
    return feld;
  }

  async function merkerBearbeiten(m, datum, beginn, klasseId) {
    const text = el('textarea', { maxlength: 200, rows: 3 });
    text.value = m.text;
    const ok = await L.dialog({
      titel: 'Merker', knopf: 'Speichern',
      weitere: [{ text: 'Entfernen', klasse: 'warnen', speichern: () => L.api('POST', '/api/termin/' + m.id + '/loeschen', {}) }],
      inhalt: el('div', { class: 'stapel', style: 'gap:10px' }, el('p', { class: 'klein leise', text: L.tag(datum, true) + ' · ' + stdText(datum, beginn) }),
        L.feld('Woran willst du denken?', text)),
      speichern: () => L.api('POST', '/api/termin/' + m.id, { art: 'merker', titel: text.value, datum, beginn, klasse_id: klasseId }),
    });
    if (ok) await laden();
  }

  function legende() {
    const benutzt = {};
    W.bloecke.forEach(b => { if (b.klasse) benutzt[b.klasse.id] = b.klasse; });
    return el('div', { class: 'legende' },
      Object.values(benutzt).sort((a, b) => a.name.localeCompare(b.name)).map(k =>
        el('span', {}, el('i', { class: 'farbe', style: 'background:' + farbe(k) }), k.name)),
      [['aus', '✕ fällt aus'], ['vtn', 'vertreten'], ['vtg', 'Vertretung'], ['ver', 'verschoben'], ['zus', 'Zusatzstunde'], ['pr', 'Prüfung']].map(([k, t]) =>
        el('span', {}, el('span', { class: 'band b-' + k, text: t }))),
      el('span', {}, el('span', { class: 'mk-l', text: 'Merker' })));
  }

  // aus dem Halbjahresplan: die Woche dieses Tages zeigen
  function springen(tag) {
    montag = tag;
    if (location.hash === '#woche') zeigen(ort).catch(e => L.meldung(e.message, true));
    else location.hash = '#woche';
  }

  return { zeigen, springen };
})();
