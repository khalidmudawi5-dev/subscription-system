"""نقطة تشغيل نظام DS: تجمع الحزمة ds وتسجّل الـ hooks والروابط.

الكود نفسه في ds/ (المشترك) و ds/routes/ (الأقسام). production_server.py وملفات التشغيل
تستورد app من هنا كما كانت.
"""
import os
from datetime import date

from flask import flash, redirect, render_template, request, url_for

from db import DB_NAME, SQL_SERVER, initialize_all
from ds.config import APP_PORT, APP_VERSION, LOCAL_DESKTOP
from ds.rbac import MODULES, MODULE_ACTIONS, ROLE_LABELS, _ensure_rbac_seeded, has_permission
from ds.security import (
    _csrf_protect, _log_unhandled_error, _security_headers, _session_idle_timeout, current_user, inject_csrf,
)
from ds.settings_store import support_module_enabled, system_settings
from ds.utils import ar_date_filter
from ds.web import app
import ds.routes as _routes

ROUTE_MODULES = _routes.ALL  # استيراد ds.routes يسجّل روابط كل الأقسام على app


# تسجيل الـ hooks بنفس الترتيب الذي كانت عليه قبل تقسيم الكود (الترتيب يحدد تنفيذها).
app.register_error_handler(Exception, _log_unhandled_error)
app.after_request(_security_headers)
app.context_processor(inject_csrf)
app.before_request(_session_idle_timeout)
app.before_request(_csrf_protect)
app.before_request(_ensure_rbac_seeded)
app.add_template_filter(ar_date_filter, "ar_date")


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


@app.errorhandler(413)
def file_too_large(_):
    flash("حجم الملف أكبر من الحد المسموح (25 MB).", "error")
    return redirect(request.referrer or url_for("odoo_clients"))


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
