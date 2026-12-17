"""عروض الأسعار وصفحة العميل العامة /q."""
import hashlib
import io
import os
import re
import secrets
import subprocess
import threading
import time
from datetime import date, datetime, timedelta
from urllib.parse import quote

from flask import Response, abort, flash, jsonify, redirect, render_template, request, send_file, url_for

from db import connect, execute, fetchall, fetchone
import invoice_service as isvc
import quote_service as qsvc
import renewal_service as rsvc
from ds.common import (
    _PUBLIC_BASE_CACHE, _add_lead_note, _cloudflared_url, _log_communication,
    _report_browser_executable, _tailscale_info,
)
from ds.config import BASE_DIR, LOCAL_DESKTOP
from ds.rbac import has_permission
from ds.security import audit, current_user, login_required, require_permission
from ds.settings_store import choose_random_owner, get_setting, system_settings
from ds.utils import normalize_phone, safe_date
from ds.web import app


# ===========================================================================
# عروض الأسعار (Quotations) — إنشاء/تعديل عرض سعر، تصدير PDF بتصميم الشركة،
# وإرساله للعميل عبر البريد (مرفق PDF) أو واتساب (رابط الملف / WhatsApp API).
# منطق الحساب والتحويل لـ PDF والإرسال موجود في quote_service.py.
# ===========================================================================
QUOTE_COLUMNS = """
    q.Id AS id, q.QuoteNumber AS number, q.ClientId AS client_id, q.LeadId AS lead_id,
    q.CompanyName AS company_name, q.ContactName AS contact_name, q.Email AS email, q.Mobile AS mobile,
    q.Product AS product, q.PackageName AS package_name,
    q.FingerprintEnabled AS fingerprint, q.FaceEnabled AS face, q.VoiceEnabled AS voice,
    q.ConvertedSubscriptionId AS converted_subscription_id, q.ConvertedAt AS converted_at,
    q.SubscriptionStart AS subscription_start, q.SubscriptionEnd AS subscription_end,
    q.ResponseAt AS response_at, q.ResponseName AS response_name, q.ResponseReason AS response_reason,
    q.ResponseNote AS response_note, q.ResponseSeen AS response_seen,
    q.EmployeeCount AS employee_count, q.UsersCount AS users_count,
    q.BillingCycle AS billing_cycle, q.PeriodCount AS period_count, q.BonusMonths AS bonus_months,
    q.PricePerEmployee AS price_per_employee, q.VatRate AS vat_rate, q.PricesIncludeVat AS prices_include_vat,
    q.ManualTotal AS manual_total, q.Subtotal AS subtotal, q.VatAmount AS vat_amount, q.Total AS total,
    q.QuoteDate AS quote_date, q.ValidUntil AS valid_until, q.Notes AS notes, q.Status AS status,
    q.PublicToken AS public_token, q.LastSentAt AS last_sent_at, q.LastSentChannel AS last_sent_channel,
    q.CreatedAt AS created_at, u.Name AS created_by_name, q.RenewalOfSubscriptionId AS renewal_of_subscription_id
"""


def _quote_get(quote_id):
    row = fetchone(f"""
        SELECT {QUOTE_COLUMNS}
        FROM dbo.Quotations q LEFT JOIN dbo.Users u ON u.Id=q.CreatedBy
        WHERE q.Id=? AND q.IsDeleted=0
    """, (quote_id,))
    if not row:
        abort(404)
    return row


def _quote_company():
    s = system_settings()
    return {
        "name": s.get("quote_company_name") or s.get("organization_name") or "",
        "cr": s.get("quote_cr", ""), "vat": s.get("quote_vat_number", ""),
        "address": s.get("quote_address", ""), "phone": s.get("quote_phone", ""),
        "email": s.get("quote_email", ""), "website": s.get("quote_website", ""),
        "bank_name": s.get("quote_bank_name", ""), "bank_account_name": s.get("quote_bank_account_name", ""),
        "bank_account_no": s.get("quote_bank_account_no", ""), "bank_iban": s.get("quote_bank_iban", ""),
    }


def _quote_defaults():
    s = system_settings()
    validity = qsvc.to_int(s.get("quote_validity_days"), 30, 1, 365)
    return {
        "company_name": "", "contact_name": "", "email": "", "mobile": "",
        "product": "رصد التواجد", "package_name": s.get("quote_default_package") or "الباقة المخصصة",
        "fingerprint": True, "face": False, "voice": False, "employee_count": 1, "users_count": 1,
        "billing_cycle": "annual", "period_count": 1, "bonus_months": 0,
        "price_per_employee": qsvc.to_decimal(s.get("quote_default_price"), "100"),
        "vat_rate": qsvc.to_decimal(s.get("quote_vat_rate"), "15"),
        "prices_include_vat": True, "manual_total": False, "total": None,
        "quote_date": date.today(), "valid_until": date.today() + timedelta(days=validity),
        "notes": "", "status": "مسودة", "client_id": None, "lead_id": None,
    }


def _quote_form_values(f):
    """يقرأ نموذج عرض السعر ويحسب المبالغ على السيرفر (المصدر المعتمد للأرقام)."""
    data = {
        "company_name": (f.get("company_name") or "").strip(),
        "contact_name": (f.get("contact_name") or "").strip() or None,
        "email": (f.get("email") or "").strip() or None,
        "mobile": (f.get("mobile") or "").strip() or None,
        "product": "رصد التواجد",
        "package_name": (f.get("package_name") or "").strip() or "الباقة المخصصة",
        "fingerprint": True,  # بصمة الإصبع أساسية في كل عرض
        "face": f.get("face") == "1",
        "voice": f.get("voice") == "1",
        "employee_count": qsvc.to_int(f.get("employee_count"), 1, 1, 1_000_000),
        "users_count": qsvc.to_int(f.get("users_count"), 0, 0, 1_000_000),
        "billing_cycle": f.get("billing_cycle") if f.get("billing_cycle") in qsvc.BILLING_CYCLES else "annual",
        "period_count": qsvc.to_int(f.get("period_count"), 1, 1, 120),
        "bonus_months": qsvc.to_int(f.get("bonus_months"), 0, 0, 60),
        "price_per_employee": max(qsvc.to_decimal(f.get("price_per_employee")), qsvc.Decimal(0)),
        "vat_rate": min(max(qsvc.to_decimal(f.get("vat_rate"), "15"), qsvc.Decimal(0)), qsvc.Decimal(100)),
        "prices_include_vat": f.get("prices_include_vat") == "1",
        "manual_total": f.get("total_mode") == "manual" and bool((f.get("total") or "").strip()),
        "valid_until": safe_date(f.get("valid_until")),
        "notes": (f.get("notes") or "").strip() or None,
        "status": f.get("status") if f.get("status") in qsvc.QUOTE_STATUSES else "مسودة",
    }
    manual_total = qsvc.to_decimal(f.get("total")) if data["manual_total"] else None
    totals = qsvc.calculate_totals(
        data["employee_count"], data["price_per_employee"], data["billing_cycle"], data["period_count"],
        data["vat_rate"], data["prices_include_vat"], manual_total,
    )
    if data["manual_total"]:
        # الإجمالي أُدخل يدويًا: نعيد حساب سعر الموظف حتى يبقى جدول العرض متسقًا
        units = qsvc.Decimal(data["employee_count"] * data["period_count"]) or qsvc.Decimal(1)
        base = totals["total"] if data["prices_include_vat"] else totals["subtotal"]
        data["price_per_employee"] = (base / units).quantize(qsvc.TWO_PLACES)
    data.update({"subtotal": totals["subtotal"], "vat_amount": totals["vat"], "total": totals["total"]})
    return data


