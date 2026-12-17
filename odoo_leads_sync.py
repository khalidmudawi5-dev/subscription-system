"""مزامنة الفرص (Leads) من Odoo CRM الخارجي إلى جدول dbo.Leads المحلي.

يتبع نفس نمط notification_service.py (قراءة الإعدادات من dbo.AppSettings، حلقة
scheduler_loop خفيفة تعمل داخل نفس عملية DS، وعدم إيقاف السيرفر أبدًا بسبب خطأ هنا).
يستخدم xmlrpc.client من المكتبة القياسية في بايثون — نفس طريقة الاتصال الرسمية
بواجهة Odoo الخارجية (External API)، فلا حاجة لتثبيت أي حزمة إضافية.
"""

from __future__ import annotations

import time
import xmlrpc.client

from ds import secret_box
from db import fetchall, fetchone, execute

DEFAULTS = {
    "odoo_leads_enabled": "0",
    "odoo_leads_url": "",
    "odoo_leads_db": "",
    "odoo_leads_username": "",
    "odoo_leads_api_key": "",
    "odoo_leads_sync_interval_minutes": "30",
    "odoo_leads_default_owner": "",
}


def _settings():
    values = dict(DEFAULTS)
    try:
        rows = fetchall("SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings")
        for row in rows:
            if row["k"] in values:
                values[row["k"]] = row["v"] if row["v"] is not None else ""
    except Exception:
        pass
    return secret_box.decrypt_settings(values)


def _bool(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "نعم"}


def _int(value, default, minimum=None, maximum=None):
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    if minimum is not None:
        n = max(minimum, n)
    if maximum is not None:
        n = min(maximum, n)
    return n


def sync_once(force=False):
    """يسحب آخر الفرص (leads/opportunities) من Odoo ويحفظها/يحدثها في dbo.Leads.
    يرجع dict فيه ok/message عشان يظهر كرسالة flash لو تم الاستدعاء يدويًا من الإعدادات."""
    cfg = _settings()
    enabled = _bool(cfg.get("odoo_leads_enabled"))
    if not enabled and not force:
        return {"ok": False, "message": "التكامل مع Odoo CRM غير مفعّل من الإعدادات."}

    url = (cfg.get("odoo_leads_url") or "").strip().rstrip("/")
    db = (cfg.get("odoo_leads_db") or "").strip()
    username = (cfg.get("odoo_leads_username") or "").strip()
    api_key = (cfg.get("odoo_leads_api_key") or "").strip()
    if not (url and db and username and api_key):
        return {"ok": False, "message": "بيانات الاتصال بـ Odoo غير مكتملة (الرابط / قاعدة البيانات / اسم المستخدم / مفتاح API)."}

    try:
        common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common")
        uid = common.authenticate(db, username, api_key, {})
        if not uid:
            return {"ok": False, "message": "فشل تسجيل الدخول إلى Odoo — تحقق من الرابط وقاعدة البيانات واسم المستخدم ومفتاح API."}
        models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object")
        domain = [["type", "in", ["lead", "opportunity"]], ["active", "=", True]]
        fields = ["id", "name", "partner_name", "contact_name", "email_from", "phone", "mobile", "description", "create_date"]
        records = models.execute_kw(
            db, uid, api_key, "crm.lead", "search_read",
            [domain], {"fields": fields, "limit": 200, "order": "create_date desc"},
        )
    except Exception as exc:
        return {"ok": False, "message": f"تعذر الاتصال بـ Odoo: {type(exc).__name__}: {exc}"}

    default_owner = (cfg.get("odoo_leads_default_owner") or "").strip() or None
    created = 0
    updated = 0
    for rec in records:
        source_ref = f"odoo:{rec.get('id')}"
        company_name = (rec.get("partner_name") or rec.get("name") or "بدون اسم").strip() or "بدون اسم"
        contact_name = (rec.get("contact_name") or "").strip() or None
        email = (rec.get("email_from") or "").strip() or None
        mobile = (rec.get("mobile") or rec.get("phone") or "").strip() or None
        notes = (rec.get("description") or "").strip() or None
        # description من Odoo قد تأتي كـ HTML بسيط أو False
        if notes and notes.lower() == "false":
            notes = None

        existing = fetchone("SELECT Id AS id FROM dbo.Leads WHERE SourceReference=?", (source_ref,))
        if existing:
            execute("""
                UPDATE dbo.Leads
                SET CompanyName=?,ContactName=?,Email=?,Mobile=?,Notes=?,UpdatedAt=SYSDATETIME()
                WHERE Id=?
            """, (company_name, contact_name, email, mobile, notes, existing["id"]))
            updated += 1
        else:
            execute("""
                INSERT INTO dbo.Leads(CompanyName,ContactName,Email,Mobile,Source,SourceReference,Status,Owner,Notes)
                VALUES(?,?,?,?,N'Odoo CRM',?,N'جديدة',?,?)
            """, (company_name, contact_name, email, mobile, source_ref, default_owner, notes))
            created += 1

    return {"ok": True, "message": f"تمت المزامنة مع Odoo بنجاح: {created} فرصة جديدة، {updated} فرصة محدّثة.", "created": created, "updated": updated}


def scheduler_loop():
    """حلقة خفيفة تعمل داخل عملية DS نفسها (نفس نمط notification_service.scheduler_loop).

    تفحص كل 30 ثانية فقط (بدون أي طلب فعلي لـ Odoo) هل حان وقت المزامنة، بدل
    النوم لمدة "فترة المزامنة" كاملة بعد كل مزامنة. لو نامت الحلقة مثلاً 30
    دقيقة ثم غيّر المستخدم الفترة إلى 5 دقائق من الإعدادات، كانت النسخة القديمة
    تنتظر حتى تنتهي الـ30 دقيقة القديمة قبل ما تلاحظ التغيير. الطريقة الحالية
    تعيد قراءة الإعدادات (والتفعيل/التعطيل) كل 30 ثانية، فأي تغيير في الفترة أو
    التفعيل ينعكس خلال نصف دقيقة كحد أقصى.
    """
    last_sync_at = 0.0
    while True:
        try:
            cfg = _settings()
            enabled = _bool(cfg.get("odoo_leads_enabled"))
            interval_minutes = _int(cfg.get("odoo_leads_sync_interval_minutes"), 30, 5, 1440)
            now = time.time()
            if enabled and (now - last_sync_at) >= interval_minutes * 60:
                sync_once(force=False)
                last_sync_at = time.time()
        except Exception:
            # لا يجب لأي خطأ هنا أن يوقف سيرفر DS.
            pass
        time.sleep(30)
