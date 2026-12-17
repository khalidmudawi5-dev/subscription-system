"""إرسال الفواتير لمحاسبة Odoo (بدون اتصال فعلي — عميل Odoo وهمي)."""
from decimal import Decimal

import pytest


@pytest.fixture
def sync(app_module):
    import odoo_invoice_sync
    return odoo_invoice_sync


class FakeOdoo:
    def __init__(self, partners=None):
        self.partners = partners or {}
        self.calls = []

    def call(self, model, method, args, kwargs=None):
        self.calls.append((model, method, args))
        if model == "res.partner" and method == "search":
            field, _op, value = args[0][0]
            return [self.partners[(field, value)]] if (field, value) in self.partners else []
        if model == "res.partner" and method == "create":
            return 501
        if model == "account.move" and method == "create":
            return 9001
        raise AssertionError((model, method))


def _inv(**kw):
    row = {"id": 7, "number": "INV-1", "amount": Decimal("1150"), "subtotal": Decimal("1000"),
           "vat_amount": Decimal("150"), "currency": "SAR", "description": "اشتراك رصد التواجد من \u20662026-01-01\u2069",
           "issued_date": "2026-01-01", "odoo_move_id": None, "buyer_name": "شركة", "buyer_vat": "300000000000003",
           "buyer_email": "c@x.com", "buyer_mobile": "0500", "buyer_cr": None, "product": "رصد التواجد"}
    row.update(kw)
    return row


def test_push_creates_partner_and_draft_invoice(sync, monkeypatch):
    updates = []
    monkeypatch.setattr(sync, "fetchone", lambda sql, p=(): _inv())
    monkeypatch.setattr(sync, "execute", lambda sql, p=(): updates.append(p))
    odoo = FakeOdoo()
    move = sync.push_invoice(7, cfg={"odoo_sales_tax_id": "3", "quote_vat_rate": "15"}, odoo=odoo)
    assert move == 9001 and updates == [(9001, 7)]
    _m, _meth, args = next(c for c in odoo.calls if c[0] == "account.move")
    vals = args[0]
    assert vals["move_type"] == "out_invoice" and vals["partner_id"] == 501 and vals["ref"] == "INV-1"
    line = vals["invoice_line_ids"][0][2]
    assert line["price_unit"] == 1000.0 and line["tax_ids"] == [(6, 0, [3])]
    assert "\u2066" not in line["name"]


def test_existing_partner_found_by_vat(sync, monkeypatch):
    monkeypatch.setattr(sync, "fetchone", lambda sql, p=(): _inv())
    monkeypatch.setattr(sync, "execute", lambda sql, p=(): None)
    odoo = FakeOdoo(partners={("vat", "300000000000003"): 42})
    sync.push_invoice(7, cfg={}, odoo=odoo)
    assert not any(c[:2] == ("res.partner", "create") for c in odoo.calls)
    assert next(c for c in odoo.calls if c[0] == "account.move")[2][0]["partner_id"] == 42


def test_already_synced_is_not_sent_again(sync, monkeypatch):
    monkeypatch.setattr(sync, "fetchone", lambda sql, p=(): _inv(odoo_move_id=55))
    odoo = FakeOdoo()
    assert sync.push_invoice(7, cfg={}, odoo=odoo) == 55 and odoo.calls == []


def test_legacy_invoice_net_amount_from_vat_inclusive_total(sync):
    assert sync._net_amount(_inv(subtotal=None), {"quote_vat_rate": "15"}) == 1000.0


def test_push_pending_records_errors(sync, monkeypatch):
    errors = []
    monkeypatch.setattr(sync, "fetchall", lambda sql, p=(): [{"id": 1}, {"id": 2}])
    monkeypatch.setattr(sync, "OdooClient", lambda cfg: FakeOdoo())

    def fake_push(inv_id, cfg, odoo):
        if inv_id == 2:
            raise sync.OdooError("x")
        return 10

    monkeypatch.setattr(sync, "push_invoice", fake_push)
    monkeypatch.setattr(sync, "execute", lambda sql, p=(): errors.append(p))
    assert sync.push_pending(cfg={}) == (1, 1)
    assert errors[0][1] == 2 and "OdooError" in errors[0][0]


def test_missing_connection_settings(sync):
    with pytest.raises(sync.OdooError):
        sync.OdooClient({})
