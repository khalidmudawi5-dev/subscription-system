"""التقرير الدوري بالبريد: الموعد، الفترة، جمع الأرقام، القالب، والإرسال."""
from datetime import date, datetime

import pytest

TOKEN = "test-token-123"


@pytest.fixture
def rs(app_module):
    import report_service
    return report_service


def test_period_for(rs):
    start, end, key, _ = rs.period_for("weekly", date(2026, 12, 20))
    assert (start, end, key) == (date(2026, 12, 13), date(2026, 12, 20), "weekly:2026-12-13")
    start, end, key, label = rs.period_for("monthly", date(2027, 1, 1))
    assert (start, end, key) == (date(2026, 12, 1), date(2027, 1, 1), "monthly:2026-12-01") and "12/2026" in label


def test_is_due(rs):
    cfg = {"scheduled_report_enabled": "1", "scheduled_report_frequency": "weekly", "scheduled_report_weekday": "6",
           "scheduled_report_hour": "8"}
    sunday = datetime(2026, 12, 20, 9, 0)
    assert rs.is_due(cfg, sunday)[0] is True
    assert rs.is_due(cfg, datetime(2026, 12, 20, 7, 0))[0] is False           # قبل الساعة
    assert rs.is_due(cfg, datetime(2026, 12, 21, 9, 0))[0] is False           # ليس يوم الإرسال
    assert rs.is_due(dict(cfg, scheduled_report_last_key="weekly:2026-12-13"), sunday)[0] is False   # أُرسل
    assert rs.is_due(dict(cfg, scheduled_report_enabled="0"), sunday)[0] is False
    monthly = dict(cfg, scheduled_report_frequency="monthly")
    assert rs.is_due(monthly, datetime(2027, 1, 1, 9))[0] is True and rs.is_due(monthly, sunday)[0] is False


def test_recipients(rs):
    assert rs.recipients({"scheduled_report_recipients": "a@x.sa; b@x.sa،bad\nc@x.sa"}) == ["a@x.sa", "b@x.sa", "c@x.sa"]


def _fake_db(rs, app_module, monkeypatch):
    def fetchone(sql, p=()):
        if "FROM dbo.Invoices" in sql:
            return {"n": 3, "total": 3450}
        if "FROM dbo.Quotations" in sql:
            return {"sent": 4, "accepted": 1, "accepted_value": 1150}
        return {"c": 2}

    def fetchall(sql, p=()):
        if "s.EndDate BETWEEN" in sql:
            return [{"id": 1, "company_name": "شركة الأفق", "product": "رصد التواجد", "end_date": date(2026, 12, 30),
                     "price": 1200, "billing_cycle": "annual", "owner": "خالد"}]
        if "FROM dbo.SupportTickets" in sql:
            return [{"priority": "عالي", "status": "مفتوح", "opened_dt": datetime(2026, 12, 15, 9), "closed_dt": None,
                     "first_response_at": None, "response_due_at": None, "resolve_due_at": None}]
        if "FROM dbo.CustomerSurveys" in sql:
            return [{"kind": "csat", "score": 5}, {"kind": "nps", "score": 10}]
        return []
    monkeypatch.setattr(rs, "fetchone", fetchone)
    monkeypatch.setattr(rs, "fetchall", fetchall)
    app_module.fetchall = lambda *a, **k: []          # revenue_summary
    app_module.fetchone = lambda *a, **k: None


def test_collect_and_render(rs, app_module, monkeypatch):
    _fake_db(rs, app_module, monkeypatch)
    with app_module.app.test_request_context("/"):
        data = rs.collect(date(2026, 12, 13), date(2026, 12, 20), today=date(2026, 12, 20))
        assert data["subscriptions"]["active"] == 2 and len(data["subscriptions"]["expiring"]) == 1
        assert data["revenue"]["collected"] == 3450 and data["sales"]["quotes_accepted"] == 1
        assert data["support"]["opened"] == 1 and data["support"]["breached_now"] == 1
        assert data["satisfaction"]["csat"]["avg"] == 5
        html = rs.render(data, {"system_name": "DS"}, "التقرير الدوري")
    for part in ("شركة الأفق", "3,450.00", "تجاوزت SLA", "+100", "رصد التواجد"):
        assert part in html, part
    assert "3,450.00" in rs.text_version(data, "t")


def test_section_failure_does_not_break_report(rs, app_module, monkeypatch):
    _fake_db(rs, app_module, monkeypatch)
    real = rs.fetchall

    def broken(sql, p=()):
        if "FROM dbo.CustomerSurveys" in sql:
            raise RuntimeError("no table")
        return real(sql, p)
    monkeypatch.setattr(rs, "fetchall", broken)
    with app_module.app.test_request_context("/"):
        data = rs.collect(date(2026, 12, 13), date(2026, 12, 20), today=date(2026, 12, 20))
        assert data["satisfaction"] is None and data["sales"] is not None
        rs.render(data, {}, "t")


def test_send_now_route(rs, app_module, monkeypatch):
    import notification_service as ns
    sent = []

    class Session:
        def __init__(self, cfg):
            pass

        def send(self, to, subject, body, html=None):
            sent.append((to, subject, html))
            return True, "ok"

        def close(self):
            pass
    monkeypatch.setattr(ns, "_settings", lambda: {}, raising=False)
    monkeypatch.setattr(ns, "SmtpSession", Session, raising=False)
    monkeypatch.setattr(rs, "collect", lambda s, e: {"start": s, "end": e, "today": e, "subscriptions": None,
                                                    "revenue": None, "sales": None, "support": None, "satisfaction": None})
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    app_module.users_exist = lambda: True
    app_module.has_permission = lambda u, k: True
    app_module.fetchone = lambda sql, p=(): dict(user) if "FROM dbo.Users" in sql else None
    app_module.fetchall = lambda *a, **k: []
    app_module.execute = lambda *a, **k: None
    real = app_module.system_settings
    app_module.system_settings = lambda: dict(real(), scheduled_report_recipients="boss@x.sa")
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("x")
    r = client.post("/settings/send-report-now", data={"csrf_token": TOKEN})
    assert r.status_code == 302 and sent and sent[0][0] == "boss@x.sa" and "<html" in sent[0][2]
