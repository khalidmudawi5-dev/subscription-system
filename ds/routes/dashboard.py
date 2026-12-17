"""لوحة التحكم الرئيسية."""
import traceback
from datetime import date, timedelta
from urllib.parse import quote

from flask import jsonify, render_template, url_for

from db import fetchall, fetchone
from ds import revenue as rev
from ds.rbac import has_permission
from ds.security import current_user, login_required
from ds.settings_store import get_bool_setting, get_int_setting, support_module_enabled
from ds.utils import days_left, display_state, normalize_phone, reminder_text, safe_date
from ds.web import app


@app.get("/")
@login_required
def dashboard():
    today = date.today()
    reminder_days = get_int_setting("reminder_days", 15)
    support_days = get_int_setting("support_reminder_days", 15)
    d_reminder = today + timedelta(days=reminder_days)
    d_support = today + timedelta(days=support_days)
    total_clients = fetchone("SELECT COUNT(*) AS c FROM dbo.Clients")['c']
    total_subs = fetchone("SELECT COUNT(*) AS c FROM dbo.Subscriptions")['c']
    active = fetchone("""
        SELECT COUNT(*) AS c FROM dbo.Subscriptions
        WHERE ISNULL(SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (EndDate IS NULL OR EndDate>?)
    """, (d_reminder,))["c"]
    expiring = fetchone("""
        SELECT COUNT(*) AS c FROM dbo.Subscriptions
        WHERE ISNULL(SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND EndDate BETWEEN ? AND ?
    """, (today, d_reminder))["c"]
    expired = fetchone("""
        SELECT COUNT(*) AS c FROM dbo.Subscriptions
        WHERE ISNULL(SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (EndDate IS NOT NULL AND EndDate<?)
    """, (today,))["c"]
    open_tickets = fetchone("SELECT COUNT(*) AS c FROM dbo.SupportTickets WHERE Status=N'مفتوح'")["c"]
    sla_breached = 0
    if open_tickets:
        try:
            sla_breached = (fetchone("""
                SELECT COUNT(*) AS c FROM dbo.SupportTickets
                WHERE Status=N'مفتوح' AND ((FirstResponseAt IS NULL AND ResponseDueAt < SYSDATETIME())
                                          OR ResolveDueAt < SYSDATETIME())
            """) or {}).get("c") or 0
        except Exception:
            traceback.print_exc()  # مؤشر إضافي: تعطله لا يوقف لوحة التحكم

    # Subscription distribution for the dashboard donut chart (display-only, no new query logic —
    # reuses the same active/expiring/expired counts already computed above).
    chart_total = active + expiring + expired
    if chart_total > 0:
        active_pct = round(active / chart_total * 100)
        expiring_pct = round(expiring / chart_total * 100)
        expired_pct = max(0, 100 - active_pct - expiring_pct)
    else:
        active_pct = expiring_pct = expired_pct = 0
    chart_stop1 = active_pct
    chart_stop2 = active_pct + expiring_pct

    # قائمة "تنبيهات انتهاء الاشتراكات" القديمة انتقلت إلى Carousel (الاشتراكات القريبة من
    # الانتهاء) الذي يُحمَّل عبر /dashboard/sections — فلا نكرر نفس الاستعلام هنا.
    user = current_user()
    perms = _dashboard_permissions(user)
    leads_open = None
    if perms["leads"]:
        leads_open = fetchone("""SELECT COUNT(*) AS c FROM dbo.Leads
                                 WHERE Status NOT IN (N'تحولت لعميل',N'مرفوضة')""")["c"]
    odoo_clients_count = None
    if perms["odoo"]:
        odoo_clients_count = fetchone("SELECT COUNT(*) AS c FROM dbo.Clients WHERE CustomerType=N'ODOO'")["c"]
    revenue = None
    if has_permission(user, "reports.view"):
        try:
            revenue = rev.revenue_summary(today)
        except Exception:
            traceback.print_exc()  # مؤشرات الإيراد إضافية: تعطلها لا يوقف لوحة التحكم
    support_due = fetchall("""
        SELECT TOP 10 sc.Id AS id,sc.ClientId AS client_id,sc.StartDate AS start_date,
               sc.EndDate AS end_date,sc.Status AS status,sc.Owner AS owner,sc.Notes AS notes,
               c.CompanyName AS company_name,c.Email AS email,c.Mobile AS mobile
        FROM dbo.SupportContracts sc
        INNER JOIN dbo.Clients c ON c.Id=sc.ClientId
        WHERE sc.EndDate IS NOT NULL AND sc.EndDate<=?
        ORDER BY sc.EndDate ASC
    """, (d_support,))
    return render_template(
        "dashboard.html",
        total_clients=total_clients,total_subs=total_subs,active=active,
        expiring=expiring,expired=expired,open_tickets=open_tickets,sla_breached=sla_breached,
        chart_total=chart_total,active_pct=active_pct,expiring_pct=expiring_pct,
        expired_pct=expired_pct,chart_stop1=chart_stop1,chart_stop2=chart_stop2,
        support_due=support_due,
        reminder_days=reminder_days,support_reminder_days=support_days,
        leads_open=leads_open, odoo_clients_count=odoo_clients_count,
        dash=perms, revenue=revenue,
    )


