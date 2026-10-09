/* ============================================================
   DS Carousel — بدون مكتبات خارجية.
   - السحب باللمس: أصلي من المتصفح (overflow + scroll-snap).
   - السحب بالماوس: Pointer Events، ولا يُعتبر نقرة على "تفاصيل" بعد السحب.
   - الأسهم والنقاط تعمل بشكل صحيح مع RTL (اتجاه "التالي" = يسار في العربي).
   - تختفي الأسهم والنقاط تلقائيًا لو كل البطاقات ظاهرة.
   الاستخدام: <section data-dsc> ... <div class="dsc-track"> بطاقات </div> ...
   DSCarousel.init(root) بعد إضافة المحتوى.
   ============================================================ */
(function () {
  "use strict";
  var ICON_PREV = '<svg viewBox="0 0 24 24"><path d="m9 6 6 6-6 6"/></svg>';
  var ICON_NEXT = '<svg viewBox="0 0 24 24"><path d="m15 6-6 6 6 6"/></svg>';

  function isRTL(el) { return getComputedStyle(el).direction === "rtl"; }

  function setup(section) {
    var track = section.querySelector(".dsc-track:not(.dsc-loading)");
    if (!track || track.dataset.dscReady) return;
    track.dataset.dscReady = "1";
    var nav = section.querySelector(".dsc-nav");
    var dots = section.querySelector(".dsc-dots");
    var prev, next;
    if (nav) {
      nav.innerHTML = '<button type="button" class="dsc-arrow" data-dir="prev" aria-label="السابق">' + ICON_PREV + '</button>' +
                      '<button type="button" class="dsc-arrow" data-dir="next" aria-label="التالي">' + ICON_NEXT + '</button>';
      prev = nav.querySelector('[data-dir="prev"]');
      next = nav.querySelector('[data-dir="next"]');
    }
    track.setAttribute("tabindex", "0");
    track.setAttribute("role", "region");

    var rtl = isRTL(track);
    function sign() { return rtl ? -1 : 1; }                 // اتجاه التقدّم فيزيائيًا
    function pos() { return Math.abs(track.scrollLeft); }     // المسافة من البداية دائمًا موجبة
    function maxPos() { return Math.max(0, track.scrollWidth - track.clientWidth); }
    function step() {
      var card = track.children[0];
      if (!card) return track.clientWidth;
      var gap = parseFloat(getComputedStyle(track).columnGap || getComputedStyle(track).gap) || 0;
      var w = card.getBoundingClientRect().width + gap;
      var per = Math.max(1, Math.floor((track.clientWidth + gap + 1) / w));
      return per * w;                                          // صفحة كاملة من البطاقات الظاهرة
    }
    function goTo(p, smooth) {
      p = Math.max(0, Math.min(maxPos(), p));
      track.scrollTo({ left: sign() * p, behavior: smooth === false ? "auto" : "smooth" });
    }

    function pages() { var s = step(); return s ? Math.ceil(maxPos() / s - 0.01) + 1 : 1; }
    var MAX_DOTS = 8;   // أكثر من ذلك (غالبًا على الجوال) نعرض عدّاد "3 / 15" بدل نقاط كثيرة
    function buildDots() {
      if (!dots) return;
      var n = pages();
      if (n > MAX_DOTS) {
        if (!dots.querySelector(".dsc-counter")) dots.innerHTML = '<span class="dsc-counter"></span>';
        return;
      }
      if (dots.children.length !== n) {
        dots.innerHTML = "";
        for (var i = 0; i < n; i++) {
          var b = document.createElement("button");
          b.type = "button"; b.className = "dsc-dot"; b.setAttribute("aria-label", "الصفحة " + (i + 1));
          (function (idx) { b.addEventListener("click", function () { goTo(idx === n - 1 ? maxPos() : idx * step()); }); })(i);
          dots.appendChild(b);
        }
      }
    }
    function update() {
      var overflow = maxPos() > 2;
      if (nav) nav.hidden = !overflow;
      if (dots) dots.hidden = !overflow;
      if (!overflow) return;
      var p = pos(), m = maxPos();
      if (prev) prev.disabled = p <= 2;
      if (next) next.disabled = p >= m - 2;
      buildDots();
      var counter = dots && dots.querySelector(".dsc-counter");
      if (counter) {
        var total = pages();
        var cur = p >= m - 2 ? total : Math.round(p / (step() || 1)) + 1;
        counter.textContent = Math.min(cur, total) + " / " + total;
      } else if (dots) {
        var n = dots.children.length;
        var active = p >= m - 2 ? n - 1 : Math.round(p / (step() || 1));
        for (var i = 0; i < n; i++) dots.children[i].classList.toggle("active", i === Math.min(active, n - 1));
      }
    }

    if (prev) prev.addEventListener("click", function () { goTo(pos() - step()); });
    if (next) next.addEventListener("click", function () { goTo(pos() + step()); });
    track.addEventListener("keydown", function (e) {
      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
      e.preventDefault();
      var forward = rtl ? e.key === "ArrowLeft" : e.key === "ArrowRight";
      goTo(pos() + (forward ? step() : -step()));
    });

    var ticking = false;
    track.addEventListener("scroll", function () {
      if (ticking) return; ticking = true;
      requestAnimationFrame(function () { ticking = false; update(); });
    }, { passive: true });

    // ---- السحب بالماوس (اللمس يتولاه المتصفح) ----
    var down = false, moved = false, startX = 0, startLeft = 0, suppress = false;
    track.addEventListener("pointerdown", function (e) {
      if (e.pointerType !== "mouse" || e.button !== 0 || maxPos() <= 2) return;
      down = true; moved = false; startX = e.clientX; startLeft = track.scrollLeft;
    });
    window.addEventListener("pointermove", function (e) {
      if (!down) return;
      var dx = e.clientX - startX;
      if (!moved && Math.abs(dx) > 6) { moved = true; track.classList.add("dsc-dragging"); }
      if (moved) { track.scrollLeft = startLeft - dx; e.preventDefault(); }
    });
    window.addEventListener("pointerup", function () {
      if (!down) return;
      down = false;
      if (moved) {
        suppress = true;
        track.classList.remove("dsc-dragging");
        // نثبت على أقرب بطاقة بعد السحب
        var card = track.children[0];
        if (card) {
          var gap = parseFloat(getComputedStyle(track).columnGap) || 0;
          var w = card.getBoundingClientRect().width + gap;
          goTo(Math.round(pos() / w) * w);
        }
        setTimeout(function () { suppress = false; }, 50);
      }
    });
    // منع النقر بالخطأ على "تفاصيل" بعد السحب
    track.addEventListener("click", function (e) {
      if (suppress) { e.preventDefault(); e.stopPropagation(); suppress = false; }
    }, true);
    track.addEventListener("dragstart", function (e) { e.preventDefault(); });

    if (window.ResizeObserver) new ResizeObserver(function () { buildDots(); update(); }).observe(track);
    else window.addEventListener("resize", update);
    update();
  }

  window.DSCarousel = {
    init: function (root) {
      root = root || document;
      if (root.matches && root.matches("[data-dsc]")) { setup(root); return; }
      root.querySelectorAll("[data-dsc]").forEach(setup);
    }
  };
})();
