"""مؤشرات الإيرادات: الإيراد الشهري المتكرر (MRR)، السنوي (ARR)، الإيراد المعرّض للخطر، والمحصّل.

كل المبالغ قبل الضريبة. سعر الاشتراك (Subscriptions.Price) هو قيمة دورة فوترة واحدة،
ويُحوَّل لقيمة شهرية بقسمته على عدد أشهر الدورة.
"""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from db import fetchall
from ds.settings_store import get_setting

BILLING_CYCLES = {
    "monthly": ("شهري", 1),
    "quarterly": ("ربع سنوي", 3),
    "semiannual": ("نصف سنوي", 6),
    "annual": ("سنوي", 12),
}
DEFAULT_CYCLE = "annual"
TWO_PLACES = Decimal("0.01")

# نفس تعريف "غير منتهي" المستخدم في لوحة التحكم
_NOT_ENDED = "ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف')"


def normalize_cycle(value):
    value = (value or "").strip()
    return value if value in BILLING_CYCLES else DEFAULT_CYCLE


def cycle_label(value):
    return BILLING_CYCLES[normalize_cycle(value)][0]


def parse_price(value):
    """سعر من نموذج: يقبل الأرقام العربية والفواصل، ويرجع None إذا فارغ أو غير صالح أو سالب."""
    text = str(value or "").strip().replace(",", "").replace("٬", "")
    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    if not text:
        return None
    try:
        price = Decimal(text).quantize(TWO_PLACES, ROUND_HALF_UP)
    except Exception:
        return None
    if price < 0 or price >= Decimal("10000000000"):
        return None
    return price


def cycle_from_period(start_date, end_date):
    """تقدير دورة الفوترة من مدة الاشتراك (للاشتراكات القادمة من رصد التواجد)."""
    if not start_date or not end_date:
        return DEFAULT_CYCLE
    days = (end_date - start_date).days
    if days <= 45:
        return "monthly"
    if days <= 120:
        return "quarterly"
    if days <= 250:
        return "semiannual"
    return "annual"


def monthly_value(price, cycle):
    if price is None:
        return Decimal("0")
    return (Decimal(str(price)) / BILLING_CYCLES[normalize_cycle(cycle)][1]).quantize(TWO_PLACES, ROUND_HALF_UP)


def _legacy_divisor():
    """الفواتير القديمة (بدون SubtotalAmount) مبلغها شامل الضريبة: نقسم على (1 + النسبة)."""
    try:
        rate = Decimal(str(get_setting("quote_vat_rate") or "15"))
    except Exception:
        rate = Decimal("15")
    return float(1 + rate / 100)


_NET_AMOUNT = "COALESCE(SubtotalAmount, Amount / ?)"


def _money(value):
    return f"{Decimal(value or 0):,.2f}"


