(function () {
  "use strict";

  var MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];
  var WEEKDAYS = ["ح", "ن", "ث", "ر", "خ", "ج", "س"]; // أحد..سبت
  var CAL_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4M16 3v4M3 10h18"/></svg>';
  var CHEV_L = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m9 6 6 6-6 6"/></svg>';
  var CHEV_R = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m15 6-6 6 6 6"/></svg>';

  function pad2(n) { return n < 10 ? "0" + n : "" + n; }
  function isoOf(y, m, d) { return y + "-" + pad2(m + 1) + "-" + pad2(d); }
  function parseIso(value) {
    if (!value) return null;
    var parts = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
    if (!parts) return null;
    return { y: parseInt(parts[1], 10), m: parseInt(parts[2], 10) - 1, d: parseInt(parts[3], 10) };
  }
  function formatDisplay(date) {
    if (!date) return "";
    return date.d + " " + MONTHS[date.m] + " " + date.y;
  }
  function sameDate(a, b) { return a && b && a.y === b.y && a.m === b.m && a.d === b.d; }

  var activePopup = null;

  function closeActive() {
    if (activePopup) {
      activePopup.el.classList.remove("is-open");
      activePopup.display.classList.remove("is-open");
      activePopup = null;
    }
  }

  document.addEventListener("click", function (e) {
    if (activePopup && !activePopup.el.contains(e.target) && !activePopup.display.contains(e.target)) {
      closeActive();
    }
  });
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") closeActive();
  });
  window.addEventListener("resize", closeActive);
  window.addEventListener("scroll", function (e) {
    if (activePopup && !activePopup.el.contains(e.target)) closeActive();
  }, true);

  function buildPicker(nativeInput) {
    var field = document.createElement("div");
    field.className = "ds-date-field";

    var display = document.createElement("button");
    display.type = "button";
    display.className = "ds-date-display";
    if (nativeInput.disabled) display.disabled = true;
    var textSpan = document.createElement("span");
    textSpan.className = "ds-date-text is-placeholder";
    textSpan.textContent = nativeInput.getAttribute("placeholder") || "اختر التاريخ";
    var iconSpan = document.createElement("span");
    iconSpan.className = "ds-date-icon";
    iconSpan.innerHTML = CAL_ICON;
    display.appendChild(textSpan);
    display.appendChild(iconSpan);

    nativeInput.parentNode.insertBefore(field, nativeInput);
    field.appendChild(display);
    nativeInput.classList.add("ds-date-native");
    field.appendChild(nativeInput);

    var popup = document.createElement("div");
    popup.className = "ds-datepicker-popup";
    // أي نقرة داخل التقويم (حتى لو أعاد الزر بناء محتوى اللوحة وأزال نفسه من الشجرة) يجب ألا
    // تصل لمستمع النقر خارج التقويم في document — وإلا يُغلق التقويم فورًا بعد تغيير الشهر.
    popup.addEventListener("click", function (e) { e.stopPropagation(); });
    document.body.appendChild(popup);

    var mode = "days"; // days | months | years
    var view = null;   // {y, m} currently displayed month
    var selected = parseIso(nativeInput.value);
    var yearsPageStart = null;

    function syncDisplay() {
      var d = parseIso(nativeInput.value);
      if (d) {
        textSpan.textContent = formatDisplay(d);
        textSpan.classList.remove("is-placeholder");
      } else {
        textSpan.textContent = nativeInput.getAttribute("placeholder") || "اختر التاريخ";
        textSpan.classList.add("is-placeholder");
      }
    }
    syncDisplay();
    // مزامنة النص المعروض مع قيمة الحقل الحقيقية عند تغييرها من كود خارجي
    // (مثلاً تعبئة نموذج التعديل أو form.reset()). بدونها يبقى التاريخ القديم
    // ظاهرًا للمستخدم بينما الحقل فارغ، فيُحفظ بدون تاريخ.
    field._dsSync = syncDisplay;
    nativeInput.addEventListener("change", syncDisplay);

    function setValue(y, m, d) {
      nativeInput.value = isoOf(y, m, d);
      selected = { y: y, m: m, d: d };
      syncDisplay();
      nativeInput.dispatchEvent(new Event("input", { bubbles: true }));
      nativeInput.dispatchEvent(new Event("change", { bubbles: true }));
    }

    function render() {
      if (mode === "years") return renderYears();
      if (mode === "months") return renderMonths();
      return renderDays();
    }

    function head(titleHtml, onPrev, onNext) {
      var head = document.createElement("div");
      head.className = "ds-dp-head";
      var prev = document.createElement("button");
      prev.type = "button"; prev.className = "ds-dp-nav"; prev.innerHTML = CHEV_R;
      prev.addEventListener("click", onPrev);
      var next = document.createElement("button");
      next.type = "button"; next.className = "ds-dp-nav"; next.innerHTML = CHEV_L;
      next.addEventListener("click", onNext);
      var title = document.createElement("div");
      title.className = "ds-dp-title";
      title.innerHTML = titleHtml;
      title.addEventListener("click", function () {
        if (mode === "days") { mode = "months"; render(); }
        else if (mode === "months") { mode = "years"; yearsPageStart = Math.floor(view.y / 12) * 12; render(); }
      });
      head.appendChild(prev); head.appendChild(title); head.appendChild(next);
      return head;
    }

    function foot() {
      var foot = document.createElement("div");
      foot.className = "ds-dp-foot";
      var today = document.createElement("button");
      today.type = "button"; today.textContent = "اليوم";
      today.addEventListener("click", function () {
        var now = new Date();
        view = { y: now.getFullYear(), m: now.getMonth() };
        mode = "days";
        setValue(now.getFullYear(), now.getMonth(), now.getDate());
        render();
      });
      var clear = document.createElement("button");
      clear.type = "button"; clear.className = "ds-dp-clear"; clear.textContent = "مسح";
      clear.addEventListener("click", function () {
        nativeInput.value = "";
        selected = null;
        syncDisplay();
        nativeInput.dispatchEvent(new Event("input", { bubbles: true }));
        nativeInput.dispatchEvent(new Event("change", { bubbles: true }));
        closeActive();
      });
      foot.appendChild(today); foot.appendChild(clear);
      return foot;
    }

    function renderDays() {
      popup.innerHTML = "";
      popup.appendChild(head(MONTHS[view.m] + " " + view.y,
        function () { view.m--; if (view.m < 0) { view.m = 11; view.y--; } render(); },
        function () { view.m++; if (view.m > 11) { view.m = 0; view.y++; } render(); }
      ));
      var weekRow = document.createElement("div");
      weekRow.className = "ds-dp-weekdays";
      WEEKDAYS.forEach(function (w) { var s = document.createElement("span"); s.textContent = w; weekRow.appendChild(s); });
      popup.appendChild(weekRow);

      var daysGrid = document.createElement("div");
      daysGrid.className = "ds-dp-days";
      var firstOfMonth = new Date(view.y, view.m, 1);
      var startOffset = firstOfMonth.getDay(); // 0=Sunday
      var daysInMonth = new Date(view.y, view.m + 1, 0).getDate();
      var daysInPrevMonth = new Date(view.y, view.m, 0).getDate();
      var today = new Date();
      var cells = [];
      for (var i = 0; i < startOffset; i++) {
        var pm = view.m - 1, py = view.y; if (pm < 0) { pm = 11; py--; }
        cells.push({ y: py, m: pm, d: daysInPrevMonth - startOffset + i + 1, outside: true });
      }
      for (var d = 1; d <= daysInMonth; d++) cells.push({ y: view.y, m: view.m, d: d, outside: false });
      while (cells.length % 7 !== 0 || cells.length < 42) {
        var last = cells[cells.length - 1];
        var nd = last.d + 1, nm = last.m, ny = last.y;
        var dim = new Date(ny, nm + 1, 0).getDate();
        if (nd > dim) { nd = 1; nm++; if (nm > 11) { nm = 0; ny++; } }
        cells.push({ y: ny, m: nm, d: nd, outside: true });
        if (cells.length >= 42) break;
      }
      cells.forEach(function (c) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "ds-dp-day" + (c.outside ? " is-outside" : "");
        if (c.y === today.getFullYear() && c.m === today.getMonth() && c.d === today.getDate()) btn.classList.add("is-today");
        if (sameDate(selected, c)) btn.classList.add("is-selected");
        btn.textContent = c.d;
        btn.addEventListener("click", function () {
          view = { y: c.y, m: c.m };
          setValue(c.y, c.m, c.d);
          closeActive();
        });
        daysGrid.appendChild(btn);
      });
      popup.appendChild(daysGrid);
      popup.appendChild(foot());
    }

    function renderMonths() {
      popup.innerHTML = "";
      popup.appendChild(head("" + view.y,
        function () { view.y--; render(); },
        function () { view.y++; render(); }
      ));
      var grid = document.createElement("div");
      grid.className = "ds-dp-grid-picker";
      MONTHS.forEach(function (name, idx) {
        var btn = document.createElement("button");
        btn.type = "button"; btn.textContent = name;
        if (selected && selected.y === view.y && selected.m === idx) btn.classList.add("is-current");
        btn.addEventListener("click", function () { view.m = idx; mode = "days"; render(); });
        grid.appendChild(btn);
      });
      popup.appendChild(grid);
    }

    function renderYears() {
      popup.innerHTML = "";
      popup.appendChild(head(yearsPageStart + " – " + (yearsPageStart + 11),
        function () { yearsPageStart -= 12; render(); },
        function () { yearsPageStart += 12; render(); }
      ));
      var grid = document.createElement("div");
      grid.className = "ds-dp-grid-picker";
      for (var y = yearsPageStart; y < yearsPageStart + 12; y++) {
        (function (yy) {
          var btn = document.createElement("button");
          btn.type = "button"; btn.textContent = yy;
          if (view.y === yy) btn.classList.add("is-current");
          btn.addEventListener("click", function () { view.y = yy; mode = "months"; render(); });
          grid.appendChild(btn);
        })(y);
      }
      popup.appendChild(grid);
    }

    function open() {
      if (display.disabled) return;
      if (activePopup && activePopup.el === popup) { closeActive(); return; }
      closeActive();
      var base = selected || parseIso(nativeInput.value) || (function () { var n = new Date(); return { y: n.getFullYear(), m: n.getMonth(), d: n.getDate() }; })();
      view = { y: base.y, m: base.m };
      mode = "days";
      render();

      var rect = display.getBoundingClientRect();
      var popW = 288;
      var top = rect.bottom + 6;
      var left = rect.left;
      if (left + popW > window.innerWidth - 8) left = window.innerWidth - popW - 8;
      if (left < 8) left = 8;
      if (top + 340 > window.innerHeight) top = Math.max(8, rect.top - 346);
      popup.style.top = top + "px";
      popup.style.left = left + "px";

      popup.classList.add("is-open");
      display.classList.add("is-open");
      activePopup = { el: popup, display: display };
    }

    display.addEventListener("click", function (e) { e.stopPropagation(); open(); });
  }

  // form.reset() يحدث بعد حدث reset مباشرة، لذلك نؤجل المزامنة قليلًا.
  document.addEventListener("reset", function () {
    setTimeout(function () {
      document.querySelectorAll(".ds-date-field").forEach(function (f) { if (f._dsSync) f._dsSync(); });
    }, 0);
  }, true);

  function init() {
    var inputs = document.querySelectorAll('input[type="date"]:not(.ds-date-native)');
    inputs.forEach(function (input) {
      if (input.closest(".ds-date-field")) return;
      buildPicker(input);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
