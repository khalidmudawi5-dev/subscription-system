"""إرسال الفواتير الضريبية من DS إلى محاسبة Odoo (account.move) مع العميل (res.partner).

نفس بيانات الاتصال المستخدمة في مزامنة فرص Odoo (الرابط / قاعدة البيانات / المستخدم / مفتاح API)،
ونفس أسلوب odoo_leads_sync.py: XML-RPC من مكتبة بايثون القياسية، ولا يوقف السيرفر أبدًا.

- العميل: يُبحث عنه في Odoo بالرقم الضريبي ثم البريد، وإلا يُنشأ.
- الفاتورة: فاتورة عميل (out_invoice) كمسودة في Odoo بسطر واحد بالمبلغ قبل الضريبة،
  مع الضريبة المحددة في الإعدادات (odoo_sales_tax_id). مرجع الفاتورة = رقم فاتورة DS.
- رقم الفاتورة في Odoo يُحفظ في Invoices.OdooMoveId، فلا تُرسل نفس الفاتورة مرتين.
- الإرسال التلقائي (اختياري): كل 30 دقيقة تُرسل الفواتير الجديدة غير المرسلة.
"""
from __future__ import annotations

import time
import xmlrpc.client
from decimal import Decimal

from ds import secret_box
from db import execute, fetchall, fetchone

DEFAULTS = {
    "odoo_leads_url": "",
    "odoo_leads_db": "",
    "odoo_leads_username": "",
    "odoo_leads_api_key": "",
    "odoo_invoices_sync_enabled": "0",
    "odoo_sales_tax_id": "",
    "quote_vat_rate": "15",
}


def _settings():
    values = dict(DEFAULTS)
    try:
        for row in fetchall("SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings"):
            if row["k"] in values:
                values[row["k"]] = row["v"] if row["v"] is not None else ""
    except Exception:
        pass
    return secret_box.decrypt_settings(values)


class OdooError(RuntimeError):
    pass


class OdooClient:
    def __init__(self, cfg):
        self.url = (cfg.get("odoo_leads_url") or "").strip().rstrip("/")
        self.db = (cfg.get("odoo_leads_db") or "").strip()
        self.username = (cfg.get("odoo_leads_username") or "").strip()
        self.api_key = (cfg.get("odoo_leads_api_key") or "").strip()
        if not (self.url and self.db and self.username and self.api_key):
            raise OdooError("بيانات الاتصال بـ Odoo غير مكتملة (الإعدادات ← Odoo CRM).")
        common = self._proxy("common")
        self.uid = common.authenticate(self.db, self.username, self.api_key, {})
        if not self.uid:
            raise OdooError("فشل تسجيل الدخول إلى Odoo — تحقق من بيانات الاتصال.")
        self.models = self._proxy("object")

    def _proxy(self, endpoint):
        return xmlrpc.client.ServerProxy(f"{self.url}/xmlrpc/2/{endpoint}", allow_none=True)

    def call(self, model, method, args, kwargs=None):
        return self.models.execute_kw(self.db, self.uid, self.api_key, model, method, args, kwargs or {})


def _partner_id(odoo, inv):
    vat = (inv.get("buyer_vat") or "").strip()
    email = (inv.get("buyer_email") or "").strip().lower()
    for field, value in (("vat", vat), ("email", email)):
        if value:
            found = odoo.call("res.partner", "search", [[[field, "=", value]]], {"limit": 1})
            if found:
                return found[0]
    values = {"name": inv.get("buyer_name") or email or "عميل DS", "is_company": True, "customer_rank": 1}
    if vat:
        values["vat"] = vat
    if email:
        values["email"] = email
    if inv.get("buyer_mobile"):
        values["mobile"] = inv["buyer_mobile"]
    if inv.get("buyer_cr"):
        values["company_registry"] = inv["buyer_cr"]
    try:
        return odoo.call("res.partner", "create", [values])
    except xmlrpc.client.Fault:
        values.pop("company_registry", None)  # إصدارات Odoo القديمة بدون هذا الحقل
        return odoo.call("res.partner", "create", [values])


