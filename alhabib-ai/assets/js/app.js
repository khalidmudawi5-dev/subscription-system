/* =====================================================================
   ALHABIB AI — Application core
   i18n · router · global filters · UI helpers · chart helpers
   ===================================================================== */
(function (global) {
  'use strict';
  const D = global.ALHABIB_DATA;
  const LS_LANG = 'alhabib.lang';
  const LS_BANNER = 'alhabib.bannerHidden';
  const LS_THEME = 'alhabib.theme';

  const App = {
    lang: 'ar',
    state: { period: 12, dept: 'all' },
    pages: {},
    charts: [],
    current: null,
    theme: 'medical',
    colors: null // read from the active theme's CSS tokens (see readColors)
  };

  /* ---------------- themes ---------------- */
  // Visual themes for the portal. Tokens live in assets/css/themes.css; the
  // swatches below only draw the previews in the picker.
  App.THEMES = [
    { id: 'medical',   ar: 'تيل طبي',        en: 'Medical Teal',   dAr: 'الهوية الافتراضية: تيل هادئ وكحلي', dEn: 'Default: calm teal with deep navy', sw: ['#0f2a47', '#0b8a8f', '#f4f7f9'] },
    { id: 'executive', ar: 'أزرق تنفيذي',     en: 'Executive Blue', dAr: 'أزرق ملكي وقائمة فاتحة بأسلوب DS Pro', dEn: 'Royal blue, light sidebar (DS Pro style)', sw: ['#ffffff', '#1d4ed8', '#f3f6fb'] },
    { id: 'emerald',   ar: 'زمردي عصري',     en: 'Emerald',        dAr: 'أخضر زمردي نظيف', dEn: 'Clean emerald green', sw: ['#0b3d2e', '#0e8a63', '#f4f8f6'] },
    { id: 'saudi',     ar: 'السعودي البيج',   en: 'Saudi Beige',    dAr: 'بيج هادئ مع أخضر وذهبي', dEn: 'Calm beige with green and gold', sw: ['#3b2f1c', '#1f6b4f', '#f7f3ea'] },
    { id: 'digital',   ar: 'بنفسجي رقمي',    en: 'Digital Purple', dAr: 'بنفسجي ومرجاني بأسلوب رقمي', dEn: 'Purple and coral, digital style', sw: ['#2a1457', '#6d28d9', '#f6f4fb'] },
    { id: 'midnight',  ar: 'ليلي داكن',       en: 'Midnight',       dAr: 'واجهة داكنة مريحة للعين', dEn: 'Dark, easy on the eyes', sw: ['#070c16', '#19b3b6', '#131c2b'] }
  ];

  function readColors() {
    const cs = getComputedStyle(document.documentElement);
    const v = (n) => cs.getPropertyValue(n).trim();
    return {
      series: [1, 2, 3, 4, 5, 6].map(i => v('--chart-' + i)),
      primary: v('--primary'), navy: v('--chart-strong'), green: v('--good'), orange: v('--warn'), red: v('--bad'),
      gray: v('--chart-ref'), neutral: v('--chart-neutral'), grid: v('--chart-grid'), muted: v('--chart-text'),
      surface: v('--surface'), tooltip: v('--tooltip')
    };
  }

  /* Provisional mark (not an official logo). Inline SVG so its colors follow the theme tokens. */
  let logoSeq = 0;
  App.logo = function (size) {
    const id = 'lg' + (++logoSeq);
    return `<svg class="logo-mark" width="${size || 36}" height="${size || 36}" viewBox="0 0 64 64" aria-hidden="true" focusable="false">
      <defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" style="stop-color:var(--logo-a)"/><stop offset="1" style="stop-color:var(--logo-b)"/></linearGradient></defs>
      <rect width="64" height="64" rx="16" fill="url(#${id})"/>
      <path d="M26 16h12v10h10v12H38v10H26V38H16V26h10z" style="fill:var(--logo-cross)" opacity=".95"/>
      <path d="M18 33h8l3-6 5 12 3-6h9" fill="none" style="stroke:var(--logo-pulse)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  };
  /* favicon follows the theme too (resolved colors: a favicon cannot read CSS variables) */
  function updateFavicon() {
    const cs = getComputedStyle(document.documentElement), v = (n) => cs.getPropertyValue(n).trim();
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${v('--logo-a')}"/><stop offset="1" stop-color="${v('--logo-b')}"/></linearGradient></defs><rect width="64" height="64" rx="16" fill="url(#g)"/><path d="M26 16h12v10h10v12H38v10H26V38H16V26h10z" fill="${v('--logo-cross')}"/><path d="M18 33h8l3-6 5 12 3-6h9" fill="none" stroke="${v('--logo-pulse')}" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    let link = document.querySelector('link[rel="icon"]');
    if (!link) { link = document.createElement('link'); link.rel = 'icon'; document.head.appendChild(link); }
    link.type = 'image/svg+xml';
    link.href = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
  }

  App.themeSwatch = (th) => `<span class="swatch" aria-hidden="true">${th.sw.map(c => `<i style="background:${c}"></i>`).join('')}</span>`;

  App.setTheme = function (id) {
    if (!App.THEMES.some(x => x.id === id)) id = 'medical';
    App.theme = id;
    document.documentElement.setAttribute('data-theme', id);
    try { localStorage.setItem(LS_THEME, id); } catch (e) { /* noop */ }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', getComputedStyle(document.documentElement).getPropertyValue('--primary').trim());
    App.chartDefaults();
    updateFavicon();
    renderThemeMenu();
    if (App.current) route(true);
  };

  function renderThemeMenu() {
    const menu = document.getElementById('theme-menu');
    if (!menu) return;
    menu.innerHTML = `<div class="theme-menu-title">${App.t('themeTitle')}</div>` + App.THEMES.map(th => `
      <button class="theme-opt" type="button" role="menuitemradio" aria-checked="${th.id === App.theme}" data-theme-id="${th.id}">
        ${App.themeSwatch(th)}<span class="meta"><b>${App.L(th)}</b><small>${App.L(th, 'd')}</small></span>${App.icon('check', 'check')}
      </button>`).join('');
    App.refreshIcons();
  }

  /* ---------------- i18n ---------------- */
  App.t = function (key, vars) {
    let s = (I18N[App.lang] && I18N[App.lang][key]);
    if (s === undefined) s = (I18N.en[key] !== undefined ? I18N.en[key] : key);
    if (vars && typeof s === 'string') Object.keys(vars).forEach(k => { s = s.split('{' + k + '}').join(vars[k]); });
    return s;
  };
  /** pick localised field: L(obj) → obj.ar/en ; L(obj,'desc') → obj.descAr/descEn */
  App.L = function (obj, field) {
    if (!obj) return '';
    if (!field) return obj[App.lang] !== undefined ? obj[App.lang] : (obj.en || '');
    return obj[field + (App.lang === 'ar' ? 'Ar' : 'En')] || '';
  };
  App.dept = (id) => D.departments.find(d => d.id === id);
  App.deptName = (id) => id ? App.L(App.dept(id) || {}) || App.t('ci_unknown') : App.t('ci_unknown');
  App.cat = (id) => D.categories.find(c => c.id === id);

  /* ---------------- formatting (Western digits in both languages) ---------------- */
  App.fmt = {
    num: (n, d) => Number(n).toLocaleString('en-US', { maximumFractionDigits: d === undefined ? 0 : d, minimumFractionDigits: d || 0 }),
    pct: (n, d) => App.fmt.num(n, d === undefined ? 1 : d) + '%',
    money: (n) => App.lang === 'ar' ? App.fmt.num(Math.round(n)) + ' ر.س' : 'SAR ' + App.fmt.num(Math.round(n)),
    compactMoney: (n) => {
      const v = Math.abs(n) >= 1e6 ? App.fmt.num(n / 1e6, 2) + (App.lang === 'ar' ? ' مليون' : 'M') :
        Math.abs(n) >= 1e3 ? App.fmt.num(n / 1e3, 0) + (App.lang === 'ar' ? ' ألف' : 'K') : App.fmt.num(n);
      return App.lang === 'ar' ? v + ' ر.س' : 'SAR ' + v;
    },
    month: (ym) => {
      const [y, m] = ym.split('-').map(Number);
      return new Date(y, m - 1, 1).toLocaleDateString(App.lang === 'ar' ? 'ar-SA-u-ca-gregory-nu-latn' : 'en-US', { month: 'short', year: '2-digit' });
    },
    date: (iso) => iso ? new Date(iso).toLocaleDateString(App.lang === 'ar' ? 'ar-SA-u-ca-gregory-nu-latn' : 'en-GB', { day: 'numeric', month: 'short', year: 'numeric' }) : '—'
  };

  App.esc = (s) => String(s === undefined || s === null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  App.icon = (name, cls) => `<i data-lucide="${name}" class="${cls || ''}" aria-hidden="true"></i>`;
  App.refreshIcons = () => { if (global.lucide) global.lucide.createIcons({ attrs: { 'stroke-width': 1.75 } }); };

  /* ---------------- UI building blocks ---------------- */
  App.ui = {
    pageHeader(titleKey, subKey, extra) {
      return `<header class="page-head">
        <div><h1>${App.t(titleKey)}</h1><p class="muted">${App.t(subKey)}</p></div>
        <div class="page-head-actions">${extra || ''}<span class="demo-chip" title="${App.esc(App.t('demoBanner'))}">${App.icon('flask-conical')} ${App.t('demoBadge')}</span></div>
      </header>`;
    },
    kpi({ label, value, unit, delta, goodWhenUp, icon, hint, tone }) {
      let d = '';
      if (delta !== undefined && delta !== null && !isNaN(delta)) {
        const up = delta > 0; const good = goodWhenUp ? up : !up;
        const cls = Math.abs(delta) < 0.05 ? 'flat' : good ? 'good' : 'bad';
        d = `<span class="delta ${cls}" title="${App.t('vsPrev')}">${App.icon(up ? 'trending-up' : 'trending-down')} ${up ? '+' : ''}${App.fmt.num(delta, 1)}</span>`;
      }
      return `<article class="kpi-card ${tone || ''}">
        <div class="kpi-top"><span class="kpi-icon">${App.icon(icon || 'activity')}</span><span class="demo-tag">DEMO</span></div>
        <div class="kpi-label">${label}</div>
        <div class="kpi-value">${value}${unit ? `<small>${unit}</small>` : ''}</div>
        <div class="kpi-foot">${d}<span class="muted">${hint || App.t('vsPrev')}</span></div>
      </article>`;
    },
    card(title, body, opts) {
      opts = opts || {};
      return `<section class="card ${opts.cls || ''}" ${opts.id ? `id="${opts.id}"` : ''}>
        ${title ? `<div class="card-head"><h2>${opts.icon ? App.icon(opts.icon) : ''}${title}</h2>${opts.actions || ''}</div>` : ''}
        ${opts.note ? `<p class="card-note">${opts.note}</p>` : ''}
        <div class="card-body">${body}</div>
      </section>`;
    },
    chart(id, title, opts) {
      opts = opts || {};
      const toggle = `<button class="btn-ghost sm" data-toggle-table="${id}" type="button">${App.icon('table-2')}<span>${App.t('viewTable')}</span></button>`;
      return App.ui.card(title, `<div class="chart-wrap" style="height:${opts.h || 280}px"><canvas id="${id}" role="img" aria-label="${App.esc(title)}"></canvas></div><div class="chart-table" id="${id}-table" hidden></div>`,
        { cls: 'chart-card ' + (opts.cls || ''), actions: toggle, note: opts.note, icon: opts.icon });
    },
    badge(priority) {
      return `<span class="badge p-${priority}">${App.icon(priority === 'high' ? 'alert-triangle' : priority === 'medium' ? 'alert-circle' : 'check-circle-2')}${App.t(priority)}</span>`;
    },
    sentiment(s) {
      const ic = s === 'positive' ? 'smile' : s === 'negative' ? 'frown' : 'meh';
      return `<span class="badge s-${s}">${App.icon(ic)}${App.t(s)}</span>`;
    },
    provenance(r) {
      return `<span class="prov" title="${App.esc(App.t('source') + ': ' + r.source)}">
        <span class="badge dt-${r.dataType}">${App.t('dt_' + r.dataType)}</span>
        <span class="badge vs-${r.verification}">${App.t('vs_' + r.verification)}</span></span>`;
    },
    empty(icon, title, hint) {
      return `<div class="empty">${App.icon(icon || 'inbox')}<strong>${title || App.t('noData')}</strong><span>${hint || App.t('noDataHint')}</span></div>`;
    },
    table(headers, rows, opts) {
      opts = opts || {};
      if (!rows.length) return App.ui.empty();
      return `<div class="table-wrap"><table class="tbl ${opts.cls || ''}"><thead><tr>${headers.map(h => `<th>${h}</th>`).join('')}</tr></thead>
        <tbody>${rows.map(r => `<tr>${r.map(c => `<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
    },
    dots(n, max) {
      let s = ''; for (let i = 1; i <= (max || 5); i++) s += `<span class="dot ${i <= n ? 'on' : ''}"></span>`;
      return `<span class="dots" aria-label="${n}/${max || 5}">${s}</span>`;
    },
    insight({ title, evidence, impact, solution, kpi, priority }) {
      return `<div class="insight">
        <div class="insight-head"><strong>${App.esc(title)}</strong>${priority ? App.ui.badge(priority) : ''}</div>
        <dl>
          ${evidence ? `<dt>${App.icon('file-search')}${App.t('evidence')}</dt><dd>${App.esc(evidence)}</dd>` : ''}
          ${impact ? `<dt>${App.icon('zap')}${App.t('impact')}</dt><dd>${App.esc(impact)}</dd>` : ''}
          ${solution ? `<dt>${App.icon('lightbulb')}${App.t('solution')}</dt><dd>${App.esc(solution)}</dd>` : ''}
          ${kpi ? `<dt>${App.icon('target')}${App.t('kpi')}</dt><dd>${App.esc(kpi)}</dd>` : ''}
        </dl></div>`;
    }
  };

  App.toast = function (msg, tone) {
    const host = document.getElementById('toasts');
    const el = document.createElement('div');
    el.className = 'toast ' + (tone || '');
    el.setAttribute('role', 'status');
    el.innerHTML = `${App.icon(tone === 'error' ? 'x-circle' : 'check-circle-2')}<span>${App.esc(msg)}</span>`;
    host.appendChild(el); App.refreshIcons();
    setTimeout(() => el.classList.add('out'), 2800);
    setTimeout(() => el.remove(), 3300);
  };

  /* Downloads: inside the hosted viewer (sandboxed frame) files go through the
     platform "downloads" capability; opened as a local file, a normal link is used. */
  App.inFrame = (() => { try { return window.self !== window.top; } catch (e) { return true; } })();
  App.dl = null;
  if (global.claude && typeof global.claude.use === 'function') {
    try { global.claude.use('downloads').then(d => { App.dl = d; }).catch(() => {}); } catch (e) { /* noop */ }
  }
  App.download = function (filename, content, mime) {
    if (App.dl) {
      return App.dl.save({ filename, data: content }).then(() => App.toast(App.t('dlSaved'))).catch(err => {
        const c = err && err.code;
        if (c === 'declined') return;
        App.toast(c === 'rate_limited' ? App.t('dlBusy') : App.t('dlFailed'), 'error');
      });
    }
    if (App.inFrame) { App.toast(App.t('dlFailed'), 'error'); return Promise.resolve(); }
    const blob = new Blob([content], { type: mime || 'text/csv;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = filename;
    document.body.appendChild(a); a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 100);
    return Promise.resolve();
  };
  /* Print: window.print() works locally; the hosted viewer blocks it, so there we hand the
     viewer a self-contained printable HTML file that opens the print dialog by itself. */
  App.print = function (node, filename) {
    if (!App.inFrame) { window.print(); return; }
    const css = Array.from(document.querySelectorAll('style')).map(s => s.textContent).join('\n');
    const html = '<!DOCTYPE html><html lang="' + App.lang + '" dir="' + (App.lang === 'ar' ? 'rtl' : 'ltr') + '" data-theme="' + App.theme + '"><head><meta charset="utf-8">' +
      '<meta name="viewport" content="width=device-width, initial-scale=1"><title>' + App.esc(filename.replace(/\.html$/, '')) + '</title><style>' + css +
      '\nbody{background:#fff;padding:24px}.report{max-width:980px;margin:0 auto}@media print{body{padding:0}.no-print{display:none!important}}</style></head><body>' +
      '<p class="no-print" style="text-align:center;margin:0 0 16px"><button onclick="window.print()" style="font:inherit;padding:10px 22px;border-radius:10px;border:0;background:#0b7d84;color:#fff;cursor:pointer">' +
      App.esc(App.t('print')) + '</button></p>' + node.outerHTML +
      '<script>window.addEventListener("load",function(){setTimeout(function(){window.print()},400)});<\/script></body></html>';
    App.download(filename, html, 'text/html;charset=utf-8');
  };
  /* PDF: renders the report node to an A4 PDF in the browser (html2canvas + jsPDF, bundled
     locally — no server). Pages break between blocks/rows so text is never cut in half. */
  App.pdf = async function (node, filename) {
    const JsPDF = global.jspdf && global.jspdf.jsPDF;
    if (!JsPDF || !global.html2canvas) { App.toast(App.t('pdfFailed'), 'error'); return; }
    App.toast(App.t('pdfWorking'));
    const W = 900, scale = 2;
    const host = document.createElement('div');
    host.className = 'pdf-host';
    host.dir = document.documentElement.dir;
    host.setAttribute('data-theme', App.theme === 'midnight' ? 'medical' : App.theme);
    host.style.cssText = 'position:absolute;left:-12000px;top:0;width:' + W + 'px;background:#fff;';
    host.appendChild(node.cloneNode(true));
    document.body.appendChild(host);
    try {
      if (document.fonts && document.fonts.ready) await document.fonts.ready;
      // measure break points inside html2canvas's own clone, so they match what is drawn
      let atoms = [], breaks = [];
      const measure = (doc) => {
        const h = doc.querySelector('.pdf-host'); if (!h) return;
        const top = h.getBoundingClientRect().top;
        const px = (v) => Math.round((v - top) * scale);
        atoms = Array.from(h.querySelectorAll('.g-hero, .g-tab, .g-role, .g-src, .g-demo > li, .g-stages > li, .g-note, .kpi-card, tr, li, p, h2, h3, .card-head'))
          .map(el => { const r = el.getBoundingClientRect(); return [px(r.top), px(r.bottom)]; });
        const inside = (y) => atoms.some(([a, b]) => y > a + 1 && y < b - 1);
        breaks = Array.from(h.querySelectorAll('.report > *, .page > *, .card, .card-body > *, .g-tab, .g-role, .g-src, .g-demo > li, .g-stages > li, tr, li, p, h2, h3'))
          .flatMap(el => { const r = el.getBoundingClientRect(); return [px(r.top) - 6, px(r.bottom) + 2]; })
          .filter(y => y > 0 && !inside(y)).sort((a, b) => a - b);
      };
      const canvas = await global.html2canvas(host, { scale, backgroundColor: '#ffffff', logging: false,
        windowWidth: document.documentElement.clientWidth, windowHeight: window.innerHeight, onclone: measure });
      const pdf = new JsPDF({ unit: 'mm', format: 'a4', orientation: 'portrait', compress: true });
      const margin = 10, pw = 210 - 2 * margin, ph = 297 - 2 * margin;
      const pxPerMm = canvas.width / pw, pageH = Math.floor(ph * pxPerMm);
      let y = 0, page = 0;
      while (y < canvas.height - 2) {
        let end = Math.min(y + pageH, canvas.height);
        if (end < canvas.height) {
          const cand = breaks.filter(b => b > y + pageH * 0.35 && b <= end);
          if (cand.length) end = cand[cand.length - 1];
        }
        const h = end - y, part = document.createElement('canvas');
        part.width = canvas.width; part.height = h;
        const ctx = part.getContext('2d');
        ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, part.width, h);
        ctx.drawImage(canvas, 0, y, canvas.width, h, 0, 0, canvas.width, h);
        if (page++) pdf.addPage();
        pdf.addImage(part.toDataURL('image/jpeg', 0.92), 'JPEG', margin, margin, pw, h / pxPerMm);
        pdf.setFontSize(8); pdf.setTextColor(140);
        pdf.text(page + '', 105, 292, { align: 'center' });
        y = end;
      }
      pdf.setProperties({ title: filename.replace(/\.pdf$/, ''), creator: 'Alhabib demo (DEMO DATA)' });
      await App.download(filename, pdf.output('arraybuffer'), 'application/pdf');
    } catch (e) {
      if (global.console) console.warn(e);
      App.toast(App.t('pdfFailed'), 'error');
    } finally {
      host.remove();
    }
  };
  App.toCSV = function (rows) {
    return '﻿' + rows.map(r => r.map(c => {
      const s = String(c === null || c === undefined ? '' : c);
      return /[",\n;]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    }).join(',')).join('\n');
  };

  /* ---------------- charts ---------------- */
  App.chartDefaults = function () {
    App.colors = readColors();
    if (!global.Chart) return;
    const C = global.Chart;
    C.defaults.font.family = getComputedStyle(document.body).fontFamily;
    C.defaults.font.size = 12.5;
    C.defaults.color = App.colors.muted;
    C.defaults.borderColor = App.colors.grid;
    C.defaults.plugins.legend.labels.usePointStyle = true;
    C.defaults.plugins.legend.labels.boxWidth = 8;
    C.defaults.plugins.legend.labels.boxHeight = 8;
    C.defaults.plugins.tooltip.backgroundColor = App.colors.tooltip;
    C.defaults.plugins.tooltip.padding = 10;
    C.defaults.plugins.tooltip.cornerRadius = 8;
    C.defaults.plugins.tooltip.titleFont = { weight: '600' };
    C.defaults.maintainAspectRatio = false;
    C.defaults.animation.duration = 600;
  };

  /**
   * Create a chart and register it for cleanup.
   * table: {headers:[], rows:[[]]} — accessible table alternative (dataviz: table view)
   */
  App.makeChart = function (id, config, table) {
    const el = document.getElementById(id);
    if (!el || !global.Chart) return null;
    const rtl = App.lang === 'ar';
    config.options = config.options || {};
    const o = config.options;
    o.locale = 'en-US';
    o.plugins = o.plugins || {};
    o.plugins.legend = Object.assign({ position: 'bottom', rtl, align: 'center' }, o.plugins.legend || {});
    o.plugins.tooltip = Object.assign({ rtl, textDirection: rtl ? 'rtl' : 'ltr', intersect: false, mode: config.type === 'line' ? 'index' : 'nearest' }, o.plugins.tooltip || {});
    o.interaction = o.interaction || { intersect: false, mode: config.type === 'line' ? 'index' : 'nearest' };
    if (o.scales) {
      Object.keys(o.scales).forEach(ax => {
        const s = o.scales[ax];
        s.grid = Object.assign({ color: App.colors.grid, drawTicks: false }, s.grid || {});
        s.border = Object.assign({ display: false }, s.border || {});
        s.ticks = Object.assign({ padding: 6 }, s.ticks || {});
        // RTL: reverse the category axis and move value axis to the right
        if (rtl && ax === 'x' && !o.indexAxis && s.type !== 'linear') s.reverse = true;
        if (rtl && ax === 'y' && o.indexAxis !== 'y') s.position = 'right';
        if (rtl && ax === 'x' && o.indexAxis === 'y') s.reverse = true;
        if (rtl && ax === 'y' && o.indexAxis === 'y') s.position = 'right';
      });
    }
    const chart = new global.Chart(el, config);
    App.charts.push(chart);
    if (table) {
      const host = document.getElementById(id + '-table');
      if (host) host.innerHTML = App.ui.table(table.headers, table.rows, { cls: 'compact' });
    }
    return chart;
  };
  App.destroyCharts = function () { App.charts.forEach(c => { try { c.destroy(); } catch (e) { /* noop */ } }); App.charts = []; };

  /* bar/line dataset presets (thin marks, rounded data ends, 2px gaps) */
  App.ds = {
    bar: (label, data, color, extra) => Object.assign({ label, data, backgroundColor: color, borderRadius: 4, borderSkipped: 'start', borderColor: App.colors.surface, borderWidth: 0, maxBarThickness: 26, categoryPercentage: 0.7, barPercentage: 0.9 }, extra || {}),
    line: (label, data, color, extra) => Object.assign({ label, data, borderColor: color, backgroundColor: color, borderWidth: 2, pointRadius: 0, pointHoverRadius: 5, pointHitRadius: 12, tension: 0.35 }, extra || {}),
    area: (label, data, color, extra) => Object.assign(App.ds.line(label, data, color), { fill: true, backgroundColor: color + '1f' }, extra || {})
  };

  /* ---------------- shell / navigation ---------------- */
  const NAV = [
    { group: 'navGroupInsight', items: [
      { id: 'dashboard', icon: 'layout-dashboard' },
      { id: 'voc', icon: 'messages-square' },
      { id: 'experience', icon: 'route' },
      { id: 'operations', icon: 'activity' },
      { id: 'insurance', icon: 'shield-check' }] },
    { group: 'navGroupAction', items: [
      { id: 'revenue', icon: 'trending-up' },
      { id: 'advisor', icon: 'bot' },
      { id: 'assistant', icon: 'message-circle-heart' },
      { id: 'reports', icon: 'file-bar-chart' }] },
    { group: 'navGroupSystem', items: [{ id: 'settings', icon: 'settings' }] }
  ];
  App.NAV = NAV;

  function renderNav() {
    const nav = document.getElementById('nav');
    nav.innerHTML = NAV.map(g => `<div class="nav-group"><div class="nav-group-label">${App.t(g.group)}</div>
      ${g.items.map(it => `<a href="#/${it.id}" class="nav-link" data-page="${it.id}">${App.icon(it.icon)}<span>${App.t('nav_' + it.id)}</span></a>`).join('')}</div>`).join('');
  }

  function renderChrome() {
    const html = document.documentElement;
    html.lang = App.lang;
    html.dir = App.lang === 'ar' ? 'rtl' : 'ltr';
    document.title = App.t('appName') + ' — ' + App.t('appTagline');
    document.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = App.t(el.getAttribute('data-i18n')); });
    document.querySelectorAll('[data-i18n-title]').forEach(el => { el.title = App.t(el.getAttribute('data-i18n-title')); el.setAttribute('aria-label', el.title); });
    // filters
    const per = document.getElementById('f-period');
    per.innerHTML = [3, 6, 12].map(p => `<option value="${p}" ${App.state.period === p ? 'selected' : ''}>${App.t('p' + p)}</option>`).join('');
    const dep = document.getElementById('f-dept');
    dep.innerHTML = `<option value="all">${App.t('allDepts')}</option>` + D.departments.map(d => `<option value="${d.id}" ${App.state.dept === d.id ? 'selected' : ''}>${App.L(d)}</option>`).join('');
    // story strip
    const story = App.t('story');
    renderThemeMenu();
    const mLogo = document.getElementById('m-brand-logo');
    if (mLogo && !mLogo.firstElementChild) mLogo.innerHTML = App.logo(30);
    const brandLogo = document.getElementById('brand-logo');
    if (brandLogo && !brandLogo.firstChild) brandLogo.innerHTML = App.logo(38);
    document.getElementById('story').innerHTML = story.map((s, i) => `<li><span>${i + 1}</span>${s}</li>`).join('');
    renderNav();
    App.refreshIcons();
  }

  App.setLang = function (lang) {
    App.lang = lang === 'en' ? 'en' : 'ar';
    try { localStorage.setItem(LS_LANG, App.lang); } catch (e) { /* noop */ }
    renderChrome();
    route(true);
  };

  /* ---------------- router ---------------- */
  let routeToken = 0;
  function route(immediate) {
    const id = (location.hash.replace(/^#\/?/, '') || 'dashboard').split('?')[0];
    const page = App.pages[id] ? id : 'dashboard';
    if (!App.pages[id] && location.hash) { history.replaceState(null, '', '#/dashboard'); }
    const main = document.getElementById('main');
    const token = ++routeToken;

    if (App.current && App.pages[App.current] && App.pages[App.current].destroy) App.pages[App.current].destroy();
    App.destroyCharts();
    App.current = page;

    document.querySelectorAll('.nav-link').forEach(a => {
      const on = a.dataset.page === (page === 'guide' ? 'settings' : page);
      a.classList.toggle('active', on);
      if (on) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    document.getElementById('filters').hidden = !App.pages[page].usesFilters;
    document.body.classList.remove('nav-open');

    // short skeleton (loading state) for a polished transition
    main.setAttribute('aria-busy', 'true');
    main.innerHTML = `<div class="skeleton-page" aria-label="${App.t('loading')}"><div class="sk sk-title"></div><div class="sk-grid">${'<div class="sk sk-card"></div>'.repeat(4)}</div><div class="sk-grid two"><div class="sk sk-chart"></div><div class="sk sk-chart"></div></div></div>`;
    const draw = () => {
      if (token !== routeToken) return;
      main.innerHTML = `<div class="page page-${page}">${App.pages[page].render()}</div>`;
      App.refreshIcons();
      if (App.pages[page].mount) App.pages[page].mount(main);
      main.removeAttribute('aria-busy');
      bindTableToggles(main);
      main.focus({ preventScroll: true });
      window.scrollTo({ top: 0 });
    };
    if (immediate === true) draw(); else setTimeout(draw, 220);
  }
  App.rerender = () => route(true);

  function bindTableToggles(root) {
    root.querySelectorAll('[data-toggle-table]').forEach(btn => {
      btn.addEventListener('click', () => {
        const id = btn.getAttribute('data-toggle-table');
        const tbl = document.getElementById(id + '-table');
        const wrap = document.getElementById(id).parentElement;
        const show = tbl.hidden;
        tbl.hidden = !show; wrap.hidden = show;
        btn.querySelector('span').textContent = App.t(show ? 'viewChart' : 'viewTable');
        btn.querySelector('svg, i') && (btn.querySelector('svg, i').outerHTML = App.icon(show ? 'bar-chart-3' : 'table-2'));
        App.refreshIcons();
      });
    });
  }

  /* ---------------- init ---------------- */
  App.init = function () {
    try { App.lang = localStorage.getItem(LS_LANG) || 'ar'; } catch (e) { App.lang = 'ar'; }
    let th = 'medical'; try { th = localStorage.getItem(LS_THEME) || 'medical'; } catch (e) { /* noop */ }
    App.theme = App.THEMES.some(x => x.id === th) ? th : 'medical';
    document.documentElement.setAttribute('data-theme', App.theme);
    App.chartDefaults();
    updateFavicon();
    renderChrome();

    document.getElementById('lang-toggle').addEventListener('click', () => App.setLang(App.lang === 'ar' ? 'en' : 'ar'));
    // theme picker
    const tBtn = document.getElementById('theme-btn'), tMenu = document.getElementById('theme-menu');
    const closeMenu = () => { tMenu.hidden = true; tBtn.setAttribute('aria-expanded', 'false'); };
    tBtn.addEventListener('click', (e) => { e.stopPropagation(); const open = tMenu.hidden; tMenu.hidden = !open; tBtn.setAttribute('aria-expanded', String(open)); });
    tMenu.addEventListener('click', (e) => { const b = e.target.closest('[data-theme-id]'); if (b) { App.setTheme(b.dataset.themeId); closeMenu(); tBtn.focus(); } });
    document.addEventListener('click', (e) => { if (!tMenu.hidden && !e.target.closest('.theme-pick')) closeMenu(); });
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeMenu(); });

    document.getElementById('nav-toggle').addEventListener('click', () => document.body.classList.toggle('nav-open'));
    document.getElementById('scrim').addEventListener('click', () => document.body.classList.remove('nav-open'));
    document.getElementById('f-period').addEventListener('change', e => { App.state.period = Number(e.target.value); route(true); });
    document.getElementById('f-dept').addEventListener('change', e => { App.state.dept = e.target.value; route(true); });

    const banner = document.getElementById('demo-banner');
    let hidden = false; try { hidden = sessionStorage.getItem(LS_BANNER) === '1'; } catch (e) { /* noop */ }
    banner.hidden = hidden;
    document.getElementById('banner-close').addEventListener('click', () => {
      banner.hidden = true; try { sessionStorage.setItem(LS_BANNER, '1'); } catch (e) { /* noop */ }
    });

    window.addEventListener('hashchange', () => route());
    document.addEventListener('keydown', e => { if (e.key === 'Escape') document.body.classList.remove('nav-open'); });
    global.ReviewStore.onChange(() => { /* KPIs and charts recompute on next render */ });
    route(true);
  };

  global.App = App;
})(window);
