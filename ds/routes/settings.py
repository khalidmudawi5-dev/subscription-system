"""إعدادات النظام والمدن ومفتاح الـ Webhook."""
import secrets
from datetime import date
from urllib.parse import quote

from flask import Response, abort, flash, redirect, render_template, request, url_for

from db import execute, fetchall, fetchone
from notification_service import run_auto_reminders
from odoo_leads_sync import sync_once as sync_odoo_leads_once
from ds.common import _maintenance_status, get_cities
from ds.rbac import has_permission
from ds.reminders import parse_reminder_stages
from ds.security import audit, current_user, login_required, require_permission
from ds.settings_store import (
    DEFAULT_SETTINGS, get_account_owner_options, get_account_owner_usage, get_setting, save_setting,
    system_settings,
)
from ds.web import app


def get_city_usage():
    rows = fetchall("""
        SELECT c.Id AS id,
               (SELECT COUNT(*) FROM dbo.Clients WHERE CityId=c.Id) +
               (SELECT COUNT(*) FROM dbo.Leads WHERE CityId=c.Id) AS c
        FROM dbo.Cities c
    """)
    return {row["id"]: row["c"] for row in rows}


# قائمة مرجعية بأشهر مدن المملكة — تُستخدم فقط لتسهيل الاختيار عند إضافة مدينة جديدة
# في الإعدادات، ولا تُخزَّن في قاعدة البيانات إلا بعد اختيارها فعليًا وحفظها.
KSA_MAJOR_CITIES = [
    "الرياض", "جدة", "مكة المكرمة", "المدينة المنورة", "الدمام", "الخبر", "الظهران",
    "الأحساء", "القطيف", "الجبيل", "الطائف", "تبوك", "بريدة", "عنيزة", "حائل",
    "نجران", "جازان", "أبها", "خميس مشيط", "ينبع", "عرعر", "سكاكا", "الباحة",
    "بيشة", "القريات", "رفحاء", "وادي الدواسر", "محايل عسير", "رابغ", "الخرج",
    "حفر الباطن", "القنفذة", "الليث", "الزلفي", "المجمعة", "شقراء", "الدوادمي",
    "الأفلاج", "بقيق", "رأس تنورة", "النعيرية", "طريف", "الوجه", "ضباء", "أملج",
    "بدر", "خيبر", "العلا", "صبيا", "أبو عريش", "صامطة", "الدرب", "شرورة", "الطوال",
]


@app.post("/settings/run-auto-reminders")
@login_required
@require_permission("settings.edit")
def run_auto_reminders_now():
    try:
        result = run_auto_reminders(force=True)
        flash(
            f"تم فحص {result.get('checked', 0)} اشتراك. تم الإرسال: {result.get('sent', 0)}، "
            f"فشل: {result.get('failed', 0)}، تم التجاوز: {result.get('skipped', 0)}.",
            "success" if result.get("failed", 0) == 0 else "warning",
        )
        audit("تشغيل فحص التذكيرات التلقائية يدويًا", "reminders", None, str(result))
    except Exception as exc:
        flash(f"تعذر تشغيل فحص التذكيرات: {exc}", "error")
    return redirect(url_for("settings", tab="auto_reminders"))


@app.post("/settings/run-odoo-leads-sync")
@login_required
@require_permission("settings.manage_integrations")
def run_odoo_leads_sync_now():
    try:
        result = sync_odoo_leads_once(force=True)
        flash(result.get("message", "تمت المحاولة."), "success" if result.get("ok") else "error")
        audit("تشغيل مزامنة فرص Odoo يدويًا", "leads", None, str(result))
    except Exception as exc:
        flash(f"تعذر تشغيل المزامنة مع Odoo: {exc}", "error")
    return redirect(url_for("settings", tab="odoo_leads"))


@app.post("/settings/send-report-now")
@login_required
@require_permission("settings.edit")
def send_scheduled_report_now():
    """إرسال التقرير الدوري الآن (للتجربة) للمستلمين المحددين، عن الفترة الحالية."""
    import report_service
    cfg = dict(system_settings())
    frequency = "monthly" if cfg.get("scheduled_report_frequency") == "monthly" else "weekly"
    try:
        ok, msg = report_service.send(cfg, report_service.period_for(frequency, date.today()))
    except Exception as exc:
        ok, msg = False, f"تعذر إرسال التقرير: {type(exc).__name__}: {exc}"
    audit("إرسال التقرير الدوري يدويًا", "settings", None, msg)
    flash(msg, "success" if ok else "error")
    return redirect(url_for("settings", tab="export"))


