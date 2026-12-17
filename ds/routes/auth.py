"""تسجيل الدخول والخروج، إعداد أول مدير، واستعادة كلمة المرور."""
import hashlib
import os
import secrets
import threading
import time

from flask import flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from db import execute, fetchone
from notification_service import send_password_reset_email
from ds.common import _PUBLIC_BASE_CACHE, _cloudflared_url, _tailscale_info
from ds import secret_box, totp
from ds.config import APP_PORT, SETUP_TOKEN
from ds.security import _password_fingerprint, security_log, users_exist
from ds.settings_store import get_setting
from ds.web import app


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
            totp_enabled, _secret = _user_totp(user["id"])
            if totp_enabled:
                # كلمة المرور صحيحة لكن الدخول لا يكتمل قبل رمز التطبيق (الجلسة بدون user_id)
                session.clear()
                session["pending_2fa"] = {"uid": user["id"], "email": email, "at": time.time(),
                                          "next": request.args.get("next") or ""}
                security_log("LOGIN_2FA_REQUIRED", email)
                return redirect(url_for("login_2fa"))
            security_log("LOGIN_OK", email)
            return _complete_login(user, request.args.get("next"), totp_enabled=False)
        _login_record_failure(email)
        security_log("LOGIN_FAILED", email)
        flash("البريد أو كلمة المرور غير صحيحة.", "error")
    return render_template("login.html")


TWO_FA_PENDING_SECONDS = 300


def _user_totp(user_id):
    """(مفعّل؟، المفتاح) — يرجع (False, None) لو الأعمدة غير موجودة بعد أو حصل خطأ."""
    try:
        row = fetchone("SELECT TotpEnabled AS enabled, TotpSecret AS secret FROM dbo.Users WHERE Id=?", (user_id,))
    except Exception:
        return False, None
    if not row or not row.get("enabled"):
        return False, None
    secret = secret_box.decrypt(row.get("secret") or "")
    return (True, secret) if secret else (False, None)


def _complete_login(user, next_target, totp_enabled):
    session.clear()
    session["user_id"] = user["id"]
    session["pwf"] = _password_fingerprint(user["password_hash"])
    execute("UPDATE dbo.Users SET LastLogin=SYSDATETIME() WHERE Id=?", (user["id"],))
    if not totp_enabled and user.get("role") == "admin" and get_setting("require_2fa_admins") == "1":
        session["must_enroll_2fa"] = True
        flash("التحقق الثنائي إلزامي لحسابات مدير النظام. فعّله الآن للمتابعة.", "error")
        return redirect(url_for("account_security"))
    return redirect(_safe_next(next_target))


@app.route("/login/2fa", methods=["GET", "POST"])
def login_2fa():
    pending = session.get("pending_2fa") or {}
    if not pending or time.time() - float(pending.get("at") or 0) > TWO_FA_PENDING_SECONDS:
        session.pop("pending_2fa", None)
        if request.method == "POST" or pending:
            flash("انتهت مهلة إدخال رمز التحقق. سجّل الدخول من جديد.", "error")
        return redirect(url_for("login"))
    email = pending.get("email") or ""
    lock_key = "2fa:" + email
    if request.method == "POST":
        wait = _login_seconds_locked(lock_key)
        if wait:
            security_log("LOGIN_2FA_BLOCKED", email, f"wait_seconds={wait}")
            flash(f"تم إيقاف المحاولة مؤقتاً بسبب رموز خاطئة متكررة. حاول بعد {max(1, wait // 60)} دقيقة.", "error")
            return render_template("login_2fa.html"), 429
        user = fetchone("""
            SELECT Id AS id, Name AS name, Email AS email, PasswordHash AS password_hash,
                   Role AS role, IsActive AS active
            FROM dbo.Users WHERE Id=? AND IsActive=1
        """, (pending.get("uid"),))
        enabled, secret = _user_totp(pending.get("uid"))
        if user and enabled and totp.verify(secret, request.form.get("code")):
            _login_clear(lock_key)
            security_log("LOGIN_OK", email, "2fa")
            return _complete_login(user, pending.get("next"), totp_enabled=True)
        _login_record_failure(lock_key)
        security_log("LOGIN_2FA_FAILED", email)
        flash("رمز التحقق غير صحيح.", "error")
    return render_template("login_2fa.html")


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
