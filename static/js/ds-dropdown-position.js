/* ============================================================
   DS Dropdown Position — escapes clipping ancestors (.panel{overflow:hidden},
   .table-wrap{overflow:auto} needed for horizontal scroll on mobile) for
   the .reminder-menu / .export-menu-panel dropdowns used across the site.

   Earlier attempts at this fix also had the SCRIPT manage show/hide
   (display:block/none) with hover timers, to work around cases where the
   menu ended up positioned far from its button. That caused two separate
   regressions in production (menus not appearing, menus getting stuck
   open and blocking the next table row). Root cause of both: moving the
   menu horizontally away from its button broke the plain CSS
   ":hover"/"focus-within" continuity between button and menu.

   This version does the SMALLEST possible thing instead: it only ever
   changes "position" to "fixed" and recomputes top/left to match EXACTLY
   where the menu would have been positioned by plain CSS (left = the
   button's own left edge, top = just below the button, flipped above the
   button only when there isn't room below). No horizontal shift, no
   clamping, no display toggling — SHOW/HIDE stays entirely driven by the
   original ".reminder:hover .reminder-menu{display:block}" CSS rule in
   this file, exactly as it always worked before any of this. Because
   position:fixed is computed relative to the viewport, it escapes any
   ancestor's overflow:hidden/auto without needing to touch that CSS.
   ============================================================ */
(function () {
  "use strict";

  var SELECTOR = ".reminder, .export-menu";
  var MENU_SELECTOR = ".reminder-menu, .export-menu-panel";

  // أقرب عنصر أب بيقص المحتوى (overflow:hidden/auto/scroll) قبل الوصول
  // لـ body — هذا هو اللي يقص القائمة أصلًا لو انفتحت قريبة من حافته.
  // .panel-allow-overflow مُستثنى عمدًا (انظر الكلاس بـ base.html).
  function findClipAncestor(el) {
    var node = el.parentElement;
    while (node && node !== document.body) {
      if (!node.classList.contains("panel-allow-overflow")) {
        var cs = getComputedStyle(node);
        if (cs.overflow !== "visible" || cs.overflowY !== "visible") {
          return node;
        }
      }
      node = node.parentElement;
    }
    return null;
  }

  function reposition(container, menu) {
    var rect = container.getBoundingClientRect();
    var menuHeight = menu.offsetHeight || 80;
    var margin = 6;

    var naturalTop = rect.bottom + 4;
    var clipAncestor = findClipAncestor(container);
    var willBeClipped = false;
    if (clipAncestor) {
      var clipRect = clipAncestor.getBoundingClientRect();
      if (naturalTop + menuHeight > clipRect.bottom - margin) willBeClipped = true;
    }

    // ما فيه داعي نتدخل إطلاقًا لو القائمة أصلًا رح تظهر كاملة بوضعها
    // الطبيعي من CSS — نرجّعها لوضعها الافتراضي (لو كان فيها أي قيمة قديمة
    // من تدخل سابق) ونطلع، حتى ما يبقى أي موضع "ثابت" عالق بدون داعي.
    if (!willBeClipped) {
      if (menu.style.position) {
        menu.style.position = "";
        menu.style.top = "";
        menu.style.left = "";
      }
      return;
    }

    // نفس المحاذاة الأفقية اللي كانت موجودة أصلًا بـ CSS (left:0 بالنسبة
    // للزر) — بدون أي إزاحة جانبية، حتى ما تنفتح القائمة بعيدة عن الزر.
    var left = rect.left;

    // عموديًا: تفتح تحت الزر افتراضيًا (نفس المسافة اللي كانت بـ CSS)،
    // وتنقلب لفوق فقط لو ما فيه مساحة كافية تحت (قريبة من أسفل الشاشة).
    var top = naturalTop;
    if (top + menuHeight > window.innerHeight - margin && rect.top - menuHeight - 4 > margin) {
      top = rect.top - menuHeight - 4;
    }

    menu.style.position = "fixed";
    menu.style.top = top + "px";
    menu.style.left = left + "px";
  }

  function wireContainer(container) {
    if (container.__dsDropdownWired) return;
    container.__dsDropdownWired = true;
    var menu = container.querySelector(MENU_SELECTOR);
    if (!menu) return;

    // نعيد حساب الموضع قبل ما القائمة تظهر (CSS هو اللي يتحكم بالإظهار
    // فعليًا) — بدون أي تدخل بمنطق الإظهار/الإخفاء نفسه. وأيضًا عند الخروج،
    // حتى نضمن إن ما يبقى أي موضع قديم عالق على القائمة بعد إغلاقها.
    function update() {
      reposition(container, menu);
    }
    container.addEventListener("mouseenter", update);
    container.addEventListener("mouseleave", update);
    container.addEventListener("focusin", update);
    container.addEventListener("focusout", update);
    window.addEventListener("scroll", function () {
      if (getComputedStyle(menu).display !== "none") reposition(container, menu);
    }, true);
  }

  function init() {
    document.querySelectorAll(SELECTOR).forEach(wireContainer);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  // إعادة الربط بعد أي تحديث AJAX لمحتوى قائمة، حتى تعمل القوائم المنسدلة
  // الجديدة داخل صف مُستبدَل (مثل زر "تذكير" بعد تغيير صفحة/تصفية).
  document.addEventListener("ds-ajax-list:updated", init);
})();
