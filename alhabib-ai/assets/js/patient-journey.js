/* ALHABIB AI — Patient Experience Analytics (interactive journey map) */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA;
  const t = App.t;
  let selected = 'waiting';

  const level = (f) => f >= 65 ? 'f-high' : f >= 45 ? 'f-med' : 'f-low';

  function detail(s) {
    const li = (arr) => `<ul>${arr.map(x => `<li>${App.esc(x)}</li>`).join('')}</ul>`;
    return `<div class="stage-metrics">
        <div class="metric-pill"><b class="num">${s.friction}/100</b><span>${t('friction')}</span></div>
        <div class="metric-pill"><b class="num">${s.dropoff}%</b><span>${t('dropoff')}</span></div>
        <div class="metric-pill"><b class="num">${s.sat}%</b><span>${t('stageSat')}</span></div>
        <div class="metric-pill" style="justify-content:center">${App.ui.badge(s.friction >= 65 ? 'high' : s.friction >= 45 ? 'medium' : 'low')}</div>
      </div>
      <div class="stage-detail">
        <div class="box"><h3>${App.icon('alert-triangle')}${t('frictionPoints')}</h3>${li(App.L(s, 'issues'))}</div>
        <div class="box"><h3>${App.icon('clock-alert')}${t('delayCauses')}</h3>${li(App.L(s, 'delays'))}</div>
        <div class="box"><h3>${App.icon('lightbulb')}${t('recommendation')}</h3><p style="font-size:.8rem">${App.esc(App.L(s, 'rec'))}</p></div>
        <div class="box"><h3>${App.icon('target')}${t('measure')}</h3><p style="font-size:.8rem">${App.esc(App.L(s, 'kpi'))}</p></div>
      </div>`;
  }

  App.pages.experience = {
    render() {
      const J = D.journey;
      const hi = J.slice().sort((a, b) => b.friction - a.friction)[0];
      const lo = J.slice().sort((a, b) => b.dropoff - a.dropoff)[0];
      let remaining = 1000; J.forEach(s => { remaining = remaining * (1 - s.dropoff / 100); });
      const avgSat = J.reduce((a, s) => a + s.sat, 0) / J.length;

      const kpis = [
        App.ui.kpi({ label: t('highestFriction'), value: App.L(hi), icon: 'flame', tone: 'warn', hint: hi.friction + '/100' }),
        App.ui.kpi({ label: t('biggestLoss'), value: App.L(lo), icon: 'user-minus', tone: 'warn', hint: lo.dropoff + '% ' + t('dropoff') }),
        App.ui.kpi({ label: t('funnel_title'), value: App.fmt.num(remaining), unit: '/1000', icon: 'filter', hint: t('nav_experience') }),
        App.ui.kpi({ label: t('stageSat'), value: App.fmt.num(avgSat, 1), unit: '%', icon: 'smile', hint: 'Avg' })
      ].join('');

      const map = `<p class="muted" style="font-size:.8rem;margin-bottom:14px">${App.icon('mouse-pointer-click')} ${t('journeyHint')}</p>
        <div class="journey" role="tablist">${J.map(s => `
          <button class="stage ${level(s.friction)} ${s.id === selected ? 'active' : ''}" role="tab" aria-selected="${s.id === selected}" data-stage="${s.id}" type="button">
            <span class="node">${App.icon(s.icon)}</span>
            <span class="nm">${App.L(s)}</span>
            <span class="fr num">${t('friction')}: ${s.friction}</span>
            ${s.dropoff ? `<span class="loss num">−${s.dropoff}%</span>` : '<span class="fr">&nbsp;</span>'}
          </button>`).join('')}</div>
        <div id="stage-detail" role="tabpanel">${detail(J.find(s => s.id === selected))}</div>`;

      return `${App.ui.pageHeader('exp_title', 'exp_sub')}
        <div class="grid kpi-grid four">${kpis}</div>
        ${App.ui.card(t('journeyMap'), map, { icon: 'route' })}
        <div class="grid two">
          ${App.ui.chart('j-fr', t('ch_friction'), { icon: 'bar-chart-3', h: 300 })}
          ${App.ui.chart('j-fun', t('funnel_title'), { icon: 'filter', h: 300 })}
        </div>`;
    },
    mount(root) {
      const J = D.journey, C = App.colors;
      root.querySelectorAll('.stage').forEach(b => b.addEventListener('click', () => {
        selected = b.dataset.stage;
        root.querySelectorAll('.stage').forEach(x => { const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-selected', on); });
        document.getElementById('stage-detail').innerHTML = detail(J.find(s => s.id === selected));
        App.refreshIcons();
      }));

      const labels = J.map(s => App.L(s));
      App.makeChart('j-fr', {
        type: 'bar',
        data: { labels, datasets: [
          App.ds.bar(t('friction'), J.map(s => s.friction), J.map(s => s.friction >= 65 ? C.series[5] : s.friction >= 45 ? C.series[3] : C.series[0])),
          App.ds.line(t('dropoff') + ' %', J.map(s => s.dropoff), C.navy, { type: 'line', pointRadius: 3, tension: 0.2 })
        ] },
        options: { scales: { x: { grid: { display: false } }, y: { beginAtZero: true, max: 100 } } }
      }, { headers: [t('nav_experience'), t('friction'), t('dropoff'), t('stageSat')], rows: J.map(s => [App.L(s), s.friction, s.dropoff + '%', s.sat + '%']) });

      let rem = 1000; const fun = J.map(s => { rem = rem * (1 - s.dropoff / 100); return Math.round(rem); });
      App.makeChart('j-fun', {
        type: 'bar',
        data: { labels, datasets: [App.ds.bar(t('count'), fun, C.series[2])] },
        options: { indexAxis: 'y', plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, max: 1000 }, y: { grid: { display: false } } } }
      }, { headers: [t('nav_experience'), t('count')], rows: J.map((s, i) => [App.L(s), fun[i]]) });
    }
  };
})(window);
