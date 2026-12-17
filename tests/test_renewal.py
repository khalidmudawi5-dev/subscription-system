"""مسار التجديد: عرض تجديد من الاشتراك، الإنشاء التلقائي، والتحويل مع الفاتورة."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

TOKEN = "test-token-123"


@pytest.fixture
def rsvc(app_module):
    import renewal_service
    return renewal_service


def _sub(**kw):
    row = {"id": 9, "client_id": 3, "product": "رصد التواجد", "plan": "الباقة الذهبية",
           "end_date": date.today() + timedelta(days=20), "price": Decimal("12000"), "billing_cycle": "annual",
           "company_name": "شركة الأفق", "email": "a@x.com", "mobile": "0500000000",
           "employee_count": 100, "identity_users": 2}
    row.update(kw)
    return row


def test_values_copied_from_last_quote(rsvc, monkeypatch):
    last = {"package_name": "باقة سابقة", "face": 1, "voice": 0, "employee_count": 120, "users_count": 3,
            "billing_cycle": "annual", "period_count": 2, "price_per_employee": Decimal("95"),
            "prices_include_vat": 1, "contact_name": "أحمد"}
    monkeypatch.setattr(rsvc, "fetchone", lambda sql, p=(): _sub() if "FROM dbo.Subscriptions s" in sql else last)
    v = rsvc.renewal_quote_values(9, cfg=dict(rsvc.DEFAULTS))
    assert v["employee_count"] == 120 and v["price_per_employee"] == Decimal("95") and v["period_count"] == 2
    assert v["face"] is True and v["contact_name"] == "أحمد" and v["renewal_of_subscription_id"] == 9
    assert "ينتهي في" in v["notes"]


def test_values_from_subscription_price_when_no_previous_quote(rsvc, monkeypatch):
    monkeypatch.setattr(rsvc, "fetchone", lambda sql, p=(): _sub() if "FROM dbo.Subscriptions s" in sql else None)
    v = rsvc.renewal_quote_values(9, cfg=dict(rsvc.DEFAULTS))
    # 12000 قبل الضريبة ÷ 100 موظف = 120 للموظف، غير شامل الضريبة
    assert v["price_per_employee"] == Decimal("120.00") and v["prices_include_vat"] is False
    assert v["package_name"] == "الباقة الذهبية"


def test_values_none_for_other_products(rsvc, monkeypatch):
    monkeypatch.setattr(rsvc, "fetchone", lambda sql, p=(): _sub(product="Odoo ERP"))
    assert rsvc.renewal_quote_values(9, cfg=dict(rsvc.DEFAULTS)) is None


def test_create_returns_existing_open_quote(rsvc, monkeypatch):
    monkeypatch.setattr(rsvc, "fetchone", lambda sql, p=(): {"id": 44} if "RenewalOfSubscriptionId=?" in sql else None)
    monkeypatch.setattr(rsvc, "connect", lambda: (_ for _ in ()).throw(AssertionError("must not insert")))
    assert rsvc.create_renewal_quote(9) == 44


def test_run_once_creates_for_due_subscriptions(rsvc, monkeypatch):
    created = []
    monkeypatch.setattr(rsvc, "due_subscriptions", lambda days: [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(rsvc, "open_renewal_quote_id", lambda sid: 50 if sid == 2 else None)
    monkeypatch.setattr(rsvc, "create_renewal_quote", lambda sid, by, cfg: created.append(sid) or 77)
    assert rsvc.run_once(dict(rsvc.DEFAULTS)) == 1 and created == [1]


def _admin(module):
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    module.users_exist = lambda: True
    module.has_permission = lambda u, k: True
    module.audit = lambda *a, **k: None
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = module._password_fingerprint("x")
    return client, user


def test_renewal_quote_button_redirects_to_new_quote(app_module, monkeypatch, rsvc):
    client, user = _admin(app_module)
    app_module.fetchone = lambda sql, p=(): dict(user) if "FROM dbo.Users" in sql else None
    app_module.fetchall = lambda *a, **k: []
    monkeypatch.setattr(rsvc, "open_renewal_quote_id", lambda sid: None)
    monkeypatch.setattr(rsvc, "create_renewal_quote", lambda sid, by, cfg: 123)
    r = client.post("/subscriptions/9/renewal-quote", data={"csrf_token": TOKEN})
    assert r.status_code == 302 and r.headers["Location"].endswith("/quotes/123")


def test_convert_default_start_is_day_after_current_end(app_module):
    from ds.routes import quotes
    end = date.today() + timedelta(days=10)
    app_module.fetchone = lambda sql, p=(): {"end_date": end}
    start = quotes._convert_default_start({"client_id": 3, "renewal_of_subscription_id": 9})
    assert start == end + timedelta(days=1)
    app_module.fetchone = lambda sql, p=(): {"end_date": date.today() - timedelta(days=200)}
    assert quotes._convert_default_start({"client_id": 3}) == date.today()


def test_quote_subscription_price_per_cycle(app_module):
    from ds.routes import quotes
    assert quotes._quote_subscription_price({"subtotal": "24000", "period_count": 2, "billing_cycle": "annual"}) == (12000.0, "annual")
    assert quotes._quote_subscription_price({"subtotal": "300", "period_count": 3, "billing_cycle": "monthly"}) == (100.0, "monthly")


class _Cur:
    def __init__(self, results):
        self.results, self.sql = list(results), []

    def execute(self, sql, params=()):
        self.sql.append((" ".join(sql.split()), params))
        self._last = self.results.pop(0) if self.results else None

    def fetchone(self):
        return self._last


class _Con:
    def __init__(self, cur):
        self.cur = cur

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self.cur

    def commit(self):
        pass


def test_convert_renews_with_price_and_issues_invoice(app_module):
    client, user = _admin(app_module)
    quote = {"id": 5, "number": "QT-2026-0005", "client_id": 3, "lead_id": None, "company_name": "شركة",
             "product": "رصد التواجد", "package_name": "باقة", "employee_count": 10, "converted_subscription_id": None,
             "subtotal": Decimal("1000"), "vat_amount": Decimal("150"), "total": Decimal("1150"), "vat_rate": Decimal("15"),
             "period_count": 1, "billing_cycle": "annual", "bonus_months": 0}

    def fake_fetchone(sql, p=()):
        if "FROM dbo.Users" in sql:
            return dict(user)
        if "FROM dbo.Quotations q" in sql:
            return dict(quote)
        return None

    app_module.fetchone = fake_fetchone
    app_module.execute = lambda *a, **k: None
    cur = _Cur([None, (9,), None, ("300000000000003",), None, None])
    app_module.connect = lambda *a, **k: _Con(cur)
    r = client.post("/quotes/5/convert", data={"csrf_token": TOKEN, "start_date": "2027-01-01",
                                               "end_date": "2027-12-31", "create_invoice": "1"})
    assert r.status_code == 302
    sub_update = next(params for sql, params in cur.sql if sql.startswith("UPDATE dbo.Subscriptions"))
    assert 1000.0 in sub_update and "annual" in sub_update
    inv = next(params for sql, params in cur.sql if sql.startswith("INSERT INTO dbo.Invoices"))
    assert inv[3] == 1150.0 and inv[5] == 1000.0 and inv[7] == 150.0 and inv[8] == "standard"
