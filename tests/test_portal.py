"""بوابة العملاء: الدخول برابط لمرة واحدة، عزل بيانات العميل، الفواتير، وطلبات الدعم."""
import time
from datetime import date, datetime

from ds import portal

TOKEN = "test-token-123"


def test_hash_and_normalize():
    assert portal.hash_token("abc") == portal.hash_token("abc") and len(portal.hash_token("abc")) == 64
    assert portal.normalize_email("  A@B.SA ") == "a@b.sa"
    assert portal.normalize_email("bad") == "" and portal.normalize_email("a b@c.sa") == ""


def test_session_validity():
    sess = {}
    portal.start_session(sess, {"client_id": 5, "email": "a@b.sa", "company_name": "شركة"})
    assert portal.session_valid(sess)
    assert not portal.session_valid(sess, now=time.time() + portal.SESSION_HOURS * 3600 + 1)
    portal.end_session(sess)
    assert sess == {}


def _enable(module, enabled=True, extra=None):
    real = module.get_setting
    extra = extra or {}

    def gs(k, d=None):
        if k == "portal_enabled":
            return "1" if enabled else "0"
        if k in extra:
            return extra[k]
        return real(k, d)
    module.get_setting = gs


def _client(module):
    c = module.app.test_client()
    with c.session_transaction() as s:
        s["_csrf_token"] = TOKEN
    return c


def test_portal_disabled_returns_404(app_module):
    _enable(app_module, False)
    c = _client(app_module)
    assert c.get("/portal/login").status_code == 404
    assert c.get("/portal").status_code == 404


def test_login_request_sends_link_only_for_known_email(app_module, monkeypatch):
    _enable(app_module)
    import ds.routes.portal as rp
    executed, sent = [], []
    app_module.execute = lambda sql, p=(): executed.append((sql, p))
    app_module.fetchall = lambda sql, p=(): [{"id": 7, "company_name": "شركة الأفق"}] if p == ("known@x.sa", "known@x.sa") else []
    monkeypatch.setattr(rp, "_send_login_email", lambda email, company, link: (sent.append((email, company, link)) or (True, "ok")))
    monkeypatch.setattr(rp, "_trusted_base_url", lambda: "https://ds.example.com")
    monkeypatch.setattr(rp, "_forgot_allow", lambda *a: True)
    c = _client(app_module)
    r1 = c.post("/portal/login", data={"email": "Known@X.sa", "csrf_token": TOKEN})
    r2 = c.post("/portal/login", data={"email": "nobody@x.sa", "csrf_token": TOKEN})
    assert r1.headers["Location"] == r2.headers["Location"]          # نفس الرد: لا يكشف البريد المسجّل
    assert len(sent) == 1 and sent[0][0] == "known@x.sa" and sent[0][2].startswith("https://ds.example.com/portal/auth/")
    token = sent[0][2].rsplit("/", 1)[1]
    insert = next(p for s, p in executed if "INSERT INTO dbo.PortalLoginTokens" in s)
    assert insert[0] == 7 and insert[2] == portal.hash_token(token) and token not in insert   # الرمز نفسه لا يُخزن
    assert "تحقق من بريدك" in c.get(r1.headers["Location"]).get_data(as_text=True)
    assert c.post("/portal/login", data={"email": "x@x.sa"}).status_code == 400        # بدون CSRF


def test_rate_limited_login_sends_nothing(app_module, monkeypatch):
    _enable(app_module)
    import ds.routes.portal as rp
    sent = []
    app_module.fetchall = lambda sql, p=(): [{"id": 7, "company_name": "شركة"}]
    app_module.execute = lambda *a, **k: None
    monkeypatch.setattr(rp, "_send_login_email", lambda *a: (sent.append(a) or (True, "ok")))
    monkeypatch.setattr(rp, "_forgot_allow", lambda bucket, key, n: False)
    _client(app_module).post("/portal/login", data={"email": "known@x.sa", "csrf_token": TOKEN})
    assert sent == []


def test_auth_link_starts_session_and_bad_link_fails(app_module):
    _enable(app_module)
    good = "G" * 43
    rows = {portal.hash_token(good): {"id": 1, "client_id": 7, "email": "known@x.sa", "company_name": "شركة الأفق"}}
    app_module.fetchone = lambda sql, p=(): dict(rows[p[0]]) if "PortalLoginTokens" in sql and p and p[0] in rows else None
    app_module.execute = lambda sql, p=(): 1
    c = _client(app_module)
    r = c.get("/portal/auth/" + "B" * 43)
    assert r.headers["Location"].endswith("/portal/login")
    r = c.get("/portal/auth/" + good)
    assert r.headers["Location"].endswith("/portal")
    with c.session_transaction() as s:
        assert s["portal_client_id"] == 7 and "user_id" not in s


