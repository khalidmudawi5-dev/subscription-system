from werkzeug.security import generate_password_hash

TOKEN = "test-token-123"


def _users(module, password="right-pass"):
    user = {"id": 1, "name": "Tester", "email": "ok@example.com",
            "password_hash": generate_password_hash(password), "role": "admin", "active": 1}
    module.users_exist = lambda: True
    module.fetchone = lambda sql, params=(): user if params and params[0] == "ok@example.com" else None
    module.execute = lambda *a, **k: None


def _client_with_token(module):
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
    return client


# ---- CSRF -------------------------------------------------------------

def test_post_without_token_is_rejected(app_module):
    client = app_module.app.test_client()
    assert client.post("/__probe").status_code in (400, 404)


def test_csrf_blocks_state_change_without_token(app_module):
    app_module.app.add_url_rule("/__probe", "probe", lambda: "ok", methods=["POST"])
    client = app_module.app.test_client()
    assert client.post("/__probe").status_code == 400


def test_csrf_accepts_valid_form_token(app_module):
    app_module.app.add_url_rule("/__probe2", "probe2", lambda: "ok", methods=["POST"])
    client = _client_with_token(app_module)
    assert client.post("/__probe2", data={"csrf_token": TOKEN}).status_code == 200


def test_csrf_accepts_valid_header_token(app_module):
    app_module.app.add_url_rule("/__probe3", "probe3", lambda: "ok", methods=["POST"])
    client = _client_with_token(app_module)
    assert client.post("/__probe3", headers={"X-CSRF-Token": TOKEN}).status_code == 200


def test_csrf_rejects_wrong_token(app_module):
    app_module.app.add_url_rule("/__probe4", "probe4", lambda: "ok", methods=["POST"])
    client = _client_with_token(app_module)
    assert client.post("/__probe4", data={"csrf_token": "wrong"}).status_code == 400


def test_webhook_is_exempt_from_csrf(app_module):
    client = app_module.app.test_client()
    assert client.post("/api/v1/rasd-tawajud/subscriptions").status_code != 400


def test_public_quote_response_is_exempt(app_module):
    client = app_module.app.test_client()
    assert client.post("/q/some-token/respond").status_code != 400


# ---- Login lockout ------------------------------------------------------

def _login(client, email, password):
    return client.post("/login", data={"email": email, "password": password, "csrf_token": TOKEN}).status_code


def test_five_failures_lock_login(app_module):
    _users(app_module)
    client = _client_with_token(app_module)
    for _ in range(5):
        assert _login(client, "ok@example.com", "wrong") == 200
    assert _login(client, "ok@example.com", "right-pass") == 429


def test_lock_applies_to_unknown_email_too(app_module):
    _users(app_module)
    client = _client_with_token(app_module)
    for _ in range(5):
        _login(client, "nobody@example.com", "x")
    assert _login(client, "nobody@example.com", "x") == 429


def test_success_clears_failures(app_module):
    _users(app_module)
    client = _client_with_token(app_module)
    for _ in range(4):
        _login(client, "ok@example.com", "wrong")
    assert _login(client, "ok@example.com", "right-pass") == 302
    assert app_module._login_seconds_locked("ok@example.com") == 0
    assert "ok@example.com" not in app_module._login_failures


# ---- Cookies ------------------------------------------------------------

def test_secure_cookie_off_by_default(app_module):
    assert app_module.app.config["SESSION_COOKIE_SECURE"] is False
    assert app_module.app.config["SESSION_COOKIE_HTTPONLY"] is True
