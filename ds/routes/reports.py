"""التقارير والتصدير (Excel/PDF/CSV)."""
import csv
import html as html_lib
import io
import subprocess
from datetime import date, datetime, timedelta

from flask import Response, abort, flash, redirect, render_template, request, send_file, url_for

from db import fetchall, fetchone
import quote_service as qsvc
from ds.common import _report_browser_executable
from ds.security import login_required, require_permission
from ds.settings_store import get_account_owner_options, get_bool_setting, get_int_setting, get_setting
from ds.utils import days_left, display_state
from ds.web import app


def _subscription_export_rows(q="", product="", state="", owner="", customer_type="RASD"):
    where = ["c.CustomerType=?"]
    params = [customer_type]
    reminder_days = get_int_setting("reminder_days", 15)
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
    rows = fetchall(f"""
        SELECT c.CompanyName AS company_name,c.CommercialRegistration AS commercial_registration,
               c.Email AS email,c.Mobile AS mobile,c.EmployeeCount AS employee_count,c.AccountOwner AS account_owner,
               c.CustomerType AS customer_type,
               s.Product AS product,s.PlanName AS [plan],s.SubscriptionType AS subscription_type,
               s.SourceStatus AS source_status,s.StartDate AS start_date,s.EndDate AS end_date,
               s.LastReminderAt AS last_reminder_at,s.LastReminderChannel AS last_reminder_channel
        FROM dbo.Subscriptions s
        INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        WHERE {sql_where}
        ORDER BY c.CompanyName,s.Product,s.EndDate
    """, tuple(params))
    for row in rows:
        row["days_left"] = days_left(row["end_date"])
        row["display_state"], _ = display_state(row["source_status"], row["end_date"])
    return rows


REPORT_TYPE_LABELS = {
    "all": "تقرير شامل",
    "active_now": "الاشتراكات السارية حاليًا",
    "expired_period": "الاشتراكات المنتهية خلال الفترة",
    "expiring_period": "الاشتراكات التي تنتهي خلال الفترة",
    "started_period": "الاشتراكات التي بدأت خلال الفترة",
    "ending_period": "نهايات الاشتراكات خلال الفترة",
    "active_during_period": "الاشتراكات السارية خلال الفترة",
}


def _month_bounds(day=None):
    day = day or date.today()
    first = day.replace(day=1)
    if day.month == 12:
        next_month = date(day.year + 1, 1, 1)
    else:
        next_month = date(day.year, day.month + 1, 1)
    return first, next_month - timedelta(days=1)