def _quote_view(r):
    """يجهّز القيم النصية المنسقة لقالب PDF."""
    cycle = r.get("billing_cycle") or "annual"
    periods = int(r.get("period_count") or 1)
    bonus = int(r.get("bonus_months") or 0)
    include_vat = bool(r.get("prices_include_vat"))
    duration = qsvc.duration_text(cycle, periods)
    base_months = periods * 12 if cycle == "annual" else periods
    methods = [name for flag, name in ((True, "بصمة الإصبع"), (r.get("face"), "بصمة الوجه"), (r.get("voice"), "بصمة الصوت")) if flag]
    validity = qsvc.arabic_date(safe_date(r.get("valid_until")))
    total_months_text = qsvc.months_text(base_months + bonus)
    terms = [
        "جميع المبالغ المذكورة بالريال السعودي " + ("وشاملة ضريبة القيمة المضافة." if include_vat else "ولا تشمل ضريبة القيمة المضافة، وتُضاف الضريبة كما هو موضح في الملخص."),
    ]
    terms += [line.strip() for line in (get_setting("quote_terms") or "").splitlines() if line.strip()]
    # سطرا «مدة الاشتراك» و«ساري حتى» أُزيلا من الشروط (تصميم الصفحتين) — المدة تظهر في جدول السعر.
    return {
        "number": r.get("number") or "—",
        "date_text": qsvc.arabic_date(safe_date(r.get("quote_date")) or date.today()),
        "valid_until_text": validity,
        "company_name": r.get("company_name") or "",
        "contact_name": r.get("contact_name") or "",
        "prepared_by": r.get("created_by_name") or "",
        "product": r.get("product") or "رصد التواجد",
        "package_name": r.get("package_name") or "الباقة المخصصة",
        "fingerprint": True, "face": bool(r.get("face")), "voice": bool(r.get("voice")),
        "id_methods_text": "، ".join(methods[:-1]) + (" و" if len(methods) > 1 else "") + methods[-1] if methods else "",
        "employees": int(r.get("employee_count") or 0), "employees_text": f"{int(r.get('employee_count') or 0):,}",
        "users": int(r.get("users_count") or 0), "users_text": f"{int(r.get('users_count') or 0):,}",
        "cycle_label": qsvc.BILLING_CYCLES.get(cycle, "سنوي"),
        "duration_text": duration,
        "bonus_months": bonus, "bonus_text": qsvc.months_text(bonus), "total_months_text": total_months_text,
        "price_unit": "/ سنويًا" if cycle == "annual" else "/ شهريًا",
        "price_text": qsvc.fmt_money(r.get("price_per_employee")),
        "gross_text": qsvc.fmt_money(r.get("total") if include_vat else r.get("subtotal")),
        "subtotal_text": qsvc.fmt_money(r.get("subtotal")),
        "vat_text": qsvc.fmt_money(r.get("vat_amount")),
        "total_text": qsvc.fmt_money(r.get("total")),
        "vat_rate_text": qsvc.fmt_money(r.get("vat_rate")),
        "include_vat": include_vat,
        "notes": r.get("notes") or "",
        "terms": terms,
    }


QUOTE_PDF_CACHE_DIR = BASE_DIR / "data" / "quotes" / "cache"


def _quote_pdf_bytes(r):
    """ملف PDF للعرض مع كاش على القرص: المفتاح هو بصمة HTML الناتج نفسه، فأي تعديل
    على العرض أو بيانات المنشأة أو القالب يولّد ملفًا جديدًا تلقائيًا، وفتح الرابط
    العام مرات متكررة لا يشغّل Chrome إلا أول مرة."""
    html_doc = render_template("quote_pdf.html", q=_quote_view(r), co=_quote_company(), assets=qsvc.pdf_assets())
    digest = hashlib.sha256(html_doc.encode("utf-8")).hexdigest()[:20]
    quote_id = int(r.get("id") or 0)
    cache_file = QUOTE_PDF_CACHE_DIR / f"q{quote_id}_{digest}.pdf"
    try:
        if cache_file.exists() and cache_file.stat().st_size > 0:
            return cache_file.read_bytes()
    except OSError:
        pass
    pdf = qsvc.html_to_pdf(html_doc, _report_browser_executable())
    try:
        QUOTE_PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for old_file in QUOTE_PDF_CACHE_DIR.glob(f"q{quote_id}_*.pdf"):
            old_file.unlink(missing_ok=True)
        tmp_file = cache_file.with_suffix(".tmp")
        tmp_file.write_bytes(pdf)
        os.replace(tmp_file, cache_file)
    except OSError:
        pass
    return pdf


def _quote_filename(r):
    # اسم الملف في الإيميل وواتساب والتحميل: "عرض سعر - اسم المنشأة" (الرمز | غير مسموح في أسماء ملفات ويندوز)
    safe_company = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", r.get("company_name") or "").strip()[:80]
    name = f"عرض سعر - {safe_company}" if safe_company else "عرض سعر"
    return re.sub(r"\s+", " ", name).strip() + ".pdf"


def _public_base_url():
    """الرابط العام للنظام بالترتيب: الإعدادات ← Tailscale Funnel (الرابط الثابت) ← Cloudflare Tunnel ← رابط الطلب الحالي."""
    base = (get_setting("quote_public_base_url") or "").strip()
    if base:
        return base.rstrip("/")
    if request.host.endswith(".ts.net"):
        return request.host_url.rstrip("/")
    if time.time() - _PUBLIC_BASE_CACHE["at"] > 600:
        try:
            _PUBLIC_BASE_CACHE["url"] = (_tailscale_info().get("public_url") or "").rstrip("/")
        except Exception:
            _PUBLIC_BASE_CACHE["url"] = ""
        _PUBLIC_BASE_CACHE["at"] = time.time()
    return _PUBLIC_BASE_CACHE["url"] or _cloudflared_url() or request.host_url.rstrip("/")


def _quote_public_url(r, pdf=False):
    """رابط العميل (بدون تسجيل دخول): صفحة العرض والرد عليه، أو ملف PDF مباشرة."""
    if not r.get("public_token"):
        return ""
    endpoint = "quote_public_pdf" if pdf else "quote_public_page"
    return _public_base_url() + url_for(endpoint, token=r["public_token"])


