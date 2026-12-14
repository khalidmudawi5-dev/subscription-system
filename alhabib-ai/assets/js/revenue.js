/* ALHABIB AI — Revenue Growth Opportunities + Financial Impact Simulator */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA;
  const t = App.t;
  const LS_SIM = 'alhabib.sim.v1';
  let sim = load();
  let simChart = null;

  function load() {
    try { return Object.assign({}, D.simulatorDefaults, JSON.parse(localStorage.getItem(LS_SIM) || '{}')); }
    catch (e) { return Object.assign({}, D.simulatorDefaults); }
  }
  function save() { try { localStorage.setItem(LS_SIM, JSON.stringify(sim)); } catch (e) { /* noop */ } }

  /** pure calculation — exported for tests and reports */
  function compute(s) {
    const missed = s.appointments * s.noShow / 100;
    const newRate = s.noShow * (1 - s.improvement / 100);
    const avoided = missed - s.appointments * newRate / 100;   // no-shows avoided
    const recovered = avoided * (s.refillRate / 100);          // realised extra visits
    const monthly = recovered * s.visitValue;
    return {
      missed, newRate, recovered, monthly, annual: monthly * 12,
      lostNow: missed * s.visitValue,
      lostAfter: (missed - recovered) * s.visitValue
    };
  }

  const SLIDERS = [
    { k: 'appointments', label: 'sim_appts', min: 500, max: 30000, step: 100 },
    { k: 'noShow', label: 'sim_noshow', min: 1, max: 40, step: 0.5 },
    { k: 'visitValue', label: 'sim_value', min: 100, max: 3000, step: 10 },
    { k: 'improvement', label: 'sim_improve', min: 0, max: 80, step: 1 },
    { k: 'refillRate', label: 'sim_refill', min: 0, max: 100, step: 5 }
  ];

  function outputs() {
    const r = compute(sim), f = App.fmt;
    return `<div class="sim-out">
      <div class="o"><span>${t('sim_missed')}</span><b>${f.num(r.missed)}</b></div>
      <div class="o"><span>${t('sim_newRate')}</span><b>${f.num(r.newRate, 1)}%</b></div>
      <div class="o"><span>${t('sim_recovered')}</span><b>${f.num(r.recovered)}</b></div>
      <div class="o"><span>${t('sim_monthly')}</span><b>${f.money(r.monthly)}</b></div>
      <div class="o hero" style="grid-column:1/-1"><span>${t('sim_annual')} — DEMO</span><b>${f.money(r.annual)}</b></div>
    </div>`;
  }

  function updateSim() {
    document.getElementById('sim-out').innerHTML = outputs();
    const r = compute(sim);
    if (simChart) {
      simChart.data.datasets[0].data = [Math.round(r.lostNow), Math.round(r.lostAfter)];
      simChart.update();
    }
    save();
  }

  App.pages.revenue = {
    compute,
    render() {
      const opps = D.opportunities.slice().sort((a, b) => (b.impact * 2 + b.ease) - (a.impact * 2 + a.ease));
      const cards = opps.map(o => `<article class="opp">
        <div class="opp-head"><span class="ic">${App.icon(o.icon)}</span><strong>${App.L(o)}</strong>${App.ui.badge(o.priority)}</div>
        <p>${App.esc(App.L(o, 'desc'))}</p>
        <div class="meta">
          <span>${t('problem')}</span><span>${App.esc(App.L(o, 'problem'))}</span>
          <span>${t('impact')}</span><span>${App.ui.dots(o.impact)} ${App.esc(App.L(o, 'value'))}</span>
          <span>${t('ease')}</span><span>${App.ui.dots(o.ease)}</span>
          <span>${t('kpi')}</span><span>${App.esc(App.L(o, 'kpi'))}</span>
        </div></article>`).join('');

      const sliders = SLIDERS.map(s => `<div class="slider">
          <label for="s-${s.k}"><span>${t(s.label)}</span><output id="o-${s.k}" class="num">${App.fmt.num(sim[s.k], s.step < 1 ? 1 : 0)}</output></label>
          <input type="range" id="s-${s.k}" data-k="${s.k}" min="${s.min}" max="${s.max}" step="${s.step}" value="${sim[s.k]}">
        </div>`).join('');

      const simulator = `<div class="notice warn" style="margin-bottom:14px">${App.icon('flask-conical')}<span>${t('sim_disclaimer')}</span></div>
        <div class="sim">
          <div>${sliders}<button class="btn secondary" id="sim-reset" type="button">${App.icon('rotate-ccw')}${t('sim_reset')}</button></div>
          <div><div id="sim-out" aria-live="polite">${outputs()}</div>
            <div class="chart-wrap" style="height:220px"><canvas id="r-sim" role="img" aria-label="${App.esc(t('sim_chart'))}"></canvas></div>
            <p class="card-note" style="margin-top:8px">${t('sim_chart')}</p></div>
        </div>`;

      return `${App.ui.pageHeader('rev_title', 'rev_sub')}
        ${App.ui.card(t('finder_title'), `<div class="opp-grid">${cards}</div>`, { icon: 'radar' })}
        <div class="grid wide-left">
          ${App.ui.card(t('sim_title'), simulator, { icon: 'calculator' })}
          ${App.ui.chart('r-matrix', t('matrix_title'), { icon: 'scatter-chart', h: 380 })}
        </div>`;
    },
    mount(root) {
      const C = App.colors, O = D.opportunities;
      App.makeChart('r-matrix', {
        type: 'bubble',
        data: { datasets: [{
          label: t('finder_title'),
          data: O.map((o, i) => ({ x: o.ease + (O.slice(0, i).some(p => p.ease === o.ease && p.impact === o.impact) ? 0.25 : 0), y: o.impact, r: 8 + (o.priority === 'high' ? 8 : o.priority === 'medium' ? 4 : 0), name: App.L(o) })),
          backgroundColor: C.series[0] + 'b3', borderColor: C.surface, borderWidth: 2, hoverBorderColor: C.navy
        }] },
        options: {
          plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => `${c.raw.name} — ${t('impact')} ${c.raw.y}/5 · ${t('ease')} ${Math.floor(c.raw.x)}/5` } } },
          scales: { x: { type: 'linear', min: 0, max: 6, title: { display: true, text: t('ease') }, ticks: { stepSize: 1, callback: v => (v >= 1 && v <= 5) ? v : '' } },
                    y: { min: 0, max: 6, title: { display: true, text: t('impact') }, ticks: { stepSize: 1, callback: v => (v >= 1 && v <= 5) ? v : '' } } }
        }
      }, { headers: [t('finder_title'), t('impact'), t('ease'), t('priority')], rows: O.map(o => [App.L(o), o.impact, o.ease, t(o.priority)]) });

      const r = compute(sim);
      simChart = App.makeChart('r-sim', {
        type: 'bar',
        data: { labels: [t('current'), t('afterImprove')], datasets: [App.ds.bar(t('lostRevenue'), [Math.round(r.lostNow), Math.round(r.lostAfter)], [C.series[5], C.series[0]], { maxBarThickness: 60 })] },
        options: { plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => App.fmt.money(c.raw) } } }, scales: { x: { grid: { display: false } }, y: { beginAtZero: true, ticks: { callback: v => App.fmt.num(v / 1000) + 'K' } } } }
      });

      root.querySelectorAll('input[type=range]').forEach(inp => inp.addEventListener('input', () => {
        const k = inp.dataset.k; sim[k] = Number(inp.value);
        const step = SLIDERS.find(s => s.k === k).step;
        document.getElementById('o-' + k).textContent = App.fmt.num(sim[k], step < 1 ? 1 : 0);
        updateSim();
      }));
      document.getElementById('sim-reset').addEventListener('click', () => {
        sim = Object.assign({}, D.simulatorDefaults);
        SLIDERS.forEach(s => { document.getElementById('s-' + s.k).value = sim[s.k]; document.getElementById('o-' + s.k).textContent = App.fmt.num(sim[s.k], s.step < 1 ? 1 : 0); });
        updateSim();
      });
    },
    destroy() { simChart = null; },
    reset() { sim = Object.assign({}, D.simulatorDefaults); try { localStorage.removeItem(LS_SIM); } catch (e) { /* noop */ } },
    current() { return { inputs: Object.assign({}, sim), result: compute(sim) }; }
  };
})(window);
