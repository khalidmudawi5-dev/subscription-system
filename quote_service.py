"""خدمة عروض الأسعار (Quotations) لنظام DS.

ملف مستقل (بنفس أسلوب odoo_leads_sync.py) يحتوي على:
- حساب مبالغ العرض (سعر الموظف × عدد الموظفين × المدة + ضريبة القيمة المضافة).
- تحميل أصول ملف PDF (الخط العربي والشعار) كـ base64 حتى يكون ملف HTML مستقلًا تمامًا.
- تحويل HTML إلى PDF عبر Chrome/Edge بوضع headless (نفس الآلية المستخدمة في تقارير النظام).
- إرسال ملف PDF كمرفق عبر البريد (SMTP) أو كمستند عبر WhatsApp Business Cloud API،
  باستخدام نفس إعدادات القنوات المحفوظة في صفحة "التذكير التلقائي والقنوات".
"""
from __future__ import annotations
import base64
import json
import os
import smtplib
import ssl
import subprocess
import tempfile
import threading
import uuid
from decimal import Decimal, ROUND_HALF_UP
from email.message import EmailMessage
from pathlib import Path
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError
from notification_service import _settings as channel_settings, _int, normalize_phone, polish_message
BASE_DIR = Path(__file__).resolve().parent
QUOTE_STATIC_DIR = BASE_DIR / "static" / "quote"
QUOTE_STATUSES = ["مسودة", "مرسل", "مقبول", "تم الاشتراك", "مرفوض", "منتهي"]
# معنى كل حالة (يظهر في القوائم والنموذج) + لون الشارة
QUOTE_STATUS_INFO = {
    "مسودة": {"label": "مسودة", "desc": "العرض محفوظ ولم يُرسل للعميل بعد.", "badge": "muted"},
    "مرسل": {"label": "مُرسل — بانتظار الرد", "desc": "أُرسل للعميل (بريد أو واتساب) وننتظر رده.", "badge": "pending"},
    "مقبول": {"label": "مقبول — بانتظار الاشتراك", "desc": "العميل وافق على العرض، ولم يُفعَّل اشتراكه بعد (بانتظار السداد/التفعيل).", "badge": "warning"},
    "تم الاشتراك": {"label": "تم الاشتراك", "desc": "تم تحويل العرض لاشتراك فعلي في النظام (يُضبط تلقائيًا عند التحويل).", "badge": "active"},
    "مرفوض": {"label": "مرفوض", "desc": "العميل اعتذر أو رفض العرض.", "badge": "expired"},
    "منتهي": {"label": "منتهي الصلاحية", "desc": "انتهت مدة صلاحية العرض دون رد (يُضبط تلقائيًا).", "badge": "expired"},
}
BILLING_CYCLES = {"annual": "سنوي", "monthly": "شهري"}
TWO_PLACES = Decimal("0.01")


def to_decimal(value, default="0"):
    try:
        text = str(value if value not in (None, "") else default).replace(",", "").replace("٬", "").strip()
        # دعم الأرقام العربية (٠١٢٣...) لو أُدخلت من لوحة مفاتيح عربية
        text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
        return Decimal(text)
    except Exception:
        return Decimal(default)


def to_int(value, default=0, minimum=0, maximum=1_000_000):
    try:
        text = str(value).strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
        n = int(Decimal(text))
    except Exception:
        n = default
    return max(minimum, min(maximum, n))