# ===========================================================================
# Dashboard — أقسام الـ Carousel (الاشتراكات القريبة/المنتهية، أحدث العملاء، أحدث
# الفرص، التنبيهات). تُجلب كلها في طلب واحد (/dashboard/sections) بعد فتح الصفحة،
# مع فلترة الصلاحيات على السيرفر (لا يُستعلم عن أي قسم لا يملك المستخدم صلاحيته).
# ===========================================================================
DASHBOARD_CAROUSEL_LIMIT = 15


DASHBOARD_STALE_LEAD_DAYS = 7


def _dashboard_permissions(user):
    odoo_enabled = get_bool_setting("odoo_enabled", True)
    clients = has_permission(user, "clients.view")
    odoo = odoo_enabled and has_permission(user, "odoo_clients.view")
    return {
        "clients": clients,
        "odoo": odoo,
        "any_clients": clients or odoo,
        "leads": has_permission(user, "leads.view"),
        "quotes": has_permission(user, "quotes.view"),
        "contact": has_permission(user, "clients.contact"),
        "support": support_module_enabled() and has_permission(user, "support.view"),
    }


def _dashboard_type_filter(perms, alias="c"):
    """يحصر العملاء في الأنواع المسموحة للمستخدم (رصد / أودو)."""
    types = []
    if perms["clients"]:
        types.append("N'RASD'")
    if perms["odoo"]:
        types.append("N'ODOO'")
    return f"{alias}.CustomerType IN ({','.join(types)})" if types else "1=0"


