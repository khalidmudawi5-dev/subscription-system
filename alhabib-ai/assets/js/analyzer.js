/* =====================================================================
   ALHABIB AI — Local review analysis engine (rules-based, no external AI)
   + Review store (illustrative samples + user-imported CSV)
   ===================================================================== */
(function (global) {
  'use strict';
  const D = global.ALHABIB_DATA;
  const LS_KEY = 'alhabib.importedReviews.v1';

  /* ---------- text normalisation (Arabic + English) ---------- */
  function norm(s) {
    return String(s || '')
      .toLowerCase()
      .replace(/[ً-ْـ]/g, '')   // tashkeel + tatweel
      .replace(/[أإآ]/g, 'ا')
      .replace(/ى/g, 'ي')
      .replace(/ة/g, 'ه')
      .replace(/[.,!?؟،؛:;()"'«»\-_/]+/g, ' ')
      .replace(/\s+/g, ' ')
      .trim();
  }
  const pad = (s) => ' ' + s + ' ';

  // pre-normalise dictionaries once
  const CATS = D.categories.map(c => ({ id: c.id, kw: c.kw.map(norm) }));
  const POS = D.sentimentLexicon.positive.map(norm);
  const NEG = D.sentimentLexicon.negative.map(norm);
  const EMERG = D.emergencyKw.map(norm);
  const NEGATORS = D.sentimentLexicon.negators.map(norm);
  const PROBLEM_CATS = ['waiting', 'booking', 'insurance', 'reception'];
  const DEPTS = D.departments.map(d => ({ id: d.id, kw: d.kw.map(norm) }));

  function hits(text, list) {
    const t = pad(text);
    const found = [];
    list.forEach(k => {
      if (!k) return;
      // Arabic words often carry prefixes (ال، و، ب)، so substring match; English uses word start
      const isLatin = /^[a-z]/.test(k);
      const ok = isLatin ? new RegExp('(^|[^a-z])' + k.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).test(t) : t.indexOf(k) !== -1;
      if (ok) found.push(k);
    });
    // keep the longest form only (ممتاز ⊂ ممتازه) so one word is not counted twice
    return found.filter(k => !found.some(o => o !== k && o.length > k.length && o.indexOf(k) !== -1));
  }

  /**
   * Analyse one review.
   * @returns {{sentiment:'positive'|'negative'|'neutral', score:number, main:string|null,
   *            categories:Array<{id,score}>, keywords:string[], confidence:number}}
   */
  function analyze(rawText, rating) {
    const text = norm(rawText);
    // contrast clause ("but"/"لكن"): the clause after it usually carries the verdict
    const parts = text.split(/\s(?:لكن|بس|but|however)\s/);
    const tail = parts.length > 1 ? parts[parts.length - 1] : '';

    let pos = hits(text, POS), neg = hits(text, NEG);
    // negation: "غير نظيفة" / "not clean" flips polarity; "لا سيئة ولا ممتازة" cancels out
    const negated = (w) => NEGATORS.some(n => pad(text).indexOf(' ' + n + ' ' + w) !== -1);
    const posN = pos.filter(negated), negN = neg.filter(negated);
    pos = pos.filter(w => posN.indexOf(w) === -1).concat(negN);
    neg = neg.filter(w => negN.indexOf(w) === -1).concat(posN);
    const tailPos = tail ? hits(tail, POS).length : 0, tailNeg = tail ? hits(tail, NEG).length : 0;
    let score = (pos.length - neg.length) + (tailPos - tailNeg) * 0.75;
    if (typeof rating === 'number' && !isNaN(rating) && rating > 0) {
      score += (rating - 3) * 0.9; // star rating, when supplied, is a strong signal
    }
    // complaint signal: operational-problem topics mentioned with no positive words
    if (pos.length === 0) {
      const probHits = CATS.filter(c => PROBLEM_CATS.indexOf(c.id) !== -1).reduce((a, c) => a + hits(text, c.kw).length, 0);
      score -= 0.35 * Math.min(3, probHits);
    }
    const sentiment = score > 0.4 ? 'positive' : score < -0.4 ? 'negative' : 'neutral';

    // categories
    const catScores = CATS.map(c => {
      const h = hits(text, c.kw);
      let s = h.length + (tail ? hits(tail, c.kw).length * 0.5 : 0);
      // a doctor/staff mention in a complaint is often context, not the issue itself
      if (c.id === 'medical' && sentiment === 'negative') s *= 0.6;
      return { id: c.id, score: Math.round(s * 100) / 100, kw: h };
    }).filter(c => c.score > 0).sort((a, b) => b.score - a.score);

    const uniq = Array.from(new Set([].concat(pos, neg, ...catScores.map(c => c.kw))));
    // drop a keyword when a longer found keyword contains it (e.g. استقبال ⊂ الاستقبال)
    const keywords = uniq.filter(k => !uniq.some(o => o !== k && o.length > k.length && o.indexOf(k) !== -1)).slice(0, 10);
    const signal = pos.length + neg.length + catScores.reduce((a, c) => a + c.kw.length, 0);
    const confidence = Math.min(95, 45 + signal * 9);

    return {
      sentiment,
      score: Math.round(score * 100) / 100,
      main: catScores.length ? catScores[0].id : null,
      categories: catScores.map(c => ({ id: c.id, score: c.score })),
      keywords,
      confidence,
      emergency: hits(text, EMERG).length > 0
    };
  }

  function routeDepartment(rawText) {
    const text = norm(rawText);
    let best = null, bestN = 0;
    DEPTS.forEach(d => {
      const n = hits(text, d.kw).length;
      if (n > bestN) { best = d.id; bestN = n; }
    });
    return best;
  }

  function isEmergency(rawText) { return hits(norm(rawText), EMERG).length > 0; }

  /* ---------- CSV ---------- */
  function parseCSV(str) {
    str = String(str).replace(/^﻿/, '');
    const delim = (str.split('\n')[0].match(/;/g) || []).length > (str.split('\n')[0].match(/,/g) || []).length ? ';' : ',';
    const rows = []; let row = [], cell = '', q = false;
    for (let i = 0; i < str.length; i++) {
      const ch = str[i];
      if (q) {
        if (ch === '"') { if (str[i + 1] === '"') { cell += '"'; i++; } else q = false; }
        else cell += ch;
      } else if (ch === '"') q = true;
      else if (ch === delim) { row.push(cell); cell = ''; }
      else if (ch === '\n' || ch === '\r') {
        if (ch === '\r' && str[i + 1] === '\n') i++;
        row.push(cell); rows.push(row); row = []; cell = '';
      } else cell += ch;
    }
    if (cell !== '' || row.length) { row.push(cell); rows.push(row); }
    return rows.filter(r => r.some(c => String(c).trim() !== ''));
  }

  function matchDept(v) {
    if (!v) return null;
    const n = norm(v);
    const d = D.departments.find(x => x.id === n || norm(x.en) === n || norm(x.ar) === n ||
      norm(x.en).indexOf(n) !== -1 || norm(x.ar).indexOf(n) !== -1);
    return d ? d.id : routeDepartment(v);
  }

  function csvToReviews(str, fileName) {
    const rows = parseCSV(str);
    if (rows.length < 2) throw new Error('empty');
    const head = rows[0].map(h => norm(h));
    const col = (names) => head.findIndex(h => names.indexOf(h) !== -1);
    const iText = col(['text', 'review', 'comment', 'feedback', 'التعليق', 'النص', 'المراجعه']);
    if (iText < 0) throw new Error('no text column');
    const iDate = col(['date', 'التاريخ']);
    const iSrc = col(['source', 'المصدر']);
    const iRate = col(['rating', 'stars', 'التقييم']);
    const iDept = col(['department', 'dept', 'القسم']);
    const stamp = Date.now().toString(36);
    return rows.slice(1).map((r, i) => {
      const text = (r[iText] || '').trim();
      if (!text) return null;
      const rating = iRate >= 0 ? parseFloat(r[iRate]) : NaN;
      const date = iDate >= 0 && r[iDate] && !isNaN(Date.parse(r[iDate])) ? new Date(r[iDate]).toISOString().slice(0, 10) : null;
      return {
        id: 'IMP-' + stamp + '-' + (i + 1),
        text: text.slice(0, 2000),
        lang: /[؀-ۿ]/.test(text) ? 'ar' : 'en',
        dept: iDept >= 0 ? matchDept(r[iDept]) : null,
        rating: isNaN(rating) ? null : Math.max(1, Math.min(5, rating)),
        source: (iSrc >= 0 && r[iSrc] ? r[iSrc].trim() : 'CSV: ' + (fileName || 'upload')).slice(0, 120),
        date,
        dataType: D.meta.DATA_TYPES.IMPORTED,
        verification: D.meta.VERIFICATION.UNVERIFIED
      };
    }).filter(Boolean);
  }

  function csvTemplate() {
    return '﻿text,date,source,rating,department\n' +
      '"انتظرت طويلاً في الاستقبال",2026-11-02,Survey export,2,internal\n' +
      '"Great doctor and clean clinic",2026-11-05,Survey export,5,derm\n';
  }

  /* ---------- review store ---------- */
  const cache = new Map();
  let imported = [];
  try { imported = JSON.parse(localStorage.getItem(LS_KEY) || '[]'); } catch (e) { imported = []; }
  const listeners = [];

  function persist() {
    try { localStorage.setItem(LS_KEY, JSON.stringify(imported)); } catch (e) { /* quota: keep in memory */ }
    listeners.forEach(fn => fn());
  }

  const Store = {
    all() { return D.illustrativeReviews.concat(imported); },
    imported() { return imported.slice(); },
    addImported(list) { imported = imported.concat(list); persist(); },
    clearImported() { imported = []; cache.clear(); persist(); },
    onChange(fn) { listeners.push(fn); },
    analysis(r) {
      if (!cache.has(r.id)) cache.set(r.id, analyze(r.text, r.rating));
      return cache.get(r.id);
    },
    /** reviews filtered by period (months back from latest data month) and dept */
    filtered(periodMonths, dept) {
      const end = new Date(2026, 10, 30);
      const start = new Date(end); start.setMonth(start.getMonth() - (periodMonths || 12)); start.setDate(start.getDate() + 1);
      return Store.all().filter(r => {
        if (dept && dept !== 'all' && r.dept && r.dept !== dept) return false;
        if (dept && dept !== 'all' && !r.dept) return false;
        if (r.date) { const d = new Date(r.date); if (d < start || d > end) return r.dataType === 'imported'; }
        return true;
      });
    }
  };

  global.Analyzer = { analyze, routeDepartment, isEmergency, parseCSV, csvToReviews, csvTemplate, norm };
  global.ReviewStore = Store;
})(window);
