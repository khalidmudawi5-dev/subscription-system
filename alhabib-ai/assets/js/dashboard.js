/* ALHABIB AI — Executive Dashboard */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, I = global.Insights;
  const t = App.t;

  App.pages.dashboard = {
    usesFilters: true,
    render() {
      const { period, dept } = App.state;
      const { cur, prev, cmpCur } = I.kpis(period, dept);
      const dlt = (k) => prev && cmpCur ? cmpCur[k] - prev[k] : null;
      const ex = I.executive(period, dept, App.lang);
      const f = App.fmt;

      const kpis = [
        App.ui.kpi({ label: t('kpi_satisfaction'), value: f.num(cur.satisfaction, 1), unit: '/100', delta: dlt('satisfaction'), goodWhenUp: true, icon: 'heart-pulse' }),
        App.ui.kpi({ label: t('kpi_wait'), value: f.num(cur.wait, 1), unit: t('min'), delta: dlt('wait'), goodWhenUp: false, icon: 'hourglass', tone: cur.wait > 30 ? 'warn' : '' }),
        App.ui.kpi({ label: t('kpi_resolution'), value: f.num(cur.resolution, 1), unit: '%', delta: dlt('resolution'), goodWhenUp: true, icon: 'badge-check' }),
        App.ui.kpi({ label: t('kpi_noshow'), value: f.num(cur.noShow, 1), unit: '%', delta: dlt('noShow'), goodWhenUp: false, icon: 'calendar-x', tone: cur.noShow > 10 ? 'warn' : '' }),
        App.ui.kpi({ label: t('kpi_retention'), value: f.num(cur.retention, 1), unit: '%', delta: dlt('retention'), goodWhenUp: true, icon: 'repeat' }),
        App.ui.kpi({ label: t('kpi_opportunity'), value: f.compactMoney(cur.opportunity), icon: 'trending-up', tone: 'accent', hint: t('kpi_opportunity_hint') })
      ].join('');

      const col = (icon, title, inner) => `<div class="insight-col"><h3>${App.icon(icon)}${title}</h3>${inner}</div>`;
      const insights = `<div class="insight-cols">
        ${col('alert-octagon', t('topProblems'), ex.problems.length ? ex.problems.map(App.ui.insight).join('') : App.ui.empty('inbox'))}
        ${col('sparkles', t('topOpps'), ex.opportunities.map(App.ui.insight).join(''))}
        ${col('bot', t('aiRecs'), `<ol class="list-steps">${ex.recs.map((r, i) => `<li><span class="n">${i + 1}</span><span>${App.esc(r)}</span></li>`).join('')}</ol>`)}
        ${col('flag', t('mgmtPriorities'), `<ol class="list-steps">${ex.priorities.map((r, i) => `<li><span class="n">${i + 1}</span><span>${App.esc(r)}</span></li>`).join('')}</ol>`)}
      </div>`;

      const story = `<ol class="story inpage" aria-label="Story">${t('story').map((x, i) => `<li><span>${i + 1}</span>${x}</li>`).join('')}</ol>`;
      return `${App.ui.pageHeader('dash_title', 'dash_sub')}
        ${story}
        <div class="grid kpi-grid">${kpis}</div>
        <div class="grid wide-left">
          ${App.ui.chart('c-sat', t('ch_satTrend'), { icon: 'line-chart' })}
          ${App.ui.chart('c-sent', t('ch_sentiment'), { icon: 'smile', note: t('ch_complaints_note') })}
        </div>
        <div class="grid two">
          ${App.ui.chart('c-comp', t('ch_complaints'), { icon: 'bar-chart-3', note: t('ch_complaints_note'), h: 300 })}
          ${App.ui.chart('c-dept', t('ch_deptPerf'), { icon: 'building-2', h: 300 })}
        </div>
        ${App.ui.chart('c-ops', t('ch_opsTrend'), { icon: 'activity', h: 260 })}
        ${App.ui.card(t('insightsTitle'), insights, { icon: 'brain-circuit', cls: 'insights-card' })}`;
    },

    mount() {
      const { period, dept } = App.state;
      const C = App.colors, f = App.fmt;
      const months = I.monthsWindow(period, 0);
      const labels = months.map(f.month);

      // 1. satisfaction trend
      const sat = I.series(period, dept, 'satisfaction');
      const target = months.map(() => 85);
      App.makeChart('c-sat', {
        type: 'line',
        data: { labels, datasets: [
          App.ds.area(t('kpi_satisfaction'), sat, C.series[0], { pointRadius: 3 }),
          App.ds.line(t('target'), target, C.gray, { borderDash: [5, 5], borderWidth: 1.5 })
        ] },
        options: { scales: { x: { grid: { display: false } }, y: { suggestedMin: 70, suggestedMax: 95 } } }
      }, { headers: [t('date'), t('kpi_satisfaction'), t('target')], rows: labels.map((l, i) => [l, f.num(sat[i], 1), 85]) });

      // 2. sentiment (doughnut) — from reviews
      const rs = I.reviewStats(period, dept);
      const sentEl = document.getElementById('c-sent');
      if (rs.total === 0 && sentEl) {
        sentEl.parentElement.innerHTML = App.ui.empty('message-square-dashed'); App.refreshIcons();
      } else {
        App.makeChart('c-sent', {
          type: 'doughnut',
          data: { labels: [t('positive'), t('neutral'), t('negative')],
            datasets: [{ data: [rs.sentiment.positive, rs.sentiment.neutral, rs.sentiment.negative], backgroundColor: [C.green, C.neutral, C.red], borderColor: C.surface, borderWidth: 2, hoverOffset: 6 }] },
          options: { cutout: '68%', plugins: { legend: { position: 'bottom' } } }
        }, { headers: [t('sentiment'), t('count')], rows: [[t('positive'), rs.sentiment.positive], [t('neutral'), rs.sentiment.neutral], [t('negative'), rs.sentiment.negative]] });
      }

      // 3. complaints by category
      const comp = rs.complaints.filter(c => c.count > 0);
      const compEl = document.getElementById('c-comp');
      if (!comp.length && compEl) { compEl.parentElement.innerHTML = App.ui.empty('inbox'); App.refreshIcons(); }
      else App.makeChart('c-comp', {
        type: 'bar',
        data: { labels: comp.map(c => App.L(c.cat)), datasets: [App.ds.bar(t('complaints'), comp.map(c => c.count), C.series[1])] },
        options: { indexAxis: 'y', plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, ticks: { precision: 0 } }, y: { grid: { display: false } } } }
      }, { headers: [t('category'), t('count'), '%'], rows: comp.map(c => [App.L(c.cat), c.count, c.share + '%']) });

      // 4. department performance
      const dp = I.deptPerformance(period).sort((a, b) => b.satisfaction - a.satisfaction);
      App.makeChart('c-dept', {
        type: 'bar',
        data: { labels: dp.map(d => App.deptName(d.dept)),
          datasets: [App.ds.bar(t('kpi_satisfaction'), dp.map(d => d.satisfaction), dp.map(d => d.dept === dept ? C.navy : dept === 'all' ? C.series[0] : C.neutral))] },
        options: { indexAxis: 'y', plugins: { legend: { display: false } }, scales: { x: { suggestedMin: 60, max: 100 }, y: { grid: { display: false } } } }
      }, { headers: [t('department'), t('kpi_satisfaction'), t('kpi_wait'), t('kpi_noshow')], rows: dp.map(d => [App.deptName(d.dept), d.satisfaction, d.wait, d.noShow + '%']) });

      // 5. monthly operations
      const ap = I.series(period, dept, 'appointments', 'sum');
      const at = I.series(period, dept, 'attended', 'sum');
      App.makeChart('c-ops', {
        type: 'bar',
        data: { labels, datasets: [
          App.ds.bar(t('appointments'), ap, C.series[2]),
          App.ds.bar(t('attended'), at, C.series[0])
        ] },
        options: { scales: { x: { grid: { display: false } }, y: { beginAtZero: true } } }
      }, { headers: [t('date'), t('appointments'), t('attended')], rows: labels.map((l, i) => [l, f.num(ap[i]), f.num(at[i])]) });
    }
  };

})(window);
