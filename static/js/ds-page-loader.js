/* ============================================================
   DS Page Loader — top progress bar + lightweight skeleton
   ------------------------------------------------------------
   DS is a classic server-rendered Flask app (full page reloads,
   not a single-page app), so this script does NOT intercept or
   replace navigation. It only shows a visual "something is
   happening" cue (a thin progress bar + a skeleton silhouette)
   the instant the user triggers a real navigation, and hides it
   again once a new page has actually painted, on back/forward
   restores from bfcache, and after a safety timeout so it can
   never get stuck.
   ============================================================ */
(function () {
  "use strict";

  var bar = document.getElementById("ds-progress-bar");
  var skeleton = document.getElementById("ds-skeleton-overlay");
  if (!bar) return; // markup not present on this page (e.g. auth screens) — nothing to do

  var SAFETY_TIMEOUT_MS = 9000;
  var barTimer = null;
  var safetyTimer = null;
  var active = false;

  function showLoader() {
    if (active) return;
    active = true;
    clearTimeout(barTimer);
    clearTimeout(safetyTimer);
    bar.classList.remove("ds-done");
    bar.style.width = "0%";
    // Force reflow so the transition from 0% actually runs.
    // eslint-disable-next-line no-unused-expressions
    bar.offsetWidth;
    bar.classList.add("ds-active");
    requestAnimationFrame(function () {
      bar.style.width = "35%";
    });
    barTimer = setTimeout(function () {
      if (active) bar.style.width = "72%";
    }, 220);
    barTimer = setTimeout(function () {
      if (active) bar.style.width = "90%";
    }, 900);
    if (skeleton) skeleton.classList.add("ds-active");
    safetyTimer = setTimeout(hideLoader, SAFETY_TIMEOUT_MS);
  }

  function hideLoader(instant) {
    active = false;
    clearTimeout(barTimer);
    clearTimeout(safetyTimer);
    if (instant) {
      bar.classList.remove("ds-active", "ds-done");
      bar.style.transition = "none";
      bar.style.width = "0%";
      // Re-enable the transition on the next tick for future navigations.
      requestAnimationFrame(function () {
        bar.style.transition = "";
      });
    } else {
      bar.classList.add("ds-done");
      setTimeout(function () {
        bar.classList.remove("ds-active", "ds-done");
        bar.style.width = "0%";
      }, 400);
    }
    if (skeleton) skeleton.classList.remove("ds-active");
  }

  function isModifiedClick(ev) {
    return ev.defaultPrevented || ev.button !== 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey;
  }

  function sameOrigin(url) {
    try {
      return new URL(url, window.location.href).origin === window.location.origin;
    } catch (e) {
      return false;
    }
  }

  function isExcludedLink(link, href) {
    if (!href) return true;
    if (link.target && link.target !== "_self") return true; // opens elsewhere, current page stays
    if (link.hasAttribute("download")) return true;
    if (link.classList.contains("no-page-loader")) return true;
    if (link.classList.contains("report-export-link")) return true; // has its own export overlay
    if (link.closest && link.closest(".no-page-loader")) return true;
    if (href.charAt(0) === "#") return true;
    if (/^(mailto:|tel:|javascript:)/i.test(href)) return true;
    if (/wa\.me|api\.whatsapp\.com/i.test(href)) return true;
    if (!sameOrigin(href)) return true; // external link — leaving the app entirely
    return false;
  }

  // ملاحظة مهمة: كلا المستمعين هنا يعملان في "مرحلة الفقاعة" (bubble phase)
  // وليس "مرحلة الالتقاط" (capture phase) عمدًا. حدث كان يجعل هذا الملف
  // يُظهر شاشة التحميل (والهيكل التقريبي الذي يغطي كل محتوى الصفحة) حتى مع
  // نماذج/روابط تُدار فعليًا عبر AJAX (ds-confirm.js، ds-ajax-save.js،
  // ds-ajax-list.js) بدون أي تنقّل حقيقي بين الصفحات — لأن مستمعًا في مرحلة
  // الالتقاط على document يعمل *قبل* وصول الحدث إلى العنصر الهدف نفسه، أي
  // قبل أن يستطيع ds-confirm.js أو غيره استدعاء preventDefault()، فتظهر
  // شاشة التحميل فورًا وتبقى ظاهرة (تُخفي المحتوى بالكامل) لعدة ثوانٍ إلى
  // أن تنتهي المهلة الأمنية (SAFETY_TIMEOUT_MS)، رغم أن الحفظ تم فعليًا
  // بنجاح خلال أجزاء من الثانية عبر fetch. بجعل المستمع هنا في مرحلة
  // الفقاعة، يعمل *بعد* كل معالجات الحفظ عبر AJAX (التي تستدعي
  // preventDefault على الفورم نفسه أو على عنصر أقرب)، فيرى الفحص أدناه
  // (ev.defaultPrevented) القيمة الصحيحة. كما نتجاهل صراحةً أي نموذج
  // تتولاه هذه الآليات، حتى لو اختلف ترتيب تحميل الملفات مستقبلاً.
  document.addEventListener(
    "click",
    function (ev) {
      var link = ev.target.closest && ev.target.closest("a[href]");
      if (!link) return;
      if (isModifiedClick(ev)) return;
      if (link.classList.contains("ajax-nav")) return; // يتولاها ds-ajax-list.js عبر fetch، بدون تنقّل حقيقي
      var href = link.getAttribute("href");
      if (isExcludedLink(link, href)) return;
      showLoader();
    },
    false
  );

  document.addEventListener(
    "submit",
    function (ev) {
      var form = ev.target;
      if (!form || form.tagName !== "FORM") return;
      if (ev.defaultPrevented) return;
      if (form.classList.contains("no-page-loader")) return;
      if (form.classList.contains("ajax-form")) return; // يتولاها ds-ajax-list.js عبر fetch
      if (form.hasAttribute("data-ajax-save")) return; // يتولاها ds-ajax-save.js عبر fetch
      // فورم فيه data-confirm: أول حدث submit طبيعي (قبل تأكيد المستخدم من
      // النافذة المنبثقة) لا يمثل تنقّلاً حقيقيًا مطلقًا — سيُلغى بواسطة
      // ds-confirm.js فورًا. أما إعادة الإرسال الفعلية بعد التأكيد (عندما لا
      // يكون للفورم ajax-form ولا data-ajax-save، أي أنه تنقّل حقيقي فعلاً)
      // فتُعلَّم بـ form.__dsConfirmed قبل استدعاء requestSubmit، فنسمح
      // لشريط التحميل بالظهور حينها كالمعتاد.
      if (form.hasAttribute("data-confirm") && !form.__dsConfirmed) return;
      showLoader();
    },
    false
  );

  // Covers back/forward navigation, manual reload and address-bar entry,
  // which never fire our click/submit handlers above.
  window.addEventListener("beforeunload", function () {
    showLoader();
  });

  // A page restored from the browser's back/forward cache (bfcache) is
  // already fully painted, so the loader must clear instantly — this is
  // the exact case the spec calls out to avoid a stuck indicator.
  window.addEventListener("pageshow", function () {
    hideLoader(true);
  });

  // On first load of every new page, clear any loader state left over
  // from the click that navigated here, and let the content ease in
  // instead of popping onto the screen.
  window.addEventListener("DOMContentLoaded", function () {
    hideLoader(true);
    var main = document.querySelector(".main");
    if (main) {
      main.classList.add("ds-content-ready");
    }
  });
})();
