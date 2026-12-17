"""العملاء والاشتراكات وعملاء أودو والمرفقات."""
import uuid
from datetime import date, timedelta
from urllib.parse import quote

from flask import Response, abort, flash, redirect, render_template, request, send_file, url_for
from openpyxl import load_workbook

from db import connect, execute, fetchall, fetchone
from notification_service import log_manual_open, send_manual_reminder
from ds.common import _log_communication, get_cities
from ds.config import ALLOWED_ATTACHMENT_EXTENSIONS, UPLOAD_ROOT
from ds.security import audit, current_user, login_required, require_permission
from ds.settings_store import (
    choose_random_owner, get_account_owner_options, get_bool_setting, get_int_setting, get_setting,
)
from ds.utils import days_left, display_state, normalize_phone, reminder_text
from ds import revenue as rev
from ds.web import app


def _attachment_path(client_id, stored_name):
    base = UPLOAD_ROOT / str(int(client_id))
    base.mkdir(parents=True, exist_ok=True)
    return base / stored_name


def _allowed_attachment(filename):
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_ATTACHMENT_EXTENSIONS


# نوع الملف يُحدَّد من الامتداد المسموح فقط — لا يُؤخذ أبدًا من المتصفح الذي رفع الملف،
# لأن ملفًا باسم .png ونوع text/html كان سيُفتح كصفحة HTML داخل النظام (Stored XSS).
ATTACHMENT_MIME_TYPES = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "xls": "application/vnd.ms-excel",
}


def _attachment_mime(ext):
    return ATTACHMENT_MIME_TYPES.get((ext or "").lower().lstrip("."), "application/octet-stream")


