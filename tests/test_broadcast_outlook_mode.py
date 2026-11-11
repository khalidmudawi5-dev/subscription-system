"""إرسال البريد "من Outlook" من البداية: بدون محاولة SMTP، والرسائل تظهر في قسم Outlook مباشرة."""
import sys
import types

import pytest


class _Cursor:
    def __init__(self, log):
        self.log = log

    def execute(self, sql, params=()):
        self.log.append(("execute", sql, params))

    def fetchone(self):
        return (42,)

    def executemany(self, sql, rows):
        self.log.append(("executemany", sql, list(rows)))


class _Conn:
    def __init__(self, log):
        self.log = log
        self.fast_executemany = False

    def cursor(self):
        return _Cursor(self.log)

    def commit(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def send(app_module, monkeypatch):
    mod = sys.modules["ds.routes.broadcasts"]
    user = {"id": 1, "name": "U", "email": "u@example.com", "role": "admin", "active": 1, "password_hash": "h"}
    app_module.fetchone = lambda sql, params=(): dict(user) if "FROM dbo.Users WHERE Id" in sql else {}
    app_module.fetchall = lambda sql, params=(): []
    app_module.users_exist = lambda: True
    app_module.audit = lambda *a, **k: None
    app_module.execute = lambda *a, **k: 1
    log, started = [], []
    monkeypatch.setattr(mod, "connect", lambda *a, **k: _Conn(log))
    monkeypatch.setattr(mod, "_start_broadcast", lambda cid: started.append(cid) or True)
    # إعداد البريد "غير جاهز" — وضع Outlook لا يحتاجه
    monkeypatch.setattr(mod, "nsvc", types.SimpleNamespace(
        channel_status=lambda: {"email": {"ready": False, "missing": ["SMTP Host"]},
                                "whatsapp": {"ready": False, "missing": []}},
        _settings=lambda: {}))
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("h")
        s["_csrf_token"] = "t"

    def post(**form):
        data = {"csrf_token": "t", "subject": "صيانة مجدولة", "body": "نص", "send_email": "1",
                "manual_emails": "a@x.com, b@y.com", "manual_product": "رصد التواجد"}
        data.update(form)
        return client.post("/broadcasts/send", data=data)

    return types.SimpleNamespace(post=post, log=log, started=started, mod=mod)


def _recipient_channels(log):
    rows = [r for kind, sql, r in log if kind == "executemany" and "BroadcastRecipients" in sql]
    return [row[4] for row in rows[0]] if rows else []


def test_outlook_mode_skips_smtp_and_auto_sender(send):
    resp = send.post(email_mode="outlook")
    assert resp.status_code == 302 and resp.headers["Location"].endswith("/broadcasts/42")
    assert _recipient_channels(send.log) == ["email_outlook", "email_outlook"]
    assert send.started == []  # لا إرسال تلقائي


def test_auto_mode_still_requires_smtp_settings(send):
    resp = send.post(email_mode="auto")
    assert resp.status_code == 302 and "/broadcasts/42" not in resp.headers["Location"]
    assert _recipient_channels(send.log) == [] and send.started == []


def test_auto_mode_uses_email_channel_and_starts_sender(send, monkeypatch):
    monkeypatch.setattr(send.mod, "nsvc", types.SimpleNamespace(
        channel_status=lambda: {"email": {"ready": True, "missing": []}, "whatsapp": {"ready": False, "missing": []}},
        _settings=lambda: {}))
    send.post(email_mode="auto")
    assert _recipient_channels(send.log) == ["email", "email"]
    assert send.started == [42]


def test_manual_outlook_rows_are_not_pending_for_auto_sender(send):
    import inspect
    counts_sql = inspect.getsource(send.mod._broadcast_counts)
    assert "NOT IN (N'whatsapp_link', N'email_outlook')" in counts_sql
    assert "email_outlook" in inspect.getsource(send.mod._outlook_recipients)
    worker_src = inspect.getsource(send.mod._broadcast_worker)
    assert "Channel IN (N'email', N'whatsapp')" in worker_src  # البريد اليدوي لا يدخل الإرسال التلقائي