def _dashboard_sections_data(user):
    perms = _dashboard_permissions(user)
    today = date.today()
    reminder_days = get_int_setting("reminder_days", 15)
    limit = DASHBOARD_CAROUSEL_LIMIT
    data = {"perms": perms, "reminder_days": reminder_days}
    whatsapp_enabled = get_bool_setting("whatsapp_enabled", True)
    email_enabled = get_bool_setting("email_enabled", True)

    def _decorate_subscription(row):
        row["days_left"] = days_left(row["end_date"])
        row["display_state"], row["state_class"] = display_state(row["source_status"], row["end_date"])
        row["wa_link"] = row["mail_link"] = ""
        if perms["contact"]:
            msg = reminder_text(row["company_name"], row["product"], row["end_date"], row["days_left"])
            phone = normalize_phone(row.get("mobile"))
            if phone and whatsapp_enabled:
                row["wa_link"] = f"https://wa.me/{phone}?text={quote(msg)}"
            if row.get("email") and email_enabled:
                row["mail_link"] = f"mailto:{row['email']}?subject={quote('تذكير بتجديد الاشتراك')}&body={quote(msg)}"
        return row

    if perms["any_clients"]:
        type_filter = _dashboard_type_filter(perms)
        sub_cols = f"""
            SELECT TOP {limit} s.Id AS id, s.ClientId AS client_id, s.Product AS product, s.PlanName AS [plan],
                   s.SourceStatus AS source_status, s.EndDate AS end_date,
                   c.CompanyName AS company_name, c.Email AS email, c.Mobile AS mobile,
                   c.AccountOwner AS account_owner, c.CustomerType AS customer_type
            FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        """
        data["expiring"] = [_decorate_subscription(r) for r in fetchall(sub_cols + f"""
            WHERE {type_filter} AND ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف')
              AND s.EndDate BETWEEN ? AND ?
            ORDER BY s.EndDate ASC, s.Id ASC
        """, (today, today + timedelta(days=reminder_days)))]
        data["expired"] = [_decorate_subscription(r) for r in fetchall(sub_cols + f"""
            WHERE {type_filter} AND (ISNULL(s.SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (s.EndDate IS NOT NULL AND s.EndDate<?))
            ORDER BY CASE WHEN s.EndDate IS NULL THEN 1 ELSE 0 END, s.EndDate DESC, s.Id DESC
        """, (today,))]
        latest = fetchall(f"""
            SELECT TOP {limit} c.Id AS id, c.CompanyName AS company_name, c.CustomerType AS customer_type,
                   c.AccountOwner AS account_owner, c.CreatedAt AS created_at,
                   ls.Product AS product, ls.SourceStatus AS source_status, ls.EndDate AS end_date, ls.Id AS sub_id
            FROM dbo.Clients c
            OUTER APPLY (
                SELECT TOP 1 s.Id, s.Product, s.SourceStatus, s.EndDate FROM dbo.Subscriptions s
                WHERE s.ClientId=c.Id
                ORDER BY CASE WHEN s.EndDate IS NULL THEN 1 ELSE 0 END, s.EndDate DESC, s.Id DESC
            ) ls
            WHERE {type_filter}
            ORDER BY c.CreatedAt DESC, c.Id DESC
        """)
        for r in latest:
            if r["sub_id"]:
                r["display_state"], r["state_class"] = display_state(r["source_status"], r["end_date"])
            else:
                r["display_state"], r["state_class"] = "بدون اشتراك", "muted"
        data["latest_clients"] = latest

    if perms["leads"]:
        leads_rows = fetchall(f"""
            SELECT TOP {limit} l.Id AS id, l.CompanyName AS company_name, l.ContactName AS contact_name,
                   l.Interest AS interest, l.Source AS source, l.Status AS status, l.Owner AS owner,
                   COALESCE(l.UpdatedAt, l.CreatedAt) AS last_update
            FROM dbo.Leads l
            WHERE l.Status NOT IN (N'تحولت لعميل',N'مرفوضة')
            ORDER BY COALESCE(l.UpdatedAt, l.CreatedAt) DESC, l.Id DESC
        """)
        for r in leads_rows:
            last = safe_date(r["last_update"])
            r["idle_days"] = (today - last).days if last else None
            r["needs_follow_up"] = r["idle_days"] is not None and r["idle_days"] >= DASHBOARD_STALE_LEAD_DAYS
        data["latest_leads"] = leads_rows

    data["alerts"] = _dashboard_alerts(perms, today, data)
    return data


