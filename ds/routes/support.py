"""الدعم الفني: العقود والتذاكر."""
from urllib.parse import quote

from flask import Response, abort, flash, redirect, render_template, request, url_for

import support_reminder_service as srs
from db import execute, fetchall
from ds import sla
from ds.security import audit, login_required, require_permission
from ds.settings_store import get_account_owner_options, get_setting, support_module_enabled
from ds.utils import days_left
from ds.web import app


def _support_context():
    contracts = fetchall("""
        SELECT TOP 200 sc.Id AS id,sc.ClientId AS client_id,sc.StartDate AS start_date,
               sc.EndDate AS end_date,sc.Status AS status,sc.Owner AS owner,sc.Notes AS notes,
               sc.LastReminderAt AS last_reminder_at,sc.LastReminderChannel AS last_reminder_channel,
               c.CompanyName AS company_name
        FROM dbo.SupportContracts sc
        INNER JOIN dbo.Clients c ON c.Id=sc.ClientId
        ORDER BY CASE WHEN sc.EndDate IS NULL THEN 1 ELSE 0 END,sc.EndDate ASC
    """)
    for row in contracts:
        row["days_left"] = days_left(row["end_date"])
    tickets = fetchall(f"""
        SELECT TOP 200 {_TICKET_COLUMNS}
        FROM dbo.SupportTickets t
        INNER JOIN dbo.Clients c ON c.Id=t.ClientId
        ORDER BY CASE WHEN t.Status=N'مفتوح' THEN 0 ELSE 1 END,t.OpenedAt DESC
    """)
    tgt = sla.targets(get_setting)
    for t in tickets:
        sla.annotate(t, tgt)
    # المفتوحة المتجاوزة أولًا ثم القريبة من التجاوز، ثم بقية المفتوحة، ثم المغلقة
    rank = {"breached": 0, "at_risk": 1}
    tickets.sort(key=lambda t: (0 if t["status"] == "مفتوح" else 1, rank.get(t["sla_state"], 2) if t["status"] == "مفتوح" else 0))
    clients = fetchall("SELECT TOP 5000 Id AS id,CompanyName AS company_name FROM dbo.Clients ORDER BY CompanyName")
    return dict(contracts=contracts, tickets=tickets, clients=clients, owner_options=get_account_owner_options("ALL"),
                reminder_channels=srs.channels_for({k: get_setting(k, "") for k in ("support_reminder_email",
                                                                                   "support_reminder_whatsapp")}) or ["email"],
                sla_summary=_sla_summary(tickets), sla_report=_sla_report(tgt), sla_days=_sla_days(), sla_targets=tgt)


_TICKET_COLUMNS = """t.Id AS id,t.ClientId AS client_id,t.Subject AS subject,t.Priority AS priority,
               t.Status AS status,t.Owner AS owner,t.Notes AS notes,
               CONVERT(varchar(16), t.OpenedAt, 120) AS opened_at,CONVERT(varchar(16), t.ClosedAt, 120) AS closed_at,
               t.OpenedAt AS opened_dt,t.ClosedAt AS closed_dt,t.FirstResponseAt AS first_response_at,
               t.ResponseDueAt AS response_due_at,t.ResolveDueAt AS resolve_due_at,
               (SELECT TOP 1 cs.Score FROM dbo.CustomerSurveys cs WHERE cs.TicketId=t.Id AND cs.Kind=N'csat'
                ORDER BY cs.Id DESC) AS csat_score,
               (SELECT COUNT(*) FROM dbo.CustomerSurveys cs WHERE cs.TicketId=t.Id AND cs.Kind=N'csat') AS csat_sent,
               c.CompanyName AS company_name"""

SLA_PERIODS = (7, 30, 90)


def _sla_days():
    try:
        days = int(request.args.get("sla_days", "30"))
    except (TypeError, ValueError):
        days = 30
    return days if days in SLA_PERIODS else 30


def _sla_summary(tickets):
    open_tickets = [t for t in tickets if t["status"] == "مفتوح"]
    return {
        "open": len(open_tickets),
        "breached": sum(1 for t in open_tickets if t["sla_state"] == "breached"),
        "at_risk": sum(1 for t in open_tickets if t["sla_state"] == "at_risk"),
        "awaiting_response": sum(1 for t in open_tickets if not t.get("first_response_at")),
    }


def _sla_report(tgt):
    """أداء SLA للتذاكر المفتوحة خلال الفترة المختارة (7 / 30 / 90 يوم)."""
    rows = fetchall(f"""
        SELECT TOP 5000 {_TICKET_COLUMNS}
        FROM dbo.SupportTickets t
        INNER JOIN dbo.Clients c ON c.Id=t.ClientId
        WHERE t.OpenedAt >= DATEADD(DAY, -?, SYSDATETIME())
    """, (_sla_days(),))
    for t in rows:
        sla.annotate(t, tgt)
    return sla.report(rows)


