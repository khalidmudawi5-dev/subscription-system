"""خدمة الفواتير الضريبية (ZATCA — المرحلة الأولى: الإصدار) لنظام DS.

ملف مستقل بنفس أسلوب quote_service.py:
- فصل مبلغ الفاتورة إلى: المبلغ قبل الضريبة + ضريبة القيمة المضافة + الإجمالي.
- ترميز QR Code حسب متطلبات هيئة الزكاة والضريبة والجمارك (TLV ثم Base64) بالحقول الخمسة:
  1) اسم البائع  2) الرقم الضريبي للبائع  3) تاريخ ووقت الفاتورة  4) الإجمالي شامل الضريبة  5) مبلغ الضريبة.
- رسم الـ QR كصورة SVG مضمّنة (data URI) حتى يبقى ملف HTML/PDF مستقلًا بدون إنترنت.

المرحلة الثانية (الربط والتكامل مع منصة فاتورة: XML بصيغة UBL، توقيع رقمي، Clearance/Reporting)
تحتاج تسجيل الجهاز (Onboarding) وشهادة CSID من الهيئة، وليست ضمن هذا الملف.
"""
from __future__ import annotations

import base64
import io
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

try:  # مكتبة QR خفيفة بدون أي اعتماديات (pure Python)
    import segno
except ImportError:  # pragma: no cover - النظام يعمل بدونها لكن بدون صورة QR
    segno = None

TWO_PLACES = Decimal("0.01")

INVOICE_TYPE_STANDARD = "standard"      # فاتورة ضريبية (B2B: المشتري لديه رقم ضريبي)
INVOICE_TYPE_SIMPLIFIED = "simplified"  # فاتورة ضريبية مبسطة (B2C)
INVOICE_TYPE_LABELS = {
    INVOICE_TYPE_STANDARD: ("فاتورة ضريبية", "Tax Invoice"),
    INVOICE_TYPE_SIMPLIFIED: ("فاتورة ضريبية مبسطة", "Simplified Tax Invoice"),
}


def _dec(value, default="0"):
    try:
        text = str(value if value not in (None, "") else default).replace(",", "").strip()
        text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
        return Decimal(text)
    except Exception:
        return Decimal(default)


def split_vat(amount, vat_rate, amount_includes_vat=True):
    """يرجع (المبلغ قبل الضريبة، الضريبة، الإجمالي) مقرّبة لهللتين.

    amount_includes_vat=True: المبلغ المدفوع شامل الضريبة (الحالة المعتادة في الدفع الإلكتروني).
    """
    amount = _dec(amount)
    rate = _dec(vat_rate, "15") / Decimal(100)
    if amount_includes_vat:
        total = amount.quantize(TWO_PLACES, ROUND_HALF_UP)
        subtotal = (total / (1 + rate)).quantize(TWO_PLACES, ROUND_HALF_UP)
    else:
        subtotal = amount.quantize(TWO_PLACES, ROUND_HALF_UP)
        total = (subtotal * (1 + rate)).quantize(TWO_PLACES, ROUND_HALF_UP)
    vat = (total - subtotal).quantize(TWO_PLACES, ROUND_HALF_UP)
    return subtotal, vat, total


def invoice_type_for(buyer_vat_number):
    """المشتري المسجّل ضريبيًا (رقم من 15 خانة) يأخذ فاتورة ضريبية، غيره فاتورة مبسطة."""
    digits = "".join(c for c in str(buyer_vat_number or "") if c.isdigit())
    return INVOICE_TYPE_STANDARD if len(digits) == 15 else INVOICE_TYPE_SIMPLIFIED


def _tlv(tag: int, value: str) -> bytes:
    data = str(value or "").encode("utf-8")
    if len(data) > 255:
        data = data[:255]
        # لا نقطع حرفًا عربيًا من منتصفه
        while data:
            try:
                data.decode("utf-8")
                break
            except UnicodeDecodeError:
                data = data[:-1]
    return bytes([tag, len(data)]) + data


def zatca_timestamp(value) -> str:
    """صيغة ISO 8601 المعتمدة في QR الهيئة: 2026-12-17T10:30:00Z أو بدون Z للتوقيت المحلي."""
    if isinstance(value, datetime):
        return value.replace(microsecond=0).isoformat()
    text = str(value or "").strip().replace(" ", "T")
    return text[:19] if len(text) >= 19 else (text + ":00" if len(text) == 16 else text)


def zatca_qr_payload(seller_name, seller_vat, timestamp, total, vat_amount) -> str:
    """نص QR (Base64 لسلسلة TLV) حسب متطلبات المرحلة الأولى للفوترة الإلكترونية."""
    raw = b"".join([
        _tlv(1, seller_name),
        _tlv(2, seller_vat),
        _tlv(3, zatca_timestamp(timestamp)),
        _tlv(4, f"{_dec(total):.2f}"),
        _tlv(5, f"{_dec(vat_amount):.2f}"),
    ])
    return base64.b64encode(raw).decode("ascii")


def decode_tlv(payload: str) -> dict:
    """عكس zatca_qr_payload — للاختبارات ولصفحة التحقق."""
    raw = base64.b64decode(payload)
    out, i = {}, 0
    while i + 2 <= len(raw):
        tag, length = raw[i], raw[i + 1]
        out[tag] = raw[i + 2:i + 2 + length].decode("utf-8")
        i += 2 + length
    return out


def qr_svg_data_uri(text: str, scale: int = 4) -> str:
    """صورة QR كـ data URI بصيغة SVG، أو نص فارغ إذا مكتبة segno غير مثبتة."""
    if not segno or not text:
        return ""
    buf = io.BytesIO()
    segno.make(text, error="m", micro=False).save(buf, kind="svg", scale=scale, border=2, xmldecl=False)
    return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
