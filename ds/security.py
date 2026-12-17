"""الجلسة والمستخدم الحالي، حماية CSRF، ترويسات الأمان، سجل الأخطاء والأمان، وسجل التدقيق."""
import hashlib
import secrets
import time
import traceback
from datetime import datetime
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for
from werkzeug.exceptions import HTTPException, InternalServerError

from db import execute, fetchone
from ds.config import ERROR_LOG_PATH, SECURITY_LOG_PATH
from ds.rbac import ROLE_RANK, has_permission
from ds.settings_store import get_setting
from ds.web import app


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


CSRF_EXEMPT_PREFIXES = ("/q/", "/s/")  # البوابة (/portal) محمية بـ CSRF مثل باقي النظام


CSRF_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def csrf_token():
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def inject_csrf():
    return {"csrf_token": csrf_token}


def _csrf_protect():
    if request.method not in CSRF_UNSAFE_METHODS:
        return
    if request.path in CSRF_EXEMPT_PATHS or request.path.startswith(CSRF_EXEMPT_PREFIXES):
        return
    expected = session.get("_csrf_token") or ""
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    if not expected or not sent or not secrets.compare_digest(sent, expected):
        abort(400, description="انتهت صلاحية الصفحة أو الطلب غير صالح. أعد تحميل الصفحة وحاول مرة أخرى.")


# ---------------------------------------------------------------------------
# الخروج التلقائي بعد مدة خمول (الإعداد session_idle_minutes، 0 = بدون حد).
# آخر نشاط يُحفظ في الجلسة نفسها، ويُحدَّث مرة كل دقيقة على الأكثر حتى لا يتغير الكوكي مع كل طلب.
# ---------------------------------------------------------------------------
SESSION_TOUCH_SECONDS = 60


def _session_idle_timeout():
    if request.endpoint == "static" or not session.get("user_id"):
        return None
    try:
        idle_minutes = max(0, int(get_setting("session_idle_minutes") or 0))
    except (TypeError, ValueError):
        idle_minutes = 0
    now = time.time()
    last_seen = session.get("last_seen")
    if idle_minutes and last_seen and now - float(last_seen) > idle_minutes * 60:
        email = (g.get("_current_user") or (None, {}))[1] or {}
        security_log("SESSION_IDLE_TIMEOUT", email.get("email", ""), f"idle_minutes={idle_minutes}")
        session.clear()
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.accept_mimetypes.best == "application/json":
            return ("انتهت الجلسة بسبب عدم النشاط. سجّل الدخول من جديد.", 401)
        flash(f"تم تسجيل خروجك تلقائيًا بعد {idle_minutes} دقيقة بدون نشاط.", "error")
        return redirect(url_for("login", next=request.full_path if request.method == "GET" else None))
    if not last_seen or now - float(last_seen) > SESSION_TOUCH_SECONDS:
        session["last_seen"] = now
    return None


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
        if session.get("must_enroll_2fa") and request.endpoint not in TWO_FA_ENROLL_ENDPOINTS:
            # مدير نظام والتحقق الثنائي إلزامي ولم يفعّله بعد: لا يصل لأي صفحة غير صفحة التفعيل
            return redirect(url_for("account_security"))
        return fn(*args, **kwargs)
    return wrapped


TWO_FA_ENROLL_ENDPOINTS = {"account_security", "logout"}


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


def audit(action, entity=None, entity_id=None, details=None):
    user = current_user()
    execute("""
        INSERT INTO dbo.AuditLogs(UserId,ActionName,EntityName,EntityId,Details)
        VALUES(?,?,?,?,?)
    """, (user["id"] if user else None, action, entity, entity_id, details))
