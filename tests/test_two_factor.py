"""التحقق الثنائي (TOTP): الرموز، تسجيل الدخول بخطوتين، والتفعيل."""
import time

from werkzeug.security import generate_password_hash

from ds import secret_box, totp

TOKEN = "test-token-123"


def test_rfc6238_reference_vector():
    # RFC 6238 Appendix B (SHA1): secret "12345678901234567890", T=59 -> 94287082 (8 أرقام) => آخر 6: 287082
    import base64
    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_at(secret, 59) == "287082"
    assert totp.code_at(secret, 1111111109) == "081804"


def test_verify_window_and_arabic_digits():
    secret = totp.generate_secret()
    now = 1_700_000_000
    code = totp.code_at(secret, now)
    assert totp.verify(secret, code, for_time=now)
    assert totp.verify(secret, code, for_time=now + 30)        # ساعة الجوال متأخرة 30 ثانية
    assert not totp.verify(secret, code, for_time=now + 120)
    arabic = code.translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    assert totp.verify(secret, arabic, for_time=now)
    assert not totp.verify(secret, "12345", for_time=now)
    assert not totp.verify("", code, for_time=now)


def test_provisioning_uri():
    uri = totp.provisioning_uri("ABCDEF", "a@b.com", "DS")
    assert uri.startswith("otpauth://totp/DS%3Aa%40b.com?secret=ABCDEF")


SECRET = totp.generate_secret()


def _setup(module, totp_enabled=True, role="admin"):
    user = {"id": 1, "name": "Admin", "email": "ok@example.com", "role": role, "active": 1,
            "password_hash": generate_password_hash("right-pass")}

    def fake_fetchone(sql, params=()):
        if "TotpEnabled AS enabled" in sql:
            return {"enabled": totp_enabled, "secret": secret_box.encrypt(SECRET), "password_hash": user["password_hash"]}
        if "FROM dbo.Users" in sql:
            return dict(user)
        return None

    module.users_exist = lambda: True
    module.fetchone = fake_fetchone
    module.fetchall = lambda *a, **k: []
    module.execute = lambda *a, **k: None
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
    return client


def _login(client):
    r = client.post("/login", data={"email": "ok@example.com", "password": "right-pass", "csrf_token": TOKEN})
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN  # الدخول يبدأ جلسة جديدة؛ المتصفح يأخذ توكن جديد من الصفحة التالية
    return r


def test_login_with_2fa_requires_code(app_module):
    client = _setup(app_module)
    r = _login(client)
    assert r.status_code == 302 and r.headers["Location"].endswith("/login/2fa")
    with client.session_transaction() as s:
        assert "user_id" not in s and s["pending_2fa"]["uid"] == 1
    r = client.post("/login/2fa", data={"code": "000000", "csrf_token": TOKEN})
    assert r.status_code == 200
    with client.session_transaction() as s:
        assert "user_id" not in s
    r = client.post("/login/2fa", data={"code": totp.code_at(SECRET), "csrf_token": TOKEN})
    assert r.status_code == 302
    with client.session_transaction() as s:
        assert s["user_id"] == 1 and "pending_2fa" not in s


def test_2fa_code_attempts_are_rate_limited(app_module):
    client = _setup(app_module)
    _login(client)
    for _ in range(5):
        client.post("/login/2fa", data={"code": "000000", "csrf_token": TOKEN})
    r = client.post("/login/2fa", data={"code": totp.code_at(SECRET), "csrf_token": TOKEN})
    assert r.status_code == 429


def test_pending_2fa_expires(app_module):
    client = _setup(app_module)
    _login(client)
    with client.session_transaction() as s:
        pending = s["pending_2fa"]
        pending["at"] = time.time() - 1000
        s["pending_2fa"] = pending
    r = client.post("/login/2fa", data={"code": totp.code_at(SECRET), "csrf_token": TOKEN})
    assert r.status_code == 302 and r.headers["Location"].endswith("/login")


def test_login_without_2fa_unchanged(app_module):
    client = _setup(app_module, totp_enabled=False)
    r = _login(client)
    assert r.status_code == 302 and "/login/2fa" not in r.headers["Location"]


def test_mandatory_2fa_forces_admin_to_enroll(app_module, monkeypatch):
    client = _setup(app_module, totp_enabled=False)
    real_get = app_module.get_setting
    monkeypatch.setattr(app_module, "get_setting",
                        lambda k, d=None: "1" if k == "require_2fa_admins" else real_get(k, d))
    r = _login(client)
    assert r.headers["Location"].endswith("/account/security")
    r = client.get("/revenue")
    assert r.status_code == 302 and r.headers["Location"].endswith("/account/security")


def test_enroll_flow(app_module):
    client = _setup(app_module, totp_enabled=False)
    _login(client)
    saved = []
    app_module.execute = lambda sql, params=(): saved.append((sql, params))
    client.post("/account/security", data={"action": "start", "csrf_token": TOKEN})
    with client.session_transaction() as s:
        pending = s["totp_pending"]
    html = client.get("/account/security").get_data(as_text=True)
    assert "data:image/svg+xml" in html and totp.pretty_secret(pending) in html
    client.post("/account/security", data={"action": "confirm", "code": totp.code_at(pending), "csrf_token": TOKEN})
    sql, params = next(x for x in saved if "TotpEnabled=1" in x[0])
    assert secret_box.decrypt(params[0]) == pending