def _invoice_row(invoice_id):
    return fetchone("""
        SELECT i.Id AS id, i.InvoiceNumber AS number, i.Amount AS amount, i.SubtotalAmount AS subtotal,
               i.VatAmount AS vat_amount, i.Currency AS currency, i.Description AS description,
               CONVERT(varchar(10), COALESCE(i.IssuedAt, i.CreatedAt), 23) AS issued_date, i.OdooMoveId AS odoo_move_id,
               c.CompanyName AS buyer_name, c.VatNumber AS buyer_vat, c.Email AS buyer_email,
               c.Mobile AS buyer_mobile, c.CommercialRegistration AS buyer_cr, s.Product AS product
        FROM dbo.Invoices i JOIN dbo.Clients c ON c.Id=i.ClientId
        LEFT JOIN dbo.Subscriptions s ON s.Id=i.SubscriptionId
        WHERE i.Id=?
    """, (invoice_id,))


def _net_amount(inv, cfg):
    if inv.get("subtotal") is not None:
        return float(inv["subtotal"])
    rate = Decimal(str(cfg.get("quote_vat_rate") or "15")) / 100
    return float((Decimal(str(inv.get("amount") or 0)) / (1 + rate)).quantize(Decimal("0.01")))


def push_invoice(invoice_id, cfg=None, odoo=None):
    """يرسل فاتورة واحدة. يرجع رقمها في Odoo. لا يعيد إرسال فاتورة أُرسلت سابقًا."""
    cfg = cfg or _settings()
    inv = _invoice_row(invoice_id)
    if not inv:
        raise OdooError("الفاتورة غير موجودة.")
    if inv.get("odoo_move_id"):
        return int(inv["odoo_move_id"])
    odoo = odoo or OdooClient(cfg)
    partner = _partner_id(odoo, inv)
    # الوصف قد يحتوي على علامات عزل الاتجاه (U+2066..U+2069) — نزيلها قبل الإرسال
    description = (inv.get("description") or f"اشتراك {inv.get('product') or ''}").translate(
        {0x2066: None, 0x2067: None, 0x2068: None, 0x2069: None})
    line = {"name": description, "quantity": 1, "price_unit": _net_amount(inv, cfg)}
    tax_id = str(cfg.get("odoo_sales_tax_id") or "").strip()
    if tax_id.isdigit():
        line["tax_ids"] = [(6, 0, [int(tax_id)])]
    move_id = odoo.call("account.move", "create", [{
        "move_type": "out_invoice",
        "partner_id": partner,
        "ref": inv["number"],
        "invoice_date": inv.get("issued_date"),
        "invoice_line_ids": [(0, 0, line)],
    }])
    execute("UPDATE dbo.Invoices SET OdooMoveId=?, OdooSyncedAt=SYSDATETIME(), OdooSyncError=NULL WHERE Id=?",
            (int(move_id), invoice_id))
    return int(move_id)


def push_pending(cfg=None, limit=50):
    """يرسل الفواتير غير المرسلة (الأقدم أولًا). يرجع (عدد المرسل، عدد الفاشل)."""
    cfg = cfg or _settings()
    rows = fetchall(f"""
        SELECT TOP {int(limit)} Id AS id FROM dbo.Invoices
        WHERE OdooMoveId IS NULL AND (OdooSyncError IS NULL OR OdooSyncedAt < DATEADD(hour, -6, SYSDATETIME()))
        ORDER BY Id
    """)
    if not rows:
        return 0, 0
    odoo = OdooClient(cfg)
    sent = failed = 0
    for row in rows:
        try:
            push_invoice(row["id"], cfg, odoo)
            sent += 1
        except Exception as exc:
            failed += 1
            execute("UPDATE dbo.Invoices SET OdooSyncError=?, OdooSyncedAt=SYSDATETIME() WHERE Id=?",
                    (f"{type(exc).__name__}: {exc}"[:500], row["id"]))
    return sent, failed


def scheduler_loop():
    time.sleep(180)  # بعد تهيئة قاعدة البيانات
    while True:
        try:
            cfg = _settings()
            if str(cfg.get("odoo_invoices_sync_enabled") or "") == "1":
                push_pending(cfg)
        except Exception:
            pass
        time.sleep(1800)
