/* ALHABIB AI — AI Executive Advisor
   Grounded, rules-based Q&A over the in-project demo data. It does not call
   any external model and refuses to invent facts that are not in the data. */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, I = global.Insights, A = global.Analyzer;
  const t = App.t;
  let history = []; // [{role:'user'|'bot', html}]

  const INTENTS = [
    { id: 'problems', q: 'adv_q1', kw: ['مشكل','مشاكل','شكاوي','شكوى','تكرار','متكرر','problem','issue','complaint','frequent','recurring'] },
    { id: 'experience', q: 'adv_q2', kw: ['تجربه','تجربة المريض','رحله','رحلة','تحسين التجربه','experience','journey','patient experience'] },
    { id: 'priorities', q: 'adv_q3', kw: ['اولويات','أولويات','90','تسعين','خطه','خطة','priorit','roadmap','plan','90 days'] },
    { id: 'waiting', q: 'adv_q4', kw: ['انتظار','الانتظار','طابور','زحمه','تأخير','wait','waiting','queue','delay'] },
    { id: 'revenue', q: 'adv_q5', kw: ['ايراد','إيراد','ايرادات','دخل','مالي','ربح','نمو','revenue','income','financial','growth','profit'] },
    { id: 'kpis', q: 'adv_q6', kw: ['مؤشر','مؤشرات','kpi','قياس','نراقب','metric','measure','monitor','indicator'] },
    { id: 'insurance', kw: ['تامين','تأمين','مطالب','رفض','موافق','insurance','claim','approval','reject'] },
    { id: 'noshow', kw: ['عدم الحضور','غياب','no-show','no show','noshow','missed appointment'] },
    { id: 'departments', kw: ['قسم','اقسام','أقسام','افضل قسم','اسوا','أسوأ','department','best','worst','departments'] },
    { id: 'sentiment', kw: ['رضا','مشاعر','تقييم','سلبي','ايجابي','satisfaction','sentiment','rating','negative','positive'] }
  ];

  function detect(text) {
    const n = ' ' + A.norm(text) + ' ';
    let best = null, bestScore = 0;
    INTENTS.forEach(it => {
      const s = it.kw.reduce((acc, k) => acc + (n.indexOf(A.norm(k)) !== -1 ? (k.length > 4 ? 2 : 1) : 0), 0);
      if (s > bestScore) { best = it.id; bestScore = s; }
    });
    return bestScore > 0 ? best : null;
  }

  const ul = (items) => '<ul>' + items.map(i => `<li>${i}</li>`).join('') + '</ul>';
  const basis = (txt) => `<span class="basis">${App.icon('database')} ${t('adv_basis')}: ${txt}</span>`;
  const ar = () => App.lang === 'ar';

  function answer(intent) {
    const f = App.fmt;
    const ex = I.executive(12, 'all', App.lang);
    const k = ex.k, rs = ex.rs;
    switch (intent) {
      case 'problems': {
        const top = rs.complaints.filter(c => c.count > 0).slice(0, 4);
        if (!top.length) return t('adv_unknown');
        return (ar() ? `بناءً على تحليل ${rs.total} مراجعة (توضيحية${rs.importedCount ? ' + ' + rs.importedCount + ' مستوردة' : ''})، أكثر المشكلات تكراراً:` :
          `Based on analysing ${rs.total} reviews (illustrative${rs.importedCount ? ' + ' + rs.importedCount + ' imported' : ''}), the most frequent problems are:`) +
          ul(top.map(c => `<b>${App.L(c.cat)}</b> — ${c.count} (${c.share}%) · ${t('priority')}: ${t(c.priority)} · ${App.esc(App.L(c.cat, 'rec'))}`)) +
          basis(ar() ? 'صفحة صوت العميل — تحليل محلي قائم على القواعد' : 'Voice of Customer page — local rules-based analysis');
      }
      case 'experience': {
        const J = ex.journeySorted.slice(0, 3);
        return (ar() ? 'أعلى مراحل الاحتكاك في رحلة المريض وفرص التحسين:' : 'Highest-friction journey stages and improvement opportunities:') +
          ul(J.map(s => `<b>${App.L(s)}</b> (${t('friction')} ${s.friction}/100, ${t('dropoff')} ${s.dropoff}%) — ${App.esc(App.L(s, 'rec'))}`)) +
          basis(ar() ? 'خريطة رحلة المريض (بيانات تجريبية)' : 'Patient journey map (demo data)');
      }
      case 'priorities':
        return (ar() ? 'خطة مقترحة لـ90 يوماً مبنية على أعلى المشكلات أثراً وأسهل الفرص تنفيذاً:' : 'Suggested 90-day plan based on highest-impact problems and easiest opportunities:') +
          ul(ex.priorities.map(App.esc)) +
          (ar() ? 'المبررات:' : 'Rationale:') + ul(ex.recs.map(App.esc)) +
          basis(ar() ? 'اللوحة التنفيذية + فرص الإيرادات (محاكاة)' : 'Executive dashboard + revenue opportunities (simulated)');
      case 'waiting': {
        const over = D.hourly.filter(h => h.arrivals > h.capacity).map(h => h.hour + ':00');
        const b = D.bottlenecks.filter(x => ['registration', 'waiting', 'consultation'].indexOf(x.stage) !== -1);
        return (ar() ? `متوسط الانتظار الحالي ${f.num(k.wait, 1)} دقيقة (تجريبي). ساعات تجاوز السعة: ${over.join('، ')}. الإجراءات المقترحة:` :
          `Current average wait is ${f.num(k.wait, 1)} min (demo). Over-capacity hours: ${over.join(', ')}. Suggested actions:`) +
          ul(b.map(x => `<b>${App.L(x)}</b> — ${App.esc(App.L(x, 'fix'))} (${App.esc(App.L(x, 'kpi'))})`)) +
          basis(ar() ? 'الذكاء التشغيلي (بيانات تجريبية)' : 'Operational Intelligence (demo data)');
      }
      case 'revenue': {
        const sim = App.pages.revenue.current();
        const O = D.opportunities.filter(o => o.priority !== 'low');
        return (ar() ? `أبرز فرص الإيرادات (مرتبة حسب الأثر والسهولة). وفق إعدادات المحاكي الحالية يبلغ الأثر السنوي الافتراضي لخفض عدم الحضور ≈ ${f.money(sim.result.annual)} — وهو رقم محاكاة وليس توقعاً مالياً.` :
          `Top revenue opportunities (ranked by impact and ease). With the current simulator settings, the hypothetical annual impact of reducing no-shows is ≈ ${f.money(sim.result.annual)} — a simulation, not a financial forecast.`) +
          ul(O.map(o => `<b>${App.L(o)}</b> — ${App.esc(App.L(o, 'desc'))}`)) +
          basis(ar() ? 'صفحة فرص نمو الإيرادات + المحاكي المالي' : 'Revenue Growth page + financial simulator');
      }
      case 'kpis': {
        const rows = [
          [t('kpi_satisfaction'), f.num(k.satisfaction, 1) + '/100', '≥ 85'],
          [t('kpi_wait'), f.num(k.wait, 1) + ' ' + t('min'), '< 25'],
          [t('kpi_noshow'), f.num(k.noShow, 1) + '%', '< 8%'],
          [t('kpi_resolution'), f.num(k.resolution, 1) + '%', '≥ 90%'],
          [t('kpi_retention'), f.num(k.retention, 1) + '%', '≥ 70%'],
          [t('op_util'), f.num(k.utilization, 1) + '%', '≥ 85%'],
          [t('ins_rate'), '—', '< 5%']
        ];
        return (ar() ? 'المؤشرات الموصى بمراقبتها أسبوعياً مع القيم الحالية (تجريبية) والمستهدف المقترح:' : 'KPIs to monitor weekly, with current (demo) values and suggested targets:') +
          ul(rows.map(r => `<b>${r[0]}</b>: ${r[1]} → ${t('target')} ${r[2]}`)) +
          basis(ar() ? 'اللوحة التنفيذية (آخر 12 شهراً، جميع الأقسام)' : 'Executive dashboard (last 12 months, all departments)');
      }
      case 'insurance': {
        const R = D.rejectionReasons.slice(0, 3);
        return (ar() ? 'أهم أسباب رفض المطالبات في البيانات التجريبية والتوصيات:' : 'Top claim rejection reasons in the demo data and recommendations:') +
          ul(R.map(r => `<b>${App.L(r)}</b> — ${r.share}%`)) +
          ul(D.insuranceBottlenecks.map(b => App.esc(App.L(b, 'rec')))) +
          basis(ar() ? 'التأمين والمطالبات (أسماء الجهات مجهولة)' : 'Insurance Intelligence (payers anonymised)');
      }
      case 'noshow': {
        const dp = I.deptPerformance(12).sort((a, b) => b.noShow - a.noShow).slice(0, 3);
        return (ar() ? `نسبة عدم الحضور الإجمالية ${f.num(k.noShow, 1)}% (تجريبي). الأقسام الأعلى:` : `Overall no-show rate is ${f.num(k.noShow, 1)}% (demo). Highest departments:`) +
          ul(dp.map(d => `<b>${App.deptName(d.dept)}</b>: ${d.noShow}%`)) +
          App.esc(App.L(D.opportunities[0], 'desc')) +
          basis(ar() ? 'بيانات المواعيد التجريبية' : 'Demo appointment data');
      }
      case 'departments': {
        const dp = I.deptPerformance(12).sort((a, b) => b.satisfaction - a.satisfaction);
        const best = dp.slice(0, 2), worst = dp.slice(-2).reverse();
        return (ar() ? 'مقارنة الأقسام حسب الرضا (تجريبي):' : 'Department comparison by satisfaction (demo):') +
          ul(best.map(d => `${App.icon('arrow-up')} <b>${App.deptName(d.dept)}</b>: ${d.satisfaction}%`).concat(
             worst.map(d => `${App.icon('arrow-down')} <b>${App.deptName(d.dept)}</b>: ${d.satisfaction}% · ${t('kpi_wait')} ${d.wait} ${t('min')}`))) +
          basis(ar() ? 'أداء الأقسام في اللوحة التنفيذية' : 'Department performance on the dashboard');
      }
      case 'sentiment':
        return (ar() ? `من أصل ${rs.total} مراجعة: إيجابية ${rs.sentiment.positive}، محايدة ${rs.sentiment.neutral}، سلبية ${rs.sentiment.negative} (نسبة السلبية ${rs.negShare}%). مؤشر الرضا التجريبي ${f.num(k.satisfaction, 1)}/100.` :
          `Of ${rs.total} reviews: ${rs.sentiment.positive} positive, ${rs.sentiment.neutral} neutral, ${rs.sentiment.negative} negative (${rs.negShare}% negative). Demo satisfaction index ${f.num(k.satisfaction, 1)}/100.`) +
          basis(ar() ? 'تحليل المشاعر المحلي للمراجعات' : 'Local sentiment analysis of reviews');
      default:
        return t('adv_unknown');
    }
  }

  function bubble(role, html) {
    return `<div class="msg ${role}"><span class="av">${App.icon(role === 'user' ? 'user' : 'bot')}</span><div class="bubble">${html}</div></div>`;
  }

  function renderLog() {
    const log = document.getElementById('adv-log');
    log.innerHTML = bubble('bot', App.esc(t('adv_welcome'))) + history.map(m => bubble(m.role, m.html)).join('');
    App.refreshIcons();
    log.scrollTop = log.scrollHeight;
  }

  function ask(text) {
    text = String(text || '').trim();
    if (!text) return;
    history.push({ role: 'user', html: App.esc(text) });
    renderLog();
    const log = document.getElementById('adv-log');
    log.insertAdjacentHTML('beforeend', `<div class="msg typing" id="adv-typing"><span class="av">${App.icon('bot')}</span><div class="bubble" aria-label="${t('typing')}"><i class="d"></i><i class="d"></i><i class="d"></i></div></div>`);
    App.refreshIcons(); log.scrollTop = log.scrollHeight;
    setTimeout(() => {
      const intent = detect(text);
      history.push({ role: 'bot', intent: intent || 'unknown', html: intent ? answer(intent) : App.esc(t('adv_unknown')) });
      if (document.getElementById('adv-log')) renderLog();
    }, 650);
  }

  App.pages.advisor = {
    detect, answer,
    render() {
      const qs = ['adv_q1', 'adv_q2', 'adv_q3', 'adv_q4', 'adv_q5', 'adv_q6'];
      return `${App.ui.pageHeader('adv_title', 'adv_sub', `<button class="btn secondary" id="adv-clear" type="button">${App.icon('eraser')}${t('clearChat')}</button>`)}
        ${App.ui.card('', `<div class="chat">
          <div class="chat-log" id="adv-log" aria-live="polite"></div>
          <div class="quick">${qs.map(q => `<button class="chip" type="button" data-q="${q}">${App.icon('message-square')}${t(q)}</button>`).join('')}</div>
          <form class="chat-input" id="adv-form"><input class="input" id="adv-input" dir="auto" autocomplete="off" maxlength="400" placeholder="${App.esc(t('adv_placeholder'))}">
          <button class="btn" type="submit">${App.icon('send')}<span>${t('send')}</span></button></form>
        </div>`)}
        <p class="muted" style="font-size:.76rem;margin-top:10px">${App.icon('shield')} ${App.lang === 'ar' ? 'محرك إجابات محلي قائم على القواعد والبيانات التجريبية — لا يوجد اتصال بنموذج ذكاء اصطناعي خارجي في هذه النسخة.' : 'Local rules-and-data answer engine — no connection to an external AI model in this version.'}</p>`;
    },
    mount(root) {
      // re-render answers in the current language (history keeps the asked questions)
      history = history.map(m => m.role === 'bot' && m.intent ? Object.assign(m, { html: m.intent === 'unknown' ? App.esc(t('adv_unknown')) : answer(m.intent) }) : m);
      renderLog();
      root.querySelectorAll('[data-q]').forEach(b => b.addEventListener('click', () => ask(t(b.dataset.q))));
      document.getElementById('adv-form').addEventListener('submit', e => {
        e.preventDefault();
        const inp = document.getElementById('adv-input'); ask(inp.value); inp.value = '';
      });
      document.getElementById('adv-clear').addEventListener('click', () => { history = []; renderLog(); });
    }
  };
})(window);