QUOTE_REJECT_REASONS = ["السعر أعلى من المتوقع", "التوقيت غير مناسب حاليًا", "اخترنا حلًا آخر", "لا نحتاج الخدمة حاليًا", "أخرى"]


def _quote_share_text(r, link=None, respond_link=None):
    co = _quote_company()
    greet = r.get("contact_name") or r.get("company_name") or ""
    lines = [
        f"السلام عليكم {greet}،",
        "",
        f"يسعدنا مشاركتكم عرض سعر نظام {r.get('product') or 'رصد التواجد'}.",
        f"الإجمالي: {qsvc.fmt_money(r.get('total'))} ر.س شامل الضريبة.",
    ]
    if respond_link:
        lines += ["", "لعرض العرض والرد عليه بالموافقة أو الرفض:", respond_link]
    if link:
        lines += ["", f"لتحميل العرض: {link}"]
    lines += ["", "نسعد بخدمتكم،", co["name"]]
    return "\n".join(lines)


def _quote_mark_sent(r, channel, summary):
    execute("""
        UPDATE dbo.Quotations
        SET LastSentAt=SYSDATETIME(), LastSentChannel=?,
            Status=CASE WHEN Status=N'مسودة' THEN N'مرسل' ELSE Status END
        WHERE Id=?
    """, (channel, r["id"]))
    user = current_user()
    if r.get("client_id") or r.get("lead_id"):
        try:
            _log_communication(r.get("client_id"), channel, summary, user["id"] if user else None, r.get("lead_id"))
        except Exception:
            pass
    audit(f"إرسال عرض سعر ({channel})", "quotes", r["id"], summary)


def _quote_prefill_from_source(values):
    client_id = request.args.get("client_id", type=int)
    lead_id = request.args.get("lead_id", type=int)
    if client_id:
        c = fetchone("""SELECT Id AS id, CompanyName AS company_name, Email AS email, Mobile AS mobile,
                               EmployeeCount AS employee_count, IdentityUsers AS identity_users
                        FROM dbo.Clients WHERE Id=?""", (client_id,))
        if c:
            values.update({"client_id": c["id"], "company_name": c["company_name"], "email": c["email"] or "",
                           "mobile": c["mobile"] or "", "employee_count": c["employee_count"] or 1,
                           "users_count": c["identity_users"] or 1})
    elif lead_id:
        l = fetchone("""SELECT Id AS id, CompanyName AS company_name, ContactName AS contact_name, Email AS email,
                               Mobile AS mobile, ClientId AS client_id, ConvertedClientId AS converted_client_id
                        FROM dbo.Leads WHERE Id=?""", (lead_id,))
        if l:
            values.update({"lead_id": l["id"], "client_id": l["client_id"] or l["converted_client_id"],
                           "company_name": l["company_name"], "contact_name": l["contact_name"] or "",
                           "email": l["email"] or "", "mobile": l["mobile"] or ""})
    return values


def _quote_form_context(quote, values):
    return {
        "quote": quote, "v": values,
        "quote_statuses": qsvc.QUOTE_STATUSES, "status_info": qsvc.QUOTE_STATUS_INFO, "billing_cycles": qsvc.BILLING_CYCLES,
        "today_iso": _convert_default_start(quote).isoformat(),
        "sub_end_preview": _quote_subscription_end(quote, _convert_default_start(quote)).isoformat() if quote else "",
        "whatsapp_api_ready": qsvc.whatsapp_api_configured(),
        "email_ready": bool(get_setting("smtp_host") and (get_setting("smtp_sender_email") or get_setting("smtp_username"))),
        "respond_link": _quote_public_url(quote) if quote else "",
        "share_text": _quote_share_text(quote, respond_link=_quote_public_url(quote)) if quote else "",
        "reject_reasons": QUOTE_REJECT_REASONS,
        "email_subject": f"عرض سعر نظام {quote.get('product')} — {quote.get('company_name')}" if quote else "",
        "pdf_filename": _quote_filename(quote) if quote else "",
        "quote_cc": ", ".join(_quote_email_cc()),
    }


@app.get("/quotes")
@login_required
@require_permission("quotes.view")
def quotes():
    q = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip()
    tab = "converted" if request.args.get("tab") == "converted" else "all"
    # انتهاء الصلاحية تلقائيًا: عرض مسودة/مرسل تجاوز تاريخ صلاحيته
    try:
        execute("""UPDATE dbo.Quotations SET Status=N'منتهي'
                   WHERE IsDeleted=0 AND Status IN (N'مسودة',N'مرسل') AND ValidUntil IS NOT NULL AND ValidUntil < CAST(SYSDATETIME() AS DATE)""")
    except Exception:
        pass
    where, params = ["q.IsDeleted=0"], []
    if tab == "converted":
        where.append("q.Status=N'تم الاشتراك'")
    if q:
        like = f"%{q}%"
        where.append("(q.CompanyName LIKE ? OR q.Email LIKE ? OR q.ContactName LIKE ? OR q.Mobile LIKE ?)")
        params += [like, like, like, like]
    if status:
        where.append("q.Status=?")
        params.append(status)
    rows = fetchall(f"""
        SELECT TOP 500 {QUOTE_COLUMNS}
        FROM dbo.Quotations q LEFT JOIN dbo.Users u ON u.Id=q.CreatedBy
        WHERE {' AND '.join(where)}
        ORDER BY q.Id DESC
    """, tuple(params))
    for r in rows:
        r["total_text"] = qsvc.fmt_money(r["total"])
        r["cycle_label"] = qsvc.BILLING_CYCLES.get(r["billing_cycle"], "سنوي")
    counts = fetchone("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN Status=N'مسودة' THEN 1 ELSE 0 END) AS draft,
               SUM(CASE WHEN Status=N'مرسل' THEN 1 ELSE 0 END) AS sent,
               SUM(CASE WHEN Status=N'مقبول' THEN 1 ELSE 0 END) AS accepted,
               SUM(CASE WHEN Status=N'تم الاشتراك' THEN 1 ELSE 0 END) AS converted,
               SUM(CASE WHEN Status=N'تم الاشتراك' THEN Total ELSE 0 END) AS converted_value
        FROM dbo.Quotations WHERE IsDeleted=0
    """) or {}
    counts["converted_value_text"] = qsvc.fmt_money(counts.get("converted_value") or 0)
    return render_template("quotes.html", items=rows, q=q, status=status, tab=tab,
                           quote_statuses=qsvc.QUOTE_STATUSES, status_info=qsvc.QUOTE_STATUS_INFO, counts=counts)


@app.route("/quotes/new", methods=["GET", "POST"])
@login_required
@require_permission("quotes.create")
def quote_new():
    if request.method == "POST":
        data = _quote_form_values(request.form)
        if not data["company_name"]:
            flash("اسم المنشأة مطلوب.", "error")
            values = _quote_defaults()
            values.update(data)
            return render_template("quote_form.html", **_quote_form_context(None, values))
        if not data["valid_until"]:
            data["valid_until"] = date.today() + timedelta(days=qsvc.to_int(get_setting("quote_validity_days"), 30, 1, 365))
        if data["status"] == "تم الاشتراك":
            data["status"] = "مقبول"
        client_id = request.form.get("client_id", type=int)
        lead_id = request.form.get("lead_id", type=int)
        user = current_user()
        with connect() as con:
            cur = con.cursor()
            cur.execute("""
                INSERT INTO dbo.Quotations(
                    ClientId,LeadId,CompanyName,ContactName,Email,Mobile,Product,PackageName,
                    FingerprintEnabled,FaceEnabled,VoiceEnabled,EmployeeCount,UsersCount,BillingCycle,PeriodCount,BonusMonths,
                    PricePerEmployee,VatRate,PricesIncludeVat,ManualTotal,Subtotal,VatAmount,Total,
                    ValidUntil,Notes,Status,PublicToken,CreatedBy
                ) OUTPUT INSERTED.Id
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                client_id, lead_id, data["company_name"], data["contact_name"], data["email"], data["mobile"],
                data["product"], data["package_name"], data["fingerprint"], data["face"], data["voice"],
                data["employee_count"], data["users_count"], data["billing_cycle"], data["period_count"],
                data["bonus_months"], data["price_per_employee"], data["vat_rate"], data["prices_include_vat"],
                data["manual_total"], data["subtotal"], data["vat_amount"], data["total"],
                data["valid_until"], data["notes"], data["status"], secrets.token_urlsafe(24),
                user["id"] if user else None,
            ))
            new_id = int(cur.fetchone()[0])
            cur.execute("UPDATE dbo.Quotations SET QuoteNumber=? WHERE Id=?", (f"QT-{date.today().year}-{new_id:04d}", new_id))
            con.commit()
        audit("إنشاء عرض سعر", "quotes", new_id, data["company_name"])
        flash("تم إنشاء عرض السعر. يمكنك الآن معاينته أو إرساله للعميل.", "success")
        return redirect(url_for("quote_edit", quote_id=new_id))

    values = _quote_prefill_from_source(_quote_defaults())
    return render_template("quote_form.html", **_quote_form_context(None, values))