def _human_size(value):
    size = float(value or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


SUBSCRIPTION_SORT_COLUMNS = {
    "company_name": "c.CompanyName",
    "product": "s.Product",
    "start_date": "s.StartDate",
    "end_date": "s.EndDate",
    "days_left": "s.EndDate",  # نفس عمود EndDate — "المتبقي" مبني عليه حسابيًا
    "employee_count": "c.EmployeeCount",
}


def _render_subscription_list(customer_type="RASD"):
    q = request.args.get("q", "").strip()
    product = request.args.get("product", "").strip()
    state = request.args.get("state", "").strip()
    owner = request.args.get("owner", "").strip()
    sort = request.args.get("sort", "end_date").strip()
    if sort not in SUBSCRIPTION_SORT_COLUMNS:
        sort = "end_date"
    sort_dir = request.args.get("dir", "asc").strip().lower()
    if sort_dir not in ("asc", "desc"):
        sort_dir = "asc"
    try:
        page = max(int(request.args.get("page", "1") or 1), 1)
    except ValueError:
        page = 1
    default_per_page = min(max(get_int_setting("page_size", 20), 10), 100)
    try:
        requested_per_page = int(request.args.get("per_page", default_per_page) or default_per_page)
    except (TypeError, ValueError):
        requested_per_page = default_per_page
    per_page = requested_per_page if requested_per_page in {10, 20, 50, 100} else default_per_page
    reminder_days = get_int_setting("reminder_days", 15)
    where = ["c.CustomerType=?"]
    params = [customer_type]

    if q:
        where.append("(c.CompanyName LIKE ? OR c.Email LIKE ? OR c.Mobile LIKE ? OR c.CommercialRegistration LIKE ?)")
        pat = f"%{q}%"
        params += [pat, pat, pat, pat]
    if product:
        where.append("s.Product=?")
        params.append(product)
    if owner:
        where.append("c.AccountOwner=?")
        params.append(owner)
    if state == "expiring":
        where.append("ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND s.EndDate BETWEEN ? AND ?")
        params += [date.today(), date.today() + timedelta(days=reminder_days)]
    elif state == "active":
        where.append("ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (s.EndDate IS NULL OR s.EndDate>?)")
        params.append(date.today() + timedelta(days=reminder_days))
    elif state == "expired":
        where.append("(ISNULL(s.SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (s.EndDate IS NOT NULL AND s.EndDate<?))")
        params.append(date.today())

    sql_where = " AND ".join(where)
    # LEFT JOIN (وليس INNER JOIN): عميل جديد لسه ما أُضيف له اشتراك بعد — مثلًا
    # فرصة تحوّلت لعميل للتو من صفحة الفرص (lead_convert) — يُنشأ له سجل في
    # dbo.Clients فقط بدون أي سجل في dbo.Subscriptions، فكان INNER JOIN يخفيه
    # تمامًا من قائمة/بحث العملاء رغم وجوده فعليًا في قاعدة البيانات.
    total = fetchone(f"""
        SELECT COUNT(*) AS c
        FROM dbo.Clients c LEFT JOIN dbo.Subscriptions s ON s.ClientId=c.Id
        WHERE {sql_where}
    """, tuple(params))["c"]

    offset = (page - 1) * per_page
    sort_column = SUBSCRIPTION_SORT_COLUMNS[sort]
    sort_dir_sql = "ASC" if sort_dir == "asc" else "DESC"
    # NULL دائمًا في الآخر بغض النظر عن اتجاه الفرز، حتى لا تتصدر الصفوف الناقصة
    # البيانات (بدون تاريخ نهاية مثلاً) القائمة عند الفرز التنازلي.
    order_by = f"CASE WHEN {sort_column} IS NULL THEN 1 ELSE 0 END, {sort_column} {sort_dir_sql}, s.Id ASC"
    # client_id يُؤخذ من dbo.Clients (c.Id) وليس من الاشتراك (s.ClientId):
    # مع LEFT JOIN، العميل اللي ما له اشتراك (مثل فرصة تحوّلت لعميل) يرجع
    # s.ClientId = NULL، فينهار url_for('client_details') في القالب (BuildError).
    rows = fetchall(f"""
        SELECT s.Id AS id,c.Id AS client_id,s.Product AS product,s.PlanName AS [plan],
               s.SubscriptionType AS subscription_type,s.SourceStatus AS source_status,
               s.StartDate AS start_date,s.EndDate AS end_date,s.LastReminderAt AS last_reminder_at,
               s.LastReminderChannel AS last_reminder_channel,
               c.CompanyName AS company_name,c.Email AS email,c.Mobile AS mobile,
               c.CommercialRegistration AS commercial_registration,c.EmployeeCount AS employee_count,
               c.AccountOwner AS account_owner,c.CustomerType AS customer_type
        FROM dbo.Clients c
        LEFT JOIN dbo.Subscriptions s ON s.ClientId=c.Id
        WHERE {sql_where}
        ORDER BY {order_by}
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
    """, tuple(params + [offset, per_page]))

    whatsapp_enabled = get_bool_setting("whatsapp_enabled", True)
    email_enabled = get_bool_setting("email_enabled", True)
    for row in rows:
        row["days_left"] = days_left(row["end_date"])
        row["display_state"], row["state_class"] = display_state(row["source_status"], row["end_date"])
        row["show_reminder"] = row["days_left"] is not None and row["days_left"] <= reminder_days
        msg = reminder_text(row["company_name"], row["product"], row["end_date"], row["days_left"])
        phone = normalize_phone(row["mobile"])
        row["wa_link"] = f"https://wa.me/{phone}?text={quote(msg)}" if phone and whatsapp_enabled else ""
        row["mail_link"] = f"mailto:{row['email']}?subject={quote('تذكير بتجديد الاشتراك')}&body={quote(msg)}" if row["email"] and email_enabled else ""

    today_value = date.today()
    d_reminder = today_value + timedelta(days=reminder_days)

    # Summary cards follow the current search scope (text, product and account owner).
    # We intentionally do not apply the selected status filter here so the cards can
    # show the distribution of statuses for the filtered customer group.
    summary_where = ["c.CustomerType=?"]
    summary_params = [customer_type]
    if q:
        summary_where.append("(c.CompanyName LIKE ? OR c.Email LIKE ? OR c.Mobile LIKE ? OR c.CommercialRegistration LIKE ?)")
        pat = f"%{q}%"
        summary_params += [pat, pat, pat, pat]
    if product:
        summary_where.append("s.Product=?")
        summary_params.append(product)
    if owner:
        summary_where.append("c.AccountOwner=?")
        summary_params.append(owner)

    summary_sql_where = " AND ".join(summary_where)
    summary_from = "FROM dbo.Clients c LEFT JOIN dbo.Subscriptions s ON s.ClientId=c.Id"

    summary = {
        # Count unique clients so a client with two subscriptions is counted once.
        "clients": fetchone(
            f"SELECT COUNT(DISTINCT c.Id) AS c {summary_from} WHERE {summary_sql_where}",
            tuple(summary_params),
        )["c"],
        "active": fetchone(
            f"SELECT COUNT(DISTINCT c.Id) AS c {summary_from} WHERE {summary_sql_where} "
            "AND ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (s.EndDate IS NULL OR s.EndDate>?)",
            tuple(summary_params + [d_reminder]),
        )["c"],
        "expiring": fetchone(
            f"SELECT COUNT(DISTINCT c.Id) AS c {summary_from} WHERE {summary_sql_where} "
            "AND ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND s.EndDate BETWEEN ? AND ?",
            tuple(summary_params + [today_value, d_reminder]),
        )["c"],
        "expired": fetchone(
            f"SELECT COUNT(DISTINCT c.Id) AS c {summary_from} WHERE {summary_sql_where} "
            "AND (ISNULL(s.SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (s.EndDate IS NOT NULL AND s.EndDate<?))",
            tuple(summary_params + [today_value]),
        )["c"],
    }

    # Open support tickets are also scoped to the same filtered customer group.
    support_where = ["c.CustomerType=?", "t.Status=N'مفتوح'"]
    support_params = [customer_type]
    if q:
        support_where.append("(c.CompanyName LIKE ? OR c.Email LIKE ? OR c.Mobile LIKE ? OR c.CommercialRegistration LIKE ?)")
        pat = f"%{q}%"
        support_params += [pat, pat, pat, pat]
    if owner:
        support_where.append("c.AccountOwner=?")
        support_params.append(owner)
    if product:
        support_where.append("EXISTS (SELECT 1 FROM dbo.Subscriptions sx WHERE sx.ClientId=c.Id AND sx.Product=?)")
        support_params.append(product)
    summary["support_open"] = fetchone(
        f"""
        SELECT COUNT(*) AS c
        FROM dbo.SupportTickets t
        INNER JOIN dbo.Clients c ON c.Id=t.ClientId
        WHERE {' AND '.join(support_where)}
        """,
        tuple(support_params),
    )["c"]
    owner_options = [{"owner": name} for name in get_account_owner_options(customer_type)]
    product_options = fetchall("""
        SELECT DISTINCT s.Product AS product FROM dbo.Subscriptions s
        INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        WHERE c.CustomerType=? AND s.Product IS NOT NULL
        ORDER BY s.Product
    """, (customer_type,))

    pages = max((total + per_page - 1) // per_page, 1)
    is_odoo = customer_type == "ODOO"
    template_name = "subscriptions.html"
    # طلب AJAX (تصفح/فرز/فلترة من نفس الصفحة بدون تحديث كامل) يرجّع جزء الجدول
    # فقط بدل الصفحة كاملة بهيكلها (القائمة الجانبية...)، فيحسّ المستخدم إنه
    # تحديث سلس مكان الجدول بس، مش "الصفحة كلها بتتحدث".
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        template_name = "_subscriptions_panel.html"
    return render_template(
        template_name, items=rows, total=total, page=page, pages=pages, per_page=per_page,
        page_start=max(1, page-2), page_end=min(pages, page+2),
        q=q, product=product, state=state, owner=owner, summary=summary,
        owner_options=owner_options, product_options=product_options,
        sort=sort, sort_dir=sort_dir,
        customer_type=customer_type,is_odoo=is_odoo,reminder_days=reminder_days,
        page_title="عملاء أودو" if is_odoo else "إدارة العملاء والاشتراكات",
        page_subtitle="متابعة عملاء أودو والمشاريع والاشتراكات من شاشة واحدة." if is_odoo else "متابعة العملاء وحالات الاشتراك والتجديد من شاشة واحدة.",
    )


@app.get("/subscriptions")
@login_required
@require_permission("clients.view")
def subscriptions():
    return _render_subscription_list("RASD")


@app.get("/odoo-clients")
@login_required
@require_permission("odoo_clients.view")
def odoo_clients():
    if not get_bool_setting("odoo_enabled", True):
        abort(404)
    return _render_subscription_list("ODOO")


@app.route("/clients/new", methods=["GET", "POST"])
@login_required
@require_permission("clients.create")
def client_new():
    customer_type = (request.values.get("type") or "RASD").strip().upper()
    if customer_type not in {"RASD", "ODOO"}:
        customer_type = "RASD"
    if request.method == "POST":
        f = request.form
        customer_type = (f.get("customer_type") or customer_type).strip().upper()
        if customer_type not in {"RASD", "ODOO"}:
            customer_type = "RASD"
        default_owner_key = "default_owner_odoo" if customer_type == "ODOO" else "default_owner"
        owner = f.get("account_owner", "").strip() or get_setting(default_owner_key, "").strip() or choose_random_owner(customer_type)
        with connect() as con:
            cur = con.cursor()
            cur.execute("""
                INSERT INTO dbo.Clients(
                    CompanyName,CompanyNameEn,CommercialRegistration,VatNumber,Email,Mobile,
                    Subdomain,RegistrationDate,SourceOverallStatus,EmployeeCount,AccountOwner,CustomerType,Notes,
                    CityId,BusinessActivity
                ) OUTPUT INSERTED.Id
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                f.get("company_name", "").strip(), f.get("company_name_en", "").strip() or None,
                f.get("commercial_registration", "").strip() or None, f.get("vat_number", "").strip() or None,
                f.get("email", "").strip() or None, f.get("mobile", "").strip() or None,
                f.get("subdomain", "").strip() or None, f.get("registration_date") or None,
                "نشط", int(f.get("employee_count") or 0), owner, customer_type,
                f.get("notes", "").strip() or None,
                int(f.get("city_id")) if f.get("city_id") else None,
                f.get("business_activity", "").strip() or None,
            ))
            client_id = cur.fetchone()[0]
            if f.get("product"):
                cur.execute("""
                    INSERT INTO dbo.Subscriptions(ClientId,Product,PlanName,SubscriptionType,SourceStatus,StartDate,EndDate)
                    VALUES(?,?,?,?,?,?,?)
                """, (
                    client_id, f.get("product"), f.get("plan") or None,
                    f.get("subscription_type") or None, f.get("source_status") or "فعال",
                    f.get("start_date") or None, f.get("end_date") or None,
                ))
            con.commit()
        audit("إضافة عميل أودو" if customer_type == "ODOO" else "إضافة عميل", "client", client_id, f.get("company_name"))
        flash("تمت إضافة العميل بنجاح.", "success")
        return redirect(url_for("odoo_clients" if customer_type == "ODOO" else "subscriptions"))
    return render_template("client_form.html", client=None, subscriptions=[], customer_type=customer_type,
                           owner_options=get_account_owner_options(customer_type), cities=get_cities(),
                           billing_cycles=rev.BILLING_CYCLES)


@app.route("/clients/<int:client_id>/edit", methods=["GET", "POST"])
@login_required
@require_permission("clients.edit")
def client_edit(client_id):
    client = fetchone("""
        SELECT c.Id AS id,c.CompanyName AS company_name,c.CompanyNameEn AS company_name_en,
               c.CommercialRegistration AS commercial_registration,c.VatNumber AS vat_number,
               c.Email AS email,c.Mobile AS mobile,c.Subdomain AS subdomain,c.RegistrationDate AS registration_date,
               c.SourceOverallStatus AS source_overall_status,c.EmployeeCount AS employee_count,
               c.AccountOwner AS account_owner,c.CustomerType AS customer_type,c.Notes AS notes,
               c.CityId AS city_id,c.BusinessActivity AS business_activity
        FROM dbo.Clients c WHERE c.Id=?
    """, (client_id,))
    if not client:
        abort(404)

    if request.method == "POST":
        f = request.form
        execute("""
            UPDATE dbo.Clients SET CompanyName=?,CompanyNameEn=?,CommercialRegistration=?,VatNumber=?,
                Email=?,Mobile=?,Subdomain=?,RegistrationDate=?,EmployeeCount=?,AccountOwner=?,Notes=?,
                CityId=?,BusinessActivity=?
            WHERE Id=?
        """, (
            f.get("company_name", "").strip(), f.get("company_name_en", "").strip() or None,
            f.get("commercial_registration", "").strip() or None, f.get("vat_number", "").strip() or None,
            f.get("email", "").strip() or None, f.get("mobile", "").strip() or None,
            f.get("subdomain", "").strip() or None, f.get("registration_date") or None,
            int(f.get("employee_count") or 0), f.get("account_owner", "").strip() or None,
            f.get("notes", "").strip() or None,
            int(f.get("city_id")) if f.get("city_id") else None,
            f.get("business_activity", "").strip() or None,
            client_id,
        ))
        audit("تعديل عميل", "client", client_id, f.get("company_name"))
        flash("تم حفظ بيانات العميل.", "success")
        return redirect(url_for("client_edit", client_id=client_id))

    subs = fetchall("""
        SELECT Id AS id,ClientId AS client_id,Product AS product,PlanName AS [plan],
               SubscriptionType AS subscription_type,SourceStatus AS source_status,
               StartDate AS start_date,EndDate AS end_date,Price AS price,BillingCycle AS billing_cycle
        FROM dbo.Subscriptions WHERE ClientId=? ORDER BY Id
    """, (client_id,))

    attachments = []
    if client.get("customer_type") == "ODOO":
        attachments = fetchall("""
            SELECT a.Id AS id,a.ClientId AS client_id,a.OriginalFileName AS original_file_name,
                   a.StoredFileName AS stored_file_name,a.FileExtension AS file_extension,
                   a.MimeType AS mime_type,a.FileSizeBytes AS file_size_bytes,
                   CONVERT(varchar(16), a.UploadedAt, 120) AS uploaded_at,u.Name AS uploaded_by_name
            FROM dbo.ClientAttachments a
            LEFT JOIN dbo.Users u ON u.Id=a.UploadedByUserId
            WHERE a.ClientId=?
            ORDER BY a.UploadedAt DESC,a.Id DESC
        """, (client_id,))
        for item in attachments:
            item["file_size_label"] = _human_size(item.get("file_size_bytes"))

    return render_template(
        "client_form.html",
        client=client,
        subscriptions=subs,
        customer_type=client.get("customer_type") or "RASD",
        attachments=attachments,
        owner_options=get_account_owner_options(client.get("customer_type") or "RASD"),
        cities=get_cities(),
        billing_cycles=rev.BILLING_CYCLES,
    )


# ---------------------------------------------------------------------------
# Customer 360° — Phase 2. دوال مساعدة لجلب بيانات علاقات العميل (جهات اتصال،
# ملاحظات، مهام/متابعات، سجل تواصل، فرص مرتبطة) وتجميعها في Timeline موحّد.
# ---------------------------------------------------------------------------
def _client_contacts(client_id):
    return fetchall("""
        SELECT Id AS id, ClientId AS client_id, Name AS name, JobTitle AS job_title,
               Mobile AS mobile, Email AS email, IsPrimary AS is_primary,
               CONVERT(varchar(16), CreatedAt, 120) AS created_at
        FROM dbo.ClientContacts WHERE ClientId=? ORDER BY IsPrimary DESC, Id ASC
    """, (client_id,))


def _client_notes(client_id):
    return fetchall("""
        SELECT n.Id AS id, n.Body AS body,
               CONVERT(varchar(16), n.CreatedAt, 120) AS created_at,
               u.Name AS user_name
        FROM dbo.ClientNotes n
        LEFT JOIN dbo.Users u ON u.Id=n.UserId
        WHERE n.ClientId=?
        ORDER BY n.Id DESC
    """, (client_id,))


def _add_client_note(client_id, body, user_id=None):
    body = (body or "").strip()
    if not body:
        return
    execute("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)", (client_id, user_id, body))


def _client_tasks(client_id):
    return fetchall("""
        SELECT Id AS id, Title AS title, CONVERT(varchar(10), DueDate, 120) AS due_date,
               Status AS status, AssignedTo AS assigned_to, Notes AS notes,
               CONVERT(varchar(16), CreatedAt, 120) AS created_at,
               CONVERT(varchar(16), CompletedAt, 120) AS completed_at
        FROM dbo.ClientTasks WHERE ClientId=?
        ORDER BY CASE WHEN Status=N'مفتوحة' THEN 0 ELSE 1 END,
                 CASE WHEN DueDate IS NULL THEN 1 ELSE 0 END, DueDate ASC, Id DESC
    """, (client_id,))


def _client_communications(client_id):
    return fetchall("""
        SELECT l.Id AS id, l.Channel AS channel, l.Direction AS direction, l.Summary AS summary,
               CONVERT(varchar(16), l.CreatedAt, 120) AS created_at, u.Name AS user_name
        FROM dbo.CommunicationLog l
        LEFT JOIN dbo.Users u ON u.Id=l.UserId
        WHERE l.ClientId=?
        ORDER BY l.Id DESC
    """, (client_id,))


def _client_opportunities(client_id):
    return fetchall("""
        SELECT Id AS id, CompanyName AS company_name, Interest AS interest, Status AS status,
               Owner AS owner, Source AS source, ConvertedClientId AS converted_client_id,
               CONVERT(varchar(16), CreatedAt, 120) AS created_at
        FROM dbo.Leads
        WHERE ClientId=? OR ConvertedClientId=?
        ORDER BY Id DESC
    """, (client_id, client_id))


def _client_timeline(notes, tasks, communications, opportunities):
    """يدمج كل مصادر النشاط في قائمة واحدة مرتبة زمنيًا (الأحدث أولًا) لعرضها في
    تبويب النشاطات — دون إنشاء جدول جديد للـ Timeline، فقط دمج ما هو موجود."""
    events = []
    for n in notes:
        events.append({"type": "note", "icon": "📝", "at": n["created_at"],
                        "title": "ملاحظة جديدة", "body": n["body"], "user": n.get("user_name")})
    for t in tasks:
        at = t.get("completed_at") or t.get("created_at")
        done = t.get("status") != "مفتوحة"
        events.append({"type": "task", "icon": "✅" if done else "🗓️", "at": at,
                        "title": ("تمت المهمة: " if done else "مهمة/متابعة: ") + t["title"],
                        "body": t.get("notes") or "", "user": t.get("assigned_to")})
    for c in communications:
        channel_labels = {"call": "اتصال هاتفي", "whatsapp": "واتساب", "email": "إيميل", "sms": "رسالة نصية"}
        events.append({"type": "comm", "icon": "📞", "at": c["created_at"],
                        "title": "تواصل: " + channel_labels.get(c["channel"], c["channel"]),
                        "body": c.get("summary") or "", "user": c.get("user_name")})
    for o in opportunities:
        events.append({"type": "opportunity", "icon": "🎯", "at": o["created_at"],
                        "title": f"فرصة: {o['company_name']} — {o['status']}",
                        "body": o.get("interest") or "", "user": o.get("owner")})
    events.sort(key=lambda e: e["at"] or "", reverse=True)
    return events


def _client_contact_channels(client, contacts):
    """روابط التواصل السريع (اتصال/واتساب/إيميل) من جهة الاتصال الرئيسية إن
    وُجدت، وإلا من بيانات العميل نفسه. تُعطَّل الأزرار تلقائيًا (رابط فارغ) إن لم
    تتوفر بيانات التواصل بدل التسبب بخطأ."""
    whatsapp_enabled = get_bool_setting("whatsapp_enabled", True)
    email_enabled = get_bool_setting("email_enabled", True)
    primary = next((c for c in contacts if c.get("is_primary")), None)
    mobile = ((primary or {}).get("mobile") or client.get("mobile") or "").strip()
    email = ((primary or {}).get("email") or client.get("email") or "").strip()
    phone = normalize_phone(mobile)
    return {
        "mobile": mobile,
        "email": email,
        "tel": f"tel:{mobile}" if mobile else "",
        "wa": f"https://wa.me/{phone}" if phone and whatsapp_enabled else "",
        "mail": f"mailto:{email}" if email and email_enabled else "",
    }


def _client_details_context(client_id):
    client = fetchone("""
        SELECT c.Id AS id,c.CompanyName AS company_name,c.CompanyNameEn AS company_name_en,
               c.CommercialRegistration AS commercial_registration,c.VatNumber AS vat_number,
               c.Email AS email,c.Mobile AS mobile,c.Subdomain AS subdomain,
               c.RegistrationDate AS registration_date,c.SourceOverallStatus AS source_overall_status,
               c.DeletedFlag AS deleted_flag,c.IdentityUsers AS identity_users,
               c.EmployeeCount AS employee_count,c.AccountOwner AS account_owner,c.CustomerType AS customer_type,
               c.RecentLoginBy AS recent_login_by,c.LastLogin AS last_login,
               c.Notes AS notes,c.CreatedAt AS created_at,
               c.BusinessActivity AS business_activity,ci.Name AS city_name
        FROM dbo.Clients c
        LEFT JOIN dbo.Cities ci ON ci.Id=c.CityId
        WHERE c.Id=?
    """, (client_id,))
    if not client:
        return None

    subscriptions = fetchall("""
        SELECT Id AS id,ClientId AS client_id,Product AS product,PlanName AS [plan],
               SubscriptionType AS subscription_type,SourceStatus AS source_status,
               StartDate AS start_date,EndDate AS end_date,
               LastReminderAt AS last_reminder_at,LastReminderChannel AS last_reminder_channel,
               CreatedAt AS created_at,Price AS price,BillingCycle AS billing_cycle
        FROM dbo.Subscriptions
        WHERE ClientId=?
        ORDER BY CASE WHEN EndDate IS NULL THEN 1 ELSE 0 END, EndDate ASC, Id ASC
    """, (client_id,))
    for row in subscriptions:
        row["days_left"] = days_left(row["end_date"])
        row["display_state"], row["state_class"] = display_state(row["source_status"], row["end_date"])
        row["cycle_label"] = rev.cycle_label(row.get("billing_cycle"))

    support_contracts = fetchall("""
        SELECT Id AS id,ClientId AS client_id,StartDate AS start_date,EndDate AS end_date,
               Status AS status,Owner AS owner,Notes AS notes,CreatedAt AS created_at
        FROM dbo.SupportContracts
        WHERE ClientId=?
        ORDER BY CASE WHEN EndDate IS NULL THEN 1 ELSE 0 END, EndDate ASC, Id DESC
    """, (client_id,))
    for row in support_contracts:
        row["days_left"] = days_left(row["end_date"])

    support_tickets = fetchall("""
        SELECT Id AS id,ClientId AS client_id,Subject AS subject,Priority AS priority,
               Status AS status,Owner AS owner,Notes AS notes,
               CONVERT(varchar(16), OpenedAt, 120) AS opened_at,CONVERT(varchar(16), ClosedAt, 120) AS closed_at
        FROM dbo.SupportTickets
        WHERE ClientId=?
        ORDER BY CASE WHEN Status=N'مفتوح' THEN 0 ELSE 1 END, OpenedAt DESC
    """, (client_id,))

    attachments = []
    if client.get("customer_type") == "ODOO":
        attachments = fetchall("""
            SELECT a.Id AS id,a.ClientId AS client_id,a.OriginalFileName AS original_file_name,
                   a.StoredFileName AS stored_file_name,a.FileExtension AS file_extension,
                   a.MimeType AS mime_type,a.FileSizeBytes AS file_size_bytes,
                   CONVERT(varchar(16), a.UploadedAt, 120) AS uploaded_at,u.Name AS uploaded_by_name
            FROM dbo.ClientAttachments a
            LEFT JOIN dbo.Users u ON u.Id=a.UploadedByUserId
            WHERE a.ClientId=?
            ORDER BY a.UploadedAt DESC,a.Id DESC
        """, (client_id,))
        for item in attachments:
            item["file_size_label"] = _human_size(item.get("file_size_bytes"))

    active_subscriptions = sum(1 for row in subscriptions if row["state_class"] == "active")
    expiring_subscriptions = sum(1 for row in subscriptions if row["state_class"] == "warning")
    expired_subscriptions = sum(1 for row in subscriptions if row["state_class"] == "expired")
    open_tickets = sum(1 for row in support_tickets if row["status"] == "مفتوح")

    invoices = fetchall("""
        SELECT Id AS id, SubscriptionId AS subscription_id, InvoiceNumber AS invoice_number,
               Amount AS amount, Currency AS currency, PaymentReference AS payment_reference,
               Source AS source, CONVERT(varchar(16), IssuedAt, 120) AS issued_at,
               CONVERT(varchar(16), CreatedAt, 120) AS created_at
        FROM dbo.Invoices
        WHERE ClientId=?
        ORDER BY Id DESC
    """, (client_id,))

    contacts = _client_contacts(client_id)
    notes = _client_notes(client_id)
    tasks = _client_tasks(client_id)
    communications = _client_communications(client_id)
    opportunities = _client_opportunities(client_id)
    timeline = _client_timeline(notes, tasks, communications, opportunities)
    open_tasks = sum(1 for t in tasks if t["status"] == "مفتوحة")

    return dict(
        client=client,
        subscriptions=subscriptions,
        support_contracts=support_contracts,
        support_tickets=support_tickets,
        active_subscriptions=active_subscriptions,
        expiring_subscriptions=expiring_subscriptions,
        expired_subscriptions=expired_subscriptions,
        open_tickets=open_tickets,
        attachments=attachments,
        invoices=invoices,
        contacts=contacts,
        notes=notes,
        tasks=tasks,
        open_tasks=open_tasks,
        communications=communications,
        opportunities=opportunities,
        timeline=timeline,
        contact_channels=_client_contact_channels(client, contacts),
    )


def _client_panels_response(client_id, active_tab, toast_message=None, toast_category="success"):
    """يعيد فقرة تبويبات ملف العميل (.settings-panels) محدّثة، مع تحديد التبويب النشط
    ورسالة تأكيد اختيارية — تُستخدم بعد أي حفظ داخل الصفحة بدل تحميلها بالكامل."""
    ctx = _client_details_context(client_id)
    if ctx is None:
        abort(404)
    ctx["active_tab"] = active_tab
    html = render_template("_client_panels.html", **ctx)
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


@app.get("/clients/<int:client_id>")
@login_required
@require_permission("clients.view")
def client_details(client_id):
    ctx = _client_details_context(client_id)
    if ctx is None:
        abort(404)
    ctx["active_tab"] = request.args.get("tab", "overview")
    return render_template("client_details.html", **ctx)


@app.post("/clients/<int:client_id>/contacts/add")
@login_required
@require_permission("clients.edit")
def client_contact_add(client_id):
    fetchone("SELECT Id FROM dbo.Clients WHERE Id=?", (client_id,)) or abort(404)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    f = request.form
    name = (f.get("name") or "").strip()
    if not name:
        if is_ajax:
            return _client_panels_response(client_id, "overview", "اسم جهة الاتصال مطلوب.", "error")
        flash("اسم جهة الاتصال مطلوب.", "error")
        return redirect(url_for("client_details", client_id=client_id, tab="overview"))
    is_primary = 1 if f.get("is_primary") == "1" else 0
    if is_primary:
        execute("UPDATE dbo.ClientContacts SET IsPrimary=0 WHERE ClientId=?", (client_id,))
    execute("""
        INSERT INTO dbo.ClientContacts(ClientId,Name,JobTitle,Mobile,Email,IsPrimary)
        VALUES(?,?,?,?,?,?)
    """, (client_id, name, (f.get("job_title") or "").strip() or None,
          (f.get("mobile") or "").strip() or None, (f.get("email") or "").strip() or None, is_primary))
    if is_ajax:
        return _client_panels_response(client_id, "overview", "تمت إضافة جهة الاتصال.", "success")
    flash("تمت إضافة جهة الاتصال.", "success")
    return redirect(url_for("client_details", client_id=client_id, tab="overview"))


@app.post("/clients/<int:client_id>/contacts/<int:contact_id>/delete")
@login_required
@require_permission("clients.edit")
def client_contact_delete(client_id, contact_id):
    execute("DELETE FROM dbo.ClientContacts WHERE Id=? AND ClientId=?", (contact_id, client_id))
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _client_panels_response(client_id, "overview", "تم حذف جهة الاتصال.", "success")
    flash("تم حذف جهة الاتصال.", "success")
    return redirect(url_for("client_details", client_id=client_id, tab="overview"))


@app.post("/clients/<int:client_id>/notes/add")
@login_required
@require_permission("clients.edit")
def client_note_add(client_id):
    fetchone("SELECT Id FROM dbo.Clients WHERE Id=?", (client_id,)) or abort(404)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    body = (request.form.get("body") or "").strip()
    if not body:
        if is_ajax:
            return _client_panels_response(client_id, "notes", "اكتب نص الملاحظة.", "error")
        flash("اكتب نص الملاحظة.", "error")
        return redirect(url_for("client_details", client_id=client_id, tab="notes"))
    user = current_user()
    _add_client_note(client_id, body, user_id=user["id"] if user else None)
    if is_ajax:
        return _client_panels_response(client_id, "notes", "تمت إضافة الملاحظة.", "success")
    flash("تمت إضافة الملاحظة.", "success")
    return redirect(url_for("client_details", client_id=client_id, tab="notes"))


@app.post("/clients/<int:client_id>/tasks/add")
@login_required
@require_permission("clients.edit")
def client_task_add(client_id):
    fetchone("SELECT Id FROM dbo.Clients WHERE Id=?", (client_id,)) or abort(404)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    title = (request.form.get("title") or "").strip()
    if not title:
        if is_ajax:
            return _client_panels_response(client_id, "activities", "عنوان المهمة/المتابعة مطلوب.", "error")
        flash("عنوان المهمة/المتابعة مطلوب.", "error")
        return redirect(url_for("client_details", client_id=client_id, tab="activities"))
    execute("""
        INSERT INTO dbo.ClientTasks(ClientId,Title,DueDate,AssignedTo,Notes)
        VALUES(?,?,?,?,?)
    """, (client_id, title, request.form.get("due_date") or None,
          (request.form.get("assigned_to") or "").strip() or None,
          (request.form.get("notes") or "").strip() or None))
    if is_ajax:
        return _client_panels_response(client_id, "activities", "تمت إضافة المتابعة.", "success")
    flash("تمت إضافة المتابعة.", "success")
    return redirect(url_for("client_details", client_id=client_id, tab="activities"))


@app.post("/clients/<int:client_id>/tasks/<int:task_id>/toggle")
@login_required
@require_permission("clients.edit")
def client_task_toggle(client_id, task_id):
    task = fetchone("SELECT Status AS status FROM dbo.ClientTasks WHERE Id=? AND ClientId=?", (task_id, client_id))
    if not task:
        abort(404)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    if task["status"] == "مفتوحة":
        execute("UPDATE dbo.ClientTasks SET Status=N'منجزة',CompletedAt=SYSDATETIME() WHERE Id=?", (task_id,))
        message = "تم وضع علامة إنجاز على المتابعة."
    else:
        execute("UPDATE dbo.ClientTasks SET Status=N'مفتوحة',CompletedAt=NULL WHERE Id=?", (task_id,))
        message = "تمت إعادة فتح المتابعة."
    if is_ajax:
        return _client_panels_response(client_id, "activities", message, "success")
    flash(message, "success")
    return redirect(url_for("client_details", client_id=client_id, tab="activities"))


@app.post("/clients/<int:client_id>/communications/log")
@login_required
@require_permission("clients.contact")
def client_communication_log(client_id):
    fetchone("SELECT Id FROM dbo.Clients WHERE Id=?", (client_id,)) or abort(404)
    channel = (request.form.get("channel") or "call").strip()
    if channel not in ("call", "whatsapp", "email", "sms"):
        channel = "call"
    user = current_user()
    _log_communication(client_id, channel, request.form.get("summary"), user_id=user["id"] if user else None)
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return _client_panels_response(client_id, "communications", "تم تسجيل التواصل.", "success")
    flash("تم تسجيل التواصل.", "success")
    return redirect(url_for("client_details", client_id=client_id, tab="communications"))


@app.post("/clients/<int:client_id>/opportunities/create")
@login_required
@require_permission("leads.create")
def client_opportunity_create(client_id):
    client = fetchone("SELECT Id AS id, CompanyName AS company_name, "
                       "Email AS email, Mobile AS mobile, AccountOwner AS owner FROM dbo.Clients WHERE Id=?",
                       (client_id,))
    if not client:
        abort(404)
    primary_contact = next((c for c in _client_contacts(client_id) if c.get("is_primary")), None)
    contact_name = (primary_contact or {}).get("name")
    execute("""
        INSERT INTO dbo.Leads(CompanyName,ContactName,Email,Mobile,Source,Status,Owner,ClientId)
        VALUES(?,?,?,?,N'من ملف العميل',N'جديدة',?,?)
    """, (client["company_name"], contact_name, client.get("email"),
          client.get("mobile"), client.get("owner"), client_id))
    new_lead = fetchone("SELECT TOP 1 Id AS id FROM dbo.Leads WHERE ClientId=? ORDER BY Id DESC", (client_id,))
    audit("إنشاء فرصة من ملف عميل", "client", client_id, client["company_name"])
    flash("تم إنشاء فرصة جديدة لهذا العميل.", "success")
    if new_lead:
        return redirect(url_for("lead_edit", lead_id=new_lead["id"]))
    return redirect(url_for("client_details", client_id=client_id, tab="opportunities"))


@app.post("/clients/<int:client_id>/attachments/upload")
@login_required
@require_permission("clients.edit")
def attachment_upload(client_id):
    client = fetchone("SELECT Id AS id,CustomerType AS customer_type FROM dbo.Clients WHERE Id=?", (client_id,))
    if not client:
        abort(404)
    if client.get("customer_type") != "ODOO":
        abort(403)
    uploaded = request.files.get("attachment")
    return_to = (request.form.get("return_to") or "details").strip().lower()
    redirect_endpoint = "client_edit" if return_to == "edit" else "client_details"
    if not uploaded or not uploaded.filename:
        flash("اختر ملفًا للرفع.", "error")
        return redirect(url_for(redirect_endpoint, client_id=client_id))
    original_name = uploaded.filename.replace("\\", "/").split("/")[-1].strip()
    if not _allowed_attachment(original_name):
        flash("الأنواع المسموحة: PDF، Excel، JPG، PNG، WEBP.", "error")
        return redirect(url_for(redirect_endpoint, client_id=client_id))
    ext = original_name.rsplit(".", 1)[1].lower()
    stored_name = f"{uuid.uuid4().hex}.{ext}"
    file_path = _attachment_path(client_id, stored_name)
    uploaded.save(file_path)
    size = file_path.stat().st_size
    mime = _attachment_mime(ext)
    user = current_user()
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.ClientAttachments(
                ClientId,OriginalFileName,StoredFileName,FileExtension,MimeType,FileSizeBytes,UploadedByUserId
            ) OUTPUT INSERTED.Id VALUES(?,?,?,?,?,?,?)
        """, (client_id, original_name, stored_name, ext, mime, size, user["id"] if user else None))
        attachment_id = cur.fetchone()[0]
        con.commit()
    audit("رفع مرفق عميل أودو", "attachment", int(attachment_id), original_name)
    flash("تم رفع المرفق بنجاح.", "success")
    return redirect(url_for(redirect_endpoint, client_id=client_id))


def _get_attachment_or_404(attachment_id):
    item = fetchone("""
        SELECT a.Id AS id,a.ClientId AS client_id,a.OriginalFileName AS original_file_name,
               a.StoredFileName AS stored_file_name,a.FileExtension AS file_extension,
               a.MimeType AS mime_type,a.FileSizeBytes AS file_size_bytes,c.CustomerType AS customer_type
        FROM dbo.ClientAttachments a
        INNER JOIN dbo.Clients c ON c.Id=a.ClientId
        WHERE a.Id=?
    """, (attachment_id,))
    if not item or item.get("customer_type") != "ODOO":
        abort(404)
    path = _attachment_path(item["client_id"], item["stored_file_name"])
    if not path.exists():
        abort(404)
    return item, path


@app.get("/attachments/<int:attachment_id>/download")
@login_required
@require_permission("clients.view")
def attachment_download(attachment_id):
    item, path = _get_attachment_or_404(attachment_id)
    return send_file(path, as_attachment=True, download_name=item["original_file_name"], mimetype=_attachment_mime(item.get("file_extension")))


@app.get("/attachments/<int:attachment_id>/view")
@login_required
@require_permission("clients.view")
def attachment_view(attachment_id):
    item, path = _get_attachment_or_404(attachment_id)
    ext = (item.get("file_extension") or "").lower()
    if ext in {"pdf", "png", "jpg", "jpeg", "webp"}:
        return send_file(path, as_attachment=False, download_name=item["original_file_name"], mimetype=_attachment_mime(ext))
    if ext == "xlsx":
        try:
            wb = load_workbook(path, read_only=True, data_only=True)
            ws = wb[wb.sheetnames[0]]
            rows = []
            for row in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 1, 60), max_col=min(ws.max_column or 1, 20), values_only=True):
                rows.append(["" if v is None else str(v) for v in row])
            return render_template("attachment_excel_preview.html", attachment=item, sheet_name=ws.title, rows=rows)
        except Exception as exc:
            flash(f"تعذر معاينة ملف Excel: {exc}", "error")
            return redirect(url_for("client_details", client_id=item["client_id"]))
    flash("المعاينة المباشرة غير متاحة لهذا النوع؛ يمكنك تحميل الملف.", "info")
    return redirect(url_for("client_details", client_id=item["client_id"]))