SETTINGS_SECTIONS = {
    "general": {
        "fields": ["system_name", "organization_name", "support_email", "default_country_code", "page_size", "footer_text",
                   "require_2fa_admins", "session_idle_minutes"],
        "toggles": [],
        "secrets": [],
    },
    "appearance": {
        "fields": ["ui_theme", "accent_color"],
        "toggles": ["national_theme_enabled", "national_chip_enabled", "odoo_enabled", "show_hijri_dates"],
        "secrets": [],
    },
    "reminders": {
        "fields": ["reminder_days", "support_reminder_days",
                   "sla_response_critical", "sla_response_high", "sla_response_medium", "sla_response_low",
                   "sla_resolve_critical", "sla_resolve_high", "sla_resolve_medium", "sla_resolve_low",
                   "sla_alert_email", "support_reminder_stages", "survey_valid_days"],
        "toggles": ["whatsapp_enabled", "email_enabled", "sla_alerts_enabled",
                    "support_auto_reminders_enabled", "support_reminder_email", "support_reminder_whatsapp",
                    "support_reminder_notify_team", "csat_auto_send"],
        "secrets": [],
    },
    "auto_reminders": {
        "fields": [
            "auto_reminder_days", "auto_reminder_hour",
            "smtp_host", "smtp_port", "smtp_username", "smtp_sender_email", "smtp_sender_name", "smtp_security", "smtp_reply_to",
            "smtp_auth_mode", "smtp_oauth_tenant_id", "smtp_oauth_client_id",
            "broadcast_support_phone", "broadcast_whatsapp",
            "whatsapp_phone_number_id", "whatsapp_template_name", "whatsapp_broadcast_template_name",
            "whatsapp_template_language", "whatsapp_graph_version",
        ],
        "toggles": ["auto_reminders_enabled", "auto_whatsapp_enabled", "auto_email_enabled"],
        "secrets": ["smtp_password", "smtp_oauth_client_secret", "whatsapp_access_token"],
    },
    "odoo_leads": {
        "fields": ["odoo_leads_url", "odoo_leads_db", "odoo_leads_username", "odoo_leads_sync_interval_minutes", "odoo_leads_default_owner",
                   "odoo_sales_tax_id"],
        "toggles": ["odoo_leads_enabled", "odoo_invoices_sync_enabled"],
        "secrets": ["odoo_leads_api_key"],
    },
    "webhook": {
        "fields": [],
        "toggles": ["webhook_api_enabled", "webhook_require_signature"],
        "secrets": [],
    },
    "export": {
        "fields": ["scheduled_report_frequency", "scheduled_report_weekday", "scheduled_report_hour",
                   "scheduled_report_recipients"],
        "toggles": ["excel_export_enabled", "pdf_export_enabled", "scheduled_report_enabled"],
        "secrets": [],
    },
    "quotes": {
        "fields": [
            "quote_company_name", "quote_cr", "quote_vat_number", "quote_address", "quote_phone",
            "quote_email", "quote_website", "quote_bank_name", "quote_bank_account_name",
            "quote_bank_account_no", "quote_bank_iban", "quote_default_package", "quote_default_price",
            "quote_vat_rate", "quote_validity_days", "quote_public_base_url", "quote_terms",
            "quote_email_cc", "quote_email_signature",
            "quote_social_linkedin", "quote_social_facebook", "quote_social_twitter",
            "invoice_amounts_include_vat", "auto_renewal_quotes_enabled", "auto_renewal_quotes_days",
        ],
        "toggles": [],
        "secrets": [],
    },
    "modules": {
        "fields": [],
        "toggles": ["support_module_enabled", "portal_enabled"],
        "secrets": [],
    },
}


SETTINGS_NUMERIC_RANGES = {
    "reminder_days": (1, 365), "support_reminder_days": (1, 365), "page_size": (10, 100),
    "auto_reminder_hour": (0, 23), "smtp_port": (1, 65535),
    "odoo_leads_sync_interval_minutes": (5, 1440),
    "quote_vat_rate": (0, 100), "quote_validity_days": (1, 365), "auto_renewal_quotes_days": (1, 180),
    "session_idle_minutes": (0, 1440),
    "survey_valid_days": (1, 365),
    "scheduled_report_weekday": (0, 6), "scheduled_report_hour": (0, 23),
    **{f"sla_{metric}_{level}": (1, 2160) for metric in ("response", "resolve")
       for level in ("critical", "high", "medium", "low")},
}


