"""التذكير على عدة مراحل (مثل 30 و 14 و 7 و 1 يوم قبل الانتهاء)."""
import importlib.util
from datetime import date, timedelta

import pytest

from ds.reminders import parse_reminder_stages

TOKEN = "test-token-123"


def test_parse_stages():
    assert parse_reminder_stages("30,14,7,1") == [30, 14, 7, 1]
    assert parse_reminder_stages("١، ٧، 30 , 7") == [30, 7, 1]
    assert parse_reminder_stages("1") == [1]           # الإعداد القديم يبقى يعمل
    assert parse_reminder_stages("") == [1]
    assert parse_reminder_stages("abc", default=()) == []
    assert parse_reminder_stages("400,0") == [0]
    assert len(parse_reminder_stages("1,2,3,4,5,6,7,8")) == 6


@pytest.fixture
def real_notifications(app_module):
    """تحميل notification_service الحقيقي (الاختبارات العادية تستبدله بوهمي)."""
    spec = importlib.util.spec_from_file_location("notification_service_real", "notification_service.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_each_stage_sends_once(real_notifications, monkeypatch):
    ns = real_notifications
    today = date.today()
    cfg = dict(ns.DEFAULTS, auto_reminders_enabled="1", auto_email_enabled="1", auto_whatsapp_enabled="0",
               auto_reminder_days="30,7")
    monkeypatch.setattr(ns, "_settings", lambda: cfg)
    queried, sent, logged = [], [], []

    def fake_fetchall(sql, params=()):
        queried.append(params[0])
        return [{"subscription_id": 5, "client_id": 2, "product": "رصد التواجد", "end_date": params[0],
                 "source_status": "فعال", "company_name": "شركة", "email": "c@x.com", "mobile": ""}]

    monkeypatch.setattr(ns, "fetchall", fake_fetchall)
    monkeypatch.setattr(ns, "_was_sent", lambda key: key.endswith(":7"))  # مرحلة 7 أُرسلت سابقًا
    monkeypatch.setattr(ns, "_send_email", lambda cfg, to, company, product, end, days: sent.append(days) or (True, "ok"))
    monkeypatch.setattr(ns, "_upsert_log", lambda **kw: logged.append(kw["days_before"]))
    monkeypatch.setattr(ns, "execute", lambda *a, **k: None)

    result = ns.run_auto_reminders(force=False)
    assert queried == [today + timedelta(days=30), today + timedelta(days=7)]
    assert sent == [30] and logged == [30]
    assert result["sent"] == 1 and result["skipped"] == 1 and result["stages"] == [30, 7]


def test_reminder_message_on_expiry_day(real_notifications):
    assert "ينتهي اليوم" in real_notifications.reminder_message("شركة", "رصد التواجد", date.today(), 0)


def test_settings_save_normalizes_stages(app_module):
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    app_module.users_exist = lambda: True
    app_module.has_permission = lambda u, k: True
    app_module.audit = lambda *a, **k: None
    app_module.fetchone = lambda sql, p=(): dict(user) if "FROM dbo.Users" in sql else None
    app_module.fetchall = lambda *a, **k: []
    saved = {}
    app_module.save_setting = lambda k, v: saved.__setitem__(k, v)
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("x")
    client.post("/settings", data={"csrf_token": TOKEN, "section": "auto_reminders", "auto_reminder_days": "7، 30,1,1"})
    assert saved.get("auto_reminder_days") == "30,7,1"