@app.route("/quotes/<int:quote_id>", methods=["GET", "POST"])
@login_required
@require_permission("quotes.view")
def quote_edit(quote_id):
    quote = _quote_get(quote_id)
    if request.method == "POST":
        if not has_permission(current_user(), "quotes.edit"):
            abort(403)
        data = _quote_form_values(request.form)
        if not data["company_name"]:
            flash("اسم المنشأة مطلوب.", "error")
            return redirect(url_for("quote_edit", quote_id=quote_id))
        # حالة "تم الاشتراك" تُضبط فقط من زر التحويل لاشتراك، ولا تُلغى من القائمة
        if quote.get("converted_subscription_id"):
            data["status"] = "تم الاشتراك"
        elif data["status"] == "تم الاشتراك":
            data["status"] = quote.get("status") or "مقبول"
        execute("""
            UPDATE dbo.Quotations SET
                CompanyName=?,ContactName=?,Email=?,Mobile=?,PackageName=?,
                FingerprintEnabled=?,FaceEnabled=?,VoiceEnabled=?,EmployeeCount=?,UsersCount=?,BillingCycle=?,PeriodCount=?,BonusMonths=?,
                PricePerEmployee=?,VatRate=?,PricesIncludeVat=?,ManualTotal=?,Subtotal=?,VatAmount=?,Total=?,
                ValidUntil=?,Notes=?,Status=?,UpdatedAt=SYSDATETIME()
            WHERE Id=?
        """, (
            data["company_name"], data["contact_name"], data["email"], data["mobile"], data["package_name"],
            data["fingerprint"], data["face"], data["voice"], data["employee_count"], data["users_count"], data["billing_cycle"],
            data["period_count"], data["bonus_months"], data["price_per_employee"], data["vat_rate"],
            data["prices_include_vat"], data["manual_total"], data["subtotal"], data["vat_amount"], data["total"],
            data["valid_until"] or quote.get("valid_until"), data["notes"], data["status"], quote_id,
        ))
        audit("تعديل عرض سعر", "quotes", quote_id, data["company_name"])
        flash("تم حفظ عرض السعر.", "success")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    if quote.get("response_at") and not quote.get("response_seen"):
        try:
            execute("UPDATE dbo.Quotations SET ResponseSeen=1 WHERE Id=?", (quote_id,))
        except Exception:
            pass
    values = dict(quote)
    values["total"] = quote["total"]
    return render_template("quote_form.html", **_quote_form_context(quote, values))


@app.get("/quotes/<int:quote_id>/pdf")
@login_required
@require_permission("quotes.view")
def quote_pdf(quote_id):
    quote = _quote_get(quote_id)
    try:
        pdf = _quote_pdf_bytes(quote)
    except Exception as exc:
        print("Quote PDF error:", exc)
        msg = "استغرق إنشاء PDF وقتًا أطول من المتوقع. حاول مرة أخرى." if isinstance(exc, subprocess.TimeoutExpired) else f"تعذر إنشاء ملف PDF: {exc}"
        if request.args.get("download") == "1":
            # التحميل يتم عبر fetch (مؤشر التحميل في base.html) — نرجع خطأ حتى يظهر تنبيه بدل ملف تالف
            return Response(msg, status=500, mimetype="text/plain; charset=utf-8")
        flash(msg, "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    return send_file(io.BytesIO(pdf), mimetype="application/pdf",
                     as_attachment=request.args.get("download") == "1",
                     download_name=_quote_filename(quote))


def _quote_by_token(token):
    if not token or len(token) < 20:
        abort(404)
    row = fetchone(f"""
        SELECT {QUOTE_COLUMNS}
        FROM dbo.Quotations q LEFT JOIN dbo.Users u ON u.Id=q.CreatedBy
        WHERE q.PublicToken=? AND q.IsDeleted=0
    """, (token,))
    if not row:
        abort(404)
    return row


def _quote_public_state(row):
    """حالة صفحة العميل: responded / converted / expired / rejected_internal / open"""
    if row.get("converted_subscription_id"):
        return "converted"
    if row.get("response_at"):
        return "responded"
    if row.get("status") in ("مرفوض",):
        return "closed"
    valid = safe_date(row.get("valid_until"))
    if row.get("status") == "منتهي" or (valid and valid < date.today()):
        return "expired"
    return "open"


@app.get("/q/<token>")
def quote_public_page(token):
    """صفحة العميل العامة (بدون تسجيل دخول): ملخص العرض + ملف PDF + أزرار الموافقة/الرفض.
    محمية برمز عشوائي طويل خاص بكل عرض، وتتوقف عند حذف العرض."""
    row = _quote_by_token(token)
    return render_template(
        "quote_public.html", q=_quote_view(row), r=row, co=_quote_company(),
        state=_quote_public_state(row), reject_reasons=QUOTE_REJECT_REASONS, token=token,
        done=request.args.get("done"),
    )


# حد بسيط لطلبات ملف PDF العام (بدون تسجيل دخول): 20 طلبًا في الدقيقة لكل رابط.
_public_pdf_hits = {}


