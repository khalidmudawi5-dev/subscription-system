"""اختبارات إصلاحات الأمان والاعتمادية (v7.10.0)."""
import threading
from unittest import mock

import pytest
from werkzeug.security import generate_password_hash


def _no_csrf(app_module):
    funcs = app_module.app.before_request_funcs[None]
    if app_module._csrf_protect in funcs:
        funcs.remove(app_module._csrf_protect)


def _login_as(app_module, client, role="admin", user_id=1, password_hash="h"):
    user = {"id": user_id, "name": "U", "email": "u@example.com", "role": role, "active": 1,
            "password_hash": password_hash}
    app_module.fetchone = lambda sql, params=(): dict(user)
    app_module.fetchall = lambda sql, params=(): []
    app_module.users_exist = lambda: True
    app_module.system_settings = lambda: {}
    with client.session_transaction() as s:
        s["user_id"] = user_id
        s["pwf"] = app_module._password_fingerprint(password_hash)
        s["_csrf_token"] = "t"
    return user


# --- 1) رابط استعادة كلمة المرور لا يتأثر بترويسة Host -------------------------
def test_reset_link_ignores_host_header(app_module, monkeypatch):
    _no_csrf(app_module)
    monkeypatch.setenv("APP_PUBLIC_URL", "https://ds.example.com")
    user = {"id": 1, "name": "x", "email": "a@b.com"}
    sent = mock.MagicMock(return_value=(True, ""))
    with mock.patch.object(app_module, "fetchone", return_value=user), \
         mock.patch.object(app_module, "execute"), \
         mock.patch.object(app_module, "send_password_reset_email", sent):
        app_module.app.test_client().post(
            "/forgot-password", data={"email": "a@b.com"}, headers={"Host": "evil.example"})
    link = sent.call_args[0][2]
    assert link.startswith("https://ds.example.com/reset-password/")
    assert "evil.example" not in link


def test_reset_link_falls_back_to_local_not_host(app_module, monkeypatch):
    monkeypatch.delenv("APP_PUBLIC_URL", raising=False)
    monkeypatch.setattr(app_module, "get_setting", lambda *a, **k: "")
    monkeypatch.setattr(app_module, "_cloudflared_url", lambda: "")
    monkeypatch.setattr(app_module, "_tailscale_info", lambda: {})
    app_module._PUBLIC_BASE_CACHE.update({"url": "", "at": 0.0})
    with app_module.app.test_request_context("/", headers={"Host": "evil.example"}):
        assert app_module._trusted_base_url() == f"http://127.0.0.1:{app_module.APP_PORT}"


# --- 2) Open Redirect -------------------------------------------------------------
@pytest.mark.parametrize("target", [
    "https://evil.example/x", "//evil.example", "/\\evil.example", "\\\\evil", "javascript:alert(1)", "/a\nb", "",
])
def test_safe_next_rejects_external(app_module, target):
    with app_module.app.test_request_context("/"):
        assert app_module._safe_next(target) == "/"


def test_safe_next_keeps_internal(app_module):
    with app_module.app.test_request_context("/"):
        assert app_module._safe_next("/clients/5?tab=notes") == "/clients/5?tab=notes"


def test_login_does_not_redirect_offsite(app_module):
    _no_csrf(app_module)
    u = {"id": 1, "name": "x", "email": "a@b.com", "password_hash": generate_password_hash("pw12345678"),
         "role": "admin", "active": 1}
    with mock.patch.object(app_module, "users_exist", return_value=True), \
         mock.patch.object(app_module, "fetchone", return_value=u), \
         mock.patch.object(app_module, "execute"):
        r = app_module.app.test_client().post(
            "/login?next=https://evil.example/phish", data={"email": "a@b.com", "password": "pw12345678"})
    assert r.status_code == 302
    assert r.headers["Location"] == "/"


# --- 3) نوع المرفق من الامتداد + ترويسات الأمان -----------------------------------
def test_attachment_mime_comes_from_extension(app_module):
    assert app_module._attachment_mime("png") == "image/png"
    assert app_module._attachment_mime(".PDF") == "application/pdf"
    assert app_module._attachment_mime("html") == "application/octet-stream"


def test_security_headers(app_module):
    r = app_module.app.test_client().get("/healthz")
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    assert r.headers["X-Frame-Options"] == "SAMEORIGIN"


