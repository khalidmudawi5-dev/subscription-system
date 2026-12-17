"""مسار التجديد: عرض سعر تجديد يُجهَّز من الاشتراك نفسه، يدويًا (زر) أو تلقائيًا قبل الانتهاء.

نفس نمط odoo_leads_sync.py: يقرأ الإعدادات من dbo.AppSettings، وحلقة scheduler_loop خفيفة
تعمل داخل عملية DS، ولا يوقف السيرفر أبدًا بسبب خطأ هنا.

المسار كاملًا:
  اشتراك يقترب من الانتهاء → عرض تجديد (مسودة) مبني على آخر عرض للعميل أو على سعر الاشتراك
  → يُرسل للعميل → يوافق → «تحويل لاشتراك» يمدد نفس الاشتراك ويحدّث سعره ويُصدر الفاتورة.
"""
from __future__ import annotations

import secrets
import time
from datetime import date, timedelta
from decimal import Decimal

from db import connect, fetchall, fetchone

RENEWAL_PRODUCT = "رصد التواجد"  # عروض الأسعار في النظام مصممة لرصد التواجد فقط

DEFAULTS = {
    "auto_renewal_quotes_enabled": "0",
    "auto_renewal_quotes_days": "30",
    "quote_vat_rate": "15",
    "quote_validity_days": "30",
    "quote_default_package": "الباقة المخصصة",
    "quote_default_price": "100",
}


def _settings():
    values = dict(DEFAULTS)
    try:
        for row in fetchall("SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings"):
            if row["k"] in values:
                values[row["k"]] = row["v"] if row["v"] is not None else ""
    except Exception:
        pass
    return values


def _int(value, default, minimum, maximum):
    try:
        return max(minimum, min(maximum, int(str(value).strip())))
    except (TypeError, ValueError):
        return default


def _dec(value, default="0"):
    try:
        return Decimal(str(value if value not in (None, "") else default))
    except Exception:
        return Decimal(default)


def open_renewal_quote_id(subscription_id):
    """عرض تجديد قائم (غير محوّل وغير مرفوض/منتهي) لنفس الاشتراك، حتى لا نكرر العروض."""
    row = fetchone("""
        SELECT TOP 1 Id AS id FROM dbo.Quotations
        WHERE RenewalOfSubscriptionId=? AND ConvertedSubscriptionId IS NULL
          AND Status NOT IN (N'مرفوض', N'منتهي')
        ORDER BY Id DESC
    """, (subscription_id,))
    return int(row["id"]) if row else None


def renewal_quote_values(subscription_id, cfg=None):
    """قيم عرض التجديد: تُنسخ من آخر عرض للعميل إن وُجد، وإلا من سعر الاشتراك والإعدادات.

    يرجع None إذا الاشتراك غير موجود أو ليس لنظام رصد التواجد.
    """
    cfg = cfg or _settings()
    sub = fetchone("""
        SELECT s.Id AS id, s.ClientId AS client_id, s.Product AS product, s.PlanName AS [plan],
               s.EndDate AS end_date, s.Price AS price, s.BillingCycle AS billing_cycle,
               c.CompanyName AS company_name, c.Email AS email, c.Mobile AS mobile,
               c.EmployeeCount AS employee_count, c.IdentityUsers AS identity_users
        FROM dbo.Subscriptions s JOIN dbo.Clients c ON c.Id = s.ClientId
        WHERE s.Id=?
    """, (subscription_id,))
    if not sub or (sub.get("product") or "") != RENEWAL_PRODUCT:
        return None
    last = fetchone("""
        SELECT TOP 1 PackageName AS package_name, FaceEnabled AS face, VoiceEnabled AS voice,
               EmployeeCount AS employee_count, UsersCount AS users_count, BillingCycle AS billing_cycle,
               PeriodCount AS period_count, PricePerEmployee AS price_per_employee,
               PricesIncludeVat AS prices_include_vat, ContactName AS contact_name
        FROM dbo.Quotations
        WHERE ClientId=? AND Product=?
        ORDER BY CASE WHEN ConvertedSubscriptionId IS NOT NULL THEN 0 ELSE 1 END, Id DESC
    """, (sub["client_id"], RENEWAL_PRODUCT)) or {}

    employees = int(last.get("employee_count") or sub.get("employee_count") or 1)
    cycle = last.get("billing_cycle") or ("monthly" if sub.get("billing_cycle") == "monthly" else "annual")
    price_per_employee = last.get("price_per_employee")
    prices_include_vat = bool(last.get("prices_include_vat")) if last else False
    if price_per_employee is None:
        if sub.get("price") is not None and employees:
            # سعر الاشتراك محفوظ قبل الضريبة لكل دورة: نوزّعه على الموظفين
            price_per_employee = (_dec(sub["price"]) / employees).quantize(Decimal("0.01"))
            prices_include_vat = False
        else:
            price_per_employee = _dec(cfg.get("quote_default_price"), "100")
            prices_include_vat = True
    end = sub.get("end_date")
    validity = _int(cfg.get("quote_validity_days"), 30, 1, 365)
    note = "عرض تجديد اشتراك " + RENEWAL_PRODUCT
    if end:
        note += f" — الاشتراك الحالي ينتهي في {end.isoformat()}"
    return {
        "client_id": sub["client_id"], "company_name": sub["company_name"],
        "contact_name": last.get("contact_name") or None,
        "email": sub.get("email") or None, "mobile": sub.get("mobile") or None,
        "product": RENEWAL_PRODUCT,
        "package_name": last.get("package_name") or sub.get("plan") or cfg.get("quote_default_package") or "الباقة المخصصة",
        "fingerprint": True, "face": bool(last.get("face")), "voice": bool(last.get("voice")),
        "employee_count": employees,
        "users_count": int(last.get("users_count") or sub.get("identity_users") or 1),
        "billing_cycle": cycle, "period_count": int(last.get("period_count") or 1), "bonus_months": 0,
        "price_per_employee": _dec(price_per_employee),
        "vat_rate": _dec(cfg.get("quote_vat_rate"), "15"),
        "prices_include_vat": prices_include_vat,
        "manual_total": False, "total": None,
        "quote_date": date.today(), "valid_until": date.today() + timedelta(days=validity),
        "notes": note, "status": "مسودة", "lead_id": None,
        "renewal_of_subscription_id": sub["id"], "subscription_end": end,
    }


