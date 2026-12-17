"""SLA تذاكر الدعم: المواعيد، الحالات، التقرير، الصفحة، وتنبيه البريد."""
from datetime import datetime, timedelta

from ds import sla

TOKEN = "test-token-123"
NOW = datetime(2026, 6, 1, 12, 0)


def _tgt():
    return sla.targets(lambda k, d=None: d)


def _ticket(priority="عالي", opened_hours_ago=1.0, responded_after=None, closed_after=None, status=None):
    opened = NOW - timedelta(hours=opened_hours_ago)
    t = {"id": 1, "priority": priority, "opened_dt": opened, "status": status or ("مغلق" if closed_after is not None else "مفتوح")}
    if responded_after is not None:
        t["first_response_at"] = opened + timedelta(hours=responded_after)
    if closed_after is not None:
        t["closed_dt"] = opened + timedelta(hours=closed_after)
    return t


def test_default_targets_and_settings_override():
    tgt = _tgt()
    assert tgt["حرج"] == (1, 8) and tgt["منخفض"] == (24, 168)
    custom = sla.targets(lambda k, d=None: {"sla_response_high": "2", "sla_resolve_high": "bad"}.get(k, d))
    assert custom["عالي"] == (2, 24)
    assert sla.target_for("غير معروف", tgt) == tgt["متوسط"]


def test_states_for_open_tickets():
    tgt = _tgt()
    ok = sla.annotate(_ticket("عالي", 1), tgt, NOW)          # رد خلال 4 ساعات: مضى ساعة
    assert ok["response_state"] == "ok" and ok["sla_state"] == "ok" and ok["response_remaining"] == "باقي 3 س"
    risk = sla.annotate(_ticket("عالي", 3.5), tgt, NOW)      # آخر 25% من مدة الرد
    assert risk["response_state"] == "at_risk" and risk["sla_state"] == "at_risk"
    late = sla.annotate(_ticket("عالي", 5), tgt, NOW)
    assert late["response_state"] == "breached" and late["sla_state"] == "breached"
    assert late["response_remaining"] == "متأخر 1 س"
    answered = sla.annotate(_ticket("عالي", 5, responded_after=2), tgt, NOW)
    assert answered["response_state"] == "met" and answered["resolve_state"] == "ok"


def test_states_for_closed_tickets_and_close_counts_as_response():
    tgt = _tgt()
    met = sla.annotate(_ticket("حرج", 10, closed_after=6), tgt, NOW)
    assert met["resolve_state"] == "met" and met["response_state"] == "late"   # لا رد قبل الإغلاق (6 س > 1 س)
    assert met["sla_state"] == "late" and met["resolve_hours"] == 6
    late = sla.annotate(_ticket("حرج", 20, responded_after=0.5, closed_after=12), tgt, NOW)
    assert late["response_state"] == "met" and late["resolve_state"] == "late"


def test_stored_due_dates_win_over_current_settings():
    t = _ticket("منخفض", 2)
    t["response_due_at"] = NOW - timedelta(minutes=5)   # حُفظ عند الفتح بإعداد أقصر
    t["resolve_due_at"] = NOW + timedelta(days=1)
    out = sla.annotate(t, _tgt(), NOW)
    assert out["response_state"] == "breached"


def test_report_per_priority_and_totals():
    tgt = _tgt()
    tickets = [sla.annotate(t, tgt, NOW) for t in (
        _ticket("عالي", 30, responded_after=1, closed_after=10),   # رد ✔ حل ✔
        _ticket("عالي", 30, responded_after=6, closed_after=40 - 10),  # رد ✘ حل ✘ (30 > 24)
        _ticket("عالي", 6),                                         # مفتوح متجاوز
        _ticket("حرج", 0.2),
    )]
    rep = sla.report(tickets)
    high = next(r for r in rep["rows"] if r["priority"] == "عالي")
    assert high["count"] == 3 and high["responded"] == 2 and high["response_met"] == 1 and high["response_pct"] == 50
    assert high["resolved"] == 2 and high["resolve_pct"] == 50 and high["open_breached"] == 1
    assert high["avg_response_hours"] == 3.5
    assert rep["totals"]["count"] == 4 and rep["totals"]["open_breached"] == 1
    low = next(r for r in rep["rows"] if r["priority"] == "منخفض")
    assert low["count"] == 0 and low["response_pct"] is None


