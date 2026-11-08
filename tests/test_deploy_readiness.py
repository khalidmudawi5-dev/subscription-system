"""اختبارات الجاهزية للرفع على الدومين: روابط القوالب، الصفحات الرئيسية، /setup، البوابة (Proxy)،
وأزرار الجهاز المحلي على السيرفر السحابي."""
import re
import sys
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
REMOTE = {"REMOTE_ADDR": "203.0.113.5"}


def _login_admin(app_module, client):
    user = {"id": 1, "name": "U", "email": "u@example.com", "role": "admin", "active": 1,
            "created_at": None, "last_login": None, "password_hash": "h"}

    def fetchone(sql, params=()):
        if "FROM dbo.Users WHERE Id" in sql:
            return dict(user)
        return None

    app_module.fetchone = fetchone
    app_module.fetchall = lambda sql, params=(): []
    app_module.users_exist = lambda: True
    with client.session_transaction() as s:
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("h")
        s["_csrf_token"] = "t"


# --- كل url_for في القوالب يشير لمسار موجود (السبب الذي كان يكسر كل الصفحات بخطأ 500) ---
def test_every_template_url_for_has_an_endpoint(app_module):
    endpoints = set(app_module.app.view_functions)
    missing = {}
    for path in (ROOT / "templates").glob("*.html"):
        for name in re.findall(r"url_for\(\s*['\"](\w+)['\"]", path.read_text(encoding="utf-8")):
            if name not in endpoints:
                missing.setdefault(name, []).append(path.name)
    assert not missing, f"قوالب تشير لمسارات غير موجودة: {missing}"


@pytest.mark.parametrize("path", [
    "/settings", "/quotes", "/requirements", "/users", "/broadcasts", "/leads",
])
def test_main_pages_render_for_admin(app_module, path):
    client = app_module.app.test_client()
    _login_admin(app_module, client)
    assert client.get(path).status_code == 200


# --- /setup لا يُفتح من الإنترنت على قاعدة فاضية ---
def _empty_db(app_module):
    app_module.users_exist = lambda: False


def _user_inserts(ex):
    return [c for c in ex.call_args_list if "INSERT INTO dbo.Users" in c[0][0]]


def test_setup_blocked_from_remote_without_token(app_module):
    _empty_db(app_module)
    app_module.SETUP_TOKEN = ""
    client = app_module.app.test_client()
    assert client.get("/setup", environ_base=REMOTE).status_code == 403
    with client.session_transaction() as s:
        s["_csrf_token"] = "t"
    with mock.patch.object(app_module, "execute") as ex:
        r = client.post("/setup", environ_base=REMOTE, data={
            "csrf_token": "t", "name": "x", "email": "x@x.com", "password": "12345678"})
    assert r.status_code == 403
    assert not _user_inserts(ex)


def test_setup_remote_requires_correct_token(app_module):
    _empty_db(app_module)
    app_module.SETUP_TOKEN = "s3cret-token"
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = "t"
    form = {"csrf_token": "t", "name": "x", "email": "x@x.com", "password": "12345678"}
    with mock.patch.object(app_module, "execute", return_value=1) as ex:
        client.post("/setup", environ_base=REMOTE, data=dict(form, setup_token="wrong"))
        assert not _user_inserts(ex)
        r = client.post("/setup", environ_base=REMOTE, data=dict(form, setup_token="s3cret-token"))
    assert r.status_code == 302
    assert len(_user_inserts(ex)) == 1


def test_setup_allowed_from_server_itself(app_module):
    _empty_db(app_module)
    app_module.SETUP_TOKEN = ""
    client = app_module.app.test_client()
    page = client.get("/setup")
    assert page.status_code == 200
    assert b'name="csrf_token"' in page.data
    with client.session_transaction() as s:
        s["_csrf_token"] = "t"
    with mock.patch.object(app_module, "execute", return_value=1) as ex:
        r = client.post("/setup", data={
            "csrf_token": "t", "name": "x", "email": "x@x.com", "password": "12345678"})
    assert r.status_code == 302
    inserts = _user_inserts(ex)
    assert len(inserts) == 1 and "WHERE NOT EXISTS" in inserts[0][0][0]


# --- البوابة: عنوان المستخدم الحقيقي يُقرأ فقط عند APP_BEHIND_PROXY=1 ---
def _reload_app(monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    sys.modules.pop("app", None)
    import app as module
    module.app.config.update(TESTING=True)
    return module


def _seen_ip(module):
    @module.app.get("/_test_ip")
    def _test_ip():
        from flask import request
        return f"{request.remote_addr}|{request.scheme}"
    return module.app.test_client().get(
        "/_test_ip", headers={"X-Forwarded-For": "198.51.100.7", "X-Forwarded-Proto": "https"}).data.decode()


def test_proxy_headers_trusted_only_when_enabled(app_module, monkeypatch):
    module = _reload_app(monkeypatch, APP_BEHIND_PROXY="1")
    assert _seen_ip(module) == "198.51.100.7|https"
    module = _reload_app(monkeypatch, APP_BEHIND_PROXY="0")
    assert _seen_ip(module) == "127.0.0.1|http"


# --- على السيرفر السحابي لا تُشغَّل برامج (Outlook/PowerShell) على السيرفر ---
@pytest.mark.parametrize("route", ["local/email-draft", "local/clipboard"])
def test_local_desktop_routes_do_nothing_on_cloud(app_module, route):
    client = app_module.app.test_client()
    _login_admin(app_module, client)
    app_module.LOCAL_DESKTOP = False
    with mock.patch.object(app_module, "_quote_get", return_value={"id": 5}), \
         mock.patch.object(app_module.subprocess, "Popen") as popen, \
         mock.patch.object(app_module.subprocess, "run") as run:
        r = client.post(f"/quotes/5/{route}", data={"csrf_token": "t"})
    assert r.get_json() == {"ok": False, "message": ""}
    popen.assert_not_called()
    run.assert_not_called()
