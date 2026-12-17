"""إعدادات النظام المحفوظة في dbo.AppSettings، وقوائم مسؤولي الحسابات."""
import random

from flask import g

from db import execute, fetchall
from ds import secret_box


def support_module_enabled():
    return get_setting("support_module_enabled", "0") == "1"


DEFAULT_SETTINGS = {
    "system_name": "إدارة الاشتراكات",
    "organization_name": "",
    "reminder_days": "15",
    "support_reminder_days": "15",
    "page_size": "20",
    "default_owner": "",
    "default_owner_odoo": "",
    "whatsapp_enabled": "1",
    "email_enabled": "1",
    "excel_export_enabled": "1",
    "pdf_export_enabled": "1",
    "national_theme_enabled": "1",
    "national_chip_enabled": "1",
    # عرض التاريخ الهجري (أم القرى) تحت التواريخ الميلادية في الصفحات
    "show_hijri_dates": "1",
    "odoo_enabled": "1",
    "support_email": "",
    "default_country_code": "966",
    "footer_text": "",
    "ui_theme": "saudi_beige",
    "accent_color": "green",
    "account_owner_pool": "خالد,الهنوف,نورهان,عبدالله",
    "account_owner_pool_odoo": "",
    "auto_reminders_enabled": "0",
    "auto_reminder_days": "1",
    "auto_reminder_hour": "9",
    "auto_whatsapp_enabled": "0",
    "auto_email_enabled": "0",
    "smtp_host": "",
    "smtp_port": "587",
    "smtp_username": "",
    "smtp_password": "",
    "smtp_sender_email": "",
    "smtp_sender_name": "إدارة الحلول الرقمية ونجاح العملاء",
    "smtp_security": "tls",
    "smtp_reply_to": "",
    "smtp_auth_mode": "password",
    "smtp_oauth_tenant_id": "",
    "smtp_oauth_client_id": "",
    "smtp_oauth_client_secret": "",
    # أرقام التواصل في بريد إشعارات المشتركين (صندوق "للاستفسار والدعم الفني")
    "broadcast_support_phone": "920032894",
    "broadcast_whatsapp": "",
    "odoo_leads_enabled": "0",
    "odoo_leads_url": "",
    "odoo_leads_db": "",
    "odoo_leads_username": "",
    "odoo_leads_api_key": "",
    "odoo_leads_sync_interval_minutes": "30",
    "odoo_leads_default_owner": "",
    # إرسال الفواتير لمحاسبة Odoo (نفس بيانات الاتصال أعلاه)
    "odoo_invoices_sync_enabled": "0",
    "odoo_sales_tax_id": "",
    "whatsapp_phone_number_id": "",
    "whatsapp_access_token": "",
    "whatsapp_template_name": "",
    "whatsapp_broadcast_template_name": "",
    "whatsapp_template_language": "ar",
    "whatsapp_graph_version": "v23.0",
    "webhook_api_enabled": "0",
    "webhook_api_key": "",
    # توقيع HMAC إلزامي لطلبات الـ Webhook (X-DS-Timestamp + X-DS-Signature)
    "webhook_require_signature": "0",
    "support_module_enabled": "0",
    # عروض الأسعار — بيانات الشركة والحساب البنكي والقيم الافتراضية (قابلة للتعديل من الإعدادات)
    "quote_company_name": "شركة عالم النظم والبرامج",
    "quote_cr": "1010248228",
    "quote_vat_number": "301061787100003",
    "quote_address": "Riyadh - Al Qasim",
    "quote_phone": "+966 92 000 8656",
    "quote_email": "info@worldofss.com",
    "quote_website": "www.worldofss.com",
    "quote_bank_name": "مصرف الراجحي",
    "quote_bank_account_name": "شركة عالم النظم والبرامج",
    "quote_bank_account_no": "599000010006084544776",
    "quote_bank_iban": "SA6780000599608014544776",
    "quote_default_package": "الباقة المخصصة",
    "quote_default_price": "100",
    "quote_vat_rate": "15",
    # الفواتير: هل مبلغ الدفع الوارد من رصد التواجد شامل الضريبة؟ (1 = نعم، تُستخرج الضريبة منه)
    "invoice_amounts_include_vat": "1",
    # الأمان: إلزام حسابات مدير النظام بالتحقق الثنائي (2FA)
    "require_2fa_admins": "0",
    # خروج تلقائي بعد عدد دقائق بدون نشاط (0 = بدون حد). الافتراضي 8 ساعات = يوم عمل.
    "session_idle_minutes": "480",
    # مسار التجديد: إنشاء عرض تجديد (مسودة) تلقائيًا قبل انتهاء اشتراك رصد التواجد بعدد الأيام المحدد
    "auto_renewal_quotes_enabled": "0",
    "auto_renewal_quotes_days": "30",
    # SLA تذاكر الدعم: أهداف أول رد والحل بالساعات لكل أولوية، وتنبيه بالبريد عند التجاوز
    "sla_response_critical": "1", "sla_response_high": "4", "sla_response_medium": "8", "sla_response_low": "24",
    "sla_resolve_critical": "8", "sla_resolve_high": "24", "sla_resolve_medium": "72", "sla_resolve_low": "168",
    "sla_alerts_enabled": "0",
    "sla_alert_email": "",
    # تذكير العملاء بقرب انتهاء الدعم الفني (مراحل بالأيام، القنوات، ونسخة ملخصة لفريق الدعم)
    "support_auto_reminders_enabled": "0",
    "support_reminder_stages": "30,7",
    "support_reminder_email": "1",
    "support_reminder_whatsapp": "0",
    "support_reminder_notify_team": "1",
    # رضا العملاء: إرسال استبيان CSAT تلقائيًا عند إغلاق طلب الدعم، ومدة صلاحية رابط الاستبيان
    "csat_auto_send": "0",
    # بوابة العملاء (/portal): دخول العميل برابط لمرة واحدة على بريده المسجّل
    "portal_enabled": "0",
    # التقرير الدوري بالبريد للإدارة (أسبوعي: يوم الأسبوع 0=الاثنين ... 6=الأحد، أو شهري: يوم 1)
    "scheduled_report_enabled": "0",
    "scheduled_report_frequency": "weekly",
    "scheduled_report_weekday": "6",
    "scheduled_report_hour": "8",
    "scheduled_report_recipients": "",
    "scheduled_report_last_key": "",
    "survey_valid_days": "30",
    "quote_validity_days": "30",
    "quote_public_base_url": "",
    # رسالة البريد: عناوين تُضاف نسخة (CC) لكل عرض سعر، وتوقيع أسفل القالب (كل سطر = سطر)
    "quote_email_cc": "",
    "quote_social_linkedin": "",
    "quote_social_facebook": "",
    "quote_social_twitter": "",
    "quote_email_signature": "إدارة الحلول الرقمية ونجاح العملاء | Digital Solutions and Customer Success\nOdoo Customer Partnerships | إدارة شراكات عملاء Odoo\nWorld of system & software | شركة عالم النظم والبرامج\nPhone : 0533760104\nSite: www.worldofss.com",
    "quote_terms": "في حال سداد مبلغ الاشتراك يمكنكم إرسال إيصال الدفع عبر وسائل التواصل المعتمدة.\nالأسعار لا تشمل أي تكاليف مرتبطة بالتكامل مع الأنظمة الخارجية، حيث يتم احتسابها بشكل مستقل ومنفصل.",
}


