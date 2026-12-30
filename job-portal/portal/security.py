"""تسجيل الدخول والجلسة وحماية CSRF وترويسات الأمان."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time

from flask import abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from . import config

PUBLIC = {"login", "static", "health"}
_WINDOW, _MAX = 900, 6
_fails: dict[str, list[float]] = {}
_lock = threading.Lock()


def hash_password(password: str) -> str:
    """hash مرمّز base64 حتى لا تفسد علامة $ في ملفات .env وdocker compose."""
    return base64.urlsafe_b64encode(generate_password_hash(password).encode()).decode()


def _stored() -> str:
    try:
        return base64.urlsafe_b64decode(config.env("PORTAL_PASSWORD_HASH").encode()).decode()
    except ValueError:
        return ""


def _stamp() -> str:
    # تغيير كلمة المرور يُسقط كل الجلسات القديمة.
    return hashlib.sha256(config.env("PORTAL_PASSWORD_HASH").encode()).hexdigest()[:20]


def _blocked(who: str) -> bool:
    with _lock:
        recent = [t for t in _fails.get(who, []) if t > time.time() - _WINDOW]
        _fails[who] = recent
        return len(recent) >= _MAX


def csrf_token() -> str:
    return session.setdefault("csrf", secrets.token_urlsafe(32))


def init_app(app) -> None:
    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def guard():
        if request.endpoint not in PUBLIC and not (session.get("ok") and hmac.compare_digest(session.get("stamp", ""), _stamp())):
            session.pop("ok", None)
            return redirect(url_for("login"))
        if request.method == "POST" and not hmac.compare_digest(request.form.get("csrf", "").encode(), session.get("csrf", "").encode() or b"-"):
            abort(400, "انتهت صلاحية الصفحة. حدّثها وأعد المحاولة")
        return None

    @app.after_request
    def headers(resp):
        resp.headers.setdefault("Content-Security-Policy",
                                "default-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data:; "
                                "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "SAMEORIGIN"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.endpoint != "static":
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if not _stored():
            return render_template("login.html", setup=True), 503
        if request.method == "POST":
            who = request.remote_addr or "?"
            if _blocked(who):
                flash("محاولات كثيرة. انتظر 15 دقيقة ثم أعد المحاولة.", "bad")
                return render_template("login.html"), 429
            if check_password_hash(_stored(), request.form.get("password", "")):
                with _lock:
                    _fails.pop(who, None)
                session.clear()
                session.permanent = True
                session.update(ok=True, stamp=_stamp())
                return redirect(url_for("home"))
            with _lock:
                _fails.setdefault(who, []).append(time.time())
            flash("كلمة المرور غير صحيحة.", "bad")
        return render_template("login.html")

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))