def calculate_totals(employee_count, price_per_employee, billing_cycle, period_count,
                     vat_rate, prices_include_vat, manual_total=None):
    """يحسب مبالغ العرض. يرجع قاموسًا بقيم Decimal مقرّبة لخانتين.

    - السنوي: السعر للموظف لكل سنة × عدد السنوات.
    - الشهري: السعر للموظف لكل شهر × عدد الأشهر.
    - manual_total: إجمالي شامل الضريبة أُدخل يدويًا (يُعاد منه حساب الضريبة وما قبلها).
    """
    employees = Decimal(max(0, int(employee_count or 0)))
    periods = Decimal(max(1, int(period_count or 1)))
    price = to_decimal(price_per_employee)
    rate = to_decimal(vat_rate, "15") / Decimal(100)
    gross = employees * periods * price

    if manual_total is not None:
        total = to_decimal(manual_total)
        subtotal = total / (1 + rate) if rate else total
    elif prices_include_vat:
        total = gross
        subtotal = total / (1 + rate) if rate else total
    else:
        subtotal = gross
        total = subtotal * (1 + rate)

    total = total.quantize(TWO_PLACES, ROUND_HALF_UP)
    subtotal = subtotal.quantize(TWO_PLACES, ROUND_HALF_UP)
    vat = (total - subtotal).quantize(TWO_PLACES, ROUND_HALF_UP)
    return {
        "gross": gross.quantize(TWO_PLACES, ROUND_HALF_UP),
        "subtotal": subtotal,
        "vat": vat,
        "total": total,
    }


def fmt_money(value):
    """1400 -> '1,400' و 1400.5 -> '1,400.50' (بدون كسور لو كانت صفرًا)."""
    d = to_decimal(value).quantize(TWO_PLACES, ROUND_HALF_UP)
    if d == d.to_integral_value():
        return f"{int(d):,}"
    return f"{d:,.2f}"


AR_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def arabic_date(value):
    """date(2026, 10, 27) -> '27 أكتوبر 2026'"""
    if not value:
        return "—"
    try:
        return f"{value.day} {AR_MONTHS[value.month - 1]} {value.year}"
    except Exception:
        return str(value)


def duration_text(billing_cycle, period_count):
    period_count = max(1, int(period_count or 1))
    if billing_cycle == "monthly":
        base = "شهر واحد" if period_count == 1 else ("شهران" if period_count == 2 else f"{period_count} أشهر" if period_count <= 10 else f"{period_count} شهرًا")
    else:
        base = "سنة واحدة" if period_count == 1 else ("سنتان" if period_count == 2 else f"{period_count} سنوات" if period_count <= 10 else f"{period_count} سنة")
    return base


def months_text(n):
    n = int(n or 0)
    if n == 1:
        return "شهر واحد"
    if n == 2:
        return "شهران"
    if 3 <= n <= 10:
        return f"{n} أشهر"
    return f"{n} شهرًا"


# ---------------------------------------------------------------------------
# أصول ملف PDF (خط + شعار) — تُحمّل مرة واحدة وتُخزّن في الذاكرة
# ---------------------------------------------------------------------------
_ASSET_CACHE = {}


def _b64(path: Path):
    return base64.b64encode(path.read_bytes()).decode("ascii")


def pdf_assets():
    if _ASSET_CACHE:
        return _ASSET_CACHE
    font_faces = []
    for weight in (400, 500, 700):
        for subset, rng in (("arabic", "U+0600-06FF, U+0750-077F, U+0870-08FF, U+FB50-FDFF, U+FE70-FEFF, U+200C-200E"),
                            ("latin", "U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+2000-206F, U+20AC, U+2122, U+2212")):
            f = QUOTE_STATIC_DIR / f"ibm-plex-sans-arabic-{subset}-{weight}-normal.woff2"
            if f.exists():
                font_faces.append(
                    "@font-face{font-family:'DSQuote';font-style:normal;font-weight:%d;"
                    "src:url(data:font/woff2;base64,%s) format('woff2');unicode-range:%s}" % (weight, _b64(f), rng)
                )
    logo = QUOTE_STATIC_DIR / "company_logo.png"
    mark = QUOTE_STATIC_DIR / "company_mark.png"
    _ASSET_CACHE.update({
        "font_css": "\n".join(font_faces),
        "logo_uri": f"data:image/png;base64,{_b64(logo)}" if logo.exists() else "",
        "mark_uri": f"data:image/png;base64,{_b64(mark)}" if mark.exists() else "",
    })
    return _ASSET_CACHE


