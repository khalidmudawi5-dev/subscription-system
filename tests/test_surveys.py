"""رضا العملاء: CSAT و NPS، الصفحة العامة، الإرسال، والتقرير."""
from datetime import datetime, timedelta

from ds import surveys

TOKEN = "test-token-123"
SURVEY_TOKEN = "A" * 32


def test_parse_score_ranges():
    assert surveys.parse_score("csat", "5") == 5
    assert surveys.parse_score("csat", "٤") == 4
    assert surveys.parse_score("csat", "0") is None
    assert surveys.parse_score("nps", "0") == 0 and surveys.parse_score("nps", "10") == 10
    assert surveys.parse_score("nps", "11") is None and surveys.parse_score("nps", "x") is None
    assert surveys.parse_score("other", "3") is None


def test_nps_and_summary():
    assert surveys.nps_score([10, 9, 8, 3]) == 25          # (2 − 1) / 4
    assert surveys.nps_score([]) is None
    rows = [{"kind": "csat", "score": 5}, {"kind": "csat", "score": 2}, {"kind": "csat", "score": None},
            {"kind": "nps", "score": 10}, {"kind": "nps", "score": 6}]
    s = surveys.summarize(rows)
    assert s["csat"]["avg"] == 3.5 and s["csat"]["satisfied_pct"] == 50 and s["csat"]["response_rate"] == 67
    assert s["csat"]["distribution"][5] == 1
    assert s["nps"]["score"] == 0 and s["nps"]["promoters"] == 1 and s["nps"]["detractors"] == 1


def test_state(app_module, monkeypatch):
    monkeypatch.setattr(surveys, "get_setting", lambda k, d=None: "30" if k == "survey_valid_days" else d)
    now = datetime(2026, 6, 1)
    assert surveys.state({"sent_at": now - timedelta(days=2), "score": None}, now) == "open"
    assert surveys.state({"sent_at": now - timedelta(days=31), "score": None}, now) == "expired"
    assert surveys.state({"sent_at": now, "score": 4}, now) == "answered"
    assert surveys.state(None) == "missing"


def _row(**kw):
    base = {"id": 3, "token": SURVEY_TOKEN, "kind": "csat", "client_id": 1, "ticket_id": 9, "score": None, "comment": None,
            "sent_at": datetime.now(), "responded_at": None, "company_name": "شركة الأفق", "ticket_subject": "مشكلة دخول"}
    base.update(kw)
    return base


def _public(module, row, executed):
    module.fetchone = lambda sql, p=(): dict(row) if "FROM dbo.CustomerSurveys" in sql and p == (SURVEY_TOKEN,) else None
    module.execute = lambda sql, p=(): executed.append((sql, p))
    return module.app.test_client()


def test_public_page_get_and_answer_without_login_or_csrf(app_module):
    executed = []
    client = _public(app_module, _row(), executed)
    html = client.get(f"/s/{SURVEY_TOKEN}").get_data(as_text=True)
    assert "قيّم تجربتك من 1 إلى 5" in html and "مشكلة دخول" in html and 'name="score"' in html
    r = client.post(f"/s/{SURVEY_TOKEN}", data={"score": "4", "comment": " ممتاز "})
    assert r.status_code == 302 and "done=1" in r.headers["Location"]
    sql, params = executed[-1]
    assert "Score IS NULL" in sql and params == (4, "ممتاز", 3)


def test_public_rejects_bad_score_bot_and_answered(app_module):
    executed = []
    client = _public(app_module, _row(kind="nps"), executed)
    assert "من 0 إلى 10" in client.get(f"/s/{SURVEY_TOKEN}").get_data(as_text=True)
    client.post(f"/s/{SURVEY_TOKEN}", data={"score": "11"})
    assert not [e for e in executed if "CustomerSurveys" in e[0]]
    assert client.post(f"/s/{SURVEY_TOKEN}", data={"score": "9", "website": "spam"}).status_code == 400
    client = _public(app_module, _row(score=5, responded_at=datetime.now()), executed)
    assert "شكرًا لكم" in client.get(f"/s/{SURVEY_TOKEN}").get_data(as_text=True)
    client.post(f"/s/{SURVEY_TOKEN}", data={"score": "1"})
    assert not [e for e in executed if "CustomerSurveys" in e[0]]
    assert _public(app_module, _row(), []).get("/s/short").status_code == 404
    assert _public(app_module, _row(), []).get("/s/" + "B" * 32).status_code == 404


