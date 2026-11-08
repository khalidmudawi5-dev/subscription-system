"""الدعم الفني: العقود والتذاكر."""
from urllib.parse import quote

from flask import Response, abort, flash, redirect, render_template, request, url_for

from db import execute, fetchall
from ds.security import login_required, require_permission
from ds.settings_store import get_account_owner_options, support_module_enabled
from ds.utils import days_left
from ds.web import app


def _support_context():
    contracts = fetchall("""
        SELECT TOP 200 sc.Id AS id,sc.ClientId AS client_id,sc.StartDate AS start_date,
               sc.EndDate AS end_date,sc.Status AS status,sc.Owner AS owner,sc.Notes AS notes,
               c.CompanyName AS company_name
        FROM dbo.SupportContracts sc
        INNER JOIN dbo.Clients c ON c.Id=sc.ClientId
        ORDER BY CASE WHEN sc.EndDate IS NULL THEN 1 ELSE 0 END,sc.EndDate ASC
    """)
    for row in contracts:
        row["days_left"] = days_left(row["end_date"])
    tickets = fetchall("""
        SELECT TOP 200 t.Id AS id,t.ClientId AS client_id,t.Subject AS subject,t.Priority AS priority,
               t.Status AS status,t.Owner AS owner,t.Notes AS notes,
               CONVERT(varchar(16), t.OpenedAt, 120) AS opened_at,CONVERT(varchar(16), t.ClosedAt, 120) AS closed_at,
               c.CompanyName AS company_name
        FROM dbo.SupportTickets t
        INNER JOIN dbo.Clients c ON c.Id=t.ClientId
        ORDER BY CASE WHEN t.Status=N'مفتوح' THEN 0 ELSE 1 END,t.OpenedAt DESC
    """)
    clients = fetchall("SELECT TOP 5000 Id AS id,CompanyName AS company_name FROM dbo.Clients ORDER BY CompanyName")
    return dict(contracts=contracts, tickets=tickets, clients=clients, owner_options=get_account_owner_options("ALL"))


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
    execute("""
        INSERT INTO dbo.SupportTickets(ClientId,Subject,Priority,Status,Owner,Notes)
        VALUES(?,?,?,N'مفتوح',?,?)
    """, (f.get("client_id"), f.get("subject"), f.get("priority") or "متوسط", f.get("owner") or None, f.get("notes") or None))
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
    execute("UPDATE dbo.SupportTickets SET Status=N'مغلق',ClosedAt=SYSDATETIME() WHERE Id=?", (ticket_id,))
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _support_fragment_response("تم إغلاق الطلب.", "success")
    flash("تم إغلاق الطلب.", "success")
    return redirect(url_for("support"))