def system_settings():
    if hasattr(g, "_system_settings"):
        return g._system_settings
    values = dict(DEFAULT_SETTINGS)
    try:
        for row in fetchall("SELECT SettingKey AS setting_key, SettingValue AS setting_value FROM dbo.AppSettings"):
            if row["setting_key"] in values:
                values[row["setting_key"]] = row["setting_value"] if row["setting_value"] is not None else ""
    except Exception:
        pass
    secret_box.decrypt_settings(values)
    g._system_settings = values
    return values


def get_setting(key, default=None):
    return system_settings().get(key, DEFAULT_SETTINGS.get(key, default))


def get_int_setting(key, default):
    try:
        return max(1, int(get_setting(key, str(default))))
    except (TypeError, ValueError):
        return default


def get_bool_setting(key, default=True):
    raw = str(get_setting(key, "1" if default else "0")).strip().lower()
    return raw in {"1", "true", "yes", "on", "نعم"}


def _owner_pool_setting_key(customer_type="RASD"):
    """RASD/الاشتراكات العادية تستخدم القائمة الأصلية، وعملاء أودو لهم قائمة مستقلة."""
    return "account_owner_pool_odoo" if customer_type == "ODOO" else "account_owner_pool"


def get_owner_pool(customer_type="RASD"):
    if customer_type == "ALL":
        merged = get_owner_pool("RASD") + get_owner_pool("ODOO")
        seen = set()
        result = []
        for name in merged:
            key = name.casefold()
            if key not in seen:
                seen.add(key)
                result.append(name)
        return result
    setting_key = _owner_pool_setting_key(customer_type)
    raw = str(get_setting(setting_key, DEFAULT_SETTINGS.get(setting_key, "")) or "")
    owners = [x.strip() for x in raw.replace("،", ",").split(",") if x.strip()]
    # The saved list is authoritative. An intentionally empty list must stay empty
    # instead of silently restoring the original default names.
    seen = set()
    result = []
    for name in owners:
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            result.append(name)
    return result