# ---------------------------------------------------------------------------
# HTML -> PDF عبر Chrome / Edge (نفس آلية تقارير النظام)
# ---------------------------------------------------------------------------
# حد أقصى لعدد نسخ Chrome/Edge التي تعمل في نفس الوقت لتوليد PDF. كل نسخة تحجز
# thread من سيرفر Waitress (8 فقط) وقد تستمر دقيقتين؛ بدون هذا الحد بضعة طلبات
# متزامنة (مثل فتح رابط عرض السعر العام عدة مرات) كانت كفيلة بإيقاف النظام كله.
PDF_MAX_CONCURRENT = max(1, int(os.getenv("APP_PDF_CONCURRENCY", "2") or 2))
PDF_WAIT_SECONDS = 45
_pdf_slots = threading.BoundedSemaphore(PDF_MAX_CONCURRENT)


class PdfBusyError(RuntimeError):
    """كل خانات توليد PDF مشغولة حاليًا — حاول بعد قليل."""


def html_to_pdf(html_doc: str, browser: str, timeout=120) -> bytes:
    """يحوّل HTML إلى PDF عبر Chrome/Edge headless — الدالة الموحدة لكل ملفات PDF في النظام."""
    if not browser:
        raise RuntimeError("تعذر العثور على Google Chrome أو Microsoft Edge لإنشاء ملف PDF.")
    if not _pdf_slots.acquire(timeout=PDF_WAIT_SECONDS):
        raise PdfBusyError("النظام يجهّز ملفات PDF أخرى حاليًا. حاول مرة أخرى بعد قليل.")
    try:
        return _html_to_pdf_unlocked(html_doc, browser, timeout)
    finally:
        _pdf_slots.release()


def _html_to_pdf_unlocked(html_doc: str, browser: str, timeout) -> bytes:
    base_kwargs = {"capture_output": True, "text": True, "timeout": timeout, "stdin": subprocess.DEVNULL}
    # محاولات متتالية: عند تشغيل النظام من المهمة المجدولة (بصلاحيات مرتفعة / بدون سطح مكتب)
    # قد يرفض Chrome/Edge العمل داخل الـ sandbox أو بنافذة مخفية — فنجرّب بدائل آمنة تلقائيًا.
    attempts = [
        {"extra": [], "no_window": True},
        {"extra": ["--no-sandbox"], "no_window": True},
        {"extra": ["--no-sandbox"], "no_window": False},
    ]
    errors = []
    with tempfile.TemporaryDirectory(prefix="ds_quote_") as tmp:
        root = Path(tmp)
        html_path = root / "quote.html"
        html_path.write_text(html_doc, encoding="utf-8")
        for i, att in enumerate(attempts, 1):
            pdf_path = root / f"quote_{i}.pdf"
            profile = root / f"profile_{i}"
            kwargs = dict(base_kwargs)
            if os.name == "nt" and att["no_window"]:
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
            cmd = [
                browser, "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions",
                "--no-pdf-header-footer", *att["extra"],
                f"--user-data-dir={profile}", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri(),
            ]
            try:
                result = subprocess.run(cmd, **kwargs)
            except subprocess.TimeoutExpired:
                raise
            except Exception as exc:
                errors.append(f"#{i}: {type(exc).__name__}: {exc}")
                continue
            if pdf_path.exists() and pdf_path.stat().st_size > 0:
                return pdf_path.read_bytes()
            detail = (result.stderr or result.stdout or "").strip()[-300:]
            errors.append(f"#{i}: exit={result.returncode} {detail}")
        print("PDF browser attempts failed:", " | ".join(errors))
        raise RuntimeError("فشل إنشاء PDF من المتصفح. " + " | ".join(errors)[-600:])


