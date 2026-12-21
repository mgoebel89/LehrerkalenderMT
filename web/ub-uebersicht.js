/* Unterrichtsbesuche — Übersicht: Anwärter-Karten (öffnen die Akte) und der
 * Assistent „Neuer Besuch".
 *
 * Der Assistent speichert erst am Ende, in EINEM Request — auch ein dabei neu
 * angelegter Anwärter entsteht erst dort. Ein Abbruch hinterlässt nichts.
 */
(function () {
  'use strict';
  if (!window.DRS || !window.UB || !window.UBC) return;
  const { el, feld, modal, toast, wizard, postJSON } = DRS;
  const { chipWahl } = UBC;

  let ANWAERTER = window.UB.anwaerter || [];
  const grid = document.getElementById('ubAnwGrid');

  // ── Anwärter-Karten ─────────────────────────────────────────────────

  function zeichneAnwaerter() {
    grid.textContent = '';
    if (!ANWAERTER.length) {
      grid.appendChild(el('p', { class: 'muted' },
        'Noch keine Anwärter. „+ Anwärter" legt jemanden an — oder direkt im Assistenten „+ Besuch".'));
      return;
    }
    ANWAERTER.forEach(function (a) {
      grid.appendChild(el('button', {
        type: 'button', class: 'obj-card' + (a.active ? '' : ' inaktiv'),
        onClick: function () { location.href = '/unterrichtsbesuche/anwaerter/' + a.id; },   // Akte (0.47.0)
      }, [
        el('span', { class: 'obj-card-title' }, a.name),
        el('span', { class: 'obj-card-meta' }, [a.faecher, a.seminar].filter(Boolean).join(' · ') || '—'),
        el('span', { class: 'obj-card-meta' },
          [a.besuche === 1 ? '1 Besuch' : a.besuche + ' Besuche',
            (a.gespraeche || 0) === 1 ? '1 Gespräch' : (a.gespraeche || 0) + ' Gespräche',
            (a.notizen || 0) === 1 ? '1 Notiz' : (a.notizen || 0) + ' Notizen'].join(' · ') + (a.active ? '' : ' · stillgelegt')),
      ]));
    });
  }

  function anwaerterFelder(a) {
    const name = el('input', { type: 'text', value: a.name || '', maxlength: '120' });
    const faecher = el('input', { type: 'text', value: a.faecher || '', placeholder: 'z. B. Mechatronik / Physik' });
    const seminar = el('input', { type: 'text', value: a.seminar || '', placeholder: 'Studienseminar, Fachleiter …' });
    // Notizen stehen seit 0.47.0 in der Akte (eigene, datierte Einträge), nicht mehr als Feld am Anwärter
    return {
      nodes: [feld('Name', name), feld('Fächer', faecher), feld('Seminar', seminar)],
      name: name,
      lies: function () {
        return { name: name.value.trim(), faecher: faecher.value.trim(), seminar: seminar.value.trim() };
      },
    };
  }

  function neuerAnwaerter() {
    const f = anwaerterFelder({});
    modal({
      title: 'Neuer Anwärter',
      body: el('div', {}, f.nodes),
      actions: [
        { label: 'Abbrechen', kind: 'sec', onClick: function (c) { c(); } },
        { label: 'Anlegen', kind: 'primary', onClick: async function (c) {
          const d = f.lies();
          if (!d.name) { toast('Bitte einen Namen eintragen.'); return; }
          try {
            const r = await postJSON('/api/ub/anwaerter', d);
            r.anwaerter.besuche = 0;
            ANWAERTER.push(r.anwaerter);
            ANWAERTER.sort(function (x, y) { return x.name.localeCompare(y.name, 'de'); });
            zeichneAnwaerter();
            c();
            toast('Anwärter angelegt.');
          } catch (e) { toast(e.message); }
        } },
      ],
    });
  }

  // ── Assistent „Neuer Besuch" ────────────────────────────────────────

  function besuchAssistent(vorwahl) {
    const aktive = ANWAERTER.filter(function (a) { return a.active; });
    const ctx = {
      anwaerter_id: vorwahl || (aktive.length === 1 ? aktive[0].id : null),
      neu: !aktive.length,
      neuer: { name: '', faecher: '', seminar: '' },
      datum: window.UB.heute, beginn: '', ende: '', klasse: '', raum: '',
      thema: '', lernziele: '',
      schwerpunkte: [],   // IDs aus dem Katalog der Beratungsschwerpunkte
    };

    function binde(input, key, ziel) {
      const obj = ziel || ctx;
      input.value = obj[key] || '';
      input.addEventListener('input', function () { obj[key] = input.value; });
      return input;
    }

    wizard({
      title: 'Neuer Unterrichtsbesuch',
      ctx: ctx,
      finishLabel: 'Besuch anlegen',
      steps: [
        {
          key: 'anwaerter', label: 'Anwärter',
          render: function (ctx, body) {
            const wahl = el('div', { class: 'ub-wahl' });
            const neuBox = el('div', { style: 'margin-top:1rem' }, [
              feld('Name', binde(el('input', { type: 'text' }), 'name', ctx.neuer)),
              feld('Fächer', binde(el('input', { type: 'text' }), 'faecher', ctx.neuer)),
              feld('Seminar', binde(el('input', { type: 'text' }), 'seminar', ctx.neuer)),
            ]);
            function zeichne() {
              wahl.textContent = '';
              aktive.forEach(function (a) {
                wahl.appendChild(el('button', {
                  type: 'button', class: (!ctx.neu && ctx.anwaerter_id === a.id) ? 'aktiv' : '',
                  onClick: function () { ctx.neu = false; ctx.anwaerter_id = a.id; zeichne(); },
                }, [a.name, el('small', {}, a.faecher || ' ')]));
              });
              wahl.appendChild(el('button', {
                type: 'button', class: ctx.neu ? 'aktiv' : '',
                onClick: function () { ctx.neu = true; zeichne(); },
              }, ['+ Neue Person', el('small', {}, 'wird mit dem Besuch angelegt')]));
              neuBox.style.display = ctx.neu ? 'block' : 'none';
            }
            body.appendChild(el('p', { class: 'muted' }, 'Wen besuchst du?'));
            body.appendChild(wahl);
            body.appendChild(neuBox);
            zeichne();
          },
          validate: function (ctx) {
            if (ctx.neu) return ctx.neuer.name.trim() ? null : 'Bitte den Namen der neuen Person eintragen.';
            return ctx.anwaerter_id ? null : 'Bitte eine Person auswählen.';
          },
        },
        {
          key: 'stunde', label: 'Stunde',
          render: function (ctx, body) {
            const lz = el('textarea', { rows: '3', placeholder: 'Die Lernenden …' });
            body.appendChild(el('div', { class: 'form-2' }, [
              feld('Datum', binde(el('input', { type: 'date' }), 'datum')),
              el('div', { class: 'form-2' }, [
                feld('Beginn', binde(el('input', { type: 'time' }), 'beginn')),
                feld('Ende', binde(el('input', { type: 'time' }), 'ende')),
              ]),
              feld('Klasse', binde(el('input', { type: 'text', placeholder: 'z. B. BSMT 26a' }), 'klasse')),
              feld('Raum', binde(el('input', { type: 'text' }), 'raum')),
            ]));
            body.appendChild(feld('Thema der Stunde', binde(el('input', { type: 'text' }), 'thema')));
            body.appendChild(feld('Lernziele', binde(lz, 'lernziele'), 'Eine Zeile je Ziel.'));
          },
          validate: function (ctx) { return ctx.datum ? null : 'Bitte ein Datum angeben.'; },
        },
        {
          key: 'schwerpunkte', label: 'Schwerpunkte',
          render: function (ctx, body) {
            const katalog = window.UB.schwerpunktKatalog || [];
            body.appendChild(el('p', { class: 'muted' },
              'Welche Beratungsschwerpunkte hat der Anwärter für diese Stunde gewählt? '
              + 'Sie stehen beim Mitschreiben vorne als Knöpfe. Optional.'));
            if (!katalog.length) {
              body.appendChild(el('p', {}, [
                'Noch keine Beratungsschwerpunkte angelegt — das geht in den ',
                el('a', { href: '/unterrichtsbesuche/einstellungen' }, 'Einstellungen'), '.']));
              return;
            }
            body.appendChild(chipWahl(katalog, ctx.schwerpunkte, true,
              function (neu) { ctx.schwerpunkte = neu; }));
          },
        },
      ],
      onFinish: async function (ctx) {
        const daten = {
          datum: ctx.datum, beginn: ctx.beginn, ende: ctx.ende, klasse: ctx.klasse,
          raum: ctx.raum, thema: ctx.thema, lernziele: ctx.lernziele,
          schwerpunkte: ctx.schwerpunkte,
        };
        if (ctx.neu) daten.neuer_anwaerter = ctx.neuer;
        else daten.anwaerter_id = ctx.anwaerter_id;
        const r = await postJSON('/api/ub/besuche', daten);
        location.href = '/unterrichtsbesuche/' + r.id;
      },
    });
  }

  document.getElementById('ubNeuAnw').addEventListener('click', neuerAnwaerter);
  document.getElementById('ubNeuBesuch').addEventListener('click', function () { besuchAssistent(null); });
  zeichneAnwaerter();
  // aus der Anwärter-Akte: „+ Besuch“ öffnet den Assistenten mit dieser Person (0.47.0)
  const fuer = Number(new URLSearchParams(location.search).get('besuch_fuer'));
  if (fuer && ANWAERTER.some(function (a) { return a.id === fuer && a.active; })) {
    history.replaceState(null, '', location.pathname);
    besuchAssistent(fuer);
  }
})();
