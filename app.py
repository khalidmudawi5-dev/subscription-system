from flask import Flask, render_template, request, redirect, url_for, session, flash, abort, Response, send_file, g, jsonify
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import date, datetime, timedelta
from urllib.parse import quote
import hashlib, io, csv, os, re, secrets, subprocess, shutil, html as html_lib, random, uuid, time, traceback, threading
from pathlib import Path
from openpyxl import load_workbook
from werkzeug.exceptions import HTTPException, InternalServerError
from db import initialize_all, connect, fetchone, fetchall, execute, execute_many, DB_NAME, SQL_SERVER
from notification_service import run_auto_reminders, log_manual_open, send_manual_reminder, send_password_reset_email
from odoo_leads_sync import sync_once as sync_odoo_leads_once
import quote_service as qsvc
import notification_service as nsvc
APP_VERSION = "7.10.0"
BASE_DIR = Path(__file__).resolve().parent
APP_PORT = int(os.getenv("APP_PORT", "5088"))
TASK_NAME = "DS_Production"
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
# فعّل APP_SECURE_COOKIES=1 فقط عندما يُفتح النظام عبر HTTPS (مثل Tailscale Funnel).
# تفعيله مع HTTP محلي يمنع المتصفح من إرسال الجلسة فيتعطل الدخول.
app.config["SESSION_COOKIE_SECURE"] = os.getenv("APP_SECURE_COOKIES", "0") == "1"

# APP_BEHIND_PROXY=1 عند تشغيل النظام خلف IIS/Nginx (رابط الدومين العام): يقرأ عنوان IP
# الحقيقي للمستخدم من X-Forwarded-For والبروتوكول (https) من X-Forwarded-Proto.
# بدونه يظهر كل الزوار كـ 127.0.0.1 فتتعطل حدود الطلبات حسب IP وسجل الأمان.
# لا تفعّله إذا كان النظام يُفتح مباشرة بدون بوابة، وإلا يقدر أي أحد يزوّر عنوانه.
BEHIND_PROXY = os.getenv("APP_BEHIND_PROXY", "0") == "1"
if BEHIND_PROXY:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

# DS_LOCAL_DESKTOP=1 (الافتراضي): النظام يعمل على جهاز المستخدم نفسه، فأزرار Outlook
# والحافظة تفتح البرامج مباشرة على هذا الجهاز. على سيرفر سحابي اجعلها 0: الأزرار تحمّل
# الرسالة (.eml) أو ملف PDF على جهاز المستخدم بدل تشغيل برامج على السيرفر.
LOCAL_DESKTOP = os.getenv("DS_LOCAL_DESKTOP", "1") == "1"

# APP_SETUP_TOKEN: رمز يُطلب في صفحة إنشاء أول مدير (/setup) عند فتحها من جهاز آخر
# غير السيرفر نفسه. بدون الرمز لا تقبل الصفحة إلا الطلبات من 127.0.0.1.
SETUP_TOKEN = (os.getenv("APP_SETUP_TOKEN") or "").strip()
ERROR_LOG_DIR = BASE_DIR / "data" / "logs"
ERROR_LOG_DIR.mkdir(parents=True, exist_ok=True)
ERROR_LOG_PATH = ERROR_LOG_DIR / "ds_errors.log"
SECURITY_LOG_PATH = ERROR_LOG_DIR / "ds_security.log"


def security_log(event, email="", detail=""):
    # سجل أحداث الأمان: محاولات الدخول الفاشلة والقفل. لا يُكتب فيه أي كلمة مرور.
    try:
        ip = request.remote_addr or "-"
    except Exception:
        ip = "-"
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {event} email={email or '-'} ip={ip} {detail}".rstrip()
    try:
        with SECURITY_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


@app.errorhandler(Exception)
def _log_unhandled_error(exc):
    # سجل أي خطأ غير متوقع في ملف دائم (data/logs/ds_errors.log) حتى لو الكونسول
    # ما بيّن شي (مثلاً عند التشغيل المخفي/التلقائي). لا يغيّر الاستجابة اللي يشوفها المستخدم.
    if isinstance(exc, HTTPException):
        return exc
    try:
        with ERROR_LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {request.method} {request.path}\n")
            f.write(traceback.format_exc())
            f.write("\n")
    except Exception:
        pass
    return InternalServerError()
@app.after_request
def _security_headers(resp):
    # nosniff: يمنع المتصفح من تنفيذ ملف مرفوع كـ HTML حتى لو كان نوعه مضللًا.
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if request.path.startswith(("/reset-password/", "/q/")):
        # روابط تحتوي رموزًا سرية: لا تُخزَّن ولا تُرسل في Referer
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


UPLOAD_ROOT = Path(__file__).resolve().parent / "data" / "uploads" / "odoo"
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
ALLOWED_ATTACHMENT_EXTENSIONS = {"pdf", "xlsx", "xls", "png", "jpg", "jpeg", "webp"}
_secret_file = Path(__file__).resolve().parent / "data" / ".secret_key"
if os.getenv("APP_SECRET_KEY"):
    app.secret_key = os.getenv("APP_SECRET_KEY")
elif _secret_file.exists():
    app.secret_key = _secret_file.read_text(encoding="utf-8").strip()
else:
    app.secret_key = secrets.token_hex(32)
    _secret_file.write_text(app.secret_key, encoding="utf-8")
LEAD_STATUSES = ["جديدة", "تم التواصل", "مؤهلة", "تحولت لعميل", "مرفوضة"]
LEAD_SOURCES = ["يدوي", "Meta Ads", "Google Ads", "Odoo CRM", "أخرى"]
LEAD_PERIODS = ["شهري", "سنوي", "باقة مخصصة"]


def get_cities():
    return fetchall("SELECT Id AS id, Name AS name FROM dbo.Cities ORDER BY Name")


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


def support_module_enabled():
    return get_setting("support_module_enabled", "0") == "1"
ROLE_RANK = {"viewer": 1, "staff": 2, "manager": 3, "admin": 4}
ROLE_LABELS = {"viewer": "مشاهدة فقط", "staff": "موظف متابعة", "manager": "مدير", "admin": "مدير النظام"}

# ===========================================================================
# RBAC — الأدوار والصلاحيات (Phase 1 من تطوير CRM)
# ---------------------------------------------------------------------------
# طبقة صلاحيات إضافية فوق الأدوار الحالية (viewer/staff/manager/admin) دون أي
# تغيير على عمود dbo.Users.Role نفسه، وبدون حذف منطق الأدوار القديم — تُخزَّن
# الصلاحيات في جداول (Roles/Permissions/RolePermissions/UserPermissions) بحيث
# يمكن لاحقًا إنشاء أدوار مخصصة والتحكم باستثناءات لكل مستخدم من واجهة الإدارة.
# ===========================================================================

# التبويبات/الوحدات (Modules) — تُستخدم لإظهار/إخفاء التبويب بالكامل من الشريط
# الجانبي ومنع الوصول المباشر عبر الرابط إن لم تكن لدى المستخدم صلاحية view.
MODULES = {
    "clients": "العملاء والاشتراكات",
    "leads": "الفرص",
    "quotes": "عروض الأسعار",
    "odoo_clients": "عملاء أودو",
    "support": "الدعم الفني",
    "reports": "التقارير",
    "settings": "إعدادات النظام",
    "users": "المستخدمون والصلاحيات",
    "requirements": "تقرير المتطلبات",
}

# الصلاحيات على مستوى الإجراء داخل كل وحدة (Action Level)
MODULE_ACTIONS = {
    "clients": [
        ("view", "عرض"), ("create", "إضافة"), ("edit", "تعديل"), ("delete", "حذف"),
        ("export", "تصدير"), ("contact", "تواصل (اتصال/واتساب/إيميل)"), ("assign", "إسناد لمسؤول"),
    ],
    "leads": [
        ("view", "عرض"), ("create", "إضافة"), ("edit", "تعديل"), ("delete", "حذف"),
        ("export", "تصدير"), ("contact", "تواصل"), ("assign", "إسناد لمسؤول"), ("change_status", "تغيير الحالة"),
    ],
    "quotes": [
        ("view", "عرض"), ("create", "إنشاء"), ("edit", "تعديل"), ("delete", "حذف"),
        ("send", "إرسال للعميل (إيميل/واتساب)"),
    ],
    "odoo_clients": [("view", "عرض")],
    "support": [("view", "عرض"), ("create", "إضافة"), ("change_status", "تغيير الحالة / إغلاق")],
    "reports": [("view", "عرض"), ("export", "تصدير")],
    "settings": [
        ("view", "عرض"), ("edit", "تعديل"),
        ("manage_integrations", "إدارة التكاملات (Odoo، الويب هوك...)"),
        ("system_control", "التحكم بالنظام (نسخ احتياطي/إعادة تشغيل/قاعدة البيانات)"),
    ],
    "users": [
        ("view", "عرض"), ("create", "إضافة"), ("edit", "تعديل"), ("delete", "حذف"),
        ("manage_permissions", "إدارة الأدوار والصلاحيات"),
    ],
    "requirements": [
        ("view", "عرض"), ("manage", "إضافة وتعديل وحذف"), ("export", "توليد التقرير"),
    ],
}


def _all_permission_keys():
    return [f"{module}.{action}" for module, actions in MODULE_ACTIONS.items() for action, _label in actions]


# الصلاحيات الافتراضية للأدوار الأساسية — مطابقة تمامًا لما كان يعمل به النظام
# سابقًا عبر require_role، حتى لا يفقد أي مستخدم حالي أي وصول كان يملكه.
_VIEWER_DEFAULT_PERMS = [
    "clients.view", "clients.export",
    "leads.view", "leads.export",
    "quotes.view",
    "odoo_clients.view",
    "support.view",
    "reports.view", "reports.export",
]
_STAFF_DEFAULT_PERMS = _VIEWER_DEFAULT_PERMS + [
    "clients.create", "clients.edit", "clients.contact", "clients.assign",
    "leads.create", "leads.edit", "leads.contact", "leads.assign", "leads.change_status",
    "support.create", "support.change_status",
    "quotes.create", "quotes.edit", "quotes.send",
]
_MANAGER_DEFAULT_PERMS = _STAFF_DEFAULT_PERMS + ["clients.delete", "quotes.delete"]
ROLE_DEFAULT_PERMISSIONS = {
    "viewer": _VIEWER_DEFAULT_PERMS,
    "staff": _STAFF_DEFAULT_PERMS,
    "manager": _MANAGER_DEFAULT_PERMS,
    "admin": _all_permission_keys(),
}


def seed_rbac_defaults():
    """يزرع الأدوار الأساسية، وكل مفاتيح الصلاحيات المعروفة، والصلاحيات الافتراضية
    لكل دور — بشكل متكرر وآمن (idempotent) تمامًا مثل بقية دوال التهيئة في db.py.
    يُزرع لكل دور صلاحياته الافتراضية مرة واحدة فقط (أول مرة لا يوجد له أي صف في
    RolePermissions) حتى لا يُستبدل أي تخصيص لاحق يجريه المدير عند إعادة التشغيل."""
    for role_name, label in ROLE_LABELS.items():
        if not fetchone("SELECT 1 AS x FROM dbo.Roles WHERE Name=?", (role_name,)):
            execute("INSERT INTO dbo.Roles(Name,Label,IsSystem) VALUES(?,?,1)", (role_name, label))

    for perm_key in _all_permission_keys():
        if fetchone("SELECT 1 AS x FROM dbo.Permissions WHERE PermKey=?", (perm_key,)):
            continue
        module, action = perm_key.split(".", 1)
        action_label = dict(MODULE_ACTIONS[module]).get(action, action)
        execute(
            "INSERT INTO dbo.Permissions(PermKey,Module,Action,Label) VALUES(?,?,?,?)",
            (perm_key, module, action, f"{MODULES[module]} — {action_label}"),
        )

    for role_name, perm_keys in ROLE_DEFAULT_PERMISSIONS.items():
        existing = fetchone("SELECT COUNT(*) AS c FROM dbo.RolePermissions WHERE RoleName=?", (role_name,))
        if existing and existing["c"] > 0:
            continue
        for perm_key in perm_keys:
            execute("INSERT INTO dbo.RolePermissions(RoleName,PermKey) VALUES(?,?)", (role_name, perm_key))

    # وحدة "عروض الأسعار" أُضيفت بعد زرع صلاحيات الأدوار الحالية، فتُمنح صلاحياتها
    # الافتراضية للأدوار الموجودة مرة واحدة فقط (علامة rbac_quotes_granted) — بعدها
    # أي تعديل يجريه المدير على صلاحيات الدور يبقى كما هو.
    if not fetchone("SELECT 1 AS x FROM dbo.AppSettings WHERE SettingKey=N'rbac_quotes_granted'"):
        for role_name, perm_keys in ROLE_DEFAULT_PERMISSIONS.items():
            for perm_key in perm_keys:
                if not perm_key.startswith("quotes."):
                    continue
                if not fetchone("SELECT 1 AS x FROM dbo.RolePermissions WHERE RoleName=? AND PermKey=?", (role_name, perm_key)):
                    execute("INSERT INTO dbo.RolePermissions(RoleName,PermKey) VALUES(?,?)", (role_name, perm_key))
        execute("INSERT INTO dbo.AppSettings(SettingKey,SettingValue) VALUES(N'rbac_quotes_granted',N'1')")


_rbac_seeded = False
_rbac_seed_lock = threading.Lock()


def _load_permission_set(user):
    try:
        role_perms = {
            row["PermKey"] for row in fetchall(
                "SELECT PermKey FROM dbo.RolePermissions WHERE RoleName=?", (user["role"],)
            )
        }
        overrides = fetchall(
            "SELECT PermKey, Effect FROM dbo.UserPermissions WHERE UserId=?", (user["id"],)
        )
    except Exception:
        return None
    for row in overrides:
        if row["Effect"] == "allow":
            role_perms.add(row["PermKey"])
        else:
            role_perms.discard(row["PermKey"])
    return role_perms


def has_permission(user, perm_key):
    """يتحقق من صلاحية المستخدم لمفتاح 'وحدة.إجراء'. مدير النظام (admin) يملك كل
    الصلاحيات دائمًا (superuser) حتى لا يقع أي قفل كامل للنظام بالخطأ."""
    if not user:
        return False
    if user.get("role") == "admin":
        return True
    if not hasattr(g, "_perm_set"):
        g._perm_set = _load_permission_set(user)
    if g._perm_set is None:
        # فشل عابر (غالبًا أثناء إقلاع النظام قبل اكتمال إنشاء جداول الصلاحيات) —
        # نتصرف بأمان: نمنع الوصول لغير المدير بدل السماح بشكل غير مقصود.
        return False
    return perm_key in g._perm_set


def require_permission(perm_key):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                return redirect(url_for("login", next=request.path))
            if not has_permission(user, perm_key):
                abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorator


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
    "odoo_leads_enabled": "0",
    "odoo_leads_url": "",
    "odoo_leads_db": "",
    "odoo_leads_username": "",
    "odoo_leads_api_key": "",
    "odoo_leads_sync_interval_minutes": "30",
    "odoo_leads_default_owner": "",
    "whatsapp_phone_number_id": "",
    "whatsapp_access_token": "",
    "whatsapp_template_name": "",
    "whatsapp_broadcast_template_name": "",
    "whatsapp_template_language": "ar",
    "whatsapp_graph_version": "v23.0",
    "webhook_api_enabled": "0",
    "webhook_api_key": "",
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


def save_setting(key, value):
    execute("""
        MERGE dbo.AppSettings AS target
        USING (SELECT ? AS SettingKey, ? AS SettingValue) AS source
        ON target.SettingKey=source.SettingKey
        WHEN MATCHED THEN UPDATE SET SettingValue=source.SettingValue,UpdatedAt=SYSDATETIME()
        WHEN NOT MATCHED THEN INSERT(SettingKey,SettingValue) VALUES(source.SettingKey,source.SettingValue);
    """, (key, value))
    if hasattr(g, "_system_settings"):
        delattr(g, "_system_settings")


def _password_fingerprint(password_hash):
    """بصمة قصيرة لهاش كلمة المرور تُحفظ في الجلسة: أي تغيير لكلمة المرور (من المستخدم
    أو المدير أو رابط الاستعادة) يُبطل كل الجلسات القديمة المفتوحة على أجهزة أخرى."""
    return hashlib.sha256(f"{app.secret_key}:{password_hash or ''}".encode("utf-8")).hexdigest()[:24]


def current_user():
    """المستخدم الحالي — يُقرأ من القاعدة مرة واحدة فقط لكل طلب (مخزّن في g)."""
    uid = session.get("user_id")
    if not uid:
        return None
    cached = g.get("_current_user")
    if cached is not None and cached[0] == uid:
        return cached[1]
    row = fetchone("""
        SELECT Id AS id, Name AS name, Email AS email, Role AS role, IsActive AS active,
               CreatedAt AS created_at, LastLogin AS last_login, PasswordHash AS password_hash
        FROM dbo.Users WHERE Id=? AND IsActive=1
    """, (uid,))
    if row is not None:
        if session.get("pwf") != _password_fingerprint(row.get("password_hash")):
            # كلمة المرور تغيّرت بعد فتح هذه الجلسة (أو جلسة من إصدار أقدم) — خروج إجباري
            session.clear()
            row = None
        else:
            row.pop("password_hash", None)
    g._current_user = (uid, row)
    return row


# ---------------------------------------------------------------------------
# حماية CSRF: توكن مرتبط بالجلسة يُتحقق منه في كل طلب يغيّر البيانات.
# الاستثناءات: webhook يستخدم مفتاح API، وصفحة رد العميل العامة تعتمد على توكن عشوائي.
# ---------------------------------------------------------------------------
CSRF_EXEMPT_PATHS = {"/api/v1/rasd-tawajud/subscriptions"}
CSRF_EXEMPT_PREFIXES = ("/q/",)
CSRF_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


@app.context_processor
def inject_csrf():
    return {"csrf_token": csrf_token}


@app.before_request
def _csrf_protect():
    if request.method not in CSRF_UNSAFE_METHODS:
        return
    if request.path in CSRF_EXEMPT_PATHS or request.path.startswith(CSRF_EXEMPT_PREFIXES):
        return
    expected = session.get("_csrf_token") or ""
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    if not expected or not sent or not secrets.compare_digest(sent, expected):
        abort(400, description="انتهت صلاحية الصفحة أو الطلب غير صالح. أعد تحميل الصفحة وحاول مرة أخرى.")


@app.before_request
def _ensure_rbac_seeded():
    global _rbac_seeded
    if _rbac_seeded:
        return
    with _rbac_seed_lock:
        if _rbac_seeded:
            return
        try:
            seed_rbac_defaults()
            _rbac_seeded = True
        except Exception:
            # جداول RBAC قد لا تكون جاهزة بعد أثناء إقلاع الخادم بالخلفية —
            # ستتم إعادة المحاولة تلقائيًا مع الطلب التالي دون كسر هذا الطلب.
            pass


@app.context_processor
def inject_globals():
    user = current_user()
    return {
        "me": user,
        "local_desktop": LOCAL_DESKTOP,
        "role_labels": ROLE_LABELS,
        "today": date.today().isoformat(),
        "db_name": DB_NAME,
        "sql_server": SQL_SERVER,
        "system_settings": system_settings(),
        "app_version": APP_VERSION,
        "app_port": APP_PORT,
        "support_enabled": support_module_enabled(),
        "can": lambda perm_key: has_permission(user, perm_key),
        "modules": MODULES,
        "module_actions": MODULE_ACTIONS,
    }



def _find_tailscale_exe():
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\\Program Files")) / "Tailscale" / "tailscale.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\\Program Files (x86)")) / "Tailscale" / "tailscale.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Tailscale" / "tailscale.exe",
    ]
    for candidate in candidates:
        if candidate and candidate.exists():
            return str(candidate)
    found = shutil.which("tailscale.exe") or shutil.which("tailscale")
    return found or ""


