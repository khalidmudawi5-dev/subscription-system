"""بوابة العملاء (/portal): العميل يرى اشتراكاته وفواتيره وعروضه وطلبات الدعم، ويفتح طلب دعم جديد.

مقفلة افتراضيًا (portal_enabled = 0). الدخول برابط لمرة واحدة يُرسل لبريد العميل المسجّل.
"""
import io
from functools import wraps

from flask import Response, abort, flash, redirect, render_template, request, send_file, session, url_for

import quote_service as qsvc
from db import execute
from ds import portal, sla
from ds.common import _report_browser_executable
from ds.routes.auth import _forgot_allow, _trusted_base_url
from ds.routes.invoices import _invoice_row, _render_invoice, invoice_view
from ds.routes.quotes import _quote_company
from ds.security import security_log
from ds.settings_store import get_setting, support_module_enabled
from ds.utils import days_left, display_state
from ds.web import app

LOGIN_SENT_MESSAGE = ("إذا كان البريد مسجلًا لدينا، سيصلك خلال دقائق رابط دخول صالح لمدة "
                      f"{portal.TOKEN_MINUTES} دقيقة. تحقق من صندوق الوارد والبريد غير المرغوب.")


def portal_enabled():
    return get_setting("portal_enabled", "0") == "1"


def portal_login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not portal_enabled():
            abort(404)
        if not portal.session_valid(session):
            portal.end_session(session)
            return redirect(url_for("portal_login"))
        return fn(*args, **kwargs)
    return wrapped


def _send_login_email(email, company, link):
    import notification_service as ns
    s = ns.SmtpSession(ns._settings())
    try:
        body = (f"السلام عليكم،\nلدخول بوابة عملاء {company}، اضغط الرابط التالي (صالح لمدة {portal.TOKEN_MINUTES} دقيقة"
                f" ولمرة واحدة):\n{link}\n\nإذا لم تطلب هذا الرابط فتجاهل الرسالة.\nإدارة الحلول الرقمية ونجاح العملاء")
        return s.send(email, "رابط الدخول إلى بوابة العملاء", body)
    finally:
        s.close()


@app.route("/portal/login", methods=["GET", "POST"])
def portal_login():
    if not portal_enabled():
        abort(404)
    if request.method == "POST":
        if (request.form.get("website") or "").strip():
            abort(400)
        email = portal.normalize_email(request.form.get("email"))
        ip = request.remote_addr or "-"
        if not email:
            flash("اكتب بريدًا إلكترونيًا صحيحًا.", "error")
            return redirect(url_for("portal_login"))
        # حد للطلبات: 10 لكل جهاز و 3 لكل بريد خلال 15 دقيقة. الرد واحد دائمًا حتى لا يُعرف أي بريد مسجّل.
        if _forgot_allow("portal-ip", ip, 10) and _forgot_allow("portal-email", email, 3):
            for client in portal.clients_for_email(email):
                token = portal.create_login_token(client["id"], email, ip)
                link = _trusted_base_url() + url_for("portal_auth", token=token)
                try:
                    ok, info = _send_login_email(email, client["company_name"], link)
                    if not ok:
                        security_log("PORTAL_LINK_SEND_FAILED", email, info)
                except Exception as exc:
                    security_log("PORTAL_LINK_SEND_FAILED", email, f"{type(exc).__name__}")
        else:
            security_log("PORTAL_LOGIN_RATE_LIMITED", email)
        return redirect(url_for("portal_login", sent=1))
    return render_template("portal_login.html", co=_quote_company(), sent=request.args.get("sent"),
                           sent_message=LOGIN_SENT_MESSAGE)


@app.get("/portal/auth/<token>")
def portal_auth(token):
    if not portal_enabled():
        abort(404)
    row = portal.consume_login_token(token)
    if not row:
        flash("رابط الدخول غير صالح أو انتهت صلاحيته. اطلب رابطًا جديدًا.", "error")
        return redirect(url_for("portal_login"))
    portal.start_session(session, row)
    security_log("PORTAL_LOGIN", row["email"], f"client_id={row['client_id']}")
    return redirect(url_for("portal_home"))