@app.route("/settings", methods=["GET", "POST"])
@login_required
@require_permission("settings.view")
def settings():
    if request.method == "POST":
        if not has_permission(current_user(), "settings.edit"):
            abort(403)
        # كل قسم من صفحة الإعدادات له نموذج (form) مستقل يُحفظ بمفرده، فيصل حقل
        # section يحدد أي قسم تم حفظه — ولا نلمس أي مفتاح إعداد خارج هذا القسم.
        section = (request.form.get("section") or "").strip()

        def _parse_owner_names(raw):
            names = []
            seen = set()
            for raw_name in raw.replace("،", ",").split(","):
                name = raw_name.strip()
                key = name.casefold()
                if name and key not in seen:
                    seen.add(key)
                    names.append(name)
            return names

        if section == "owners":
            # Account-owner deletion is protected server-side. An owner linked to any
            # customer cannot be removed until those customers are reassigned/unassigned.
            # عملاء رصد وعملاء أودو لكل منهما قائمة مسؤولين مستقلة، فالتحقق يتم لكل قائمة على حدة.
            # حقل مسؤولي عملاء أودو يظهر فقط لما "قائمة عملاء أودو" مفعّلة، فإذا كانت مخفية
            # لا يصل الحقل أصلًا ضمن POST — ويجب عدم مسح القائمة المحفوظة في هذه الحالة.
            odoo_pool_submitted = "account_owner_pool_odoo" in request.form
            submitted_owner_names = _parse_owner_names(request.form.get("account_owner_pool", ""))
            submitted_owner_names_odoo = _parse_owner_names(request.form.get("account_owner_pool_odoo", ""))
            submitted_owner_keys = {name.casefold() for name in submitted_owner_names}
            submitted_owner_keys_odoo = {name.casefold() for name in submitted_owner_names_odoo}

            owner_usage_now = get_account_owner_usage("RASD")
            owner_usage_now_odoo = get_account_owner_usage("ODOO") if odoo_pool_submitted else {}
            blocked_removals = [(name, count) for name, count in owner_usage_now.items()
                                if count > 0 and name.casefold() not in submitted_owner_keys]
            blocked_removals_odoo = [(name, count) for name, count in owner_usage_now_odoo.items()
                                if count > 0 and name.casefold() not in submitted_owner_keys_odoo]
            if blocked_removals or blocked_removals_odoo:
                messages = []
                if blocked_removals:
                    details = "، ".join(f"{name} ({count} عميل)" for name, count in blocked_removals[:6])
                    if len(blocked_removals) > 6:
                        details += " ..."
                    messages.append(f"عملاء رصد: {details}")
                if blocked_removals_odoo:
                    details = "، ".join(f"{name} ({count} عميل)" for name, count in blocked_removals_odoo[:6])
                    if len(blocked_removals_odoo) > 6:
                        details += " ..."
                    messages.append(f"عملاء أودو: {details}")
                flash("لا يمكن حذف مسؤول عميل ما دام مرتبطًا بعملاء: " + " | ".join(messages) + ". غيّر مسؤول هؤلاء العملاء أولًا ثم احذفه من الإعدادات.", "error")
                return redirect(url_for("settings", tab="owners"))

            save_setting("default_owner", request.form.get("default_owner", "").strip())
            save_setting("account_owner_pool", ",".join(submitted_owner_names))
            if odoo_pool_submitted:
                save_setting("default_owner_odoo", request.form.get("default_owner_odoo", "").strip())
                save_setting("account_owner_pool_odoo", ",".join(submitted_owner_names_odoo))
            audit("تعديل إعدادات النظام", "settings", None, current_user()["email"])
            flash("تم حفظ إعدادات النظام.", "success")
            return redirect(url_for("settings", tab="owners"))

        section_cfg = SETTINGS_SECTIONS.get(section)
        if not section_cfg:
            flash("قسم إعدادات غير معروف.", "error")
            return redirect(url_for("settings"))

        for key in section_cfg["fields"]:
            value = request.form.get(key, "").strip()
            if key in ("auto_reminder_days", "support_reminder_stages"):
                # مراحل التذكير: "30,14,7,1" — رقم واحد يبقى مقبولًا كما كان
                stages = parse_reminder_stages(value, default=())
                value = ",".join(str(d) for d in stages) or DEFAULT_SETTINGS[key]
            elif key in SETTINGS_NUMERIC_RANGES:
                min_value, max_value = SETTINGS_NUMERIC_RANGES[key]
                try:
                    value = str(max(min_value, min(max_value, int(value or DEFAULT_SETTINGS[key]))))
                except ValueError:
                    value = DEFAULT_SETTINGS[key]
            elif key == "ui_theme" and value not in {"saudi_beige","emerald_clean","executive_blue","midnight","national_95","stc_digital","ds_pro_2026"}:
                value = DEFAULT_SETTINGS[key]
            elif key == "accent_color" and value not in {"green","gold","blue","teal","purple"}:
                value = DEFAULT_SETTINGS[key]
            elif key == "scheduled_report_frequency" and value not in {"weekly", "monthly"}:
                value = DEFAULT_SETTINGS[key]
            save_setting(key, value)
        # Secret values are only replaced when the admin enters a new value.
        for secret_key in section_cfg["secrets"]:
            secret_value = request.form.get(secret_key, "")
            if secret_value:
                save_setting(secret_key, secret_value.strip())
        for key in section_cfg["toggles"]:
            save_setting(key, "1" if request.form.get(key) == "1" else "0")
        audit("تعديل إعدادات النظام", "settings", None, current_user()["email"])
        flash("تم حفظ إعدادات النظام.", "success")
        return redirect(url_for("settings", tab=section))

    if not get_setting("webhook_api_key"):
        save_setting("webhook_api_key", secrets.token_hex(24))

    active_tab = request.args.get("tab", "general")
    reminder_logs = fetchall("""
        SELECT TOP 20 r.Id AS id,r.Channel AS channel,r.TriggerType AS trigger_type,
               r.Status AS status,r.Recipient AS recipient,r.AttemptCount AS attempt_count,
               CONVERT(varchar(16), r.LastAttemptAt, 120) AS last_attempt_at,
               CONVERT(varchar(16), r.SentAt, 120) AS sent_at,r.ProviderResponse AS provider_response,
               c.CompanyName AS company_name,s.Product AS product,s.EndDate AS end_date
        FROM dbo.ReminderDispatchLog r
        INNER JOIN dbo.Clients c ON c.Id=r.ClientId
        INNER JOIN dbo.Subscriptions s ON s.Id=r.SubscriptionId
        ORDER BY r.Id DESC
    """)
    return render_template("settings.html", settings=system_settings(), active_tab=active_tab,
                           maintenance_status=_maintenance_status(), reminder_logs=reminder_logs,
                           owner_options=get_account_owner_options("RASD"), owner_usage=get_account_owner_usage("RASD"),
                           owner_options_odoo=get_account_owner_options("ODOO"), owner_usage_odoo=get_account_owner_usage("ODOO"),
                           owner_options_all=get_account_owner_options("ALL"), cities=get_cities(),
                           city_usage=get_city_usage(), ksa_cities=KSA_MAJOR_CITIES)


