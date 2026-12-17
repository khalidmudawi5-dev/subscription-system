"""البحث العام والتاريخ الهجري (أم القرى)."""
from datetime import date, datetime

from ds import hijri

TOKEN = "test-token-123"


def test_hijri_umm_al_qura_known_dates():
    # 1 رمضان 1447 = 18 فبراير 2026 حسب تقويم أم القرى
    assert hijri.to_hijri(date(2026, 2, 18)) == (1447, 9, 1)
    assert hijri.hijri_text("2026-02-18") == "1 رمضان 1447هـ"
    assert hijri.hijri_text(datetime(2026, 2, 18, 10, 30)) == "1 رمضان 1447هـ"
    assert hijri.hijri_text("ليس تاريخًا") == ""
    assert hijri.hijri_text(None) == ""


def test_tabular_fallback_is_close_to_umm_al_qura():
    y, m, d = hijri._tabular(date(2026, 2, 18))
    assert (y, m) in {(1447, 9), (1447, 8)} and (d <= 2 or d >= 29)


def test_ar_date_filter_adds_hijri_for_dates_only(app_module, monkeypatch):
    from ds import utils
    monkeypatch.setattr(utils, "get_setting", lambda k, d=None: "1" if k == "show_hijri_dates" else d)
    out = str(utils.ar_date_filter(date(2026, 2, 18)))
    assert "18 فبراير 2026" in out and 'class="hijri-date"' in out and "رمضان 1447" in out
    assert "hijri-date" in str(utils.ar_date_filter("2026-02-18"))
    # الأوقات (إنشاء/تعديل) تبقى ميلادية فقط
    assert "hijri" not in str(utils.ar_date_filter("2026-02-18 10:30"))
    assert "hijri" not in str(utils.ar_date_filter(datetime(2026, 2, 18, 10, 30)))
    monkeypatch.setattr(utils, "get_setting", lambda k, d=None: "0" if k == "show_hijri_dates" else d)
    assert str(utils.ar_date_filter(date(2026, 2, 18))) == "18 فبراير 2026"


def test_like_pattern_escapes_wildcards():
    from ds.search import like_pattern
    assert like_pattern("50%_[x]") == "%50[%][_][[]x]%"


def _client(module, perms):
    user = {"id": 1, "name": "Staff", "email": "s@example.com", "role": "staff", "active": 1, "password_hash": "x"}
    module.users_exist = lambda: True
    module.has_permission = lambda u, k: k in perms
    module.fetchone = lambda sql, p=(): dict(user) if "FROM dbo.Users" in sql else None
    module.support_module_enabled = lambda: True
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = module._password_fingerprint("x")
    return client


def _fake_fetchall(calls):
    def fetchall(sql, params=()):
        calls.append((sql, params))
        if "FROM dbo.Clients c" in sql and "Invoices" not in sql and "SupportTickets" not in sql:
            return [{"id": 7, "company_name": "شركة الأفق", "company_name_en": "Horizon", "cr": "1010", "vat": None,
                     "email": "a@h.sa", "mobile": "966501234567"}]
        if "FROM dbo.Leads" in sql:
            return [{"id": 3, "company_name": "الأفق للتجارة", "contact_name": "سالم", "status": "جديدة",
                     "mobile": None, "email": None}]
        if "FROM dbo.Quotations" in sql:
            return [{"id": 9, "quote_number": "Q-0009", "company_name": "شركة الأفق", "status": "مرسل", "total": 1150}]
        if "FROM dbo.Invoices" in sql:
            return [{"id": 11, "invoice_number": "INV-11", "amount": 1150, "company_name": "شركة الأفق"}]
        if "FROM dbo.SupportTickets" in sql:
            return [{"id": 5, "client_id": 7, "subject": "مشكلة دخول", "status": "مفتوح", "company_name": "شركة الأفق"}]
        if "FROM dbo.RequirementLog" in sql:
            raise RuntimeError("table missing")
        return []
    return fetchall


def test_search_page_respects_permissions(app_module):
    calls = []
    app_module.fetchall = _fake_fetchall(calls)
    client = _client(app_module, {"clients.view", "quotes.view"})
    r = client.get("/search?q=الأفق")
    html = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "شركة الأفق" in html and "/clients/7" in html and "/quotes/9" in html and "/invoices/11" in html
    assert "الفرص" not in html.split("gs-section")[-1] or "/leads/3" not in html
    sqls = " ".join(sql for sql, _ in calls)
    assert "dbo.Leads" not in sqls and "SupportTickets" not in sqls and "RequirementLog" not in sqls


def test_search_suggest_json_and_failing_section_is_skipped(app_module):
    calls = []
    app_module.fetchall = _fake_fetchall(calls)
    client = _client(app_module, {"clients.view", "leads.view", "leads.edit", "quotes.view", "support.view",
                                  "requirements.view"})
    data = client.get("/search/suggest?q=0501234567").get_json()
    labels = [s["label"] for s in data["sections"]]
    assert labels == ["العملاء", "الفرص", "عروض الأسعار", "الفواتير", "تذاكر الدعم"]  # المتطلبات فشلت فتُتجاوز
    lead = data["sections"][1]["items"][0]
    assert lead["url"].endswith("/leads/3/edit")
    # رقم الجوال المحلي يُبحث أيضًا بدون الصفر في أوله ليطابق 9665...
    client_sql, client_params = next(c for c in calls if "FROM dbo.Clients c" in c[0] and "Invoices" not in c[0])
    assert "%501234567%" in client_params


def test_short_query_runs_no_sql(app_module):
    calls = []
    app_module.fetchall = _fake_fetchall(calls)
    client = _client(app_module, {"clients.view"})
    assert client.get("/search?q=a").status_code == 200
    assert client.get("/search/suggest?q=a").get_json()["sections"] == []
    assert not [c for c in calls if "AppSettings" not in c[0]]


def test_search_requires_login(app_module):
    app_module.users_exist = lambda: True
    r = app_module.app.test_client().get("/search?q=test")
    assert r.status_code == 302 and "/login" in r.headers["Location"]
