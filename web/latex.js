'use strict';
// Kleine LaTeX-Vorschau fuer Fragetexte ($$…$$ und \(…\) wie in Moodle/MathJax), ohne fremde Bibliothek.
// Deckt ab, was in Fragen der Berufsschule vorkommt: Brueche, Wurzeln, Hoch-/Tiefstellung, griechische Buchstaben,
// Operatoren, \text{…}. Unbekannte Befehle bleiben sichtbar (\befehl), damit Tippfehler auffallen.
// Ausgabe nutzt die Klassen der Formel-Anzeige (fm-heft, fm-bruch, fm-wurzel).

const Latex = (() => {
  const ZEICHEN = {
    alpha: 'α', beta: 'β', gamma: 'γ', delta: 'δ', epsilon: 'ε', varepsilon: 'ε', zeta: 'ζ', eta: 'η', theta: 'θ', vartheta: 'ϑ',
    iota: 'ι', kappa: 'κ', lambda: 'λ', mu: 'µ', nu: 'ν', xi: 'ξ', pi: 'π', rho: 'ρ', sigma: 'σ', tau: 'τ', upsilon: 'υ', phi: 'ϕ',
    varphi: 'φ', chi: 'χ', psi: 'ψ', omega: 'ω',
    Gamma: 'Γ', Delta: 'Δ', Theta: 'Θ', Lambda: 'Λ', Xi: 'Ξ', Pi: 'Π', Sigma: 'Σ', Phi: 'Φ', Psi: 'Ψ', Omega: 'Ω',
    cdot: '·', times: '×', div: '÷', pm: '±', mp: '∓', le: '≤', leq: '≤', ge: '≥', geq: '≥', neq: '≠', ne: '≠', approx: '≈',
    sim: '∼', equiv: '≡', propto: '∝', infty: '∞', to: '→', rightarrow: '→', leftarrow: '←', Rightarrow: '⇒', Leftarrow: '⇐',
    leftrightarrow: '↔', Leftrightarrow: '⇔', degree: '°', circ: '∘', ldots: '…', cdots: '⋯', dots: '…', sum: '∑', prod: '∏',
    int: '∫', partial: '∂', nabla: '∇', angle: '∠', parallel: '∥', perp: '⊥', cdotp: '·', ast: '∗', bullet: '•', prime: '′',
    lbrace: '{', rbrace: '}', langle: '⟨', rangle: '⟩', vert: '|', Vert: '‖', lvert: '|', rvert: '|', '%': '%', '$': '$', '&': '&',
    '#': '#', '_': '_', '{': '{', '}': '}', ',': ' ', ';': ' ', ':': ' ', ' ': ' ', '!': '', quad: ' ',
    qquad: '  ', euro: '€', checkmark: '✓', Box: '□',
  };
  const FUNKTIONEN = ['sin', 'cos', 'tan', 'cot', 'arcsin', 'arccos', 'arctan', 'sinh', 'cosh', 'tanh', 'ln', 'log', 'lg', 'exp',
    'max', 'min', 'lim', 'det'];
  const OHNE = ['left', 'right', 'big', 'Big', 'bigg', 'Bigg', 'displaystyle', 'textstyle', 'limits', 'nolimits'];
  const TEXT = ['text', 'textrm', 'mathrm', 'textup', 'operatorname', 'mbox', 'textnormal'];
  const OPS = '+−-=<>±·×÷≤≥≠≈→⇒';
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  // Zerlegen in Knoten: {t:'z', s} Zeichen, {t:'g', k:[…]} Gruppe, {t:'c', n} Befehl
  function lesen(s) {
    let i = 0;
    const gruppe = ende => {
      const k = [];
      while (i < s.length) {
        const c = s[i];
        if (c === ende) { i++; return k; }
        if (c === '{') { i++; k.push({ t: 'g', k: gruppe('}') }); continue; }
        if (c === '}') { i++; continue; }
        if (c === '\\') {
          const m = /^\\([A-Za-z]+|.)/.exec(s.slice(i));
          if (!m) { i++; continue; }
          i += m[0].length;
          if (/^[A-Za-z]/.test(m[1])) while (s[i] === ' ') i++;
          k.push({ t: 'c', n: m[1] });
          continue;
        }
        k.push({ t: 'z', s: c });
        i++;
      }
      return k;
    };
    return gruppe(null);
  }

  // Knotenliste -> HTML
  function aus(k, modus) {
    let h = '', i = 0;
    const naechstes = () => {
      while (i < k.length && k[i].t === 'z' && k[i].s === ' ') i++;
      return i < k.length ? k[i++] : null;
    };
    const arg = (m = modus) => { const x = naechstes(); return x ? einzeln(x, m) : ''; };
    const roh = x => (x.t === 'g' ? x.k : [x]);
    const einzeln = (x, m) => (x.t === 'g' ? aus(x.k, m) : aus([x], m));
    while (i < k.length) {
      const x = k[i++];
      if (x.t === 'g') { h += aus(x.k, modus); continue; }
      if (x.t === 'z') {
        const c = x.s;
        if (c === '^' || c === '_') {
          const y = naechstes();
          if (!y) continue;
          const g = roh(y);
          const grad = g.length === 1 && g[0].t === 'c' && g[0].n === 'circ';
          h += grad ? '°' : (c === '^' ? '<sup>' : '<sub>') + einzeln(y, modus) + (c === '^' ? '</sup>' : '</sub>');
          continue;
        }
        if (c === '~') { h += ' '; continue; }
        if (modus === 'text') { h += esc(c); continue; }
        if (c === ' ') continue;
        if (/[A-Za-z]/.test(c)) { h += '<i>' + c + '</i>'; continue; }
        if (c === '-') { h += '<span class="fm-op">−</span>'; continue; }
        if (c === '*') { h += '<span class="fm-op">·</span>'; continue; }
        if (OPS.includes(c)) { h += '<span class="fm-op">' + esc(c) + '</span>'; continue; }
        if (c === ',' && /\d/.test((k[i] || {}).s || '')) { h += ','; continue; }
        h += esc(c);
        continue;
      }
      const n = x.n;
      if (n === 'frac' || n === 'dfrac' || n === 'tfrac') {
        const z = arg(), nn = arg();
        h += '<span class="fm-bruch"><span class="fm-zaehler">' + z + '</span><span class="fm-nenner">' + nn + '</span></span>';
      } else if (n === 'sqrt') {
        let wurzelGrad = '';
        if (k[i] && k[i].t === 'z' && k[i].s === '[') {
          i++;
          const g = [];
          while (i < k.length && !(k[i].t === 'z' && k[i].s === ']')) g.push(k[i++]);
          i++;
          wurzelGrad = '<sup>' + aus(g, modus) + '</sup>';
        }
        h += wurzelGrad + '<span class="fm-wurzel"><span class="fm-wz">√</span><span class="fm-unter">' + arg() + '</span></span>';
      } else if (TEXT.includes(n)) {
        h += '<span class="fr-latex-text">' + arg('text') + '</span>';
      } else if (n === 'mathbf' || n === 'textbf' || n === 'boldsymbol') {
        h += '<b>' + arg() + '</b>';
      } else if (n === 'mathit' || n === 'textit') {
        h += '<i>' + arg('text') + '</i>';
      } else if (n === 'overline' || n === 'bar') {
        h += '<span style="text-decoration:overline">' + arg() + '</span>';
      } else if (n === 'vec') {
        h += '<span class="fr-latex-vec">' + arg() + '</span>';
      } else if (n === 'hat') {
        h += arg() + '̂';
      } else if (n === 'underline') {
        h += '<u>' + arg() + '</u>';
      } else if (n === '\\') {
        h += '<br>';
      } else if (FUNKTIONEN.includes(n)) {
        h += '<span class="fm-f">' + n + '</span>\u2009';
      } else if (OHNE.includes(n)) {
        // \left( usw.: nur die Klammer zaehlt, sie folgt als eigenes Zeichen
      } else if (Object.prototype.hasOwnProperty.call(ZEICHEN, n)) {
        const z = ZEICHEN[n];
        h += OPS.includes(z) ? '<span class="fm-op">' + z + '</span>' : esc(z);
      } else {
        h += '<span class="fm-fehler">\\' + esc(n) + '</span>';
      }
    }
    return h;
  }

  // Eine Formel (ohne $$) -> HTML
  const formel = src => '<span class="fm-heft fr-latex">' + aus(lesen(String(src || '')), 'mathe') + '</span>';

  // HTML-Text: $$…$$ und \(…\) durch gesetzte Formeln ersetzen (Entities in der Formel vorher aufloesen)
  const roh = t => t.replace(/<[^>]*>/g, '').replace(/&nbsp;/g, ' ').replace(/&lt;/g, '<').replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
  const imText = html => String(html || '').replace(/\$\$([\s\S]+?)\$\$|\\\(([\s\S]+?)\\\)/g, (m, a, b) => formel(roh(a ?? b)));
  const hat = html => /\$\$[\s\S]+?\$\$|\\\([\s\S]+?\\\)/.test(String(html || ''));

  return { formel, imText, hat };
})();

if (typeof module !== 'undefined') module.exports = Latex;
