/* =====================================================================
   ALHABIB AI — Insights engine
   Aggregates demo KPIs and review analysis into management answers:
   problem → evidence → impact → solution → priority → KPI
   ===================================================================== */
(function (global) {
  'use strict';
  const D = global.ALHABIB_DATA;
  const Store = global.ReviewStore;

  const avg = (arr) => arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0;
  const sum = (arr) => arr.reduce((a, b) => a + b, 0);
  const r1 = (n) => Math.round(n * 10) / 10;

  function monthsWindow(period, offset) {
    const n = D.months.length;
    const end = n - (offset || 0);
    return D.months.slice(Math.max(0, end - period), end);
  }

  function rowsFor(period, dept, offset) {
    const ms = monthsWindow(period, offset);
    return D.monthly.filter(r => ms.indexOf(r.month) !== -1 && (dept === 'all' || !dept || r.dept === dept));
  }

  /** weighted KPIs for a set of monthly rows */
  function kpisOf(rows) {
    if (!rows.length) return null;
    const appts = sum(rows.map(r => r.appointments));
    const w = (k) => sum(rows.map(r => r[k] * r.appointments)) / appts;
    const missed = sum(rows.map(r => r.appointments - r.attended));
    const months = new Set(rows.map(r => r.month)).size;
    const avgValue = w('avgVisitValue');
    return {
      satisfaction: r1(w('satisfaction')),
      wait: r1(w('waitMin')),
      resolution: r1(w('resolution')),
      noShow: r1(w('noShow')),
      retention: r1(w('retention')),
      appointments: appts,
      attended: sum(rows.map(r => r.attended)),
      capacity: sum(rows.map(r => r.capacity)),
      complaints: sum(rows.map(r => r.complaints)),
      avgValue,
      // annualised revenue opportunity: recover 30% of missed visits, refill 60%
      opportunity: Math.round((missed / months) * 12 * 0.30 * 0.60 * avgValue),
      utilization: r1(sum(rows.map(r => r.attended)) / sum(rows.map(r => r.capacity)) * 100)
    };
  }

  function kpis(period, dept) {
    const cur = kpisOf(rowsFor(period, dept, 0));
    // previous period of the same length (when enough history exists)
    const prevRows = period < 12 ? rowsFor(period, dept, period) : rowsFor(6, dept, 6);
    const prev = kpisOf(prevRows);
    const cmpCur = period < 12 ? cur : kpisOf(rowsFor(6, dept, 0));
    return { cur, prev, cmpCur };
  }

  function series(period, dept, key, agg) {
    const ms = monthsWindow(period, 0);
    return ms.map(m => {
      const rows = D.monthly.filter(r => r.month === m && (dept === 'all' || !dept || r.dept === dept));
      if (agg === 'sum') return sum(rows.map(r => r[key]));
      const ap = sum(rows.map(r => r.appointments));
      return r1(sum(rows.map(r => r[key] * r.appointments)) / ap);
    });
  }

  function deptPerformance(period) {
    return D.departments.map(d => {
      const k = kpisOf(rowsFor(period, d.id, 0));
      return { dept: d.id, satisfaction: k.satisfaction, wait: k.wait, noShow: k.noShow, utilization: k.utilization, complaints: k.complaints };
    });
  }

  /* ---------- review-based complaint intelligence ---------- */
  function reviewStats(period, dept) {
    const reviews = Store.filtered(period, dept);
    const sent = { positive: 0, negative: 0, neutral: 0 };
    const catCount = {}; const catDept = {}; const catNeg = {};
    const kwCount = {};
    let ratingSum = 0, ratingN = 0;
    reviews.forEach(r => {
      const a = Store.analysis(r);
      sent[a.sentiment]++;
      if (r.rating) { ratingSum += r.rating; ratingN++; }
      a.keywords.forEach(k => { if (k.length > 2) kwCount[k] = (kwCount[k] || 0) + 1; });
      if (a.sentiment !== 'positive' && a.main) {
        // count every category mentioned in a non-positive review (multi-label)
        a.categories.forEach((c, idx) => {
          if (idx > 1) return; // top-2 labels per review
          catCount[c.id] = (catCount[c.id] || 0) + 1;
          if (a.sentiment === 'negative') catNeg[c.id] = (catNeg[c.id] || 0) + 1;
          if (r.dept) { catDept[c.id] = catDept[c.id] || {}; catDept[c.id][r.dept] = (catDept[c.id][r.dept] || 0) + 1; }
        });
      }
    });
    const total = reviews.length;
    const complaints = D.categories.map(c => {
      const n = catCount[c.id] || 0;
      const neg = catNeg[c.id] || 0;
      const deptMap = catDept[c.id] || {};
      const topDept = Object.keys(deptMap).sort((a, b) => deptMap[b] - deptMap[a])[0] || null;
      const share = total ? n / total : 0;
      const severity = n ? neg / n : 0;
      const score = share * 100 * (0.6 + severity * 0.4);
      const priority = n === 0 ? 'low' : score >= 12 ? 'high' : score >= 6 ? 'medium' : 'low';
      return { id: c.id, count: n, negative: neg, share: r1(share * 100), topDept, priority, score: r1(score), cat: c };
    }).sort((a, b) => b.count - a.count || b.score - a.score);
    const keywords = Object.keys(kwCount).map(k => ({ k, n: kwCount[k] })).sort((a, b) => b.n - a.n).slice(0, 24);
    return {
      total,
      reviews,
      sentiment: sent,
      negShare: total ? r1(sent.negative / total * 100) : 0,
      avgRating: ratingN ? r1(ratingSum / ratingN) : null,
      complaints,
      keywords,
      importedCount: reviews.filter(r => r.dataType === 'imported').length
    };
  }

  /* ---------- executive narrative ---------- */
  function executive(period, dept, lang) {
    const L = (o, f) => o[(f || '') + (lang === 'ar' ? 'Ar' : 'En')] || o[lang];
    const k = kpis(period, dept).cur;
    const rs = reviewStats(period, dept);
    const topComplaints = rs.complaints.filter(c => c.count > 0).slice(0, 3);
    const journeySorted = D.journey.slice().sort((a, b) => b.friction - a.friction);
    const opps = D.opportunities.slice().sort((a, b) => (b.impact * 2 + b.ease) - (a.impact * 2 + a.ease)).slice(0, 3);

    const problems = topComplaints.map(c => ({
      title: L(c.cat),
      evidence: lang === 'ar'
        ? `${c.count} مراجعة غير إيجابية من ${rs.total} (${c.share}%)`
        : `${c.count} non-positive reviews of ${rs.total} (${c.share}%)`,
      impact: L(c.cat, 'impact'),
      solution: L(c.cat, 'rec'),
      kpi: L(c.cat, 'kpi'),
      priority: c.priority
    }));
    const opportunities = opps.map(o => ({
      title: L(o), evidence: L(o, 'problem'), impact: L(o, 'value'), solution: L(o, 'desc'), kpi: L(o, 'kpi'), priority: o.priority
    }));
    const recs = [
      lang === 'ar'
        ? `خفض متوسط الانتظار من ${k.wait} دقيقة إلى أقل من 25 دقيقة عبر التسجيل المسبق وإدارة الطابور، مع التركيز على مرحلة «${journeySorted[0].ar}» (أعلى احتكاك ${journeySorted[0].friction}/100).`
        : `Cut average wait from ${k.wait} min to under 25 min with pre-registration and queue management, focusing on the "${journeySorted[0].en}" stage (highest friction ${journeySorted[0].friction}/100).`,
      lang === 'ar'
        ? `برنامج تذكير آلي لخفض عدم الحضور من ${k.noShow}% — الأثر السنوي الافتراضي ≈ ${Math.round(k.opportunity).toLocaleString('en-US')} ر.س (محاكاة).`
        : `Automated reminders to cut no-shows from ${k.noShow}% — hypothetical annual impact ≈ SAR ${Math.round(k.opportunity).toLocaleString('en-US')} (simulation).`,
      lang === 'ar'
        ? 'نظام إغلاق حلقة الملاحظات: الرد على كل تقييم سلبي خلال 48 ساعة وتحليل الأسباب شهرياً.'
        : 'Close-the-loop feedback system: respond to every negative review within 48h and review root causes monthly.'
    ];
    const priorities = lang === 'ar'
      ? ['0–30 يوماً: إطلاق التذكير الآلي ولوحة متابعة الشكاوى', '31–60 يوماً: التسجيل المسبق الرقمي وورديات متداخلة للاستقبال', '61–90 يوماً: موافقات تأمين استباقية وبرنامج المتابعة بعد الزيارة']
      : ['Days 0–30: launch automated reminders and the complaints tracking board', 'Days 31–60: digital pre-registration and overlapping reception shifts', 'Days 61–90: pre-emptive insurance approvals and post-visit follow-up programme'];
    return { k, rs, problems, opportunities, recs, priorities, journeySorted };
  }

  global.Insights = { kpis, kpisOf, series, deptPerformance, reviewStats, executive, monthsWindow, avg, sum, r1 };
})(window);
