"""البحث العام: كلمة واحدة تبحث في العملاء والفرص والعروض والفواتير والدعم والمتطلبات.

كل قسم يظهر فقط لمن يملك صلاحية عرضه، والنتائج محدودة (TOP) حتى يبقى البحث سريعًا.
"""
from flask import url_for

from db import fetchall
from ds.rbac import has_permission
from ds.settings_store import support_module_enabled

MIN_QUERY_LENGTH = 2


def like_pattern(q):
    """نمط LIKE آمن في SQL Server: الرموز % و _ و [ تُبحث كنص عادي."""
    escaped = str(q).replace("[", "[[]").replace("%", "[%]").replace("_", "[_]")
    return f"%{escaped}%"


def _digits(q):
    """أرقام الجوال: 0501234567 تطابق 966501234567 المخزنة والعكس."""
    digits = "".join(ch for ch in str(q) if ch.isdigit())
    if digits.startswith("966"):
        digits = digits[3:]
    if digits.startswith("0"):
        digits = digits[1:]
    return digits if len(digits) >= 6 else ""


def _clients(q, like, limit):
    digits = _digits(q)
    sql = f"""
        SELECT TOP {int(limit)} c.Id AS id,c.CompanyName AS company_name,c.CompanyNameEn AS company_name_en,
               c.CommercialRegistration AS cr,c.VatNumber AS vat,c.Email AS email,c.Mobile AS mobile
        FROM dbo.Clients c
        WHERE c.CompanyName LIKE ? OR c.CompanyNameEn LIKE ? OR c.CommercialRegistration LIKE ?
           OR c.VatNumber LIKE ? OR c.Email LIKE ? OR c.Subdomain LIKE ? OR c.Mobile LIKE ?{' OR c.Mobile LIKE ?' if digits else ''}
        ORDER BY CASE WHEN c.CompanyName LIKE ? THEN 0 ELSE 1 END, c.CompanyName
    """
    params = [like] * 7 + ([like_pattern(digits)] if digits else []) + [like_pattern(q)[1:]]
    items = []
    for r in fetchall(sql, tuple(params)):
        meta = [x for x in (r.get("company_name_en"), r.get("cr") and f"س.ت {r['cr']}", r.get("email"), r.get("mobile")) if x]
        items.append({
            "title": r["company_name"],
            "subtitle": " • ".join(meta),
            "url": url_for("client_details", client_id=r["id"]),
        })
    return items


def _leads(q, like, limit, can_edit):
    rows = fetchall(f"""
        SELECT TOP {int(limit)} l.Id AS id,l.CompanyName AS company_name,l.ContactName AS contact_name,
               l.Status AS status,l.Mobile AS mobile,l.Email AS email
        FROM dbo.Leads l
        WHERE l.CompanyName LIKE ? OR l.ContactName LIKE ? OR l.Email LIKE ? OR l.Mobile LIKE ?
        ORDER BY l.CreatedAt DESC
    """, (like, like, like, like))
    items = []
    for r in rows:
        url = url_for("lead_edit", lead_id=r["id"]) if can_edit else url_for("leads", q=r["company_name"])
        meta = [x for x in (r.get("status"), r.get("contact_name"), r.get("mobile") or r.get("email")) if x]
        items.append({"title": r["company_name"], "subtitle": " • ".join(meta), "url": url})
    return items


def _quotes(q, like, limit):
    rows = fetchall(f"""
        SELECT TOP {int(limit)} qt.Id AS id,qt.QuoteNumber AS quote_number,qt.CompanyName AS company_name,
               qt.Status AS status,qt.Total AS total
        FROM dbo.Quotations qt
        WHERE qt.QuoteNumber LIKE ? OR qt.CompanyName LIKE ? OR qt.ContactName LIKE ? OR qt.Email LIKE ?
        ORDER BY qt.CreatedAt DESC
    """, (like, like, like, like))
    items = []
    for r in rows:
        meta = [x for x in (r.get("quote_number"), r.get("status")) if x]
        if r.get("total") is not None:
            meta.append(f"{float(r['total']):,.2f} ر.س")
        items.append({"title": r["company_name"], "subtitle": " • ".join(meta),
                      "url": url_for("quote_edit", quote_id=r["id"])})
    return items


