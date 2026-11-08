/* ============================================================
   DS Confirm — replaces window.confirm() with a small styled
   modal that matches the rest of DS, wired declaratively via
   data attributes so no page needs its own JS for this:

     <form data-confirm="حذف العنصر نهائيًا؟">…</form>
       -> confirmed before the form submits

     <button data-confirm="توليد مفتاح جديد؟" data-confirm-tone="primary"
             data-confirm-label="توليد">…</button>
       -> confirmed before the button's own click action runs
          (works with formaction/formmethod overrides too)

     <select data-confirm="إضافة مدينة “{value}”؟" data-confirm-label="إضافة">…</select>
       -> confirmed before an auto-submitting select's chosen
          value is actually submitted; reverts to blank if
          cancelled. {value} is replaced with the option's text.

   window.DSConfirm.ask(message, {label, tone}) is also available
   for any script that wants the same modal directly.
   ============================================================ */
(function () {
  "use strict";

  var overlay, box, msgEl, okBtn, cancelBtn, pendingResolve;

  function ensureModal() {
    if (overlay) return;
    overlay = document.createElement("div");
    overlay.className = "ds-confirm-overlay";
    overlay.innerHTML =
      '<div class="ds-confirm-box" role="alertdialog" aria-modal="true">' +
        '<div class="ds-confirm-icon">!</div>' +
        '<div class="ds-confirm-msg"></div>' +
        '<div class="ds-confirm-actions">' +
          '<button type="button" class="btn btn-light ds-confirm-cancel">إلغاء</button>' +
          '<button type="button" class="btn btn-danger ds-confirm-ok">تأكيد</button>' +
        "</div>" +
      "</div>";
    document.body.appendChild(overlay);
    box = overlay.querySelector(".ds-confirm-box");
    msgEl = overlay.querySelector(".ds-confirm-msg");
    okBtn = overlay.querySelector(".ds-confirm-ok");
    cancelBtn = overlay.querySelector(".ds-confirm-cancel");

    okBtn.addEventListener("click", function () { close(true); });
    cancelBtn.addEventListener("click", function () { close(false); });
    overlay.addEventListener("click", function (e) { if (e.target === overlay) close(false); });
    document.addEventListener("keydown", function (e) {
      if (overlay.classList.contains("show") && e.key === "Escape") close(false);
    });
  }

  function close(result) {
    overlay.classList.remove("show");
    setTimeout(function () { overlay.style.display = "none"; }, 160);
    if (pendingResolve) {
      var resolve = pendingResolve;
      pendingResolve = null;
      resolve(result);
    }
  }

  function ask(message, opts) {
    opts = opts || {};
    ensureModal();
    msgEl.textContent = message;
    okBtn.textContent = opts.label || "تأكيد";
    okBtn.className = "btn ds-confirm-ok " + (opts.tone === "primary" ? "btn-primary" : "btn-danger");
    box.className = "ds-confirm-box " + (opts.tone === "primary" ? "tone-primary" : "tone-danger");
    // opts.info: رسالة تنبيه فقط (زر واحد بدون "إلغاء")
    cancelBtn.style.display = opts.info ? "none" : "";
    overlay.querySelector(".ds-confirm-icon").textContent = opts.info ? "i" : "!";
    overlay.style.display = "flex";
    requestAnimationFrame(function () { overlay.classList.add("show"); });
    return new Promise(function (resolve) { pendingResolve = resolve; });
  }

  window.DSConfirm = { ask: ask };

  function wireForms() {
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      if (form.__dsConfirmWired) return;
      form.__dsConfirmWired = true;
      form.addEventListener("submit", function (e) {
        if (form.__dsConfirmed) { form.__dsConfirmed = false; return; }
        e.preventDefault();
        var message = form.getAttribute("data-confirm");
        var label = form.getAttribute("data-confirm-label") || undefined;
        var tone = form.getAttribute("data-confirm-tone") || undefined;
        ask(message, { label: label, tone: tone }).then(function (ok) {
          if (!ok) return;
          // فورم داخل قائمة/قسم يُدار عبر ds-ajax-list.js (مثل صف في جدول
          // يُستبدل بعد الحذف/التبديل): يُرسل عبره مباشرة بدل الإرسال الطبيعي،
          // حتى لا يحصل تحديث جزئي مزدوج أو تحميل كامل غير مقصود للصفحة.
          if (form.classList.contains("ajax-form") && window.DSAjaxList && window.DSAjaxList.submitForm(form)) {
            return;
          }
          // نموذج "حفظ" لا يغيّر ما هو ظاهر على الشاشة (كمصفوفة صلاحيات محفوظة
          // بالفعل في نفس الخانات) يُرسل عبر ds-ajax-save.js بدل تحديث الصفحة
          // كاملة فقط لعرض رسالة النجاح.
          if (form.hasAttribute("data-ajax-save") && window.DSAjaxSave) {
            window.DSAjaxSave.submit(form);
            return;
          }
          form.__dsConfirmed = true;
          if (form.requestSubmit) form.requestSubmit();
          else form.submit();
        });
      });
    });
  }

  function wireButtons() {
    document.querySelectorAll("button[data-confirm]").forEach(function (btn) {
      if (btn.__dsConfirmWired) return;
      btn.__dsConfirmWired = true;
      btn.addEventListener("click", function (e) {
        if (btn.__dsConfirmed) { btn.__dsConfirmed = false; return; }
        var form = btn.form;
        if (!form) return;
        e.preventDefault();
        var message = btn.getAttribute("data-confirm");
        var label = btn.getAttribute("data-confirm-label") || undefined;
        var tone = btn.getAttribute("data-confirm-tone") || undefined;
        ask(message, { label: label, tone: tone }).then(function (ok) {
          if (ok) {
            btn.__dsConfirmed = true;
            if (form.requestSubmit) form.requestSubmit(btn);
            else form.submit();
          }
        });
      });
    });
  }

  function wireSelects() {
    document.querySelectorAll("select[data-confirm]").forEach(function (sel) {
      if (sel.__dsConfirmWired) return;
      sel.__dsConfirmWired = true;
      var lastValue = sel.value;
      sel.addEventListener("change", function () {
        var chosen = sel.value;
        if (!chosen) { lastValue = chosen; return; }
        var optionLabel = sel.options[sel.selectedIndex] ? sel.options[sel.selectedIndex].textContent : chosen;
        var template = sel.getAttribute("data-confirm");
        var message = template.replace("{value}", optionLabel);
        var label = sel.getAttribute("data-confirm-label") || undefined;
        var tone = sel.getAttribute("data-confirm-tone") || "primary";
        ask(message, { label: label, tone: tone }).then(function (ok) {
          var form = sel.form;
          if (ok && form) {
            if (form.requestSubmit) form.requestSubmit();
            else form.submit();
          } else {
            sel.value = lastValue;
          }
        });
      });
    });
  }

  function init() {
    wireForms();
    wireButtons();
    wireSelects();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  // إعادة الربط تلقائيًا كلما استُبدل جزء من الصفحة عبر ds-ajax-list.js
  // (ترقيم صفحات/تصفية/حذف داخل حاوية [data-ajax-list]) — بدون هذا، أي
  // فورم حذف/تبديل جديد يحمل data-confirm ضمن الـ HTML المُستبدَل يبقى بلا
  // نافذة تأكيد إطلاقًا (لأن wireForms/wireButtons/wireSelects تعمل مرة واحدة
  // فقط عند تحميل الصفحة الأول)، فيُرسل الفورم فورًا بمجرد الضغط على "حذف"
  // دون أي تأكيد. init() آمن الاستدعاء المتكرر: كل عنصر مربوط سابقًا يُتخطى
  // عبر علامة __dsConfirmWired، فلا يُعاد ربطه مرتين.
  document.addEventListener("ds-ajax-list:updated", init);
})();