def choose_random_owner(customer_type="RASD"):
    owners = get_owner_pool(customer_type)
    return random.choice(owners) if owners else ""


def get_account_owner_options(customer_type="RASD"):
    """Return configured owners first, then any legacy owners already used in data.
    customer_type: "RASD", "ODOO" or "ALL" (merges both pools/both client types)."""
    owners = []
    seen = set()
    for name in get_owner_pool(customer_type):
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            owners.append(name)
    try:
        if customer_type == "ALL":
            rows = fetchall("""
                SELECT DISTINCT AccountOwner AS owner
                FROM dbo.Clients
                WHERE AccountOwner IS NOT NULL AND LTRIM(RTRIM(AccountOwner))<>N''
                ORDER BY AccountOwner
            """)
        else:
            rows = fetchall("""
                SELECT DISTINCT AccountOwner AS owner
                FROM dbo.Clients
                WHERE CustomerType=? AND AccountOwner IS NOT NULL AND LTRIM(RTRIM(AccountOwner))<>N''
                ORDER BY AccountOwner
            """, (customer_type,))
        for row in rows:
            name = str(row.get("owner") or "").strip()
            if name and name.casefold() not in seen:
                seen.add(name.casefold())
                owners.append(name)
    except Exception:
        pass
    return owners


def get_account_owner_usage(customer_type="RASD"):
    """Return {owner_name: number_of_linked_clients} for non-empty account owners.
    customer_type: "RASD", "ODOO" or "ALL" (counts clients of both types)."""
    usage = {}
    try:
        if customer_type == "ALL":
            rows = fetchall("""
                SELECT LTRIM(RTRIM(AccountOwner)) AS owner, COUNT(*) AS clients_count
                FROM dbo.Clients
                WHERE AccountOwner IS NOT NULL AND LTRIM(RTRIM(AccountOwner))<>N''
                GROUP BY LTRIM(RTRIM(AccountOwner))
            """)
        else:
            rows = fetchall("""
                SELECT LTRIM(RTRIM(AccountOwner)) AS owner, COUNT(*) AS clients_count
                FROM dbo.Clients
                WHERE CustomerType=? AND AccountOwner IS NOT NULL AND LTRIM(RTRIM(AccountOwner))<>N''
                GROUP BY LTRIM(RTRIM(AccountOwner))
            """, (customer_type,))
        for row in rows:
            name = str(row.get("owner") or "").strip()
            if name:
                usage[name] = int(row.get("clients_count") or 0)
    except Exception:
        pass
    return usage


def save_setting(key, value):
    execute("""
        MERGE dbo.AppSettings AS target
        USING (SELECT ? AS SettingKey, ? AS SettingValue) AS source
        ON target.SettingKey=source.SettingKey
        WHEN MATCHED THEN UPDATE SET SettingValue=source.SettingValue,UpdatedAt=SYSDATETIME()
        WHEN NOT MATCHED THEN INSERT(SettingKey,SettingValue) VALUES(source.SettingKey,source.SettingValue);
    """, (key, secret_box.protect(key, value)))
    if hasattr(g, "_system_settings"):
        delattr(g, "_system_settings")
