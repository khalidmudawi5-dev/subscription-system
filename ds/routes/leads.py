"""الفرص (Leads)."""
from urllib.parse import quote

from flask import Response, abort, flash, redirect, render_template, request, url_for

from db import connect, execute, fetchall, fetchone
from ds.common import _add_lead_note, get_cities
from ds.security import audit, current_user, login_required, require_permission
from ds.settings_store import choose_random_owner, get_account_owner_options
from ds.web import app


LEAD_STATUSES = ["جديدة", "تم التواصل", "مؤهلة", "تحولت لعميل", "مرفوضة"]


LEAD_SOURCES = ["يدوي", "Meta Ads", "Google Ads", "Odoo CRM", "أخرى"]


LEAD_PERIODS = ["شهري", "سنوي", "باقة مخصصة"]


@app.get("/leads")
@login_required
@require_permission("leads.view")
def leads():
    q = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip()
    owner = (request.args.get("owner") or "").strip()
    source = (request.args.get("source") or "").strip()

    where = ["1=1"]
    params = []
    if q:
        where.append("(l.CompanyName LIKE ? OR l.ContactName LIKE ? OR l.Email LIKE ? OR l.Mobile LIKE ?)")
        like = f"%{q}%"
        params += [like, like, like, like]
    if status:
        where.append("l.Status=?")
        params.append(status)
    if owner:
        where.append("l.Owner=?")
        params.append(owner)
    if source:
        where.append("l.Source=?")
        params.append(source)

    rows = fetchall(f"""
        SELECT l.Id AS id,l.CompanyName AS company_name,l.ContactName AS contact_name,
               l.Email AS email,l.Mobile AS mobile,l.Interest AS interest,l.Source AS source,
               l.Status AS status,l.Owner AS owner,l.Notes AS notes,l.ConvertedClientId AS converted_client_id,
               ci.Name AS city_name,
               CONVERT(varchar(16), l.CreatedAt, 120) AS created_at
        FROM dbo.Leads l
        LEFT JOIN dbo.Cities ci ON ci.Id=l.CityId
        WHERE {' AND '.join(where)}
        ORDER BY l.CreatedAt DESC
    """, tuple(params))

    counts_row = fetchone("""
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN Status=N'جديدة' THEN 1 ELSE 0 END) AS new_count,
            SUM(CASE WHEN Status=N'تم التواصل' THEN 1 ELSE 0 END) AS contacted_count,
            SUM(CASE WHEN Status=N'مؤهلة' THEN 1 ELSE 0 END) AS qualified_count,
            SUM(CASE WHEN Status=N'تحولت لعميل' THEN 1 ELSE 0 END) AS converted_count
        FROM dbo.Leads
    """) or {}

    return render_template(
        "leads.html", items=rows, q=q, status=status, owner=owner, source=source,
        lead_statuses=LEAD_STATUSES, lead_sources=LEAD_SOURCES,
        owner_options=get_account_owner_options("ALL"),
        counts=counts_row,
    )