def _staff(module, executed, fetchone_extra):
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    module.users_exist = lambda: True
    module.has_permission = lambda u, k: True
    module.support_module_enabled = lambda: True

    def fetchone(sql, p=()):
        if "FROM dbo.Users" in sql:
            return dict(user)
        return fetchone_extra(sql, p)
    module.fetchone = fetchone
    module.fetchall = lambda *a, **k: []
    module.execute = lambda sql, p=(): executed.append((sql, p))
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = module._password_fingerprint("x")
    return client


def test_send_ticket_csat_and_failure_cleanup(app_module, monkeypatch):
    import notification_service as ns
    sent = []
    outcome = {"ok": True}

    class Session:
        def __init__(self, cfg):
            pass

        def send(self, to, subject, body):
            sent.append((to, subject, body))
            return outcome["ok"], "ok" if outcome["ok"] else "SMTP down"

        def close(self):
            pass

    monkeypatch.setattr(ns, "_settings", lambda: {}, raising=False)
    monkeypatch.setattr(ns, "SmtpSession", Session, raising=False)
    executed = []
    ticket = {"id": 9, "client_id": 1, "subject": "مشكلة دخول", "company_name": "شركة الأفق", "email": "c@h.sa"}
    client = _staff(app_module, executed, lambda sql, p: dict(ticket) if "FROM dbo.SupportTickets" in sql else None)
    r = client.post("/support/tickets/9/survey", data={"csrf_token": TOKEN})
    assert r.status_code == 302
    insert = next(p for s, p in executed if "INSERT INTO dbo.CustomerSurveys" in s)
    assert insert[1] == "csat" and insert[3] == 9 and insert[4] == "c@h.sa"
    assert sent[0][0] == "c@h.sa" and f"/s/{insert[0]}" in sent[0][2] and "مشكلة دخول" in sent[0][2]

    outcome["ok"] = False
    client.post("/support/tickets/9/survey", data={"csrf_token": TOKEN})
    assert any("DELETE FROM dbo.CustomerSurveys" in s for s, _ in executed)  # الرابط الفاشل لا يبقى


def test_close_auto_sends_when_enabled(app_module, monkeypatch):
    import ds.routes.surveys as rs
    calls = []
    monkeypatch.setattr(rs, "send_ticket_csat", lambda tid: (calls.append(tid) or (True, "تم إرسال الاستبيان")))
    executed = []
    client = _staff(app_module, executed, lambda sql, p: None)
    real = app_module.get_setting
    app_module.get_setting = lambda k, d=None: "1" if k == "csat_auto_send" else real(k, d)
    client.post("/support/tickets/7/close", data={"csrf_token": TOKEN})
    assert calls == [7]
    app_module.get_setting = lambda k, d=None: "0" if k == "csat_auto_send" else real(k, d)
    client.post("/support/tickets/8/close", data={"csrf_token": TOKEN})
    assert calls == [7]


def test_nps_send_requires_email(app_module):
    executed = []
    client = _staff(app_module, executed, lambda sql, p: {"id": 1, "company_name": "شركة", "email": ""}
                    if "FROM dbo.Clients" in sql else None)
    r = client.post("/clients/1/nps", data={"csrf_token": TOKEN})
    assert r.status_code == 302 and not any("CustomerSurveys" in s for s, _ in executed)


def test_surveys_report_page(app_module, monkeypatch):
    executed = []
    client = _staff(app_module, executed, lambda sql, p: None)
    rows = [{"id": 1, "kind": "csat", "score": 5, "comment": "ممتاز", "sent_at": datetime.now(), "responded_at": datetime.now(),
             "client_id": 1, "company_name": "شركة الأفق", "ticket_subject": "مشكلة", "ticket_owner": "خالد"},
            {"id": 2, "kind": "nps", "score": 3, "comment": None, "sent_at": datetime.now(), "responded_at": datetime.now(),
             "client_id": 2, "company_name": "مؤسسة", "ticket_subject": None, "ticket_owner": None}]
    app_module.fetchall = lambda sql, p=(): rows if "FROM dbo.CustomerSurveys" in sql else []
    html = client.get("/surveys?days=365").get_data(as_text=True)
    for part in ("رضا العملاء", "ممتاز", "-100", "5/5"):
        assert part in html, part
    assert "رضا العملاء" in html and "ممتاز" in html and "-100" in html and "5/5" in html