@app.post("/attachments/<int:attachment_id>/delete")
@login_required
@require_permission("clients.delete")
def attachment_delete(attachment_id):
    item, path = _get_attachment_or_404(attachment_id)
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass
    execute("DELETE FROM dbo.ClientAttachments WHERE Id=?", (attachment_id,))
    audit("حذف مرفق عميل أودو", "attachment", attachment_id, item["original_file_name"])
    flash("تم حذف المرفق.", "success")
    return_to = (request.form.get("return_to") or "details").strip().lower()
    endpoint = "client_edit" if return_to == "edit" else "client_details"
    return redirect(url_for(endpoint, client_id=item["client_id"]))


def _subscription_pricing(form):
    """(السعر، دورة الفوترة) من نموذج الاشتراك — السعر اختياري ويُحفظ قبل الضريبة."""
    price = rev.parse_price(form.get("price"))
    return (float(price) if price is not None else None, rev.normalize_cycle(form.get("billing_cycle")))


@app.post("/clients/<int:client_id>/subscriptions/add")
@login_required
@require_permission("clients.edit")
def subscription_add(client_id):
    f = request.form
    product = (f.get("product") or "").strip()
    client_row = fetchone("SELECT CustomerType AS customer_type FROM dbo.Clients WHERE Id=?", (client_id,))
    if not client_row:
        abort(404)
    # RASD clients may only have one subscription per system (رصد الفوترة / رصد التواجد) —
    # prevent adding a duplicate of a system the client already has.
    if client_row["customer_type"] != "ODOO" and product:
        duplicate = fetchone(
            "SELECT TOP 1 Id AS id FROM dbo.Subscriptions WHERE ClientId=? AND Product=?",
            (client_id, product),
        )
        if duplicate:
            flash(f'هذه المنشأة لديها اشتراك "{product}" مسجل بالفعل — لا يمكن إضافة أكثر من اشتراك واحد لنفس النظام.', "error")
            return redirect(url_for("client_edit", client_id=client_id))
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.Subscriptions(ClientId,Product,PlanName,SubscriptionType,SourceStatus,StartDate,EndDate,
                                          Price,BillingCycle)
            OUTPUT INSERTED.Id VALUES(?,?,?,?,?,?,?,?,?)
        """, (
            client_id, f.get("product"), f.get("plan") or None, f.get("subscription_type") or None,
            f.get("source_status") or "فعال", f.get("start_date") or None, f.get("end_date") or None,
            *_subscription_pricing(f),
        ))
        sub_id = cur.fetchone()[0]
        con.commit()
    audit("إضافة اشتراك", "subscription", sub_id, f.get("product"))
    flash("تمت إضافة الاشتراك.", "success")
    return redirect(url_for("client_edit", client_id=client_id))


@app.post("/subscriptions/<int:sub_id>/update")
@login_required
@require_permission("clients.edit")
def subscription_update(sub_id):
    f = request.form
    row = fetchone("SELECT ClientId AS client_id FROM dbo.Subscriptions WHERE Id=?", (sub_id,))
    if not row:
        abort(404)
    execute("""
        UPDATE dbo.Subscriptions SET Product=?,PlanName=?,SubscriptionType=?,SourceStatus=?,StartDate=?,EndDate=?,
                                     Price=?,BillingCycle=?
        WHERE Id=?
    """, (
        f.get("product"), f.get("plan") or None, f.get("subscription_type") or None,
        f.get("source_status") or "فعال", f.get("start_date") or None, f.get("end_date") or None,
        *_subscription_pricing(f), sub_id,
    ))
    audit("تعديل اشتراك", "subscription", sub_id, f.get("product"))
    flash("تم تحديث الاشتراك.", "success")
    return redirect(url_for("client_edit", client_id=row["client_id"]))


@app.post("/subscriptions/<int:sub_id>/send-reminder-now")
@login_required
@require_permission("clients.contact")
def send_reminder_now(sub_id):
    channel = request.form.get("channel", "").strip().lower()
    ok, message = send_manual_reminder(sub_id, channel)
    audit("إرسال تذكير مباشر", "subscription", sub_id, f"{channel}: {message[:500]}")
    flash("تم إرسال التذكير بنجاح." if ok else f"تعذر إرسال التذكير: {message}", "success" if ok else "error")
    return redirect(request.referrer or url_for("subscriptions"))


@app.post("/subscriptions/<int:sub_id>/mark-reminder")
@login_required
@require_permission("clients.contact")
def mark_reminder(sub_id):
    channel = request.form.get("channel", "")
    execute("""
        UPDATE dbo.Subscriptions SET LastReminderAt=SYSDATETIME(),LastReminderChannel=? WHERE Id=?
    """, (channel, sub_id))
    try:
        log_manual_open(sub_id, channel)
    except Exception:
        pass
    audit("تسجيل تذكير يدوي", "subscription", sub_id, channel)
    return ("", 204)
