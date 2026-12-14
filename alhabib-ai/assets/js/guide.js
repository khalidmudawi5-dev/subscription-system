/* System guide — a simple, executive-friendly walkthrough of every page */
(function (global) {
  'use strict';
  const App = global.App;
  const t = App.t;
  const L = (o) => o[App.lang] || o.ar;

  const ROLE = {
    ceo: { ar: 'المدير التنفيذي', en: 'CEO' },
    ops: { ar: 'مدير التشغيل', en: 'Operations manager' },
    rcm: { ar: 'الإيرادات والتأمين', en: 'Revenue & insurance' },
    px: { ar: 'تجربة المريض', en: 'Patient experience' }
  };

  const STEPS = [
    { ar: 'نفهم المريض', en: 'Understand the patient', dAr: 'وش يقول وكيف يمر بالمجمع', dEn: 'What patients say and how they move through the complex' },
    { ar: 'نكتشف المشكلة', en: 'Discover the problem', dAr: 'وين يتعب المريض ووين نخسر', dEn: 'Where patients struggle and where we lose' },
    { ar: 'نلقى الفرصة', en: 'Find the opportunity', dAr: 'وش الحل الأسهل والأقوى أثراً', dEn: 'The easiest, highest-impact fix' },
    { ar: 'نقرر', en: 'Decide', dAr: 'توصيات وأولويات واضحة', dEn: 'Clear recommendations and priorities' },
    { ar: 'نقيس الأثر', en: 'Measure impact', dAr: 'كم تحسّنا وكم ريال كسبنا', dEn: 'How much we improved, in riyals' }
  ];

  const TABS = [
    { id: 'dashboard', icon: 'layout-dashboard', step: 1, roles: ['ceo', 'ops'],
      what: { ar: 'الشاشة الأولى: صورة المجمع في دقيقة — رضا المرضى، وقت الانتظار، عدم الحضور، وكم ريال ممكن نكسب.', en: 'The first screen: the whole complex in one minute — satisfaction, waiting time, no-shows and the revenue at stake.' },
      like: { ar: 'مثل كشف الدرجات: الأحمر نازل والأخضر متحسّن.', en: 'Like a school report card: red is down, green is up.' },
      gain: { ar: 'تعرف الوضع العام بدون ما تسأل أحد.', en: 'Know where things stand without asking anyone.' } },
    { id: 'voc', icon: 'messages-square', step: 1, roles: ['px', 'ceo'],
      what: { ar: 'يقرأ تعليقات المرضى ويعرف هل المريض مبسوط أو زعلان، وليش: انتظار، حجز، تأمين، استقبال.', en: 'Reads patient comments and tells whether they are happy or upset — and why: waiting, booking, insurance, reception.' },
      like: { ar: 'مثل صندوق شكاوى فيه أحد يقرأ كل الورق ويلخصه لك.', en: 'Like a complaints box with someone who reads every note and sums it up.' },
      gain: { ar: 'تعرف أكبر مشكلة تزعج المرضى وتبدأ فيها أول.', en: 'Know the biggest pain point and fix it first.' } },
    { id: 'experience', icon: 'route', step: 2, roles: ['px', 'ops'],
      what: { ar: 'يمشي مع المريض خطوة خطوة من البحث إلى ما بعد الزيارة، ويوضح وين يتعب ووين يضيع.', en: 'Walks with the patient step by step, from searching to after the visit, showing where they struggle or drop off.' },
      like: { ar: 'مثل لعبة مراحل: تعرف في أي مرحلة يخسر اللاعبين.', en: 'Like a level-based game: see which level players lose at.' },
      gain: { ar: 'تعرف بالضبط أين تخسر المرضى.', en: 'See exactly where patients are lost.' } },
    { id: 'operations', icon: 'activity', step: 2, roles: ['ops'],
      what: { ar: 'ساعات الزحمة، الأقسام المضغوطة، نقص الموظفين، ومواعيد الأطباء الفاضية.', en: 'Peak hours, busy departments, staffing gaps and unused doctor slots.' },
      like: { ar: 'مثل مقصف المدرسة: الزحمة وقت الفسحة، فتحط بائع زيادة وقتها.', en: 'Like the school canteen: busy at break, so add a server then.' },
      gain: { ar: 'توزّع الموظفين والمواعيد صح فيقل الانتظار.', en: 'Place staff and slots right, so waiting drops.' } },
    { id: 'insurance', icon: 'shield-check', step: 2, roles: ['rcm', 'ceo'],
      what: { ar: 'الموافقات المتأخرة، المطالبات المرفوضة وأسباب رفضها، وأي شركة تأمين تتأخر أكثر.', en: 'Late approvals, rejected claims and why, and which payers are slowest.' },
      like: { ar: 'مثل واجب يرجع لك مرفوض: تعرف السبب عشان ما يتكرر.', en: 'Like homework handed back: learn why so it does not happen again.' },
      gain: { ar: 'فلوس أقل تضيع، ومريض أقل يزعل من التأخير.', en: 'Less lost revenue, fewer patients upset by delays.' } },
    { id: 'revenue', icon: 'trending-up', step: 3, roles: ['ceo', 'rcm'],
      what: { ar: 'أفكار جاهزة لزيادة الدخل مرتبة من الأسهل والأقوى أثراً، مع حاسبة تقول: لو قللنا الغياب 30% نكسب كذا ريال.', en: 'Ready ideas to grow revenue, ranked by ease and impact, plus a calculator: cut no-shows by 30% and gain this much.' },
      like: { ar: 'مثل حصّالة: تحسب كم توفر لو غيّرت عادة وحدة.', en: 'Like a piggy bank: see how much one change saves.' },
      gain: { ar: 'تقرر وين تستثمر — بالأرقام.', en: 'Decide where to invest — with numbers.' } },
    { id: 'advisor', icon: 'bot', step: 4, roles: ['ceo'],
      what: { ar: 'تسأله «وش أكبر مشكلة؟» أو «وش أولوياتنا 90 يوم؟» ويرد من بيانات النظام.', en: 'Ask "What is our biggest problem?" or "Our 90-day priorities?" and it answers from the system data.' },
      like: { ar: 'مثل مساعد يحفظ كل أرقام المجمع.', en: 'Like an assistant who remembers every number.' },
      gain: { ar: 'إجابة سريعة قبل الاجتماع.', en: 'Quick answers before a meeting.' } },
    { id: 'assistant', icon: 'message-circle-heart', step: 4, roles: ['px'],
      what: { ar: 'شات للمريض: يوجّهه للقسم المناسب ويشرح الحجز. لا يشخّص ولا يصف دواء، وفي الطوارئ يقول: اتصل 997.', en: 'A patient chat: routes to the right department and explains booking. No diagnosis or medication; in emergencies it says call 997.' },
      like: { ar: 'مثل موظف استقبال لطيف يشتغل 24 ساعة.', en: 'Like a friendly receptionist on duty 24/7.' },
      gain: { ar: 'ضغط أقل على الاستقبال والهاتف.', en: 'Less load on reception and phones.' } },
    { id: 'reports', icon: 'file-bar-chart', step: 5, roles: ['ceo', 'ops', 'rcm'],
      what: { ar: 'ملخصات جاهزة: المشكلة، التوصيات، الأرقام. للطباعة أو التصدير.', en: 'Ready summaries — problem, recommendations, numbers — to print or export.' },
      like: { ar: 'مثل ملخص المذاكرة: ورقة وحدة فيها أهم شي.', en: 'Like a revision sheet: one page with what matters.' },
      gain: { ar: 'جاهزة للاجتماع أو للرفع للإدارة.', en: 'Ready for the meeting or the board.' } }
  ];

  const ROLES = [
    { r: 'ceo', icon: 'crown', open: ['dashboard', 'revenue', 'reports'],
      q: { ar: 'وين نقف؟ ووين نستثمر؟ وكم نكسب؟', en: 'Where do we stand, where do we invest, and what do we gain?' } },
    { r: 'ops', icon: 'workflow', open: ['operations', 'experience', 'voc'],
      q: { ar: 'ليش المريض ينتظر؟ ووين الزحمة؟', en: 'Why do patients wait, and where is the crowding?' } },
    { r: 'rcm', icon: 'wallet', open: ['insurance', 'revenue'],
      q: { ar: 'ليش تنرفض المطالبات؟ وكم نخسر؟', en: 'Why are claims rejected, and how much do we lose?' } },
    { r: 'px', icon: 'heart-handshake', open: ['voc', 'assistant', 'experience'],
      q: { ar: 'وش يزعل المريض؟ وكيف نرد عليه أسرع؟', en: 'What upsets patients, and how do we respond faster?' } }
  ];

  const DEMO = [
    { id: 'dashboard', min: 1, ar: 'ابدأ بلوحة القيادة: «هذا وضعنا اليوم».', en: 'Start with the dashboard: "This is where we stand."' },
    { id: 'voc', min: 1, ar: 'آراء المرضى: «وهذا أكثر شي يزعلهم».', en: 'Patient feedback: "This is what upsets them most."' },
    { id: 'experience', min: 1, ar: 'رحلة المريض: «وهنا بالضبط نخسرهم».', en: 'Patient journey: "And this is exactly where we lose them."' },
    { id: 'revenue', min: 1, ar: 'فرص النمو: حرّك الحاسبة أمامه — «لو حلّيناها نكسب كذا».', en: 'Growth: move the calculator live — "Fix it and we gain this much."' },
    { id: 'advisor', min: 1, ar: 'المستشار: خلّه يسأل سؤاله بنفسه، ثم اختم بالتقارير.', en: 'Advisor: let them ask their own question, then close with reports.' }
  ];

  const name = (id) => t('nav_' + id);

  App.pages.guide = {
    render() {
      const ar = App.lang === 'ar';
      const hero = `<section class="g-hero">
        <div class="g-hero-text">
          <span class="g-eyebrow">${App.icon('timer')} ${ar ? 'الخلاصة في 30 ثانية' : 'In 30 seconds'}</span>
          <p class="g-pitch">${ar
            ? 'النظام يحوّل <b>آراء المرضى</b> وأرقام <b>التشغيل</b> و<b>التأمين</b> إلى <b>قرارات واضحة</b>: وين المشكلة، كم تكلفنا، وش الحل الأسهل، وكم ريال نكسب لو طبقناه — في شاشة وحدة.'
            : 'The platform turns <b>patient feedback</b>, <b>operations</b> and <b>insurance</b> numbers into <b>clear decisions</b>: where the problem is, what it costs, the easiest fix, and the riyals we gain — on one screen.'}</p>
          <div class="g-hero-actions">
            <a class="btn g-btn-light" href="#/dashboard">${App.icon('play')}${ar ? 'ابدأ العرض' : 'Start the demo'}</a>
            <button class="btn g-btn-ghost" type="button" id="g-jump">${App.icon('list')}${ar ? 'شرح الصفحات' : 'Page guide'}</button>
          </div>
        </div>
        <ol class="g-steps">${STEPS.map((s, i) => `<li><span>${i + 1}</span><div><b>${L({ ar: s.ar, en: s.en })}</b><small>${ar ? s.dAr : s.dEn}</small></div></li>`).join('')}</ol>
      </section>`;

      const tabs = `<div class="g-tabs" id="g-tabs">${TABS.map(x => `<article class="g-tab">
          <header><span class="kpi-icon">${App.icon(x.icon)}</span><h3>${name(x.id)}</h3>${x.step ? `<span class="g-step">${ar ? 'الخطوة' : 'Step'} ${x.step}</span>` : ''}</header>
          <dl>
            <dt>${App.icon('info')}${ar ? 'وش هي؟' : 'What is it?'}</dt><dd>${L(x.what)}</dd>
            <dt>${App.icon('lightbulb')}${ar ? 'ببساطة' : 'Simply put'}</dt><dd>${L(x.like)}</dd>
            <dt>${App.icon('target')}${ar ? 'الفائدة' : 'The benefit'}</dt><dd><b>${L(x.gain)}</b></dd>
          </dl>
          <footer><div class="chips">${x.roles.map(r => `<span class="chip">${L(ROLE[r])}</span>`).join('')}</div>
            <a class="btn-ghost sm" href="#/${x.id}">${ar ? 'افتح' : 'Open'} ${App.icon(ar ? 'arrow-left' : 'arrow-right')}</a></footer>
        </article>`).join('')}</div>`;

      const roles = `<div class="g-roles">${ROLES.map(x => `<article class="g-role">
          <header><span class="kpi-icon">${App.icon(x.icon)}</span><h3>${L(ROLE[x.r])}</h3></header>
          <p class="g-q">«${L(x.q)}»</p>
          <div class="g-path">${x.open.map((id, i) => `${i ? `<span class="g-arrow">${App.icon(ar ? 'chevron-left' : 'chevron-right')}</span>` : ''}<a href="#/${id}">${name(id)}</a>`).join('')}</div>
        </article>`).join('')}</div>`;

      const demo = `<ol class="g-demo">${DEMO.map(d => `<li><a href="#/${d.id}"><b>${name(d.id)}</b></a><span>${L(d)}</span><small class="num">${d.min} ${ar ? 'د' : 'min'}</small></li>`).join('')}</ol>`;

      const note = `<div class="g-note">${App.icon('flask-conical')}<p>${ar
        ? '<b>الأرقام الحالية تجريبية (DEMO DATA)</b> لغرض العرض فقط. بعد موافقة المجمع وربط بياناته الفعلية تصبح الأرقام حقيقية.'
        : '<b>All current figures are demo data</b> for presentation only. After the complex approves and its real data is connected, the figures become real.'}</p></div>`;

      return `${App.ui.pageHeader('guide_title', 'guide_sub', `<a class="btn secondary" href="#/settings">${App.icon(ar ? 'arrow-right' : 'arrow-left')}${t('backToSettings')}</a>`)}
        ${hero}
        ${App.ui.card(ar ? 'كل صفحة في النظام — ببساطة' : 'Every page — simply explained', tabs, { icon: 'layout-grid' })}
        <div class="grid two">
          ${App.ui.card(ar ? 'مين يستفيد وكيف؟' : 'Who benefits, and how?', roles, { icon: 'users' })}
          ${App.ui.card(ar ? 'سيناريو العرض على المدير التنفيذي (5 دقائق)' : 'Executive demo script (5 minutes)', demo + note, { icon: 'presentation' })}
        </div>`;
    },
    mount(root) {
      const b = root.querySelector('#g-jump');
      if (b) b.addEventListener('click', () => root.querySelector('#g-tabs').scrollIntoView({ behavior: 'smooth', block: 'start' }));
    }
  };
})(window);
