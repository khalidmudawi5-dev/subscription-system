"""أسعار الاشتراكات ومؤشرات الإيراد (MRR / ARR / التجديدات القادمة)."""
from datetime import date, timedelta
from decimal import Decimal

TOKEN = "test-token-123"


def test_monthly_value_by_cycle(app_module):
    from ds import revenue as rev
    assert rev.monthly_value(1200, "annual") == Decimal("100.00")
    assert rev.monthly_value(300, "quarterly") == Decimal("100.00")
    assert rev.monthly_value(100, "monthly") == Decimal("100.00")
    assert rev.monthly_value(600, "semiannual") == Decimal("100.00")
    assert rev.monthly_value(1200, "weird") == Decimal("100.00")  # غير معروف = سنوي
    assert rev.monthly_value(None, "annual") == Decimal("0")


def test_parse_price_accepts_arabic_digits_and_rejects_bad_values(app_module):
    from ds import revenue as rev
    assert rev.parse_price("١٬٢٠٠") == Decimal("1200.00")
    assert rev.parse_price("1,500.5") == Decimal("1500.50")
    assert rev.parse_price("") is None
    assert rev.parse_price("abc") is None
    assert rev.parse_price("-5") is None


def test_cycle_from_period(app_module):
    from ds import revenue as rev
    start = date(2026, 1, 1)
    assert rev.cycle_from_period(start, start + timedelta(days=30)) == "monthly"
    assert rev.cycle_from_period(start, start + timedelta(days=90)) == "quarterly"
    assert rev.cycle_from_period(start, start + timedelta(days=181)) == "semiannual"
    assert rev.cycle_from_period(start, date(2026, 12, 31)) == "annual"


def test_revenue_summary(app_module, monkeypatch):
    from ds import revenue as rev
    today = date(2026, 6, 1)
    active = [
        {"id": 1, "price": Decimal("1200"), "billing_cycle": "annual", "end_date": today + timedelta(days=10), "subscription_type": "مدفوع"},
        {"id": 2, "price": Decimal("300"), "billing_cycle": "monthly", "end_date": today + timedelta(days=200), "subscription_type": "مدفوع"},
        {"id": 3, "price": None, "billing_cycle": None, "end_date": None, "subscription_type": "مدفوع"},
        {"id": 4, "price": Decimal("999"), "billing_cycle": "annual", "end_date": None, "subscription_type": "مجاني"},
    ]
    lost = [{"price": Decimal("2400"), "billing_cycle": "annual"}]

    def fake_fetchall(sql, params=()):
        if "s.EndDate < ?" in sql:
            return lost
        if "FROM dbo.Invoices" in sql:
            return [{"total": Decimal("500")}]
        return active

    monkeypatch.setattr(rev, "fetchall", fake_fetchall)
    monkeypatch.setattr(rev, "get_setting", lambda k, d=None: "15")
    s = rev.revenue_summary(today)
    assert s["mrr"] == Decimal("400.00")  # 100 + 300 (المجاني والبدون سعر لا يدخلان)
    assert s["arr"] == Decimal("4800.00")
    assert s["priced"] == 2 and s["unpriced"] == 1
    assert s["at_risk"][30] == Decimal("1200") and s["at_risk"][90] == Decimal("1200")
    assert s["lost_mrr"] == Decimal("200.00") and s["lost_count"] == 1
    assert s["collected_month"] == Decimal("500")


def test_monthly_collections_fills_empty_months(app_module, monkeypatch):
    from ds import revenue as rev
    monkeypatch.setattr(rev, "fetchall", lambda sql, params=(): [{"y": 2026, "m": 5, "total": Decimal("1000"), "invoices": 2}])
    monkeypatch.setattr(rev, "get_setting", lambda k, d=None: "15")
    months = rev.monthly_collections(date(2026, 6, 15), months=12)
    assert len(months) == 12 and months[0]["key"] == "2025-07" and months[-1]["key"] == "2026-06"
    may = next(m for m in months if m["key"] == "2026-05")
    assert may["pct"] == 100 and may["invoices"] == 2


def _admin_client(module):
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1, "password_hash": "x"}
    module.users_exist = lambda: True
    module.fetchone = lambda sql, params=(): dict(user) if "FROM dbo.Users" in sql else None
    module.fetchall = lambda *a, **k: []
    module.has_permission = lambda u, k: True
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = module._password_fingerprint("x")
    return client


def test_revenue_page_renders(app_module):
    client = _admin_client(app_module)
    resp = client.get("/revenue")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "الإيراد الشهري المتكرر" in html and "التجديدات القادمة" in html


def test_subscription_add_saves_price_and_cycle(app_module):
    client = _admin_client(app_module)
    captured = {}

    class Cur:
        def execute(self, sql, params=()):
            captured["sql"], captured["params"] = sql, params

        def fetchone(self):
            return (5,)

    class Con:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def cursor(self):
            return Cur()

        def commit(self):
            pass

    app_module.connect = lambda *a, **k: Con()
    app_module.fetchone = lambda sql, params=(): (
        {"id": 1, "name": "A", "email": "a", "role": "admin", "active": 1, "password_hash": "x"} if "FROM dbo.Users" in sql
        else {"customer_type": "ODOO"} if "CustomerType" in sql else None)
    app_module.audit = lambda *a, **k: None
    resp = client.post("/clients/3/subscriptions/add", data={
        "csrf_token": TOKEN, "product": "Odoo ERP", "price": "١٢٠٠", "billing_cycle": "quarterly"})
    assert resp.status_code == 302
    assert "Price" in captured["sql"]
    assert captured["params"][-2:] == (1200.0, "quarterly")
