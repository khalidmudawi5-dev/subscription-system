"""تذكير العملاء بقرب انتهاء الدعم الفني."""
from datetime import date

import pytest

TOKEN = "test-token-123"
TODAY = date(2026, 6, 1)


@pytest.fixture
def srs(app_module, monkeypatch):
    import support_reminder_service as srs
    import notification_service as ns
    sent = []

    class Session:
        def __init__(self, cfg):
            pass

        def send(self, to, subject, body):
            sent.append(("email", to, subject, body))
            return True, "ok"

        def close(self):
            pass

    def whatsapp(cfg, recipient, company, product, end_date, days):
        sent.append(("whatsapp", recipient, product, days))
        return True, "HTTP 200"

    monkeypatch.setattr(ns, "_settings", lambda: {"default_country_code": "966"}, raising=False)
    monkeypatch.setattr(ns, "SmtpSession", Session, raising=False)
    monkeypatch.setattr(ns, "_send_whatsapp", whatsapp, raising=False)
    monkeypatch.setattr(ns, "normalize_phone", lambda p, c="966": ("966" + p[1:]) if p else "", raising=False)
    srs._sent = sent
    return srs


def _wire(srs, monkeypatch, settings, contracts, already_sent=()):
    executed = []
    monkeypatch.setattr(srs, "_settings", lambda: dict(srs.DEFAULTS, **settings))

    def fetchall(sql, params=()):
        if "FROM dbo.SupportContracts" in sql:
            return [dict(c) for c in contracts if c["end_date"] == params[0]]
        return []

    def fetchone(sql, params=()):
        if "SupportReminderLog" in sql and "Status=N'sent'" in sql:
            return {"id": 1} if params[0] in already_sent else None
        if "FROM dbo.SupportContracts" in sql:
            return next((dict(c) for c in contracts if c["contract_id"] == params[0]), None)
        return None

    monkeypatch.setattr(srs, "fetchall", fetchall)
    monkeypatch.setattr(srs, "fetchone", fetchone)
    monkeypatch.setattr(srs, "execute", lambda sql, params=(): executed.append((sql, params)))
    return executed


CONTRACTS = [
    {"contract_id": 1, "client_id": 10, "end_date": date(2026, 7, 1), "owner": "خالد", "company_name": "شركة أ",
     "email": "a@a.sa", "mobile": "0501111111"},
    {"contract_id": 2, "client_id": 11, "end_date": date(2026, 6, 8), "owner": None, "company_name": "شركة ب",
     "email": "", "mobile": "0502222222"},
    {"contract_id": 3, "client_id": 12, "end_date": date(2026, 6, 20), "owner": None, "company_name": "شركة ج",
     "email": "c@c.sa", "mobile": None},
]


def test_disabled_by_default(srs, monkeypatch):
    _wire(srs, monkeypatch, {}, CONTRACTS)
    assert srs.run_once(today=TODAY)["enabled"] is False
    assert srs._sent == []


def test_stages_channels_log_and_team_summary(srs, monkeypatch):
    settings = {"support_auto_reminders_enabled": "1", "support_module_enabled": "1", "support_reminder_stages": "30,7",
                "support_reminder_whatsapp": "1", "support_email": "team@ds.sa"}
    executed = _wire(srs, monkeypatch, settings, CONTRACTS)
    result = srs.run_once(today=TODAY)
    # عقد 1 (بعد 30 يوم): بريد + واتساب. عقد 2 (بعد 7 أيام): لا بريد (فشل) + واتساب. عقد 3 ليس في مرحلة.
    assert result["sent"] == 3 and result["failed"] == 1
    emails = [s for s in srs._sent if s[0] == "email"]
    assert emails[0][1] == "a@a.sa" and "شركة أ" in emails[0][3] and "متبقي 30 يوم" in emails[0][3]
    assert emails[-1][1] == "team@ds.sa" and "شركة ب" in emails[-1][3]
    assert ("whatsapp", "966502222222", "الدعم الفني", 7) in srs._sent
    keys = [p[0] for sql, p in executed if "INSERT INTO dbo.SupportReminderLog" in sql]
    assert "SUPPORT:1:email:2026-07-01:30" in keys and "SUPPORT:2:email:2026-06-08:7" in keys
    assert any("UPDATE dbo.SupportContracts SET LastReminderAt" in sql for sql, _ in executed)


def test_already_sent_stage_is_skipped(srs, monkeypatch):
    settings = {"support_auto_reminders_enabled": "1", "support_module_enabled": "1", "support_reminder_stages": "30"}
    _wire(srs, monkeypatch, settings, CONTRACTS, already_sent={"SUPPORT:1:email:2026-07-01:30"})
    result = srs.run_once(today=TODAY)
    assert result["sent"] == 0 and result["skipped"] == 1 and srs._sent == []


def test_manual_reminder(srs, monkeypatch):
    executed = _wire(srs, monkeypatch, {}, CONTRACTS)
    ok, msg = srs.send_manual(3, "email")
    assert ok and "c@c.sa" in msg
    assert any("TriggerType" in sql and "manual" in p for sql, p in executed)
    assert srs.send_manual(3, "fax")[0] is False
    assert srs.send_manual(99, "email")[0] is False


def test_message_wording():
    import support_reminder_service as srs
    assert "ينتهي اليوم" in srs.message("أ", date(2026, 6, 1), 0)
    assert "سينتهي غدًا" in srs.message("أ", date(2026, 6, 1), 1)


def test_support_page_has_remind_buttons_and_route(app_module, monkeypatch):
    import support_reminder_service as srs
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    app_module.users_exist = lambda: True
    app_module.has_permission = lambda u, k: True
    app_module.support_module_enabled = lambda: True
    app_module.fetchone = lambda sql, p=(): dict(user) if "FROM dbo.Users" in sql else None
    contract = {"id": 4, "client_id": 1, "start_date": None, "end_date": date(2026, 7, 1), "status": "نشط", "owner": None,
                "notes": None, "last_reminder_at": None, "last_reminder_channel": None, "company_name": "شركة"}
    app_module.fetchall = lambda sql, p=(): [dict(contract)] if "FROM dbo.SupportContracts" in sql else []
    real = app_module.get_setting
    app_module.get_setting = lambda k, d=None: "1" if k in ("support_reminder_email", "support_reminder_whatsapp") else real(k, d)
    calls = []
    monkeypatch.setattr(srs, "send_manual", lambda cid, ch: (calls.append((cid, ch)) or (True, "تم الإرسال")))
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("x")
    html = client.get("/support").get_data(as_text=True)
    assert "/support/contracts/4/remind" in html and 'value="whatsapp"' in html and "لم يتم" in html
    r = client.post("/support/contracts/4/remind", data={"channel": "whatsapp", "csrf_token": TOKEN})
    assert r.status_code == 302 and calls == [(4, "whatsapp")]
