/* ============================================================
   DS Toast — reveal + auto-dismiss for flash-message toasts,
   plus a small public API (window.DSToast.show) so other scripts
   on the page (e.g. a "copy" button) can pop the same style of
   confirmation without a full page reload / flash() round-trip.
   The server-rendered flash messages still work exactly as
   before; this only adds a JS-side way to show the same widget.
   ============================================================ */
(function () {
  "use strict";

  // بوب اب صغير في منتصف الشاشة — يختفي تلقائيًا بسرعة ولا ينتظر خروج الفأرة من
  // فوقه (لأنه في المنتصف، من السهل أن يكون مؤشر الفأرة فوقه بالصدفة بعد الحفظ،
  // وهذا كان يخلي الرسالة "عالقة" لفترة طويلة قبل هذا التعديل).
  var AUTO_DISMISS_MS = 1500;

  function wireToast(toast, index) {
    var timer = null;

    function dismiss() {
      clearTimeout(timer);
      toast.classList.remove("show");
      toast.classList.add("hide");
      setTimeout(function () {
        if (toast.parentNode) toast.parentNode.removeChild(toast);
      }, 200);
    }

    // Stagger multiple toasts slightly so they don't all pop at once.
    setTimeout(function () {
      toast.classList.add("show");
    }, 30 + (index || 0) * 70);

    timer = setTimeout(dismiss, AUTO_DISMISS_MS);

    var closeBtn = toast.querySelector(".ds-toast-close");
    if (closeBtn) closeBtn.addEventListener("click", dismiss);
  }

  function initToasts() {
    var stack = document.getElementById("ds-toast-stack");
    if (!stack) return;
    stack.querySelectorAll(".ds-toast").forEach(wireToast);
  }

  var ICONS = { success: "✓", error: "!", info: "i" };

  function showToast(message, category) {
    var stack = document.getElementById("ds-toast-stack");
    if (!stack) return;
    category = ICONS[category] ? category : "info";

    var toast = document.createElement("div");
    toast.className = "ds-toast ds-toast-" + category;
    toast.setAttribute("role", "status");
    toast.innerHTML =
      '<span class="ds-toast-icon"></span>' +
      '<span class="ds-toast-msg"></span>' +
      '<button type="button" class="ds-toast-close" aria-label="إغلاق">&times;</button>' +
      '<div class="ds-toast-progress"></div>';
    toast.querySelector(".ds-toast-msg").textContent = message;
    stack.appendChild(toast);
    wireToast(toast, 0);
  }

  window.DSToast = { show: showToast };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initToasts);
  } else {
    initToasts();
  }
})();