def _client(module, captured, rows):
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    module.users_exist = lambda: True
    module.has_permission = lambda u, k: True
    module.support_module_enabled = lambda: True
    module.fetchone = lambda sql, p=(): dict(user) if "FROM dbo.Users" in sql else None

    def fetchall(sql, params=()):
        if "FROM dbo.SupportTickets" in sql:
            return [dict(r) for r in rows]
        return []
    module.fetchall = fetchall
    module.execute = lambda sql, params=(): captured.append((sql, params))
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = module._password_fingerprint("x")
    return client


def test_support_page_shows_sla(app_module):
    now = datetime.now()
    rows = [
        {"id": 1, "client_id": 1, "subject": "دخول متعطل", "priority": "حرج", "status": "مفتوح", "owner": None, "notes": None,
         "opened_at": "2026-06-01 10:00", "closed_at": None, "opened_dt": now - timedelta(hours=3), "closed_dt": None,
         "first_response_at": None, "response_due_at": None, "resolve_due_at": None, "company_name": "شركة أ"},
        {"id": 2, "client_id": 1, "subject": "استفسار", "priority": "منخفض", "status": "مفتوح", "owner": None, "notes": None,
         "opened_at": "2026-06-01 11:00", "closed_at": None, "opened_dt": now - timedelta(hours=1), "closed_dt": None,
         "first_response_at": None, "response_due_at": None, "resolve_due_at": None, "company_name": "شركة ب"},
    ]
    client = _client(app_module, [], rows)
    html = client.get("/support").get_data(as_text=True)
    assert "تقرير SLA" in html and "تجاوزت SLA" in html
    assert html.index("دخول متعطل") < html.index("استفسار")   # المتجاوز أولًا
    assert "/support/tickets/1/respond" in html
    assert client.get("/support?sla_days=999").status_code == 200


def test_ticket_add_stores_due_dates_and_respond(app_module):
    captured = []
    client = _client(app_module, captured, [])
    client.post("/support/tickets/add", data={"client_id": "1", "subject": "x", "priority": "حرج", "csrf_token": TOKEN})
    sql, params = next(c for c in captured if "INSERT INTO dbo.SupportTickets" in c[0])
    assert "ResponseDueAt" in sql and params[-2:] == (60, 480)
    client.post("/support/tickets/add", data={"client_id": "1", "subject": "x", "priority": "<bad>", "csrf_token": TOKEN})
    assert captured[-1][1][2] == "متوسط"
    client.post("/support/tickets/5/respond", data={"csrf_token": TOKEN})
    assert any("FirstResponseAt=SYSDATETIME()" in s and p == (5,) for s, p in captured)
    client.post("/support/tickets/5/close", data={"csrf_token": TOKEN})
    assert any("COALESCE(FirstResponseAt" in s for s, _ in captured)


def test_sla_alert_email(app_module, monkeypatch):
    import sla_service
    settings = {"sla_alerts_enabled": "1", "support_module_enabled": "1", "sla_alert_email": "a@x.sa; b@x.sa"}
    monkeypatch.setattr(sla_service, "_settings", lambda: dict(sla_service.DEFAULTS, **settings))
    tickets = [{"id": 4, "subject": "s", "priority": "حرج", "owner": None, "opened_at": "2026-06-01 10:00",
                "response_breached": 1, "resolve_breached": 0, "company_name": "شركة"}]
    monkeypatch.setattr(sla_service, "breached_tickets", lambda: tickets)
    executed, sent = [], []
    monkeypatch.setattr(sla_service, "execute", lambda sql, params=(): executed.append((sql, params)))

    class Session:
        def __init__(self, cfg):
            pass

        def send(self, to, subject, body):
            sent.append((to, subject, body))
            return True, "ok"

        def close(self):
            pass

    import notification_service as ns
    monkeypatch.setattr(ns, "_settings", lambda: {}, raising=False)
    monkeypatch.setattr(ns, "SmtpSession", Session, raising=False)
    result = sla_service.run_once()
    assert result["sent"] == 1 and [s[0] for s in sent] == ["a@x.sa", "b@x.sa"]
    assert "#4" in sent[0][2] and "لم يتم الرد" in sent[0][2]
    assert "SlaAlertedAt" in executed[0][0] and executed[0][1] == (4,)

    settings["sla_alerts_enabled"] = "0"
    assert sla_service.run_once()["sent"] == 0