@app.route("/leads/new", methods=["GET", "POST"])
@login_required
@require_permission("leads.create")
def lead_new():
    if request.method == "POST":
        f = request.form
        company_name = f.get("company_name", "").strip()
        if not company_name:
            flash("اسم المنشأة أو الفرصة مطلوب.", "error")
            return redirect(url_for("lead_new"))
        with connect() as con:
            cur = con.cursor()
            cur.execute("""
                INSERT INTO dbo.Leads(
                    CompanyName,ContactName,Email,Mobile,Interest,Source,Status,Owner,Notes,
                    CityId,SubscriptionPeriod,PreferredStartDate,PreferredEndDate
                )
                OUTPUT INSERTED.Id
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                company_name,
                f.get("contact_name", "").strip() or None,
                f.get("email", "").strip() or None,
                f.get("mobile", "").strip() or None,
                f.get("interest", "").strip() or None,
                f.get("source", "").strip() or "يدوي",
                f.get("status", "").strip() or "جديدة",
                f.get("owner", "").strip() or None,
                f.get("notes", "").strip() or None,
                int(f.get("city_id")) if f.get("city_id") else None,
                f.get("subscription_period", "").strip() or None,
                f.get("preferred_start_date") or None,
                f.get("preferred_end_date") or None,
            ))
            lead_id = cur.fetchone()[0]
            con.commit()
        audit("إضافة فرصة", "lead", int(lead_id), company_name)
        flash("تمت إضافة الفرصة بنجاح.", "success")
        return redirect(url_for("lead_edit", lead_id=lead_id))
    return render_template(
        "lead_form.html", lead=None, notes=[],
        lead_statuses=LEAD_STATUSES, lead_sources=LEAD_SOURCES, lead_periods=LEAD_PERIODS,
        owner_options=get_account_owner_options("ALL"), cities=get_cities(),
    )


def _get_lead_or_404(lead_id):
    lead = fetchone("""
        SELECT l.Id AS id,l.CompanyName AS company_name,l.ContactName AS contact_name,l.Email AS email,
               l.Mobile AS mobile,l.Interest AS interest,l.Source AS source,l.SourceReference AS source_reference,
               l.Status AS status,l.Owner AS owner,l.Notes AS notes,l.ConvertedClientId AS converted_client_id,
               l.CityId AS city_id,ci.Name AS city_name,l.SubscriptionPeriod AS subscription_period,
               l.PreferredStartDate AS preferred_start_date,l.PreferredEndDate AS preferred_end_date,
               CONVERT(varchar(16), l.CreatedAt, 120) AS created_at
        FROM dbo.Leads l
        LEFT JOIN dbo.Cities ci ON ci.Id=l.CityId
        WHERE l.Id=?
    """, (lead_id,))
    if not lead:
        abort(404)
    return lead


def _lead_notes(lead_id):
    return fetchall("""
        SELECT n.Id AS id, n.Body AS body, n.IsSystem AS is_system,
               CONVERT(varchar(16), n.CreatedAt, 120) AS created_at,
               u.Name AS user_name
        FROM dbo.LeadNotes n
        LEFT JOIN dbo.Users u ON u.Id=n.UserId
        WHERE n.LeadId=?
        ORDER BY n.Id DESC
    """, (lead_id,))


@app.route("/leads/<int:lead_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission("leads.edit")
def lead_edit(lead_id):
    lead = _get_lead_or_404(lead_id)
    if request.method == "POST":
        f = request.form
        company_name = f.get("company_name", "").strip()
        if not company_name:
            flash("اسم المنشأة أو الفرصة مطلوب.", "error")
            return redirect(url_for("lead_edit", lead_id=lead_id))
        new_status = f.get("status", "").strip() or "جديدة"
        execute("""
            UPDATE dbo.Leads
            SET CompanyName=?,ContactName=?,Email=?,Mobile=?,Interest=?,Source=?,Status=?,Owner=?,Notes=?,
                CityId=?,SubscriptionPeriod=?,PreferredStartDate=?,PreferredEndDate=?,UpdatedAt=SYSDATETIME()
            WHERE Id=?
        """, (
            company_name,
            f.get("contact_name", "").strip() or None,
            f.get("email", "").strip() or None,
            f.get("mobile", "").strip() or None,
            f.get("interest", "").strip() or None,
            f.get("source", "").strip() or "يدوي",
            new_status,
            f.get("owner", "").strip() or None,
            f.get("notes", "").strip() or None,
            int(f.get("city_id")) if f.get("city_id") else None,
            f.get("subscription_period", "").strip() or None,
            f.get("preferred_start_date") or None,
            f.get("preferred_end_date") or None,
            lead_id,
        ))
        if new_status != lead.get("status"):
            user = current_user()
            _add_lead_note(
                lead_id, f"تم تغيير الحالة من \"{lead.get('status')}\" إلى \"{new_status}\"",
                is_system=True, user_id=user["id"] if user else None,
            )
        audit("تعديل فرصة", "lead", lead_id, company_name)
        flash("تم حفظ التعديلات.", "success")
        return redirect(url_for("lead_edit", lead_id=lead_id))
    return render_template(
        "lead_form.html", lead=lead, notes=_lead_notes(lead_id),
        lead_statuses=LEAD_STATUSES, lead_sources=LEAD_SOURCES, lead_periods=LEAD_PERIODS,
        owner_options=get_account_owner_options("ALL"), cities=get_cities(),
    )


@app.post("/leads/<int:lead_id>/notes/add")
@login_required
@require_permission("leads.edit")
def lead_note_add(lead_id):
    _get_lead_or_404(lead_id)  # يتحقق من وجود الفرصة (404)
    body = (request.form.get("body") or "").strip()
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"

    if not body:
        if is_ajax:
            return _lead_chatter_response(lead_id, "اكتب نص الملاحظة.", "error")
        flash("اكتب نص الملاحظة.", "error")
        return redirect(url_for("lead_edit", lead_id=lead_id))

    user = current_user()
    _add_lead_note(lead_id, body, is_system=False, user_id=user["id"] if user else None)

    if is_ajax:
        return _lead_chatter_response(lead_id, "تمت إضافة الملاحظة.", "success")
    flash("تمت إضافة الملاحظة.", "success")
    return redirect(url_for("lead_edit", lead_id=lead_id))


def _lead_chatter_response(lead_id, toast_message, toast_category):
    lead = _get_lead_or_404(lead_id)
    html = render_template("_lead_chatter.html", lead=lead, notes=_lead_notes(lead_id))
    resp = Response(html, mimetype="text/html")
    resp.headers["X-Toast-Message"] = quote(toast_message)
    resp.headers["X-Toast-Category"] = toast_category
    return resp


@app.post("/leads/<int:lead_id>/convert")
@login_required
@require_permission("leads.edit")
def lead_convert(lead_id):
    lead = _get_lead_or_404(lead_id)
    if lead.get("converted_client_id"):
        flash("هذه الفرصة محوّلة لعميل بالفعل.", "error")
        return redirect(url_for("leads"))
    customer_type = (request.form.get("customer_type") or "RASD").strip().upper()
    if customer_type not in {"RASD", "ODOO"}:
        customer_type = "RASD"
    owner = (lead.get("owner") or "").strip() or choose_random_owner(customer_type)
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.Clients(CompanyName,Email,Mobile,SourceOverallStatus,EmployeeCount,AccountOwner,CustomerType,Notes,CityId)
            OUTPUT INSERTED.Id
            VALUES(?,?,?,N'نشط',0,?,?,?,?)
        """, (
            lead.get("company_name"), lead.get("email"), lead.get("mobile"),
            owner, customer_type, lead.get("notes"), lead.get("city_id"),
        ))
        client_id = cur.fetchone()[0]
        con.commit()
    execute("""
        UPDATE dbo.Leads SET Status=N'تحولت لعميل',ConvertedClientId=?,ConvertedAt=SYSDATETIME(),UpdatedAt=SYSDATETIME()
        WHERE Id=?
    """, (client_id, lead_id))
    user = current_user()
    _add_lead_note(
        lead_id, f"تم تحويل الفرصة إلى عميل ({'أودو' if customer_type == 'ODOO' else 'رصد'})",
        is_system=True, user_id=user["id"] if user else None,
    )
    audit("تحويل فرصة إلى عميل", "lead", lead_id, lead.get("company_name"))
    flash("تم تحويل الفرصة إلى عميل. استكمل باقي بيانات العميل الآن.", "success")
    return redirect(url_for("client_edit", client_id=client_id))
