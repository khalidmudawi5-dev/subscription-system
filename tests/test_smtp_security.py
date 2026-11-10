"""تصحيح التعارض بين منفذ SMTP ونوع الحماية (SSL مع 587 كان يفشل: WRONG_VERSION_NUMBER)."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def nsvc(monkeypatch):
    # notification_service الحقيقي (conftest يستبدله بوهمي لاختبارات app)، مع db وهمي
    fake_db = types.ModuleType("db")
    for name in ("fetchone", "fetchall", "execute", "connect"):
        setattr(fake_db, name, lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "db", fake_db)
    spec = importlib.util.spec_from_file_location("ns_real", ROOT / "notification_service.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("port, chosen, expected", [
    (587, "ssl", "tls"),    # الحالة التي ظهرت: Office 365 على 587 مع اختيار SSL
    (587, "tls", "tls"),
    (465, "tls", "ssl"),
    (465, "ssl", "ssl"),
    (25, "none", "none"),
    (2525, "ssl", "ssl"),   # منفذ غير معروف: يُحترم اختيار المستخدم
    (587, "", "tls"),
])
def test_security_matches_port(nsvc, port, chosen, expected):
    assert nsvc.smtp_security({"smtp_security": chosen}, port) == expected


# --- OAuth لـ Microsoft 365 (XOAUTH2) ---------------------------------------

import io
import json
import smtplib
from unittest import mock
from urllib.error import HTTPError

OAUTH_CFG = {
    "smtp_auth_mode": "oauth_m365", "smtp_username": "ds@worldofss.com",
    "smtp_oauth_tenant_id": "worldofss.com", "smtp_oauth_client_id": "app-id", "smtp_oauth_client_secret": "s3cret",
}


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _token_response(token, expires=3599):
    return _Resp(json.dumps({"access_token": token, "expires_in": expires}).encode())


class _FakeSmtp:
    def __init__(self, fail_first=False):
        self.calls = []
        self.fail_first = fail_first

    def auth(self, mechanism, authobject, initial_response_ok=True):
        self.calls.append((mechanism, authobject()))
        assert authobject(b"error-challenge") == ""  # رد فارغ على تحدي الخطأ
        if self.fail_first and len(self.calls) == 1:
            raise smtplib.SMTPAuthenticationError(535, b"5.7.3 Authentication unsuccessful")

    def login(self, user, password):
        self.calls.append(("LOGIN", user, password))


def test_oauth_token_request_and_xoauth2_login(nsvc):
    smtp = _FakeSmtp()
    with mock.patch.object(nsvc.urlrequest, "urlopen", return_value=_token_response("tok1")) as urlopen:
        nsvc.smtp_authenticate(smtp, OAUTH_CFG)
    req = urlopen.call_args[0][0]
    assert req.full_url == "https://login.microsoftonline.com/worldofss.com/oauth2/v2.0/token"
    form = dict(x.split("=", 1) for x in req.data.decode().split("&"))
    assert form["grant_type"] == "client_credentials" and form["client_id"] == "app-id"
    assert form["scope"] == "https%3A%2F%2Foutlook.office365.com%2F.default"
    assert smtp.calls == [("XOAUTH2", "user=ds@worldofss.com\x01auth=Bearer tok1\x01\x01")]


def test_oauth_token_is_cached_then_renewed_on_auth_failure(nsvc):
    with mock.patch.object(nsvc.urlrequest, "urlopen", side_effect=[_token_response("tok1"), _token_response("tok2")]) as urlopen:
        nsvc.smtp_authenticate(_FakeSmtp(), OAUTH_CFG)
        nsvc.smtp_authenticate(_FakeSmtp(), OAUTH_CFG)          # من الذاكرة، بدون طلب جديد
        assert urlopen.call_count == 1
        smtp = _FakeSmtp(fail_first=True)
        nsvc.smtp_authenticate(smtp, OAUTH_CFG)                  # رُفض tok1 ← طلب token جديد
    assert urlopen.call_count == 2
    assert [c[1].split("Bearer ")[1].strip("\x01") for c in smtp.calls] == ["tok1", "tok2"]


def test_oauth_microsoft_error_is_readable(nsvc):
    body = json.dumps({"error": "unauthorized_client",
                       "error_description": "AADSTS700016: Application with identifier 'app-id' was not found.\r\nTrace ID: x"})
    err = HTTPError("u", 400, "Bad Request", {}, io.BytesIO(body.encode()))
    with mock.patch.object(nsvc.urlrequest, "urlopen", side_effect=err):
        with pytest.raises(nsvc.SmtpOAuthError, match="AADSTS700016"):
            nsvc.smtp_authenticate(_FakeSmtp(), OAUTH_CFG)


def test_oauth_incomplete_settings(nsvc):
    with pytest.raises(nsvc.SmtpOAuthError, match="غير مكتمل"):
        nsvc.smtp_authenticate(_FakeSmtp(), dict(OAUTH_CFG, smtp_oauth_client_secret=""))
    status = nsvc.channel_status(dict(OAUTH_CFG, smtp_host="smtp.office365.com", smtp_oauth_client_id=""))
    assert "Client ID" in str(status)


def test_password_mode_unchanged(nsvc):
    smtp = _FakeSmtp()
    nsvc.smtp_authenticate(smtp, {"smtp_username": "u@x.com", "smtp_password": "p"})
    assert smtp.calls == [("LOGIN", "u@x.com", "p")]
    smtp = _FakeSmtp()
    nsvc.smtp_authenticate(smtp, {"smtp_username": "", "smtp_password": ""})
    assert smtp.calls == []