def _cities_fragment_response(toast_message=None, toast_category="success"):
    html = render_template(
        "_cities_panel_body.html",
        cities=get_cities(), city_usage=get_city_usage(), ksa_cities=KSA_MAJOR_CITIES,
    )
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


@app.post("/settings/cities/add")
@login_required
@require_permission("settings.edit")
def city_add():
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    name = (request.form.get("name") or "").strip()
    if not name:
        if is_ajax:
            return _cities_fragment_response("اكتب اسم المدينة.", "error")
        flash("اكتب اسم المدينة.", "error")
        return redirect(url_for("settings", tab="cities"))
    existing = fetchone("SELECT Id AS id FROM dbo.Cities WHERE Name=?", (name,))
    if existing:
        if is_ajax:
            return _cities_fragment_response("هذه المدينة مضافة بالفعل.", "error")
        flash("هذه المدينة مضافة بالفعل.", "error")
        return redirect(url_for("settings", tab="cities"))
    execute("INSERT INTO dbo.Cities(Name) VALUES(?)", (name,))
    audit("إضافة مدينة", "city", None, name)
    if is_ajax:
        return _cities_fragment_response("تمت إضافة المدينة.", "success")
    flash("تمت إضافة المدينة.", "success")
    return redirect(url_for("settings", tab="cities"))


@app.post("/settings/cities/<int:city_id>/delete")
@login_required
@require_permission("settings.edit")
def city_delete(city_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    city = fetchone("SELECT Id AS id, Name AS name FROM dbo.Cities WHERE Id=?", (city_id,))
    if not city:
        abort(404)
    in_use = fetchone(
        "SELECT (SELECT COUNT(*) FROM dbo.Clients WHERE CityId=?) + (SELECT COUNT(*) FROM dbo.Leads WHERE CityId=?) AS c",
        (city_id, city_id),
    )
    if in_use and in_use["c"] > 0:
        message = f"لا يمكن حذف مدينة \"{city['name']}\" لأنها مستخدمة في عملاء أو فرص حاليًا."
        if is_ajax:
            return _cities_fragment_response(message, "error")
        flash(message, "error")
        return redirect(url_for("settings", tab="cities"))
    execute("DELETE FROM dbo.Cities WHERE Id=?", (city_id,))
    audit("حذف مدينة", "city", city_id, city["name"])
    if is_ajax:
        return _cities_fragment_response("تم حذف المدينة.", "success")
    flash("تم حذف المدينة.", "success")
    return redirect(url_for("settings", tab="cities"))


@app.post("/settings/webhook-key/regenerate")
@login_required
@require_permission("settings.manage_integrations")
def webhook_key_regenerate():
    new_key = secrets.token_hex(24)
    save_setting("webhook_api_key", new_key)
    audit("توليد مفتاح API جديد لربط الاشتراكات", "settings", None, current_user()["email"])
    flash("تم توليد مفتاح API جديد. حدّث الأنظمة المرتبطة بالمفتاح الجديد.", "success")
    return redirect(url_for("settings", tab="webhook"))