def _invoices(q, like, limit):
    rows = fetchall(f"""
        SELECT TOP {int(limit)} i.Id AS id,i.InvoiceNumber AS invoice_number,i.Amount AS amount,
               c.CompanyName AS company_name
        FROM dbo.Invoices i
        INNER JOIN dbo.Clients c ON c.Id=i.ClientId
        WHERE i.InvoiceNumber LIKE ? OR i.PaymentReference LIKE ?
        ORDER BY i.CreatedAt DESC
    """, (like, like))
    return [{
        "title": f"فاتورة {r['invoice_number']}",
        "subtitle": f"{r['company_name']} • {float(r['amount'] or 0):,.2f} ر.س",
        "url": url_for("invoice_print", invoice_id=r["id"]),
    } for r in rows]


def _tickets(q, like, limit):
    rows = fetchall(f"""
        SELECT TOP {int(limit)} t.Id AS id,t.ClientId AS client_id,t.Subject AS subject,t.Status AS status,
               c.CompanyName AS company_name
        FROM dbo.SupportTickets t
        INNER JOIN dbo.Clients c ON c.Id=t.ClientId
        WHERE t.Subject LIKE ? OR t.Notes LIKE ?
        ORDER BY t.OpenedAt DESC
    """, (like, like))
    return [{
        "title": r["subject"],
        "subtitle": f"{r['company_name']} • {r['status']}",
        "url": url_for("client_details", client_id=r["client_id"]),
    } for r in rows]


def _requirements(q, like, limit):
    rows = fetchall(f"""
        SELECT TOP {int(limit)} r.Id AS id,r.ClientOrTeam AS client_or_team,r.RequirementText AS text,
               r.Status AS status
        FROM dbo.RequirementLog r
        WHERE r.IsDeleted=0 AND (r.RequirementText LIKE ? OR r.ClientOrTeam LIKE ?)
        ORDER BY r.CreatedAt DESC
    """, (like, like))
    items = []
    for r in rows:
        text = " ".join(str(r.get("text") or "").split())
        items.append({
            "title": text[:90] + ("…" if len(text) > 90 else ""),
            "subtitle": " • ".join(x for x in (r.get("client_or_team"), r.get("status")) if x),
            "url": url_for("requirements", q=q),
        })
    return items


def global_search(user, q, limit=8):
    """يرجع قائمة مجموعات [{key,label,results,more_url}] حسب صلاحيات المستخدم."""
    q = " ".join(str(q or "").split())[:100]
    if len(q) < MIN_QUERY_LENGTH:
        return []
    like = like_pattern(q)
    sections = []

    def add(key, label, perm, fn, more_url=None):
        if perm and not has_permission(user, perm):
            return
        try:
            items = fn()
        except Exception:  # قسم واحد يفشل (جدول غير موجود مثلًا) لا يوقف البحث كله
            items = []
        if items:
            sections.append({"key": key, "label": label, "results": items, "more_url": more_url})

    add("clients", "العملاء", "clients.view", lambda: _clients(q, like, limit), url_for("subscriptions", q=q))
    add("leads", "الفرص", "leads.view",
        lambda: _leads(q, like, limit, has_permission(user, "leads.edit")), url_for("leads", q=q))
    add("quotes", "عروض الأسعار", "quotes.view", lambda: _quotes(q, like, limit), url_for("quotes", q=q))
    add("invoices", "الفواتير", "clients.view", lambda: _invoices(q, like, limit))
    if support_module_enabled():
        add("tickets", "تذاكر الدعم", "support.view", lambda: _tickets(q, like, limit))
    add("requirements", "المتطلبات", "requirements.view",
        lambda: _requirements(q, like, limit), url_for("requirements", q=q))
    return sections
