/* ============================================================
   DS Ajax Save — for a "save" form whose result doesn't change what's
   on screen (a permissions matrix that's already reflected in its own
   checkboxes, for example): submits via fetch instead of a full page
   navigation, and shows the server's confirmation as a centered toast
   (window.DSToast.show) instead of reloading the whole page to display
   the flash message. Falls back to a normal submit on any failure.

   Usage: <form data-ajax-save method="post" action="...">…</form>
   The server must, when it sees the X-Requested-With header, return
   JSON: {"message": "...", "category": "success"|"error"|"info"}
   instead of a flash()+redirect (see _ajax_or_redirect in app.py).

   Works together with ds-confirm.js: a form that also has data-confirm
   is submitted through this module only AFTER the user confirms (see
   the data-ajax-save check inside ds-confirm.js's wireForms). A form
   with data-ajax-save alone (no confirmation needed) is intercepted
   directly by this file's own submit listener below.
   ============================================================ */
(function () {
  "use strict";

  function submit(form) {
    var loadingTarget = form.closest(".panel") || form;
    loadingTarget.classList.add("ds-ajax-saving");
    fetch(form.getAttribute("action") || window.location.href, {
      method: "POST",
      headers: { "X-Requested-With": "XMLHttpRequest" },
      body: new FormData(form),
    })
      .then(function (resp) {
        if (!resp.ok) throw new Error("bad response");
        return resp.json();
      })
      .then(function (data) {
        loadingTarget.classList.remove("ds-ajax-saving");
        if (data && data.message && window.DSToast) {
          window.DSToast.show(data.message, data.category || "success");
        }
        form.dispatchEvent(new CustomEvent("ds-ajax-save:done", { bubbles: true, detail: data }));
      })
      .catch(function () {
        loadingTarget.classList.remove("ds-ajax-saving");
        // أي فشل (شبكة، خطأ سيرفر، استجابة غير متوقعة) يرجع للسلوك الأصلي
        // المضمون: إرسال النموذج عاديًا كما لو أن هذا الملف غير موجود.
        form.submit();
      });
  }

  window.DSAjaxSave = { submit: submit };

  document.addEventListener("submit", function (e) {
    var form = e.target;
    if (!form.hasAttribute || !form.hasAttribute("data-ajax-save")) return;
    if (form.hasAttribute("data-confirm")) return; // يتولاها ds-confirm.js بعد التأكيد
    e.preventDefault();
    submit(form);
  });
})();
