"""الخروج التلقائي بعد مدة خمول."""
import time

TOKEN = "test-token-123"


def _client(module, idle="30"):
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    module.users_exist = lambda: True
    module.has_permission = lambda u, k: True
    module.fetchone = lambda sql, p=(): dict(user) if "FROM dbo.Users" in sql else None
    module.fetchall = lambda *a, **k: []
    real = module.get_setting
    module.get_setting = lambda k, d=None: idle if k == "session_idle_minutes" else real(k, d)
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = module._password_fingerprint("x")
    return client


def _set_last_seen(client, seconds_ago):
    with client.session_transaction() as s:
        s["last_seen"] = time.time() - seconds_ago


def test_idle_session_is_logged_out(app_module):
    client = _client(app_module, "30")
    _set_last_seen(client, 31 * 60)
    r = client.get("/revenue")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
    with client.session_transaction() as s:
        assert "user_id" not in s


def test_active_session_continues_and_is_touched(app_module):
    client = _client(app_module, "30")
    _set_last_seen(client, 5 * 60)
    assert client.get("/revenue").status_code == 200
    with client.session_transaction() as s:
        assert time.time() - s["last_seen"] < 5


def test_zero_disables_timeout(app_module):
    client = _client(app_module, "0")
    _set_last_seen(client, 10 * 24 * 3600)
    assert client.get("/revenue").status_code == 200


def test_ajax_gets_401(app_module):
    client = _client(app_module, "30")
    _set_last_seen(client, 31 * 60)
    r = client.get("/revenue", headers={"X-Requested-With": "XMLHttpRequest"})
    assert r.status_code == 401
