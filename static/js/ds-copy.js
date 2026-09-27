/* ============================================================
   DS Copy — small "copy to clipboard" helper for any element
   marked data-copy="<value>". Purely a UI convenience: reads a
   value already present in the page and copies it, then shows a
   confirmation via the shared DS Toast widget. No data, route or
   business logic involved.
   ============================================================ */
(function () {
  "use strict";

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext) {
      return navigator.clipboard.writeText(text);
    }
    // Fallback for older browsers / non-HTTPS contexts.
    return new Promise(function (resolve, reject) {
      try {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.focus();
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
        resolve();
      } catch (e) {
        reject(e);
      }
    });
  }

  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("[data-copy]");
    if (!btn) return;
    var value = btn.getAttribute("data-copy");
    if (!value) return;
    copyText(value).then(function () {
      if (window.DSToast) window.DSToast.show("تم نسخ: " + value, "success");
    }).catch(function () {
      if (window.DSToast) window.DSToast.show("تعذر النسخ، انسخ القيمة يدويًا.", "error");
    });
  });
})();
