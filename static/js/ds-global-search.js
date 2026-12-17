/* البحث العام في الشريط العلوي: اقتراحات فورية أثناء الكتابة، والأسهم و Enter للتنقل،
   و "/" أو Ctrl+K للانتقال لصندوق البحث من أي صفحة. */
(function () {
  var form = document.querySelector('.gs-box');
  if (!form) return;
  var input = form.querySelector('input[name="q"]');
  var drop = form.querySelector('.gs-drop');
  var url = form.getAttribute('data-suggest');
  var timer = null, seq = 0, active = -1;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c];
    });
  }
  function links() { return drop.querySelectorAll('a'); }
  function close() { drop.hidden = true; active = -1; }
  function mark(i) {
    var all = links();
    if (!all.length) return;
    active = (i + all.length) % all.length;
    all.forEach(function (a, n) { a.classList.toggle('on', n === active); });
    all[active].scrollIntoView({block: 'nearest'});
  }
  function render(data, q) {
    var html = '';
    (data.sections || []).forEach(function (s) {
      html += '<h6>' + esc(s.label) + '</h6>';
      s.items.forEach(function (it) {
        html += '<a href="' + esc(it.url) + '"><b>' + esc(it.title) + '</b>' +
          (it.subtitle ? '<span>' + esc(it.subtitle) + '</span>' : '') + '</a>';
      });
    });
    if (!html) html = '<div class="gs-none">لا توجد نتائج.</div>';
    html += '<a class="gs-all" href="' + esc(form.action) + '?q=' + encodeURIComponent(q) + '">كل النتائج لـ «' + esc(q) + '»</a>';
    drop.innerHTML = html;
    drop.hidden = false;
    active = -1;
  }
  function lookup() {
    var q = input.value.trim();
    if (q.length < 2) { close(); return; }
    var mine = ++seq;
    fetch(url + '?q=' + encodeURIComponent(q), {headers: {'X-Requested-With': 'XMLHttpRequest'}, credentials: 'same-origin'})
      .then(function (r) { return r.ok ? r.json() : {sections: []}; })
      .then(function (data) { if (mine === seq) render(data, q); })
      .catch(function () {});
  }
  input.addEventListener('input', function () { clearTimeout(timer); timer = setTimeout(lookup, 250); });
  input.addEventListener('focus', function () { if (drop.innerHTML && input.value.trim().length >= 2) drop.hidden = false; });
  input.addEventListener('keydown', function (e) {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (drop.hidden) lookup(); else mark(active + 1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); mark(active - 1); }
    else if (e.key === 'Escape') { close(); input.blur(); }
    else if (e.key === 'Enter' && active >= 0 && !drop.hidden) { e.preventDefault(); links()[active].click(); }
  });
  document.addEventListener('click', function (e) { if (!form.contains(e.target)) close(); });
  document.addEventListener('keydown', function (e) {
    var tag = (e.target && e.target.tagName) || '';
    var typing = /INPUT|TEXTAREA|SELECT/.test(tag) || (e.target && e.target.isContentEditable);
    if ((e.key === '/' && !typing) || ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K'))) {
      e.preventDefault();
      input.focus();
      input.select();
    }
  });
})();
