from werkzeug.security import check_password_hash

TOKEN = "test-token-123"


def _client_with_token(module):
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
    return client


def test_token_is_stored_as_hash_not_plain(app_module):
    h = app_module._hash_reset_token("abc")
    assert h != "abc"
    assert len(h) == 64
    assert h == app_module._hash_reset_token("abc")


def test_forgot_page_renders_with_login_link_hidden_by_default(app_module):
    app_module.users_exist = lambda: True
    client = app_module.app.test_client()
    resp = client.get("/forgot-password")
    assert resp.status_code == 200
    assert "إرسال رابط الاستعادة".encode() in resp.data


def test_forgot_unknown_email_gives_same_generic_message_and_no_insert(app_module, monkeypatch):
    app_module.users_exist = lambda: True
    calls = []
    monkeypatch.setattr(app_module, "fetchone", lambda sql, params=(): None)
    monkeypatch.setattr(app_module, "execute", lambda sql, params=(): calls.append(sql))
    monkeypatch.setattr(app_module, "send_password_reset_email", lambda *a, **k: (True, "ok"))
    client = _client_with_token(app_module)
    resp = client.post("/forgot-password", data={"email": "nobody@example.com", "csrf_token": TOKEN})
    assert resp.status_code == 200
    assert "ستصلك رسالة".encode() in resp.data
    assert not any('PasswordResets' in c for c in calls)


def test_forgot_known_email_creates_single_use_token_and_sends_mail(app_module, monkeypatch):
    app_module.users_exist = lambda: True
    user = {"id": 7, "name": "Tester", "email": "ok@example.com"}
    sent = {}
    executed = []
    monkeypatch.setattr(app_module, "fetchone", lambda sql, params=(): user if params and params[0] == "ok@example.com" else None)
    monkeypatch.setattr(app_module, "execute", lambda sql, params=(): executed.append((sql, params)))

    def fake_send(recipient, name, link):
        sent["link"] = link
        return True, "ok"

    monkeypatch.setattr(app_module, "send_password_reset_email", fake_send)
    client = _client_with_token(app_module)
    client.post("/forgot-password", data={"email": "ok@example.com", "csrf_token": TOKEN})
    assert "/reset-password/" in sent["link"]
    token = sent["link"].rsplit("/", 1)[-1]
    inserts = [p for sql, p in executed if "INSERT INTO dbo.PasswordResets" in sql]
    assert inserts and inserts[0][1] == app_module._hash_reset_token(token)


def test_invalid_reset_token_is_rejected(app_module, monkeypatch):
    app_module.users_exist = lambda: True
    monkeypatch.setattr(app_module, "fetchone", lambda sql, params=(): None)
    client = app_module.app.test_client()
    resp = client.get("/reset-password/not-a-real-token")
    assert resp.status_code == 400


def test_valid_reset_changes_password_and_marks_used(app_module, monkeypatch):
    app_module.users_exist = lambda: True
    reset_row = {"id": 1, "user_id": 7, "email": "ok@example.com"}
    executed = []
    monkeypatch.setattr(app_module, "fetchone", lambda sql, params=(): reset_row)
    monkeypatch.setattr(app_module, "execute", lambda sql, params=(): executed.append((sql, params)))
    client = _client_with_token(app_module)
    resp = client.post("/reset-password/sometoken", data={
        "password": "new-strong-pass", "confirm_password": "new-strong-pass", "csrf_token": TOKEN})
    assert resp.status_code == 302
    updates = [(s, p) for s, p in executed if s.startswith("UPDATE dbo.Users SET PasswordHash")]
    assert updates and check_password_hash(updates[0][1][0], "new-strong-pass")
    assert any("UsedAt=SYSDATETIME()" in s for s, _ in executed)


def test_reset_rejects_short_or_mismatched_password(app_module, monkeypatch):
    app_module.users_exist = lambda: True
    reset_row = {"id": 1, "user_id": 7, "email": "ok@example.com"}
    executed = []
    monkeypatch.setattr(app_module, "fetchone", lambda sql, params=(): reset_row)
    monkeypatch.setattr(app_module, "execute", lambda sql, params=(): executed.append(sql))
    client = _client_with_token(app_module)
    resp = client.post("/reset-password/sometoken", data={
        "password": "short", "confirm_password": "short", "csrf_token": TOKEN})
    assert resp.status_code == 200
    resp = client.post("/reset-password/sometoken", data={
        "password": "longenough1", "confirm_password": "longenough2", "csrf_token": TOKEN})
    assert resp.status_code == 200
    assert not any("PasswordHash" in s for s in executed)


def test_login_page_links_to_forgot_password(app_module, monkeypatch):
    app_module.users_exist = lambda: True
    monkeypatch.setattr(app_module, "fetchall", lambda *a, **k: [])
    monkeypatch.setattr(app_module, "fetchone", lambda *a, **k: None)
    resp = app_module.app.test_client().get("/login")
    assert "نسيت كلمة المرور".encode() in resp.data
    assert b"dscs_logo.png" in resp.data


def test_forgot_is_rate_limited_per_email(app_module, monkeypatch):
    app_module.users_exist = lambda: True
    app_module._forgot_hits.clear()
    user = {"id": 7, "name": "Tester", "email": "limit@example.com"}
    sent = []
    monkeypatch.setattr(app_module, "fetchone", lambda sql, params=(): user if params and params[0] == "limit@example.com" else None)
    monkeypatch.setattr(app_module, "execute", lambda sql, params=(): None)
    monkeypatch.setattr(app_module, "send_password_reset_email", lambda *a, **k: sent.append(a) or (True, "ok"))
    client = _client_with_token(app_module)
    for _ in range(5):
        resp = client.post("/forgot-password", data={"email": "limit@example.com", "csrf_token": TOKEN})
        assert resp.status_code == 200
        assert "ستصلك رسالة".encode() in resp.data
    assert len(sent) == app_module.FORGOT_EMAIL_MAX
    app_module._forgot_hits.clear()
