/* ALHABIB AI — Reports & Insights (print + CSV export) */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, I = global.Insights;
  const t = App.t;
  let active = 'exec';

  const status = (good, warn) => good ? `<span class="st good">${t('onTrack')}</span>` : warn ? `<span class="st warn">${t('attention')}</span>` : `<span class="st bad">${t('critical')}</span>`;
  const statusTxt = (good, warn) => good ? t('onTrack') : warn ? t('attention') : t('critical');

  function build(id) {
    const ar = App.lang === 'ar', f = App.fmt;
    const ex = I.executive(12, 'all', App.lang);
    const k = ex.k, rs = ex.rs;
    const kpiRow = (label, val, target, good, warn) => ({ cells: [label, val, target, status(good, warn)], csv: [label, val, target, statusTxt(good, warn)] });

    if (id === 'patient') {
      const rows = [
        kpiRow(t('kpi_satisfaction'), f.num(k.satisfaction, 1), '≥ 85', k.satisfaction >= 85, k.satisfaction >= 78),
        kpiRow(t('kpi_retention'), f.pct(k.retention), '≥ 70%', k.retention >= 70, k.retention >= 60),
        kpiRow(t('voc_negShare'), f.pct(rs.negShare), '< 25%', rs.negShare < 25, rs.negShare < 40)
      ].concat(D.journey.map(s => kpiRow(`${t('friction')} — ${App.L(s)}`, s.friction + '/100', '< 45', s.friction < 45, s.friction < 65)));
      return {
        title: t('rep_patient'),
        summary: ar ? `مؤشر الرضا التجريبي ${f.num(k.satisfaction, 1)}/100 مع ${rs.negShare}% ملاحظات سلبية. أعلى احتكاك في مرحلة «${ex.journeySorted[0].ar}» وأكبر فقد بعد الزيارة في مرحلة «المتابعة».`
          : `Demo satisfaction index ${f.num(k.satisfaction, 1)}/100 with ${rs.negShare}% negative feedback. Highest friction at "${ex.journeySorted[0].en}" and the largest loss after the visit at "Follow-up".`,
        findings: ex.journeySorted.slice(0, 3).map(s => `${App.L(s)}: ${App.L(s, 'issues').join(' · ')}`),
        headers: [t('metric'), t('value'), t('target'), t('status')], rows,
        actions: ex.journeySorted.slice(0, 4).map(s => `${App.L(s)} — ${App.L(s, 'rec')}`)
      };
    }
    if (id === 'complaints') {
      const list = rs.complaints.filter(c => c.count > 0);
      return {
        title: t('rep_complaints'),
        summary: ar ? `تم تحليل ${rs.total} مراجعة محلياً. أكثر الفئات تكراراً: ${list.slice(0, 3).map(c => c.cat.ar).join('، ')}.`
          : `${rs.total} reviews analysed locally. Most frequent categories: ${list.slice(0, 3).map(c => c.cat.en).join(', ')}.`,
        findings: list.slice(0, 4).map(c => `${App.L(c.cat)}: ${c.count} (${c.share}%) — ${App.L(c.cat, 'impact')}`),
        headers: [t('category'), t('count'), '%', t('priority'), t('ci_dept')],
        rows: list.map(c => ({ cells: [App.L(c.cat), c.count, c.share + '%', App.ui.badge(c.priority), App.deptName(c.topDept)], csv: [App.L(c.cat), c.count, c.share + '%', t(c.priority), App.deptName(c.topDept)] })),
        actions: list.slice(0, 4).map(c => `${App.L(c.cat)} — ${App.L(c.cat, 'rec')} (${App.L(c.cat, 'kpi')})`)
      };
    }
    if (id === 'ops') {
      const dp = I.deptPerformance(12);
      return {
        title: t('rep_ops'),
        summary: ar ? `متوسط الانتظار ${f.num(k.wait, 1)} دقيقة، واستغلال المواعيد ${f.pct(k.utilization)}، وعدم الحضور ${f.pct(k.noShow)}. يوجد ${D.bottlenecks.length} اختناقات تشغيلية، منها ${D.bottlenecks.filter(b => b.severity === 'high').length} عالية الأولوية.`
          : `Average wait ${f.num(k.wait, 1)} min, slot utilization ${f.pct(k.utilization)}, no-show ${f.pct(k.noShow)}. ${D.bottlenecks.length} operational bottlenecks, ${D.bottlenecks.filter(b => b.severity === 'high').length} high priority.`,
        findings: D.bottlenecks.map(b => `${App.L(b)} — ${App.L(b, 'cause')}`),
        headers: [t('department'), t('kpi_satisfaction'), t('kpi_wait'), t('kpi_noshow'), t('op_util')],
        rows: dp.map(d => { const c = [App.deptName(d.dept), d.satisfaction, d.wait + ' ' + t('min'), d.noShow + '%', d.utilization + '%']; return { cells: c, csv: c }; }),
        actions: D.bottlenecks.map(b => `${App.L(b, 'fix')} (${App.L(b, 'kpi')})`)
      };
    }
    if (id === 'growth') {
      const sim = App.pages.revenue.current();
      return {
        title: t('rep_growth'),
        summary: ar ? `تم تحديد ${D.opportunities.length} فرص نمو. وفق المحاكي (مواعيد ${f.num(sim.inputs.appointments)}/شهر، عدم حضور ${sim.inputs.noShow}%، تحسن ${sim.inputs.improvement}%) يبلغ الأثر السنوي الافتراضي ${f.money(sim.result.annual)} — محاكاة وليست توقعاً مالياً.`
          : `${D.opportunities.length} growth opportunities identified. With the simulator (${f.num(sim.inputs.appointments)} appts/month, ${sim.inputs.noShow}% no-show, ${sim.inputs.improvement}% improvement) the hypothetical annual impact is ${f.money(sim.result.annual)} — a simulation, not a forecast.`,
        findings: ex.opportunities.map(o => `${o.title}: ${o.evidence}`),
        headers: [t('finder_title'), t('impact'), t('ease'), t('priority'), t('kpi')],
        rows: D.opportunities.map(o => ({ cells: [App.L(o), o.impact + '/5', o.ease + '/5', App.ui.badge(o.priority), App.L(o, 'kpi')], csv: [App.L(o), o.impact, o.ease, t(o.priority), App.L(o, 'kpi')] })),
        actions: D.opportunities.filter(o => o.priority === 'high').map(o => `${App.L(o)} — ${App.L(o, 'desc')}`)
      };
    }
    // exec
    const rows = [
      kpiRow(t('kpi_satisfaction'), f.num(k.satisfaction, 1), '≥ 85', k.satisfaction >= 85, k.satisfaction >= 78),
      kpiRow(t('kpi_wait'), f.num(k.wait, 1) + ' ' + t('min'), '< 25', k.wait < 25, k.wait < 35),
      kpiRow(t('kpi_resolution'), f.pct(k.resolution), '≥ 90%', k.resolution >= 90, k.resolution >= 80),
      kpiRow(t('kpi_noshow'), f.pct(k.noShow), '< 8%', k.noShow < 8, k.noShow < 12),
      kpiRow(t('kpi_retention'), f.pct(k.retention), '≥ 70%', k.retention >= 70, k.retention >= 60),
      kpiRow(t('op_util'), f.pct(k.utilization), '≥ 85%', k.utilization >= 85, k.utilization >= 75)
    ];
    return {
      title: t('rep_exec'),
      summary: ar ? `يُظهر النموذج أن أكبر فرص التحسين تتركز في الانتظار والحجز والمتابعة بعد الزيارة. معالجتها خلال 90 يوماً قد ترفع الرضا وتقلل عدم الحضور، مع أثر سنوي افتراضي ≈ ${f.compactMoney(k.opportunity)} (محاكاة).`
        : `The prototype shows that the largest improvement opportunities lie in waiting, booking and post-visit follow-up. Addressing them within 90 days may lift satisfaction and cut no-shows, with a hypothetical annual impact ≈ ${f.compactMoney(k.opportunity)} (simulation).`,
      findings: ex.problems.map(p => `${p.title}: ${p.evidence}`).concat(ex.opportunities.map(o => `${o.title}: ${o.impact}`)),
      headers: [t('metric'), t('value'), t('target'), t('status')], rows,
      actions: ex.recs.concat(ex.priorities)
    };
  }

  const REPORTS = [['exec', 'rep_exec', 'crown'], ['patient', 'rep_patient', 'heart-pulse'], ['complaints', 'rep_complaints', 'messages-square'], ['ops', 'rep_ops', 'activity'], ['growth', 'rep_growth', 'trending-up']];

  function reportHtml(r) {
    const now = App.fmt.date(new Date().toISOString());
    return `<article class="report" id="report">
      <div class="report-head">
        <div class="brandline">${App.logo(42)}<div><h2>${App.esc(r.title)}</h2>
          <small class="muted">${App.esc(App.lang === 'ar' ? D.organization.nameAr : D.organization.nameEn)} · DEMO DATA</small></div></div>
        <div style="text-align:end"><span class="demo-chip">DEMO DATA</span><br><small class="muted">${t('generatedAt')}: ${now}</small></div>
      </div>
      <h3>${t('execSummary')}</h3><div class="summary">${App.esc(r.summary)}</div>
      <h3>${t('keyFindings')}</h3><ul>${r.findings.map(x => `<li>${App.esc(x)}</li>`).join('')}</ul>
      <h3>${t('details')}</h3>${App.ui.table(r.headers, r.rows.map(x => x.cells))}
      <h3>${t('actions')}</h3><ol>${r.actions.map(x => `<li>${App.esc(x)}</li>`).join('')}</ol>
      <p class="disclaimer">${t('reportDisclaimer')} ${t('demoBanner')}</p>
    </article>`;
  }

  App.pages.reports = {
    build,
    render() {
      const r = build(active);
      return `${App.ui.pageHeader('rep_title', 'rep_sub', `
          <button class="btn secondary" id="rep-csv" type="button">${App.icon('file-down')}${t('exportCsv')}</button>
          <button class="btn" id="rep-print" type="button">${App.icon('file-down')}${t('savePdf')}</button>`)}
        <div class="report-tabs" role="tablist">${REPORTS.map(([id, key, ic]) => `<button type="button" role="tab" aria-selected="${id === active}" class="${id === active ? 'active' : ''}" data-rep="${id}">${App.icon(ic)}${t(key)}</button>`).join('')}</div>
        <div id="rep-host">${reportHtml(r)}</div>`;
    },
    mount(root) {
      root.querySelectorAll('[data-rep]').forEach(b => b.addEventListener('click', () => {
        active = b.dataset.rep;
        root.querySelectorAll('[data-rep]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-selected', x === b); });
        document.getElementById('rep-host').innerHTML = reportHtml(build(active));
        App.refreshIcons();
      }));
      const pdfBtn = document.getElementById('rep-print');
      pdfBtn.addEventListener('click', async () => {
        if (pdfBtn.disabled) return;
        pdfBtn.disabled = true;
        const node = document.querySelector('#rep-host .report') || document.getElementById('rep-host');
        try { await App.pdf(node, `alhabib-${active}-report-${new Date().toISOString().slice(0, 10)}.pdf`); }
        finally { pdfBtn.disabled = false; }
      });
      document.getElementById('rep-csv').addEventListener('click', () => {
        const r = build(active);
        const rows = [[t('appName') + ' — ' + r.title], ['DEMO DATA — ' + t('reportDisclaimer')], [], [t('execSummary'), r.summary], [],
          r.headers].concat(r.rows.map(x => x.csv)).concat([[], [t('keyFindings')]], r.findings.map(x => [x]), [[], [t('actions')]], r.actions.map(x => [x]));
        App.download(`alhabib-${active}-report-${new Date().toISOString().slice(0, 10)}.csv`, App.toCSV(rows));
      });
    }
  };
})(window);