def _logged_in(module, client_id=7):
    c = _client(module)
    with c.session_transaction() as s:
        s["portal_client_id"] = client_id
        s["portal_email"] = "known@x.sa"
        s["portal_company"] = "شركة الأفق"
        s["portal_since"] = time.time()
    return c


def test_home_requires_session_and_shows_only_own_data(app_module):
    _enable(app_module)
    app_module.support_module_enabled = lambda: True
    assert _client(app_module).get("/portal").headers["Location"].endswith("/portal/login")
    seen_params = []

    def fetchone(sql, p=()):
        if "FROM dbo.Clients WHERE Id=?" in sql:
            seen_params.append(p)
            return {"id": 7, "company_name": "شركة الأفق", "company_name_en": None, "email": "known@x.sa", "mobile": None,
                    "cr": None, "vat": None, "subdomain": None}
        return None

    def fetchall(sql, p=()):
        seen_params.append(p)
        if "FROM dbo.Subscriptions" in sql:
            return [{"id": 1, "product": "رصد التواجد", "plan": "الباقة المخصصة", "start_date": date(2026, 1, 1),
                     "end_date": date(2030, 1, 1), "source_status": "نشط"}]
        if "FROM dbo.Invoices" in sql:
            return [{"id": 11, "invoice_number": "INV-11", "amount": 1150, "currency": "SAR", "issued_at": datetime(2026, 1, 1)}]
        if "FROM dbo.Quotations" in sql:
            return [{"id": 3, "quote_number": "Q-3", "product": "رصد التواجد", "package_name": "x", "total": 1150,
                     "quote_date": date(2026, 1, 1), "valid_until": None, "status": "مرسل", "public_token": "tok123"}]
        if "FROM dbo.SupportTickets" in sql:
            return [{"id": 5, "subject": "مشكلة دخول", "priority": "عالي", "status": "مفتوح", "opened_at": datetime(2026, 1, 2),
                     "closed_at": None, "first_response_at": None}]
        return []
    app_module.fetchone = fetchone
    app_module.fetchall = fetchall
    html = _logged_in(app_module).get("/portal").get_data(as_text=True)
    for part in ("شركة الأفق", "رصد التواجد", "INV-11", "/portal/invoices/11", "/q/tok123", "مشكلة دخول", "بانتظار الرد",
                 "طلب دعم جديد"):
        assert part in html, part
    assert all(p == (7,) for p in seen_params if p)          # كل الاستعلامات مقيدة بنفس العميل


def test_invoice_of_another_client_is_404(app_module):
    _enable(app_module)
    app_module.fetchone = lambda sql, p=(): {"client_id": 99} if "FROM dbo.Invoices WHERE Id=?" in sql else None
    c = _logged_in(app_module)
    assert c.get("/portal/invoices/11").status_code == 404
    assert c.get("/portal/invoices/11/pdf").status_code == 404


def test_portal_ticket_creates_ticket_with_sla_and_channel(app_module):
    _enable(app_module, extra={"support_email": ""})
    app_module.support_module_enabled = lambda: True
    executed = []
    app_module.execute = lambda sql, p=(): executed.append((sql, p))
    c = _logged_in(app_module)
    r = c.post("/portal/tickets", data={"subject": "تعطل", "details": "التفاصيل", "priority": "حرج", "csrf_token": TOKEN})
    assert r.status_code == 302
    sql, p = next(e for e in executed if "INSERT INTO dbo.SupportTickets" in e[0])
    assert "بوابة العملاء" in sql and p[0] == 7 and p[1] == "تعطل" and p[2] == "حرج" and p[-2:] == (60, 480)
    assert "known@x.sa" in p[3] and "التفاصيل" in p[3]
    executed.clear()
    c.post("/portal/tickets", data={"subject": "", "csrf_token": TOKEN})
    assert not [e for e in executed if "SupportTickets" in e[0]]


def test_logout_clears_only_portal_session(app_module):
    _enable(app_module)
    c = _logged_in(app_module)
    c.post("/portal/logout", data={"csrf_token": TOKEN})
    with c.session_transaction() as s:
        assert "portal_client_id" not in s and s.get("_csrf_token") == TOKEN