_public_pdf_lock = threading.Lock()


PUBLIC_PDF_MAX_PER_MINUTE = 20


def _public_pdf_allow(ip, token):
    now = time.time()
    key = (token or "")[:64]
    with _public_pdf_lock:
        if len(_public_pdf_hits) > 2000:
            for k in [k for k, v in _public_pdf_hits.items() if not v or v[-1] < now - 60]:
                _public_pdf_hits.pop(k, None)
        recent = [t for t in _public_pdf_hits.get(key, []) if t > now - 60]
        allowed = len(recent) < PUBLIC_PDF_MAX_PER_MINUTE
        if allowed:
            recent.append(now)
        _public_pdf_hits[key] = recent
    return allowed


@app.get("/q/<token>/pdf")
def quote_public_pdf(token):
    row = _quote_by_token(token)
    if not _public_pdf_allow(request.remote_addr, token):
        return Response("طلبات كثيرة خلال وقت قصير، حاول بعد دقيقة.", status=429, mimetype="text/plain; charset=utf-8",
                        headers={"Retry-After": "60"})
    try:
        pdf = _quote_pdf_bytes(row)
    except Exception as exc:
        print("Public quote PDF error:", exc)
        return Response("تعذر تجهيز الملف حاليًا، حاول بعد قليل.", status=503, mimetype="text/plain; charset=utf-8",
                        headers={"Retry-After": "30"})
    return send_file(io.BytesIO(pdf), mimetype="application/pdf",
                     as_attachment=request.args.get("download") == "1",
                     download_name=_quote_filename(row))


@app.post("/q/<token>/respond")
def quote_public_respond(token):
    row = _quote_by_token(token)
    if (request.form.get("website") or "").strip():      # حقل مخفي ضد الرسائل الآلية
        abort(400)
    state = _quote_public_state(row)
    if state != "open":
        return redirect(url_for("quote_public_page", token=token))
    action = request.form.get("action")
    name = (request.form.get("name") or "").strip()[:200]
    note = (request.form.get("note") or "").strip()[:1000]
    reason = (request.form.get("reason") or "").strip()
    reason = reason if reason in QUOTE_REJECT_REASONS else None
    if action == "accept":
        if not name or request.form.get("agree") != "1":
            flash("الرجاء كتابة الاسم وتأكيد الموافقة على العرض.", "error")
            return redirect(url_for("quote_public_page", token=token) + "#respond")
        status, summary = "مقبول", f"وافق العميل على عرض السعر عبر الرابط — الاسم: {name}"
        reason = None
    elif action == "reject":
        status, summary = "مرفوض", "رفض العميل عرض السعر عبر الرابط" + (f" — السبب: {reason}" if reason else "") + (f" — الاسم: {name}" if name else "")
    else:
        abort(400)
    if note:
        summary += f" — ملاحظة: {note}"
    # remote_addr صحيح في الحالتين: مباشر، أو خلف البوابة عبر ProxyFix (APP_BEHIND_PROXY=1).
    # قراءة X-Forwarded-For مباشرة كانت تسمح لأي عميل بتزوير العنوان المسجّل.
    ip = (request.remote_addr or "")[:64]
    updated = execute("""
        UPDATE dbo.Quotations
        SET Status=?, ResponseAt=SYSDATETIME(), ResponseName=?, ResponseReason=?, ResponseNote=?, ResponseIp=?,
            ResponseSeen=0, UpdatedAt=SYSDATETIME()
        WHERE Id=? AND ResponseAt IS NULL AND ConvertedSubscriptionId IS NULL
    """, (status, name or None, reason, note or None, ip, row["id"]))
    if updated:
        try:
            if row.get("client_id"):
                execute("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)", (row["client_id"], None, summary))
            elif row.get("lead_id"):
                _add_lead_note(row["lead_id"], summary, is_system=True)
        except Exception:
            pass
        try:
            audit("رد العميل على عرض السعر", "quotes", row["id"], summary)
        except Exception:
            pass
    return redirect(url_for("quote_public_page", token=token, done=action))


