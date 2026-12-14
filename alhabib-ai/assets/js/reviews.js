/* ALHABIB AI — Voice of Customer AI */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, I = global.Insights;
  const A = global.Analyzer, Store = global.ReviewStore;
  const t = App.t;
  const view = { src: 'all', sent: 'all', cat: 'all', q: '' };
  let lastAnalysis = null;

  function actionFor(a) {
    if (a.sentiment === 'positive') return t('praiseAction');
    if (!a.main) return t('neutralAction');
    return App.L(App.cat(a.main), 'rec');
  }

  function complaintCards(rs) {
    const list = rs.complaints.filter(c => c.count > 0);
    if (!list.length) return App.ui.empty('inbox');
    return `<div class="complaint-list">${list.map(c => `
      <article class="complaint">
        <div class="complaint-head"><span class="ic">${App.icon(c.cat.icon)}</span><strong>${App.L(c.cat)}</strong>${App.ui.badge(c.priority)}</div>
        <div class="stats">
          <span>${t('ci_occurrences')}: <b>${c.count}</b> (${c.share}%)</span>
          <span>${t('negative')}: <b>${c.negative}</b></span>
          <span>${t('ci_dept')}: <b>${App.deptName(c.topDept)}</b></span>
        </div>
        <p><b>${t('problem')}:</b> ${App.esc(problemText(c))}</p>
        <p><b>${t('impact')}:</b> ${App.esc(App.L(c.cat, 'impact'))}</p>
        <p><b>${t('recommendation')}:</b> ${App.esc(App.L(c.cat, 'rec'))}</p>
        <p><b>${t('kpi')}:</b> ${App.esc(App.L(c.cat, 'kpi'))}</p>
      </article>`).join('')}</div>`;
  }

  function problemText(c) {
    return App.lang === 'ar'
      ? `ملاحظات غير إيجابية متكررة تتعلق بـ«${App.L(c.cat)}» ظهرت في ${c.count} مراجعة.`
      : `Recurring non-positive feedback about "${App.L(c.cat)}" found in ${c.count} reviews.`;
  }

  function reviewRows() {
    const { period, dept } = App.state;
    const q = A.norm(view.q);
    return Store.filtered(period, dept).filter(r => {
      const a = Store.analysis(r);
      if (view.src !== 'all' && r.dataType !== view.src) return false;
      if (view.sent !== 'all' && a.sentiment !== view.sent) return false;
      if (view.cat !== 'all' && !a.categories.some(c => c.id === view.cat)) return false;
      if (q && A.norm(r.text).indexOf(q) === -1) return false;
      return true;
    }).sort((a, b) => String(b.date || '').localeCompare(String(a.date || '')));
  }

  function renderTable() {
    const rows = reviewRows();
    const host = document.getElementById('rev-table');
    if (!host) return;
    host.innerHTML = rows.length ? App.ui.table(
      [t('text'), t('sentiment'), t('category'), t('department'), t('rating'), t('date'), t('source') + ' / ' + t('verification')],
      rows.slice(0, 200).map(r => {
        const a = Store.analysis(r);
        return [
          `<div class="review-text" dir="auto">${App.esc(r.text)}</div>`,
          App.ui.sentiment(a.sentiment),
          a.main ? App.L(App.cat(a.main)) : '—',
          App.deptName(r.dept),
          r.rating ? '★ ' + r.rating : '—',
          `<span class="num">${App.fmt.date(r.date)}</span>`,
          `<div><small class="muted">${App.esc(r.source)}</small><br>${App.ui.provenance(r)}</div>`
        ];
      })) : App.ui.empty('search-x');
    document.getElementById('rev-count').textContent = rows.length + ' ' + t('records');
    App.refreshIcons();
  }

  function renderAnalysis(text, a) {
    const host = document.getElementById('an-result');
    const cats = a.categories.slice(0, 3).map(c => `<span class="chip">${App.icon(App.cat(c.id).icon)}${App.L(App.cat(c.id))}</span>`).join('') || t('noIssue');
    host.innerHTML = `<div class="analysis-result">
      <div class="cell"><span class="lbl">${t('sentiment')}</span>${App.ui.sentiment(a.sentiment)} <small class="muted num">(${a.score > 0 ? '+' : ''}${a.score})</small></div>
      <div class="cell"><span class="lbl">${t('mainTopic')}</span><strong>${a.main ? App.L(App.cat(a.main)) : t('noIssue')}</strong></div>
      <div class="cell"><span class="lbl">${t('issueType')}</span><div class="chips">${cats}</div></div>
      <div class="cell"><span class="lbl">${t('confidence')}</span><strong class="num">${a.confidence}%</strong><div class="meter"><span style="width:${a.confidence}%"></span></div></div>
      <div class="cell full"><span class="lbl">${t('suggestedAction')}</span>${App.esc(actionFor(a))}</div>
      ${a.keywords.length ? `<div class="cell full"><span class="lbl">${t('keywordsFound')}</span><div class="chips">${a.keywords.map(k => `<span class="chip">${App.esc(k)}</span>`).join('')}</div></div>` : ''}
      ${a.emergency ? `<div class="cell full"><div class="notice warn">${App.icon('siren')}<span>${t('as_emergency')}</span></div></div>` : ''}
      <div class="cell full row"><span class="muted" style="font-size:.74rem">${App.icon('cpu')} Rules-Based Local Analysis · v1</span><span class="spacer"></span>
        <button class="btn secondary" id="an-add" type="button">${App.icon('plus')}${t('addToDataset')}</button></div>
    </div>`;
    App.refreshIcons();
    document.getElementById('an-add').addEventListener('click', (e) => {
      Store.addImported([{
        id: 'MAN-' + Date.now().toString(36), text, lang: /[؀-ۿ]/.test(text) ? 'ar' : 'en',
        dept: A.routeDepartment(text), rating: null, source: 'Manual entry (analyzer)', date: new Date().toISOString().slice(0, 10),
        dataType: 'imported', verification: 'unverified'
      }]);
      e.currentTarget.disabled = true;
      e.currentTarget.innerHTML = App.icon('check') + t('added');
      App.refreshIcons();
      App.toast(t('added'));
      refreshData();
    });
  }

  function refreshData() {
    // recompute KPIs, complaint intelligence and charts after data changes
    App.rerender();
  }

  App.pages.voc = {
    usesFilters: true,
    render() {
      const { period, dept } = App.state;
      const rs = I.reviewStats(period, dept);
      const top = rs.complaints.find(c => c.count > 0);
      const f = App.fmt;
      const kpis = [
        App.ui.kpi({ label: t('voc_totalReviews'), value: f.num(rs.total), icon: 'messages-square', hint: rs.importedCount + ' ' + t('src_imported') }),
        App.ui.kpi({ label: t('voc_negShare'), value: f.num(rs.negShare, 1), unit: '%', icon: 'frown', tone: rs.negShare > 35 ? 'warn' : '', hint: t('ch_sentiment') }),
        App.ui.kpi({ label: t('voc_topIssue'), value: top ? App.L(top.cat) : '—', icon: 'alert-triangle', tone: 'warn', hint: top ? top.count + ' ' + t('mentions') : '' }),
        App.ui.kpi({ label: t('voc_avgRating'), value: rs.avgRating !== null ? f.num(rs.avgRating, 1) : '—', unit: '/5', icon: 'star', hint: t('rating') })
      ].join('');

      const analyzer = `<p class="muted" style="font-size:.8rem;margin-bottom:10px">${t('analyzer_hint')}</p>
        <textarea class="input" id="an-text" dir="auto" maxlength="2000" placeholder="${App.esc(t('analyzer_placeholder'))}">${lastAnalysis ? App.esc(lastAnalysis.text) : ''}</textarea>
        <div class="row" style="margin-top:10px"><button class="btn" id="an-btn" type="button">${App.icon('scan-search')}<span>${t('analyze')}</span></button>
        <span class="spacer"></span><span class="muted" style="font-size:.74rem">AR · EN</span></div>
        <div id="an-result" aria-live="polite"></div>`;

      const csv = `<p class="muted" style="font-size:.8rem;margin-bottom:12px">${t('csv_hint')}</p>
        <div class="row">
          <label class="btn file-btn">${App.icon('upload')}<span>${t('csv_choose')}</span><input type="file" id="csv-file" accept=".csv,text/csv"></label>
          <button class="btn secondary" id="csv-tpl" type="button">${App.icon('download')}${t('csv_template')}</button>
          <button class="btn danger" id="csv-clear" type="button" ${Store.imported().length ? '' : 'disabled'}>${App.icon('trash-2')}${t('csv_clear')}</button>
        </div>
        <p class="muted" style="font-size:.76rem;margin-top:10px">${App.icon('database')} ${t('src_imported')}: <b class="num">${Store.imported().length}</b></p>`;

      const themes = rs.keywords.length
        ? `<div class="chips">${rs.keywords.map(k => `<span class="chip lg">${App.esc(k.k)} <small class="num">×${k.n}</small></span>`).join('')}</div>`
        : App.ui.empty('tags');

      const filters = `<div class="toolbar">
        <input class="input" id="rv-q" type="search" placeholder="${App.esc(t('search'))}" value="${App.esc(view.q)}" dir="auto">
        <select class="input" id="rv-src" aria-label="${t('filter_source')}">
          <option value="all">${t('filter_source')}: ${t('filter_all')}</option>
          <option value="illustrative" ${view.src === 'illustrative' ? 'selected' : ''}>${t('src_illustrative')}</option>
          <option value="imported" ${view.src === 'imported' ? 'selected' : ''}>${t('src_imported')}</option></select>
        <select class="input" id="rv-sent" aria-label="${t('sentiment')}">
          <option value="all">${t('sentiment')}: ${t('filter_all')}</option>
          ${['positive', 'neutral', 'negative'].map(s => `<option value="${s}" ${view.sent === s ? 'selected' : ''}>${t(s)}</option>`).join('')}</select>
        <select class="input" id="rv-cat" aria-label="${t('category')}">
          <option value="all">${t('category')}: ${t('filter_all')}</option>
          ${D.categories.map(c => `<option value="${c.id}" ${view.cat === c.id ? 'selected' : ''}>${App.L(c)}</option>`).join('')}</select>
        <span class="muted num" id="rev-count"></span>
      </div><div id="rev-table"></div>`;

      return `${App.ui.pageHeader('voc_title', 'voc_sub')}
        <div class="notice">${App.icon('info')}<span>${t('sourceNotice')}</span></div>
        <div class="grid kpi-grid four" style="margin-top:16px">${kpis}</div>
        <div class="grid two">
          ${App.ui.card(t('analyzer_title'), analyzer, { icon: 'sparkles' })}
          <div class="grid" style="margin:0">
            ${App.ui.card(t('csv_title'), csv, { icon: 'file-spreadsheet' })}
            ${App.ui.card(t('themes_title'), themes, { icon: 'tags' })}
          </div>
        </div>
        <div class="grid two">
          ${App.ui.chart('v-cat', t('ch_complaints'), { icon: 'bar-chart-3', h: 280 })}
          ${App.ui.chart('v-sent', t('ch_sentiment') + ' — ' + t('category'), { icon: 'layers', h: 280 })}
        </div>
        ${App.ui.card(t('ci_title'), complaintCards(rs), { icon: 'brain-circuit' })}
        ${App.ui.card(t('reviews_title'), filters, { icon: 'list' })}`;
    },

    mount() {
      const { period, dept } = App.state;
      const rs = I.reviewStats(period, dept);
      const C = App.colors;

      // charts
      const comp = rs.complaints.filter(c => c.count > 0);
      if (comp.length) {
        App.makeChart('v-cat', {
          type: 'bar',
          data: { labels: comp.map(c => App.L(c.cat)), datasets: [App.ds.bar(t('complaints'), comp.map(c => c.count), C.series[1])] },
          options: { plugins: { legend: { display: false } }, scales: { x: { grid: { display: false } }, y: { beginAtZero: true, ticks: { precision: 0 } } } }
        }, { headers: [t('category'), t('count')], rows: comp.map(c => [App.L(c.cat), c.count]) });
      } else document.getElementById('v-cat').parentElement.innerHTML = App.ui.empty('inbox');

      // sentiment by category (stacked)
      const byCat = D.categories.map(c => ({ c, p: 0, n: 0, u: 0 }));
      rs.reviews.forEach(r => {
        const a = Store.analysis(r);
        if (!a.main) return;
        const row = byCat.find(x => x.c.id === a.main);
        row[a.sentiment === 'positive' ? 'p' : a.sentiment === 'negative' ? 'n' : 'u']++;
      });
      const bc = byCat.filter(x => x.p + x.n + x.u > 0);
      if (bc.length) {
        App.makeChart('v-sent', {
          type: 'bar',
          data: { labels: bc.map(x => App.L(x.c)), datasets: [
            App.ds.bar(t('positive'), bc.map(x => x.p), C.green, { borderWidth: { top: 2 }, borderColor: C.surface }),
            App.ds.bar(t('neutral'), bc.map(x => x.u), C.neutral, { borderWidth: { top: 2 }, borderColor: C.surface }),
            App.ds.bar(t('negative'), bc.map(x => x.n), C.red, { borderWidth: { top: 2 }, borderColor: C.surface })
          ] },
          options: { scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, beginAtZero: true, ticks: { precision: 0 } } } }
        }, { headers: [t('category'), t('positive'), t('neutral'), t('negative')], rows: bc.map(x => [App.L(x.c), x.p, x.u, x.n]) });
      } else document.getElementById('v-sent').parentElement.innerHTML = App.ui.empty('inbox');
      App.refreshIcons();

      renderTable();
      if (lastAnalysis) renderAnalysis(lastAnalysis.text, lastAnalysis.a);

      // analyzer
      const btn = document.getElementById('an-btn');
      btn.addEventListener('click', () => {
        const text = document.getElementById('an-text').value.trim();
        if (!text) { App.toast(t('enterText'), 'error'); return; }
        btn.disabled = true;
        btn.innerHTML = `<span class="spinner"></span><span>${t('analyzing')}</span>`;
        setTimeout(() => {
          const a = A.analyze(text);
          lastAnalysis = { text, a };
          renderAnalysis(text, a);
          btn.disabled = false;
          btn.innerHTML = `${App.icon('scan-search')}<span>${t('analyze')}</span>`;
          App.refreshIcons();
        }, 450);
      });
      document.getElementById('an-text').addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) btn.click(); });

      // CSV
      document.getElementById('csv-file').addEventListener('change', e => {
        const file = e.target.files[0]; if (!file) return;
        const reader = new FileReader();
        reader.onload = () => {
          try {
            const list = A.csvToReviews(reader.result, file.name);
            if (!list.length) throw new Error('empty');
            Store.addImported(list);
            App.toast(t('csv_done', { n: list.length }));
            view.src = 'all';
            refreshData();
          } catch (err) { App.toast(t('csv_error'), 'error'); }
        };
        reader.onerror = () => App.toast(t('csv_error'), 'error');
        reader.readAsText(file, 'UTF-8');
      });
      document.getElementById('csv-tpl').addEventListener('click', () => App.download('alhabib-reviews-template.csv', A.csvTemplate()));
      document.getElementById('csv-clear').addEventListener('click', () => {
        Store.clearImported(); App.toast(t('csv_cleared')); refreshData();
      });

      // table filters
      let deb;
      document.getElementById('rv-q').addEventListener('input', e => { clearTimeout(deb); deb = setTimeout(() => { view.q = e.target.value; renderTable(); }, 180); });
      [['rv-src', 'src'], ['rv-sent', 'sent'], ['rv-cat', 'cat']].forEach(([id, k]) => {
        document.getElementById(id).addEventListener('change', e => { view[k] = e.target.value; renderTable(); });
      });
    }
  };
})(window);