def _dashboard_alerts(perms, today, data):
    """تنبيهات مهمة مختصرة، كل تنبيه قابل للنقر وينقل للعنصر المرتبط به."""
    alerts = []
    for r in (data.get("expiring") or []):
        if r["days_left"] is not None and r["days_left"] <= 7:
            alerts.append({"tone": "warning", "icon": "clock", "kind": "اشتراك سينتهي قريبًا",
                           "title": r["company_name"],
                           "sub": f"{r['product']} — " + ("ينتهي اليوم" if r["days_left"] == 0 else f"متبقي {r['days_left']} يوم"),
                           "url": url_for("client_details", client_id=r["client_id"]), "sort": 1 + (r["days_left"] or 0) / 100})
    recent_expired = [r for r in (data.get("expired") or []) if r["days_left"] is not None and -30 <= r["days_left"] < 0]
    for r in recent_expired[:4]:
        alerts.append({"tone": "danger", "icon": "alert", "kind": "اشتراك انتهى",
                       "title": r["company_name"], "sub": f"{r['product']} — منذ {-r['days_left']} يوم",
                       "url": url_for("client_details", client_id=r["client_id"]), "sort": 0})
    if perms["any_clients"]:
        tasks = fetchall(f"""
            SELECT TOP 5 t.Id AS id, t.ClientId AS client_id, t.Title AS title, t.DueDate AS due_date,
                   c.CompanyName AS company_name
            FROM dbo.ClientTasks t INNER JOIN dbo.Clients c ON c.Id=t.ClientId
            WHERE t.Status=N'مفتوحة' AND t.DueDate IS NOT NULL AND t.DueDate<=? AND {_dashboard_type_filter(perms)}
            ORDER BY t.DueDate ASC
        """, (today,))
        for t in tasks:
            late = (today - safe_date(t["due_date"])).days if safe_date(t["due_date"]) else 0
            alerts.append({"tone": "warning" if late == 0 else "danger", "icon": "task", "kind": "عميل يحتاج متابعة",
                           "title": t["company_name"], "sub": t["title"] + (" — مستحقة اليوم" if late == 0 else f" — متأخرة {late} يوم"),
                           "url": url_for("client_details", client_id=t["client_id"], tab="activities"), "sort": 0.5})
    for l in [x for x in (data.get("latest_leads") or []) if x["needs_follow_up"]][:4]:
        alerts.append({"tone": "info", "icon": "lead", "kind": "فرصة بدون تحديث",
                       "title": l["company_name"], "sub": f"آخر تحديث منذ {l['idle_days']} يوم — {l['status']}",
                       "url": url_for("lead_edit", lead_id=l["id"]), "sort": 2})
    if perms["quotes"]:
        try:
            responses = fetchall("""
                SELECT TOP 6 Id AS id, CompanyName AS company_name, Status AS status, ResponseName AS response_name,
                       ResponseReason AS response_reason, ResponseAt AS response_at
                FROM dbo.Quotations
                WHERE IsDeleted=0 AND ResponseAt IS NOT NULL AND ResponseSeen=0
                ORDER BY ResponseAt DESC
            """)
        except Exception:
            responses = []
        for rr in responses:
            accepted = rr["status"] == "مقبول"
            alerts.append({"tone": "info" if accepted else "danger", "icon": "quote",
                           "kind": "العميل وافق على العرض ✔" if accepted else "العميل رفض العرض",
                           "title": rr["company_name"],
                           "sub": " — ".join(x for x in [
                               f"بواسطة {rr['response_name']}" if rr.get("response_name") else "",
                               "" if accepted else (rr.get("response_reason") or ""),
                           ] if x) or "اضغط لعرض التفاصيل",
                           "url": url_for("quote_edit", quote_id=rr["id"]), "sort": -1})
        try:
            quotes_rows = fetchall("""
                SELECT TOP 5 Id AS id, QuoteNumber AS number, CompanyName AS company_name, Status AS status, ValidUntil AS valid_until
                FROM dbo.Quotations
                WHERE IsDeleted=0 AND NOT (ResponseAt IS NOT NULL AND ResponseSeen=0)
                  AND (Status=N'مقبول' OR (Status=N'مرسل' AND ValidUntil BETWEEN ? AND ?))
                ORDER BY CASE WHEN Status=N'مقبول' THEN 0 ELSE 1 END, ValidUntil ASC
            """, (today, today + timedelta(days=3)))
        except Exception:
            quotes_rows = []
        for q_row in quotes_rows:
            accepted = q_row["status"] == "مقبول"
            alerts.append({"tone": "info" if accepted else "warning", "icon": "quote",
                           "kind": "عرض مقبول بانتظار الاشتراك" if accepted else "عرض سعر تنتهي صلاحيته",
                           "title": q_row["company_name"],
                           "sub": "حوّله لاشتراك بعد السداد" if accepted else f"صالح حتى {safe_date(q_row['valid_until'])}",
                           "url": url_for("quote_edit", quote_id=q_row["id"]), "sort": 1.5})
    if perms["support"]:
        due = fetchall("""
            SELECT TOP 4 sc.ClientId AS client_id, sc.EndDate AS end_date, c.CompanyName AS company_name
            FROM dbo.SupportContracts sc INNER JOIN dbo.Clients c ON c.Id=sc.ClientId
            WHERE sc.EndDate IS NOT NULL AND sc.EndDate BETWEEN ? AND ?
            ORDER BY sc.EndDate ASC
        """, (today, today + timedelta(days=get_int_setting("support_reminder_days", 15))))
        for d in due:
            alerts.append({"tone": "warning", "icon": "support", "kind": "عقد دعم سينتهي",
                           "title": d["company_name"], "sub": f"نهاية الدعم {safe_date(d['end_date'])}",
                           "url": url_for("client_details", client_id=d["client_id"]), "sort": 2.5})
    alerts.sort(key=lambda a: a["sort"])
    return alerts[:DASHBOARD_CAROUSEL_LIMIT]


@app.get("/dashboard/sections")
@login_required
def dashboard_sections():
    """طلب واحد يرجّع HTML لكل أقسام الـ Carousel في الـ Dashboard."""
    try:
        data = _dashboard_sections_data(current_user())
        html = {}
        for key in ("expiring", "expired", "latest_clients", "latest_leads", "alerts"):
            if key in data:
                html[key] = render_template("_dashboard_sections.html", section=key, d=data)
        return jsonify(ok=True, sections=html)
    except Exception as exc:
        print("Dashboard sections error:", exc)
        traceback.print_exc()
        return jsonify(ok=False, message="تعذر تحميل أقسام لوحة المعلومات."), 500