def create_renewal_quote(subscription_id, created_by=None, cfg=None):
    """ينشئ عرض تجديد (مسودة) ويرجع رقمه، أو العرض المفتوح الموجود مسبقًا، أو None."""
    existing = open_renewal_quote_id(subscription_id)
    if existing:
        return existing
    v = renewal_quote_values(subscription_id, cfg)
    if not v:
        return None
    import quote_service as qsvc  # متأخر: يحمّل notification_service فقط عند الحاجة
    totals = qsvc.calculate_totals(v["employee_count"], v["price_per_employee"], v["billing_cycle"],
                                   v["period_count"], v["vat_rate"], v["prices_include_vat"])
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.Quotations(
                ClientId,LeadId,CompanyName,ContactName,Email,Mobile,Product,PackageName,
                FingerprintEnabled,FaceEnabled,VoiceEnabled,EmployeeCount,UsersCount,BillingCycle,PeriodCount,BonusMonths,
                PricePerEmployee,VatRate,PricesIncludeVat,ManualTotal,Subtotal,VatAmount,Total,
                ValidUntil,Notes,Status,PublicToken,CreatedBy,RenewalOfSubscriptionId
            ) OUTPUT INSERTED.Id
            VALUES(?,NULL,?,?,?,?,?,?,1,?,?,?,?,?,?,0,?,?,?,0,?,?,?,?,?,N'مسودة',?,?,?)
        """, (
            v["client_id"], v["company_name"], v["contact_name"], v["email"], v["mobile"], v["product"],
            v["package_name"], v["face"], v["voice"], v["employee_count"], v["users_count"], v["billing_cycle"],
            v["period_count"], v["price_per_employee"], v["vat_rate"], v["prices_include_vat"],
            totals["subtotal"], totals["vat"], totals["total"], v["valid_until"], v["notes"],
            secrets.token_urlsafe(24), created_by, subscription_id,
        ))
        new_id = int(cur.fetchone()[0])
        cur.execute("UPDATE dbo.Quotations SET QuoteNumber=? WHERE Id=?", (f"QT-{date.today().year}-{new_id:04d}", new_id))
        con.commit()
    return new_id


def due_subscriptions(days, today=None):
    today = today or date.today()
    return fetchall("""
        SELECT s.Id AS id FROM dbo.Subscriptions s
        WHERE s.Product=? AND ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف')
          AND ISNULL(s.SubscriptionType,N'') NOT IN (N'مجاني',N'مجانى')
          AND s.EndDate BETWEEN ? AND ?
          AND NOT EXISTS (SELECT 1 FROM dbo.Quotations q
                          WHERE q.RenewalOfSubscriptionId=s.Id AND q.CreatedAt >= DATEADD(day, -?, s.EndDate))
        ORDER BY s.EndDate
    """, (RENEWAL_PRODUCT, today, today + timedelta(days=days), days + 30))


def run_once(cfg=None):
    """ينشئ عروض التجديد المستحقة. يرجع عدد العروض الجديدة."""
    cfg = cfg or _settings()
    days = _int(cfg.get("auto_renewal_quotes_days"), 30, 1, 180)
    created = 0
    for row in due_subscriptions(days):
        try:
            if not open_renewal_quote_id(row["id"]) and create_renewal_quote(row["id"], None, cfg):
                created += 1
        except Exception:
            continue  # اشتراك واحد فيه مشكلة لا يمنع البقية
    return created


def scheduler_loop():
    """يفحص مرة كل ساعة (والإعدادات تُقرأ في كل مرة، فالتفعيل/التعطيل ينعكس مباشرة).

    ينتظر دقيقتين أولًا حتى تنتهي تهيئة قاعدة البيانات (إضافة الأعمدة) عند تشغيل السيرفر."""
    time.sleep(120)
    while True:
        try:
            cfg = _settings()
            if str(cfg.get("auto_renewal_quotes_enabled") or "").strip() == "1":
                run_once(cfg)
        except Exception:
            pass
        time.sleep(3600)