def _parse_report_date(value, fallback):
    try:
        return datetime.strptime(str(value or "")[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return fallback


def _report_filters():
    month_start, month_end = _month_bounds()
    report_type = (request.args.get("report_type") or "all").strip()
    if report_type not in REPORT_TYPE_LABELS:
        report_type = "all"
    customer_type = (request.args.get("customer_type") or "RASD").strip().upper()
    if customer_type not in {"RASD", "ODOO", "ALL"}:
        customer_type = "RASD"
    from_date = _parse_report_date(request.args.get("from_date"), month_start)
    to_date = _parse_report_date(request.args.get("to_date"), month_end)
    if from_date > to_date:
        from_date, to_date = to_date, from_date
    return {
        "q": (request.args.get("q") or "").strip(),
        "owner": (request.args.get("owner") or "").strip(),
        "product": (request.args.get("product") or "").strip(),
        "customer_type": customer_type,
        "report_type": report_type,
        "from_date": from_date,
        "to_date": to_date,
    }


def _report_where(filters):
    where = ["1=1"]
    params = []
    if filters["customer_type"] != "ALL":
        where.append("c.CustomerType=?")
        params.append(filters["customer_type"])
    if filters["q"]:
        pat = f"%{filters['q']}%"
        where.append("(c.CompanyName LIKE ? OR c.Email LIKE ? OR c.Mobile LIKE ? OR c.CommercialRegistration LIKE ?)")
        params += [pat, pat, pat, pat]
    if filters["owner"]:
        where.append("c.AccountOwner=?")
        params.append(filters["owner"])
    if filters["product"]:
        where.append("s.Product=?")
        params.append(filters["product"])

    report_type = filters["report_type"]
    start = filters["from_date"]
    end = filters["to_date"]
    today = date.today()
    if report_type == "active_now":
        where.append("ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (s.EndDate IS NULL OR s.EndDate>=?)")
        params.append(today)
    elif report_type == "expired_period":
        where.append("s.EndDate BETWEEN ? AND ? AND s.EndDate<?")
        params += [start, end, today]
    elif report_type == "expiring_period":
        where.append("ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND s.EndDate BETWEEN ? AND ? AND s.EndDate>=?")
        params += [start, end, today]
    elif report_type == "started_period":
        where.append("s.StartDate BETWEEN ? AND ?")
        params += [start, end]
    elif report_type == "ending_period":
        where.append("s.EndDate BETWEEN ? AND ?")
        params += [start, end]
    elif report_type == "active_during_period":
        where.append("(s.StartDate IS NULL OR s.StartDate<=?) AND (s.EndDate IS NULL OR s.EndDate>=?)")
        params += [end, start]
    return " AND ".join(where), params


def _report_base_select():
    return """
        SELECT s.Id AS id,s.ClientId AS client_id,s.Product AS product,s.PlanName AS [plan],
               s.SubscriptionType AS subscription_type,s.SourceStatus AS source_status,
               s.StartDate AS start_date,s.EndDate AS end_date,
               c.CompanyName AS company_name,c.CommercialRegistration AS commercial_registration,
               c.Email AS email,c.Mobile AS mobile,c.EmployeeCount AS employee_count,
               c.AccountOwner AS account_owner,c.CustomerType AS customer_type
        FROM dbo.Subscriptions s
        INNER JOIN dbo.Clients c ON c.Id=s.ClientId
    """


def _decorate_report_rows(rows):
    for row in rows:
        row["days_left"] = days_left(row.get("end_date"))
        row["display_state"], row["state_class"] = display_state(row.get("source_status"), row.get("end_date"))
    return rows


def _report_rows_all(filters):
    sql_where, params = _report_where(filters)
    rows = fetchall(
        _report_base_select() + f" WHERE {sql_where} ORDER BY CASE WHEN s.EndDate IS NULL THEN 1 ELSE 0 END, s.EndDate, c.CompanyName",
        tuple(params),
    )
    return _decorate_report_rows(rows)


def _report_metrics(filters):
    sql_where, params = _report_where(filters)
    base_from = "FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId"
    total_row = fetchone(f"SELECT COUNT(*) AS rows_count, COUNT(DISTINCT c.Id) AS clients_count {base_from} WHERE {sql_where}", tuple(params))
    reminder_end = date.today() + timedelta(days=get_int_setting("reminder_days", 15))
    today = date.today()
    state_sql = f"""
        SELECT
          SUM(CASE WHEN (ISNULL(s.SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (s.EndDate IS NOT NULL AND s.EndDate<?)) THEN 1 ELSE 0 END) AS expired_count,
          SUM(CASE WHEN ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND s.EndDate BETWEEN ? AND ? THEN 1 ELSE 0 END) AS expiring_count,
          SUM(CASE WHEN ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (s.EndDate IS NULL OR s.EndDate>?) THEN 1 ELSE 0 END) AS active_count
        {base_from} WHERE {sql_where}
    """
    state = fetchone(state_sql, tuple([today, today, reminder_end, reminder_end] + params))
    return {
        "rows": total_row["rows_count"] or 0,
        "clients": total_row["clients_count"] or 0,
        "active": state["active_count"] or 0,
        "expiring": state["expiring_count"] or 0,
        "expired": state["expired_count"] or 0,
    }


def _report_breakdowns(filters):
    sql_where, params = _report_where(filters)
    base_from = "FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId"
    by_owner = fetchall(
        f"""SELECT COALESCE(NULLIF(LTRIM(RTRIM(c.AccountOwner)),N''),N'غير محدد') AS label,
                    COUNT(*) AS subscriptions_count,COUNT(DISTINCT c.Id) AS clients_count
             {base_from} WHERE {sql_where}
             GROUP BY COALESCE(NULLIF(LTRIM(RTRIM(c.AccountOwner)),N''),N'غير محدد')
             ORDER BY subscriptions_count DESC,label""",
        tuple(params),
    )
    by_product = fetchall(
        f"""SELECT COALESCE(NULLIF(LTRIM(RTRIM(s.Product)),N''),N'غير محدد') AS label,
                    COUNT(*) AS subscriptions_count,COUNT(DISTINCT c.Id) AS clients_count
             {base_from} WHERE {sql_where}
             GROUP BY COALESCE(NULLIF(LTRIM(RTRIM(s.Product)),N''),N'غير محدد')
             ORDER BY subscriptions_count DESC,label""",
        tuple(params),
    )
    return by_owner, by_product


def _report_filter_text(filters):
    bits = [REPORT_TYPE_LABELS.get(filters["report_type"], "تقرير شامل")]
    if filters["customer_type"] == "RASD": bits.append("عملاء رصد")
    elif filters["customer_type"] == "ODOO": bits.append("عملاء أودو")
    else: bits.append("كل أنواع العملاء")
    if filters["owner"]: bits.append(f"مسؤول العميل: {filters['owner']}")
    if filters["product"]: bits.append(f"النظام: {filters['product']}")
    if filters["q"]: bits.append(f"بحث: {filters['q']}")
    if filters["report_type"] in {"expired_period","expiring_period","started_period","ending_period","active_during_period"}:
        bits.append(f"الفترة: {filters['from_date'].isoformat()} إلى {filters['to_date'].isoformat()}")
    return " • ".join(bits)


REPORT_THEME_PALETTES = {
    "saudi_beige": {
        "label": "السعودي البيج", "primary": "107143", "primary_dark": "073D26",
        "secondary": "C6A03A", "page": "F7F4EB", "surface": "FFFFFF", "alt": "F6F1E6",
        "text": "183327", "muted": "6F7F76", "line": "DBE5DD", "header_text": "FFFFFF",
    },
    "emerald_clean": {
        "label": "زمردي عصري", "primary": "0A8A55", "primary_dark": "073B29",
        "secondary": "7DBB91", "page": "F3F8F5", "surface": "FFFFFF", "alt": "EAF7F0",
        "text": "16382A", "muted": "647C70", "line": "D8E8DE", "header_text": "FFFFFF",
    },
    "executive_blue": {
        "label": "أزرق تنفيذي", "primary": "226AA0", "primary_dark": "102F4A",
        "secondary": "C29A42", "page": "EEF3F8", "surface": "FFFFFF", "alt": "EAF1F8",
        "text": "173047", "muted": "6A7B8C", "line": "D8E1EB", "header_text": "FFFFFF",
    },
    "midnight": {
        "label": "ليلي داكن", "primary": "35B978", "primary_dark": "081B13",
        "secondary": "D2AA45", "page": "18241F", "surface": "22312A", "alt": "27382F",
        "text": "EDF7F1", "muted": "AFC2B7", "line": "3B5045", "header_text": "FFFFFF",
    },
    "national_95": {
        "label": "اليوم الوطني 95", "primary": "157B67", "primary_dark": "063B4A",
        "secondary": "B23273", "page": "F4F3EE", "surface": "FFFFFF", "alt": "EDF5F1",
        "text": "14373D", "muted": "667B7E", "line": "D6E3DE", "header_text": "FFFFFF",
    },
    "stc_digital": {
        "label": "بنفسجي رقمي", "primary": "4F008C", "primary_dark": "34104D",
        "secondary": "FF375E", "page": "F7F5FA", "surface": "FFFFFF", "alt": "F4EEF9",
        "text": "2A1838", "muted": "7A6E84", "line": "E5DDEF", "header_text": "FFFFFF",
    },
    "ds_pro_2026": {
        "label": "DS Pro 2026", "primary": "2F5FDB", "primary_dark": "0B1930",
        "secondary": "17B8C4", "page": "EEF1F7", "surface": "FFFFFF", "alt": "E3EBFC",
        "text": "1C2B3F", "muted": "64748B", "line": "DDE3EE", "header_text": "FFFFFF",
    },
}


def _report_theme_palette():
    """Return the export palette that matches the currently selected UI theme."""
    theme = str(get_setting("ui_theme", "saudi_beige") or "saudi_beige").strip()
    palette = dict(REPORT_THEME_PALETTES.get(theme, REPORT_THEME_PALETTES["saudi_beige"]))
    palette["theme"] = theme
    return palette


def _hex_css(value):
    return "#" + str(value or "").lstrip("#")


@app.get("/reports")
@login_required
@require_permission("reports.view")
def reports():
    filters = _report_filters()
    metrics = _report_metrics(filters)
    by_owner, by_product = _report_breakdowns(filters)
    owner_options = get_account_owner_options(filters["customer_type"])
    product_options = fetchall("SELECT DISTINCT Product AS product FROM dbo.Subscriptions WHERE Product IS NOT NULL AND LTRIM(RTRIM(Product))<>N'' ORDER BY Product")
    return render_template(
        "reports.html",
        metrics=metrics, by_owner=by_owner, by_product=by_product,
        owner_options=owner_options, product_options=product_options,
        report_types=REPORT_TYPE_LABELS, filters=filters,
        filter_text=_report_filter_text(filters), reminder_days=get_int_setting("reminder_days", 15),
    )


@app.get("/reports/export.xlsx")
@login_required
@require_permission("reports.export")
def export_reports_excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter
    if not get_bool_setting("excel_export_enabled", True):
        abort(403)
    filters = _report_filters()
    rows = _report_rows_all(filters)
    metrics = _report_metrics(filters)
    by_owner, by_product = _report_breakdowns(filters)

    wb = Workbook()
    ws = wb.active
    ws.title = "ملخص التقرير"
    ws.sheet_view.rightToLeft = True
    theme = _report_theme_palette()
    green, dark, light, line = theme["primary"], theme["text"], theme["alt"], theme["line"]
    surface, muted, header_text = theme["surface"], theme["muted"], theme["header_text"]
    ws.sheet_properties.tabColor = green
    ws["A1"] = "تقرير العملاء والاشتراكات"
    ws["A1"].font = Font(name="Arial", bold=True, size=18, color=header_text)
    ws["A1"].fill = PatternFill("solid", fgColor=green)
    ws["A1"].alignment = Alignment(horizontal="right", vertical="center")
    ws["A2"] = _report_filter_text(filters)
    ws["A2"].font = Font(name="Arial", size=10, color=muted)
    ws["A2"].fill = PatternFill("solid", fgColor=surface)
    ws.merge_cells("A1:D1"); ws.merge_cells("A2:D2")
    ws.row_dimensions[1].height = 30
    summary_rows = [
        ("عدد النتائج", metrics["rows"]), ("العملاء", metrics["clients"]),
        ("نشط", metrics["active"]), ("قريب الانتهاء", metrics["expiring"]), ("منتهي", metrics["expired"]),
    ]
    for idx, (label, value) in enumerate(summary_rows, start=4):
        ws.cell(idx,1,label); ws.cell(idx,2,value)
        ws.cell(idx,1).font = Font(name="Arial", bold=True, color=dark)
        ws.cell(idx,2).font = Font(name="Arial", bold=True, color=green, size=12)
        ws.cell(idx,1).fill = PatternFill("solid", fgColor=light)
        ws.cell(idx,2).fill = PatternFill("solid", fgColor=light)
        ws.cell(idx,1).border = Border(bottom=Side(style="thin", color=line))
        ws.cell(idx,2).border = Border(bottom=Side(style="thin", color=line))
    ws.column_dimensions["A"].width=26; ws.column_dimensions["B"].width=18; ws.column_dimensions["C"].width=18; ws.column_dimensions["D"].width=18

    details = wb.create_sheet("تفاصيل الاشتراكات")
    details.sheet_view.rightToLeft = True
    details.freeze_panes = "A2"
    headers = ["العميل","السجل التجاري","البريد","الجوال","نوع العميل","النظام / الخدمة","الباقة","نوع الاشتراك","بداية الاشتراك","نهاية الاشتراك","المتبقي","الحالة","الموظفون","مسؤول العميل"]
    details.append(headers)
    thin = Side(style="thin", color=line)
    for cell in details[1]:
        cell.font=Font(name="Arial",bold=True,color="FFFFFF",size=10);cell.fill=PatternFill("solid",fgColor=green);cell.alignment=Alignment(horizontal="center");cell.border=Border(bottom=thin)
    for r in rows:
        remaining = "" if r["days_left"] is None else (f"منتهي منذ {-r['days_left']} يوم" if r["days_left"]<0 else f"{r['days_left']} يوم")
        details.append([r.get("company_name") or "",r.get("commercial_registration") or "",r.get("email") or "",r.get("mobile") or "",r.get("customer_type") or "",r.get("product") or "",r.get("plan") or "",r.get("subscription_type") or "",r.get("start_date") or "",r.get("end_date") or "",remaining,r.get("display_state") or "",r.get("employee_count") or 0,r.get("account_owner") or ""])
    for ri in range(2, details.max_row+1):
        fill=PatternFill("solid",fgColor=surface if ri%2==0 else light)
        for cell in details[ri]:
            cell.fill=fill;cell.font=Font(name="Arial",size=9,color=dark);cell.alignment=Alignment(horizontal="right",vertical="center");cell.border=Border(bottom=thin)
    widths=[32,18,28,18,12,20,24,16,16,16,18,16,12,20]
    for i,w in enumerate(widths,1): details.column_dimensions[get_column_letter(i)].width=w
    details.auto_filter.ref=details.dimensions

    for title, data in (("حسب مسؤول العميل", by_owner),("حسب النظام", by_product)):
        sh=wb.create_sheet(title);sh.sheet_view.rightToLeft=True;sh.sheet_properties.tabColor=green
        sh.append([title.replace("حسب ",""),"عدد العملاء","عدد الاشتراكات"])
        for c in sh[1]: c.font=Font(name="Arial",bold=True,color="FFFFFF");c.fill=PatternFill("solid",fgColor=green);c.alignment=Alignment(horizontal="center")
        for item in data: sh.append([item["label"],item["clients_count"],item["subscriptions_count"]])
        for ri in range(2, sh.max_row + 1):
            fill = PatternFill("solid", fgColor=surface if ri % 2 == 0 else light)
            for c in sh[ri]:
                c.fill=fill;c.font=Font(name="Arial",size=10,color=dark);c.alignment=Alignment(horizontal="right");c.border=Border(bottom=Side(style="thin",color=line))
        sh.column_dimensions["A"].width=32;sh.column_dimensions["B"].width=16;sh.column_dimensions["C"].width=18

    out=io.BytesIO();wb.save(out);out.seek(0)
    return send_file(out,as_attachment=True,download_name=f"DS_Report_{date.today().isoformat()}.xlsx",mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/reports/export.pdf")
@login_required
@require_permission("reports.export")
def export_reports_pdf():
    if not get_bool_setting("pdf_export_enabled", True):
        abort(403)
    filters=_report_filters();rows=_report_rows_all(filters);metrics=_report_metrics(filters);by_owner,by_product=_report_breakdowns(filters)
    browser=_report_browser_executable()
    if not browser:
        flash("تعذر العثور على Chrome أو Edge لإنشاء PDF.","error")
        return redirect(url_for("reports",**{k:(v.isoformat() if isinstance(v,date) else v) for k,v in filters.items()}))
    theme = _report_theme_palette()
    c_primary=_hex_css(theme["primary"]);c_primary_dark=_hex_css(theme["primary_dark"]);c_secondary=_hex_css(theme["secondary"])
    c_page=_hex_css(theme["page"]);c_surface=_hex_css(theme["surface"]);c_alt=_hex_css(theme["alt"]);c_text=_hex_css(theme["text"]);c_muted=_hex_css(theme["muted"]);c_line=_hex_css(theme["line"]);c_header=_hex_css(theme["header_text"])
    esc=lambda v: html_lib.escape(str(v if v is not None else ""))
    def breakdown_html(title,data):
        body="".join(f"<tr><td>{esc(x['label'])}</td><td>{x['clients_count']}</td><td>{x['subscriptions_count']}</td></tr>" for x in data[:15])
        return f"<div class='break'><h3>{title}</h3><table><thead><tr><th>التصنيف</th><th>العملاء</th><th>الاشتراكات</th></tr></thead><tbody>{body}</tbody></table></div>"
    body=[]
    for r in rows:
        rem="—" if r["days_left"] is None else (f"منذ {-r['days_left']} يوم" if r["days_left"]<0 else f"{r['days_left']} يوم")
        body.append(f"<tr><td class='company'>{esc(r['company_name'])}</td><td>{esc(r.get('product') or '—')}</td><td>{esc(r.get('plan') or '—')}</td><td>{esc(r.get('start_date') or '—')}</td><td>{esc(r.get('end_date') or '—')}</td><td>{esc(rem)}</td><td>{esc(r.get('display_state') or '—')}</td><td>{esc(r.get('account_owner') or '—')}</td><td>{esc(r.get('employee_count') or 0)}</td></tr>")
    html_doc=f"""<!doctype html><html lang='ar' dir='rtl'><head><meta charset='utf-8'><title>تقرير العملاء والاشتراكات</title><style>
    @page{{size:A4 landscape;margin:9mm}}*{{box-sizing:border-box}}body{{font-family:Tahoma,'Segoe UI',Arial;color:{c_text};background:{c_page};margin:0;font-size:9px}}.report-shell{{background:{c_surface};padding:12px;border:1px solid {c_line};border-radius:12px}}.header{{border-bottom:4px solid {c_secondary};background:{c_primary_dark};color:{c_header};padding:12px 14px;margin:-12px -12px 10px;display:flex;justify-content:space-between;align-items:center;border-radius:11px 11px 0 0}}h1{{font-size:21px;color:{c_header};margin:0 0 5px}}.meta{{color:{c_header};opacity:.86;line-height:1.7}}.theme-badge{{background:{c_secondary};color:#fff;padding:5px 9px;border-radius:999px;font-weight:700;margin-top:6px;display:inline-block}}.metrics{{display:grid;grid-template-columns:repeat(5,1fr);gap:7px;margin:10px 0}}.metric{{border:1px solid {c_line};background:{c_alt};border-radius:8px;padding:8px;text-align:center;color:{c_text}}}.metric b{{font-size:16px;color:{c_primary};display:block}}.breaks{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin:10px 0 12px}}.break h3{{font-size:11px;margin:0 0 5px;color:{c_primary}}}table{{width:100%;border-collapse:collapse;table-layout:fixed;background:{c_surface};}}th{{background:{c_primary};color:{c_header};padding:5px;border:1px solid {c_primary_dark};}}td{{padding:5px;border:1px solid {c_line};word-break:break-word;color:{c_text};}}tbody tr:nth-child(even){{background:{c_alt}}}.company{{font-weight:700}}.break table{{font-size:8px}}.break th,.break td{{padding:4px}}.footer{{margin-top:8px;color:{c_muted};text-align:left}}</style></head><body><div class='report-shell'>
    <div class='header'><div><h1>تقرير العملاء والاشتراكات</h1><div class='meta'>{esc(_report_filter_text(filters))}<br>تاريخ التصدير: {date.today().isoformat()}</div></div><div><b>إدارة الحلول الرقمية ونجاح العملاء</b></div></div>
    <div class='metrics'><div class='metric'><b>{metrics['rows']}</b>النتائج</div><div class='metric'><b>{metrics['clients']}</b>العملاء</div><div class='metric'><b>{metrics['active']}</b>نشط</div><div class='metric'><b>{metrics['expiring']}</b>قريب الانتهاء</div><div class='metric'><b>{metrics['expired']}</b>منتهي</div></div>
    <div class='breaks'>{breakdown_html('حسب مسؤول العميل',by_owner)}{breakdown_html('حسب النظام / الخدمة',by_product)}</div>
    <table><thead><tr><th style='width:22%'>العميل</th><th style='width:11%'>النظام</th><th style='width:13%'>الباقة</th><th>البداية</th><th>النهاية</th><th>المتبقي</th><th>الحالة</th><th style='width:10%'>المسؤول</th><th>الموظفون</th></tr></thead><tbody>{''.join(body)}</tbody></table><div class='footer'>تم إنشاء التقرير من نظام DS — {date.today().isoformat()}</div></div></body></html>"""
    try:
        pdf_bytes = qsvc.html_to_pdf(html_doc, browser, timeout=180)
    except subprocess.TimeoutExpired:
        flash("التقرير كبير واستغرق إنشاء PDF وقتًا طويلًا. استخدم Excel أو ضيّق الفترة.","error")
        return redirect(url_for("reports"))
    except qsvc.PdfBusyError as exc:
        flash(str(exc), "error")
        return redirect(url_for("reports"))
    except Exception as exc:
        print("Report PDF error:", exc)
        flash("تعذر إنشاء PDF. جرّب Excel أو قلّل نطاق التقرير.","error")
        return redirect(url_for("reports"))
    return send_file(io.BytesIO(pdf_bytes), as_attachment=True, download_name=f"DS_Report_{date.today().isoformat()}.pdf", mimetype="application/pdf")


@app.get("/export/subscriptions.xlsx")
@login_required
@require_permission("clients.export")
def export_subscriptions_excel():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.utils import get_column_letter

    if not get_bool_setting("excel_export_enabled", True):
        abort(403)
    q = request.args.get("q", "").strip()
    product = request.args.get("product", "").strip()
    state = request.args.get("state", "").strip()
    owner = request.args.get("owner", "").strip()
    customer_type = (request.args.get("customer_type") or "RASD").strip().upper()
    rows = _subscription_export_rows(q, product, state, owner, customer_type)

    wb = Workbook()
    ws = wb.active
    ws.title = "العملاء والاشتراكات"
    ws.sheet_view.rightToLeft = True
    ws.freeze_panes = "A2"

    headers = [
        "اسم المنشأة", "السجل التجاري", "البريد الإلكتروني", "الجوال",
        "النظام", "الباقة", "نوع الاشتراك", "بداية الاشتراك", "نهاية الاشتراك",
        "الأيام المتبقية", "الحالة", "عدد الموظفين", "مسؤول العميل", "آخر تذكير"
    ]
    ws.append(headers)

    theme = _report_theme_palette()
    green = theme["primary"]
    light_green = theme["alt"]
    border_color = theme["line"]
    text_color = theme["text"]
    surface_color = theme["surface"]
    header_text = theme["header_text"]
    ws.sheet_properties.tabColor = green
    thin = Side(style="thin", color=border_color)

    for cell in ws[1]:
        cell.font = Font(name="Arial", bold=True, color=header_text, size=11)
        cell.fill = PatternFill("solid", fgColor=green)
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = Border(bottom=thin)
    ws.row_dimensions[1].height = 26

    for r in rows:
        last_reminder = ""
        if r.get("last_reminder_at"):
            last_reminder = str(r["last_reminder_at"])
            if r.get("last_reminder_channel"):
                last_reminder += f" - {r['last_reminder_channel']}"
        ws.append([
            r.get("company_name") or "",
            r.get("commercial_registration") or "",
            r.get("email") or "",
            r.get("mobile") or "",
            r.get("product") or "",
            r.get("plan") or "",
            r.get("subscription_type") or "",
            r.get("start_date") or "",
            r.get("end_date") or "",
            r.get("days_left") if r.get("days_left") is not None else "",
            r.get("display_state") or "",
            r.get("employee_count") or 0,
            r.get("account_owner") or "",
            last_reminder,
        ])

    for row_idx in range(2, ws.max_row + 1):
        fill = PatternFill("solid", fgColor=surface_color if row_idx % 2 == 0 else light_green)
        for cell in ws[row_idx]:
            cell.fill = fill
            cell.font = Font(name="Arial", size=10, color=text_color)
            cell.alignment = Alignment(horizontal="right", vertical="center")
            cell.border = Border(bottom=thin)
        ws.row_dimensions[row_idx].height = 23

    widths = [34,18,30,18,18,26,15,16,16,14,15,14,20,24]
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    ws.auto_filter.ref = ws.dimensions
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.oddHeader.center.text = "DS — إدارة الحلول الرقمية ونجاح العملاء"
    ws.oddHeader.center.size = 12
    ws.oddHeader.center.font = "Arial,Bold"
    ws.oddFooter.left.text = f"تاريخ التصدير: {date.today().isoformat()}"

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)
    return send_file(
        output,
        as_attachment=True,
        download_name="odoo_clients_report.xlsx" if customer_type == "ODOO" else "subscriptions_report.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


@app.get("/export/subscriptions.pdf")
@login_required
@require_permission("clients.export")
def export_subscriptions_pdf():
    if not get_bool_setting("pdf_export_enabled", True):
        abort(403)
    q = request.args.get("q", "").strip()
    product = request.args.get("product", "").strip()
    state = request.args.get("state", "").strip()
    owner = request.args.get("owner", "").strip()
    customer_type = (request.args.get("customer_type") or "RASD").strip().upper()
    rows = _subscription_export_rows(q, product, state, owner, customer_type)

    def esc(value):
        if value is None:
            return ""
        return html_lib.escape(str(value))

    browser = _report_browser_executable()
    if not browser:
        flash("تعذر العثور على Google Chrome أو Microsoft Edge لإنشاء ملف PDF.", "error")
        return redirect(url_for("odoo_clients" if customer_type == "ODOO" else "subscriptions", q=q, product=product, state=state, owner=owner))

    theme = _report_theme_palette()
    c_primary=_hex_css(theme["primary"]);c_primary_dark=_hex_css(theme["primary_dark"]);c_secondary=_hex_css(theme["secondary"])
    c_page=_hex_css(theme["page"]);c_surface=_hex_css(theme["surface"]);c_alt=_hex_css(theme["alt"]);c_text=_hex_css(theme["text"]);c_muted=_hex_css(theme["muted"]);c_line=_hex_css(theme["line"]);c_header=_hex_css(theme["header_text"])

    filter_bits = []
    if q:
        filter_bits.append(f"بحث: {esc(q)}")
    if product:
        filter_bits.append(f"النظام: {esc(product)}")
    if state:
        state_labels = {"active":"نشط", "expiring":f"{get_int_setting('reminder_days', 15)} يوم أو أقل", "expired":"منتهي"}
        filter_bits.append(f"الحالة: {esc(state_labels.get(state, state))}")
    if owner:
        filter_bits.append(f"مسؤول العميل: {esc(owner)}")
    report_title = "تقرير عملاء أودو" if customer_type == "ODOO" else "تقرير العملاء والاشتراكات"
    filter_text = " • ".join(filter_bits) if filter_bits else ("كل عملاء أودو" if customer_type == "ODOO" else "كل العملاء والاشتراكات")

    body_rows = []
    for r in rows:
        if r.get("days_left") is None:
            remaining = "—"
        elif r["days_left"] < 0:
            remaining = f"منتهي منذ {-r['days_left']} يوم"
        else:
            remaining = f"{r['days_left']} يوم"
        contact = esc(r.get("email") or "—")
        if r.get("mobile"):
            contact += f"<br><span class='sub'>{esc(r['mobile'])}</span>"
        body_rows.append(f"""
        <tr>
          <td class="company">{esc(r.get('company_name') or '')}</td>
          <td>{contact}</td>
          <td>{esc(r.get('product') or '—')}</td>
          <td>{esc(r.get('plan') or '—')}</td>
          <td>{esc(r.get('subscription_type') or '—')}</td>
          <td>{esc(r.get('start_date') or '—')}</td>
          <td>{esc(r.get('end_date') or '—')}</td>
          <td>{esc(remaining)}</td>
          <td>{esc(r.get('display_state') or '—')}</td>
          <td>{esc(r.get('employee_count') or 0)}</td>
          <td>{esc(r.get('account_owner') or '—')}</td>
        </tr>""")

    html_doc = f"""<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<title>{report_title}</title>
<style>
@page {{ size: A4 landscape; margin: 10mm; }}
* {{ box-sizing: border-box; }}
body {{ font-family: Tahoma, 'Segoe UI', Arial, sans-serif; direction: rtl; color:{c_text}; background:{c_page}; margin:0; font-size:10px; }}
.report-shell {{ background:{c_surface}; padding:12px; border:1px solid {c_line}; border-radius:12px; }}
.header {{ display:flex; justify-content:space-between; align-items:flex-start; background:{c_primary_dark}; color:{c_header}; border-bottom:4px solid {c_secondary}; padding:12px 14px; margin:-12px -12px 12px; border-radius:11px 11px 0 0; }}
h1 {{ color:{c_header}; font-size:22px; margin:0 0 5px; }}
.meta {{ color:{c_header}; opacity:.86; font-size:10px; line-height:1.7; }}
.badge {{ display:inline-block; background:{c_secondary}; color:#fff; border:1px solid {c_secondary}; padding:5px 9px; border-radius:999px; font-weight:700; }}
table {{ width:100%; border-collapse:collapse; table-layout:fixed; }}
thead {{ display:table-header-group; }}
th {{ background:{c_primary}; color:{c_header}; font-weight:700; padding:7px 5px; border:1px solid {c_primary_dark}; font-size:9px; }}
td {{ padding:6px 5px; border:1px solid {c_line}; vertical-align:middle; word-wrap:break-word; color:{c_text}; }}
tbody tr:nth-child(even) {{ background:{c_alt}; }}
.company {{ font-weight:700; }}
.sub {{ color:{c_muted}; font-size:8px; }}
.footer {{ margin-top:10px; color:{c_muted}; font-size:9px; text-align:left; }}
</style>
</head>
<body>
<div class="report-shell">
<div class="header">
  <div>
    <h1>{report_title}</h1>
    <div class="meta">{filter_text}<br>تاريخ التصدير: {date.today().isoformat()} • عدد النتائج: {len(rows)}</div>
  </div>
  <div><b>إدارة الحلول الرقمية ونجاح العملاء</b></div>
</div>
<table>
<thead><tr>
<th style="width:16%">العميل</th><th style="width:15%">البريد / الجوال</th><th style="width:8%">النظام</th>
<th style="width:11%">الباقة</th><th style="width:7%">النوع</th><th style="width:8%">البداية</th>
<th style="width:8%">النهاية</th><th style="width:8%">المتبقي</th><th style="width:7%">الحالة</th>
<th style="width:5%">الموظفون</th><th style="width:7%">المسؤول</th>
</tr></thead>
<tbody>{''.join(body_rows)}</tbody>
</table>
<div class="footer">تم إنشاء التقرير من النظام بتاريخ {date.today().isoformat()}</div>
</div>
</body></html>"""

    back = url_for("odoo_clients" if customer_type == "ODOO" else "subscriptions", q=q, product=product, state=state, owner=owner)
    try:
        pdf_bytes = qsvc.html_to_pdf(html_doc, browser, timeout=120)
    except subprocess.TimeoutExpired:
        flash("استغرق إنشاء PDF وقتًا أطول من المتوقع. جرّب تصفية النتائج أولًا ثم التصدير.", "error")
        return redirect(back)
    except qsvc.PdfBusyError as exc:
        flash(str(exc), "error")
        return redirect(back)
    except Exception as exc:
        print("PDF export error:", exc)
        flash("تعذر إنشاء ملف PDF. جرّب مرة أخرى أو استخدم تصدير Excel.", "error")
        return redirect(back)
    return send_file(
        io.BytesIO(pdf_bytes),
        as_attachment=True,
        download_name="odoo_clients_report.pdf" if customer_type == "ODOO" else "subscriptions_report.pdf",
        mimetype="application/pdf",
    )


@app.get("/export/subscriptions.csv")
@login_required
@require_permission("clients.export")
def export_subscriptions():
    customer_type = (request.args.get("customer_type") or "RASD").strip().upper()
    owner = request.args.get("owner", "").strip()
    rows = _subscription_export_rows(request.args.get("q", "").strip(), request.args.get("product", "").strip(), request.args.get("state", "").strip(), owner, customer_type)
    out_csv = io.StringIO()
    writer = csv.writer(out_csv)
    writer.writerow(["اسم المنشأة","السجل التجاري","البريد","الجوال","عدد الموظفين","مسؤول العميل","النظام","الباقة","النوع","الحالة","بداية الاشتراك","نهاية الاشتراك"])
    for r in rows:
        writer.writerow([r["company_name"],r["commercial_registration"],r["email"],r["mobile"],r["employee_count"],r["account_owner"],r["product"],r["plan"],r["subscription_type"],r["display_state"],r["start_date"],r["end_date"]])
    return Response("\ufeff" + out_csv.getvalue(), mimetype="text/csv; charset=utf-8", headers={"Content-Disposition":"attachment; filename=subscriptions.csv"})
