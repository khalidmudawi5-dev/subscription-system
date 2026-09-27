/* ============================================================
   DS Ajax List — turns a sort/paginate/filter list (marked with
   [data-ajax-list]) into a partial-refresh view: clicking a sort
   header, a pagination link, "مسح", or submitting/changing the
   filter form fetches just that section's HTML fragment and swaps
   it in place, instead of a full page navigation. The browser URL
   still updates via history.pushState, so refresh/back/forward and
   sharing a link all keep working exactly as before — this only
   removes the full-page reload flash for a more professional feel.

   Server contract: the same route already renders the whole page;
   when the request carries the X-Requested-With: XMLHttpRequest
   header, the route returns just the fragment matching this
   container's contents (see _subscriptions_panel.html / the
   X-Requested-With branch in _render_subscription_list).

   Elements this wires up, all found BY DELEGATION on the root
   container (so replaced HTML keeps working without re-binding):
     - a.ajax-nav          -> GET navigation (sort headers, pagination, "مسح")
     - form.ajax-form      -> GET form submit (search filters, per-page select)
                              OR POST form submit (e.g. adding a lead note) —
                              posted with FormData, response swapped in place,
                              no history entry pushed (it isn't a navigation).
   A response may include an X-Toast-Message header (URL-encoded UTF-8) and
   an X-Toast-Category header ("success"/"error"/"info"); when present, it is
   shown via the same centered popup used for normal flash messages
   (window.DSToast.show), so POST actions inside an ajax-list root get the
   same "تم الحفظ بنجاح" style confirmation without a page reload.
   Anything else inside the container (client detail/edit links,
   reminder POST forms, mailto/tel links) is left completely alone.
   ============================================================ */
(function () {
  "use strict";

  function serializeGetForm(form) {
    var params = new URLSearchParams(new FormData(form));
    var action = form.getAttribute("action") || window.location.pathname;
    var query = params.toString();
    return query ? action + "?" + query : action;
  }

  function initAjaxList(root) {
    if (root.__dsAjaxWired) return;
    root.__dsAjaxWired = true;
    // يُستدعى من ds-confirm.js بعد تأكيد المستخدم لفورم يحمل data-confirm — انظر
    // الشرح عند "root.addEventListener("submit"" أدناه لسبب الحاجة لهذا المسار المنفصل.
    root.__dsAjaxListApi = { submitPostForm: function (form) { submitPostForm(form); } };

    function setLoading(on) {
      root.classList.toggle("ds-ajax-loading", on);
    }

    function showToastFromResponse(resp) {
      var msg = resp.headers.get("X-Toast-Message");
      if (!msg) return;
      var category = resp.headers.get("X-Toast-Category") || "info";
      try {
        msg = decodeURIComponent(msg);
      } catch (err) { /* رسالة غير قابلة لفك الترميز — تجاهلها بدل كسر الصفحة */ return; }
      if (window.DSToast && typeof window.DSToast.show === "function") {
        window.DSToast.show(msg, category);
      }
    }

    function load(url, push) {
      setLoading(true);
      fetch(url, { headers: { "X-Requested-With": "XMLHttpRequest" } })
        .then(function (resp) {
          if (!resp.ok) throw new Error("bad response");
          showToastFromResponse(resp);
          return resp.text();
        })
        .then(function (html) {
          root.innerHTML = html;
          if (push) {
            history.pushState({ dsAjaxList: true }, "", url);
          }
          setLoading(false);
          // bubbles:true عمدًا (وليس false): ds-confirm.js يستمع لهذا الحدث على
          // document لإعادة ربط نوافذ التأكيد (data-confirm) على أي فورم حذف/تبديل
          // جديد جاء ضمن هذا الـ HTML المُستبدَل — بدونها كانت الفورمات الجديدة
          // تُرسل مباشرة عند الضغط على "حذف" بدون أي رسالة تأكيد (راجع wireForms
          // في ds-confirm.js: تربط فقط مرة واحدة عند تحميل الصفحة، فأي عنصر HTML
          // جديد يُحقن لاحقًا عبر fetch/innerHTML لا يحصل على نفس الربط تلقائيًا).
          root.dispatchEvent(new CustomEvent("ds-ajax-list:updated", { bubbles: true }));
        })
        .catch(function () {
          // أي فشل (شبكة، خطأ سيرفر) يرجع للسلوك الأصلي المضمون: تنقل كامل للصفحة.
          window.location.href = url;
        });
    }

    function submitPostForm(form) {
      setLoading(true);
      var action = form.getAttribute("action") || window.location.href;
      fetch(action, {
        method: "POST",
        headers: { "X-Requested-With": "XMLHttpRequest" },
        body: new FormData(form),
      })
        .then(function (resp) {
          if (!resp.ok) throw new Error("bad response");
          showToastFromResponse(resp);
          return resp.text();
        })
        .then(function (html) {
          root.innerHTML = html;
          setLoading(false);
          // انظر التعليق المماثل في load() أعلاه لسبب bubbles:true هنا أيضًا.
          root.dispatchEvent(new CustomEvent("ds-ajax-list:updated", { bubbles: true }));
        })
        .catch(function () {
          // أي فشل (شبكة، خطأ سيرفر) يرجع للسلوك الأصلي المضمون: إرسال عادي للنموذج.
          form.submit();
        });
    }

    root.addEventListener("click", function (e) {
      var link = e.target.closest("a.ajax-nav");
      if (!link || !root.contains(link)) return;
      if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; // افتح في تبويب جديد بشكل طبيعي
      e.preventDefault();
      load(link.getAttribute("href"), true);
    });

    root.addEventListener("submit", function (e) {
      var form = e.target;
      if (!form.classList || !form.classList.contains("ajax-form")) return;
      // فورم فيه أيضًا data-confirm: ds-confirm.js يعترض هذا الحدث نفسه في نفس
      // اللحظة (على الفورم مباشرة) ويستدعي preventDefault لإيقاف الإرسال لحين
      // تأكيد المستخدم من النافذة المنبثقة. لو تابعنا هنا كالمعتاد كنا سنُرسل
      // الطلب فورًا بغض النظر عن قرار المستخدم — فتصير عملية الحفظ مزدوجة
      // (مرة هنا فورًا، ومرة ثانية بعد التأكيد عبر ds-confirm.js الذي يستدعي
      // window.DSAjaxList.submitForm صراحة). لذلك نتجاهل الحدث هنا تمامًا
      // ونترك ds-confirm.js يتولى التنفيذ الفعلي بعد التأكيد.
      if (form.hasAttribute("data-confirm")) return;
      var method = (form.method || "get").toLowerCase();
      e.preventDefault();
      if (method === "post") {
        submitPostForm(form);
      } else {
        load(serializeGetForm(form), true);
      }
    });

    window.addEventListener("popstate", function () {
      load(window.location.href, false);
    });
  }

  function init() {
    document.querySelectorAll("[data-ajax-list]").forEach(initAjaxList);
  }

  // يستخدمه ds-confirm.js لإرسال فورم (POST) بعد تأكيد المستخدم، بدل
  // form.requestSubmit() العادي — حتى يمر الطلب عبر نفس آلية fetch/التحديث
  // الجزئي هنا مباشرة بدون الاعتماد على حدث submit طبيعي قد يتعارض مع
  // معالجة هذا الملف لنفس الفورم (انظر الشرح داخل initAjaxList أعلاه).
  window.DSAjaxList = {
    submitForm: function (form) {
      var root = form.closest("[data-ajax-list]");
      if (root && root.__dsAjaxListApi) {
        root.__dsAjaxListApi.submitPostForm(form);
        return true;
      }
      return false;
    },
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