# --- الجلسة تُبطل عند تغيير كلمة المرور -------------------------------------------
def test_session_invalidated_after_password_change(app_module):
    client = app_module.app.test_client()
    _login_as(app_module, client, password_hash="old-hash")
    with app_module.app.test_request_context("/"):
        from flask import session
        session["user_id"] = 1
        session["pwf"] = app_module._password_fingerprint("old-hash")
        assert app_module.current_user() is not None
    app_module.fetchone = lambda sql, params=(): {"id": 1, "name": "U", "email": "u@x", "role": "admin",
                                                  "active": 1, "password_hash": "new-hash"}
    with app_module.app.test_request_context("/"):
        from flask import session
        session["user_id"] = 1
        session["pwf"] = app_module._password_fingerprint("old-hash")
        assert app_module.current_user() is None
        assert "user_id" not in session


def test_current_user_is_cached_per_request(app_module):
    calls = []

    def fake_fetchone(sql, params=()):
        calls.append(sql)
        return {"id": 1, "name": "U", "email": "u@x", "role": "admin", "active": 1, "password_hash": "h"}

    app_module.fetchone = fake_fetchone
    with app_module.app.test_request_context("/"):
        from flask import session
        session["user_id"] = 1
        session["pwf"] = app_module._password_fingerprint("h")
        for _ in range(5):
            app_module.current_user()
    assert len(calls) == 1


# --- 4) رفع الصلاحيات ----------------------------------------------------------
def test_can_manage_user_rules(app_module):
    admin, manager = {"role": "admin"}, {"role": "manager"}
    assert app_module._can_manage_user(admin, "admin", "admin")
    assert app_module._can_manage_user(manager, "staff", "viewer")
    assert not app_module._can_manage_user(manager, "staff", "admin")
    assert not app_module._can_manage_user(manager, "admin")


