/* ALHABIB AI — Operational Intelligence */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, I = global.Insights;
  const t = App.t;

  App.pages.operations = {
    usesFilters: true,
    render() {
      const { period, dept } = App.state;
      const { cur, prev, cmpCur } = I.kpis(period, dept);
      const dlt = (k) => prev && cmpCur ? cmpCur[k] - prev[k] : null;
      const sched = D.doctorSchedule.filter(s => dept === 'all' || s.dept === dept);
      const schedEff = I.avg(sched.map(s => s.booked - (s.idleGapMin + s.overrunMin) / 10));
      const regAvg = I.avg(D.receptionShifts.map(s => s.regMin));
      const highB = D.bottlenecks.filter(b => b.severity === 'high').length;
      const f = App.fmt;

      const kpis = [
        App.ui.kpi({ label: t('op_wait'), value: f.num(cur.wait, 1), unit: t('min'), delta: dlt('wait'), goodWhenUp: false, icon: 'hourglass' }),
        App.ui.kpi({ label: t('op_util'), value: f.num(cur.utilization, 1), unit: '%', icon: 'gauge', hint: t('attended') + ' / ' + t('capacity') }),
        App.ui.kpi({ label: t('op_sched'), value: f.num(schedEff, 1), unit: '%', icon: 'calendar-clock', hint: t('idleGap') + ' · ' + t('overrun') }),
        App.ui.kpi({ label: t('op_noshow'), value: f.num(cur.noShow, 1), unit: '%', delta: dlt('noShow'), goodWhenUp: false, icon: 'calendar-x', tone: 'warn' }),
        App.ui.kpi({ label: t('op_reception'), value: f.num(regAvg, 1), unit: t('min'), icon: 'concierge-bell', hint: t('regTime') }),
        App.ui.kpi({ label: t('op_bottlenecks'), value: D.bottlenecks.length, icon: 'traffic-cone', tone: 'warn', hint: highB + ' ' + t('high') })
      ].join('');

      const recTable = App.ui.table(
        [t('shift'), t('regTime'), t('queuePeak'), t('dataAccuracy'), t('callsAnswered')],
        D.receptionShifts.map(s => [App.L(s), `<span class="num">${s.regMin} ${t('min')}</span>`, `<span class="num">${s.queuePeak}</span>`,
          `<span class="num">${s.accuracy}%</span>`,
          `<div class="bar-cell"><div class="track"><div class="fill" style="width:${s.answered}%;background:${s.answered < 75 ? 'var(--orange-600)' : 'var(--teal-600)'}"></div></div><span class="num">${s.answered}%</span></div>`]));

      const bn = D.bottlenecks.map(b => App.ui.insight({
        title: App.L(b), evidence: App.L(D.journey.find(j => j.id === b.stage)) + ' — ' + t('nav_experience'),
        impact: App.L(b, 'cause'), solution: App.L(b, 'fix'), kpi: App.L(b, 'kpi'), priority: b.severity
      })).join('');

      const peakHours = D.hourly.filter(h => h.arrivals > h.capacity).map(h => h.hour + ':00');
      const recs = App.lang === 'ar' ? [
        `إعادة توزيع ${Math.round(I.sum(D.hourly.map(h => Math.max(0, h.arrivals - h.capacity))))} زيارة/يوم من ساعات تجاوز السعة (${peakHours.join('، ')}) إلى الساعات الأقل ضغطاً.`,
        'قوالب مواعيد حسب نوع الزيارة: 20 دقيقة للزيارة الأولى و10 دقائق للمتابعة.',
        'حجز زائد محسوب (Overbooking) بنسبة تعادل نصف نسبة عدم الحضور المتوقعة لكل قسم.',
        'ورديات استقبال متداخلة 30 دقيقة في فترة الظهيرة ومسار سريع للمسجلين مسبقاً.',
        'مراقبة يومية لوقت بدء العيادات وتنبيه عند التأخر أكثر من 10 دقائق.'
      ] : [
        `Shift about ${Math.round(I.sum(D.hourly.map(h => Math.max(0, h.arrivals - h.capacity))))} visits/day from over-capacity hours (${peakHours.join(', ')}) to quieter hours.`,
        'Visit-type slot templates: 20 minutes for new visits, 10 for follow-ups.',
        'Calculated overbooking equal to half the expected no-show rate per department.',
        '30-minute overlapping reception shifts at midday and a fast lane for pre-registered patients.',
        'Daily clinic start-time monitoring with an alert when a clinic starts >10 minutes late.'
      ];

      return `${App.ui.pageHeader('ops_title', 'ops_sub')}
        <div class="grid kpi-grid">${kpis}</div>
        ${App.ui.chart('o-hour', t('ch_hourly'), { icon: 'clock', h: 280 })}
        <div class="grid two">
          ${App.ui.chart('o-util', t('ch_util'), { icon: 'gauge', h: 300 })}
          ${App.ui.chart('o-sched', t('ch_sched'), { icon: 'calendar-clock', h: 300 })}
        </div>
        <div class="grid two">
          ${App.ui.card(t('receptionTable'), recTable, { icon: 'concierge-bell' })}
          ${App.ui.card(t('allocationRecs'), `<ol class="list-steps">${recs.map((r, i) => `<li><span class="n">${i + 1}</span><span>${App.esc(r)}</span></li>`).join('')}</ol>`, { icon: 'shuffle' })}
        </div>
        ${App.ui.card(t('bottlenecksTitle'), `<div class="complaint-list">${bn}</div>`, { icon: 'traffic-cone' })}`;
    },
    mount() {
      const { period, dept } = App.state;
      const C = App.colors;
      const H = D.hourly;
      App.makeChart('o-hour', {
        type: 'bar',
        data: { labels: H.map(h => h.hour + ':00'), datasets: [
          App.ds.bar(t('arrivals'), H.map(h => h.arrivals), H.map(h => h.arrivals > h.capacity ? C.series[1] : C.series[0])),
          App.ds.line(t('capacity'), H.map(h => h.capacity), C.navy, { type: 'line', stepped: 'middle', borderDash: [5, 4], pointRadius: 0 })
        ] },
        options: { scales: { x: { grid: { display: false } }, y: { beginAtZero: true } } }
      }, { headers: ['Hour', t('arrivals'), t('capacity'), t('regTime')], rows: H.map(h => [h.hour + ':00', h.arrivals, h.capacity, h.registrationMin + ' ' + t('min')]) });

      const dp = I.deptPerformance(period).filter(d => dept === 'all' || d.dept === dept).sort((a, b) => b.utilization - a.utilization);
      App.makeChart('o-util', {
        type: 'bar',
        data: { labels: dp.map(d => App.deptName(d.dept)), datasets: [App.ds.bar(t('op_util'), dp.map(d => d.utilization), dp.map(d => d.utilization < 75 ? C.series[3] : C.series[0]))] },
        options: { indexAxis: 'y', plugins: { legend: { display: false } }, scales: { x: { suggestedMin: 50, max: 100 }, y: { grid: { display: false } } } }
      }, { headers: [t('department'), t('op_util')], rows: dp.map(d => [App.deptName(d.dept), d.utilization + '%']) });

      const sc = D.doctorSchedule.filter(s => dept === 'all' || s.dept === dept);
      const ds = (label, key, color) => App.ds.bar(label, sc.map(s => s[key]), color, { borderWidth: { top: 2 }, borderColor: '#fff' });
      App.makeChart('o-sched', {
        type: 'bar',
        data: { labels: sc.map(s => App.deptName(s.dept)), datasets: [ds(t('idleGap'), 'idleGapMin', C.series[2]), ds(t('overrun'), 'overrunMin', C.series[1]), ds(t('lateStart'), 'lateStartMin', C.series[4])] },
        options: { scales: { x: { stacked: true, grid: { display: false }, ticks: { autoSkip: false, maxRotation: 50 } }, y: { stacked: true, beginAtZero: true } } }
      }, { headers: [t('department'), t('idleGap'), t('overrun'), t('lateStart')], rows: sc.map(s => [App.deptName(s.dept), s.idleGapMin, s.overrunMin, s.lateStartMin]) });
    }
  };
})(window);