def revenue_summary(today=None):
    """المؤشرات المختصرة للوحة التحكم وصفحة الإيرادات."""
    today = today or date.today()
    rows = fetchall(f"""
        SELECT s.Id AS id, s.Price AS price, s.BillingCycle AS billing_cycle, s.EndDate AS end_date,
               s.SubscriptionType AS subscription_type
        FROM dbo.Subscriptions s
        WHERE {_NOT_ENDED} AND (s.EndDate IS NULL OR s.EndDate >= ?)
    """, (today,))
    mrr = Decimal("0")
    priced = unpriced = 0
    at_risk = {30: Decimal("0"), 60: Decimal("0"), 90: Decimal("0")}
    for r in rows:
        if r.get("subscription_type") in ("مجاني", "مجانى"):
            continue
        if r.get("price") is None:
            unpriced += 1
            continue
        priced += 1
        mrr += monthly_value(r["price"], r.get("billing_cycle"))
        end = r.get("end_date")
        if end is not None:
            left = (end - today).days
            for window in at_risk:
                if left <= window:
                    at_risk[window] += Decimal(str(r["price"]))

    lost = fetchall("""
        SELECT s.Price AS price, s.BillingCycle AS billing_cycle
        FROM dbo.Subscriptions s
        WHERE s.Price IS NOT NULL AND s.EndDate >= ? AND s.EndDate < ?
    """, (today - timedelta(days=90), today))
    lost_mrr = sum((monthly_value(r["price"], r.get("billing_cycle")) for r in lost), Decimal("0"))

    month_start = today.replace(day=1)
    collected = fetchall("""
        SELECT SUM({_NET_AMOUNT}) AS total
        FROM dbo.Invoices WHERE COALESCE(IssuedAt, CreatedAt) >= ?
    """.format(_NET_AMOUNT=_NET_AMOUNT), (_legacy_divisor(), month_start))
    collected_month = Decimal(str((collected[0] if collected else {}).get("total") or 0))

    return {
        "mrr": mrr, "arr": mrr * 12,
        "mrr_label": _money(mrr), "arr_label": _money(mrr * 12),
        "priced": priced, "unpriced": unpriced,
        "at_risk": at_risk, "at_risk_labels": {k: _money(v) for k, v in at_risk.items()},
        "lost_mrr": lost_mrr, "lost_mrr_label": _money(lost_mrr), "lost_count": len(lost),
        "collected_month": collected_month, "collected_month_label": _money(collected_month),
    }


def upcoming_renewals(today=None, days=90):
    today = today or date.today()
    rows = fetchall(f"""
        SELECT s.Id AS id, s.ClientId AS client_id, c.CompanyName AS company_name, s.Product AS product,
               s.PlanName AS [plan], s.Price AS price, s.BillingCycle AS billing_cycle, s.EndDate AS end_date,
               c.AccountOwner AS owner
        FROM dbo.Subscriptions s JOIN dbo.Clients c ON c.Id = s.ClientId
        WHERE {_NOT_ENDED} AND s.EndDate BETWEEN ? AND ?
        ORDER BY s.EndDate ASC, s.Id ASC
    """, (today, today + timedelta(days=days)))
    for r in rows:
        r["days_left"] = (r["end_date"] - today).days if r.get("end_date") else None
        r["cycle_label"] = cycle_label(r.get("billing_cycle"))
        r["price_label"] = _money(r["price"]) if r.get("price") is not None else None
    return rows


def monthly_collections(today=None, months=12):
    """المحصّل (قبل الضريبة) لكل شهر خلال آخر 12 شهرًا، من الأقدم للأحدث."""
    today = today or date.today()
    first = today.replace(day=1)
    for _ in range(months - 1):
        first = (first - timedelta(days=1)).replace(day=1)
    rows = fetchall("""
        SELECT YEAR(COALESCE(IssuedAt, CreatedAt)) AS y, MONTH(COALESCE(IssuedAt, CreatedAt)) AS m,
               SUM({_NET_AMOUNT}) AS total, COUNT(*) AS invoices
        FROM dbo.Invoices WHERE COALESCE(IssuedAt, CreatedAt) >= ?
        GROUP BY YEAR(COALESCE(IssuedAt, CreatedAt)), MONTH(COALESCE(IssuedAt, CreatedAt))
    """.format(_NET_AMOUNT=_NET_AMOUNT), (_legacy_divisor(), first))
    by_month = {(int(r["y"]), int(r["m"])): r for r in rows}
    out, cursor = [], first
    for _ in range(months):
        r = by_month.get((cursor.year, cursor.month)) or {}
        total = Decimal(str(r.get("total") or 0))
        out.append({"key": f"{cursor.year}-{cursor.month:02d}", "total": total, "label": _money(total),
                    "invoices": int(r.get("invoices") or 0)})
        cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
    peak = max((m["total"] for m in out), default=Decimal("0"))
    for m in out:
        m["pct"] = int(m["total"] / peak * 100) if peak else 0
    return out