def _support_fragment_response(toast_message=None, toast_category="success"):
    html = render_template("_support_panels.html", **_support_context())
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


@app.get("/support")
@login_required
@require_permission("support.view")
def support():
    if not support_module_enabled():
        flash("وحدة الدعم الفني غير مفعّلة حاليًا. يمكن تفعيلها من الإعدادات.", "info")
        return redirect(url_for("dashboard"))
    return render_template("support.html", **_support_context())


@app.post("/support/contracts/add")
@login_required
@require_permission("support.create")
def support_contract_add():
    if not support_module_enabled():
        abort(404)
    f = request.form
    execute("""
        INSERT INTO dbo.SupportContracts(ClientId,StartDate,EndDate,Status,Owner,Notes)
        VALUES(?,?,?,?,?,?)
    """, (
        f.get("client_id"), f.get("start_date") or None, f.get("end_date") or None,
        f.get("status") or "نشط", f.get("owner") or None, f.get("notes") or None,
    ))
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _support_fragment_response("تمت إضافة فترة الدعم.", "success")
    flash("تمت إضافة فترة الدعم.", "success")
    return redirect(url_for("support"))


@app.post("/support/tickets/add")
@login_required
@require_permission("support.create")
def ticket_add():
    if not support_module_enabled():
        abort(404)
    f = request.form
    priority = f.get("priority") if f.get("priority") in sla.PRIORITIES else "متوسط"
    response_h, resolve_h = sla.target_for(priority, sla.targets(get_setting))
    execute("""
        INSERT INTO dbo.SupportTickets(ClientId,Subject,Priority,Status,Owner,Notes,ResponseDueAt,ResolveDueAt)
        VALUES(?,?,?,N'مفتوح',?,?,DATEADD(MINUTE, ?, SYSDATETIME()),DATEADD(MINUTE, ?, SYSDATETIME()))
    """, (f.get("client_id"), f.get("subject"), priority, f.get("owner") or None, f.get("notes") or None,
          response_h * 60, resolve_h * 60))
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _support_fragment_response("تم فتح طلب الدعم.", "success")
    flash("تم فتح طلب الدعم.", "success")
    return redirect(url_for("support"))


@app.post("/support/tickets/<int:ticket_id>/close")
@login_required
@require_permission("support.change_status")
def ticket_close(ticket_id):
    if not support_module_enabled():
        abort(404)
    execute("""
        UPDATE dbo.SupportTickets
        SET Status=N'مغلق',ClosedAt=SYSDATETIME(),FirstResponseAt=COALESCE(FirstResponseAt,SYSDATETIME())
        WHERE Id=?
    """, (ticket_id,))
    message, category = "تم إغلاق الطلب.", "success"
    if get_setting("csat_auto_send", "0") == "1":
        from ds.routes.surveys import send_ticket_csat
        try:
            ok, info = send_ticket_csat(ticket_id)
        except Exception as exc:
            ok, info = False, f"تعذر إرسال الاستبيان: {type(exc).__name__}: {exc}"
        message += " " + (info if ok else f"({info})")
        category = "success" if ok else "info"
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _support_fragment_response(message, category)
    flash(message, category)
    return redirect(url_for("support"))


@app.post("/support/tickets/<int:ticket_id>/respond")
@login_required
@require_permission("support.change_status")
def ticket_respond(ticket_id):
    """تسجيل أول رد على العميل (يوقف عدّاد SLA الخاص بالرد). لا يغيّر وقت رد سابق."""
    if not support_module_enabled():
        abort(404)
    execute("""
        UPDATE dbo.SupportTickets SET FirstResponseAt=SYSDATETIME()
        WHERE Id=? AND FirstResponseAt IS NULL AND Status=N'مفتوح'
    """, (ticket_id,))
    audit("تسجيل أول رد على طلب دعم", "support_ticket", ticket_id)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _support_fragment_response("تم تسجيل الرد الأول.", "success")
    flash("تم تسجيل الرد الأول.", "success")
    return redirect(url_for("support"))


@app.post("/support/contracts/<int:contract_id>/remind")
@login_required
@require_permission("support.change_status")
def support_contract_remind(contract_id):
    """إرسال تذكير انتهاء الدعم للعميل الآن (بريد أو واتساب)."""
    if not support_module_enabled():
        abort(404)
    channel = (request.form.get("channel") or "email").strip()
    try:
        ok, msg = srs.send_manual(contract_id, channel)
    except Exception as exc:
        ok, msg = False, f"تعذر الإرسال: {type(exc).__name__}: {exc}"
    audit("تذكير انتهاء الدعم الفني", "support_contract", contract_id, msg)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _support_fragment_response(msg, "success" if ok else "error")
    flash(msg, "success" if ok else "error")
    return redirect(url_for("support"))