@app.post("/quotes/<int:quote_id>/send/email")
@login_required
@require_permission("quotes.send")
def quote_send_email(quote_id):
    quote = _quote_get(quote_id)
    recipient = (request.form.get("recipient") or quote.get("email") or "").strip()
    subject = (request.form.get("subject") or "").strip() or f"عرض سعر نظام {quote['product']} — {quote['company_name']}"
    body = ""  # رسالة البريد = قالب الشركة + التوقيع فقط (بدون نص إضافي)
    try:
        pdf = _quote_pdf_bytes(quote)
    except Exception as exc:
        flash(f"تعذر إنشاء ملف PDF: {exc}", "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    cc_list = _quote_email_cc((request.form.get("cc") or "").strip())
    text, html, images = _quote_email_html(quote, body)
    ok, message = qsvc.send_quote_email(recipient, cc_list, subject, text, html, images, pdf, _quote_filename(quote))
    if ok:
        if recipient and recipient != (quote.get("email") or ""):
            execute("UPDATE dbo.Quotations SET Email=? WHERE Id=?", (recipient, quote_id))
        _quote_mark_sent(quote, "email", f"إرسال عرض السعر بالبريد إلى {recipient}")
        flash(f"تم إرسال عرض السعر إلى {recipient}" + (f" (نسخة إلى: {', '.join(cc_list)})" if cc_list else "") + ".", "success")
    else:
        flash(message, "error")
    return redirect(url_for("quote_edit", quote_id=quote_id))


@app.post("/quotes/<int:quote_id>/send/whatsapp")
@login_required
@require_permission("quotes.send")
def quote_send_whatsapp(quote_id):
    row = _quote_get(quote_id)
    phone = (request.form.get("phone") or row.get("mobile") or "").strip()
    mode = request.form.get("mode") or "link"
    if phone and phone != (row.get("mobile") or ""):
        execute("UPDATE dbo.Quotations SET Mobile=? WHERE Id=?", (phone, quote_id))

    if mode == "api":
        try:
            pdf = _quote_pdf_bytes(row)
        except Exception as exc:
            flash(f"تعذر إنشاء ملف PDF: {exc}", "error")
            return redirect(url_for("quote_edit", quote_id=quote_id))
        caption = _quote_share_text(row, respond_link=_quote_public_url(row))
        ok, message = qsvc.send_whatsapp_document(phone, pdf, _quote_filename(row), caption)
        if ok:
            _quote_mark_sent(row, "whatsapp", f"إرسال عرض السعر كملف عبر واتساب إلى {phone}")
            flash(message, "success")
        else:
            flash(message, "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))

    # الوضع الافتراضي: فتح واتساب برسالة جاهزة تحتوي رابط تحميل الملف
    link = _quote_public_url(row)
    text = (request.form.get("message") or "").strip()
    text = text.replace("{رابط العرض}", link) if text else _quote_share_text(row, respond_link=link)
    if link not in text:
        text += f"\n\nلتحميل العرض: {link}"
    digits = normalize_phone(phone) if phone else ""
    _quote_mark_sent(row, "whatsapp", f"مشاركة رابط عرض السعر عبر واتساب {phone}".strip())
    wa_url = f"https://wa.me/{digits}?text={quote(text)}" if digits else f"https://wa.me/?text={quote(text)}"
    return redirect(wa_url)


# ---------------------------------------------------------------------------
# الإرسال من بريد/واتساب المستخدم نفسه على جهازه (بدون أي إعدادات SMTP/API):
# - البريد: ننشئ رسالة جاهزة (.eml غير مُرسلة X-Unsent) فيها ملف PDF مرفق ونفتحها
#   ببرنامج البريد الافتراضي (Outlook) على الجهاز — المستخدم يراجعها ويضغط إرسال.
# - واتساب: ننسخ ملف PDF إلى الحافظة (Clipboard) على الجهاز، والمتصفح يفتح محادثة
#   العميل في واتساب؛ المستخدم يضغط Ctrl+V لإرفاق الملف ثم Enter.
# الملفات تُحفظ في data\quotes على نفس الجهاز الذي يعمل عليه النظام.
# ---------------------------------------------------------------------------
QUOTE_FILES_DIR = BASE_DIR / "data" / "quotes"


def _quote_save_pdf(row, subfolder="files"):
    folder = QUOTE_FILES_DIR / subfolder
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / _quote_filename(row)
    path.write_bytes(_quote_pdf_bytes(row))
    return path


def _quote_email_cc(extra=""):
    """النسخ الثابتة من الإعدادات + أي عناوين أُدخلت وقت الإرسال."""
    return qsvc.split_emails(get_setting("quote_email_cc"), extra)


def _quote_email_html(row, message, preview=False):
    """رسالة البريد بقالب الشركة (البطاقة + التوقيع). preview=True يضمّن الصور كـ data: للمعاينة."""
    images = qsvc.email_images()
    if preview:
        import base64 as _b64
        img = {k: "data:image/png;base64," + _b64.b64encode(v).decode() for k, v in images.items()}
    else:
        img = {k: f"cid:{k}" for k in images}
    signature = [l.strip() for l in (get_setting("quote_email_signature") or "").splitlines() if l.strip()]
    lines = [l.rstrip() for l in (message or "").splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    social = [(k, (get_setting("quote_" + k) or "").strip()) for k in ("social_linkedin", "social_facebook", "social_twitter") if k in images]
    html = render_template("quote_email.html", q=row, co=_quote_company(), img=img,
                           message_lines=lines, signature_lines=signature, social=social)
    text = (message or "").strip() + ("\n\n" + "\n".join(signature) if signature else "")
    return text, html, images


def _quote_build_eml(row, to, subject, message, cc=""):
    text, html, images = _quote_email_html(row, message)
    msg = qsvc.build_quote_mime({
        "X-Unsent": "1",  # يجعل Outlook يفتحها كرسالة جديدة قابلة للتعديل والإرسال
        "To": to,
        "Cc": ", ".join(_quote_email_cc(cc)),
        "Subject": subject or f"عرض سعر نظام {row['product']} — {row['company_name']}",
    }, text, html, images, _quote_pdf_bytes(row), _quote_filename(row))
    return msg.as_bytes()


def _open_on_this_pc(target):
    """يفتح ملفًا/رابطًا بالبرنامج الافتراضي عبر explorer.exe — يعمل حتى لو كان السيرفر
    يعمل بصلاحيات مسؤول (explorer يفتح البرنامج بصلاحيات المستخدم العادية)."""
    if os.name != "nt":
        raise RuntimeError("هذه الميزة تعمل على جهاز ويندوز الذي يعمل عليه النظام.")
    subprocess.Popen(["explorer.exe", str(target)], close_fds=True,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


@app.post("/quotes/<int:quote_id>/local/email-draft")
@login_required
@require_permission("quotes.send")
def quote_local_email_draft(quote_id):
    row = _quote_get(quote_id)
    if not LOCAL_DESKTOP:
        # على السيرفر السحابي: الواجهة تحمّل ملف .eml على جهاز المستخدم بدلًا من ذلك
        return jsonify(ok=False, message="")
    to = (request.form.get("to") or "").strip()
    try:
        data = _quote_build_eml(row, to, (request.form.get("subject") or "").strip(), (request.form.get("message") or "").strip(),
                                (request.form.get("cc") or "").strip())
        folder = QUOTE_FILES_DIR / "drafts"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"quote_{row['id']}_{datetime.now():%Y%m%d_%H%M%S}.eml"
        path.write_bytes(data)
        _open_on_this_pc(path)
    except Exception as exc:
        print("Quote email draft error:", exc)
        return jsonify(ok=False, message=f"تعذر فتح الرسالة في Outlook: {exc}")
    if to and to != (row.get("email") or ""):
        execute("UPDATE dbo.Quotations SET Email=? WHERE Id=?", (to, quote_id))
    _quote_mark_sent(row, "email", f"تجهيز رسالة بريد بعرض السعر إلى {to or '—'} من Outlook")
    return jsonify(ok=True)


@app.get("/quotes/<int:quote_id>/email.eml")
@login_required
@require_permission("quotes.send")
def quote_email_eml(quote_id):
    row = _quote_get(quote_id)
    data = _quote_build_eml(row, (request.args.get("to") or "").strip(),
                            (request.args.get("subject") or "").strip(), (request.args.get("message") or "").strip(),
                            (request.args.get("cc") or "").strip())
    return send_file(io.BytesIO(data), mimetype="message/rfc822", as_attachment=True,
                     download_name=_quote_filename(row)[:-4] + ".eml")


@app.route("/quotes/<int:quote_id>/email-preview", methods=["GET", "POST"])
@login_required
@require_permission("quotes.view")
def quote_email_preview(quote_id):
    """معاينة رسالة البريد كما ستظهر للعميل (القالب + التوقيع)."""
    row = _quote_get(quote_id)
    message = (request.values.get("message") or "").strip()
    _text, html, _images = _quote_email_html(row, message, preview=True)
    return Response(html, mimetype="text/html")


@app.post("/quotes/<int:quote_id>/mark-sent")
@login_required
@require_permission("quotes.send")
def quote_mark_sent(quote_id):
    row = _quote_get(quote_id)
    channel = "email" if request.form.get("channel") == "email" else "whatsapp"
    phone = (request.form.get("phone") or "").strip()
    if phone and phone != (row.get("mobile") or ""):
        execute("UPDATE dbo.Quotations SET Mobile=? WHERE Id=?", (phone, quote_id))
    _quote_mark_sent(row, channel, f"مشاركة ملف عرض السعر عبر واتساب {phone}".strip())
    return jsonify(ok=True)


@app.post("/quotes/<int:quote_id>/local/clipboard")
@login_required
@require_permission("quotes.send")
def quote_local_clipboard(quote_id):
    row = _quote_get(quote_id)
    if not LOCAL_DESKTOP:
        # على السيرفر السحابي: الواجهة تحمّل ملف PDF على جهاز المستخدم بدلًا من ذلك
        return jsonify(ok=False, message="")
    phone = (request.form.get("phone") or "").strip()
    try:
        path = _quote_save_pdf(row)
        if os.name != "nt":
            raise RuntimeError("النسخ للحافظة متاح فقط على جهاز ويندوز الذي يعمل عليه النظام.")
        env = dict(os.environ, DS_CLIP_FILE=str(path))
        # نضع الملف في الحافظة كـ "ملف منسوخ" (نفس Ctrl+C على الملف في مستكشف ويندوز)
        # مع Preferred DropEffect=Copy، ونثبّته في الحافظة حتى بعد انتهاء العملية.
        clip_script = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$files = New-Object System.Collections.Specialized.StringCollection;"
            "[void]$files.Add($env:DS_CLIP_FILE);"
            "$data = New-Object System.Windows.Forms.DataObject;"
            "$data.SetFileDropList($files);"
            "$ms = New-Object System.IO.MemoryStream(,[byte[]](5,0,0,0));"
            "$data.SetData('Preferred DropEffect', $ms);"
            "[System.Windows.Forms.Clipboard]::SetDataObject($data, $true, 10, 100)"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", clip_script],
            capture_output=True, text=True, timeout=30, env=env, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout or "").strip()[:300] or "فشل النسخ للحافظة")
        if request.form.get("reveal") == "1":
            # احتياط: فتح مجلد الملف والملف محدد — يمكن سحبه مباشرة إلى محادثة واتساب
            subprocess.Popen(["explorer.exe", f"/select,{path}"], close_fds=True)
    except Exception as exc:
        print("Quote clipboard error:", exc)
        return jsonify(ok=False, message=f"تعذر نسخ الملف تلقائيًا ({exc}).")
    if phone and phone != (row.get("mobile") or ""):
        execute("UPDATE dbo.Quotations SET Mobile=? WHERE Id=?", (phone, quote_id))
    _quote_mark_sent(row, "whatsapp", f"فتح محادثة واتساب {phone} لإرسال ملف عرض السعر")
    return jsonify(ok=True)


def _add_months(d, months):
    import calendar
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _quote_subscription_end(r, start):
    """نهاية الاشتراك = البداية + (مدة العرض + الشهور المجانية) − يوم."""
    periods = int(r.get("period_count") or 1)
    months = (periods * 12 if (r.get("billing_cycle") or "annual") == "annual" else periods) + int(r.get("bonus_months") or 0)
    return _add_months(start, months) - timedelta(days=1)


def _convert_default_start(quote):
    """بداية الاشتراك المقترحة عند التحويل: في التجديد = اليوم التالي لنهاية الاشتراك الحالي
    (إذا لم يمضِ على انتهائه أكثر من 30 يوم) حتى لا تضيع أيام على العميل؛ وإلا اليوم."""
    today = date.today()
    if not quote or not quote.get("client_id"):
        return today
    sub_id = quote.get("renewal_of_subscription_id")
    if sub_id:
        sub = fetchone("SELECT EndDate AS end_date FROM dbo.Subscriptions WHERE Id=?", (sub_id,))
    else:
        sub = fetchone("SELECT TOP 1 EndDate AS end_date FROM dbo.Subscriptions WHERE ClientId=? AND Product=? ORDER BY Id DESC",
                       (quote["client_id"], quote.get("product") or "رصد التواجد"))
    end = safe_date((sub or {}).get("end_date"))
    if end and end >= today - timedelta(days=30):
        return end + timedelta(days=1)
    return today


def _quote_subscription_price(r):
    """سعر الاشتراك قبل الضريبة لكل دورة فوترة (لحساب MRR) من مبالغ العرض."""
    periods = max(int(r.get("period_count") or 1), 1)
    subtotal = qsvc.to_decimal(r.get("subtotal"))
    cycle = "monthly" if (r.get("billing_cycle") or "annual") == "monthly" else "annual"
    return float((subtotal / periods).quantize(qsvc.TWO_PLACES)), cycle


@app.post("/subscriptions/<int:sub_id>/renewal-quote")
@login_required
@require_permission("quotes.create")
def subscription_renewal_quote(sub_id):
    """زر «عرض تجديد»: ينشئ (أو يفتح الموجود) عرض تجديد مسودة مبني على الاشتراك وآخر عرض للعميل."""
    user = current_user()
    existing = rsvc.open_renewal_quote_id(sub_id)
    quote_id = existing or rsvc.create_renewal_quote(sub_id, user["id"] if user else None, system_settings())
    if not quote_id:
        flash("عروض التجديد متاحة لاشتراكات رصد التواجد فقط.", "error")
        return redirect(request.referrer or url_for("subscriptions"))
    if not existing:
        audit("إنشاء عرض تجديد", "quotes", quote_id, f"اشتراك #{sub_id}")
        flash("تم تجهيز عرض التجديد من بيانات الاشتراك. راجع السعر ثم أرسله للعميل.", "success")
    else:
        flash("يوجد عرض تجديد مفتوح لهذا الاشتراك — فتحناه لك.", "success")
    return redirect(url_for("quote_edit", quote_id=quote_id))


@app.post("/quotes/<int:quote_id>/convert")
@login_required
@require_permission("quotes.edit")
def quote_convert(quote_id):
    """تحويل العرض المعتمد إلى اشتراك فعلي: ينشئ العميل (لو غير موجود) ويضيف/يجدد
    اشتراك رصد التواجد بتواريخ محسوبة من مدة العرض، ويربط العرض بالاشتراك."""
    row = _quote_get(quote_id)
    if row.get("converted_subscription_id"):
        flash("هذا العرض محوّل لاشتراك بالفعل.", "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    start = safe_date(request.form.get("start_date")) or date.today()
    end = safe_date(request.form.get("end_date")) or _quote_subscription_end(row, start)
    if end < start:
        flash("تاريخ نهاية الاشتراك قبل تاريخ البداية.", "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    product = row.get("product") or "رصد التواجد"
    plan = row.get("package_name") or None
    user = current_user()

    client_id = row.get("client_id")
    lead = None
    if row.get("lead_id"):
        lead = fetchone("SELECT Id AS id, Owner AS owner, CityId AS city_id, Notes AS notes, ConvertedClientId AS converted_client_id FROM dbo.Leads WHERE Id=?", (row["lead_id"],))
        if not client_id and lead and lead.get("converted_client_id"):
            client_id = lead["converted_client_id"]
    renewed = False
    with connect() as con:
        cur = con.cursor()
        if not client_id:
            if not has_permission(user, "clients.create"):
                abort(403)
            owner = ((lead or {}).get("owner") or "").strip() or get_setting("default_owner", "").strip() or choose_random_owner("RASD")
            cur.execute("""
                INSERT INTO dbo.Clients(CompanyName,Email,Mobile,SourceOverallStatus,EmployeeCount,AccountOwner,CustomerType,Notes,CityId)
                OUTPUT INSERTED.Id VALUES(?,?,?,N'نشط',?,?,N'RASD',?,?)
            """, (row["company_name"], row.get("email"), row.get("mobile"), int(row.get("employee_count") or 0),
                  owner, "أُنشئ من عرض سعر", (lead or {}).get("city_id")))
            client_id = int(cur.fetchone()[0])
        else:
            cur.execute("UPDATE dbo.Clients SET EmployeeCount=? WHERE Id=? AND ISNULL(EmployeeCount,0) < ?",
                        (int(row.get("employee_count") or 0), client_id, int(row.get("employee_count") or 0)))
        cur.execute("SELECT TOP 1 Id FROM dbo.Subscriptions WHERE ClientId=? AND Product=? ORDER BY Id DESC", (client_id, product))
        existing = cur.fetchone()
        price, cycle = _quote_subscription_price(row)
        if existing:
            # عميل رصد له اشتراك واحد لكل نظام — نجدد نفس الاشتراك بدل إضافة مكرر
            sub_id = int(existing[0])
            renewed = True
            cur.execute("""UPDATE dbo.Subscriptions SET PlanName=?,SubscriptionType=N'مدفوع',SourceStatus=N'فعال',StartDate=?,EndDate=?,
                                  Price=?,BillingCycle=?
                           WHERE Id=?""", (plan, start, end, price, cycle, sub_id))
        else:
            cur.execute("""INSERT INTO dbo.Subscriptions(ClientId,Product,PlanName,SubscriptionType,SourceStatus,StartDate,EndDate,Price,BillingCycle)
                           OUTPUT INSERTED.Id VALUES(?,?,?,N'مدفوع',N'فعال',?,?,?,?)""",
                        (client_id, product, plan, start, end, price, cycle))
            sub_id = int(cur.fetchone()[0])
        invoice_number = None
        if request.form.get("create_invoice") == "1" and qsvc.to_decimal(row.get("total")) > 0:
            # فاتورة ضريبية بمبالغ العرض نفسها (العرض يُحوَّل بعد السداد)
            cur.execute("SELECT VatNumber FROM dbo.Clients WHERE Id=?", (client_id,))
            vat_row = cur.fetchone()
            invoice_number = "INV-" + datetime.now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3).upper()
            cur.execute("""
                INSERT INTO dbo.Invoices(ClientId,SubscriptionId,InvoiceNumber,Amount,Currency,PaymentReference,Source,IssuedAt,
                                         SubtotalAmount,VatRate,VatAmount,InvoiceType,Description)
                VALUES(?,?,?,?,N'SAR',?,N'عرض سعر',SYSDATETIME(),?,?,?,?,?)
            """, (client_id, sub_id, invoice_number, float(qsvc.to_decimal(row.get("total"))), row.get("number"),
                  float(qsvc.to_decimal(row.get("subtotal"))), float(qsvc.to_decimal(row.get("vat_rate"), "15")),
                  float(qsvc.to_decimal(row.get("vat_amount"))), isvc.invoice_type_for(vat_row[0] if vat_row else ""),
                  f"اشتراك {product} من \u2066{start.isoformat()}\u2069 إلى \u2066{end.isoformat()}\u2069"))
        cur.execute("""UPDATE dbo.Quotations SET Status=N'تم الاشتراك', ClientId=?, ConvertedSubscriptionId=?, ConvertedAt=SYSDATETIME(),
                       SubscriptionStart=?, SubscriptionEnd=?, UpdatedAt=SYSDATETIME() WHERE Id=?""",
                    (client_id, sub_id, start, end, quote_id))
        if lead and not lead.get("converted_client_id"):
            cur.execute("""UPDATE dbo.Leads SET Status=N'تحولت لعميل', ConvertedClientId=?, ConvertedAt=SYSDATETIME(), UpdatedAt=SYSDATETIME()
                           WHERE Id=?""", (client_id, lead["id"]))
        con.commit()
    summary = f"تحويل عرض السعر إلى اشتراك {product} ({'تجديد' if renewed else 'جديد'}) من {start} إلى {end}"
    if invoice_number:
        summary += f" — فاتورة {invoice_number}"
    try:
        execute("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)", (client_id, user["id"] if user else None, summary))
    except Exception:
        pass
    audit("تحويل عرض سعر لاشتراك", "quotes", quote_id, summary)
    flash(("تم تجديد اشتراك العميل" if renewed else "تم إنشاء اشتراك العميل") + f" حتى {qsvc.arabic_date(end)} ✔"
          + (f" وإصدار الفاتورة {invoice_number}" if invoice_number else ""), "success")
    return redirect(url_for("client_details", client_id=client_id))


@app.post("/quotes/<int:quote_id>/duplicate")
@login_required
@require_permission("quotes.create")
def quote_duplicate(quote_id):
    _quote_get(quote_id)
    validity = qsvc.to_int(get_setting("quote_validity_days"), 30, 1, 365)
    user = current_user()
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.Quotations(
                ClientId,LeadId,CompanyName,ContactName,Email,Mobile,Product,PackageName,
                FingerprintEnabled,FaceEnabled,VoiceEnabled,EmployeeCount,UsersCount,BillingCycle,PeriodCount,BonusMonths,
                PricePerEmployee,VatRate,PricesIncludeVat,ManualTotal,Subtotal,VatAmount,Total,
                ValidUntil,Notes,Status,PublicToken,CreatedBy)
            OUTPUT INSERTED.Id
            SELECT ClientId,LeadId,CompanyName,ContactName,Email,Mobile,Product,PackageName,
                FingerprintEnabled,FaceEnabled,VoiceEnabled,EmployeeCount,UsersCount,BillingCycle,PeriodCount,BonusMonths,
                PricePerEmployee,VatRate,PricesIncludeVat,ManualTotal,Subtotal,VatAmount,Total,
                ?,Notes,N'مسودة',?,?
            FROM dbo.Quotations WHERE Id=?
        """, (date.today() + timedelta(days=validity), secrets.token_urlsafe(24), user["id"] if user else None, quote_id))
        new_id = int(cur.fetchone()[0])
        cur.execute("UPDATE dbo.Quotations SET QuoteNumber=? WHERE Id=?", (f"QT-{date.today().year}-{new_id:04d}", new_id))
        con.commit()
    audit("نسخ عرض سعر", "quotes", new_id, f"من العرض {quote_id}")
    flash("تم إنشاء نسخة جديدة من العرض.", "success")
    return redirect(url_for("quote_edit", quote_id=new_id))


@app.post("/quotes/<int:quote_id>/delete")
@login_required
@require_permission("quotes.delete")
def quote_delete(quote_id):
    quote = _quote_get(quote_id)
    execute("UPDATE dbo.Quotations SET IsDeleted=1, PublicToken=NULL, UpdatedAt=SYSDATETIME() WHERE Id=?", (quote_id,))
    audit("حذف عرض سعر", "quotes", quote_id, quote.get("company_name"))
    flash("تم حذف عرض السعر.", "success")
    return redirect(url_for("quotes"))
