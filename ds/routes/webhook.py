"""Webhook اشتراكات رصد التواجد."""
import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime

from flask import jsonify, request

import invoice_service as isvc
from db import connect
from ds import revenue as rev
from ds.security import audit
from ds.settings_store import get_setting
from ds.web import app


def _digits_only(value):
    return "".join(c for c in str(value or "") if c.isdigit())


def _new_invoice_number():
    return "INV-" + datetime.now().strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3).upper()


def _find_or_create_rasd_client(cur, company_name, email, mobile, commercial_registration=None, vat_number=None):
    """Find an existing RASD client by email or mobile, or create a new one — inside the
    caller's transaction (cur). Returns (client_id, created_bool)."""
    email = (email or "").strip().lower()
    mobile = (mobile or "").strip()
    mobile_digits = _digits_only(mobile)
    if email:
        cur.execute("SELECT TOP 1 Id FROM dbo.Clients WHERE CustomerType=N'RASD' AND LOWER(Email)=? ORDER BY Id", (email,))
        row = cur.fetchone()
        if row:
            return int(row[0]), False
    if len(mobile_digits) >= 7:
        # تضييق البحث في SQL بآخر 7 أرقام بدل جلب كل العملاء، ثم مطابقة الأرقام كاملة
        # في بايثون (لأن الجوال مخزّن بصيغ مختلفة: مسافات، +966، 05...).
        cur.execute(
            "SELECT Id, Mobile FROM dbo.Clients WHERE CustomerType=N'RASD' AND Mobile LIKE ? ORDER BY Id",
            (f"%{mobile_digits[-7:]}%",),
        )
        for row_id, row_mobile in cur.fetchall():
            if _digits_only(row_mobile) == mobile_digits:
                return int(row_id), False
    cur.execute("""
        INSERT INTO dbo.Clients(CompanyName,CommercialRegistration,VatNumber,Email,Mobile,CustomerType)
        OUTPUT INSERTED.Id
        VALUES(?,?,?,?,?,N'RASD')
    """, (
        company_name or email or mobile or "عميل رصد التواجد",
        (commercial_registration or "").strip() or None,
        (vat_number or "").strip() or None,
        email or None,
        mobile or None,
    ))
    return int(cur.fetchone()[0]), True


