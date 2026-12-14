/* ALHABIB AI — Insurance Intelligence */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, I = global.Insights;
  const t = App.t;

  App.pages.insurance = {
    render() {
      const P = D.payers, M = D.insuranceMonthly;
      const last = M[M.length - 1], prev = M[M.length - 2];
      const pending = I.sum(P.map(p => p.pending));
      const claims = I.sum(P.map(p => p.claims));
      const rate = I.sum(P.map(p => p.claims * p.rejectionRate)) / claims;
      const f = App.fmt;

      const kpis = [
        App.ui.kpi({ label: t('ins_pending'), value: f.num(pending), icon: 'clock', tone: 'warn', hint: P.length + ' ' + t('payer') }),
        App.ui.kpi({ label: t('ins_rejected'), value: f.num(last.rejected), delta: last.rejected - prev.rejected, goodWhenUp: false, icon: 'file-x' }),
        App.ui.kpi({ label: t('ins_time'), value: f.num(last.approvalHours, 1), unit: t('hours'), delta: last.approvalHours - prev.approvalHours, goodWhenUp: false, icon: 'timer' }),
        App.ui.kpi({ label: t('ins_rate'), value: f.num(rate, 1), unit: '%', icon: 'percent', hint: f.num(claims) + ' ' + t('claims') })
      ].join('');

      const payerTable = App.ui.table(
        [t('payer'), t('claims'), t('ins_pending'), t('rejRate'), t('apprTime')],
        P.slice().sort((a, b) => b.rejectionRate - a.rejectionRate).map(p => [
          `<strong>${App.L(p)}</strong>`, `<span class="num">${f.num(p.claims)}</span>`, `<span class="num">${p.pending}</span>`,
          `<div class="bar-cell"><div class="track"><div class="fill" style="width:${Math.min(100, p.rejectionRate * 6)}%;background:${p.rejectionRate > 9 ? 'var(--red-600)' : p.rejectionRate > 6 ? 'var(--orange-600)' : 'var(--teal-600)'}"></div></div><span class="num">${p.rejectionRate}%</span></div>`,
          `<span class="num">${p.approvalHours} ${t('hours')}</span>`]));

      const bn = D.insuranceBottlenecks.map(b => App.ui.insight({
        title: App.L(b), impact: App.L(b, 'impact'), solution: App.L(b, 'rec'), priority: b.priority
      })).join('');

      const top2 = D.rejectionReasons.slice(0, 2);
      const analysis = App.lang === 'ar'
        ? `أعلى سببين للرفض («${top2[0].ar}» و«${top2[1].ar}») يمثلان ${top2[0].share + top2[1].share}% من حالات الرفض في البيانات التجريبية، وكلاهما قابل للمعالجة داخلياً عبر جودة التوثيق ومراجعة الترميز قبل الإرسال.`
        : `The top two rejection reasons ("${top2[0].en}" and "${top2[1].en}") account for ${top2[0].share + top2[1].share}% of rejections in the demo data — both are internally fixable through documentation quality and pre-submission coding review.`;

      return `${App.ui.pageHeader('ins_title', 'ins_sub')}
        <div class="grid kpi-grid four">${kpis}</div>
        <div class="notice info" style="margin-top:16px">${App.icon('lightbulb')}<span>${App.esc(analysis)}</span></div>
        <div class="grid two">
          ${App.ui.chart('i-reasons', t('ch_reasons'), { icon: 'pie-chart', h: 300 })}
          ${App.ui.chart('i-trend', t('ch_insTrend'), { icon: 'line-chart', h: 300 })}
        </div>
        <div class="grid two">
          ${App.ui.card(t('payerTable'), payerTable, { icon: 'building', note: t('payerNote') })}
          ${App.ui.chart('i-pend', t('ins_pending') + ' / ' + t('ins_rejected'), { icon: 'bar-chart-3', h: 300 })}
        </div>
        ${App.ui.card(t('insBottlenecks'), `<div class="complaint-list">${bn}</div>`, { icon: 'workflow' })}`;
    },
    mount() {
      const C = App.colors, R = D.rejectionReasons, M = D.insuranceMonthly;
      App.makeChart('i-reasons', {
        type: 'bar',
        data: { labels: R.map(r => App.L(r)), datasets: [App.ds.bar('%', R.map(r => r.share), C.series[1])] },
        options: { indexAxis: 'y', plugins: { legend: { display: false }, tooltip: { callbacks: { label: (c) => c.raw + '%' } } }, scales: { x: { beginAtZero: true, ticks: { callback: v => v + '%' } }, y: { grid: { display: false } } } }
      }, { headers: [t('cause'), '%'], rows: R.map(r => [App.L(r), r.share + '%']) });

      const labels = M.map(m => App.fmt.month(m.month));
      App.makeChart('i-trend', {
        type: 'line',
        data: { labels, datasets: [App.ds.area(t('apprTime'), M.map(m => m.approvalHours), C.series[2], { pointRadius: 3 })] },
        options: { plugins: { legend: { display: false } }, scales: { x: { grid: { display: false } }, y: { beginAtZero: true } } }
      }, { headers: [t('date'), t('apprTime')], rows: M.map((m, i) => [labels[i], m.approvalHours]) });

      App.makeChart('i-pend', {
        type: 'bar',
        data: { labels, datasets: [App.ds.bar(t('ins_pending'), M.map(m => m.pending), C.series[3]), App.ds.bar(t('ins_rejected'), M.map(m => m.rejected), C.series[5])] },
        options: { scales: { x: { grid: { display: false } }, y: { beginAtZero: true } } }
      }, { headers: [t('date'), t('ins_pending'), t('ins_rejected')], rows: M.map((m, i) => [labels[i], m.pending, m.rejected]) });
    }
  };
})(window);
