"""استبيانات رضا العملاء: الصفحة العامة للعميل، الإرسال (CSAT بعد الدعم / NPS للعميل)، والتقرير."""
from flask import abort, flash, redirect, render_template, request, url_for

from db import fetchone
from ds import surveys
from ds.routes.auth import _trusted_base_url
from ds.routes.quotes import _quote_company
from ds.security import audit, current_user, login_required, require_permission
from ds.web import app

REPORT_PERIODS = (30, 90, 365)


def _link_for(token):
    # الرابط المعتمد (وليس ترويسة Host من الطلب) لأن الرابط يُرسل بالبريد للعميل
    return _trusted_base_url() + url_for("survey_public", token=token)


def send_ticket_csat(ticket_id):
    """يرسل استبيان CSAT لطلب دعم (مستخدم أيضًا عند الإغلاق التلقائي). يرجع (ok, رسالة)."""
    row = fetchone("""
        SELECT t.Id AS id,t.ClientId AS client_id,t.Subject AS subject,c.CompanyName AS company_name,c.Email AS email
        FROM dbo.SupportTickets t INNER JOIN dbo.Clients c ON c.Id=t.ClientId WHERE t.Id=?
    """, (ticket_id,))
    if not row:
        return False, "طلب الدعم غير موجود."
    user = current_user() or {}
    return surveys.send_email("csat", row["client_id"], row["email"], _link_for, ticket_id=row["id"],
                              ticket_subject=row["subject"], company=row["company_name"], created_by=user.get("id"))


@app.route("/s/<token>", methods=["GET", "POST"])
def survey_public(token):
    row = surveys.by_token(token)
    if not row:
        abort(404)
    st = surveys.state(row)
    if request.method == "POST":
        if (request.form.get("website") or "").strip():  # حقل مخفي ضد الرسائل الآلية
            abort(400)
        if st != "open":
            return redirect(url_for("survey_public", token=token))
        score = surveys.parse_score(row["kind"], request.form.get("score"))
        if score is None:
            flash("اختر تقييمًا أولًا.", "error")
            return redirect(url_for("survey_public", token=token))
        surveys.record(row, score, request.form.get("comment"))
        return redirect(url_for("survey_public", token=token, done=1))
    spec = surveys.KINDS[row["kind"]]
    return render_template("survey_public.html", s=row, state=st, spec=spec, co=_quote_company(),
                           scale=list(range(spec["min"], spec["max"] + 1)), done=request.args.get("done"))


@app.post("/support/tickets/<int:ticket_id>/survey")
@login_required
@require_permission("support.change_status")
def ticket_send_survey(ticket_id):
    try:
        ok, msg = send_ticket_csat(ticket_id)
    except Exception as exc:
        ok, msg = False, f"تعذر إرسال الاستبيان: {type(exc).__name__}: {exc}"
    audit("إرسال استبيان رضا (CSAT)", "support_ticket", ticket_id, msg)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        from ds.routes.support import _support_fragment_response
        return _support_fragment_response(msg, "success" if ok else "error")
    flash(msg, "success" if ok else "error")
    return redirect(url_for("support"))


@app.post("/clients/<int:client_id>/nps")
@login_required
@require_permission("clients.contact")
def client_send_nps(client_id):
    client = fetchone("SELECT Id AS id,CompanyName AS company_name,Email AS email FROM dbo.Clients WHERE Id=?", (client_id,))
    if not client:
        abort(404)
    user = current_user() or {}
    try:
        ok, msg = surveys.send_email("nps", client_id, client["email"], _link_for, company=client["company_name"],
                                     created_by=user.get("id"))
    except Exception as exc:
        ok, msg = False, f"تعذر إرسال الاستبيان: {type(exc).__name__}: {exc}"
    audit("إرسال استبيان NPS", "client", client_id, msg)
    flash(msg, "success" if ok else "error")
    return redirect(url_for("client_details", client_id=client_id))


@app.get("/surveys")
@login_required
@require_permission("reports.view")
def surveys_report():
    try:
        days = int(request.args.get("days", "90"))
    except ValueError:
        days = 90
    days = days if days in REPORT_PERIODS else 90
    data = surveys.report(days)
    return render_template("surveys.html", days=days, periods=REPORT_PERIODS, **data)
