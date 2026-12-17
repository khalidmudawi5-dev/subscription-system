"""الفاتورة الضريبية (ZATCA المرحلة الأولى): تفصيل الضريبة، ترميز QR، وصفحة الفاتورة."""
from decimal import Decimal

import invoice_service as isvc

TOKEN = "test-token-123"


def test_split_vat_inclusive_amount():
    subtotal, vat, total = isvc.split_vat("1150", 15, amount_includes_vat=True)
    assert (subtotal, vat, total) == (Decimal("1000.00"), Decimal("150.00"), Decimal("1150.00"))


def test_split_vat_exclusive_amount():
    subtotal, vat, total = isvc.split_vat(1000, "15", amount_includes_vat=False)
    assert (subtotal, vat, total) == (Decimal("1000.00"), Decimal("150.00"), Decimal("1150.00"))


def test_split_vat_rounding_keeps_total_exact():
    subtotal, vat, total = isvc.split_vat("99.99", 15)
    assert total == Decimal("99.99")
    assert subtotal + vat == total


def test_invoice_type_depends_on_buyer_vat_number():
    assert isvc.invoice_type_for("300000000000003") == isvc.INVOICE_TYPE_STANDARD
    assert isvc.invoice_type_for("") == isvc.INVOICE_TYPE_SIMPLIFIED
    assert isvc.invoice_type_for("123") == isvc.INVOICE_TYPE_SIMPLIFIED


def test_zatca_qr_tlv_round_trip():
    payload = isvc.zatca_qr_payload("شركة عالم النظم", "301061787100003", "2026-12-17T10:30:00", "1150", "150")
    fields = isvc.decode_tlv(payload)
    assert fields == {1: "شركة عالم النظم", 2: "301061787100003", 3: "2026-12-17T10:30:00", 4: "1150.00", 5: "150.00"}


def test_zatca_qr_matches_known_reference_bytes():
    # المثال المنشور في دليل الهيئة (Bobs Records) يبدأ بهذه البايتات
    payload = isvc.zatca_qr_payload("Bobs Records", "310122393500003", "2022-04-25T15:30:00Z", "1000.00", "150.00")
    raw = __import__("base64").b64decode(payload)
    assert raw[:14] == b"\x01\x0cBobs Records"
    assert raw[14:16] == b"\x02\x0f"


def test_qr_image_is_svg_data_uri():
    uri = isvc.qr_svg_data_uri("hello")
    assert uri.startswith("data:image/svg+xml;base64,")


def _login_admin(module, invoice_row):
    user = {"id": 1, "name": "Admin", "email": "a@example.com", "role": "admin", "active": 1,
            "password_hash": "x"}

    def fake_fetchone(sql, params=()):
        if "FROM dbo.Invoices i" in sql:
            return invoice_row if params and params[0] == 7 else None
        if "FROM dbo.Users" in sql:
            return dict(user)
        return None

    module.users_exist = lambda: True
    module.fetchone = fake_fetchone
    module.fetchall = lambda *a, **k: []
    module.has_permission = lambda u, k: True
    client = module.app.test_client()
    with client.session_transaction() as s:
        s["_csrf_token"] = TOKEN
        s["user_id"] = 1
        s["pwf"] = module._password_fingerprint("x")
    return client


def _legacy_invoice():
    return {
        "id": 7, "client_id": 3, "subscription_id": 5, "invoice_number": "INV-1", "amount": Decimal("1150.00"),
        "currency": "SAR", "payment_reference": "PAY-9", "source": "رصد التواجد", "issued_at": "2026-12-17T10:30:00",
        "subtotal_amount": None, "vat_rate": None, "vat_amount": None, "invoice_type": None, "description": None,
        "buyer_name": "عميل تجريبي", "buyer_name_en": None, "buyer_vat": "300000000000003", "buyer_cr": None,
        "buyer_email": "c@example.com", "buyer_mobile": None, "product": "رصد التواجد",
        "start_date": "2026-01-01", "end_date": "2026-12-31",
    }


def test_legacy_invoice_is_treated_as_vat_inclusive(app_module):
    from ds.routes import invoices
    app_module.fetchall = lambda *a, **k: []
    with app_module.app.test_request_context("/"):
        inv = invoices.invoice_view(_legacy_invoice())
    assert inv["subtotal"] == "1,000.00" and inv["vat"] == "150.00" and inv["total"] == "1,150.00"
    assert inv["type"] == isvc.INVOICE_TYPE_STANDARD
    assert isvc.decode_tlv(inv["qr_payload"])[4] == "1150.00"


def test_invoice_page_renders_with_qr(app_module):
    client = _login_admin(app_module, _legacy_invoice())
    resp = client.get("/invoices/7")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "فاتورة ضريبية" in html and "INV-1" in html and "data:image/svg+xml" in html


def test_invoice_page_404_for_unknown_invoice(app_module):
    client = _login_admin(app_module, _legacy_invoice())
    assert client.get("/invoices/999").status_code == 404


def test_invoice_page_requires_login(app_module):
    resp = app_module.app.test_client().get("/invoices/7")
    assert resp.status_code == 302