@app.post("/portal/logout")
def portal_logout():
    portal.end_session(session)
    return redirect(url_for("portal_login"))


@app.get("/portal")
@portal_login_required
def portal_home():
    data = portal.overview(session["portal_client_id"])
    if not data:
        portal.end_session(session)
        return redirect(url_for("portal_login"))
    for s in data["subscriptions"]:
        s["state_label"], s["state_class"] = display_state(s.get("source_status"), s.get("end_date"))
        s["days_left"] = days_left(s.get("end_date"))
    for c in data["contracts"]:
        c["days_left"] = days_left(c.get("end_date"))
    return render_template("portal_home.html", co=_quote_company(), support_enabled=support_module_enabled(),
                           priorities=sla.PRIORITIES, **data)


@app.post("/portal/tickets")
@portal_login_required
def portal_ticket_add():
    if not support_module_enabled():
        abort(404)
    subject = (request.form.get("subject") or "").strip()[:300]
    details = (request.form.get("details") or "").strip()[:4000]
    priority = request.form.get("priority") if request.form.get("priority") in sla.PRIORITIES else "متوسط"
    if not subject:
        flash("اكتب عنوانًا مختصرًا للطلب.", "error")
        return redirect(url_for("portal_home") + "#support")
    response_h, resolve_h = sla.target_for(priority, sla.targets(get_setting))
    notes = f"عبر بوابة العملاء ({session.get('portal_email')})" + (f"\n{details}" if details else "")
    execute("""
        INSERT INTO dbo.SupportTickets(ClientId,Subject,Priority,Status,Owner,Notes,Channel,ResponseDueAt,ResolveDueAt)
        VALUES(?,?,?,N'مفتوح',NULL,?,N'بوابة العملاء',DATEADD(MINUTE, ?, SYSDATETIME()),DATEADD(MINUTE, ?, SYSDATETIME()))
    """, (session["portal_client_id"], subject, priority, notes, response_h * 60, resolve_h * 60))
    _notify_team(subject, priority, details)
    flash("تم استلام طلبك، وسيتواصل معك فريق الدعم قريبًا.", "success")
    return redirect(url_for("portal_home") + "#support")


def _notify_team(subject, priority, details):
    """رسالة لبريد الدعم بالطلب الجديد (اختيارية: إن لم يكن بريد الدعم معبّأ لا يحدث شيء)."""
    team = (get_setting("support_email", "") or "").strip()
    if "@" not in team:
        return
    try:
        import notification_service as ns
        s = ns.SmtpSession(ns._settings())
        try:
            s.send(team, f"طلب دعم جديد من البوابة: {subject}",
                   f"العميل: {session.get('portal_company')}\nالبريد: {session.get('portal_email')}\n"
                   f"الأولوية: {priority}\nالموضوع: {subject}\n\n{details or ''}")
        finally:
            s.close()
    except Exception:
        pass


@app.get("/portal/invoices/<int:invoice_id>")
@portal_login_required
def portal_invoice(invoice_id):
    if not portal.invoice_belongs(invoice_id, session["portal_client_id"]):
        abort(404)
    return _render_invoice(invoice_view(_invoice_row(invoice_id)), for_pdf=False, portal=True)


@app.get("/portal/invoices/<int:invoice_id>/pdf")
@portal_login_required
def portal_invoice_pdf(invoice_id):
    if not portal.invoice_belongs(invoice_id, session["portal_client_id"]):
        abort(404)
    inv = invoice_view(_invoice_row(invoice_id))
    try:
        pdf = qsvc.html_to_pdf(_render_invoice(inv, for_pdf=True, portal=True), _report_browser_executable())
    except Exception:
        return Response("تعذر تجهيز الملف حاليًا، حاول بعد قليل.", status=503, mimetype="text/plain; charset=utf-8")
    return send_file(io.BytesIO(pdf), mimetype="application/pdf", as_attachment=request.args.get("download") == "1",
                     download_name=f"{inv['number']}.pdf")