def _parse_iso_date(value):
    try:
        return datetime.strptime(str(value or "").strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


SIGNATURE_MAX_AGE_SECONDS = 300


def webhook_signature(key, timestamp, body: bytes) -> str:
    """التوقيع المتوقع: HMAC-SHA256 بمفتاح API على النص "timestamp.body" (hex)."""
    return hmac.new(key.encode("utf-8"), str(timestamp).encode("ascii") + b"." + body, hashlib.sha256).hexdigest()


def _signature_error(key):
    """يتحقق من توقيع HMAC (X-DS-Timestamp + X-DS-Signature).

    - إذا الإعداد webhook_require_signature=1 فالتوقيع إلزامي.
    - إذا أُرسل التوقيع بدون إلزام، يُتحقق منه أيضًا (لا يُقبل توقيع خاطئ أبدًا).
    التوقيع يحمي من تعديل البيانات أثناء النقل، والطابع الزمني (5 دقائق) يمنع إعادة إرسال طلب قديم مسجّل."""
    signature = (request.headers.get("X-DS-Signature") or "").strip().lower()
    if signature.startswith("sha256="):
        signature = signature[7:]
    timestamp = (request.headers.get("X-DS-Timestamp") or "").strip()
    required = get_setting("webhook_require_signature") == "1"
    if not signature and not required:
        return None
    if not signature or not timestamp:
        return "التوقيع مطلوب: أرسل X-DS-Timestamp و X-DS-Signature."
    try:
        age = abs(time.time() - int(timestamp))
    except ValueError:
        return "X-DS-Timestamp يجب أن يكون Unix timestamp بالثواني."
    if age > SIGNATURE_MAX_AGE_SECONDS:
        return "انتهت صلاحية الطلب (الطابع الزمني أقدم من 5 دقائق)."
    expected = webhook_signature(key, timestamp, request.get_data(cache=True))
    if not hmac.compare_digest(signature, expected):
        return "توقيع الطلب غير صحيح."
    return None


@app.post("/api/v1/rasd-tawajud/subscriptions")
def webhook_rasd_tawajud_subscription():
    """يستقبل اشتراكات (وتجديدات) عملاء موقع رصد التواجد وينشئها/يحدّثها تلقائيًا مع فاتورة.

    Auth: header X-API-Key يطابق الإعداد webhook_api_key، والتكامل مفعّل (webhook_api_enabled=1).
    Body (JSON): company_name, email, mobile, commercial_registration?, vat_number?,
                 start_date, end_date (YYYY-MM-DD), employee_count?, amount, currency?, payment_reference?, product?
    السلوك: يبحث عن العميل ببريده/جواله وينشئه تلقائيًا إن لم يوجد. إن كان لديه اشتراك سابق لنفس
    المنتج (تجديد) يحدّث تواريخه؛ غير ذلك ينشئ اشتراكًا جديدًا. ثم يسجّل فاتورة دفع.
    - كل الخطوات في transaction واحدة: إما تُحفظ كلها أو لا يُحفظ شيء.
    - إعادة إرسال نفس payment_reference (Retry من الموقع) لا تنشئ فاتورة مكررة، بل ترجع
      نفس النتيجة السابقة مع "duplicate": true.
    """
    if get_setting("webhook_api_enabled") != "1":
        return jsonify({"ok": False, "error": "التكامل غير مفعّل حاليًا من إعدادات النظام."}), 403

    configured_key = get_setting("webhook_api_key") or ""
    provided_key = request.headers.get("X-API-Key", "")
    if not configured_key or not secrets.compare_digest(provided_key, configured_key):
        return jsonify({"ok": False, "error": "مفتاح API غير صحيح."}), 401

    signature_error = _signature_error(configured_key)
    if signature_error:
        return jsonify({"ok": False, "error": signature_error}), 401

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"ok": False, "error": "يجب إرسال JSON صالح."}), 400

    def text(key, limit):
        return str(payload.get(key) or "").strip()[:limit]

    company_name = text("company_name", 300)
    email = text("email", 320)
    mobile = text("mobile", 80)
    commercial_registration = text("commercial_registration", 80)
    vat_number = text("vat_number", 80)
    product = text("product", 120) or "رصد التواجد"
    currency = (text("currency", 10) or "SAR").upper()
    payment_reference = text("payment_reference", 200) or None

    if not email and not mobile:
        return jsonify({"ok": False, "error": "يجب إرسال email أو mobile لتحديد العميل."}), 400
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return jsonify({"ok": False, "error": "صيغة email غير صحيحة."}), 400
    start_date = _parse_iso_date(payload.get("start_date"))
    end_date = _parse_iso_date(payload.get("end_date"))
    if not start_date or not end_date:
        return jsonify({"ok": False, "error": "يجب إرسال start_date و end_date بصيغة YYYY-MM-DD."}), 400
    if end_date < start_date:
        return jsonify({"ok": False, "error": "end_date قبل start_date."}), 400

    employee_count = payload.get("employee_count")
    if employee_count is not None:
        try:
            employee_count = int(employee_count)
        except (TypeError, ValueError):
            return jsonify({"ok": False, "error": "employee_count يجب أن يكون رقمًا صحيحًا."}), 400
        if employee_count < 0 or employee_count > 1_000_000:
            return jsonify({"ok": False, "error": "employee_count خارج النطاق المسموح."}), 400
    try:
        amount = round(float(payload.get("amount") or 0), 2)
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "amount يجب أن يكون رقمًا."}), 400
    if amount < 0 or amount >= 10_000_000_000:
        return jsonify({"ok": False, "error": "amount خارج النطاق المسموح."}), 400

    with connect() as con:
        cur = con.cursor()
        if payment_reference:
            # UPDLOCK+HOLDLOCK: لو وصل نفس الطلب مرتين بنفس اللحظة، الثاني ينتظر الأول
            # ثم يجد فاتورته بدل ما ينشئ فاتورة ثانية.
            cur.execute("""
                SELECT TOP 1 Id, ClientId, SubscriptionId, InvoiceNumber
                FROM dbo.Invoices WITH (UPDLOCK, HOLDLOCK)
                WHERE PaymentReference=? AND Source=N'رصد التواجد'
                ORDER BY Id
            """, (payment_reference,))
            dup = cur.fetchone()
            if dup:
                con.commit()
                return jsonify({
                    "ok": True, "duplicate": True,
                    "client_id": int(dup[1]), "client_created": False,
                    "subscription_id": int(dup[2]) if dup[2] is not None else None,
                    "renewed": False, "invoice_id": int(dup[0]), "invoice_number": dup[3],
                }), 200

        client_id, client_created = _find_or_create_rasd_client(
            cur, company_name, email, mobile, commercial_registration, vat_number
        )
        if employee_count is not None:
            cur.execute("UPDATE dbo.Clients SET EmployeeCount=? WHERE Id=?", (employee_count, client_id))

        # تفصيل الضريبة يُحفظ مع الفاتورة نفسها (ZATCA): لا يتغير لاحقًا لو تغيّرت الإعدادات.
        vat_rate = isvc._dec(get_setting("quote_vat_rate"), "15")
        subtotal, vat_amount, total = isvc.split_vat(
            amount, vat_rate, amount_includes_vat=get_setting("invoice_amounts_include_vat") != "0"
        )
        # سعر الاشتراك (قبل الضريبة) ودورة الفوترة — لحساب الإيراد الشهري المتكرر (MRR)
        billing_cycle = rev.cycle_from_period(start_date, end_date)
        sub_price = float(subtotal) if amount > 0 else None

        cur.execute(
            "SELECT TOP 1 Id FROM dbo.Subscriptions WHERE ClientId=? AND Product=? ORDER BY Id DESC",
            (client_id, product),
        )
        existing_sub = cur.fetchone()
        renewed = bool(existing_sub)
        if existing_sub:
            subscription_id = int(existing_sub[0])
            cur.execute(
                "UPDATE dbo.Subscriptions SET SourceStatus=N'فعال', StartDate=?, EndDate=?,"
                " Price=COALESCE(?, Price), BillingCycle=? WHERE Id=?",
                (start_date, end_date, sub_price, billing_cycle, subscription_id),
            )
        else:
            cur.execute("""
                INSERT INTO dbo.Subscriptions(ClientId,Product,SubscriptionType,SourceStatus,StartDate,EndDate,Price,BillingCycle)
                OUTPUT INSERTED.Id
                VALUES(?,?,N'مدفوع',N'فعال',?,?,?,?)
            """, (client_id, product, start_date, end_date, sub_price, billing_cycle))
            subscription_id = int(cur.fetchone()[0])

        invoice_number = _new_invoice_number()
        cur.execute("SELECT VatNumber FROM dbo.Clients WHERE Id=?", (client_id,))
        client_vat_row = cur.fetchone()
        invoice_type = isvc.invoice_type_for(vat_number or (client_vat_row[0] if client_vat_row else ""))
        description = f"اشتراك {product} من \u2066{start_date.isoformat()}\u2069 إلى \u2066{end_date.isoformat()}\u2069"
        cur.execute("""
            INSERT INTO dbo.Invoices(ClientId,SubscriptionId,InvoiceNumber,Amount,Currency,PaymentReference,Source,IssuedAt,
                                     SubtotalAmount,VatRate,VatAmount,InvoiceType,Description)
            OUTPUT INSERTED.Id
            VALUES(?,?,?,?,?,?,N'رصد التواجد',SYSDATETIME(),?,?,?,?,?)
        """, (client_id, subscription_id, invoice_number, float(total), currency, payment_reference,
              float(subtotal), float(vat_rate), float(vat_amount), invoice_type, description))
        invoice_id = int(cur.fetchone()[0])
        con.commit()

    try:
        audit(
            "تجديد اشتراك عبر واجهة رصد التواجد" if renewed else "إنشاء اشتراك عبر واجهة رصد التواجد",
            "subscription", subscription_id,
            f"عميل #{client_id} — {product} — فاتورة {invoice_number} بقيمة {amount} {currency}",
        )
    except Exception:
        pass  # السجل لا يجب أن يُفشل عملية دفع تمت بنجاح

    return jsonify({
        "ok": True,
        "duplicate": False,
        "client_id": client_id,
        "client_created": client_created,
        "subscription_id": subscription_id,
        "renewed": renewed,
        "invoice_id": invoice_id,
        "invoice_number": invoice_number,
    }), 200