def test_non_admin_cannot_promote_to_admin(app_module):
    client = app_module.app.test_client()
    _login_as(app_module, client, role="manager", user_id=2)
    app_module.has_permission = lambda *a, **k: True
    app_module.valid_role_names = lambda: {"admin", "manager", "staff", "viewer"}
    app_module._target_user_role = lambda uid: "staff"
    executed = []
    app_module.execute = lambda sql, params=(): executed.append(sql)
    r = client.post("/users/5/edit", data={"csrf_token": "t", "name": "X", "email": "x@y.com", "role": "admin"},
                    headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.get_json()["category"] == "error"
    assert not any("UPDATE dbo.Users" in s for s in executed)


def test_non_admin_cannot_reset_admin_password(app_module):
    client = app_module.app.test_client()
    _login_as(app_module, client, role="manager", user_id=2)
    app_module.has_permission = lambda *a, **k: True
    app_module._target_user_role = lambda uid: "admin"
    executed = []
    app_module.execute = lambda sql, params=(): executed.append(sql)
    client.post("/users/1/reset-password", data={"csrf_token": "t", "password": "newpassword1"})
    assert not any("PasswordHash" in s for s in executed)


# --- Webhook --------------------------------------------------------------------
class _FakeCursor:
    def __init__(self, results):
        self.results = list(results)
        self.sql = []

    def execute(self, sql, params=()):
        self.sql.append(" ".join(sql.split()))
        self._last = self.results.pop(0) if self.results else None

    def fetchone(self):
        return self._last

    def fetchall(self):
        return self._last or []


class _FakeCon:
    def __init__(self, cur):
        self.cur, self.committed = cur, False

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self.cur

    def commit(self):
        self.committed = True


def _webhook(app_module, monkeypatch, payload, cursor_results=()):
    settings = {"webhook_api_enabled": "1", "webhook_api_key": "k"}
    monkeypatch.setattr(app_module, "get_setting", lambda key, default=None: settings.get(key, default))
    monkeypatch.setattr(app_module, "audit", lambda *a, **k: None)
    cur = _FakeCursor(cursor_results)
    monkeypatch.setattr(app_module, "connect", lambda *a, **k: _FakeCon(cur))
    r = app_module.app.test_client().post("/api/v1/rasd-tawajud/subscriptions", json=payload,
                                          headers={"X-API-Key": "k"})
    return r, cur


BASE_PAYLOAD = {"company_name": "شركة", "email": "a@b.com", "start_date": "2026-01-01",
                "end_date": "2026-12-31", "amount": 100, "payment_reference": "PAY-1"}


@pytest.mark.parametrize("change", [
    {"start_date": "01/01/2026"}, {"end_date": "2025-01-01"}, {"amount": "abc"}, {"amount": -5},
    {"employee_count": "x"}, {"email": "not-an-email"},
])
def test_webhook_rejects_bad_input(app_module, monkeypatch, change):
    r, cur = _webhook(app_module, monkeypatch, {**BASE_PAYLOAD, **change})
    assert r.status_code == 400
    assert cur.sql == []  # لم يُكتب أي شيء في القاعدة


def test_webhook_duplicate_payment_reference_returns_existing(app_module, monkeypatch):
    r, cur = _webhook(app_module, monkeypatch, BASE_PAYLOAD, cursor_results=[(77, 5, 9, "INV-OLD")])
    body = r.get_json()
    assert r.status_code == 200 and body["duplicate"] is True and body["invoice_id"] == 77
    assert not any(s.startswith("INSERT") for s in cur.sql)


def test_webhook_creates_everything_in_one_transaction(app_module, monkeypatch):
    results = [
        None,        # لا توجد فاتورة بنفس المرجع
        None,        # لا يوجد عميل بنفس البريد
        (11,),       # INSERT Clients
        None,        # لا يوجد اشتراك سابق
        (22,),       # INSERT Subscriptions
        (33,),       # INSERT Invoices
    ]
    r, cur = _webhook(app_module, monkeypatch, {**BASE_PAYLOAD, "mobile": ""}, cursor_results=results)
    body = r.get_json()
    assert r.status_code == 200, body
    assert (body["client_id"], body["subscription_id"], body["invoice_id"]) == (11, 22, 33)
    assert body["client_created"] is True and body["renewed"] is False


# --- PDF ------------------------------------------------------------------------
def test_pdf_busy_when_all_slots_taken(app_module, monkeypatch):
    import quote_service as qsvc
    monkeypatch.setattr(qsvc, "PDF_WAIT_SECONDS", 0.05)
    sem = threading.BoundedSemaphore(1)
    monkeypatch.setattr(qsvc, "_pdf_slots", sem)
    sem.acquire()
    try:
        with pytest.raises(qsvc.PdfBusyError):
            qsvc.html_to_pdf("<p>x</p>", "chrome")
    finally:
        sem.release()


def test_public_pdf_rate_limit(app_module):
    app_module._public_pdf_hits.clear()
    token = "t" * 30
    allowed = [app_module._public_pdf_allow("1.1.1.1", token) for _ in range(app_module.PUBLIC_PDF_MAX_PER_MINUTE + 3)]
    assert allowed.count(True) == app_module.PUBLIC_PDF_MAX_PER_MINUTE
    assert allowed[-1] is False


# --- رابط عرض السعر للعميل يتبع رابط السيرفر الحالي ---------------------------------
def test_quote_link_uses_app_public_url_over_old_setting(app_module, monkeypatch):
    """بعد نقل النظام لسيرفر جديد: APP_PUBLIC_URL يتقدّم على رابط قديم محفوظ في الإعدادات."""
    from ds.routes import quotes as q
    monkeypatch.setenv("APP_PUBLIC_URL", "https://ds-new.example.com/")
    monkeypatch.setattr(q, "get_setting", lambda key, *a, **k: "https://old.example.com" if key == "quote_public_base_url" else "")
    with app_module.app.test_request_context("/", headers={"Host": "127.0.0.1:5088"}):
        link = q._quote_public_url({"public_token": "abc"})
    assert link.startswith("https://ds-new.example.com/")
    assert "old.example.com" not in link


def test_quote_link_uses_setting_when_no_env(app_module, monkeypatch):
    from ds.routes import quotes as q
    monkeypatch.delenv("APP_PUBLIC_URL", raising=False)
    monkeypatch.setattr(q, "get_setting", lambda key, *a, **k: "https://ds.example.com/" if key == "quote_public_base_url" else "")
    with app_module.app.test_request_context("/"):
        assert q._quote_public_url({"public_token": "abc"}).startswith("https://ds.example.com/")
