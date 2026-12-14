/* ALHABIB AI — Settings & data-source registry */
(function (global) {
  'use strict';
  const App = global.App, D = global.ALHABIB_DATA, Store = global.ReviewStore;
  const t = App.t;

  function registry() {
    const imp = Store.imported();
    const rows = [
      [App.lang === 'ar' ? 'معلومات المجمع (الاسم، المدينة، الروابط)' : 'Complex info (name, city, links)', 1, D.organization.source, D.organization.date, D.organization],
      [App.lang === 'ar' ? 'هيكل الأقسام' : 'Department structure', D.departments.length, D.departments[0].source, D.departments[0].date, D.departments[0]],
      [App.lang === 'ar' ? 'مراجعات توضيحية' : 'Illustrative reviews', D.illustrativeReviews.length, D.illustrativeReviews[0].source, D.illustrativeReviews[0].date + ' …', D.illustrativeReviews[0]],
      [App.lang === 'ar' ? 'مراجعات مستوردة (CSV/يدوي)' : 'Imported reviews (CSV/manual)', imp.length, imp.length ? Array.from(new Set(imp.map(r => r.source))).slice(0, 3).join(' · ') : '—', imp.length ? (imp[imp.length - 1].date || '—') : '—', { dataType: 'imported', verification: 'unverified' }],
      [App.lang === 'ar' ? 'مؤشرات الأداء الشهرية' : 'Monthly KPIs', D.monthly.length, D.monthly[0].source, D.months[0] + ' → ' + D.months[D.months.length - 1], D.monthly[0]],
      [App.lang === 'ar' ? 'رحلة المريض' : 'Patient journey', D.journey.length, D.journey[0].source, D.journey[0].date, D.journey[0]],
      [App.lang === 'ar' ? 'التشغيل والتأمين' : 'Operations & insurance', D.hourly.length + D.payers.length + D.insuranceMonthly.length, 'ALHABIB AI demo generator (simulated)', D.meta.generatedOn, { dataType: 'demo', verification: 'simulated' }],
      [App.lang === 'ar' ? 'فرص الإيرادات والمحاكي' : 'Revenue opportunities & simulator', D.opportunities.length, D.opportunities[0].source, D.opportunities[0].date, D.opportunities[0]]
    ];
    return App.ui.table([t('dataset'), t('records'), t('source'), t('date'), t('dataType'), t('verification')],
      rows.map(r => [`<strong>${App.esc(r[0])}</strong>`, `<span class="num">${r[1]}</span>`, `<small>${App.esc(r[2])}</small>`, `<span class="num">${App.esc(r[3])}</span>`,
        `<span class="badge dt-${r[4].dataType}">${t('dt_' + r[4].dataType)}</span>`, `<span class="badge vs-${r[4].verification}">${t('vs_' + r[4].verification)}</span>`]));
  }

  App.pages.settings = {
    render() {
      const o = D.organization;
      const themes = `<p class="muted" style="font-size:.86rem;margin-bottom:14px">${t('set_themeHint')}</p>
        <div class="theme-grid" role="radiogroup" aria-label="${App.esc(t('set_theme'))}">${App.THEMES.map(th => {
          const [side, prim, bg] = th.sw;
          return `<button type="button" class="theme-card" role="radio" aria-checked="${th.id === App.theme}" data-theme-id="${th.id}">
            <div class="prev" style="background:${bg}">
              <div class="s" style="background:${side};border-inline-end:1px solid rgba(0,0,0,.06)"><i class="a" style="background:${prim}"></i><i style="background:${side === '#ffffff' ? '#c9d5e8' : '#ffffff'}"></i><i style="background:${side === '#ffffff' ? '#c9d5e8' : '#ffffff'}"></i><i style="background:${side === '#ffffff' ? '#c9d5e8' : '#ffffff'}"></i></div>
              <div class="m"><div class="k"><span style="background:${th.id === 'midnight' ? '#1d2a3d' : '#ffffff'}"></span><span style="background:${th.id === 'midnight' ? '#1d2a3d' : '#ffffff'}"></span><span style="background:${th.id === 'midnight' ? '#1d2a3d' : '#ffffff'}"></span></div>
                <div class="bar" style="background:${th.id === 'midnight' ? '#1d2a3d' : '#ffffff'}"><b style="height:45%;background:${prim}"></b><b style="height:80%;background:${prim}"></b><b style="height:60%;background:${prim}"></b><b style="height:95%;background:${prim}"></b><b style="height:70%;background:${prim}"></b></div></div>
            </div>
            <div class="cap"><div><b>${App.L(th)}</b><small>${App.L(th, 'd')}</small></div>${App.icon('check-circle-2')}</div>
          </button>`; }).join('')}</div>`;

      return `${App.ui.pageHeader('set_title', 'set_sub')}
        ${App.ui.card(t('nav_guide'), `<div class="set-guide"><p class="muted">${t('guideCardText')}</p><a class="btn" href="#/guide">${App.icon('book-open')}${t('guideOpen')}</a></div>`, { icon: 'book-open', cls: 'set-guide-card' })}
        ${App.ui.card(t('set_theme'), themes, { icon: 'palette' })}
        <div class="grid two">
          ${App.ui.card(t('set_lang'), `<div class="seg" role="group">
              <button type="button" data-lang="ar" class="${App.lang === 'ar' ? 'active' : ''}">العربية (RTL)</button>
              <button type="button" data-lang="en" class="${App.lang === 'en' ? 'active' : ''}">English (LTR)</button></div>`, { icon: 'languages' })}
          ${App.ui.card(t('set_data'), `<p class="muted" style="font-size:.82rem;margin-bottom:12px">${t('set_privacyText')}</p>
              <div class="row"><button class="btn danger" id="set-reset" type="button">${App.icon('rotate-ccw')}${t('set_reset')}</button>
              <span class="muted num" style="font-size:.8rem">${t('src_imported')}: ${Store.imported().length}</span></div>`, { icon: 'database' })}
        </div>
        ${App.ui.card(t('set_registry'), registry(), { icon: 'list-checks', note: t('sourceNotice') })}
        <div class="grid three">
          ${App.ui.card(t('set_about'), `<p style="font-size:.85rem">${t('set_aboutText')}</p>`, { icon: 'info' })}
          ${App.ui.card(t('set_identity'), `<p style="font-size:.85rem">${t('set_identityText')}</p>`, { icon: 'palette' })}
          ${App.ui.card(App.lang === 'ar' ? 'المعلومات المرجعية' : 'Reference information', `<dl class="kv">
              <dt>${App.lang === 'ar' ? 'الاسم' : 'Name'}</dt><dd>${App.esc(App.lang === 'ar' ? o.nameAr : o.nameEn)}</dd>
              <dt>${App.lang === 'ar' ? 'المدينة' : 'City'}</dt><dd>${App.esc(App.lang === 'ar' ? o.cityAr : o.cityEn)}</dd>
              <dt>Web</dt><dd><a href="${o.website}" target="_blank" rel="noopener noreferrer">${o.website}</a></dd>
              <dt>Maps</dt><dd><a href="${o.maps}" target="_blank" rel="noopener noreferrer">Google Maps</a></dd>
              <dt>${t('verification')}</dt><dd><span class="badge vs-pending">${t('vs_pending')}</span></dd></dl>
              <p class="muted" style="font-size:.76rem;margin-top:10px">${App.esc(App.L(o, 'note'))}</p>`, { icon: 'building-2' })}
        </div>`;
    },
    mount(root) {
      root.querySelectorAll('.theme-card').forEach(b => b.addEventListener('click', () => App.setTheme(b.dataset.themeId)));
      root.querySelectorAll('[data-lang]').forEach(b => b.addEventListener('click', () => App.setLang(b.dataset.lang)));
      const resetBtn = document.getElementById('set-reset');
      let armed = null;
      resetBtn.addEventListener('click', () => {
        if (!armed) {
          const label = resetBtn.innerHTML;
          resetBtn.innerHTML = App.icon('alert-triangle') + App.esc(t('confirmAgain'));
          resetBtn.title = t('set_confirmReset'); App.toast(t('set_confirmReset'), 'error'); App.refreshIcons();
          armed = setTimeout(() => { armed = null; resetBtn.innerHTML = label; App.refreshIcons(); }, 4000);
          return;
        }
        clearTimeout(armed); armed = null;
        Store.clearImported();
        App.pages.revenue.reset();
        try { localStorage.removeItem('alhabib.theme'); } catch (e) { /* noop */ }
        App.theme = 'medical'; document.documentElement.setAttribute('data-theme', 'medical'); App.chartDefaults();
        try { sessionStorage.clear(); } catch (e) { /* noop */ }
        App.state = { period: 12, dept: 'all' };
        document.getElementById('demo-banner').hidden = false;
        App.toast(t('set_resetDone'));
        App.setLang('ar');
      });
    }
  };
})(window);
