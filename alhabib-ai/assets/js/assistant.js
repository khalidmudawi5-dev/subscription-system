/* ALHABIB AI — Smart Patient Assistant (simulation)
   Administrative guidance only: no diagnosis, no prescriptions, no real booking,
   no collection of personal data. */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, A = global.Analyzer;
  const t = App.t;
  let log = [];          // [{role, key|html, vars}]
  let mode = 'menu';     // menu | specialties | faq | route

  const MEDICAL_KW = ['دواء','علاج','جرعه','جرعة','وصفه','وصفة','تشخيص','وش عندي','ايش عندي','مضاد','حبوب','medicine','medication','dose','diagnos','prescri','treatment','what do i have','antibiotic','pill'];
  const GREET_KW = ['مرحبا','السلام','اهلا','أهلا','هلا','hello','hi','hey','salam'];

  const push = (role, html) => log.push({ role, html });

  function reply(key, vars) { push('bot', App.esc(t(key, vars))); }

  function menuButtons() {
    if (mode === 'specialties') {
      return D.departments.map(d => `<button class="chip" type="button" data-dept="${d.id}">${App.icon(d.icon)}${App.L(d)}</button>`).join('') + back();
    }
    if (mode === 'faq') {
      return D.faq.map(q => `<button class="chip" type="button" data-faq="${q.id}">${App.icon('help-circle')}${App.L(q)}</button>`).join('') + back();
    }
    return [['specialties', 'stethoscope', 'as_specialties'], ['book', 'calendar-check', 'as_book'], ['faq', 'help-circle', 'as_faq'],
      ['contact', 'map-pin', 'as_contact'], ['route', 'compass', 'as_route']]
      .map(([a, ic, k]) => `<button class="chip" type="button" data-act="${a}">${App.icon(ic)}${t(k)}</button>`).join('') +
      `<button class="chip" type="button" data-act="restart">${App.icon('rotate-ccw')}${t('as_restart')}</button>`;
  }
  const back = () => `<button class="chip" type="button" data-act="menu">${App.icon(App.lang === 'ar' ? 'arrow-right' : 'arrow-left')}${App.lang === 'ar' ? 'القائمة' : 'Menu'}</button>`;

  function contactHtml() {
    const o = D.organization;
    return App.esc(t('as_contactInfo', { name: App.lang === 'ar' ? o.nameAr : o.nameEn, city: App.lang === 'ar' ? o.cityAr : o.cityEn })) + '\n' +
      App.esc(t('as_contactNote')) +
      `<div class="links"><a href="${o.website}" target="_blank" rel="noopener noreferrer">${App.icon('globe')}${t('as_website')}</a>
       <a href="${o.maps}" target="_blank" rel="noopener noreferrer">${App.icon('map')}${t('as_maps')}</a></div>`;
  }

  function act(a) {
    switch (a) {
      case 'specialties': mode = 'specialties'; push('user', App.esc(t('as_specialties'))); reply('as_specIntro'); break;
      case 'book': mode = 'menu'; push('user', App.esc(t('as_book'))); push('bot', App.esc(App.L(D.faq[0], 'a')) + '\n\n' + App.esc(t('as_bookNote'))); break;
      case 'faq': mode = 'faq'; push('user', App.esc(t('as_faq'))); push('bot', App.esc(App.lang === 'ar' ? 'اختر سؤالاً:' : 'Pick a question:')); break;
      case 'contact': mode = 'menu'; push('user', App.esc(t('as_contact'))); push('bot', contactHtml()); break;
      case 'route': mode = 'route'; push('user', App.esc(t('as_route'))); reply('as_routeAsk'); break;
      case 'restart': log = []; mode = 'menu'; break;
      default: mode = 'menu';
    }
    render();
  }

  function handleText(text) {
    text = String(text || '').trim();
    if (!text) return;
    push('user', App.esc(text));
    const n = ' ' + A.norm(text) + ' ';
    const has = (list) => list.some(k => n.indexOf(A.norm(k)) !== -1);

    if (A.isEmergency(text)) { reply('as_emergency'); }
    else if (has(MEDICAL_KW)) {
      reply('as_noMedical');
      const d = A.routeDepartment(text);
      if (d) reply('as_routeResult', { d: App.deptName(d) });
    }
    else if (mode === 'route' || A.routeDepartment(text)) {
      const d = A.routeDepartment(text);
      if (d) reply('as_routeResult', { d: App.deptName(d) }); else reply('as_routeNone');
      mode = 'menu';
    }
    else if (has(['حجز','موعد','احجز','book','appointment'])) { push('bot', App.esc(App.L(D.faq[0], 'a')) + '\n\n' + App.esc(t('as_bookNote'))); }
    else if (has(['تامين','insurance'])) { push('bot', App.esc(App.L(D.faq[1], 'a'))); }
    else if (has(['دوام','اوقات','ساعات','hours','open','time'])) { push('bot', App.esc(App.L(D.faq[3], 'a'))); }
    else if (has(['موقع','وين','عنوان','تواصل','رقم','هاتف','location','address','where','contact','phone'])) { push('bot', contactHtml()); }
    else if (has(['اليوم الواحد','day surgery','same day'])) { push('bot', App.esc(App.L(D.faq[4], 'a'))); }
    else if (has(GREET_KW)) { reply('as_welcome'); }
    else { reply('as_fallback'); }
    render();
  }

  function render() {
    const host = document.getElementById('as-log');
    if (!host) return;
    host.innerHTML = `<div class="msg bot"><span class="av">${App.icon('bot')}</span><div class="bubble">${App.esc(t('as_welcome'))}</div></div>` +
      log.map(m => `<div class="msg ${m.role}"><span class="av">${App.icon(m.role === 'user' ? 'user' : 'bot')}</span><div class="bubble">${m.html}</div></div>`).join('');
    document.getElementById('as-quick').innerHTML = menuButtons();
    App.refreshIcons();
    host.scrollTop = host.scrollHeight;
  }

  App.pages.assistant = {
    render() {
      return `${App.ui.pageHeader('as_title', 'as_sub')}
        <div class="grid wide-left">
          <div class="phone-frame">
            <div class="phone-head"><img src="assets/images/mark.svg" alt="" width="32" height="32"><div><strong>ALHABIB AI</strong><br><small class="muted">${t('as_title')}</small></div><span class="spacer"></span><span class="online" title="Demo"></span></div>
            <div class="chat" style="height:min(62vh,560px);min-height:420px">
              <div class="chat-log" id="as-log" aria-live="polite"></div>
              <div class="quick" id="as-quick"></div>
              <form class="chat-input" id="as-form"><input class="input" id="as-input" dir="auto" autocomplete="off" maxlength="300" placeholder="${App.esc(t('as_placeholder'))}">
              <button class="btn" type="submit" aria-label="${t('send')}">${App.icon('send')}</button></form>
            </div>
          </div>
          <div>
            ${App.ui.card(App.lang === 'ar' ? 'ضوابط المساعد' : 'Assistant guardrails', `<ul class="list-steps">
              ${(App.lang === 'ar' ? ['لا يقدم تشخيصاً طبياً أو وصفات أو جرعات.', 'يوجّه المريض إدارياً إلى القسم المناسب فقط.', 'يحوّل الحالات الطارئة فوراً إلى 997 / 911.', 'لا يعرض مواعيد متاحة ولا ينشئ حجوزات فعلية.', 'لا يطلب ولا يحفظ أي بيانات شخصية أو صحية.', 'معلومات المجمع مرجعية وبانتظار التحقق.']
                : ['No medical diagnosis, prescriptions or doses.', 'Routes patients administratively only.', 'Redirects emergencies immediately to 997 / 911.', 'Shows no available slots and creates no real bookings.', 'Requests and stores no personal or health data.', 'Complex information is reference-only, pending verification.'])
                .map((x, i) => `<li><span class="n">${i + 1}</span><span>${x}</span></li>`).join('')}</ul>`, { icon: 'shield-check' })}
            ${App.ui.card(App.lang === 'ar' ? 'جرّب هذه الرسائل' : 'Try these messages', `<div class="chips">
              ${(App.lang === 'ar' ? ['عندي ألم في الركبة', 'أبغى أحجز موعد أسنان', 'هل تقبلون التأمين؟', 'وش الدواء المناسب للصداع؟', 'عندي ألم في الصدر', 'وين موقعكم؟']
                : ['I have knee pain', 'I want to book a dental visit', 'Do you accept insurance?', 'Which medicine for a headache?', 'I have chest pain', 'Where are you located?'])
                .map(x => `<button class="chip" type="button" data-try="${App.esc(x)}">${App.esc(x)}</button>`).join('')}</div>`, { icon: 'flask-conical' })}
            <div class="notice warn" style="margin-top:16px">${App.icon('info')}<span>${t('as_disclaimer')}</span></div>
          </div>
        </div>`;
    },
    mount(root) {
      render();
      root.addEventListener('click', e => {
        const b = e.target.closest('button'); if (!b) return;
        if (b.dataset.act) act(b.dataset.act);
        else if (b.dataset.dept) { push('user', App.esc(App.deptName(b.dataset.dept))); reply('as_specInfo', { d: App.deptName(b.dataset.dept) }); render(); }
        else if (b.dataset.faq) { const q = D.faq.find(x => x.id === b.dataset.faq); push('user', App.esc(App.L(q))); push('bot', App.esc(App.L(q, 'a'))); render(); }
        else if (b.dataset.try) handleText(b.dataset.try);
      });
      document.getElementById('as-form').addEventListener('submit', e => {
        e.preventDefault(); const i = document.getElementById('as-input'); handleText(i.value); i.value = '';
      });
    },
    handleText
  };
})(window);