# ---------------------------------------------------------------------------
# الإرسال
# ---------------------------------------------------------------------------
def send_email_with_pdf(recipient, subject, body, pdf_bytes, filename):
    cfg = channel_settings()
    host = (cfg.get("smtp_host") or "").strip()
    sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip()
    if not host or not sender:
        return False, "إعداد البريد (SMTP) غير مكتمل. أكمله من: إعدادات النظام ← التذكير التلقائي والقنوات."
    if not recipient:
        return False, "أدخل بريد المستلم."

    port = _int(cfg.get("smtp_port"), 587, 1, 65535)
    username = (cfg.get("smtp_username") or "").strip()
    password = cfg.get("smtp_password") or ""
    security = (cfg.get("smtp_security") or "tls").strip().lower()

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f'{cfg.get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"} <{sender}>'
    msg["To"] = recipient
    msg.set_content(body)
    polish_message(msg, cfg, body)
    msg.add_attachment(pdf_bytes, maintype="application", subtype="pdf", filename=filename)

    context = ssl.create_default_context()
    try:
        if security == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=30, context=context) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                smtp.ehlo()
                if security == "tls":
                    smtp.starttls(context=context)
                    smtp.ehlo()
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        return True, "تم إرسال البريد بنجاح."
    except Exception as exc:
        return False, f"تعذر الإرسال عبر SMTP: {type(exc).__name__}: {exc}"



def split_emails(*values):
    """يجمع عناوين بريد من نصوص مفصولة بفاصلة/فاصلة منقوطة/سطر — بدون تكرار."""
    import re as _re
    out, seen = [], set()
    for v in values:
        for part in _re.split(r"[,;\s،]+", str(v or "")):
            part = part.strip()
            if "@" in part and part.lower() not in seen:
                seen.add(part.lower())
                out.append(part)
    return out



def email_images():
    """صور رسالة البريد: (cid, bytes) — الشعار، شعار رصد، وصورة التوقيع إن وُجدت."""
    files = {
        "co_logo": QUOTE_STATIC_DIR / "company_logo.png",
        "rasd_logo": BASE_DIR / "static" / "img" / "systems" / "rasd-tawajud.png",
        "signature": QUOTE_STATIC_DIR / "email_signature.png",
    }
    return {k: p.read_bytes() for k, p in files.items() if p.exists()}



def build_quote_mime(headers, text, html, images, pdf_bytes, filename):
    """بنية رسائل Outlook نفسها: mixed > related > (alternative[نص، HTML] + صور cid مضمّنة) + PDF.
    الصور داخل related تظهر داخل نص الرسالة ولا تظهر كمرفقات."""
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.mime.image import MIMEImage
    from email.mime.application import MIMEApplication
    from email.policy import SMTP
    root = MIMEMultipart("mixed", policy=SMTP)
    for k, v in headers.items():
        if v:
            root[k] = v
    related = MIMEMultipart("related", type="multipart/alternative")
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(text or " ", "plain", "utf-8"))
    alt.attach(MIMEText(html, "html", "utf-8"))
    related.attach(alt)
    for cid, data in images.items():
        img = MIMEImage(data, "png")
        img.add_header("Content-ID", f"<{cid}>")
        img.add_header("Content-Disposition", "inline")
        related.attach(img)
    root.attach(related)
    pdf = MIMEApplication(pdf_bytes, "pdf")
    pdf.add_header("Content-Disposition", "attachment", filename=("utf-8", "", filename))
    root.attach(pdf)
    return root



def send_quote_email(recipient, cc, subject, text, html, images, pdf_bytes, filename):
    """إرسال عرض السعر عبر SMTP برسالة HTML (القالب + التوقيع) ونسخة CC ثابتة."""
    from notification_service import sender_header
    from email.utils import formatdate, make_msgid
    cfg = channel_settings()
    host = (cfg.get("smtp_host") or "").strip()
    sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip()
    if not host or not sender:
        return False, "إعداد البريد (SMTP) غير مكتمل. أكمله من: إعدادات النظام ← التذكير التلقائي والقنوات."
    if not recipient:
        return False, "أدخل بريد المستلم."
    port = _int(cfg.get("smtp_port"), 587, 1, 65535)
    username = (cfg.get("smtp_username") or "").strip()
    password = cfg.get("smtp_password") or ""
    security = (cfg.get("smtp_security") or "tls").strip().lower()

    msg = build_quote_mime({
        "Subject": subject, "From": sender_header(cfg), "To": recipient,
        "Cc": ", ".join(cc) if cc else "",
        "Date": formatdate(localtime=True),
        "Message-ID": make_msgid(domain=sender.split("@", 1)[1] if "@" in sender else None),
        "Reply-To": (cfg.get("smtp_reply_to") or "").strip() or sender,
    }, text, html, images, pdf_bytes, filename)

    context = ssl.create_default_context()
    try:
        if security == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=30, context=context) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as smtp:
                smtp.ehlo()
                if security == "tls":
                    smtp.starttls(context=context)
                    smtp.ehlo()
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        return True, "تم إرسال البريد بنجاح."
    except Exception as exc:
        return False, f"تعذر الإرسال عبر SMTP: {type(exc).__name__}: {exc}"