# السيرفر يشتغل بالخلفية بدون نافذة (start_ds_hidden.vbs)، وتشغيل tailscale.exe
# منه بدون console كان يطلع للمستخدم رسالة "Application Error (0xc0000142)"
# عند فتح صفحة الإعدادات/حالة النظام. CREATE_NO_WINDOW يعطيه console مخفي،
# و stdin=DEVNULL يمنع وراثة مقبض إدخال غير صالح.
_TS_RUN_KW = {"stdin": subprocess.DEVNULL}
if os.name == "nt":
    _TS_RUN_KW["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _tailscale_info():
    exe = _find_tailscale_exe()
    info = {"installed": bool(exe), "connected": False, "public_url": "", "details": ""}
    if not exe:
        return info
    try:
        status = subprocess.run([exe, "status"], capture_output=True, text=True, timeout=5, errors="ignore", **_TS_RUN_KW)
        info["connected"] = status.returncode == 0
        if status.stdout:
            info["details"] = status.stdout.splitlines()[0][:240]
    except Exception as exc:
        info["details"] = str(exc)
    try:
        funnel = subprocess.run([exe, "funnel", "status"], capture_output=True, text=True, timeout=5, errors="ignore", **_TS_RUN_KW)
        output = (funnel.stdout or "") + "\n" + (funnel.stderr or "")
        for line in output.splitlines():
            value = line.strip()
            if value.startswith("https://"):
                info["public_url"] = value.rstrip("/") + "/"
                break
    except Exception:
        pass
    return info


def _latest_app_backup():
    folder = BASE_DIR / "backups" / "app"
    if not folder.exists():
        return None
    backups = sorted(folder.glob("DS_app_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True)
    return backups[0] if backups else None


def _maintenance_status():
    db_ok = False
    db_message = "غير متصل"
    try:
        row = fetchone("SELECT 1 AS ok")
        db_ok = bool(row and row.get("ok") == 1)
        db_message = "متصل" if db_ok else "تعذر التحقق"
    except Exception as exc:
        db_message = str(exc)[:180]
    tailscale = _tailscale_info()
    latest = _latest_app_backup()
    return {
        "version": APP_VERSION,
        "port": APP_PORT,
        "database_ok": db_ok,
        "database_message": db_message,
        "tailscale": tailscale,
        "latest_backup": latest.name if latest else "لا توجد نسخة بعد",
        "latest_backup_time": datetime.fromtimestamp(latest.stat().st_mtime) if latest else None,
    }


def users_exist():
    if g.get("_users_exist"):
        return True
    row = fetchone("SELECT CASE WHEN EXISTS(SELECT 1 FROM dbo.Users) THEN 1 ELSE 0 END AS c")
    exists = bool(row and row["c"])
    if exists:
        g._users_exist = True
    return exists


def login_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not users_exist():
            return redirect(url_for("setup"))
        if not current_user():
            return redirect(url_for("login", next=request.path))
        return fn(*args, **kwargs)
    return wrapped


def require_role(min_role):
    def decorator(fn):
        @wraps(fn)
        def wrapped(*args, **kwargs):
            user = current_user()
            if not user:
                return redirect(url_for("login"))
            if ROLE_RANK.get(user["role"], 0) < ROLE_RANK[min_role]:
                abort(403)
            return fn(*args, **kwargs)
        return wrapped
    return decorator


def audit(action, entity=None, entity_id=None, details=None):
    user = current_user()
    execute("""
        INSERT INTO dbo.AuditLogs(UserId,ActionName,EntityName,EntityId,Details)
        VALUES(?,?,?,?,?)
    """, (user["id"] if user else None, action, entity, entity_id, details))


def safe_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def days_left(end_date):
    d = safe_date(end_date)
    return None if d is None else (d - date.today()).days


def display_state(source_status, end_date):
    """Return one of the three customer-facing states only.

    SourceStatus is kept in the database for compatibility/import history, but the UI
    intentionally exposes only: نشط / قريب الانتهاء / منتهي.
    """
    status = (source_status or "").strip()
    days = days_left(end_date)
    if status in {"منتهي", "محذوف"}:
        return "منتهي", "expired"
    if days is not None:
        if days < 0:
            return "منتهي", "expired"
        if days <= get_int_setting("reminder_days", 15):
            return "قريب الانتهاء", "warning"
    return "نشط", "active"


_AR_MONTHS = ["يناير","فبراير","مارس","أبريل","مايو","يونيو","يوليو","أغسطس","سبتمبر","أكتوبر","نوفمبر","ديسمبر"]


@app.template_filter("ar_date")
def ar_date_filter(value):
    """يعرض أي تاريخ/وقت بأسماء الأشهر العربية بدل الأرقام (19 سبتمبر 2026 بدل 2026-09-19)."""
    if value in (None, ""):
        return "—"
    if isinstance(value, datetime):
        text = f"{value.day} {_AR_MONTHS[value.month - 1]} {value.year} - {value.strftime('%H:%M')}"
        return text
    if isinstance(value, date):
        return f"{value.day} {_AR_MONTHS[value.month - 1]} {value.year}"
    text = str(value).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?", text)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12:
            formatted = f"{da} {_AR_MONTHS[mo - 1]} {y}"
            if m.group(4):
                formatted += f" - {m.group(4)}:{m.group(5)}"
            return formatted
    return text or "—"


def normalize_phone(phone):
    if not phone:
        return ""
    digits = "".join(c for c in str(phone) if c.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    country = str(get_setting("default_country_code", "966") or "966").strip().lstrip("+")
    if digits.startswith("05") and len(digits) == 10:
        digits = country + digits[1:]
    return digits


def reminder_text(company, product, end_date, days):
    end_text = safe_date(end_date).isoformat() if safe_date(end_date) else str(end_date or "")
    if days is not None and days < 0:
        return f"السلام عليكم، نود إشعاركم بأن اشتراك {company} في {product} انتهى بتاريخ {end_text}. يسعدنا مساعدتكم في إجراءات التجديد."
    return f"السلام عليكم، نود تذكيركم بأن اشتراك {company} في {product} سينتهي بتاريخ {end_text}. نأمل التواصل معنا لاستكمال إجراءات التجديد. شكرًا لكم."


def _setup_from_server_itself():
    return (request.remote_addr or "") in {"127.0.0.1", "::1"}


@app.route("/setup", methods=["GET", "POST"])
def setup():
    if users_exist():
        return redirect(url_for("login"))
    # قاعدة فاضية + صفحة مفتوحة للإنترنت = أول زائر يصبح مدير النظام. لذلك لا تُقبل
    # الصفحة إلا من السيرفر نفسه، أو مع الرمز APP_SETUP_TOKEN من متغيرات البيئة.
    local = _setup_from_server_itself()
    if not local and not SETUP_TOKEN:
        security_log("SETUP_BLOCKED_REMOTE")
        return render_template("setup.html", blocked=True, need_token=False), 403
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        sent_token = request.form.get("setup_token", "")
        if not local and not secrets.compare_digest(sent_token, SETUP_TOKEN):
            security_log("SETUP_BAD_TOKEN", email)
            flash("رمز الإعداد غير صحيح.", "error")
        elif not name or "@" not in email or len(password) < 8:
            flash("أدخل الاسم والبريد وكلمة مرور لا تقل عن 8 أحرف.", "error")
        else:
            try:
                # الشرط داخل نفس الاستعلام يمنع إنشاء مديرَين لو أُرسل الطلب مرتين في نفس اللحظة
                created = execute("""
                    INSERT INTO dbo.Users(Name,Email,PasswordHash,Role,IsActive)
                    SELECT ?,?,?,?,1 WHERE NOT EXISTS (SELECT 1 FROM dbo.Users)
                """, (name, email, generate_password_hash(password), "admin"))
                if created == 0:
                    return redirect(url_for("login"))
                security_log("SETUP_ADMIN_CREATED", email)
                flash("تم إنشاء حساب مدير النظام. سجل الدخول الآن.", "success")
                return redirect(url_for("login"))
            except Exception as exc:
                print("Setup error:", exc)
                flash("تعذر إنشاء الحساب. راجع سجل الأخطاء على السيرفر.", "error")
    return render_template("setup.html", blocked=False, need_token=not local)


# ---------------------------------------------------------------------------
# قفل تسجيل الدخول: بعد عدد محدد من المحاولات الفاشلة لنفس البريد يُوقَف الدخول مؤقتاً.
# يُتتبَّع كل بريد يُدخَل (حتى لو غير مسجّل) حتى لا يعرف المهاجم أي حساب موجود.
# الحالة في الذاكرة: تُمسح عند إعادة تشغيل الخادم.
# ---------------------------------------------------------------------------
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_LOCK_SECONDS = 15 * 60
_login_failures = {}  # email -> (count, window_start_ts, locked_until_ts)
_login_failures_lock = threading.Lock()


def _login_seconds_locked(email):
    now = time.time()
    with _login_failures_lock:
        rec = _login_failures.get(email)
        if not rec:
            return 0
        _count, _start, locked_until = rec
        if locked_until and now < locked_until:
            return int(locked_until - now) + 1
        if locked_until:
            _login_failures.pop(email, None)
        return 0


def _login_record_failure(email):
    now = time.time()
    with _login_failures_lock:
        if len(_login_failures) > 5000:
            for key in [k for k, v in _login_failures.items() if v[2] and v[2] < now]:
                _login_failures.pop(key, None)
        count, start, _locked = _login_failures.get(email, (0, now, 0))
        if now - start > LOGIN_WINDOW_SECONDS:
            count, start = 0, now
        count += 1
        locked_until = now + LOGIN_LOCK_SECONDS if count >= LOGIN_MAX_FAILURES else 0
        _login_failures[email] = (count, start, locked_until)


def _login_clear(email):
    with _login_failures_lock:
        _login_failures.pop(email, None)


def _safe_next(target):
    """يقبل فقط مسارًا داخليًا في النظام (مثل /clients/5) — يمنع التحويل لموقع خارجي
    عبر ?next=https://... أو //evil.com (Open Redirect)."""
    target = (target or "").strip()
    if (not target.startswith("/") or target.startswith("//") or "\\" in target
            or any(ord(ch) < 32 for ch in target)):
        return url_for("dashboard")
    return target


@app.route("/login", methods=["GET", "POST"])
def login():
    if not users_exist():
        return redirect(url_for("setup"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        wait = _login_seconds_locked(email)
        if wait:
            security_log("LOGIN_BLOCKED", email, f"wait_seconds={wait}")
            flash(f"تم إيقاف تسجيل الدخول مؤقتاً بسبب محاولات متكررة. حاول بعد {max(1, wait // 60)} دقيقة.", "error")
            return render_template("login.html"), 429
        user = fetchone("""
            SELECT Id AS id, Name AS name, Email AS email, PasswordHash AS password_hash,
                   Role AS role, IsActive AS active
            FROM dbo.Users WHERE Email=? AND IsActive=1
        """, (email,))
        if user and check_password_hash(user["password_hash"], password):
            _login_clear(email)
            security_log("LOGIN_OK", email)
            session.clear()
            session["user_id"] = user["id"]
            session["pwf"] = _password_fingerprint(user["password_hash"])
            execute("UPDATE dbo.Users SET LastLogin=SYSDATETIME() WHERE Id=?", (user["id"],))
            return redirect(_safe_next(request.args.get("next")))
        _login_record_failure(email)
        security_log("LOGIN_FAILED", email)
        flash("البريد أو كلمة المرور غير صحيحة.", "error")
    return render_template("login.html")


@app.get("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


PASSWORD_RESET_MINUTES = 30
# حد طلبات استعادة كلمة المرور: لكل بريد 3 طلبات، ولكل عنوان IP 10 طلبات خلال 15 دقيقة
FORGOT_EMAIL_MAX = 3
FORGOT_IP_MAX = 10
FORGOT_WINDOW_SECONDS = 15 * 60
_forgot_hits = {}  # (bucket, key) -> [timestamps]
_forgot_hits_lock = threading.Lock()


def _forgot_allow(bucket, key, max_hits):
    """يسجّل محاولة ويرجّع True إذا كانت ضمن الحد، وFalse إذا تجاوزه.
    نافذة منزلقة (sliding window) في الذاكرة، تُصفّر تلقائيًا بعد انتهاء المدة."""
    now = time.time()
    k = (bucket, key or "-")
    with _forgot_hits_lock:
        if len(_forgot_hits) > 5000:
            for old_key in [kk for kk, v in _forgot_hits.items() if not v or v[-1] < now - FORGOT_WINDOW_SECONDS]:
                _forgot_hits.pop(old_key, None)
        recent = [t for t in _forgot_hits.get(k, []) if t > now - FORGOT_WINDOW_SECONDS]
        allowed = len(recent) < max_hits
        recent.append(now)
        _forgot_hits[k] = recent
    return allowed


def _trusted_base_url():
    """رابط النظام المعتمد للروابط المرسلة بالبريد — لا يُبنى أبدًا من ترويسة Host في
    الطلب (يتحكم بها المرسل)، وإلا يقدر مهاجم يطلب استعادة كلمة مرور المدير ويخلي
    الرابط في الإيميل الحقيقي يشير لموقعه هو (Host Header Poisoning).
    الترتيب: APP_PUBLIC_URL ← رابط النظام العام من الإعدادات ← Cloudflare ← Tailscale ← المحلي."""
    base = (os.getenv("APP_PUBLIC_URL") or get_setting("quote_public_base_url") or "").strip()
    if not base:
        base = _cloudflared_url()
    if not base:
        if time.time() - _PUBLIC_BASE_CACHE["at"] > 600:
            try:
                _PUBLIC_BASE_CACHE["url"] = (_tailscale_info().get("public_url") or "").rstrip("/")
            except Exception:
                _PUBLIC_BASE_CACHE["url"] = ""
            _PUBLIC_BASE_CACHE["at"] = time.time()
        base = _PUBLIC_BASE_CACHE["url"]
    return (base or f"http://127.0.0.1:{APP_PORT}").rstrip("/")


def _hash_reset_token(token):
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def _find_valid_reset(token):
    """يرجّع بيانات الرمز إذا كان صالحًا (موجود، غير مستخدم، غير منتهٍ، والحساب فعّال)."""
    if not token or len(token) > 200:
        return None
    return fetchone("""
        SELECT pr.Id AS id, pr.UserId AS user_id, u.Email AS email
        FROM dbo.PasswordResets pr
        JOIN dbo.Users u ON u.Id = pr.UserId
        WHERE pr.TokenHash = ? AND pr.UsedAt IS NULL AND pr.ExpiresAt > SYSDATETIME() AND u.IsActive = 1
    """, (_hash_reset_token(token),))


@app.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    sent_notice = None
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = None
        if email and "@" in email:
            user = fetchone("SELECT Id AS id, Name AS name, Email AS email FROM dbo.Users WHERE Email=? AND IsActive=1", (email,))
        email_ok = _forgot_allow("email", email, FORGOT_EMAIL_MAX)
        ip_ok = _forgot_allow("ip", request.remote_addr, FORGOT_IP_MAX)
        if user and not (email_ok and ip_ok):
            # تجاوز الحد: لا نرسل شيئًا، ونعرض الرسالة العامة نفسها حتى لا يُكشف الأمر
            security_log("PASSWORD_RESET_RATE_LIMITED", email)
            user = None
        if user:
            # أي طلب جديد يُلغي الروابط القديمة غير المستخدمة لنفس الحساب
            execute("UPDATE dbo.PasswordResets SET UsedAt=SYSDATETIME() WHERE UserId=? AND UsedAt IS NULL", (user["id"],))
            token = secrets.token_urlsafe(32)
            execute(
                "INSERT INTO dbo.PasswordResets(UserId, TokenHash, ExpiresAt) VALUES(?,?,DATEADD(MINUTE,?,SYSDATETIME()))",
                (user["id"], _hash_reset_token(token), PASSWORD_RESET_MINUTES),
            )
            link = _trusted_base_url() + url_for("reset_password_token", token=token)
            ok, detail = send_password_reset_email(user["email"], user["name"], link)
            security_log("PASSWORD_RESET_REQUESTED", email, "sent" if ok else f"not_sent: {detail}")
        else:
            security_log("PASSWORD_RESET_UNKNOWN_EMAIL", email)
        # رسالة واحدة دائمًا، حتى لا يعرف أحد من خلالها إن كان البريد مسجلاً
        sent_notice = "إذا كان البريد مسجلًا لدينا، ستصلك رسالة تحتوي على رابط استعادة كلمة المرور خلال دقائق."
    return render_template("forgot_password.html", sent_notice=sent_notice)


@app.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password_token(token):
    reset = _find_valid_reset(token)
    if not reset:
        return render_template("reset_password.html", invalid=True), 400
    if request.method == "POST":
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if len(password) < 8:
            flash("كلمة المرور الجديدة لا تقل عن 8 أحرف.", "error")
        elif password != confirm:
            flash("كلمتا المرور غير متطابقتين.", "error")
        else:
            execute("UPDATE dbo.Users SET PasswordHash=? WHERE Id=?", (generate_password_hash(password), reset["user_id"]))
            execute("UPDATE dbo.PasswordResets SET UsedAt=SYSDATETIME() WHERE UserId=? AND UsedAt IS NULL", (reset["user_id"],))
            _login_clear(reset["email"])
            security_log("PASSWORD_RESET_DONE", reset["email"])
            flash("تم تغيير كلمة المرور بنجاح. سجّل الدخول بكلمة المرور الجديدة.", "success")
            return redirect(url_for("login"))
    return render_template("reset_password.html", invalid=False, token=token)


@app.get("/")
@login_required
def dashboard():
    today = date.today()
    reminder_days = get_int_setting("reminder_days", 15)
    support_days = get_int_setting("support_reminder_days", 15)
    d_reminder = today + timedelta(days=reminder_days)
    d_support = today + timedelta(days=support_days)
    total_clients = fetchone("SELECT COUNT(*) AS c FROM dbo.Clients")['c']
    total_subs = fetchone("SELECT COUNT(*) AS c FROM dbo.Subscriptions")['c']
    active = fetchone("""
        SELECT COUNT(*) AS c FROM dbo.Subscriptions
        WHERE ISNULL(SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (EndDate IS NULL OR EndDate>?)
    """, (d_reminder,))["c"]
    expiring = fetchone("""
        SELECT COUNT(*) AS c FROM dbo.Subscriptions
        WHERE ISNULL(SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND EndDate BETWEEN ? AND ?
    """, (today, d_reminder))["c"]
    expired = fetchone("""
        SELECT COUNT(*) AS c FROM dbo.Subscriptions
        WHERE ISNULL(SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (EndDate IS NOT NULL AND EndDate<?)
    """, (today,))["c"]
    open_tickets = fetchone("SELECT COUNT(*) AS c FROM dbo.SupportTickets WHERE Status=N'مفتوح'")["c"]

    # Subscription distribution for the dashboard donut chart (display-only, no new query logic —
    # reuses the same active/expiring/expired counts already computed above).
    chart_total = active + expiring + expired
    if chart_total > 0:
        active_pct = round(active / chart_total * 100)
        expiring_pct = round(expiring / chart_total * 100)
        expired_pct = max(0, 100 - active_pct - expiring_pct)
    else:
        active_pct = expiring_pct = expired_pct = 0
    chart_stop1 = active_pct
    chart_stop2 = active_pct + expiring_pct

    # قائمة "تنبيهات انتهاء الاشتراكات" القديمة انتقلت إلى Carousel (الاشتراكات القريبة من
    # الانتهاء) الذي يُحمَّل عبر /dashboard/sections — فلا نكرر نفس الاستعلام هنا.
    user = current_user()
    perms = _dashboard_permissions(user)
    leads_open = None
    if perms["leads"]:
        leads_open = fetchone("""SELECT COUNT(*) AS c FROM dbo.Leads
                                 WHERE Status NOT IN (N'تحولت لعميل',N'مرفوضة')""")["c"]
    odoo_clients_count = None
    if perms["odoo"]:
        odoo_clients_count = fetchone("SELECT COUNT(*) AS c FROM dbo.Clients WHERE CustomerType=N'ODOO'")["c"]
    support_due = fetchall("""
        SELECT TOP 10 sc.Id AS id,sc.ClientId AS client_id,sc.StartDate AS start_date,
               sc.EndDate AS end_date,sc.Status AS status,sc.Owner AS owner,sc.Notes AS notes,
               c.CompanyName AS company_name,c.Email AS email,c.Mobile AS mobile
        FROM dbo.SupportContracts sc
        INNER JOIN dbo.Clients c ON c.Id=sc.ClientId
        WHERE sc.EndDate IS NOT NULL AND sc.EndDate<=?
        ORDER BY sc.EndDate ASC
    """, (d_support,))
    return render_template(
        "dashboard.html",
        total_clients=total_clients,total_subs=total_subs,active=active,
        expiring=expiring,expired=expired,open_tickets=open_tickets,
        chart_total=chart_total,active_pct=active_pct,expiring_pct=expiring_pct,
        expired_pct=expired_pct,chart_stop1=chart_stop1,chart_stop2=chart_stop2,
        support_due=support_due,
        reminder_days=reminder_days,support_reminder_days=support_days,
        leads_open=leads_open, odoo_clients_count=odoo_clients_count,
        dash=perms,
    )


# ===========================================================================
# Dashboard — أقسام الـ Carousel (الاشتراكات القريبة/المنتهية، أحدث العملاء، أحدث
# الفرص، التنبيهات). تُجلب كلها في طلب واحد (/dashboard/sections) بعد فتح الصفحة،
# مع فلترة الصلاحيات على السيرفر (لا يُستعلم عن أي قسم لا يملك المستخدم صلاحيته).
# ===========================================================================
DASHBOARD_CAROUSEL_LIMIT = 15
DASHBOARD_STALE_LEAD_DAYS = 7


def _dashboard_permissions(user):
    odoo_enabled = get_bool_setting("odoo_enabled", True)
    clients = has_permission(user, "clients.view")
    odoo = odoo_enabled and has_permission(user, "odoo_clients.view")
    return {
        "clients": clients,
        "odoo": odoo,
        "any_clients": clients or odoo,
        "leads": has_permission(user, "leads.view"),
        "quotes": has_permission(user, "quotes.view"),
        "contact": has_permission(user, "clients.contact"),
        "support": support_module_enabled() and has_permission(user, "support.view"),
    }


def _dashboard_type_filter(perms, alias="c"):
    """يحصر العملاء في الأنواع المسموحة للمستخدم (رصد / أودو)."""
    types = []
    if perms["clients"]:
        types.append("N'RASD'")
    if perms["odoo"]:
        types.append("N'ODOO'")
    return f"{alias}.CustomerType IN ({','.join(types)})" if types else "1=0"


def _dashboard_sections_data(user):
    perms = _dashboard_permissions(user)
    today = date.today()
    reminder_days = get_int_setting("reminder_days", 15)
    limit = DASHBOARD_CAROUSEL_LIMIT
    data = {"perms": perms, "reminder_days": reminder_days}
    whatsapp_enabled = get_bool_setting("whatsapp_enabled", True)
    email_enabled = get_bool_setting("email_enabled", True)

    def _decorate_subscription(row):
        row["days_left"] = days_left(row["end_date"])
        row["display_state"], row["state_class"] = display_state(row["source_status"], row["end_date"])
        row["wa_link"] = row["mail_link"] = ""
        if perms["contact"]:
            msg = reminder_text(row["company_name"], row["product"], row["end_date"], row["days_left"])
            phone = normalize_phone(row.get("mobile"))
            if phone and whatsapp_enabled:
                row["wa_link"] = f"https://wa.me/{phone}?text={quote(msg)}"
            if row.get("email") and email_enabled:
                row["mail_link"] = f"mailto:{row['email']}?subject={quote('تذكير بتجديد الاشتراك')}&body={quote(msg)}"
        return row

    if perms["any_clients"]:
        type_filter = _dashboard_type_filter(perms)
        sub_cols = f"""
            SELECT TOP {limit} s.Id AS id, s.ClientId AS client_id, s.Product AS product, s.PlanName AS [plan],
                   s.SourceStatus AS source_status, s.EndDate AS end_date,
                   c.CompanyName AS company_name, c.Email AS email, c.Mobile AS mobile,
                   c.AccountOwner AS account_owner, c.CustomerType AS customer_type
            FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        """
        data["expiring"] = [_decorate_subscription(r) for r in fetchall(sub_cols + f"""
            WHERE {type_filter} AND ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف')
              AND s.EndDate BETWEEN ? AND ?
            ORDER BY s.EndDate ASC, s.Id ASC
        """, (today, today + timedelta(days=reminder_days)))]
        data["expired"] = [_decorate_subscription(r) for r in fetchall(sub_cols + f"""
            WHERE {type_filter} AND (ISNULL(s.SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (s.EndDate IS NOT NULL AND s.EndDate<?))
            ORDER BY CASE WHEN s.EndDate IS NULL THEN 1 ELSE 0 END, s.EndDate DESC, s.Id DESC
        """, (today,))]
        latest = fetchall(f"""
            SELECT TOP {limit} c.Id AS id, c.CompanyName AS company_name, c.CustomerType AS customer_type,
                   c.AccountOwner AS account_owner, c.CreatedAt AS created_at,
                   ls.Product AS product, ls.SourceStatus AS source_status, ls.EndDate AS end_date, ls.Id AS sub_id
            FROM dbo.Clients c
            OUTER APPLY (
                SELECT TOP 1 s.Id, s.Product, s.SourceStatus, s.EndDate FROM dbo.Subscriptions s
                WHERE s.ClientId=c.Id
                ORDER BY CASE WHEN s.EndDate IS NULL THEN 1 ELSE 0 END, s.EndDate DESC, s.Id DESC
            ) ls
            WHERE {type_filter}
            ORDER BY c.CreatedAt DESC, c.Id DESC
        """)
        for r in latest:
            if r["sub_id"]:
                r["display_state"], r["state_class"] = display_state(r["source_status"], r["end_date"])
            else:
                r["display_state"], r["state_class"] = "بدون اشتراك", "muted"
        data["latest_clients"] = latest

    if perms["leads"]:
        leads_rows = fetchall(f"""
            SELECT TOP {limit} l.Id AS id, l.CompanyName AS company_name, l.ContactName AS contact_name,
                   l.Interest AS interest, l.Source AS source, l.Status AS status, l.Owner AS owner,
                   COALESCE(l.UpdatedAt, l.CreatedAt) AS last_update
            FROM dbo.Leads l
            WHERE l.Status NOT IN (N'تحولت لعميل',N'مرفوضة')
            ORDER BY COALESCE(l.UpdatedAt, l.CreatedAt) DESC, l.Id DESC
        """)
        for r in leads_rows:
            last = safe_date(r["last_update"])
            r["idle_days"] = (today - last).days if last else None
            r["needs_follow_up"] = r["idle_days"] is not None and r["idle_days"] >= DASHBOARD_STALE_LEAD_DAYS
        data["latest_leads"] = leads_rows

    data["alerts"] = _dashboard_alerts(perms, today, data)
    return data


def _dashboard_alerts(perms, today, data):
    """تنبيهات مهمة مختصرة، كل تنبيه قابل للنقر وينقل للعنصر المرتبط به."""
    alerts = []
    for r in (data.get("expiring") or []):
        if r["days_left"] is not None and r["days_left"] <= 7:
            alerts.append({"tone": "warning", "icon": "clock", "kind": "اشتراك سينتهي قريبًا",
                           "title": r["company_name"],
                           "sub": f"{r['product']} — " + ("ينتهي اليوم" if r["days_left"] == 0 else f"متبقي {r['days_left']} يوم"),
                           "url": url_for("client_details", client_id=r["client_id"]), "sort": 1 + (r["days_left"] or 0) / 100})
    recent_expired = [r for r in (data.get("expired") or []) if r["days_left"] is not None and -30 <= r["days_left"] < 0]
    for r in recent_expired[:4]:
        alerts.append({"tone": "danger", "icon": "alert", "kind": "اشتراك انتهى",
                       "title": r["company_name"], "sub": f"{r['product']} — منذ {-r['days_left']} يوم",
                       "url": url_for("client_details", client_id=r["client_id"]), "sort": 0})
    if perms["any_clients"]:
        tasks = fetchall(f"""
            SELECT TOP 5 t.Id AS id, t.ClientId AS client_id, t.Title AS title, t.DueDate AS due_date,
                   c.CompanyName AS company_name
            FROM dbo.ClientTasks t INNER JOIN dbo.Clients c ON c.Id=t.ClientId
            WHERE t.Status=N'مفتوحة' AND t.DueDate IS NOT NULL AND t.DueDate<=? AND {_dashboard_type_filter(perms)}
            ORDER BY t.DueDate ASC
        """, (today,))
        for t in tasks:
            late = (today - safe_date(t["due_date"])).days if safe_date(t["due_date"]) else 0
            alerts.append({"tone": "warning" if late == 0 else "danger", "icon": "task", "kind": "عميل يحتاج متابعة",
                           "title": t["company_name"], "sub": t["title"] + (" — مستحقة اليوم" if late == 0 else f" — متأخرة {late} يوم"),
                           "url": url_for("client_details", client_id=t["client_id"], tab="activities"), "sort": 0.5})
    for l in [x for x in (data.get("latest_leads") or []) if x["needs_follow_up"]][:4]:
        alerts.append({"tone": "info", "icon": "lead", "kind": "فرصة بدون تحديث",
                       "title": l["company_name"], "sub": f"آخر تحديث منذ {l['idle_days']} يوم — {l['status']}",
                       "url": url_for("lead_edit", lead_id=l["id"]), "sort": 2})
    if perms["quotes"]:
        try:
            responses = fetchall("""
                SELECT TOP 6 Id AS id, CompanyName AS company_name, Status AS status, ResponseName AS response_name,
                       ResponseReason AS response_reason, ResponseAt AS response_at
                FROM dbo.Quotations
                WHERE IsDeleted=0 AND ResponseAt IS NOT NULL AND ResponseSeen=0
                ORDER BY ResponseAt DESC
            """)
        except Exception:
            responses = []
        for rr in responses:
            accepted = rr["status"] == "مقبول"
            alerts.append({"tone": "info" if accepted else "danger", "icon": "quote",
                           "kind": "العميل وافق على العرض ✔" if accepted else "العميل رفض العرض",
                           "title": rr["company_name"],
                           "sub": " — ".join(x for x in [
                               f"بواسطة {rr['response_name']}" if rr.get("response_name") else "",
                               "" if accepted else (rr.get("response_reason") or ""),
                           ] if x) or "اضغط لعرض التفاصيل",
                           "url": url_for("quote_edit", quote_id=rr["id"]), "sort": -1})
        try:
            quotes_rows = fetchall("""
                SELECT TOP 5 Id AS id, QuoteNumber AS number, CompanyName AS company_name, Status AS status, ValidUntil AS valid_until
                FROM dbo.Quotations
                WHERE IsDeleted=0 AND NOT (ResponseAt IS NOT NULL AND ResponseSeen=0)
                  AND (Status=N'مقبول' OR (Status=N'مرسل' AND ValidUntil BETWEEN ? AND ?))
                ORDER BY CASE WHEN Status=N'مقبول' THEN 0 ELSE 1 END, ValidUntil ASC
            """, (today, today + timedelta(days=3)))
        except Exception:
            quotes_rows = []
        for q_row in quotes_rows:
            accepted = q_row["status"] == "مقبول"
            alerts.append({"tone": "info" if accepted else "warning", "icon": "quote",
                           "kind": "عرض مقبول بانتظار الاشتراك" if accepted else "عرض سعر تنتهي صلاحيته",
                           "title": q_row["company_name"],
                           "sub": "حوّله لاشتراك بعد السداد" if accepted else f"صالح حتى {safe_date(q_row['valid_until'])}",
                           "url": url_for("quote_edit", quote_id=q_row["id"]), "sort": 1.5})
    if perms["support"]:
        due = fetchall("""
            SELECT TOP 4 sc.ClientId AS client_id, sc.EndDate AS end_date, c.CompanyName AS company_name
            FROM dbo.SupportContracts sc INNER JOIN dbo.Clients c ON c.Id=sc.ClientId
            WHERE sc.EndDate IS NOT NULL AND sc.EndDate BETWEEN ? AND ?
            ORDER BY sc.EndDate ASC
        """, (today, today + timedelta(days=get_int_setting("support_reminder_days", 15))))
        for d in due:
            alerts.append({"tone": "warning", "icon": "support", "kind": "عقد دعم سينتهي",
                           "title": d["company_name"], "sub": f"نهاية الدعم {safe_date(d['end_date'])}",
                           "url": url_for("client_details", client_id=d["client_id"]), "sort": 2.5})
    alerts.sort(key=lambda a: a["sort"])
    return alerts[:DASHBOARD_CAROUSEL_LIMIT]


@app.get("/dashboard/sections")
@login_required
def dashboard_sections():
    """طلب واحد يرجّع HTML لكل أقسام الـ Carousel في الـ Dashboard."""
    try:
        data = _dashboard_sections_data(current_user())
        html = {}
        for key in ("expiring", "expired", "latest_clients", "latest_leads", "alerts"):
            if key in data:
                html[key] = render_template("_dashboard_sections.html", section=key, d=data)
        return jsonify(ok=True, sections=html)
    except Exception as exc:
        print("Dashboard sections error:", exc)
        traceback.print_exc()
        return jsonify(ok=False, message="تعذر تحميل أقسام لوحة المعلومات."), 500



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
                           owner_options=get_account_owner_options(customer_type), cities=get_cities())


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
               StartDate AS start_date,EndDate AS end_date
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


def _log_communication(client_id, channel, summary, user_id=None, lead_id=None, direction="outbound"):
    execute("""
        INSERT INTO dbo.CommunicationLog(ClientId,LeadId,Channel,Direction,Summary,UserId)
        VALUES(?,?,?,?,?,?)
    """, (client_id, lead_id, channel, direction, (summary or "").strip() or None, user_id))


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
               CreatedAt AS created_at
        FROM dbo.Subscriptions
        WHERE ClientId=?
        ORDER BY CASE WHEN EndDate IS NULL THEN 1 ELSE 0 END, EndDate ASC, Id ASC
    """, (client_id,))
    for row in subscriptions:
        row["days_left"] = days_left(row["end_date"])
        row["display_state"], row["state_class"] = display_state(row["source_status"], row["end_date"])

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
            INSERT INTO dbo.Subscriptions(ClientId,Product,PlanName,SubscriptionType,SourceStatus,StartDate,EndDate)
            OUTPUT INSERTED.Id VALUES(?,?,?,?,?,?,?)
        """, (
            client_id, f.get("product"), f.get("plan") or None, f.get("subscription_type") or None,
            f.get("source_status") or "فعال", f.get("start_date") or None, f.get("end_date") or None,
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
        UPDATE dbo.Subscriptions SET Product=?,PlanName=?,SubscriptionType=?,SourceStatus=?,StartDate=?,EndDate=?
        WHERE Id=?
    """, (
        f.get("product"), f.get("plan") or None, f.get("subscription_type") or None,
        f.get("source_status") or "فعال", f.get("start_date") or None, f.get("end_date") or None, sub_id,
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


def _add_lead_note(lead_id, body, is_system=False, user_id=None):
    if not body:
        return
    execute(
        "INSERT INTO dbo.LeadNotes(LeadId,UserId,Body,IsSystem) VALUES(?,?,?,?)",
        (lead_id, user_id, body, 1 if is_system else 0),
    )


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


@app.get("/healthz")
def healthz():
    # Liveness endpoint: confirms the DS web server itself is up.
    # Database readiness is exposed separately at /readyz.
    return Response("ok", status=200, mimetype="text/plain")


@app.get("/readyz")
def readyz():
    try:
        row = fetchone("SELECT 1 AS ok")
        if row and row.get("ok") == 1:
            return Response("ready", status=200, mimetype="text/plain")
    except Exception as exc:
        return Response(f"database unavailable: {type(exc).__name__}", status=503, mimetype="text/plain")
    return Response("database unavailable", status=503, mimetype="text/plain")


@app.get("/system/status")
@login_required
@require_permission("settings.system_control")
def system_status():
    return render_template("system_status.html", status=_maintenance_status())


@app.post("/system/backup")
@login_required
@require_permission("settings.system_control")
def system_backup():
    python_exe = BASE_DIR / ".venv" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = Path(os.sys.executable)
    try:
        result = subprocess.run(
            [str(python_exe), str(BASE_DIR / "maintenance.py"), "backup"],
            cwd=str(BASE_DIR), capture_output=True, text=True, timeout=180, errors="ignore"
        )
        if result.returncode == 0:
            audit("إنشاء نسخة احتياطية", "system", None, current_user()["email"])
            flash("تم إنشاء النسخة الاحتياطية بنجاح.", "success")
        else:
            message = (result.stderr or result.stdout or "تعذر إنشاء النسخة الاحتياطية")[-500:]
            flash(f"فشل النسخ الاحتياطي: {message}", "error")
    except Exception as exc:
        flash(f"تعذر إنشاء النسخة الاحتياطية: {exc}", "error")
    return redirect(url_for("system_status"))


@app.post("/system/restart")
@login_required
@require_permission("settings.system_control")
def system_restart():
    audit("طلب إعادة تشغيل النظام", "system", None, current_user()["email"])
    pythonw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(os.sys.executable)
    helper = BASE_DIR / "restart_helper.py"
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            [str(pythonw), str(helper), str(APP_PORT), str(BASE_DIR)],
            cwd=str(BASE_DIR), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, close_fds=True, creationflags=flags
        )
    except Exception as exc:
        flash(f"تعذر بدء إعادة التشغيل: {exc}", "error")
        return redirect(url_for("system_status"))
    return Response("""<!doctype html><html lang='ar' dir='rtl'><meta charset='utf-8'><title>إعادة تشغيل DS</title>
    <style>body{font-family:Tahoma,Arial;background:#f3f8f5;display:grid;place-items:center;min-height:100vh;color:#173629}.box{background:#fff;padding:32px;border-radius:18px;box-shadow:0 15px 45px #17362918;text-align:center}.spin{font-size:38px}.muted{color:#718178}</style>
    <div class='box'><div class='spin'>↻</div><h2>جاري إعادة تشغيل نظام DS</h2><p class='muted'>سيعود النظام خلال ثوانٍ. سيتم تحديث الصفحة تلقائيًا.</p></div>
    <script>setTimeout(()=>location.href='/system/status',9000)</script></html>""", mimetype="text/html")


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


SETTINGS_SECTIONS = {
    "general": {
        "fields": ["system_name", "organization_name", "support_email", "default_country_code", "page_size", "footer_text"],
        "toggles": [],
        "secrets": [],
    },
    "appearance": {
        "fields": ["ui_theme", "accent_color"],
        "toggles": ["national_theme_enabled", "national_chip_enabled", "odoo_enabled"],
        "secrets": [],
    },
    "reminders": {
        "fields": ["reminder_days", "support_reminder_days"],
        "toggles": ["whatsapp_enabled", "email_enabled"],
        "secrets": [],
    },
    "auto_reminders": {
        "fields": [
            "auto_reminder_days", "auto_reminder_hour",
            "smtp_host", "smtp_port", "smtp_username", "smtp_sender_email", "smtp_sender_name", "smtp_security", "smtp_reply_to",
            "whatsapp_phone_number_id", "whatsapp_template_name", "whatsapp_broadcast_template_name",
            "whatsapp_template_language", "whatsapp_graph_version",
        ],
        "toggles": ["auto_reminders_enabled", "auto_whatsapp_enabled", "auto_email_enabled"],
        "secrets": ["smtp_password", "whatsapp_access_token"],
    },
    "odoo_leads": {
        "fields": ["odoo_leads_url", "odoo_leads_db", "odoo_leads_username", "odoo_leads_sync_interval_minutes", "odoo_leads_default_owner"],
        "toggles": ["odoo_leads_enabled"],
        "secrets": ["odoo_leads_api_key"],
    },
    "webhook": {
        "fields": [],
        "toggles": ["webhook_api_enabled"],
        "secrets": [],
    },
    "export": {
        "fields": [],
        "toggles": ["excel_export_enabled", "pdf_export_enabled"],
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
        ],
        "toggles": [],
        "secrets": [],
    },
    "modules": {
        "fields": [],
        "toggles": ["support_module_enabled"],
        "secrets": [],
    },
}
SETTINGS_NUMERIC_RANGES = {
    "reminder_days": (1, 365), "support_reminder_days": (1, 365), "page_size": (10, 100),
    "auto_reminder_days": (0, 365), "auto_reminder_hour": (0, 23), "smtp_port": (1, 65535),
    "odoo_leads_sync_interval_minutes": (5, 1440),
    "quote_vat_rate": (0, 100), "quote_validity_days": (1, 365),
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
            if key in SETTINGS_NUMERIC_RANGES:
                min_value, max_value = SETTINGS_NUMERIC_RANGES[key]
                try:
                    value = str(max(min_value, min(max_value, int(value or DEFAULT_SETTINGS[key]))))
                except ValueError:
                    value = DEFAULT_SETTINGS[key]
            elif key == "ui_theme" and value not in {"saudi_beige","emerald_clean","executive_blue","midnight","national_95","stc_digital","ds_pro_2026"}:
                value = DEFAULT_SETTINGS[key]
            elif key == "accent_color" and value not in {"green","gold","blue","teal","purple"}:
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


def get_roles():
    return fetchall("SELECT Id AS id, Name AS name, Label AS label, IsSystem AS is_system FROM dbo.Roles ORDER BY IsSystem DESC, Label")


def valid_role_names():
    return {r["name"] for r in get_roles()}


def get_role_permissions_matrix():
    """{role_name: set(perm_key)} لكل الأدوار — تُستخدم في مصفوفة تحرير الصلاحيات."""
    matrix = {}
    for row in fetchall("SELECT RoleName, PermKey FROM dbo.RolePermissions"):
        matrix.setdefault(row["RoleName"], set()).add(row["PermKey"])
    return matrix


def get_user_permission_overrides(user_id):
    return fetchall("SELECT PermKey, Effect FROM dbo.UserPermissions WHERE UserId=? ORDER BY PermKey", (user_id,))


def _users_accounts_context():
    rows = fetchall("""
        SELECT Id AS id,Name AS name,Email AS email,Role AS role,IsActive AS active,
               CreatedAt AS created_at,CONVERT(varchar(16), LastLogin, 120) AS last_login
        FROM dbo.Users ORDER BY CreatedAt DESC
    """)
    overrides_count = {}
    user_overrides = {}
    for row in fetchall("SELECT UserId, PermKey, Effect FROM dbo.UserPermissions"):
        user_overrides.setdefault(row["UserId"], {})[row["PermKey"]] = row["Effect"]
        overrides_count[row["UserId"]] = overrides_count.get(row["UserId"], 0) + 1
    return dict(users=rows, roles=get_roles(), overrides_count=overrides_count, user_overrides=user_overrides)


def _users_accounts_fragment_response(toast_message=None, toast_category="success"):
    html = render_template("_users_accounts_panel.html", **_users_accounts_context())
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


def _users_roles_context():
    return dict(roles=get_roles(), role_perms=get_role_permissions_matrix())


def _users_roles_fragment_response(toast_message=None, toast_category="success"):
    html = render_template("_users_roles_panel.html", **_users_roles_context())
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


@app.get("/users/accounts-panel")
@login_required
@require_permission("users.view")
def users_accounts_panel():
    """يعيد فقرة جدول الحسابات فقط — تُستخدم لتحديث الجدول بعد تعديل مستخدم من
    النافذة المنبثقة بدون تحميل الصفحة كاملة."""
    return _users_accounts_fragment_response()


@app.route("/users", methods=["GET", "POST"])
@login_required
@require_permission("users.view")
def users():
    if request.method == "POST":
        if not has_permission(current_user(), "users.create"):
            abort(403)
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
        f = request.form
        name = f.get("name", "").strip()
        email = f.get("email", "").strip().lower()
        password = f.get("password", "")
        role = f.get("role", "staff")
        if not name or "@" not in email or len(password) < 8 or role not in valid_role_names():
            message, category = "تحقق من الاسم والبريد وكلمة المرور والصلاحية.", "error"
        elif not _can_manage_user(current_user(), None, role):
            message, category = "فقط مدير النظام يقدر ينشئ حساب مدير نظام.", "error"
        else:
            try:
                execute("""
                    INSERT INTO dbo.Users(Name,Email,PasswordHash,Role,IsActive)
                    VALUES(?,?,?,?,1)
                """, (name, email, generate_password_hash(password), role))
                message, category = "تم إنشاء المستخدم.", "success"
            except Exception:
                message, category = "البريد مستخدم مسبقًا أو تعذر إنشاء المستخدم.", "error"
        if is_ajax:
            return _users_accounts_fragment_response(message, category)
        flash(message, category)
        return redirect(url_for("users"))

    active_tab = request.args.get("tab", "users")
    ctx = {**_users_accounts_context(), **_users_roles_context()}
    return render_template("users.html", active_tab=active_tab, **ctx)


@app.post("/users/roles/create")
@login_required
@require_permission("users.manage_permissions")
def role_create():
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    name = (request.form.get("name") or "").strip().lower()
    label = (request.form.get("label") or "").strip()
    name = re.sub(r"[^a-z0-9_]+", "_", name).strip("_")
    if not name or not label:
        message, category = "اسم الدور (بالإنجليزية) والاسم الظاهر مطلوبان.", "error"
    elif name in ROLE_RANK:
        message, category = "هذا الاسم محجوز لأحد الأدوار الأساسية، اختر اسمًا آخر.", "error"
    else:
        try:
            execute("INSERT INTO dbo.Roles(Name,Label,IsSystem) VALUES(?,?,0)", (name, label))
            audit("إنشاء دور مخصص", "role", None, label)
            message, category = "تم إنشاء الدور. حدّد صلاحياته من مصفوفة الصلاحيات أدناه.", "success"
        except Exception:
            message, category = "تعذر إنشاء الدور (قد يكون الاسم مستخدمًا مسبقًا).", "error"
    if is_ajax:
        return _users_roles_fragment_response(message, category)
    flash(message, category)
    return redirect(url_for("users", tab="roles"))


def _target_user_role(user_id):
    row = fetchone("SELECT Role AS role FROM dbo.Users WHERE Id=?", (user_id,))
    return row["role"] if row else None


def _can_manage_user(me, target_role, new_role=None):
    """مدير النظام (admin) فقط يقدر يعدّل حساب admin آخر أو يمنح دور admin.
    بدون هذا الشرط، من يملك صلاحية users.edit (لو أُعطيت لدور مخصص) يقدر يرفع
    حساب أي شخص — أو حسابًا آخر يتحكم به — إلى مدير النظام أو يغيّر كلمة مرور المدير."""
    if me and me.get("role") == "admin":
        return True
    return target_role != "admin" and new_role != "admin"


def _ajax_or_redirect(message, category, endpoint, **kwargs):
    """يرجع استجابة AJAX خفيفة (بدون تحديث الصفحة) عند الطلبات المرسلة عبر
    fetch (X-Requested-With)، وإلا يسلك السلوك الأصلي المضمون: flash + redirect
    كامل — نفس مبدأ التحديث الجزئي المطبّق على قوائم الفرز والملاحظات."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"message": message, "category": category})
    flash(message, category)
    return redirect(url_for(endpoint, **kwargs))


@app.post("/users/roles/<role_name>/permissions")
@login_required
@require_permission("users.manage_permissions")
def role_permissions_save(role_name):
    if role_name not in valid_role_names():
        abort(404)
    me = current_user()
    if me["role"] != "admin" and role_name == me["role"]:
        # تعديل صلاحيات الدور الذي يحمله المستخدم نفسه = منح نفسه صلاحيات إضافية
        return _ajax_or_redirect("لا يمكنك تعديل صلاحيات الدور الذي يحمله حسابك.", "error", "users", tab="roles")
    selected = set(request.form.getlist("perm"))
    valid_keys = set(_all_permission_keys())
    selected &= valid_keys
    statements = [("DELETE FROM dbo.RolePermissions WHERE RoleName=?", (role_name,))]
    for perm_key in selected:
        statements.append(("INSERT INTO dbo.RolePermissions(RoleName,PermKey) VALUES(?,?)", (role_name, perm_key)))
    execute_many(statements)
    audit("تعديل صلاحيات دور", "role", None, role_name)
    return _ajax_or_redirect("تم حفظ صلاحيات الدور بنجاح.", "success", "users", tab="roles")


@app.post("/users/<int:user_id>/permissions")
@login_required
@require_permission("users.manage_permissions")
def user_permissions_save(user_id):
    me = current_user()
    if me["role"] != "admin" and (me["id"] == user_id or not _can_manage_user(me, _target_user_role(user_id))):
        return _ajax_or_redirect("ليست لديك صلاحية تعديل صلاحيات هذا الحساب.", "error", "users")
    valid_keys = set(_all_permission_keys())
    statements = [("DELETE FROM dbo.UserPermissions WHERE UserId=?", (user_id,))]
    for perm_key in valid_keys:
        effect = (request.form.get(f"override__{perm_key}") or "default").strip()
        if effect in ("allow", "deny"):
            statements.append((
                "INSERT INTO dbo.UserPermissions(UserId,PermKey,Effect) VALUES(?,?,?)",
                (user_id, perm_key, effect),
            ))
    execute_many(statements)
    audit("تعديل صلاحيات مستخدم", "user", user_id, None)
    return _ajax_or_redirect("تم حفظ الصلاحيات الإضافية للمستخدم.", "success", "users")


@app.post("/users/<int:user_id>/toggle")
@login_required
@require_permission("users.edit")
def user_toggle(user_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    me = current_user()
    if me["id"] == user_id:
        if is_ajax:
            return _users_accounts_fragment_response("لا يمكنك إيقاف حسابك الحالي.", "error")
        flash("لا يمكنك إيقاف حسابك الحالي.", "error")
        return redirect(url_for("users"))
    if not _can_manage_user(me, _target_user_role(user_id)):
        if is_ajax:
            return _users_accounts_fragment_response("فقط مدير النظام يقدر يغيّر حالة حساب مدير النظام.", "error")
        flash("فقط مدير النظام يقدر يغيّر حالة حساب مدير النظام.", "error")
        return redirect(url_for("users"))
    execute("UPDATE dbo.Users SET IsActive=CASE WHEN IsActive=1 THEN 0 ELSE 1 END WHERE Id=?", (user_id,))
    if is_ajax:
        return _users_accounts_fragment_response("تم تحديث حالة الحساب.", "success")
    return redirect(url_for("users"))


@app.post("/users/<int:user_id>/reset-password")
@login_required
@require_permission("users.edit")
def reset_password(user_id):
    password = request.form.get("password", "")
    if not _can_manage_user(current_user(), _target_user_role(user_id)):
        flash("فقط مدير النظام يقدر يغيّر كلمة مرور مدير النظام.", "error")
    elif len(password) < 8:
        flash("كلمة المرور الجديدة لا تقل عن 8 أحرف.", "error")
    else:
        new_hash = generate_password_hash(password)
        execute("UPDATE dbo.Users SET PasswordHash=? WHERE Id=?", (new_hash, user_id))
        if session.get("user_id") == user_id:
            session["pwf"] = _password_fingerprint(new_hash)  # يبقى المستخدم داخل جلسته الحالية فقط
        audit("تغيير كلمة مرور مستخدم", "user", user_id, None)
        flash("تم تغيير كلمة المرور.", "success")
    return redirect(url_for("users"))


@app.post("/users/<int:user_id>/edit")
@login_required
@require_permission("users.edit")
def user_edit(user_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    f = request.form
    name = f.get("name", "").strip()
    email = f.get("email", "").strip().lower()
    role = f.get("role", "staff")
    password = f.get("password", "").strip()

    def respond(message, category):
        if is_ajax:
            return jsonify({"message": message, "category": category})
        flash(message, category)
        return redirect(url_for("users"))

    if not name or "@" not in email or role not in valid_role_names():
        return respond("تحقق من الاسم والبريد والصلاحية.", "error")
    if password and len(password) < 8:
        return respond("كلمة المرور الجديدة لا تقل عن 8 أحرف.", "error")

    me = current_user()
    if me["id"] == user_id and role != me["role"]:
        return respond("لا يمكنك تغيير صلاحية حسابك الحالي.", "error")
    if not _can_manage_user(me, _target_user_role(user_id), role):
        return respond("فقط مدير النظام يقدر يعدّل حساب مدير النظام أو يمنح دور مدير النظام.", "error")

    try:
        if password:
            new_hash = generate_password_hash(password)
            execute("""
                UPDATE dbo.Users SET Name=?,Email=?,Role=?,PasswordHash=? WHERE Id=?
            """, (name, email, role, new_hash, user_id))
            if me["id"] == user_id:
                session["pwf"] = _password_fingerprint(new_hash)
        else:
            execute("""
                UPDATE dbo.Users SET Name=?,Email=?,Role=? WHERE Id=?
            """, (name, email, role, user_id))
        audit("تعديل مستخدم", "user", user_id, name)
        return respond("تم حفظ تعديلات المستخدم.", "success")
    except Exception:
        return respond("البريد مستخدم مسبقًا أو تعذر حفظ التعديلات.", "error")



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


def _report_browser_executable():
    candidates=[]
    for cmd in ("chrome","chrome.exe","msedge","msedge.exe","chromium","chromium.exe"):
        found=shutil.which(cmd)
        if found: candidates.append(Path(found))
    pf=os.environ.get("PROGRAMFILES",r"C:\\Program Files")
    pfx=os.environ.get("PROGRAMFILES(X86)",r"C:\\Program Files (x86)")
    local=os.environ.get("LOCALAPPDATA","")
    candidates += [Path(pf)/"Google/Chrome/Application/chrome.exe",Path(pfx)/"Google/Chrome/Application/chrome.exe",Path(local)/"Google/Chrome/Application/chrome.exe" if local else Path("__missing__"),Path(pf)/"Microsoft/Edge/Application/msedge.exe",Path(pfx)/"Microsoft/Edge/Application/msedge.exe"]
    for candidate in candidates:
        try:
            if candidate.exists(): return str(candidate)
        except OSError: pass
    return None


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


@app.get("/system/database")
@login_required
@require_permission("settings.system_control")
def database_info():
    counts = {
        "clients": fetchone("SELECT COUNT(*) AS c FROM dbo.Clients")["c"],
        "subscriptions": fetchone("SELECT COUNT(*) AS c FROM dbo.Subscriptions")["c"],
        "users": fetchone("SELECT COUNT(*) AS c FROM dbo.Users")["c"],
        "support_contracts": fetchone("SELECT COUNT(*) AS c FROM dbo.SupportContracts")["c"],
        "support_tickets": fetchone("SELECT COUNT(*) AS c FROM dbo.SupportTickets")["c"],
    }
    return render_template("database_info.html", counts=counts)


def _digits_only(value):
    return "".join(c for c in str(value or "") if c.isdigit())


def _new_invoice_number():
    return "INV-" + datetime.now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3).upper()


def _find_or_create_rasd_client(cur, company_name, email, mobile, commercial_registration=None, vat_number=None):
    """Find an existing RASD client by email or mobile, or create a new one — inside the
    caller's transaction (cur). Returns (client_id, created_bool)."""
    email = (email or "").strip().lower()
    mobile = (mobile or "").strip()
    mobile_digits = _digits_only(mobile)
    if email:
        cur.execute("SELECT TOP 1 Id FROM dbo.Clients WHERE CustomerType=N'RASD' AND LOWER(Email)=? ORDER BY Id", (email,))
        row = cur.fetchone()
        if row:
            return int(row[0]), False
    if len(mobile_digits) >= 7:
        # تضييق البحث في SQL بآخر 7 أرقام بدل جلب كل العملاء، ثم مطابقة الأرقام كاملة
        # في بايثون (لأن الجوال مخزّن بصيغ مختلفة: مسافات، +966، 05...).
        cur.execute(
            "SELECT Id, Mobile FROM dbo.Clients WHERE CustomerType=N'RASD' AND Mobile LIKE ? ORDER BY Id",
            (f"%{mobile_digits[-7:]}%",),
        )
        for row_id, row_mobile in cur.fetchall():
            if _digits_only(row_mobile) == mobile_digits:
                return int(row_id), False
    cur.execute("""
        INSERT INTO dbo.Clients(CompanyName,CommercialRegistration,VatNumber,Email,Mobile,CustomerType)
        OUTPUT INSERTED.Id
        VALUES(?,?,?,?,?,N'RASD')
    """, (
        company_name or email or mobile or "عميل رصد التواجد",
        (commercial_registration or "").strip() or None,
        (vat_number or "").strip() or None,
        email or None,
        mobile or None,
    ))
    return int(cur.fetchone()[0]), True


def _parse_iso_date(value):
    try:
        return datetime.strptime(str(value or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


@app.post("/api/v1/rasd-tawajud/subscriptions")
def webhook_rasd_tawajud_subscription():
    """يستقبل اشتراكات (وتجديدات) عملاء موقع رصد التواجد وينشئها/يحدّثها تلقائيًا مع فاتورة.

    Auth: header X-API-Key يطابق الإعداد webhook_api_key، والتكامل مفعّل (webhook_api_enabled=1).
    Body (JSON): company_name, email, mobile, commercial_registration?, vat_number?,
                 start_date, end_date (YYYY-MM-DD), employee_count?, amount, currency?, payment_reference?, product?
    السلوك: يبحث عن العميل ببريده/جواله وينشئه تلقائيًا إن لم يوجد. إن كان لديه اشتراك سابق لنفس
    المنتج (تجديد) يحدّث تواريخه؛ غير ذلك ينشئ اشتراكًا جديدًا. ثم يسجّل فاتورة دفع.
    - كل الخطوات في transaction واحدة: إما تُحفظ كلها أو لا يُحفظ شيء.
    - إعادة إرسال نفس payment_reference (Retry من الموقع) لا تنشئ فاتورة مكررة، بل ترجع
      نفس النتيجة السابقة مع "duplicate": true.
    """
    if get_setting("webhook_api_enabled") != "1":
        return jsonify({"ok": False, "error": "التكامل غير مفعّل حاليًا من إعدادات النظام."}), 403

    configured_key = get_setting("webhook_api_key") or ""
    provided_key = request.headers.get("X-API-Key", "")
    if not configured_key or not secrets.compare_digest(provided_key, configured_key):
        return jsonify({"ok": False, "error": "مفتاح API غير صحيح."}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "يجب إرسال JSON صالح."}), 400

    def text(key, limit):
        return str(payload.get(key) or "").strip()[:limit]

    company_name = text("company_name", 300)
    email = text("email", 320)
    mobile = text("mobile", 80)
    commercial_registration = text("commercial_registration", 80)
    vat_number = text("vat_number", 80)
    product = text("product", 120) or "رصد التواجد"
    currency = (text("currency", 10) or "SAR").upper()
    payment_reference = text("payment_reference", 200) or None

    if not email and not mobile:
        return jsonify({"ok": False, "error": "يجب إرسال email أو mobile لتحديد العميل."}), 400
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"ok": False, "error": "صيغة email غير صحيحة."}), 400
    start_date = _parse_iso_date(payload.get("start_date"))
    end_date = _parse_iso_date(payload.get("end_date"))
    if not start_date or not end_date:
        return jsonify({"ok": False, "error": "يجب إرسال start_date و end_date بصيغة YYYY-MM-DD."}), 400
    if end_date < start_date:
        return jsonify({"ok": False, "error": "end_date قبل start_date."}), 400

    employee_count = payload.get("employee_count")
    if employee_count is not None:
        try:
            employee_count = int(employee_count)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "employee_count يجب أن يكون رقمًا صحيحًا."}), 400
        if employee_count < 0 or employee_count > 1_000_000:
            return jsonify({"ok": False, "error": "employee_count خارج النطاق المسموح."}), 400
    try:
        amount = round(float(payload.get("amount") or 0), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "amount يجب أن يكون رقمًا."}), 400
    if amount < 0 or amount >= 10_000_000_000:
        return jsonify({"ok": False, "error": "amount خارج النطاق المسموح."}), 400

    with connect() as con:
        cur = con.cursor()
        if payment_reference:
            # UPDLOCK+HOLDLOCK: لو وصل نفس الطلب مرتين بنفس اللحظة، الثاني ينتظر الأول
            # ثم يجد فاتورته بدل ما ينشئ فاتورة ثانية.
            cur.execute("""
                SELECT TOP 1 Id, ClientId, SubscriptionId, InvoiceNumber
                FROM dbo.Invoices WITH (UPDLOCK, HOLDLOCK)
                WHERE PaymentReference=? AND Source=N'رصد التواجد'
                ORDER BY Id
            """, (payment_reference,))
            dup = cur.fetchone()
            if dup:
                con.commit()
                return jsonify({
                    "ok": True, "duplicate": True,
                    "client_id": int(dup[1]), "client_created": False,
                    "subscription_id": int(dup[2]) if dup[2] is not None else None,
                    "renewed": False, "invoice_id": int(dup[0]), "invoice_number": dup[3],
                }), 200

        client_id, client_created = _find_or_create_rasd_client(
            cur, company_name, email, mobile, commercial_registration, vat_number
        )
        if employee_count is not None:
            cur.execute("UPDATE dbo.Clients SET EmployeeCount=? WHERE Id=?", (employee_count, client_id))

        cur.execute(
            "SELECT TOP 1 Id FROM dbo.Subscriptions WHERE ClientId=? AND Product=? ORDER BY Id DESC",
            (client_id, product),
        )
        existing_sub = cur.fetchone()
        renewed = bool(existing_sub)
        if existing_sub:
            subscription_id = int(existing_sub[0])
            cur.execute(
                "UPDATE dbo.Subscriptions SET SourceStatus=N'فعال', StartDate=?, EndDate=? WHERE Id=?",
                (start_date, end_date, subscription_id),
            )
        else:
            cur.execute("""
                INSERT INTO dbo.Subscriptions(ClientId,Product,SubscriptionType,SourceStatus,StartDate,EndDate)
                OUTPUT INSERTED.Id
                VALUES(?,?,N'مدفوع',N'فعال',?,?)
            """, (client_id, product, start_date, end_date))
            subscription_id = int(cur.fetchone()[0])

        invoice_number = _new_invoice_number()
        cur.execute("""
            INSERT INTO dbo.Invoices(ClientId,SubscriptionId,InvoiceNumber,Amount,Currency,PaymentReference,Source,IssuedAt)
            OUTPUT INSERTED.Id
            VALUES(?,?,?,?,?,?,N'رصد التواجد',SYSDATETIME())
        """, (client_id, subscription_id, invoice_number, amount, currency, payment_reference))
        invoice_id = int(cur.fetchone()[0])
        con.commit()

    try:
        audit(
            "تجديد اشتراك عبر واجهة رصد التواجد" if renewed else "إنشاء اشتراك عبر واجهة رصد التواجد",
            "subscription", subscription_id,
            f"عميل #{client_id} — {product} — فاتورة {invoice_number} بقيمة {amount} {currency}",
        )
    except Exception:
        pass  # السجل لا يجب أن يُفشل عملية دفع تمت بنجاح

    return jsonify({
        "ok": True,
        "duplicate": False,
        "client_id": client_id,
        "client_created": client_created,
        "subscription_id": subscription_id,
        "renewed": renewed,
        "invoice_id": invoice_id,
        "invoice_number": invoice_number,
    }), 200


# ===========================================================================
# تقرير المتطلبات - رصد التواجد — سجل متطلبات/تحسينات يُدخله المستخدم يدويًا،
# قابل للتعديل، يحفظ آخر من عدّل ومتى، ويُستخدم لاحقًا لتوليد تقرير مصنّف حسب
# أقسام يختارها المستخدم بنفسه وقت توليد كل تقرير (وليس تصنيفًا ثابتًا مخزّنًا).
# ===========================================================================

REQUIREMENT_STATUS_OPTIONS = ["غير مرفوع", "مرفوع", "معتمد", "مرفوض"]
REQUIREMENT_PRIORITY_OPTIONS = ["منخفضة", "متوسطة", "عالية", "حرجة"]
REQUIREMENT_TYPE_OPTIONS = ["مشكلة", "تحسين", "جديد"]
REQUIREMENT_EXECUTION_STATUS_OPTIONS = ["قيد الدراسة", "قيد التنفيذ", "منفذ", "مؤجل", "غير منفذ"]
REQUIREMENT_RELEASE_STATUS_OPTIONS = ["نسخة stage", "تم النشر"]

# الأنظمة التي يُتابَع لها سجل متطلبات — كل نظام له تاب مستقل في الصفحة وتقرير
# مستقل عند التوليد. الترتيب هنا هو ترتيب ظهور التابات.
REQUIREMENT_SYSTEMS = ["رصد التواجد", "رصد الفوترة", "رصد اللجان"]
DEFAULT_REQUIREMENT_SYSTEM = REQUIREMENT_SYSTEMS[0]


def _normalize_requirement_system(value):
    """يرجّع اسم نظام صالح دائمًا. أي قيمة فاضية أو غير معروفة (رابط قديم
    محفوظ، أو صف قديم قبل إضافة عمود النظام) ترجع للنظام الافتراضي بدل ما
    تعطي صفحة فاضية."""
    value = (value or "").strip()
    return value if value in REQUIREMENT_SYSTEMS else DEFAULT_REQUIREMENT_SYSTEM

# أقسام التقرير — تُختار يدويًا لكل عنصر عند توليد كل تقرير (نفس فكرة تقرير
# "رصد التواجد" الدوري)، وليست حقلاً ثابتًا يُخزَّن مع المتطلب.
REQUIREMENT_REPORT_SECTIONS = [
    ("urgent", "مشاكل تحتاج معالجة - أولوية عاجلة للتشغيل"),
    ("features", "ميزات إضافية وتحسينات تطويرية"),
    ("upgrade", "جدولة ترقية النظام"),
]
REQUIREMENT_REPORT_SECTION_LABELS = dict(REQUIREMENT_REPORT_SECTIONS)
_ARABIC_MONTHS = [
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
]


def _arabic_month_name(d):
    if not d:
        return None
    return _ARABIC_MONTHS[d.month - 1]


def _requirement_suggest_section(requirement_type):
    """اقتراح افتراضي فقط (يظهر كقيمة مبدئية في قائمة الاختيار عند بناء
    التقرير) — المستخدم يقدر يغيّره بحرية لكل تقرير، تمامًا كما طلب."""
    if requirement_type == "مشكلة":
        return "urgent"
    if requirement_type in ("تحسين", "جديد"):
        return "features"
    return ""


# ترتيب عرض المتطلبات: الصفوف بدون ترتيب يدوي (SortOrder IS NULL — كل الصفوف
# القديمة وأي متطلب جديد) أولاً بنفس الترتيب السابق تمامًا (الأحدث تاريخًا)،
# ثم الصفوف المرتبة يدويًا بالسحب والإفلات حسب SortOrder. يُستخدم نفس الترتيب
# في صفحة السجل وصفحة بناء التقرير وفي التحقق عند حفظ الترتيب.
_REQUIREMENT_ORDER_SQL = (
    "CASE WHEN r.SortOrder IS NULL THEN 0 ELSE 1 END, r.SortOrder ASC, "
    "r.RequirementDate DESC, r.Id DESC"
)


def _requirement_row_query(extra_where="", params=(), offset=None, limit=None):
    """يبني استعلام سجل المتطلبات. بدون offset/limit يرجع كل الصفوف المطابقة
    (تُستخدم هكذا في صفحة بناء التقرير/الطباعة حيث يحتاج المستخدم كل العناصر
    أمامه ليختار منها). مع تمرير offset/limit يُضاف OFFSET...FETCH NEXT لصفحة
    واحدة فقط (تُستخدم في صفحة سجل المتطلبات الرئيسية لدعم الترقيم)."""
    paging_sql = " OFFSET ? ROWS FETCH NEXT ? ROWS ONLY" if limit is not None else ""
    sql = f"""
        SELECT r.Id AS id, r.ClientOrTeam AS client_or_team, r.RequirementText AS requirement_text,
               r.Status AS status, r.Priority AS priority, r.RequirementType AS requirement_type,
               r.Goal AS goal, r.ProposedSolution AS proposed_solution,
               r.RequirementDate AS requirement_date, r.MonthLabel AS month_label, r.Sprint AS sprint,
               r.ExecutionStatus AS execution_status, r.ExecutionDate AS execution_date,
               r.ReleaseStatus AS release_status, r.Comment AS comment,
               r.SystemName AS system_name,
               (SELECT COUNT(*) FROM dbo.RequirementAttachments a WHERE a.RequirementId = r.Id AND a.IsDeleted = 0) AS attachment_count,
               r.LastReportSection AS last_report_section,
               r.CreatedAt AS created_at, cu.Name AS created_by_name,
               r.UpdatedAt AS updated_at, uu.Name AS updated_by_name
        FROM dbo.RequirementLog r
        LEFT JOIN dbo.Users cu ON cu.Id = r.CreatedBy
        LEFT JOIN dbo.Users uu ON uu.Id = r.UpdatedBy
        WHERE r.IsDeleted = 0 {extra_where}
        ORDER BY {_REQUIREMENT_ORDER_SQL}{paging_sql}
    """
    call_params = list(params)
    if limit is not None:
        call_params += [offset or 0, limit]
    return fetchall(sql, tuple(call_params))


def _requirement_count(extra_where="", params=()):
    row = fetchone(
        f"SELECT COUNT(*) AS c FROM dbo.RequirementLog r WHERE r.IsDeleted = 0 {extra_where}",
        tuple(params),
    )
    return row["c"] if row else 0


def _requirement_system_where(system):
    """شرط تصفية المتطلبات على نظام واحد. النظام الافتراضي يشمل أيضًا الصفوف
    التي لم يُسجَّل لها نظام (صفوف قديمة أو مُدخلة قبل هذا التحديث) حتى لا
    يختفي أي متطلب موجود من الصفحة بأي حال."""
    if system == DEFAULT_REQUIREMENT_SYSTEM:
        return " AND (r.SystemName=? OR r.SystemName IS NULL OR LTRIM(RTRIM(r.SystemName))=N'')", [system]
    return " AND r.SystemName=?", [system]


def _requirement_system_counts():
    """عدد المتطلبات في كل نظام — يظهر كعدّاد بجانب اسم التاب."""
    counts = {}
    for system in REQUIREMENT_SYSTEMS:
        where, params = _requirement_system_where(system)
        counts[system] = _requirement_count(where, tuple(params))
    return counts


def _requirements_filters():
    return {
        "system": _normalize_requirement_system(request.values.get("system")),
        "status": (request.values.get("status") or "").strip(),
        "priority": (request.values.get("priority") or "").strip(),
        "requirement_type": (request.values.get("requirement_type") or "").strip(),
        "execution_status": (request.values.get("execution_status") or "").strip(),
        "q": (request.values.get("q") or "").strip(),
    }


def _requirements_context():
    filters = _requirements_filters()
    where, params = _requirement_system_where(filters["system"])
    if filters["status"]:
        where += " AND r.Status=?"; params.append(filters["status"])
    if filters["priority"]:
        where += " AND r.Priority=?"; params.append(filters["priority"])
    if filters["requirement_type"]:
        where += " AND r.RequirementType=?"; params.append(filters["requirement_type"])
    if filters["execution_status"]:
        where += " AND r.ExecutionStatus=?"; params.append(filters["execution_status"])
    if filters["q"]:
        where += " AND (r.RequirementText LIKE ? OR r.ClientOrTeam LIKE ? OR r.Goal LIKE ?)"
        like = f"%{filters['q']}%"
        params += [like, like, like]

    try:
        page = max(int(request.values.get("page", "1") or 1), 1)
    except (TypeError, ValueError):
        page = 1
    default_per_page = min(max(get_int_setting("page_size", 20), 10), 100)
    try:
        requested_per_page = int(request.values.get("per_page", default_per_page) or default_per_page)
    except (TypeError, ValueError):
        requested_per_page = default_per_page
    per_page = requested_per_page if requested_per_page in {10, 20, 50, 100} else default_per_page

    total = _requirement_count(where, tuple(params))
    pages = max((total + per_page - 1) // per_page, 1)
    if page > pages:
        page = pages
    offset = (page - 1) * per_page
    rows = _requirement_row_query(where, tuple(params), offset=offset, limit=per_page)

    return {
        "requirements": rows,
        "filters": filters,
        "systems": REQUIREMENT_SYSTEMS,
        "current_system": filters["system"],
        "system_counts": _requirement_system_counts(),
        "status_options": REQUIREMENT_STATUS_OPTIONS,
        "priority_options": REQUIREMENT_PRIORITY_OPTIONS,
        "type_options": REQUIREMENT_TYPE_OPTIONS,
        "execution_status_options": REQUIREMENT_EXECUTION_STATUS_OPTIONS,
        "release_status_options": REQUIREMENT_RELEASE_STATUS_OPTIONS,
        "total": total,
        "page": page,
        "pages": pages,
        "per_page": per_page,
        "offset": offset,
        "page_start": max(1, page - 2),
        "page_end": min(pages, page + 2),
    }


def _requirements_fragment_response(toast_message=None, toast_category="success"):
    html = render_template("_requirements_panel.html", **_requirements_context())
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


def _requirement_form_fields():
    requirement_date = safe_date(request.form.get("requirement_date"))
    execution_date = safe_date(request.form.get("execution_date"))
    month_label = (request.form.get("month_label") or "").strip() or _arabic_month_name(requirement_date)
    return {
        "system_name": _normalize_requirement_system(request.form.get("system_name")),
        "client_or_team": (request.form.get("client_or_team") or "").strip() or None,
        "requirement_text": (request.form.get("requirement_text") or "").strip(),
        "status": (request.form.get("status") or "").strip() or None,
        "priority": (request.form.get("priority") or "").strip() or None,
        "requirement_type": (request.form.get("requirement_type") or "").strip() or None,
        "goal": (request.form.get("goal") or "").strip() or None,
        "proposed_solution": (request.form.get("proposed_solution") or "").strip() or None,
        "requirement_date": requirement_date,
        "month_label": month_label,
        "sprint": (request.form.get("sprint") or "").strip() or None,
        "execution_status": (request.form.get("execution_status") or "").strip() or None,
        "execution_date": execution_date,
        "release_status": (request.form.get("release_status") or "").strip() or None,
        "comment": (request.form.get("comment") or "").strip() or None,
    }


@app.get("/requirements")
@login_required
@require_permission("requirements.view")
def requirements():
    context = _requirements_context()
    # طلب AJAX (روابط الترقيم/الفلترة عبر ds-ajax-list.js) يجب أن يرجع مقطع
    # الجدول (panel) فقط، تمامًا مثل صفحة الاشتراكات (_render_subscription_list).
    # بدون هذا الفرع، كان الرابط نفسه يرجع الصفحة كاملة (بما فيها القائمة
    # الجانبية وشريط العنوان) فتُحقن داخل الحاوية الجزئية نفسها، فتظهر عناصر
    # الصفحة مكررة (Duplicate) عند الضغط على أي رقم صفحة أو رابط ترقيم.
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return Response(render_template("_requirements_panel.html", **context), mimetype="text/html")
    return render_template("requirements.html", **context)


@app.post("/requirements/add")
@login_required
@require_permission("requirements.manage")
def requirement_add():
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    fields = _requirement_form_fields()
    if not fields["requirement_text"]:
        message, category = "اكتب نص المتطلب.", "error"
    else:
        me = current_user()
        execute(
            """
            INSERT INTO dbo.RequirementLog(
                ClientOrTeam, RequirementText, Status, Priority, RequirementType, Goal,
                ProposedSolution, RequirementDate, MonthLabel, Sprint, ExecutionStatus,
                ExecutionDate, ReleaseStatus, Comment, SystemName, CreatedBy
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                fields["client_or_team"], fields["requirement_text"], fields["status"], fields["priority"],
                fields["requirement_type"], fields["goal"], fields["proposed_solution"], fields["requirement_date"],
                fields["month_label"], fields["sprint"], fields["execution_status"], fields["execution_date"],
                fields["release_status"], fields["comment"], fields["system_name"], me["id"],
            ),
        )
        audit("إضافة متطلب", "requirement", None, fields["requirement_text"][:120])
        message, category = "تمت إضافة المتطلب بنجاح.", "success"
    if is_ajax:
        return jsonify({"message": message, "category": category})
    flash(message, category)
    return redirect(url_for("requirements", system=_normalize_requirement_system(request.values.get("system_name") or request.values.get("system"))))


@app.get("/requirements/panel")
@login_required
@require_permission("requirements.view")
def requirements_panel():
    return Response(render_template("_requirements_panel.html", **_requirements_context()), mimetype="text/html")


@app.post("/requirements/<int:requirement_id>/edit")
@login_required
@require_permission("requirements.manage")
def requirement_edit(requirement_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    existing = fetchone("SELECT Id, SystemName FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0", (requirement_id,))
    if not existing:
        abort(404)
    fields = _requirement_form_fields()
    # لو انتقل المتطلب لنظام آخر، رقم ترتيبه القديم لا معنى له في النظام الجديد،
    # فيُصفَّر ليظهر أعلى قائمة النظام الجديد مثل أي متطلب جديد.
    system_changed = _normalize_requirement_system(existing.get("SystemName")) != fields["system_name"]
    if not fields["requirement_text"]:
        message, category = "اكتب نص المتطلب.", "error"
    else:
        me = current_user()
        execute(
            """
            UPDATE dbo.RequirementLog SET
                ClientOrTeam=?, RequirementText=?, Status=?, Priority=?, RequirementType=?, Goal=?,
                ProposedSolution=?, RequirementDate=?, MonthLabel=?, Sprint=?, ExecutionStatus=?,
                ExecutionDate=?, ReleaseStatus=?, Comment=?, SystemName=?, UpdatedBy=?, UpdatedAt=SYSDATETIME(),
                SortOrder=CASE WHEN ?=1 THEN NULL ELSE SortOrder END
            WHERE Id=?
            """,
            (
                fields["client_or_team"], fields["requirement_text"], fields["status"], fields["priority"],
                fields["requirement_type"], fields["goal"], fields["proposed_solution"], fields["requirement_date"],
                fields["month_label"], fields["sprint"], fields["execution_status"], fields["execution_date"],
                fields["release_status"], fields["comment"], fields["system_name"], me["id"],
                1 if system_changed else 0, requirement_id,
            ),
        )
        audit("تعديل متطلب", "requirement", requirement_id, fields["requirement_text"][:120])
        message, category = "تم حفظ تعديلات المتطلب.", "success"
    if is_ajax:
        return jsonify({"message": message, "category": category})
    flash(message, category)
    return redirect(url_for("requirements", system=_normalize_requirement_system(request.values.get("system_name") or request.values.get("system"))))


# صفحة توليد التقرير ترسل كل صفوف النظام دفعة واحدة، لذلك الحد أعلى من حجم صفحة السجل.
REQUIREMENT_REORDER_MAX_ROWS = 5000



class _ReorderConflict(Exception):
    pass



def _apply_requirement_reorder(system, old_ids, new_ids):
    """يحفظ ترتيبًا جديدًا لمجموعة صفوف متتالية (الصفحة المعروضة) داخل نظام واحد.

    old_ids: معرّفات الصفوف كما كانت معروضة قبل السحب (بالترتيب).
    new_ids: نفس المعرّفات بالترتيب الجديد بعد الإفلات.

    يقرأ الترتيب الحالي الكامل للنظام داخل نفس المعاملة (مع قفل الصفوف)،
    ويتأكد أن old_ids ما زالت متتالية وبنفس الترتيب — أي أن ما رآه المستخدم
    هو الحالة الحالية فعلاً (لم يُضف/يُحذف/يُرتَّب شيء من مستخدم آخر بينها).
    إن لم تكن كذلك يرفع _ReorderConflict ولا يُحفظ أي شيء. بعدها يُعاد ترقيم
    كل صفوف النظام 1..N في معاملة واحدة (كلها أو لا شيء). لا يغيّر المحتوى
    ولا Id ولا UpdatedAt/UpdatedBy — ترتيب العرض فقط."""
    where, params = _requirement_system_where(system)
    with connect() as con:
        cur = con.cursor()
        cur.execute(
            f"SELECT r.Id FROM dbo.RequirementLog r WITH (UPDLOCK, HOLDLOCK) "
            f"WHERE r.IsDeleted = 0 {where} ORDER BY {_REQUIREMENT_ORDER_SQL}",
            tuple(params),
        )
        current = [int(row[0]) for row in cur.fetchall()]
        if not old_ids or old_ids[0] not in current:
            raise _ReorderConflict()
        start = current.index(old_ids[0])
        if current[start:start + len(old_ids)] != old_ids:
            raise _ReorderConflict()
        updated = current[:start] + new_ids + current[start + len(old_ids):]
        cur.executemany(
            "UPDATE dbo.RequirementLog SET SortOrder=? WHERE Id=? AND IsDeleted=0",
            [(index + 1, rid) for index, rid in enumerate(updated)],
        )
        con.commit()
    return updated



@app.post("/requirements/reorder")
@login_required
@require_permission("requirements.manage")
def requirements_reorder():
    payload = request.get_json(silent=True) or {}
    system = _normalize_requirement_system(payload.get("system"))
    try:
        old_ids = [int(x) for x in (payload.get("old_ids") or [])]
        new_ids = [int(x) for x in (payload.get("new_ids") or [])]
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "بيانات الترتيب غير صالحة.", "category": "error"}), 400
    if (
        len(old_ids) < 2
        or len(old_ids) > REQUIREMENT_REORDER_MAX_ROWS
        or len(set(old_ids)) != len(old_ids)
        or sorted(old_ids) != sorted(new_ids)
    ):
        return jsonify({"ok": False, "message": "بيانات الترتيب غير صالحة.", "category": "error"}), 400
    if old_ids == new_ids:
        return jsonify({"ok": True, "message": "لم يتغير الترتيب.", "category": "success"})
    try:
        _apply_requirement_reorder(system, old_ids, new_ids)
    except _ReorderConflict:
        return jsonify({
            "ok": False,
            "message": "تغيّرت قائمة المتطلبات منذ فتح الصفحة، فلم يُحفظ الترتيب. تم تحديث الجدول، أعد المحاولة.",
            "category": "error",
        }), 409
    except Exception:
        app.logger.exception("requirements reorder failed")
        return jsonify({"ok": False, "message": "تعذّر حفظ الترتيب. لم يتغير شيء، حاول مرة أخرى.", "category": "error"}), 500
    moved = next((rid for i, rid in enumerate(new_ids) if old_ids[i] != rid), None)
    try:
        audit("إعادة ترتيب المتطلبات", "requirement", moved, f"{system}")
    except Exception:
        app.logger.exception("audit for requirements reorder failed")
    return jsonify({"ok": True, "message": "تم حفظ الترتيب الجديد.", "category": "success"})


@app.post("/requirements/<int:requirement_id>/delete")
@login_required
@require_permission("requirements.manage")
def requirement_delete(requirement_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    row = fetchone("SELECT Id, RequirementText FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0", (requirement_id,))
    if not row:
        abort(404)
    me = current_user()
    execute(
        "UPDATE dbo.RequirementLog SET IsDeleted=1, UpdatedBy=?, UpdatedAt=SYSDATETIME() WHERE Id=?",
        (me["id"], requirement_id),
    )
    audit("حذف متطلب", "requirement", requirement_id, (row["RequirementText"] or "")[:120])
    if is_ajax:
        return _requirements_fragment_response("تم حذف المتطلب.", "success")
    flash("تم حذف المتطلب.", "success")
    return redirect(url_for("requirements", system=_normalize_requirement_system(request.values.get("system_name") or request.values.get("system"))))


# ===========================================================================
# مرفقات الصور للمتطلبات (صور فقط: JPG / PNG) — تظهر في ملحق تقرير المتطلبات
# ===========================================================================
REQ_ATTACH_MAX_BYTES = 5 * 1024 * 1024
REQ_ATTACH_LAYOUTS = {"single": 1, "double": 2, "triple": 3}
REQ_ATTACH_LAYOUT_LABELS = {"single": "صورة واحدة بالصفحة", "double": "صورتان بالصفحة", "triple": "ثلاث صور بالصفحة"}


def _requirement_or_404(requirement_id):
    row = fetchone("SELECT Id AS id, RequirementText AS requirement_text FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0", (requirement_id,))
    if not row:
        abort(404)
    return row


def _detect_image_type(data):
    """يتحقق من محتوى الملف الفعلي (وليس اسمه فقط) — يرجّع (ext, content_type) أو None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg", "image/jpeg"
    return None


@app.get("/requirements/<int:requirement_id>/attachments")
@login_required
@require_permission("requirements.manage")
def requirement_attachments(requirement_id):
    req = _requirement_or_404(requirement_id)
    rows = fetchall(
        "SELECT Id AS id, FileName AS file_name, SizeBytes AS size_bytes, Layout AS layout, CreatedAt AS created_at "
        "FROM dbo.RequirementAttachments WHERE RequirementId=? AND IsDeleted=0 ORDER BY Id",
        (requirement_id,),
    )
    return render_template("requirement_attachments.html", requirement=req, attachments=rows,
                           layouts=REQ_ATTACH_LAYOUT_LABELS, max_mb=REQ_ATTACH_MAX_BYTES // (1024 * 1024))


@app.post("/requirements/<int:requirement_id>/attachments/upload")
@login_required
@require_permission("requirements.manage")
def requirement_attachment_upload(requirement_id):
    _requirement_or_404(requirement_id)
    f = request.files.get("file")
    layout = (request.form.get("layout") or "single").strip()
    if layout not in REQ_ATTACH_LAYOUTS:
        layout = "single"
    if not f or not f.filename:
        flash("اختر ملف صورة أولاً.", "error")
        return redirect(url_for("requirement_attachments", requirement_id=requirement_id))
    data = f.read(REQ_ATTACH_MAX_BYTES + 1)
    if len(data) > REQ_ATTACH_MAX_BYTES:
        flash(f"حجم الصورة أكبر من الحد المسموح ({REQ_ATTACH_MAX_BYTES // (1024 * 1024)} ميجا).", "error")
        return redirect(url_for("requirement_attachments", requirement_id=requirement_id))
    detected = _detect_image_type(data)
    if not detected:
        flash("الملف ليس صورة صالحة. المسموح: JPG أو PNG فقط.", "error")
        return redirect(url_for("requirement_attachments", requirement_id=requirement_id))
    _ext, ctype = detected
    safe_name = os.path.basename(f.filename)[:255]
    me = current_user()
    execute(
        "INSERT INTO dbo.RequirementAttachments(RequirementId, FileName, ContentType, SizeBytes, Layout, Data, CreatedBy) "
        "VALUES(?,?,?,?,?,?,?)",
        (requirement_id, safe_name, ctype, len(data), layout, data, me["id"] if me else None),
    )
    audit("إضافة مرفق متطلب", "requirement", requirement_id, safe_name)
    flash("تم رفع الصورة.", "success")
    return redirect(url_for("requirement_attachments", requirement_id=requirement_id))


@app.post("/requirements/attachments/<int:attachment_id>/layout")
@login_required
@require_permission("requirements.manage")
def requirement_attachment_layout(attachment_id):
    row = fetchone("SELECT RequirementId AS rid FROM dbo.RequirementAttachments WHERE Id=? AND IsDeleted=0", (attachment_id,))
    if not row:
        abort(404)
    layout = (request.form.get("layout") or "single").strip()
    if layout not in REQ_ATTACH_LAYOUTS:
        layout = "single"
    execute("UPDATE dbo.RequirementAttachments SET Layout=? WHERE Id=?", (layout, attachment_id))
    flash("تم تحديث طريقة العرض.", "success")
    return redirect(url_for("requirement_attachments", requirement_id=row["rid"]))


@app.post("/requirements/attachments/<int:attachment_id>/delete")
@login_required
@require_permission("requirements.manage")
def requirement_attachment_delete(attachment_id):
    row = fetchone("SELECT RequirementId AS rid, FileName AS file_name FROM dbo.RequirementAttachments WHERE Id=? AND IsDeleted=0", (attachment_id,))
    if not row:
        abort(404)
    execute("UPDATE dbo.RequirementAttachments SET IsDeleted=1 WHERE Id=?", (attachment_id,))
    audit("حذف مرفق متطلب", "requirement", row["rid"], row["file_name"])
    flash("تم حذف المرفق.", "success")
    return redirect(url_for("requirement_attachments", requirement_id=row["rid"]))


@app.get("/requirements/attachments/<int:attachment_id>/file")
@login_required
@require_permission("requirements.view")
def requirement_attachment_file(attachment_id):
    row = fetchone("SELECT ContentType AS ctype, Data AS data FROM dbo.RequirementAttachments WHERE Id=? AND IsDeleted=0", (attachment_id,))
    if not row:
        abort(404)
    resp = Response(bytes(row["data"]), mimetype=row["ctype"])
    resp.headers["Cache-Control"] = "private, max-age=3600"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def _report_appendix_html(items_by_section):
    """يبني ملحق المرفقات: يجمع صور المتطلبات المختارة بنفس ترتيب التقرير، ويعرضها
    بالطريقة التي اختارها المستخدم لكل صورة (صورة / صورتان / ثلاث صور بالصفحة)."""
    import base64 as _b64
    esc = lambda v: html_lib.escape(str(v)) if v is not None else ""
    ordered = []
    for key, _label in REQUIREMENT_REPORT_SECTIONS:
        ordered.extend(items_by_section.get(key) or [])
    if not ordered:
        return ""
    ids = [int(it["id"]) for it in ordered]
    placeholders = ",".join("?" for _ in ids)
    rows = fetchall(
        f"SELECT Id AS id, RequirementId AS rid, FileName AS file_name, ContentType AS ctype, Layout AS layout, Data AS data "
        f"FROM dbo.RequirementAttachments WHERE IsDeleted=0 AND RequirementId IN ({placeholders}) ORDER BY Id",
        tuple(ids),
    )
    by_req = {}
    for r in rows:
        by_req.setdefault(r["rid"], []).append(r)
    if not by_req:
        return ""

    parts = ["<div class='appendix-title'><h2>ملحق: مرفقات المتطلبات</h2><p>صور داعمة للمتطلبات الواردة في التقرير</p></div>"]
    number = 0
    for item in ordered:
        number += 1
        atts = by_req.get(int(item["id"]))
        if not atts:
            continue
        head = (
            f"<div class='att-head'><span class='att-num'>#{number}</span>"
            f"<span class='att-text'>{esc((item.get('requirement_text') or '')[:220])}</span></div>"
        )
        # تقسيم المرفقات إلى صفحات حسب طريقة العرض لكل صورة (نفس المتطلب يتبع أول صورة)
        parts.append("<div class='att-group'>")
        i = 0
        while i < len(atts):
            layout = atts[i]["layout"] if atts[i]["layout"] in REQ_ATTACH_LAYOUTS else "single"
            per_page = REQ_ATTACH_LAYOUTS[layout]
            chunk = atts[i:i + per_page]
            imgs = []
            for a in chunk:
                b64 = _b64.b64encode(bytes(a["data"])).decode("ascii")
                imgs.append(f"<figure class='att-fig'><img src='data:{a['ctype']};base64,{b64}' alt='{esc(a['file_name'])}'></figure>")
            parts.append(f"<section class='att-page att-{layout}'>{head}<div class='att-grid'>{''.join(imgs)}</div></section>")
            i += per_page
        parts.append("</div>")
    return "".join(parts)


@app.get("/requirements/report/build")
@login_required
@require_permission("requirements.export")
def requirements_report_build():
    # التقرير يُبنى لنظام واحد فقط في كل مرة (نفس فكرة التابات في صفحة السجل)،
    # حتى لا تختلط متطلبات أنظمة مختلفة في تقرير واحد يُرسل للعميل.
    system = _normalize_requirement_system(request.values.get("system"))
    system_where, system_params = _requirement_system_where(system)
    rows = _requirement_row_query(system_where, tuple(system_params))
    default_title = f"التقرير الدوري للمتطلبات والتحسينات — {system}"
    return render_template(
        "requirements_report_build.html",
        requirements=rows,
        systems=REQUIREMENT_SYSTEMS,
        current_system=system,
        system_counts=_requirement_system_counts(),
        sections=REQUIREMENT_REPORT_SECTIONS,
        suggest_section=_requirement_suggest_section,
        default_title=default_title,
        today_ar=f"{date.today().isoformat()}",
        priority_options=REQUIREMENT_PRIORITY_OPTIONS,
        type_options=REQUIREMENT_TYPE_OPTIONS,
    )


def _collect_report_selection():
    """يقرأ العناصر المختارة وقسم كل عنصر من نموذج بناء التقرير، ويحدّث
    LastReportSection كتذكير مبدئي فقط (لا يفرض شيئًا على التقرير القادم)."""
    selected_ids = request.form.getlist("include")
    items_by_section = {key: [] for key, _label in REQUIREMENT_REPORT_SECTIONS}
    updates = []
    for raw_id in selected_ids:
        try:
            rid = int(raw_id)
        except ValueError:
            continue
        section = (request.form.get(f"section__{rid}") or "").strip()
        if section not in REQUIREMENT_REPORT_SECTION_LABELS:
            continue
        row = fetchone(
            "SELECT * FROM (SELECT Id AS id, ClientOrTeam AS client_or_team, RequirementText AS requirement_text, "
            "Status AS status, Priority AS priority, RequirementType AS requirement_type, Goal AS goal, "
            "ProposedSolution AS proposed_solution, RequirementDate AS requirement_date, ExecutionStatus AS execution_status "
            "FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0) x", (rid,),
        )
        if not row:
            continue
        items_by_section[section].append(row)
        updates.append(("UPDATE dbo.RequirementLog SET LastReportSection=? WHERE Id=?", (section, rid)))
    if updates:
        execute_many(updates)
    title = (request.form.get("report_title") or "").strip() or "التقرير الدوري للمتطلبات والتحسينات"
    subtitle = (request.form.get("report_subtitle") or "").strip()
    # إظهار/إخفاء رقم تسلسلي لكل متطلب في التقرير المطبوع/PDF — يتحكم به المستخدم
    # عبر صندوق اختيار في صفحة بناء التقرير (requirements_report_build.html).
    show_numbers = (request.form.get("show_req_numbers") or "").strip() == "1"
    return items_by_section, title, subtitle, show_numbers


_PRIORITY_COLORS = {
    "حرجة": ("#fde7e7", "#b94549"),
    "عالية": ("#fdeee0", "#c1631a"),
    "متوسطة": ("#fff2d2", "#9a7110"),
    "منخفضة": ("#eef1ef", "#5c6b62"),
}
_SECTION_COLORS = {
    "urgent": ("linear-gradient(90deg,#0B2A6B,#1E63D6)", "#0B2A6B"),
    "features": ("linear-gradient(90deg,#1E63D6,#3F86E8)", "#1E63D6"),
    "upgrade": ("linear-gradient(90deg,#2B4C8C,#5B7FB8)", "#2B4C8C"),
}


def _report_font_css():
    """يضمّن خط IBM Plex Sans Arabic (الموجود في static/quote) داخل HTML التقرير
    كـ data URI، لأن المتصفح الذي يطبع PDF يفتح ملف HTML مؤقت من القرص ولا يستطيع
    الوصول لروابط /static."""
    import base64 as _b64
    base = BASE_DIR / "static" / "quote"
    files = [
        ("400", "ibm-plex-sans-arabic-arabic-400-normal.woff2", "U+0600-06FF,U+0750-077F,U+FB50-FDFF,U+FE70-FEFF"),
        ("700", "ibm-plex-sans-arabic-arabic-700-normal.woff2", "U+0600-06FF,U+0750-077F,U+FB50-FDFF,U+FE70-FEFF"),
        ("400", "ibm-plex-sans-arabic-latin-400-normal.woff2", "U+0000-00FF,U+2000-206F"),
        ("700", "ibm-plex-sans-arabic-latin-700-normal.woff2", "U+0000-00FF,U+2000-206F"),
    ]
    rules = []
    for weight, name, unicode_range in files:
        path = base / name
        if not path.exists():
            continue
        data = _b64.b64encode(path.read_bytes()).decode("ascii")
        rules.append(
            "@font-face{font-family:'RPT';font-weight:%s;font-style:normal;"
            "src:url(data:font/woff2;base64,%s) format('woff2');unicode-range:%s}" % (weight, data, unicode_range)
        )
    return "\n".join(rules)


_REPORT_CSS = """
  :root{--brand:#0B5A59;--brand-dark:#063B4A;--accent:#20C07A;--ink:#1c2530;--muted:#66727c;--line:#e2e6ea;--soft:#f5f8f8}
  @page{size:A4;margin:12mm 11mm}
  *{box-sizing:border-box}
  html,body{margin:0;padding:0}
  body{font-family:'RPT','Segoe UI',Tahoma,Arial,sans-serif;color:var(--ink);background:#fff;font-size:11.5px;line-height:1.7;
    -webkit-print-color-adjust:exact;print-color-adjust:exact}

  /* ---------- الغلاف ---------- */
  .cover{display:flex;direction:ltr;height:262mm;overflow:hidden;page-break-after:always;break-after:page}
  .cover-left{width:36%;background:linear-gradient(165deg,var(--brand-dark),var(--brand));display:flex;align-items:center;justify-content:center;
    -webkit-print-color-adjust:exact;print-color-adjust:exact}
  .logo-mark{background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.22);border-radius:22px;padding:24px 34px;text-align:center}
  .logo-text{color:#fff;font-size:40px;font-weight:700;letter-spacing:.5px;display:block}
  .logo-rule{width:44px;height:3px;background:var(--accent);border-radius:3px;margin:10px auto 12px}
  .logo-caption{color:rgba(255,255,255,.88);font-size:13px;font-weight:700}
  .cover-right{flex:1;direction:rtl;padding:58px 58px 48px;display:flex;flex-direction:column}
  .cover-badge{align-self:flex-end;background:#e7f4f1;color:var(--brand-dark);border-radius:999px;padding:7px 16px;font-size:12px;font-weight:700}
  .cover-spacer{flex:1}
  .cover-title{margin:0;font-size:34px;line-height:1.5;font-weight:700;color:var(--brand-dark)}
  .cover-subtitle{margin:14px 0 0;font-size:14px;color:var(--muted);line-height:1.9}
  .cover-rule{width:110px;height:4px;background:var(--accent);border-radius:4px;margin-top:22px}

  /* ---------- رأس التقرير وملخصه ---------- */
  .rhead{background:var(--brand-dark);color:#fff;border-radius:14px;padding:20px 24px;display:flex;justify-content:space-between;align-items:center;gap:16px;
    margin-bottom:16px;break-after:avoid}
  .rhead h1{margin:0;font-size:20px;font-weight:700}
  .rhead p{margin:4px 0 0;font-size:11.5px;opacity:.85}
  .rhead-tag{background:var(--accent);color:var(--brand-dark);border-radius:999px;padding:5px 12px;font-size:11px;font-weight:700;white-space:nowrap}
  .kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:18px;break-inside:avoid}
  .kpi{border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:var(--soft);border-top:3px solid var(--brand)}
  .kpi b{display:block;font-size:20px;color:var(--brand-dark)}
  .kpi span{font-size:11px;color:var(--muted)}

  /* ---------- الأقسام والجداول ---------- */
  .sec{margin-bottom:18px}
  .sec-head{color:#fff;border-radius:10px 10px 0 0;padding:10px 16px;font-size:13.5px;font-weight:700;display:flex;justify-content:space-between;align-items:center;
    break-after:avoid;break-inside:avoid;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .sec-count{background:rgba(255,255,255,.22);border-radius:999px;padding:1px 10px;font-size:11px}
  table{width:100%;border-collapse:collapse;table-layout:fixed;border:1px solid var(--line);border-top:0;border-radius:0 0 10px 10px}
  thead{display:table-header-group}
  th{background:#f0f4f5;color:var(--brand-dark);font-size:11px;font-weight:700;padding:8px 8px;border-bottom:1px solid var(--line);text-align:right}
  td{padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top;font-size:11px;word-break:break-word}
  tr{break-inside:avoid;page-break-inside:avoid}
  tbody tr:nth-child(even) td{background:#fbfcfc}
  .c-num{text-align:center;width:34px;color:var(--muted);font-weight:700}
  .c-date{width:84px;color:var(--muted);white-space:nowrap}
  .c-pri{width:74px}
  .c-type{width:66px}
  .c-client{width:112px;color:var(--muted);font-weight:700}
  .req-text{white-space:pre-wrap;font-size:11.5px;line-height:1.75;color:var(--ink)}
  .req-meta{margin-top:6px;font-size:10.5px;color:#3d4a55;line-height:1.7}
  .req-meta b{color:var(--brand-dark)}
  .req-goal{margin-top:5px;background:#eef6f5;border-radius:6px;padding:5px 8px;color:#1f4f4e}
  .pri-badge{display:inline-block;font-size:10px;font-weight:700;border-radius:999px;padding:2px 9px}
  .empty{text-align:center;color:var(--muted);padding:44px 0}

  .appendix-title{break-before:page;page-break-before:always;background:var(--brand-dark);color:#fff;border-radius:14px;padding:18px 24px;margin-bottom:16px}
  .appendix-title h2{margin:0;font-size:18px}
  .appendix-title p{margin:4px 0 0;font-size:11px;opacity:.85}
  .att-group + .att-group{break-before:page;page-break-before:always}
  .att-page + .att-page{break-before:page;page-break-before:always}
  .att-page{margin-bottom:10px}
  .att-head{display:flex;gap:10px;align-items:flex-start;border-right:4px solid var(--accent);background:var(--soft);border-radius:8px;padding:8px 12px;margin-bottom:10px;font-size:11px;line-height:1.7}
  .att-num{font-weight:700;color:var(--brand-dark);white-space:nowrap}
  .att-text{color:var(--ink)}
  .att-grid{display:flex;flex-direction:column;gap:10px}
  .att-fig{margin:0;text-align:center;border:1px solid var(--line);border-radius:10px;padding:8px;background:#fff;break-inside:avoid}
  .att-fig img{display:block;margin:0 auto;max-width:100%;object-fit:contain}
  .att-single .att-fig img{max-height:205mm}
  .att-double .att-fig img{max-height:112mm}
  .att-triple .att-fig img{max-height:70mm}
  @media print{
    .rhead,.kpis{margin-left:0;margin-right:0}
  }
"""
# ===================== تصميم غلاف تقرير المتطلبات =====================
_REPORT_LOGO_FILE = BASE_DIR / "static" / "img" / "worldofss_logo_horizontal.png"



_REPORT_CSS_COVER = """
:root{--brand:#1E63D6;--brand-dark:#0B2A6B;--accent:#F5B52E;--ink:#0F2552;--muted:#5B6B8C;--line:#E3E9F4;--soft:#F4F7FC}
.rpt-cover,.rpt-intro{position:relative;z-index:2;width:210mm;height:296mm;max-height:296mm;overflow:hidden;background:#fff;
  page:full;page-break-after:always;break-after:page;direction:rtl;color:var(--ink);-webkit-print-color-adjust:exact;print-color-adjust:exact}
.rpt-hero{position:absolute;top:0;left:0;right:0;height:188mm;overflow:hidden;background:linear-gradient(160deg,#0B2A6B 0%,#1E63D6 100%)}
.rpt-stripes{position:absolute;inset:0;background:repeating-linear-gradient(-60deg,rgba(255,255,255,.08) 0 18mm,transparent 18mm 36mm)}
.rpt-logo-card{position:absolute;top:12mm;right:16mm;background:#fff;border-radius:5mm;padding:4mm 7mm;box-shadow:0 4mm 10mm rgba(0,0,0,.15)}
.rpt-logo{height:14mm;width:auto;display:block}
.rpt-logo-fallback{color:var(--brand-dark);font-weight:800;font-size:14pt}
.rpt-hero-text{position:absolute;top:84mm;right:16mm;left:16mm;color:#fff}
.rpt-cover-title{margin:0 0 6mm;font-size:40pt;font-weight:800;line-height:1.25;color:#fff}
.rpt-cover-title span{color:var(--accent)}
.rpt-cover-platform{font-size:19pt;font-weight:600;margin-bottom:7mm}
.rpt-cover-systems{display:inline-block;font-size:13pt;font-weight:700;padding-top:4mm;border-top:.7mm solid var(--accent)}
.rpt-cover-card{position:absolute;top:172mm;right:16mm;left:16mm;background:#fff;border:1px solid var(--line);border-radius:8mm;
  box-shadow:0 4mm 12mm rgba(11,42,107,.12);padding:8mm 10mm;display:flex;justify-content:space-between;gap:8mm}
.rpt-cover-card .lbl{font-size:9.5pt;color:var(--muted)}
.rpt-cover-card .val{font-size:14pt;font-weight:800;color:var(--brand-dark);margin-top:2mm}

.rpt-hdr{position:absolute;top:10mm;right:14mm;left:14mm;display:flex;justify-content:space-between;align-items:center;
  border-bottom:.3mm solid var(--line);padding-bottom:3mm;font-size:8.5pt;color:var(--muted)}
.rpt-hdr .rpt-logo{height:9mm}
.rpt-sys-logo{height:16mm;width:auto;display:block}
.rpt-sys-badge{background:var(--brand-dark);color:#fff;border-radius:999px;padding:2mm 7mm;font-weight:700;font-size:11pt}
.rpt-hdr-reg{text-align:left;line-height:1.7}
.rpt-hdr-reg b{color:var(--brand-dark)}
.rpt-ftr{position:absolute;bottom:9mm;right:14mm;left:14mm;display:flex;justify-content:space-between;align-items:center;
  font-size:8pt;color:var(--muted);border-top:.3mm solid var(--line);padding-top:2.5mm}
.rpt-ftr-web{color:var(--brand);font-weight:700}
.rpt-ftr-ct{direction:ltr}
.rpt-bar{position:absolute;bottom:0;left:0;right:0;height:4mm;display:flex}
.rpt-bar span{flex:1;display:block}
.rpt-bar span:nth-child(1){background:#8BC34A}
.rpt-bar span:nth-child(2){background:#F5B52E}
.rpt-bar span:nth-child(3){background:#8FB4E3}
.rpt-bar span:nth-child(4){background:#1E63D6}

.rpt-intro{color:var(--ink)}
.rpt-section-label{position:absolute;top:42mm;right:16mm;font-size:11pt;font-weight:700;color:var(--accent)}
.rpt-section-label::before{content:"";display:inline-block;width:8mm;height:.8mm;background:var(--accent);vertical-align:middle;margin-left:2mm}
.rpt-intro-title{position:absolute;top:50mm;right:16mm;left:16mm;margin:0;font-size:26pt;font-weight:800;color:var(--brand-dark)}
.rpt-intro-text{position:absolute;top:80mm;right:16mm;left:16mm;margin:0;font-size:14pt;line-height:2.1;text-align:justify}
.rpt-system-card{position:absolute;top:135mm;right:16mm;left:16mm;padding:10mm 12mm;border-radius:6mm;
  background:linear-gradient(135deg,#0B2A6B 0%,#1E63D6 100%);color:#fff;box-shadow:0 4mm 10mm rgba(11,42,107,.2)}
.rpt-system-label{font-size:11pt;font-weight:700;color:var(--accent);margin-bottom:3mm}
.rpt-system-name{font-size:26pt;font-weight:800;color:#fff}

"""



_REPORT_CSS_LAYOUT = """
@page{size:A4;margin:0}
@page full{size:A4;margin:0}
.rpt-main{display:block;padding:0;box-sizing:border-box;page:body}
.rpt-main .sec-head{break-after:avoid;page-break-after:avoid}
.rpt-main tr,.rpt-main td,.rpt-main th{break-inside:avoid;page-break-inside:avoid}
.rpt-main thead{display:table-header-group}
"""



def _report_logo_src():
    """يُرجع الشعار الأفقي كـ data URI ليظهر داخل ملف PDF، لأن Chrome لا يحمّل روابط static أثناء التحويل."""
    import base64
    try:
        data = _REPORT_LOGO_FILE.read_bytes()
    except OSError:
        return ""
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def _build_requirements_report_html(items_by_section, title, subtitle, show_numbers=False,
                                    report_system=None, appendix_html=""):
    esc = lambda v: html_lib.escape(str(v)) if v is not None else ""
    report_system = _normalize_requirement_system(report_system)
    today_s = date.today().isoformat()
    dash = "—"

    def fmt_date(value):
        return value.isoformat() if hasattr(value, "isoformat") else (value or dash)

    def priority_badge(pr):
        bg, fg = _PRIORITY_COLORS.get(pr, ("#eef1ef", "#5c6b62"))
        return f"<span class='pri-badge' style='background:{bg};color:{fg}'>{esc(pr)}</span>"

    def row_html(item, number):
        meta = []
        if item.get("proposed_solution"):
            meta.append(f"<div class='req-meta'><b>الحل المقترح:</b> {esc(item.get('proposed_solution'))}</div>")
        if item.get("goal"):
            meta.append(f"<div class='req-goal'><b>الهدف / المشكلة / التحسين:</b> {esc(item.get('goal'))}</div>")
        num_cell = f"<td class='c-num'>{number}</td>" if show_numbers else ""
        return f"""
          <tr>
            {num_cell}
            <td><div class='req-text'>{esc(item.get('requirement_text'))}</div>{''.join(meta)}</td>
            <td class='c-client'>{esc(item.get('client_or_team') or dash)}</td>
            <td class='c-pri'>{priority_badge(item.get('priority') or dash)}</td>
            <td class='c-type'>{esc(item.get('requirement_type') or dash)}</td>
            <td class='c-date'>{esc(fmt_date(item.get('requirement_date')))}</td>
          </tr>"""

    total = sum(len(items_by_section.get(key) or []) for key, _ in REQUIREMENT_REPORT_SECTIONS)
    urgent_count = len(items_by_section.get("urgent") or [])
    features_count = len(items_by_section.get("features") or [])
    critical_count = sum(
        1 for key, _ in REQUIREMENT_REPORT_SECTIONS
        for it in (items_by_section.get(key) or [])
        if it.get("priority") in ("حرجة", "عالية")
    )

    sections_html = []
    running = 0
    for key, label in REQUIREMENT_REPORT_SECTIONS:
        items = items_by_section.get(key) or []
        if not items:
            continue
        _grad, solid = _SECTION_COLORS.get(key, ("#666", "#666"))
        rows = []
        for it in items:
            running += 1
            rows.append(row_html(it, running))
        num_th = "<th class='c-num'>#</th>" if show_numbers else ""
        sections_html.append(f"""
        <section class="sec">
          <div class="sec-head" style="background:{solid}">
            <span>{esc(label)}</span><span class="sec-count">{len(items)} متطلب</span>
          </div>
          <table>
            <thead><tr>{num_th}<th>المتطلب</th><th class='c-client'>العميل / الفريق</th><th class='c-pri'>الأولوية</th><th class='c-type'>النوع</th><th class='c-date'>التاريخ</th></tr></thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </section>""")

    body = "".join(sections_html) or "<div class='empty'>لا توجد عناصر مختارة لهذا التقرير.</div>"

    logo_src = _report_logo_src()
    logo_html = (f"<img class='rpt-logo' src='{logo_src}' alt='عالم النظم والبرامج'>"
                 if logo_src else "<span class='rpt-logo-fallback'>عالم النظم والبرامج</span>")
    bar_html = "<div class='rpt-bar'><span></span><span></span><span></span><span></span></div>"
    ftr_html = ("<div class='rpt-ftr'><span class='rpt-ftr-web'>www.worldofss.com</span>"
                "<span class='rpt-ftr-ct'>Riyadh - Al Qasim &nbsp;•&nbsp; Tel: +966 92 000 8656"
                " &nbsp;•&nbsp; info@worldofss.com</span></div>")

    cover_html = f"""
    <section class="rpt-cover">
      <div class="rpt-hero">
        <div class="rpt-stripes"></div>
        <div class="rpt-logo-card">{logo_html}</div>
        <div class="rpt-hero-text">
          <h1 class="rpt-cover-title">تقرير <span>المتطلبات</span></h1>
          <div class="rpt-cover-platform">منظومة رصد السحابية</div>
          <div class="rpt-cover-systems">رصد التواجد - رصد الفوترة - رصد اللجان</div>
        </div>
      </div>
      <div class="rpt-cover-card">
        <div><div class="lbl">تاريخ التقرير</div><div class="val">{today_s}</div></div>
        <div><div class="val">إدارة الحلول الرقمية وخدمة العملاء</div></div>
      </div>
      {ftr_html}
      {bar_html}
    </section>"""

    sys_file = {"رصد التواجد": "rasd-tawajud.png", "رصد الفوترة": "rasd-fawtara.png",
                "رصد اللجان": "rasd-lijan.png"}.get(report_system)
    sys_logo_path = (BASE_DIR / "static" / "img" / "systems" / sys_file) if sys_file else None
    if sys_logo_path and sys_logo_path.exists():
        import base64 as _b64
        sys_logo_html = ("<img class='rpt-sys-logo' alt='' src='data:image/png;base64,"
                         + _b64.b64encode(sys_logo_path.read_bytes()).decode("ascii") + "'>")
    else:
        sys_logo_html = f"<span class='rpt-sys-badge'>{esc(report_system)}</span>"
    sys_hdr_html = f"<div class='rpt-hdr'>{sys_logo_html}</div>"

    intro_html = f"""
    <section class="rpt-intro">
      {sys_hdr_html}
      <div class="rpt-section-label">مقدمة</div>
      <h2 class="rpt-intro-title">نبذة عن التقرير</h2>
      <p class="rpt-intro-text">يهدف هذا التقرير إلى حصر وتوثيق متطلبات منظومة رصد وتحديد الاحتياجات والتطويرات اللازمة لتحسين كفاءة الأنظمة والخدمات، بما يسهم في رفع جودة الأداء وتلبية احتياجات العملاء.</p>
      <div class="rpt-system-card">
        <div class="rpt-system-label">النظام</div>
        <div class="rpt-system-name">{esc(report_system)}</div>
      </div>
      {ftr_html}
      {bar_html}
    </section>"""

    header_sub = esc(subtitle) if subtitle else esc(today_s)
    summary_html = f"""
    <header class="rhead">
      <div><h1>{esc(title)}</h1><p>{header_sub}</p></div>
      <span class="rhead-tag">{esc(report_system)}</span>
    </header>
    <div class="kpis">
      <div class="kpi"><b>{total}</b><span>إجمالي المتطلبات المختارة</span></div>
      <div class="kpi"><b>{urgent_count}</b><span>مشكلات تحتاج معالجة</span></div>
      <div class="kpi"><b>{features_count}</b><span>ميزات وتحسينات</span></div>
      <div class="kpi"><b>{critical_count}</b><span>أولوية عالية أو حرجة</span></div>
    </div>"""

    _mb_font = "font-family:'RPT','Segoe UI',Tahoma,Arial,sans-serif;"
    layout_css = _REPORT_CSS_LAYOUT + (
        "@page body{size:A4;margin:22mm 14mm 20mm;"
        "@top-right{content:\"" + report_system.replace('"', "") + "\";" + _mb_font
        + "font-size:9pt;font-weight:700;color:#1E63D6;}"
        "@top-left{content:\"عالم النظم والبرامج\";" + _mb_font
        + "font-size:8pt;color:#5B6B8C;}"
        "@bottom-left{content:\"Riyadh - Al Qasim  •  Tel: +966 92 000 8656  •  info@worldofss.com\";"
        + _mb_font + "font-size:8pt;color:#5B6B8C;direction:ltr;}"
        "@bottom-right{content:\"صفحة \" counter(page) \" من \" counter(pages);" + _mb_font
        + "font-size:8pt;color:#5B6B8C;}"
        "}"
    )

    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>{esc(title)}</title>
<style>
{_report_font_css()}
{_REPORT_CSS}
{_REPORT_CSS_COVER}
{layout_css}
</style></head><body>
{cover_html}
{intro_html}
<main class="rpt-main">
{summary_html}
{body}
{appendix_html}
</main>
</body></html>"""


@app.post("/requirements/report/preview")
@login_required
@require_permission("requirements.export")
def requirements_report_preview():
    items_by_section, title, subtitle, show_numbers = _collect_report_selection()
    report_system = _normalize_requirement_system(request.values.get("system"))
    appendix = _report_appendix_html(items_by_section) if request.values.get("include_appendix") == "1" else ""
    html_doc = _build_requirements_report_html(items_by_section, title, subtitle, show_numbers,
                                               report_system=report_system, appendix_html=appendix)
    audit("معاينة تقرير المتطلبات", "requirement_report", None, title)
    return Response(html_doc, mimetype="text/html")


@app.post("/requirements/report/pdf")
@login_required
@require_permission("requirements.export")
def requirements_report_pdf():
    items_by_section, title, subtitle, show_numbers = _collect_report_selection()
    report_system = _normalize_requirement_system(request.values.get("system"))
    appendix = _report_appendix_html(items_by_section) if request.values.get("include_appendix") == "1" else ""
    html_doc = _build_requirements_report_html(items_by_section, title, subtitle, show_numbers,
                                               report_system=report_system, appendix_html=appendix)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    browser = _report_browser_executable()
    if not browser:
        msg = "تعذر العثور على Chrome أو Edge لإنشاء PDF."
        if is_ajax:
            return jsonify({"message": msg, "category": "error"}), 500
        flash(msg, "error")
        return redirect(url_for("requirements_report_build", system=_normalize_requirement_system(request.values.get("system"))))
    def _fail(msg):
        if is_ajax:
            return jsonify({"message": msg, "category": "error"}), 500
        flash(msg, "error")
        return redirect(url_for("requirements_report_build", system=report_system))

    try:
        pdf_bytes = qsvc.html_to_pdf(html_doc, browser, timeout=180)
    except subprocess.TimeoutExpired:
        return _fail("استغرق إنشاء PDF وقتًا طويلًا. جرّب تقليل عدد العناصر أو استخدم المعاينة.")
    except qsvc.PdfBusyError as exc:
        return _fail(str(exc))
    except Exception as exc:
        print("Requirements PDF error:", exc)
        return _fail("تعذر إنشاء PDF. جرّب المعاينة على الشاشة بدلاً من ذلك.")
    audit("تنزيل تقرير المتطلبات PDF", "requirement_report", None, title)
    return send_file(
        io.BytesIO(pdf_bytes), as_attachment=True,
        download_name=f"requirements_report_{date.today().isoformat()}.pdf",
        mimetype="application/pdf",
    )


@app.errorhandler(413)
def file_too_large(_):
    flash("حجم الملف أكبر من الحد المسموح (25 MB).", "error")
    return redirect(request.referrer or url_for("odoo_clients"))


# ===========================================================================
# عروض الأسعار (Quotations) — إنشاء/تعديل عرض سعر، تصدير PDF بتصميم الشركة،
# وإرساله للعميل عبر البريد (مرفق PDF) أو واتساب (رابط الملف / WhatsApp API).
# منطق الحساب والتحويل لـ PDF والإرسال موجود في quote_service.py.
# ===========================================================================
QUOTE_COLUMNS = """
    q.Id AS id, q.QuoteNumber AS number, q.ClientId AS client_id, q.LeadId AS lead_id,
    q.CompanyName AS company_name, q.ContactName AS contact_name, q.Email AS email, q.Mobile AS mobile,
    q.Product AS product, q.PackageName AS package_name,
    q.FingerprintEnabled AS fingerprint, q.FaceEnabled AS face, q.VoiceEnabled AS voice,
    q.ConvertedSubscriptionId AS converted_subscription_id, q.ConvertedAt AS converted_at,
    q.SubscriptionStart AS subscription_start, q.SubscriptionEnd AS subscription_end,
    q.ResponseAt AS response_at, q.ResponseName AS response_name, q.ResponseReason AS response_reason,
    q.ResponseNote AS response_note, q.ResponseSeen AS response_seen,
    q.EmployeeCount AS employee_count, q.UsersCount AS users_count,
    q.BillingCycle AS billing_cycle, q.PeriodCount AS period_count, q.BonusMonths AS bonus_months,
    q.PricePerEmployee AS price_per_employee, q.VatRate AS vat_rate, q.PricesIncludeVat AS prices_include_vat,
    q.ManualTotal AS manual_total, q.Subtotal AS subtotal, q.VatAmount AS vat_amount, q.Total AS total,
    q.QuoteDate AS quote_date, q.ValidUntil AS valid_until, q.Notes AS notes, q.Status AS status,
    q.PublicToken AS public_token, q.LastSentAt AS last_sent_at, q.LastSentChannel AS last_sent_channel,
    q.CreatedAt AS created_at, u.Name AS created_by_name
"""


def _quote_get(quote_id):
    row = fetchone(f"""
        SELECT {QUOTE_COLUMNS}
        FROM dbo.Quotations q LEFT JOIN dbo.Users u ON u.Id=q.CreatedBy
        WHERE q.Id=? AND q.IsDeleted=0
    """, (quote_id,))
    if not row:
        abort(404)
    return row


def _quote_company():
    s = system_settings()
    return {
        "name": s.get("quote_company_name") or s.get("organization_name") or "",
        "cr": s.get("quote_cr", ""), "vat": s.get("quote_vat_number", ""),
        "address": s.get("quote_address", ""), "phone": s.get("quote_phone", ""),
        "email": s.get("quote_email", ""), "website": s.get("quote_website", ""),
        "bank_name": s.get("quote_bank_name", ""), "bank_account_name": s.get("quote_bank_account_name", ""),
        "bank_account_no": s.get("quote_bank_account_no", ""), "bank_iban": s.get("quote_bank_iban", ""),
    }


def _quote_defaults():
    s = system_settings()
    validity = qsvc.to_int(s.get("quote_validity_days"), 30, 1, 365)
    return {
        "company_name": "", "contact_name": "", "email": "", "mobile": "",
        "product": "رصد التواجد", "package_name": s.get("quote_default_package") or "الباقة المخصصة",
        "fingerprint": True, "face": False, "voice": False, "employee_count": 1, "users_count": 1,
        "billing_cycle": "annual", "period_count": 1, "bonus_months": 0,
        "price_per_employee": qsvc.to_decimal(s.get("quote_default_price"), "100"),
        "vat_rate": qsvc.to_decimal(s.get("quote_vat_rate"), "15"),
        "prices_include_vat": True, "manual_total": False, "total": None,
        "quote_date": date.today(), "valid_until": date.today() + timedelta(days=validity),
        "notes": "", "status": "مسودة", "client_id": None, "lead_id": None,
    }


def _quote_form_values(f):
    """يقرأ نموذج عرض السعر ويحسب المبالغ على السيرفر (المصدر المعتمد للأرقام)."""
    data = {
        "company_name": (f.get("company_name") or "").strip(),
        "contact_name": (f.get("contact_name") or "").strip() or None,
        "email": (f.get("email") or "").strip() or None,
        "mobile": (f.get("mobile") or "").strip() or None,
        "product": "رصد التواجد",
        "package_name": (f.get("package_name") or "").strip() or "الباقة المخصصة",
        "fingerprint": True,  # بصمة الإصبع أساسية في كل عرض
        "face": f.get("face") == "1",
        "voice": f.get("voice") == "1",
        "employee_count": qsvc.to_int(f.get("employee_count"), 1, 1, 1_000_000),
        "users_count": qsvc.to_int(f.get("users_count"), 0, 0, 1_000_000),
        "billing_cycle": f.get("billing_cycle") if f.get("billing_cycle") in qsvc.BILLING_CYCLES else "annual",
        "period_count": qsvc.to_int(f.get("period_count"), 1, 1, 120),
        "bonus_months": qsvc.to_int(f.get("bonus_months"), 0, 0, 60),
        "price_per_employee": max(qsvc.to_decimal(f.get("price_per_employee")), qsvc.Decimal(0)),
        "vat_rate": min(max(qsvc.to_decimal(f.get("vat_rate"), "15"), qsvc.Decimal(0)), qsvc.Decimal(100)),
        "prices_include_vat": f.get("prices_include_vat") == "1",
        "manual_total": f.get("total_mode") == "manual" and bool((f.get("total") or "").strip()),
        "valid_until": safe_date(f.get("valid_until")),
        "notes": (f.get("notes") or "").strip() or None,
        "status": f.get("status") if f.get("status") in qsvc.QUOTE_STATUSES else "مسودة",
    }
    manual_total = qsvc.to_decimal(f.get("total")) if data["manual_total"] else None
    totals = qsvc.calculate_totals(
        data["employee_count"], data["price_per_employee"], data["billing_cycle"], data["period_count"],
        data["vat_rate"], data["prices_include_vat"], manual_total,
    )
    if data["manual_total"]:
        # الإجمالي أُدخل يدويًا: نعيد حساب سعر الموظف حتى يبقى جدول العرض متسقًا
        units = qsvc.Decimal(data["employee_count"] * data["period_count"]) or qsvc.Decimal(1)
        base = totals["total"] if data["prices_include_vat"] else totals["subtotal"]
        data["price_per_employee"] = (base / units).quantize(qsvc.TWO_PLACES)
    data.update({"subtotal": totals["subtotal"], "vat_amount": totals["vat"], "total": totals["total"]})
    return data


def _quote_view(r):
    """يجهّز القيم النصية المنسقة لقالب PDF."""
    cycle = r.get("billing_cycle") or "annual"
    periods = int(r.get("period_count") or 1)
    bonus = int(r.get("bonus_months") or 0)
    include_vat = bool(r.get("prices_include_vat"))
    duration = qsvc.duration_text(cycle, periods)
    base_months = periods * 12 if cycle == "annual" else periods
    methods = [name for flag, name in ((True, "بصمة الإصبع"), (r.get("face"), "بصمة الوجه"), (r.get("voice"), "بصمة الصوت")) if flag]
    validity = qsvc.arabic_date(safe_date(r.get("valid_until")))
    total_months_text = qsvc.months_text(base_months + bonus)
    terms = [
        "جميع المبالغ المذكورة بالريال السعودي " + ("وشاملة ضريبة القيمة المضافة." if include_vat else "ولا تشمل ضريبة القيمة المضافة، وتُضاف الضريبة كما هو موضح في الملخص."),
    ]
    terms += [line.strip() for line in (get_setting("quote_terms") or "").splitlines() if line.strip()]
    # سطرا «مدة الاشتراك» و«ساري حتى» أُزيلا من الشروط (تصميم الصفحتين) — المدة تظهر في جدول السعر.
    return {
        "number": r.get("number") or "—",
        "date_text": qsvc.arabic_date(safe_date(r.get("quote_date")) or date.today()),
        "valid_until_text": validity,
        "company_name": r.get("company_name") or "",
        "contact_name": r.get("contact_name") or "",
        "prepared_by": r.get("created_by_name") or "",
        "product": r.get("product") or "رصد التواجد",
        "package_name": r.get("package_name") or "الباقة المخصصة",
        "fingerprint": True, "face": bool(r.get("face")), "voice": bool(r.get("voice")),
        "id_methods_text": "، ".join(methods[:-1]) + (" و" if len(methods) > 1 else "") + methods[-1] if methods else "",
        "employees": int(r.get("employee_count") or 0), "employees_text": f"{int(r.get('employee_count') or 0):,}",
        "users": int(r.get("users_count") or 0), "users_text": f"{int(r.get('users_count') or 0):,}",
        "cycle_label": qsvc.BILLING_CYCLES.get(cycle, "سنوي"),
        "duration_text": duration,
        "bonus_months": bonus, "bonus_text": qsvc.months_text(bonus), "total_months_text": total_months_text,
        "price_unit": "/ سنويًا" if cycle == "annual" else "/ شهريًا",
        "price_text": qsvc.fmt_money(r.get("price_per_employee")),
        "gross_text": qsvc.fmt_money(r.get("total") if include_vat else r.get("subtotal")),
        "subtotal_text": qsvc.fmt_money(r.get("subtotal")),
        "vat_text": qsvc.fmt_money(r.get("vat_amount")),
        "total_text": qsvc.fmt_money(r.get("total")),
        "vat_rate_text": qsvc.fmt_money(r.get("vat_rate")),
        "include_vat": include_vat,
        "notes": r.get("notes") or "",
        "terms": terms,
    }


QUOTE_PDF_CACHE_DIR = BASE_DIR / "data" / "quotes" / "cache"


def _quote_pdf_bytes(r):
    """ملف PDF للعرض مع كاش على القرص: المفتاح هو بصمة HTML الناتج نفسه، فأي تعديل
    على العرض أو بيانات المنشأة أو القالب يولّد ملفًا جديدًا تلقائيًا، وفتح الرابط
    العام مرات متكررة لا يشغّل Chrome إلا أول مرة."""
    html_doc = render_template("quote_pdf.html", q=_quote_view(r), co=_quote_company(), assets=qsvc.pdf_assets())
    digest = hashlib.sha256(html_doc.encode("utf-8")).hexdigest()[:20]
    quote_id = int(r.get("id") or 0)
    cache_file = QUOTE_PDF_CACHE_DIR / f"q{quote_id}_{digest}.pdf"
    try:
        if cache_file.exists() and cache_file.stat().st_size > 0:
            return cache_file.read_bytes()
    except OSError:
        pass
    pdf = qsvc.html_to_pdf(html_doc, _report_browser_executable())
    try:
        QUOTE_PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        for old_file in QUOTE_PDF_CACHE_DIR.glob(f"q{quote_id}_*.pdf"):
            old_file.unlink(missing_ok=True)
        tmp_file = cache_file.with_suffix(".tmp")
        tmp_file.write_bytes(pdf)
        os.replace(tmp_file, cache_file)
    except OSError:
        pass
    return pdf


def _quote_filename(r):
    # اسم الملف في الإيميل وواتساب والتحميل: "عرض سعر - اسم المنشأة" (الرمز | غير مسموح في أسماء ملفات ويندوز)
    safe_company = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", r.get("company_name") or "").strip()[:80]
    name = f"عرض سعر - {safe_company}" if safe_company else "عرض سعر"
    return re.sub(r"\s+", " ", name).strip() + ".pdf"


_PUBLIC_BASE_CACHE = {"url": "", "at": 0.0}


_CLOUDFLARED_CACHE = {"mtime": None, "url": ""}
CLOUDFLARED_LOG = BASE_DIR / "data" / "logs" / "cloudflared.log"


def _cloudflared_url():
    """رابط Cloudflare Quick Tunnel الحالي (https://xxxx.trycloudflare.com) من سجل cloudflared.
    الرابط يتغير فقط عند إعادة تشغيل cloudflared (مثلًا بعد إعادة تشغيل الجهاز)."""
    try:
        if not CLOUDFLARED_LOG.exists():
            return ""
        mtime = CLOUDFLARED_LOG.stat().st_mtime
        if _CLOUDFLARED_CACHE["mtime"] == mtime:
            return _CLOUDFLARED_CACHE["url"]
        with open(CLOUDFLARED_LOG, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 200_000))
            text = fh.read().decode("utf-8", errors="ignore")
        found = list(re.finditer(r"https://[a-z0-9-]+\.trycloudflare\.com", text))
        url = found[-1].group(0) if found else ""
        if url:
            # تجاهل الرابط إذا توقف النفق أو رفضه Cloudflare بعد ظهوره (رابط ميت).
            tail = text[found[-1].end():]
            if ("graceful shutdown" in tail or "Tunnel not found" in tail
                    or time.time() - mtime > 3600 and "Registered tunnel connection" not in tail):
                url = ""
        _CLOUDFLARED_CACHE.update({"mtime": mtime, "url": url})
        return _CLOUDFLARED_CACHE["url"]
    except Exception:
        return ""


def _public_base_url():
    """الرابط العام للنظام بالترتيب: الإعدادات ← Tailscale Funnel (الرابط الثابت) ← Cloudflare Tunnel ← رابط الطلب الحالي."""
    base = (get_setting("quote_public_base_url") or "").strip()
    if base:
        return base.rstrip("/")
    if request.host.endswith(".ts.net"):
        return request.host_url.rstrip("/")
    if time.time() - _PUBLIC_BASE_CACHE["at"] > 600:
        try:
            _PUBLIC_BASE_CACHE["url"] = (_tailscale_info().get("public_url") or "").rstrip("/")
        except Exception:
            _PUBLIC_BASE_CACHE["url"] = ""
        _PUBLIC_BASE_CACHE["at"] = time.time()
    return _PUBLIC_BASE_CACHE["url"] or _cloudflared_url() or request.host_url.rstrip("/")


def _quote_public_url(r, pdf=False):
    """رابط العميل (بدون تسجيل دخول): صفحة العرض والرد عليه، أو ملف PDF مباشرة."""
    if not r.get("public_token"):
        return ""
    endpoint = "quote_public_pdf" if pdf else "quote_public_page"
    return _public_base_url() + url_for(endpoint, token=r["public_token"])


QUOTE_REJECT_REASONS = ["السعر أعلى من المتوقع", "التوقيت غير مناسب حاليًا", "اخترنا حلًا آخر", "لا نحتاج الخدمة حاليًا", "أخرى"]


def _quote_share_text(r, link=None, respond_link=None):
    co = _quote_company()
    greet = r.get("contact_name") or r.get("company_name") or ""
    lines = [
        f"السلام عليكم {greet}،",
        "",
        f"يسعدنا مشاركتكم عرض سعر نظام {r.get('product') or 'رصد التواجد'}.",
        f"الإجمالي: {qsvc.fmt_money(r.get('total'))} ر.س شامل الضريبة.",
    ]
    if respond_link:
        lines += ["", "لعرض العرض والرد عليه بالموافقة أو الرفض:", respond_link]
    if link:
        lines += ["", f"لتحميل العرض: {link}"]
    lines += ["", "نسعد بخدمتكم،", co["name"]]
    return "\n".join(lines)


def _quote_mark_sent(r, channel, summary):
    execute("""
        UPDATE dbo.Quotations
        SET LastSentAt=SYSDATETIME(), LastSentChannel=?,
            Status=CASE WHEN Status=N'مسودة' THEN N'مرسل' ELSE Status END
        WHERE Id=?
    """, (channel, r["id"]))
    user = current_user()
    if r.get("client_id") or r.get("lead_id"):
        try:
            _log_communication(r.get("client_id"), channel, summary, user["id"] if user else None, r.get("lead_id"))
        except Exception:
            pass
    audit(f"إرسال عرض سعر ({channel})", "quotes", r["id"], summary)


def _quote_prefill_from_source(values):
    client_id = request.args.get("client_id", type=int)
    lead_id = request.args.get("lead_id", type=int)
    if client_id:
        c = fetchone("""SELECT Id AS id, CompanyName AS company_name, Email AS email, Mobile AS mobile,
                               EmployeeCount AS employee_count, IdentityUsers AS identity_users
                        FROM dbo.Clients WHERE Id=?""", (client_id,))
        if c:
            values.update({"client_id": c["id"], "company_name": c["company_name"], "email": c["email"] or "",
                           "mobile": c["mobile"] or "", "employee_count": c["employee_count"] or 1,
                           "users_count": c["identity_users"] or 1})
    elif lead_id:
        l = fetchone("""SELECT Id AS id, CompanyName AS company_name, ContactName AS contact_name, Email AS email,
                               Mobile AS mobile, ClientId AS client_id, ConvertedClientId AS converted_client_id
                        FROM dbo.Leads WHERE Id=?""", (lead_id,))
        if l:
            values.update({"lead_id": l["id"], "client_id": l["client_id"] or l["converted_client_id"],
                           "company_name": l["company_name"], "contact_name": l["contact_name"] or "",
                           "email": l["email"] or "", "mobile": l["mobile"] or ""})
    return values


def _quote_form_context(quote, values):
    return {
        "quote": quote, "v": values,
        "quote_statuses": qsvc.QUOTE_STATUSES, "status_info": qsvc.QUOTE_STATUS_INFO, "billing_cycles": qsvc.BILLING_CYCLES,
        "today_iso": date.today().isoformat(),
        "sub_end_preview": _quote_subscription_end(quote, date.today()).isoformat() if quote else "",
        "whatsapp_api_ready": qsvc.whatsapp_api_configured(),
        "email_ready": bool(get_setting("smtp_host") and (get_setting("smtp_sender_email") or get_setting("smtp_username"))),
        "respond_link": _quote_public_url(quote) if quote else "",
        "share_text": _quote_share_text(quote, respond_link=_quote_public_url(quote)) if quote else "",
        "reject_reasons": QUOTE_REJECT_REASONS,
        "email_subject": f"عرض سعر نظام {quote.get('product')} — {quote.get('company_name')}" if quote else "",
        "pdf_filename": _quote_filename(quote) if quote else "",
        "quote_cc": ", ".join(_quote_email_cc()),
    }


@app.get("/quotes")
@login_required
@require_permission("quotes.view")
def quotes():
    q = (request.args.get("q") or "").strip()
    status = (request.args.get("status") or "").strip()
    tab = "converted" if request.args.get("tab") == "converted" else "all"
    # انتهاء الصلاحية تلقائيًا: عرض مسودة/مرسل تجاوز تاريخ صلاحيته
    try:
        execute("""UPDATE dbo.Quotations SET Status=N'منتهي'
                   WHERE IsDeleted=0 AND Status IN (N'مسودة',N'مرسل') AND ValidUntil IS NOT NULL AND ValidUntil < CAST(SYSDATETIME() AS DATE)""")
    except Exception:
        pass
    where, params = ["q.IsDeleted=0"], []
    if tab == "converted":
        where.append("q.Status=N'تم الاشتراك'")
    if q:
        like = f"%{q}%"
        where.append("(q.CompanyName LIKE ? OR q.Email LIKE ? OR q.ContactName LIKE ? OR q.Mobile LIKE ?)")
        params += [like, like, like, like]
    if status:
        where.append("q.Status=?")
        params.append(status)
    rows = fetchall(f"""
        SELECT TOP 500 {QUOTE_COLUMNS}
        FROM dbo.Quotations q LEFT JOIN dbo.Users u ON u.Id=q.CreatedBy
        WHERE {' AND '.join(where)}
        ORDER BY q.Id DESC
    """, tuple(params))
    for r in rows:
        r["total_text"] = qsvc.fmt_money(r["total"])
        r["cycle_label"] = qsvc.BILLING_CYCLES.get(r["billing_cycle"], "سنوي")
    counts = fetchone("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN Status=N'مسودة' THEN 1 ELSE 0 END) AS draft,
               SUM(CASE WHEN Status=N'مرسل' THEN 1 ELSE 0 END) AS sent,
               SUM(CASE WHEN Status=N'مقبول' THEN 1 ELSE 0 END) AS accepted,
               SUM(CASE WHEN Status=N'تم الاشتراك' THEN 1 ELSE 0 END) AS converted,
               SUM(CASE WHEN Status=N'تم الاشتراك' THEN Total ELSE 0 END) AS converted_value
        FROM dbo.Quotations WHERE IsDeleted=0
    """) or {}
    counts["converted_value_text"] = qsvc.fmt_money(counts.get("converted_value") or 0)
    return render_template("quotes.html", items=rows, q=q, status=status, tab=tab,
                           quote_statuses=qsvc.QUOTE_STATUSES, status_info=qsvc.QUOTE_STATUS_INFO, counts=counts)


@app.route("/quotes/new", methods=["GET", "POST"])
@login_required
@require_permission("quotes.create")
def quote_new():
    if request.method == "POST":
        data = _quote_form_values(request.form)
        if not data["company_name"]:
            flash("اسم المنشأة مطلوب.", "error")
            values = _quote_defaults()
            values.update(data)
            return render_template("quote_form.html", **_quote_form_context(None, values))
        if not data["valid_until"]:
            data["valid_until"] = date.today() + timedelta(days=qsvc.to_int(get_setting("quote_validity_days"), 30, 1, 365))
        if data["status"] == "تم الاشتراك":
            data["status"] = "مقبول"
        client_id = request.form.get("client_id", type=int)
        lead_id = request.form.get("lead_id", type=int)
        user = current_user()
        with connect() as con:
            cur = con.cursor()
            cur.execute("""
                INSERT INTO dbo.Quotations(
                    ClientId,LeadId,CompanyName,ContactName,Email,Mobile,Product,PackageName,
                    FingerprintEnabled,FaceEnabled,VoiceEnabled,EmployeeCount,UsersCount,BillingCycle,PeriodCount,BonusMonths,
                    PricePerEmployee,VatRate,PricesIncludeVat,ManualTotal,Subtotal,VatAmount,Total,
                    ValidUntil,Notes,Status,PublicToken,CreatedBy
                ) OUTPUT INSERTED.Id
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                client_id, lead_id, data["company_name"], data["contact_name"], data["email"], data["mobile"],
                data["product"], data["package_name"], data["fingerprint"], data["face"], data["voice"],
                data["employee_count"], data["users_count"], data["billing_cycle"], data["period_count"],
                data["bonus_months"], data["price_per_employee"], data["vat_rate"], data["prices_include_vat"],
                data["manual_total"], data["subtotal"], data["vat_amount"], data["total"],
                data["valid_until"], data["notes"], data["status"], secrets.token_urlsafe(24),
                user["id"] if user else None,
            ))
            new_id = int(cur.fetchone()[0])
            cur.execute("UPDATE dbo.Quotations SET QuoteNumber=? WHERE Id=?", (f"QT-{date.today().year}-{new_id:04d}", new_id))
            con.commit()
        audit("إنشاء عرض سعر", "quotes", new_id, data["company_name"])
        flash("تم إنشاء عرض السعر. يمكنك الآن معاينته أو إرساله للعميل.", "success")
        return redirect(url_for("quote_edit", quote_id=new_id))

    values = _quote_prefill_from_source(_quote_defaults())
    return render_template("quote_form.html", **_quote_form_context(None, values))


@app.route("/quotes/<int:quote_id>", methods=["GET", "POST"])
@login_required
@require_permission("quotes.view")
def quote_edit(quote_id):
    quote = _quote_get(quote_id)
    if request.method == "POST":
        if not has_permission(current_user(), "quotes.edit"):
            abort(403)
        data = _quote_form_values(request.form)
        if not data["company_name"]:
            flash("اسم المنشأة مطلوب.", "error")
            return redirect(url_for("quote_edit", quote_id=quote_id))
        # حالة "تم الاشتراك" تُضبط فقط من زر التحويل لاشتراك، ولا تُلغى من القائمة
        if quote.get("converted_subscription_id"):
            data["status"] = "تم الاشتراك"
        elif data["status"] == "تم الاشتراك":
            data["status"] = quote.get("status") or "مقبول"
        execute("""
            UPDATE dbo.Quotations SET
                CompanyName=?,ContactName=?,Email=?,Mobile=?,PackageName=?,
                FingerprintEnabled=?,FaceEnabled=?,VoiceEnabled=?,EmployeeCount=?,UsersCount=?,BillingCycle=?,PeriodCount=?,BonusMonths=?,
                PricePerEmployee=?,VatRate=?,PricesIncludeVat=?,ManualTotal=?,Subtotal=?,VatAmount=?,Total=?,
                ValidUntil=?,Notes=?,Status=?,UpdatedAt=SYSDATETIME()
            WHERE Id=?
        """, (
            data["company_name"], data["contact_name"], data["email"], data["mobile"], data["package_name"],
            data["fingerprint"], data["face"], data["voice"], data["employee_count"], data["users_count"], data["billing_cycle"],
            data["period_count"], data["bonus_months"], data["price_per_employee"], data["vat_rate"],
            data["prices_include_vat"], data["manual_total"], data["subtotal"], data["vat_amount"], data["total"],
            data["valid_until"] or quote.get("valid_until"), data["notes"], data["status"], quote_id,
        ))
        audit("تعديل عرض سعر", "quotes", quote_id, data["company_name"])
        flash("تم حفظ عرض السعر.", "success")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    if quote.get("response_at") and not quote.get("response_seen"):
        try:
            execute("UPDATE dbo.Quotations SET ResponseSeen=1 WHERE Id=?", (quote_id,))
        except Exception:
            pass
    values = dict(quote)
    values["total"] = quote["total"]
    return render_template("quote_form.html", **_quote_form_context(quote, values))


@app.get("/quotes/<int:quote_id>/pdf")
@login_required
@require_permission("quotes.view")
def quote_pdf(quote_id):
    quote = _quote_get(quote_id)
    try:
        pdf = _quote_pdf_bytes(quote)
    except Exception as exc:
        print("Quote PDF error:", exc)
        msg = "استغرق إنشاء PDF وقتًا أطول من المتوقع. حاول مرة أخرى." if isinstance(exc, subprocess.TimeoutExpired) else f"تعذر إنشاء ملف PDF: {exc}"
        if request.args.get("download") == "1":
            # التحميل يتم عبر fetch (مؤشر التحميل في base.html) — نرجع خطأ حتى يظهر تنبيه بدل ملف تالف
            return Response(msg, status=500, mimetype="text/plain; charset=utf-8")
        flash(msg, "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    return send_file(io.BytesIO(pdf), mimetype="application/pdf",
                     as_attachment=request.args.get("download") == "1",
                     download_name=_quote_filename(quote))


def _quote_by_token(token):
    if not token or len(token) < 20:
        abort(404)
    row = fetchone(f"""
        SELECT {QUOTE_COLUMNS}
        FROM dbo.Quotations q LEFT JOIN dbo.Users u ON u.Id=q.CreatedBy
        WHERE q.PublicToken=? AND q.IsDeleted=0
    """, (token,))
    if not row:
        abort(404)
    return row


def _quote_public_state(row):
    """حالة صفحة العميل: responded / converted / expired / rejected_internal / open"""
    if row.get("converted_subscription_id"):
        return "converted"
    if row.get("response_at"):
        return "responded"
    if row.get("status") in ("مرفوض",):
        return "closed"
    valid = safe_date(row.get("valid_until"))
    if row.get("status") == "منتهي" or (valid and valid < date.today()):
        return "expired"
    return "open"


@app.get("/q/<token>")
def quote_public_page(token):
    """صفحة العميل العامة (بدون تسجيل دخول): ملخص العرض + ملف PDF + أزرار الموافقة/الرفض.
    محمية برمز عشوائي طويل خاص بكل عرض، وتتوقف عند حذف العرض."""
    row = _quote_by_token(token)
    return render_template(
        "quote_public.html", q=_quote_view(row), r=row, co=_quote_company(),
        state=_quote_public_state(row), reject_reasons=QUOTE_REJECT_REASONS, token=token,
        done=request.args.get("done"),
    )


# حد بسيط لطلبات ملف PDF العام (بدون تسجيل دخول): 20 طلبًا في الدقيقة لكل رابط.
_public_pdf_hits = {}
_public_pdf_lock = threading.Lock()
PUBLIC_PDF_MAX_PER_MINUTE = 20


def _public_pdf_allow(ip, token):
    now = time.time()
    key = (token or "")[:64]
    with _public_pdf_lock:
        if len(_public_pdf_hits) > 2000:
            for k in [k for k, v in _public_pdf_hits.items() if not v or v[-1] < now - 60]:
                _public_pdf_hits.pop(k, None)
        recent = [t for t in _public_pdf_hits.get(key, []) if t > now - 60]
        allowed = len(recent) < PUBLIC_PDF_MAX_PER_MINUTE
        if allowed:
            recent.append(now)
        _public_pdf_hits[key] = recent
    return allowed


@app.get("/q/<token>/pdf")
def quote_public_pdf(token):
    row = _quote_by_token(token)
    if not _public_pdf_allow(request.remote_addr, token):
        return Response("طلبات كثيرة خلال وقت قصير، حاول بعد دقيقة.", status=429, mimetype="text/plain; charset=utf-8",
                        headers={"Retry-After": "60"})
    try:
        pdf = _quote_pdf_bytes(row)
    except Exception as exc:
        print("Public quote PDF error:", exc)
        return Response("تعذر تجهيز الملف حاليًا، حاول بعد قليل.", status=503, mimetype="text/plain; charset=utf-8",
                        headers={"Retry-After": "30"})
    return send_file(io.BytesIO(pdf), mimetype="application/pdf",
                     as_attachment=request.args.get("download") == "1",
                     download_name=_quote_filename(row))


@app.post("/q/<token>/respond")
def quote_public_respond(token):
    row = _quote_by_token(token)
    if (request.form.get("website") or "").strip():      # حقل مخفي ضد الرسائل الآلية
        abort(400)
    state = _quote_public_state(row)
    if state != "open":
        return redirect(url_for("quote_public_page", token=token))
    action = request.form.get("action")
    name = (request.form.get("name") or "").strip()[:200]
    note = (request.form.get("note") or "").strip()[:1000]
    reason = (request.form.get("reason") or "").strip()
    reason = reason if reason in QUOTE_REJECT_REASONS else None
    if action == "accept":
        if not name or request.form.get("agree") != "1":
            flash("الرجاء كتابة الاسم وتأكيد الموافقة على العرض.", "error")
            return redirect(url_for("quote_public_page", token=token) + "#respond")
        status, summary = "مقبول", f"وافق العميل على عرض السعر عبر الرابط — الاسم: {name}"
        reason = None
    elif action == "reject":
        status, summary = "مرفوض", "رفض العميل عرض السعر عبر الرابط" + (f" — السبب: {reason}" if reason else "") + (f" — الاسم: {name}" if name else "")
    else:
        abort(400)
    if note:
        summary += f" — ملاحظة: {note}"
    # remote_addr صحيح في الحالتين: مباشر، أو خلف البوابة عبر ProxyFix (APP_BEHIND_PROXY=1).
    # قراءة X-Forwarded-For مباشرة كانت تسمح لأي عميل بتزوير العنوان المسجّل.
    ip = (request.remote_addr or "")[:64]
    updated = execute("""
        UPDATE dbo.Quotations
        SET Status=?, ResponseAt=SYSDATETIME(), ResponseName=?, ResponseReason=?, ResponseNote=?, ResponseIp=?,
            ResponseSeen=0, UpdatedAt=SYSDATETIME()
        WHERE Id=? AND ResponseAt IS NULL AND ConvertedSubscriptionId IS NULL
    """, (status, name or None, reason, note or None, ip, row["id"]))
    if updated:
        try:
            if row.get("client_id"):
                execute("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)", (row["client_id"], None, summary))
            elif row.get("lead_id"):
                _add_lead_note(row["lead_id"], summary, is_system=True)
        except Exception:
            pass
        try:
            audit("رد العميل على عرض السعر", "quotes", row["id"], summary)
        except Exception:
            pass
    return redirect(url_for("quote_public_page", token=token, done=action))


@app.post("/quotes/<int:quote_id>/send/email")
@login_required
@require_permission("quotes.send")
def quote_send_email(quote_id):
    quote = _quote_get(quote_id)
    recipient = (request.form.get("recipient") or quote.get("email") or "").strip()
    subject = (request.form.get("subject") or "").strip() or f"عرض سعر نظام {quote['product']} — {quote['company_name']}"
    body = ""  # رسالة البريد = قالب الشركة + التوقيع فقط (بدون نص إضافي)
    try:
        pdf = _quote_pdf_bytes(quote)
    except Exception as exc:
        flash(f"تعذر إنشاء ملف PDF: {exc}", "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    cc_list = _quote_email_cc((request.form.get("cc") or "").strip())
    text, html, images = _quote_email_html(quote, body)
    ok, message = qsvc.send_quote_email(recipient, cc_list, subject, text, html, images, pdf, _quote_filename(quote))
    if ok:
        if recipient and recipient != (quote.get("email") or ""):
            execute("UPDATE dbo.Quotations SET Email=? WHERE Id=?", (recipient, quote_id))
        _quote_mark_sent(quote, "email", f"إرسال عرض السعر بالبريد إلى {recipient}")
        flash(f"تم إرسال عرض السعر إلى {recipient}" + (f" (نسخة إلى: {', '.join(cc_list)})" if cc_list else "") + ".", "success")
    else:
        flash(message, "error")
    return redirect(url_for("quote_edit", quote_id=quote_id))


@app.post("/quotes/<int:quote_id>/send/whatsapp")
@login_required
@require_permission("quotes.send")
def quote_send_whatsapp(quote_id):
    row = _quote_get(quote_id)
    phone = (request.form.get("phone") or row.get("mobile") or "").strip()
    mode = request.form.get("mode") or "link"
    if phone and phone != (row.get("mobile") or ""):
        execute("UPDATE dbo.Quotations SET Mobile=? WHERE Id=?", (phone, quote_id))

    if mode == "api":
        try:
            pdf = _quote_pdf_bytes(row)
        except Exception as exc:
            flash(f"تعذر إنشاء ملف PDF: {exc}", "error")
            return redirect(url_for("quote_edit", quote_id=quote_id))
        caption = _quote_share_text(row, respond_link=_quote_public_url(row))
        ok, message = qsvc.send_whatsapp_document(phone, pdf, _quote_filename(row), caption)
        if ok:
            _quote_mark_sent(row, "whatsapp", f"إرسال عرض السعر كملف عبر واتساب إلى {phone}")
            flash(message, "success")
        else:
            flash(message, "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))

    # الوضع الافتراضي: فتح واتساب برسالة جاهزة تحتوي رابط تحميل الملف
    link = _quote_public_url(row)
    text = (request.form.get("message") or "").strip()
    text = text.replace("{رابط العرض}", link) if text else _quote_share_text(row, respond_link=link)
    if link not in text:
        text += f"\n\nلتحميل العرض: {link}"
    digits = normalize_phone(phone) if phone else ""
    _quote_mark_sent(row, "whatsapp", f"مشاركة رابط عرض السعر عبر واتساب {phone}".strip())
    wa_url = f"https://wa.me/{digits}?text={quote(text)}" if digits else f"https://wa.me/?text={quote(text)}"
    return redirect(wa_url)


# ---------------------------------------------------------------------------
# الإرسال من بريد/واتساب المستخدم نفسه على جهازه (بدون أي إعدادات SMTP/API):
# - البريد: ننشئ رسالة جاهزة (.eml غير مُرسلة X-Unsent) فيها ملف PDF مرفق ونفتحها
#   ببرنامج البريد الافتراضي (Outlook) على الجهاز — المستخدم يراجعها ويضغط إرسال.
# - واتساب: ننسخ ملف PDF إلى الحافظة (Clipboard) على الجهاز، والمتصفح يفتح محادثة
#   العميل في واتساب؛ المستخدم يضغط Ctrl+V لإرفاق الملف ثم Enter.
# الملفات تُحفظ في data\quotes على نفس الجهاز الذي يعمل عليه النظام.
# ---------------------------------------------------------------------------
QUOTE_FILES_DIR = BASE_DIR / "data" / "quotes"


def _quote_save_pdf(row, subfolder="files"):
    folder = QUOTE_FILES_DIR / subfolder
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / _quote_filename(row)
    path.write_bytes(_quote_pdf_bytes(row))
    return path



def _quote_email_cc(extra=""):
    """النسخ الثابتة من الإعدادات + أي عناوين أُدخلت وقت الإرسال."""
    return qsvc.split_emails(get_setting("quote_email_cc"), extra)



def _quote_email_html(row, message, preview=False):
    """رسالة البريد بقالب الشركة (البطاقة + التوقيع). preview=True يضمّن الصور كـ data: للمعاينة."""
    images = qsvc.email_images()
    if preview:
        import base64 as _b64
        img = {k: "data:image/png;base64," + _b64.b64encode(v).decode() for k, v in images.items()}
    else:
        img = {k: f"cid:{k}" for k in images}
    signature = [l.strip() for l in (get_setting("quote_email_signature") or "").splitlines() if l.strip()]
    lines = [l.rstrip() for l in (message or "").splitlines()]
    while lines and not lines[-1]:
        lines.pop()
    social = [(k, (get_setting("quote_" + k) or "").strip()) for k in ("social_linkedin", "social_facebook", "social_twitter") if k in images]
    html = render_template("quote_email.html", q=row, co=_quote_company(), img=img,
                           message_lines=lines, signature_lines=signature, social=social)
    text = (message or "").strip() + ("\n\n" + "\n".join(signature) if signature else "")
    return text, html, images


def _quote_build_eml(row, to, subject, message, cc=""):
    text, html, images = _quote_email_html(row, message)
    msg = qsvc.build_quote_mime({
        "X-Unsent": "1",  # يجعل Outlook يفتحها كرسالة جديدة قابلة للتعديل والإرسال
        "To": to,
        "Cc": ", ".join(_quote_email_cc(cc)),
        "Subject": subject or f"عرض سعر نظام {row['product']} — {row['company_name']}",
    }, text, html, images, _quote_pdf_bytes(row), _quote_filename(row))
    return msg.as_bytes()


def _open_on_this_pc(target):
    """يفتح ملفًا/رابطًا بالبرنامج الافتراضي عبر explorer.exe — يعمل حتى لو كان السيرفر
    يعمل بصلاحيات مسؤول (explorer يفتح البرنامج بصلاحيات المستخدم العادية)."""
    if os.name != "nt":
        raise RuntimeError("هذه الميزة تعمل على جهاز ويندوز الذي يعمل عليه النظام.")
    subprocess.Popen(["explorer.exe", str(target)], close_fds=True,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))


@app.post("/quotes/<int:quote_id>/local/email-draft")
@login_required
@require_permission("quotes.send")
def quote_local_email_draft(quote_id):
    row = _quote_get(quote_id)
    if not LOCAL_DESKTOP:
        # على السيرفر السحابي: الواجهة تحمّل ملف .eml على جهاز المستخدم بدلًا من ذلك
        return jsonify(ok=False, message="")
    to = (request.form.get("to") or "").strip()
    try:
        data = _quote_build_eml(row, to, (request.form.get("subject") or "").strip(), (request.form.get("message") or "").strip(),
                                (request.form.get("cc") or "").strip())
        folder = QUOTE_FILES_DIR / "drafts"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"quote_{row['id']}_{datetime.now():%Y%m%d_%H%M%S}.eml"
        path.write_bytes(data)
        _open_on_this_pc(path)
    except Exception as exc:
        print("Quote email draft error:", exc)
        return jsonify(ok=False, message=f"تعذر فتح الرسالة في Outlook: {exc}")
    if to and to != (row.get("email") or ""):
        execute("UPDATE dbo.Quotations SET Email=? WHERE Id=?", (to, quote_id))
    _quote_mark_sent(row, "email", f"تجهيز رسالة بريد بعرض السعر إلى {to or '—'} من Outlook")
    return jsonify(ok=True)


@app.get("/quotes/<int:quote_id>/email.eml")
@login_required
@require_permission("quotes.send")
def quote_email_eml(quote_id):
    row = _quote_get(quote_id)
    data = _quote_build_eml(row, (request.args.get("to") or "").strip(),
                            (request.args.get("subject") or "").strip(), (request.args.get("message") or "").strip(),
                            (request.args.get("cc") or "").strip())
    return send_file(io.BytesIO(data), mimetype="message/rfc822", as_attachment=True,
                     download_name=_quote_filename(row)[:-4] + ".eml")



@app.route("/quotes/<int:quote_id>/email-preview", methods=["GET", "POST"])
@login_required
@require_permission("quotes.view")
def quote_email_preview(quote_id):
    """معاينة رسالة البريد كما ستظهر للعميل (القالب + التوقيع)."""
    row = _quote_get(quote_id)
    message = (request.values.get("message") or "").strip()
    _text, html, _images = _quote_email_html(row, message, preview=True)
    return Response(html, mimetype="text/html")


@app.post("/quotes/<int:quote_id>/mark-sent")
@login_required
@require_permission("quotes.send")
def quote_mark_sent(quote_id):
    row = _quote_get(quote_id)
    channel = "email" if request.form.get("channel") == "email" else "whatsapp"
    phone = (request.form.get("phone") or "").strip()
    if phone and phone != (row.get("mobile") or ""):
        execute("UPDATE dbo.Quotations SET Mobile=? WHERE Id=?", (phone, quote_id))
    _quote_mark_sent(row, channel, f"مشاركة ملف عرض السعر عبر واتساب {phone}".strip())
    return jsonify(ok=True)


@app.post("/quotes/<int:quote_id>/local/clipboard")
@login_required
@require_permission("quotes.send")
def quote_local_clipboard(quote_id):
    row = _quote_get(quote_id)
    if not LOCAL_DESKTOP:
        # على السيرفر السحابي: الواجهة تحمّل ملف PDF على جهاز المستخدم بدلًا من ذلك
        return jsonify(ok=False, message="")
    phone = (request.form.get("phone") or "").strip()
    try:
        path = _quote_save_pdf(row)
        if os.name != "nt":
            raise RuntimeError("النسخ للحافظة متاح فقط على جهاز ويندوز الذي يعمل عليه النظام.")
        env = dict(os.environ, DS_CLIP_FILE=str(path))
        # نضع الملف في الحافظة كـ "ملف منسوخ" (نفس Ctrl+C على الملف في مستكشف ويندوز)
        # مع Preferred DropEffect=Copy، ونثبّته في الحافظة حتى بعد انتهاء العملية.
        clip_script = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$files = New-Object System.Collections.Specialized.StringCollection;"
            "[void]$files.Add($env:DS_CLIP_FILE);"
            "$data = New-Object System.Windows.Forms.DataObject;"
            "$data.SetFileDropList($files);"
            "$ms = New-Object System.IO.MemoryStream(,[byte[]](5,0,0,0));"
            "$data.SetData('Preferred DropEffect', $ms);"
            "[System.Windows.Forms.Clipboard]::SetDataObject($data, $true, 10, 100)"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-Command", clip_script],
            capture_output=True, text=True, timeout=30, env=env, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
        )
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout or "").strip()[:300] or "فشل النسخ للحافظة")
        if request.form.get("reveal") == "1":
            # احتياط: فتح مجلد الملف والملف محدد — يمكن سحبه مباشرة إلى محادثة واتساب
            subprocess.Popen(["explorer.exe", f"/select,{path}"], close_fds=True)
    except Exception as exc:
        print("Quote clipboard error:", exc)
        return jsonify(ok=False, message=f"تعذر نسخ الملف تلقائيًا ({exc}).")
    if phone and phone != (row.get("mobile") or ""):
        execute("UPDATE dbo.Quotations SET Mobile=? WHERE Id=?", (phone, quote_id))
    _quote_mark_sent(row, "whatsapp", f"فتح محادثة واتساب {phone} لإرسال ملف عرض السعر")
    return jsonify(ok=True)


def _add_months(d, months):
    import calendar
    y, m = divmod(d.month - 1 + months, 12)
    y += d.year
    m += 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _quote_subscription_end(r, start):
    """نهاية الاشتراك = البداية + (مدة العرض + الشهور المجانية) − يوم."""
    periods = int(r.get("period_count") or 1)
    months = (periods * 12 if (r.get("billing_cycle") or "annual") == "annual" else periods) + int(r.get("bonus_months") or 0)
    return _add_months(start, months) - timedelta(days=1)


@app.post("/quotes/<int:quote_id>/convert")
@login_required
@require_permission("quotes.edit")
def quote_convert(quote_id):
    """تحويل العرض المعتمد إلى اشتراك فعلي: ينشئ العميل (لو غير موجود) ويضيف/يجدد
    اشتراك رصد التواجد بتواريخ محسوبة من مدة العرض، ويربط العرض بالاشتراك."""
    row = _quote_get(quote_id)
    if row.get("converted_subscription_id"):
        flash("هذا العرض محوّل لاشتراك بالفعل.", "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    start = safe_date(request.form.get("start_date")) or date.today()
    end = safe_date(request.form.get("end_date")) or _quote_subscription_end(row, start)
    if end < start:
        flash("تاريخ نهاية الاشتراك قبل تاريخ البداية.", "error")
        return redirect(url_for("quote_edit", quote_id=quote_id))
    product = row.get("product") or "رصد التواجد"
    plan = row.get("package_name") or None
    user = current_user()

    client_id = row.get("client_id")
    lead = None
    if row.get("lead_id"):
        lead = fetchone("SELECT Id AS id, Owner AS owner, CityId AS city_id, Notes AS notes, ConvertedClientId AS converted_client_id FROM dbo.Leads WHERE Id=?", (row["lead_id"],))
        if not client_id and lead and lead.get("converted_client_id"):
            client_id = lead["converted_client_id"]
    renewed = False
    with connect() as con:
        cur = con.cursor()
        if not client_id:
            if not has_permission(user, "clients.create"):
                abort(403)
            owner = ((lead or {}).get("owner") or "").strip() or get_setting("default_owner", "").strip() or choose_random_owner("RASD")
            cur.execute("""
                INSERT INTO dbo.Clients(CompanyName,Email,Mobile,SourceOverallStatus,EmployeeCount,AccountOwner,CustomerType,Notes,CityId)
                OUTPUT INSERTED.Id VALUES(?,?,?,N'نشط',?,?,N'RASD',?,?)
            """, (row["company_name"], row.get("email"), row.get("mobile"), int(row.get("employee_count") or 0),
                  owner, "أُنشئ من عرض سعر", (lead or {}).get("city_id")))
            client_id = int(cur.fetchone()[0])
        else:
            cur.execute("UPDATE dbo.Clients SET EmployeeCount=? WHERE Id=? AND ISNULL(EmployeeCount,0) < ?",
                        (int(row.get("employee_count") or 0), client_id, int(row.get("employee_count") or 0)))
        cur.execute("SELECT TOP 1 Id FROM dbo.Subscriptions WHERE ClientId=? AND Product=? ORDER BY Id DESC", (client_id, product))
        existing = cur.fetchone()
        if existing:
            # عميل رصد له اشتراك واحد لكل نظام — نجدد نفس الاشتراك بدل إضافة مكرر
            sub_id = int(existing[0])
            renewed = True
            cur.execute("""UPDATE dbo.Subscriptions SET PlanName=?,SubscriptionType=N'مدفوع',SourceStatus=N'فعال',StartDate=?,EndDate=?
                           WHERE Id=?""", (plan, start, end, sub_id))
        else:
            cur.execute("""INSERT INTO dbo.Subscriptions(ClientId,Product,PlanName,SubscriptionType,SourceStatus,StartDate,EndDate)
                           OUTPUT INSERTED.Id VALUES(?,?,?,N'مدفوع',N'فعال',?,?)""", (client_id, product, plan, start, end))
            sub_id = int(cur.fetchone()[0])
        cur.execute("""UPDATE dbo.Quotations SET Status=N'تم الاشتراك', ClientId=?, ConvertedSubscriptionId=?, ConvertedAt=SYSDATETIME(),
                       SubscriptionStart=?, SubscriptionEnd=?, UpdatedAt=SYSDATETIME() WHERE Id=?""",
                    (client_id, sub_id, start, end, quote_id))
        if lead and not lead.get("converted_client_id"):
            cur.execute("""UPDATE dbo.Leads SET Status=N'تحولت لعميل', ConvertedClientId=?, ConvertedAt=SYSDATETIME(), UpdatedAt=SYSDATETIME()
                           WHERE Id=?""", (client_id, lead["id"]))
        con.commit()
    summary = f"تحويل عرض السعر إلى اشتراك {product} ({'تجديد' if renewed else 'جديد'}) من {start} إلى {end}"
    try:
        execute("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)", (client_id, user["id"] if user else None, summary))
    except Exception:
        pass
    audit("تحويل عرض سعر لاشتراك", "quotes", quote_id, summary)
    flash(("تم تجديد اشتراك العميل" if renewed else "تم إنشاء اشتراك العميل") + f" حتى {qsvc.arabic_date(end)} ✔", "success")
    return redirect(url_for("client_details", client_id=client_id))


@app.post("/quotes/<int:quote_id>/duplicate")
@login_required
@require_permission("quotes.create")
def quote_duplicate(quote_id):
    _quote_get(quote_id)
    validity = qsvc.to_int(get_setting("quote_validity_days"), 30, 1, 365)
    user = current_user()
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.Quotations(
                ClientId,LeadId,CompanyName,ContactName,Email,Mobile,Product,PackageName,
                FingerprintEnabled,FaceEnabled,VoiceEnabled,EmployeeCount,UsersCount,BillingCycle,PeriodCount,BonusMonths,
                PricePerEmployee,VatRate,PricesIncludeVat,ManualTotal,Subtotal,VatAmount,Total,
                ValidUntil,Notes,Status,PublicToken,CreatedBy)
            OUTPUT INSERTED.Id
            SELECT ClientId,LeadId,CompanyName,ContactName,Email,Mobile,Product,PackageName,
                FingerprintEnabled,FaceEnabled,VoiceEnabled,EmployeeCount,UsersCount,BillingCycle,PeriodCount,BonusMonths,
                PricePerEmployee,VatRate,PricesIncludeVat,ManualTotal,Subtotal,VatAmount,Total,
                ?,Notes,N'مسودة',?,?
            FROM dbo.Quotations WHERE Id=?
        """, (date.today() + timedelta(days=validity), secrets.token_urlsafe(24), user["id"] if user else None, quote_id))
        new_id = int(cur.fetchone()[0])
        cur.execute("UPDATE dbo.Quotations SET QuoteNumber=? WHERE Id=?", (f"QT-{date.today().year}-{new_id:04d}", new_id))
        con.commit()
    audit("نسخ عرض سعر", "quotes", new_id, f"من العرض {quote_id}")
    flash("تم إنشاء نسخة جديدة من العرض.", "success")
    return redirect(url_for("quote_edit", quote_id=new_id))


@app.post("/quotes/<int:quote_id>/delete")
@login_required
@require_permission("quotes.delete")
def quote_delete(quote_id):
    quote = _quote_get(quote_id)
    execute("UPDATE dbo.Quotations SET IsDeleted=1, PublicToken=NULL, UpdatedAt=SYSDATETIME() WHERE Id=?", (quote_id,))
    audit("حذف عرض سعر", "quotes", quote_id, quote.get("company_name"))
    flash("تم حذف عرض السعر.", "success")
    return redirect(url_for("quotes"))



BROADCAST_KINDS = {
    "update": {
        "label": "تحديث مجدول للنظام",
        "subject": "إشعار تحديث نظام {النظام}",
        "body": "نود إعلامكم بأنه سيتم تحديث نظام {النظام} يوم {التاريخ} {الوقت}، "
                "وقد تتوقف الخدمة مؤقتًا خلال فترة التحديث. نعتذر عن أي إزعاج، وشكرًا لتفهمكم.",
    },
    "emergency": {
        "label": "صيانة طارئة / ضغط على النظام",
        "subject": "تنبيه: صيانة طارئة على نظام {النظام}",
        "body": "نود إعلامكم بأن نظام {النظام} يشهد حاليًا ضغطًا مرتفعًا ويخضع لأعمال صيانة طارئة {الوقت}، "
                "وقد تلاحظون بطئًا أو توقفًا مؤقتًا في الخدمة. فريقنا يعمل على استعادة الخدمة بأسرع وقت، "
                "وسنوافيكم فور الانتهاء. نعتذر عن أي إزعاج.",
    },
    "restored": {
        "label": "عودة الخدمة بعد التحديث/الصيانة",
        "subject": "عودة نظام {النظام} للعمل",
        "body": "نود إفادتكم بأنه تم الانتهاء من أعمال التحديث/الصيانة وعودة نظام {النظام} للعمل بشكل طبيعي. "
                "شكرًا لتفهمكم وصبركم.",
    },
    "custom": {
        "label": "رسالة مخصصة — تحديث منظومة رصد السحابية",
        "subject": "إشعار تحديث منظومة رصد السحابية",
        "body": "السلام عليكم ورحمة الله وبركاته،\n"
                "حرصًا منا على تقديم أفضل تجربة لكم، نود إعلامكم بأنه سيتم إجراء تحديثات تحسينية على "
                "منظومة رصد السحابية يوم {التاريخ} {الوقت}، وقد تتوقف بعض الخدمات مؤقتًا خلال فترة التحديث.\n"
                "وسنقوم بإشعاركم فور عودة الخدمة.\n"
                "نعتذر عن أي إزعاج قد يسببه ذلك، ونشكر لكم تفهمكم وثقتكم الدائمة.",
    },
}



BROADCAST_STATES = {"active": "الاشتراكات السارية فقط", "all": "كل المشتركين", "expired": "المنتهية فقط"}



_AR_WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]



_broadcast_running = set()



_broadcast_lock = threading.Lock()



def _ar_time(value):
    try:
        h, m = [int(x) for x in str(value).split(":")[:2]]
    except (TypeError, ValueError):
        return ""
    suffix = "صباحًا" if h < 12 else "مساءً"
    return f"{(h % 12) or 12}:{m:02d} {suffix}"



def _broadcast_date_text(raw):
    d = safe_date(raw)
    if not d:
        return ""
    return f"{_AR_WEEKDAYS[d.weekday()]} {d.day} {qsvc.AR_MONTHS[d.month - 1]} {d.year}"



def _broadcast_time_text(time_from, time_to):
    a, b = _ar_time(time_from), _ar_time(time_to)
    if a and b:
        return f"من الساعة {a} حتى الساعة {b}"
    if a:
        return f"ابتداءً من الساعة {a}"
    return ""



def _broadcast_fill(text, values):
    for key, val in values.items():
        text = text.replace("{" + key + "}", val or "")
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([،,.])", r"\1", text)
    return text.strip()



def _split_emails(raw):
    out = []
    for part in re.split(r"[;,\s]+", str(raw or "")):
        part = part.strip().strip("<>").lower()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", part):
            out.append(part)
    return out



BROADCAST_COUNTRY_CODES = [
    ("966", "السعودية"), ("971", "الإمارات"), ("965", "الكويت"), ("973", "البحرين"), ("974", "قطر"),
    ("968", "عُمان"), ("20", "مصر"), ("249", "السودان"), ("962", "الأردن"), ("964", "العراق"),
    ("963", "سوريا"), ("961", "لبنان"), ("967", "اليمن"), ("970", "فلسطين"), ("212", "المغرب"),
    ("213", "الجزائر"), ("216", "تونس"), ("218", "ليبيا"), ("90", "تركيا"), ("92", "باكستان"),
    ("91", "الهند"), ("880", "بنغلاديش"), ("63", "الفلبين"), ("62", "إندونيسيا"), ("44", "بريطانيا"),
    ("1", "أمريكا / كندا"),
]



def _manual_phones(raw, country_code):
    """أرقام مكتوبة يدويًا (رقم بكل سطر أو مفصولة بفاصلة). الرقم الذي يبدأ بـ + أو 00
    يُعامل كرقم دولي كما هو، وغيره يُضاف له مفتاح الدولة المختار (مع حذف الصفر الأول)."""
    cc = "".join(ch for ch in str(country_code or "966") if ch.isdigit()) or "966"
    out = []
    for part in re.split(r"[\n;,،/]+", str(raw or "")):
        part = part.strip()
        if not part:
            continue
        digits = "".join(ch for ch in part if ch.isdigit())
        if part.startswith("+"):
            pass
        elif digits.startswith("00"):
            digits = digits[2:]
        elif digits.startswith(cc) and len(digits) > len(cc) + 7:
            pass
        else:
            digits = cc + digits.lstrip("0")
        if 9 <= len(digits) <= 15 and digits not in out:
            out.append(digits)
    return out



def _split_phones(raw, cc=None):
    out = []
    cc = cc or get_setting("default_country_code", "966") or "966"
    for part in re.split(r"[;,/]+", str(raw or "")):
        digits = nsvc.normalize_phone(part, cc)
        if len(digits) >= 9:
            out.append(digits)
    return out



def _broadcast_clients(product="", state="active", customer_type="RASD", client_ids=None):
    """يرجع المشتركين المطابقين مع بريدهم وجوالاتهم (العميل + جهات الاتصال)."""
    where = ["c.CustomerType=?"]
    params = [customer_type]
    if product:
        where.append("s.Product=?")
        params.append(product)
    if state == "active":
        where.append("ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (s.EndDate IS NULL OR s.EndDate>=?)")
        params.append(date.today())
    elif state == "expired":
        where.append("(ISNULL(s.SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (s.EndDate IS NOT NULL AND s.EndDate<?))")
        params.append(date.today())
    rows = fetchall(f"""
        SELECT c.Id AS id, c.CompanyName AS company_name, c.Email AS email, c.Mobile AS mobile,
               c.AccountOwner AS account_owner, s.Product AS product
        FROM dbo.Clients c INNER JOIN dbo.Subscriptions s ON s.ClientId=c.Id
        WHERE {' AND '.join(where)}
        ORDER BY c.CompanyName
    """, tuple(params))
    wanted = {int(x) for x in client_ids} if client_ids is not None else None
    clients = {}
    for r in rows:
        if wanted is not None and int(r["id"]) not in wanted:
            continue
        c = clients.setdefault(r["id"], {
            "id": r["id"], "company_name": r["company_name"], "account_owner": r["account_owner"],
            "products": [], "emails": _split_emails(r["email"]), "phones": _split_phones(r["mobile"]),
            "contact_emails": [], "contact_phones": [],
        })
        if r["product"] and r["product"] not in c["products"]:
            c["products"].append(r["product"])
    if clients:
        for ct in fetchall("SELECT ClientId AS cid, Email AS email, Mobile AS mobile FROM dbo.ClientContacts"):
            c = clients.get(ct["cid"])
            if not c:
                continue
            for e in _split_emails(ct["email"]):
                if e not in c["emails"] and e not in c["contact_emails"]:
                    c["contact_emails"].append(e)
            for p in _split_phones(ct["mobile"]):
                if p not in c["phones"] and p not in c["contact_phones"]:
                    c["contact_phones"].append(p)
    return list(clients.values())



def _broadcast_product_options():
    try:
        return [r["p"] for r in fetchall(
            "SELECT DISTINCT Product AS p FROM dbo.Subscriptions WHERE Product IS NOT NULL AND Product<>N'' ORDER BY Product")]
    except Exception:
        return []



def _broadcast_email_body(company, body):
    sender_name = nsvc._settings().get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"
    greeting = f"عميلنا العزيز {company}،" if company else "عميلنا العزيز،"
    return f"{greeting}\n\n{body}\n\nمع خالص التحية،\n{sender_name}"



def _broadcast_wa_link(phone, company, body):
    return f"https://wa.me/{phone}?text={quote(_broadcast_email_body(company, body))}"



def _broadcast_worker(campaign_id):
    try:
        camp = fetchone("SELECT Id AS id, Subject AS subject, Body AS body FROM dbo.BroadcastCampaigns WHERE Id=?", (campaign_id,))
        if not camp:
            return
        cfg = nsvc._settings()
        smtp = nsvc.SmtpSession(cfg)
        pending = fetchall("""
            SELECT Id AS id, ClientId AS client_id, CompanyName AS company, Product AS product,
                   Channel AS channel, Recipient AS recipient
            FROM dbo.BroadcastRecipients WHERE CampaignId=? AND Status=N'pending'
              AND Channel IN (N'email', N'whatsapp') ORDER BY Id
        """, (campaign_id,))
        try:
            for r in pending:
                values = {"اسم العميل": r["company"] or "", "النظام": r["product"] or ""}
                subject = _broadcast_fill(camp["subject"], values)
                body = _broadcast_fill(camp["body"], values)
                try:
                    if r["channel"] == "email":
                        ok, detail = smtp.send(r["recipient"], subject, _broadcast_email_body(r["company"] or "", body))
                        time.sleep(0.3)
                    else:
                        ok, detail = nsvc.send_whatsapp_notice(cfg, r["recipient"], r["company"] or "الكريم", body)
                        time.sleep(0.15)
                except Exception as exc:
                    ok, detail = False, f"{type(exc).__name__}: {exc}"
                execute(
                    "UPDATE dbo.BroadcastRecipients SET Status=?, Detail=?, SentAt=SYSDATETIME() WHERE Id=?",
                    ("sent" if ok else "failed", (detail or "")[:2000], r["id"]),
                )
        finally:
            smtp.close()
        _broadcast_refresh_status(campaign_id)
        # ملاحظة في ملف كل عميل وصله الإشعار (مرة واحدة لكل عميل في الحملة)
        try:
            done = fetchall("""
                SELECT ClientId AS cid, MAX(r.CompanyName) AS company, MAX(r.Product) AS product, STUFF((SELECT DISTINCT N'، ' + x.Channel FROM dbo.BroadcastRecipients x
                       WHERE x.CampaignId=r.CampaignId AND x.ClientId=r.ClientId AND x.Status=N'sent'
                       FOR XML PATH('')), 1, 2, N'') AS chans
                FROM dbo.BroadcastRecipients r
                WHERE r.CampaignId=? AND r.Status=N'sent' AND r.ClientId IS NOT NULL
                GROUP BY r.CampaignId, r.ClientId
            """, (campaign_id,))
            notes = [("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)",
                      (d["cid"], None, f"تم إرسال إشعار: {_broadcast_fill(camp['subject'], {'اسم العميل': d.get('company') or '', 'النظام': d.get('product') or ''})} ({(d['chans'] or '').replace('email', 'بريد').replace('whatsapp', 'واتساب')})"))
                     for d in done]
            execute_many(notes)
        except Exception:
            traceback.print_exc()
    except Exception:
        traceback.print_exc()
        try:
            execute("UPDATE dbo.BroadcastCampaigns SET Status=N'توقف بخطأ' WHERE Id=?", (campaign_id,))
        except Exception:
            pass
    finally:
        with _broadcast_lock:
            _broadcast_running.discard(campaign_id)



def _broadcast_refresh_status(campaign_id):
    """مكتمل لما ما يبقى شي — أو "بانتظار واتساب يدوي" لو باقي محادثات واتساب تُفتح يدويًا."""
    left = fetchone("""
        SELECT SUM(CASE WHEN Status=N'pending' AND Channel=N'whatsapp_link' THEN 1 ELSE 0 END) AS links
        FROM dbo.BroadcastRecipients WHERE CampaignId=?
    """, (campaign_id,)) or {}
    if int(left.get("links") or 0):
        execute("UPDATE dbo.BroadcastCampaigns SET Status=N'بانتظار واتساب يدوي' WHERE Id=?", (campaign_id,))
    else:
        execute("UPDATE dbo.BroadcastCampaigns SET Status=N'مكتمل', FinishedAt=SYSDATETIME() WHERE Id=?", (campaign_id,))



def _start_broadcast(campaign_id):
    with _broadcast_lock:
        if campaign_id in _broadcast_running:
            return False
        _broadcast_running.add(campaign_id)
    threading.Thread(target=_broadcast_worker, args=(campaign_id,), name=f"DS-Broadcast-{campaign_id}", daemon=True).start()
    return True



def _broadcast_counts(campaign_id):
    row = fetchone("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN Status=N'sent' THEN 1 ELSE 0 END) AS sent,
               SUM(CASE WHEN Status=N'failed' THEN 1 ELSE 0 END) AS failed,
               SUM(CASE WHEN Status=N'pending' AND Channel<>N'whatsapp_link' THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN Status=N'pending' AND Channel=N'whatsapp_link' THEN 1 ELSE 0 END) AS links
        FROM dbo.BroadcastRecipients WHERE CampaignId=?
    """, (campaign_id,)) or {}
    return {k: int(row.get(k) or 0) for k in ("total", "sent", "failed", "pending", "links")}



@app.get("/broadcasts")
@login_required
@require_permission("clients.contact")
def broadcasts():
    product = (request.args.get("product") or "").strip()
    state = request.args.get("state") if request.args.get("state") in BROADCAST_STATES else "active"
    customer_type = "ODOO" if request.args.get("customer_type") == "ODOO" else "RASD"
    clients = _broadcast_clients(product, state, customer_type)
    try:
        campaigns = fetchall("""
            SELECT TOP 15 b.Id AS id, b.Kind AS kind, b.Subject AS subject, b.Channels AS channels, b.Status AS status,
                   b.CreatedAt AS created_at, u.Name AS created_by,
                   (SELECT COUNT(*) FROM dbo.BroadcastRecipients r WHERE r.CampaignId=b.Id AND r.Status=N'sent') AS sent,
                   (SELECT COUNT(*) FROM dbo.BroadcastRecipients r WHERE r.CampaignId=b.Id AND r.Status=N'failed') AS failed,
                   (SELECT COUNT(*) FROM dbo.BroadcastRecipients r WHERE r.CampaignId=b.Id) AS total
            FROM dbo.BroadcastCampaigns b LEFT JOIN dbo.Users u ON u.Id=b.CreatedBy
            ORDER BY b.Id DESC
        """)
    except Exception:
        campaigns = []
    return render_template(
        "broadcasts.html", clients=clients, products=_broadcast_product_options(), product=product,
        state=state, states=BROADCAST_STATES, customer_type=customer_type, kinds=BROADCAST_KINDS,
        channels=nsvc.channel_status(), campaigns=campaigns, today=date.today().isoformat(),
        country_codes=BROADCAST_COUNTRY_CODES, default_cc=get_setting("default_country_code", "966") or "966",
    )



def _broadcast_form_texts():
    kind = request.form.get("kind") if request.form.get("kind") in BROADCAST_KINDS else "custom"
    values = {
        "التاريخ": _broadcast_date_text(request.form.get("notice_date")),
        "الوقت": _broadcast_time_text(request.form.get("time_from"), request.form.get("time_to")),
    }
    subject = _broadcast_fill((request.form.get("subject") or "").strip(), values)[:300]
    body = _broadcast_fill((request.form.get("body") or "").strip(), values)
    return kind, subject, body



@app.post("/broadcasts/send")
@login_required
@require_permission("clients.contact")
def broadcasts_send():
    kind, subject, body = _broadcast_form_texts()
    product = (request.form.get("product") or "").strip()
    state = request.form.get("state") if request.form.get("state") in BROADCAST_STATES else "active"
    customer_type = "ODOO" if request.form.get("customer_type") == "ODOO" else "RASD"
    wa_mode = request.form.get("wa_mode") if request.form.get("wa_mode") in ("api", "link") else ""
    channels = (["email"] if request.form.get("send_email") == "1" else []) + \
               ({"api": ["whatsapp"], "link": ["whatsapp_link"]}.get(wa_mode, []))
    include_contacts = request.form.get("include_contacts") == "1"
    manual_phones = _manual_phones(request.form.get("manual_phones"), request.form.get("country_code"))
    manual_emails = _split_emails(request.form.get("manual_emails"))
    manual_name = (request.form.get("manual_name") or "").strip()[:200]
    manual_product = (request.form.get("manual_product") or "").strip() or product or \
        next(iter(_broadcast_product_options()), "")
    import_rows = _broadcast_form_import_rows(request.form.get("country_code"), manual_product)
    back = url_for("broadcasts", product=product, state=state, customer_type=customer_type)
    try:
        client_ids = [int(x) for x in request.form.getlist("client_ids")]
    except ValueError:
        client_ids = []
    if not subject or not body:
        flash("اكتب عنوان الإشعار ونصه قبل الإرسال.", "error")
        return redirect(back)
    if not channels:
        flash("اختر قناة إرسال واحدة على الأقل (البريد أو واتساب).", "error")
        return redirect(back)
    if not client_ids and not manual_phones and not manual_emails and not import_rows:
        flash("لم يتم تحديد أي مشترك ولا رقم/بريد مباشر.", "error")
        return redirect(back)
    status = nsvc.channel_status()
    not_ready = [("البريد" if c == "email" else "واتساب") + ": ينقص " + "، ".join(status[c]["missing"])
                 for c in channels if c in status and not status[c]["ready"]]
    if not_ready:
        flash("لا يمكن الإرسال قبل إكمال إعدادات القناة — " + " | ".join(not_ready), "error")
        return redirect(back)

    clients = _broadcast_clients(product, state, customer_type, client_ids=client_ids) if client_ids else []
    rows, seen = [], set()
    wa_channel = "whatsapp" if "whatsapp" in channels else ("whatsapp_link" if "whatsapp_link" in channels else "")
    for c in clients:
        prod = product or " و".join(c["products"])
        if "email" in channels:
            for e in c["emails"] + (c["contact_emails"] if include_contacts else []):
                if ("email", e) not in seen:
                    seen.add(("email", e))
                    rows.append((c["id"], c["company_name"], prod, "email", e))
        if wa_channel:
            for p in c["phones"] + (c["contact_phones"] if include_contacts else []):
                if ("wa", p) not in seen:
                    seen.add(("wa", p))
                    rows.append((c["id"], c["company_name"], prod, wa_channel, p))
    # أرقام وإيميلات مكتوبة يدويًا (غير مرتبطة بعميل مسجل)
    if wa_channel:
        for p in manual_phones:
            if ("wa", p) not in seen:
                seen.add(("wa", p))
                rows.append((None, manual_name, manual_product, wa_channel, p))
    if "email" in channels:
        for e in manual_emails:
            if ("email", e) not in seen:
                seen.add(("email", e))
                rows.append((None, manual_name, manual_product, "email", e))
    # قائمة مستوردة من ملف — كل صف باسمه
    for r in import_rows:
        if wa_channel and r["phone"] and ("wa", r["phone"]) not in seen:
            seen.add(("wa", r["phone"]))
            rows.append((None, r["name"], r["product"], wa_channel, r["phone"]))
        if "email" in channels and r["email"] and ("email", r["email"]) not in seen:
            seen.add(("email", r["email"]))
            rows.append((None, r["name"], r["product"], "email", r["email"]))
    if not rows:
        flash("لا يوجد بريد أو جوال صالح للقنوات المختارة (تأكد من الأرقام ومفتاح الدولة).", "error")
        return redirect(back)

    me = current_user()
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.BroadcastCampaigns(Kind,Subject,Body,Channels,ProductFilter,CreatedBy)
            OUTPUT INSERTED.Id VALUES(?,?,?,?,?,?)
        """, (kind, subject, body, ",".join(channels), product or None, me["id"] if me else None))
        campaign_id = int(cur.fetchone()[0])
        cur.fast_executemany = False
        cur.executemany(
            "INSERT INTO dbo.BroadcastRecipients(CampaignId,ClientId,CompanyName,Product,Channel,Recipient) VALUES(?,?,?,?,?,?)",
            [(campaign_id,) + r for r in rows],
        )
        con.commit()
    audit("إرسال إشعار جماعي للمشتركين", "broadcast", campaign_id,
          f"{subject} — {len(clients)} مشترك + {len(manual_phones) + len(manual_emails)} مباشر + {len(import_rows)} من ملف، {len(rows)} رسالة ({','.join(channels)})")
    auto_rows = [r for r in rows if r[3] != "whatsapp_link"]
    link_rows = [r for r in rows if r[3] == "whatsapp_link"]
    # رقم واحد فقط بواتساب العادي: نفتح المحادثة مباشرة بدون المرور بصفحة الحملة
    if len(rows) == 1 and link_rows:
        cid, company, prod, _ch, phone = link_rows[0]
        execute("UPDATE dbo.BroadcastRecipients SET Status=N'sent', Detail=N'فُتحت محادثة واتساب', SentAt=SYSDATETIME() "
                "WHERE CampaignId=?", (campaign_id,))
        _broadcast_refresh_status(campaign_id)
        return redirect(_broadcast_wa_link(phone, company or "", _broadcast_fill(body, {"اسم العميل": company or "", "النظام": prod or ""})))
    if auto_rows:
        _start_broadcast(campaign_id)
    else:
        _broadcast_refresh_status(campaign_id)
    msg = f"تم تجهيز الإشعار: {len(rows)} رسالة."
    if link_rows:
        msg += f" منها {len(link_rows)} واتساب يدوي — اضغط \"فتح التالي\" لإرسالها واحدة واحدة."
    flash(msg, "success")
    return redirect(url_for("broadcast_detail", campaign_id=campaign_id))



@app.post("/broadcasts/test")
@login_required
@require_permission("clients.contact")
def broadcasts_test():
    """إرسال تجريبي لبريدك/جوالك للتأكد من الإعدادات وشكل الرسالة قبل الإرسال للمشتركين."""
    _kind, subject, body = _broadcast_form_texts()
    product = (request.form.get("product") or "").strip() or "رصد التواجد"
    values = {"اسم العميل": "عميل تجريبي", "النظام": product}
    subject, body = _broadcast_fill(subject or "رسالة تجريبية", values), _broadcast_fill(body or "رسالة تجريبية من DS.", values)
    cfg = nsvc._settings()
    results = []
    test_email = (request.form.get("test_email") or "").strip()
    test_phone = (request.form.get("test_phone") or "").strip()
    if not test_email and not test_phone:
        return jsonify(ok=False, results=[{"channel": "—", "ok": False, "detail": "اكتب بريدًا أو جوالًا للتجربة."}])
    if test_email:
        smtp = nsvc.SmtpSession(cfg)
        try:
            ok, detail = smtp.send(test_email, "[تجربة] " + subject, _broadcast_email_body("عميل تجريبي", body))
        finally:
            smtp.close()
        results.append({"channel": "البريد", "ok": ok, "detail": detail})
    if test_phone:
        phones = _manual_phones(test_phone, request.form.get("country_code"))
        if request.form.get("wa_mode") == "link":
            return jsonify(ok=True, results=results, wa_link=_broadcast_wa_link(phones[0], "عميل تجريبي", body) if phones else "")
        ok, detail = nsvc.send_whatsapp_notice(cfg, phones[0] if phones else "", "عميل تجريبي", body)
        results.append({"channel": "واتساب", "ok": ok, "detail": detail})
    return jsonify(ok=all(r["ok"] for r in results), results=results)


# ===== استيراد قائمة مستلمين من ملف Excel (اسم + جوال + بريد) =====
BROADCAST_IMPORT_MAX_ROWS = 5000



_IMPORT_HEADERS = {
    "name": ("اسم العميل", "الاسم", "العميل", "اسم", "name", "customer", "client", "company"),
    "phone": ("رقم الجوال", "الجوال", "جوال", "رقم", "الهاتف", "واتساب", "phone", "mobile", "whatsapp"),
    "email": ("البريد الإلكتروني", "البريد", "الإيميل", "ايميل", "إيميل", "email", "e-mail", "mail"),
    "product": ("النظام", "المنتج", "product", "system"),
}



_IMPORT_SAMPLE_ROWS = {("مؤسسة المثال التجارية", "0501234567"), ("شركة النموذج", "+971501234567")}



def _import_cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()



def _import_header_map(row):
    found = {}
    for idx, cell in enumerate(row):
        txt = _import_cell(cell).lower().replace("(اختياري)", "").strip()
        if not txt:
            continue
        for key, words in _IMPORT_HEADERS.items():
            if key not in found and any(txt == w.lower() or txt.startswith(w.lower()) for w in words):
                found[key] = idx
                break
    return found if ("phone" in found or "email" in found) else None



def _broadcast_import_rows(file_storage):
    """يقرأ ملف xlsx أو csv ويرجع صفوف {name, phone, email, product}."""
    name = (file_storage.filename or "").lower()
    data = file_storage.read()
    if name.endswith(".csv"):
        text = None
        for enc in ("utf-8-sig", "cp1256", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        raw_rows = list(csv.reader(io.StringIO(text or "")))
    elif name.endswith((".xlsx", ".xlsm")):
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
    else:
        raise ValueError("صيغة الملف غير مدعومة — استخدم ملف Excel (xlsx) أو CSV.")
    header, start = None, 0
    for i, r in enumerate(raw_rows[:10]):
        header = _import_header_map(r)
        if header:
            start = i + 1
            break
    if not header:
        header = {"name": 0, "phone": 1, "email": 2, "product": 3}
    out = []
    for r in raw_rows[start:]:
        get = lambda k: _import_cell(r[header[k]]) if k in header and header[k] < len(r) else ""
        item = {"name": get("name")[:200], "phone": get("phone")[:40], "email": get("email")[:200], "product": get("product")[:200]}
        if not (item["phone"] or item["email"]):
            continue
        if (item["name"], item["phone"]) in _IMPORT_SAMPLE_ROWS:   # الصفوف التجريبية في القالب
            continue
        out.append(item)
        if len(out) >= BROADCAST_IMPORT_MAX_ROWS:
            break
    return out



@app.get("/broadcasts/import-template.xlsx")
@login_required
@require_permission("clients.contact")
def broadcasts_import_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "المستلمون"
    ws.sheet_view.rightToLeft = True
    heads = ["اسم العميل", "رقم الجوال", "البريد الإلكتروني", "النظام (اختياري)"]
    widths = [34, 20, 34, 22]
    thin = Side(style="thin", color="D5DCE6")
    for i, (h, w) in enumerate(zip(heads, widths), start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF", size=12)
        c.fill = PatternFill("solid", fgColor="2F5FDB")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        ws.column_dimensions[c.column_letter].width = w
    ws.row_dimensions[1].height = 26
    samples = [("مؤسسة المثال التجارية", "0501234567", "info@example.com", ""),
               ("شركة النموذج", "+971501234567", "", "رصد التواجد")]
    for r, row in enumerate(samples, start=2):
        for col, v in enumerate(row, start=1):
            c = ws.cell(row=r, column=col, value=v)
            c.font = Font(color="8A94A6", italic=True)
    for r in range(2, 1002):
        ws.cell(row=r, column=2).number_format = "@"   # الجوال نص عشان ما يضيع الصفر الأول
    products = [p for p in _broadcast_product_options() if p][:40]
    if products:
        lists = wb.create_sheet("قوائم")
        for i, p in enumerate(products, start=1):
            lists.cell(row=i, column=1, value=p)
        lists.sheet_state = "hidden"
        dv = DataValidation(type="list", formula1=f"'قوائم'!$A$1:$A${len(products)}", allow_blank=True)
        ws.add_data_validation(dv)
        dv.add("D2:D1001")
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("طريقة التعبئة")
    help_ws.sheet_view.rightToLeft = True
    help_ws.column_dimensions["A"].width = 95
    tips = ["طريقة تعبئة قالب المستلمين",
            "1) اكتب كل عميل في صف مستقل في ورقة «المستلمون». الصفان الرماديان أمثلة ويتم تجاهلهما تلقائيًا (تقدر تمسحهما).",
            "2) اسم العميل: يظهر في الرسالة بعد «عميلنا العزيز».",
            "3) رقم الجوال: مثل 0501234567 ويُضاف له مفتاح الدولة المختار في الصفحة، أو اكتبه دوليًا مثل +971501234567.",
            "4) البريد الإلكتروني: اختياري. لازم يكون فيه جوال أو بريد على الأقل في كل صف.",
            "5) النظام: اختياري — إذا تركته فاضي يُستخدم «النظام في الرسالة» المختار في الصفحة.",
            "6) لا تغيّر عناوين الأعمدة. الحد الأقصى 5000 صف في الملف."]
    for i, t in enumerate(tips, start=1):
        c = help_ws.cell(row=i, column=1, value=t)
        c.alignment = Alignment(wrap_text=True, vertical="center")
        if i == 1:
            c.font = Font(bold=True, size=14, color="2F5FDB")
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return send_file(out, as_attachment=True, download_name="DS_Broadcast_Recipients_Template.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")



@app.post("/broadcasts/import")
@login_required
@require_permission("clients.contact")
def broadcasts_import():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(ok=False, error="اختر ملفًا أولاً."), 400
    try:
        rows = _broadcast_import_rows(f)
    except ValueError as e:
        return jsonify(ok=False, error=str(e)), 400
    except Exception:
        app.logger.exception("broadcast import failed")
        return jsonify(ok=False, error="تعذّرت قراءة الملف. تأكد إنه ملف Excel سليم أو استخدم القالب."), 400
    if not rows:
        return jsonify(ok=False, error="ما لقيت أي صف فيه جوال أو بريد. تأكد من تعبئة القالب."), 400
    return jsonify(ok=True, rows=rows, truncated=len(rows) >= BROADCAST_IMPORT_MAX_ROWS)



def _broadcast_form_import_rows(country_code, default_product):
    """صفوف الملف المستورد كما أرسلتها الصفحة (JSON): كل صف له اسمه وجواله وبريده."""
    import json
    try:
        data = json.loads(request.form.get("import_rows") or "[]")
    except ValueError:
        return []
    out = []
    for r in data[:BROADCAST_IMPORT_MAX_ROWS] if isinstance(data, list) else []:
        if not isinstance(r, dict):
            continue
        phones = _manual_phones(str(r.get("phone") or ""), country_code)
        emails = _split_emails(str(r.get("email") or ""))
        if not phones and not emails:
            continue
        out.append({"name": str(r.get("name") or "").strip()[:200],
                    "product": str(r.get("product") or "").strip()[:200] or default_product,
                    "phone": phones[0] if phones else "", "email": emails[0] if emails else ""})
    return out



@app.get("/broadcasts/<int:campaign_id>")
@login_required
@require_permission("clients.contact")
def broadcast_detail(campaign_id):
    camp = fetchone("""
        SELECT b.Id AS id, b.Kind AS kind, b.Subject AS subject, b.Body AS body, b.Channels AS channels,
               b.Status AS status, b.CreatedAt AS created_at, b.FinishedAt AS finished_at, u.Name AS created_by
        FROM dbo.BroadcastCampaigns b LEFT JOIN dbo.Users u ON u.Id=b.CreatedBy WHERE b.Id=?
    """, (campaign_id,))
    if not camp:
        abort(404)
    recipients = fetchall("""
        SELECT Id AS id, ClientId AS client_id, CompanyName AS company, Product AS product, Channel AS channel,
               Recipient AS recipient, Status AS status, Detail AS detail, SentAt AS sent_at
        FROM dbo.BroadcastRecipients WHERE CampaignId=? ORDER BY CASE Status WHEN N'failed' THEN 0 WHEN N'pending' THEN 1 ELSE 2 END, Id
    """, (campaign_id,))
    for r in recipients:
        if r["channel"] == "whatsapp_link":
            text = _broadcast_fill(camp["body"], {"اسم العميل": r["company"] or "", "النظام": r["product"] or ""})
            r["wa_link"] = _broadcast_wa_link(r["recipient"], r["company"] or "", text)
    with _broadcast_lock:
        running = campaign_id in _broadcast_running
    return render_template("broadcast_detail.html", camp=camp, recipients=recipients,
                           counts=_broadcast_counts(campaign_id), running=running, kinds=BROADCAST_KINDS)



@app.get("/broadcasts/<int:campaign_id>/status")
@login_required
@require_permission("clients.contact")
def broadcast_status(campaign_id):
    with _broadcast_lock:
        running = campaign_id in _broadcast_running
    return jsonify(running=running, **_broadcast_counts(campaign_id))



@app.post("/broadcasts/recipient/<int:recipient_id>/mark-sent")
@login_required
@require_permission("clients.contact")
def broadcast_mark_sent(recipient_id):
    """واتساب يدوي: يُعلَّم المستلم كمُرسَل لما يفتح المستخدم المحادثة."""
    row = fetchone("SELECT CampaignId AS cid, ClientId AS client_id FROM dbo.BroadcastRecipients WHERE Id=? AND Channel=N'whatsapp_link'",
                   (recipient_id,))
    if not row:
        return jsonify(ok=False), 404
    execute("UPDATE dbo.BroadcastRecipients SET Status=N'sent', Detail=N'فُتحت محادثة واتساب', SentAt=SYSDATETIME() WHERE Id=?",
            (recipient_id,))
    _broadcast_refresh_status(row["cid"])
    return jsonify(ok=True, **_broadcast_counts(row["cid"]))



@app.post("/broadcasts/<int:campaign_id>/retry")
@login_required
@require_permission("clients.contact")
def broadcast_retry(campaign_id):
    """يعيد إرسال الرسائل الفاشلة فقط (والمعلّقة لو توقف السيرفر أثناء الإرسال)."""
    if not fetchone("SELECT Id AS id FROM dbo.BroadcastCampaigns WHERE Id=?", (campaign_id,)):
        abort(404)
    n = execute("UPDATE dbo.BroadcastRecipients SET Status=N'pending', Detail=NULL WHERE CampaignId=? AND Status=N'failed'", (campaign_id,))
    execute("UPDATE dbo.BroadcastCampaigns SET Status=N'قيد الإرسال', FinishedAt=NULL WHERE Id=?", (campaign_id,))
    started = _start_broadcast(campaign_id)
    audit("إعادة إرسال إشعار جماعي", "broadcast", campaign_id, f"{n} رسالة فاشلة")
    flash("بدأت إعادة الإرسال." if started else "الإرسال يعمل حاليًا لهذه الحملة.", "success")
    return redirect(url_for("broadcast_detail", campaign_id=campaign_id))


@app.errorhandler(403)
def forbidden(_):
    return render_template("403.html"), 403


if __name__ == "__main__":
    try:
        initialize_all()
    except Exception as exc:
        print("\n=== SQL SERVER CONNECTION ERROR ===")
        print(exc)
        print(f"Server: {SQL_SERVER}")
        print(f"Database: {DB_NAME}")
        print("Check SQL Server service, TCP/IP, port 1433, Windows Authentication, and ODBC Driver 17/18.\n")
        raise
    app.run(host="0.0.0.0", port=int(os.environ.get("APP_PORT", "5088")), debug=False)
