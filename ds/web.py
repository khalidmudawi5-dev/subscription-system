"""كائن Flask الوحيد في النظام (app) وإعداداته الأساسية.

كل وحدة تحتاج تسجيل رابط أو hook تستورد app من هنا. الاسم "app" والمجلد الجذر ثابتان
حتى تبقى مسارات templates و static كما كانت قبل تقسيم الكود.
"""
import os
import secrets

from flask import Flask

from ds.config import BASE_DIR, BEHIND_PROXY, SECRET_KEY_FILE, SECURE_COOKIES

app = Flask("app", root_path=str(BASE_DIR))
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = SECURE_COOKIES

if BEHIND_PROXY:
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

if os.getenv("APP_SECRET_KEY"):
    app.secret_key = os.getenv("APP_SECRET_KEY")
elif SECRET_KEY_FILE.exists():
    app.secret_key = SECRET_KEY_FILE.read_text(encoding="utf-8").strip()
else:
    app.secret_key = secrets.token_hex(32)
    SECRET_KEY_FILE.write_text(app.secret_key, encoding="utf-8")