def whatsapp_api_configured():
    cfg = channel_settings()
    return bool((cfg.get("whatsapp_phone_number_id") or "").strip() and (cfg.get("whatsapp_access_token") or "").strip())


def send_whatsapp_document(phone, pdf_bytes, filename, caption):
    """يرفع ملف PDF إلى WhatsApp Cloud API ثم يرسله كمستند.

    ملاحظة من Meta: الرسائل الحرة (غير القوالب) تصل فقط إذا راسلك العميل خلال آخر 24 ساعة.
    """
    cfg = channel_settings()
    phone_number_id = (cfg.get("whatsapp_phone_number_id") or "").strip()
    token = (cfg.get("whatsapp_access_token") or "").strip()
    version = (cfg.get("whatsapp_graph_version") or "v23.0").strip().lstrip("/")
    if not phone_number_id or not token:
        return False, "إعداد WhatsApp Business API غير مكتمل (Phone Number ID / Access Token)."
    recipient = normalize_phone(phone, cfg.get("default_country_code") or "966")
    if not recipient:
        return False, "أدخل رقم جوال صحيح للعميل."

    # 1) رفع الملف (multipart/form-data)
    boundary = "----DSQuote" + uuid.uuid4().hex
    parts = []
    for name, value in (("messaging_product", "whatsapp"), ("type", "application/pdf")):
        parts.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8"))
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
        f"Content-Type: application/pdf\r\n\r\n".encode("utf-8") + pdf_bytes + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    upload_req = urlrequest.Request(
        f"https://graph.facebook.com/{version}/{phone_number_id}/media",
        data=b"".join(parts),
        headers={"Authorization": f"Bearer {token}", "Content-Type": f"multipart/form-data; boundary={boundary}"},
        method="POST",
    )
    try:
        with urlrequest.urlopen(upload_req, timeout=60) as response:
            media_id = json.loads(response.read().decode("utf-8", errors="replace")).get("id")
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return False, f"فشل رفع الملف إلى واتساب (HTTP {exc.code}): {raw[:600]}"
    except (URLError, TimeoutError, Exception) as exc:
        return False, f"فشل رفع الملف إلى واتساب: {type(exc).__name__}: {exc}"
    if not media_id:
        return False, "لم يُرجع واتساب معرّف الملف بعد الرفع."

    # 2) إرسال المستند
    payload = {
        "messaging_product": "whatsapp",
        "to": recipient,
        "type": "document",
        "document": {"id": media_id, "filename": filename, "caption": caption[:1000]},
    }
    send_req = urlrequest.Request(
        f"https://graph.facebook.com/{version}/{phone_number_id}/messages",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlrequest.urlopen(send_req, timeout=30) as response:
            response.read()
            return True, "تم إرسال عرض السعر عبر واتساب."
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        hint = ""
        if "131047" in raw or "24 hours" in raw.lower():
            hint = " — واتساب لا يسمح بإرسال ملف لعميل لم يراسلك خلال 24 ساعة. استخدم خيار (واتساب برابط الملف) بدلًا منه."
        return False, f"رفض واتساب الإرسال (HTTP {exc.code}){hint}: {raw[:500]}"
    except (URLError, TimeoutError, Exception) as exc:
        return False, f"تعذر الإرسال عبر واتساب: {type(exc).__name__}: {exc}"
