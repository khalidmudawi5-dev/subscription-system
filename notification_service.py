from __future__ import annotations

import json
import smtplib
import ssl
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError
from urllib.parse import quote as urlquote, urlencode

from ds.reminders import parse_reminder_stages
from ds import secret_box
from db import fetchall, fetchone, execute

DEFAULTS = {
    "auto_reminders_enabled": "0",
    "auto_reminder_days": "1",
    "auto_reminder_hour": "9",
    "auto_whatsapp_enabled": "0",
    "auto_email_enabled": "0",
    "smtp_host": "",
    "smtp_port": "587",
    "smtp_username": "",
    "smtp_password": "",
    "smtp_sender_email": "",
    "smtp_sender_name": "إدارة الحلول الرقمية ونجاح العملاء",
    "smtp_security": "tls",
    "smtp_reply_to": "",
    # password = اسم مستخدم + كلمة مرور (Basic). oauth_m365 = تطبيق Microsoft Entra (OAuth)
    "smtp_auth_mode": "password",
    "smtp_oauth_tenant_id": "",
    "smtp_oauth_client_id": "",
    "smtp_oauth_client_secret": "",
    "whatsapp_phone_number_id": "",
    "whatsapp_access_token": "",
    "whatsapp_template_name": "",
    "whatsapp_broadcast_template_name": "",
    "whatsapp_template_language": "ar",
    "whatsapp_graph_version": "v23.0",
    "default_country_code": "966",
}


# ---------------------------------------------------------------------
# تحسين وصول البريد (Deliverability): خوادم البريد (Outlook/Gmail) تعطي درجة
# "سبام" أعلى للرسائل الناقصة الترويسات أو النص الخام فقط. هنا نكمّل الرسالة:
# Date + Message-ID بدومين المرسل + Reply-To + نسخة HTML عربية (RTL) بجانب
# النص العادي (multipart/alternative)، واسم المرسل مُرمَّز بشكل صحيح.
# ---------------------------------------------------------------------
import html as _html
import re as _re
from email.utils import formataddr, formatdate, make_msgid


def sender_header(cfg):
    sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip()
    name = (cfg.get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء").strip()
    return formataddr((name, sender))


def _text_to_html(body):
    """HTML عربي RTL متوافق مع Outlook (محرك Word يتجاهل dir على div أحيانًا، فنستخدم
    جدولًا ونكرر dir/direction/text-align على كل عنصر) ومع Gmail (يحذف تنسيق html/body)."""
    rtl = "direction:rtl;text-align:right;unicode-bidi:embed;"
    esc = _html.escape(str(body or ""))
    esc = _re.sub(r"(https?://[^\s<]+)", r'<a href="\1" style="color:#1E63D6" dir="ltr">\1</a>', esc)
    paras = "".join(
        f'<p dir="rtl" align="right" style="margin:0 0 12px;{rtl}">{block.replace(chr(10), "<br>")}</p>'
        for block in esc.split("\n\n") if block.strip()
    )
    return (
        '<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'
        '<meta http-equiv="Content-Type" content="text/html; charset=utf-8">'
        f'<style>body,table,td,p,div{{{rtl}}}</style></head>'
        f'<body dir="rtl" style="margin:0;padding:0;background:#f4f6f8;{rtl}">'
        f'<table role="presentation" dir="rtl" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:#f4f6f8;{rtl}">'
        '<tr><td align="center" style="padding:24px 12px">'
        f'<table role="presentation" dir="rtl" width="620" cellpadding="0" cellspacing="0" border="0" '
        f'style="max-width:620px;width:100%;background:#ffffff;border:1px solid #e3e8ee;border-radius:10px;{rtl}">'
        f'<tr><td dir="rtl" align="right" style="padding:24px 22px;font-family:Tahoma,Arial,sans-serif;'
        f'font-size:15px;line-height:1.9;color:#1c2530;{rtl}">'
        f"{paras}</td></tr></table></td></tr></table></body></html>"
    )


def _rtl_plain(body):
    """النسخة النصية: علامة RLM (U+200F) في بداية كل سطر حتى يعرضها برنامج البريد من اليمين."""
    return "\n".join(("\u200f" + line) if line.strip() else line for line in str(body or "").split("\n"))


def polish_message(msg, cfg, body, html=None):
    """يُستدعى بعد msg.set_content(body) وقبل أي مرفقات. html: نسخة HTML مصمَّمة جاهزة
    (مثل بطاقة إشعارات المشتركين)؛ بدونها تُبنى نسخة HTML بسيطة من النص."""
    sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip()
    domain = sender.split("@", 1)[1] if "@" in sender else None
    if "From" in msg:
        del msg["From"]
    msg["From"] = sender_header(cfg)
    if "Date" not in msg:
        msg["Date"] = formatdate(localtime=True)
    if "Message-ID" not in msg:
        msg["Message-ID"] = make_msgid(domain=domain)
    reply_to = (cfg.get("smtp_reply_to") or "").strip() or sender
    if reply_to and "Reply-To" not in msg:
        msg["Reply-To"] = reply_to
    msg.set_content(_rtl_plain(body))
    msg.add_alternative(html or _text_to_html(body), subtype="html")
    return msg


def _settings():
    values = dict(DEFAULTS)
    try:
        rows = fetchall("SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings")
        for row in rows:
            if row["k"] in values:
                values[row["k"]] = row["v"] if row["v"] is not None else ""
    except Exception:
        pass
    return secret_box.decrypt_settings(values)


def _bool(value):
    return str(value or "").strip().lower() in {"1", "true", "yes", "on", "نعم"}


def _int(value, default, minimum=None, maximum=None):
    try:
        n = int(value)
    except (TypeError, ValueError):
        n = default
    if minimum is not None:
        n = max(minimum, n)
    if maximum is not None:
        n = min(maximum, n)
    return n


def smtp_security(cfg, port):
    """نوع الحماية الفعلي للاتصال، مع تصحيح التعارض الشائع بين المنفذ ونوع الحماية:
    المنفذ 587 يعمل بـ STARTTLS دائمًا، والمنفذ 465 بـ SSL مباشر. اختيار SSL مع 587
    (أو STARTTLS مع 465) كان يفشل برسالة SSL: WRONG_VERSION_NUMBER أو بانتهاء المهلة."""
    security = (cfg.get("smtp_security") or "tls").strip().lower()
    if port == 587 and security == "ssl":
        return "tls"
    if port == 465 and security == "tls":
        return "ssl"
    return security


# ---------------------------------------------------------------------
# تسجيل الدخول إلى SMTP بـ OAuth لـ Microsoft 365 (بدل كلمة المرور).
# Microsoft توقف الدخول بكلمة المرور (Basic auth) لـ SMTP افتراضيًا نهاية ديسمبر 2026.
# البديل: تطبيق مسجّل في Microsoft Entra بصلاحية SMTP.SendAsApp (client credentials)،
# يأخذ منه النظام access token ويسجّل الدخول بآلية XOAUTH2. لا يتأثر بالتحقق بخطوتين.
# خطوات الإعداد لمسؤول Microsoft 365: deploy/M365_SMTP_OAUTH_AR.md
# ---------------------------------------------------------------------
M365_TOKEN_URL = "https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token"
M365_SMTP_SCOPE = "https://outlook.office365.com/.default"
_OAUTH_TOKENS = {}  # (tenant, client_id) -> (access_token, expires_at)
_OAUTH_LOCK = threading.Lock()


class SmtpOAuthError(RuntimeError):
    """تعذر الحصول على access token من Microsoft (بيانات التطبيق أو الصلاحيات)."""


def smtp_uses_oauth(cfg):
    return (cfg.get("smtp_auth_mode") or "password").strip().lower() == "oauth_m365"


def _m365_access_token(cfg, force_new=False):
    tenant = (cfg.get("smtp_oauth_tenant_id") or "").strip()
    client_id = (cfg.get("smtp_oauth_client_id") or "").strip()
    secret = cfg.get("smtp_oauth_client_secret") or ""
    if not tenant or not client_id or not secret:
        raise SmtpOAuthError("إعداد OAuth غير مكتمل: Tenant ID و Client ID و Client Secret مطلوبة.")
    key = (tenant.lower(), client_id)
    with _OAUTH_LOCK:
        cached = _OAUTH_TOKENS.get(key)
        # يُجدَّد قبل انتهائه بخمس دقائق حتى لا ينتهي أثناء حملة إرسال طويلة
        if cached and not force_new and cached[1] - 300 > time.time():
            return cached[0]
    data = urlencode({
        "grant_type": "client_credentials",
        "client_id": client_id,
        "client_secret": secret,
        "scope": M365_SMTP_SCOPE,
    }).encode("ascii")
    req = urlrequest.Request(
        M365_TOKEN_URL.format(tenant=urlquote(tenant, safe="")), data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urlrequest.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            err = json.loads(exc.read().decode("utf-8"))
            detail = (err.get("error_description") or err.get("error") or "").splitlines()[0]
        except Exception:
            detail = ""
        raise SmtpOAuthError(f"رفض Microsoft تسجيل دخول التطبيق (HTTP {exc.code}): {detail[:300]}") from None
    except (URLError, TimeoutError, OSError) as exc:
        raise SmtpOAuthError(f"تعذر الاتصال بـ login.microsoftonline.com: {exc}") from None
    token = payload.get("access_token")
    if not token:
        raise SmtpOAuthError("لم يرجع Microsoft أي access token.")
    expires_at = time.time() + int(payload.get("expires_in") or 3599)
    with _OAUTH_LOCK:
        _OAUTH_TOKENS[key] = (token, expires_at)
    return token


def _xoauth2(smtp, user, token):
    auth = f"user={user}\x01auth=Bearer {token}\x01\x01"
    # عند الرفض يرسل الخادم تحديًا (334) بتفاصيل الخطأ وينتظر سطرًا فارغًا ثم يرد 535
    smtp.auth("XOAUTH2", lambda challenge=None: auth if challenge is None else "", initial_response_ok=True)


def smtp_authenticate(smtp, cfg):
    """تسجيل الدخول على اتصال SMTP مفتوح (بعد STARTTLS) حسب طريقة الدخول في الإعدادات."""
    if smtp_uses_oauth(cfg):
        user = (cfg.get("smtp_username") or cfg.get("smtp_sender_email") or "").strip()
        if not user:
            raise SmtpOAuthError("أدخل بريد الحساب المرسل (اسم المستخدم) لاستخدام OAuth.")
        try:
            _xoauth2(smtp, user, _m365_access_token(cfg))
        except smtplib.SMTPAuthenticationError:
            # token قديم أو أُلغي قبل موعده: نجرب مرة واحدة بـ token جديد
            _xoauth2(smtp, user, _m365_access_token(cfg, force_new=True))
        return
    username = (cfg.get("smtp_username") or "").strip()
    if username:
        smtp.login(username, cfg.get("smtp_password") or "")


def normalize_phone(phone, country_code="966"):
    if not phone:
        return ""
    digits = "".join(c for c in str(phone) if c.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    country = str(country_code or "966").strip().lstrip("+")
    if digits.startswith("05") and len(digits) == 10:
        digits = country + digits[1:]
    return digits


def _date_text(value):
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.isoformat()
    return str(value or "")[:10]


def reminder_message(company, product, end_date, days_before=1):
    end_text = _date_text(end_date)
    if days_before == 0:
        return (
            f"السلام عليكم، نود تذكيركم بأن اشتراككم في {product} "
            f"ينتهي اليوم بتاريخ {end_text}. يسعدنا خدمتكم وتجديد الاشتراك "
            "لتجنب توقف الخدمة.\nإدارة الحلول الرقمية ونجاح العملاء"
        )
    if days_before == 1:
        return (
            f"السلام عليكم، نود تذكيركم بأن اشتراككم في {product} "
            f"سينتهي غدًا بتاريخ {end_text}. يسعدنا خدمتكم وتجديد الاشتراك "
            "لتجنب توقف الخدمة.\nإدارة الحلول الرقمية ونجاح العملاء"
        )
    return (
        f"السلام عليكم، نود تذكيركم بأن اشتراككم في {product} سينتهي بتاريخ {end_text} "
        f"(متبقي {days_before} يوم). نأمل التواصل معنا لاستكمال إجراءات التجديد.\n"
        "إدارة الحلول الرقمية ونجاح العملاء"
    )


def _dispatch_key(subscription_id, channel, end_date, days_before):
    return f"AUTO:{subscription_id}:{channel}:{_date_text(end_date)}:{days_before}"


def _was_sent(dispatch_key):
    row = fetchone(
        "SELECT TOP 1 Id AS id FROM dbo.ReminderDispatchLog WHERE DispatchKey=? AND Status=N'sent'",
        (dispatch_key,),
    )
    return bool(row)


def _upsert_log(*, dispatch_key, subscription_id, client_id, channel, trigger_type,
                end_date, days_before, recipient, status, provider_response=""):
    response = (provider_response or "")[:3500]
    existing = fetchone(
        "SELECT TOP 1 Id AS id FROM dbo.ReminderDispatchLog WHERE DispatchKey=?",
        (dispatch_key,),
    )
    if existing:
        execute(
            """
            UPDATE dbo.ReminderDispatchLog
            SET Status=?, Recipient=?, ProviderResponse=?, AttemptCount=AttemptCount+1,
                LastAttemptAt=SYSDATETIME(), SentAt=CASE WHEN ?=N'sent' THEN SYSDATETIME() ELSE SentAt END
            WHERE Id=?
            """,
            (status, recipient or None, response or None, status, existing["id"]),
        )
    else:
        execute(
            """
            INSERT INTO dbo.ReminderDispatchLog(
                DispatchKey,SubscriptionId,ClientId,Channel,TriggerType,SubscriptionEndDate,
                DaysBefore,Recipient,Status,ProviderResponse,AttemptCount,LastAttemptAt,SentAt
            ) VALUES(?,?,?,?,?,?,?,?,?,?,1,SYSDATETIME(),CASE WHEN ?=N'sent' THEN SYSDATETIME() ELSE NULL END)
            """,
            (
                dispatch_key, subscription_id, client_id, channel, trigger_type, end_date,
                days_before, recipient or None, status, response or None, status,
            ),
        )


def log_manual_open(subscription_id, channel):
    row = fetchone(
        """
        SELECT s.Id AS subscription_id,s.ClientId AS client_id,s.EndDate AS end_date,
               c.Email AS email,c.Mobile AS mobile
        FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        WHERE s.Id=?
        """,
        (subscription_id,),
    )
    if not row:
        return
    cfg = _settings()
    recipient = row["email"] if channel == "إيميل" else normalize_phone(row["mobile"], cfg["default_country_code"])
    key = f"MANUAL:{subscription_id}:{channel}:{uuid.uuid4().hex}"
    _upsert_log(
        dispatch_key=key,
        subscription_id=subscription_id,
        client_id=row["client_id"],
        channel=channel,
        trigger_type="manual",
        end_date=row["end_date"],
        days_before=None,
        recipient=recipient,
        status="opened",
        provider_response="تم فتح قناة الإرسال اليدوي بواسطة المستخدم.",
    )


def _send_email(cfg, recipient, company, product, end_date, days_before):
    host = (cfg.get("smtp_host") or "").strip()
    sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip()
    if not host or not sender or not recipient:
        return False, "إعداد SMTP أو بريد المرسل/المستلم غير مكتمل."

    port = _int(cfg.get("smtp_port"), 587, 1, 65535)
    security = smtp_security(cfg, port)

    subject = "تذكير بانتهاء الاشتراك غدًا" if days_before == 1 else "تذكير بقرب انتهاء الاشتراك"
    body = reminder_message(company, product, end_date, days_before)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f'{cfg.get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"} <{sender}>'
    msg["To"] = recipient
    msg.set_content(body)
    polish_message(msg, cfg, body)

    context = ssl.create_default_context()
    try:
        if security == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=20, context=context) as smtp:
                smtp_authenticate(smtp, cfg)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.ehlo()
                if security == "tls":
                    smtp.starttls(context=context)
                    smtp.ehlo()
                smtp_authenticate(smtp, cfg)
                smtp.send_message(msg)
        return True, "SMTP accepted message"
    except Exception as exc:
        return False, f"SMTP error: {type(exc).__name__}: {exc}"


def _send_whatsapp(cfg, recipient, company, product, end_date, days_before):
    phone_number_id = (cfg.get("whatsapp_phone_number_id") or "").strip()
    token = (cfg.get("whatsapp_access_token") or "").strip()
    template_name = (cfg.get("whatsapp_template_name") or "").strip()
    language = (cfg.get("whatsapp_template_language") or "ar").strip() or "ar"
    version = (cfg.get("whatsapp_graph_version") or "v23.0").strip().lstrip("/")
    if not phone_number_id or not token or not template_name or not recipient:
        return False, "إعداد WhatsApp Business API غير مكتمل (Phone Number ID / Token / Template)."

    # Template is expected to have 3 body variables: company, product, end date.
    payload = {
        "messaging_product": "whatsapp",
        "to": recipient,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language},
            "components": [
                {
                    "type": "body",
                    "parameters": [
                        {"type": "text", "text": str(company or "")},
                        {"type": "text", "text": str(product or "")},
                        {"type": "text", "text": _date_text(end_date)},
                    ],
                }
            ],
        },
    }
    url = f"https://graph.facebook.com/{version}/{phone_number_id}/messages"
    req = urlrequest.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=25) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return 200 <= response.status < 300, f"HTTP {response.status}: {raw[:1800]}"
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return False, f"WhatsApp HTTP {exc.code}: {raw[:1800]}"
    except (URLError, TimeoutError, Exception) as exc:
        return False, f"WhatsApp error: {type(exc).__name__}: {exc}"


def run_auto_reminders(force=False):
    cfg = _settings()
    if not force and not _bool(cfg.get("auto_reminders_enabled")):
        return {"enabled": False, "checked": 0, "sent": 0, "failed": 0, "skipped": 0, "message": "التذكيرات التلقائية غير مفعلة."}

    stages = parse_reminder_stages(cfg.get("auto_reminder_days"))
    summary = {"enabled": True, "checked": 0, "sent": 0, "failed": 0, "skipped": 0,
               "stages": stages, "targets": []}
    for days_before in stages:
        _run_reminder_stage(cfg, days_before, summary)
    # توافق مع الشاشات القديمة التي تعرض تاريخًا واحدًا
    summary["target"] = summary["targets"][0] if summary["targets"] else ""
    return summary


def _run_reminder_stage(cfg, days_before, summary):
    """يرسل تذكير مرحلة واحدة (مثل: قبل 7 أيام). مفتاح الإرسال يشمل عدد الأيام، فكل مرحلة
    تُرسل مرة واحدة فقط لكل اشتراك ولكل تاريخ انتهاء."""
    target = date.today() + timedelta(days=days_before)
    summary["targets"].append(target.isoformat())
    rows = fetchall(
        """
        SELECT s.Id AS subscription_id,s.ClientId AS client_id,s.Product AS product,
               s.EndDate AS end_date,s.SourceStatus AS source_status,
               c.CompanyName AS company_name,c.Email AS email,c.Mobile AS mobile
        FROM dbo.Subscriptions s
        INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        WHERE CAST(s.EndDate AS date)=?
          AND ISNULL(s.SourceStatus,N'') NOT IN (N'محذوف',N'منتهي')
        ORDER BY s.Id
        """,
        (target,),
    )
    summary["checked"] += len(rows)
    for row in rows:
        successes = []
        channels = []
        if _bool(cfg.get("auto_whatsapp_enabled")):
            channels.append("whatsapp")
        if _bool(cfg.get("auto_email_enabled")):
            channels.append("email")
        if not channels:
            summary["skipped"] += 1
            continue

        for channel in channels:
            key = _dispatch_key(row["subscription_id"], channel, row["end_date"], days_before)
            if _was_sent(key):
                summary["skipped"] += 1
                continue

            if channel == "whatsapp":
                recipient = normalize_phone(row["mobile"], cfg.get("default_country_code"))
                if not recipient:
                    ok, response = False, "لا يوجد رقم جوال صالح للعميل."
                else:
                    ok, response = _send_whatsapp(
                        cfg, recipient, row["company_name"], row["product"], row["end_date"], days_before
                    )
                label = "واتساب"
            else:
                recipient = (row["email"] or "").strip()
                if not recipient:
                    ok, response = False, "لا يوجد بريد إلكتروني للعميل."
                else:
                    ok, response = _send_email(
                        cfg, recipient, row["company_name"], row["product"], row["end_date"], days_before
                    )
                label = "إيميل"

            _upsert_log(
                dispatch_key=key,
                subscription_id=row["subscription_id"],
                client_id=row["client_id"],
                channel=label,
                trigger_type="automatic",
                end_date=row["end_date"],
                days_before=days_before,
                recipient=recipient,
                status="sent" if ok else "failed",
                provider_response=response,
            )
            if ok:
                summary["sent"] += 1
                successes.append(label)
            else:
                summary["failed"] += 1

        if successes:
            execute(
                "UPDATE dbo.Subscriptions SET LastReminderAt=SYSDATETIME(),LastReminderChannel=? WHERE Id=?",
                (f"تلقائي (قبل {days_before} يوم): " + "، ".join(successes), row["subscription_id"]),
            )


def scheduler_loop():
    """Lightweight scheduler embedded in the DS production process.

    It deliberately relies on the database dispatch key for idempotency, so restarting
    DS cannot send the same successful automatic reminder twice.
    """
    while True:
        try:
            cfg = _settings()
            enabled = _bool(cfg.get("auto_reminders_enabled"))
            hour = _int(cfg.get("auto_reminder_hour"), 9, 0, 23)
            now = datetime.now()
            if enabled and now.hour >= hour:
                run_auto_reminders(force=False)
                time.sleep(15 * 60)
            else:
                time.sleep(60)
        except Exception:
            # Never allow notification errors to stop the web server.
            time.sleep(5 * 60)


def send_manual_reminder(subscription_id, channel):
    cfg = _settings()
    row = fetchone(
        """
        SELECT s.Id AS subscription_id,s.ClientId AS client_id,s.Product AS product,s.EndDate AS end_date,
               c.CompanyName AS company_name,c.Email AS email,c.Mobile AS mobile
        FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        WHERE s.Id=?
        """,
        (subscription_id,),
    )
    if not row:
        return False, "الاشتراك غير موجود."

    end_date = row["end_date"]
    if isinstance(end_date, datetime):
        end_date = end_date.date()
    days_before = (end_date - date.today()).days if isinstance(end_date, date) else 1
    key = f"MANUALSEND:{subscription_id}:{channel}:{uuid.uuid4().hex}"

    if channel == "whatsapp":
        recipient = normalize_phone(row["mobile"], cfg.get("default_country_code"))
        if not recipient:
            ok, response = False, "لا يوجد رقم جوال صالح للعميل."
        else:
            ok, response = _send_whatsapp(
                cfg, recipient, row["company_name"], row["product"], row["end_date"], max(days_before, 0)
            )
        label = "واتساب"
    elif channel == "email":
        recipient = (row["email"] or "").strip()
        if not recipient:
            ok, response = False, "لا يوجد بريد إلكتروني للعميل."
        else:
            ok, response = _send_email(
                cfg, recipient, row["company_name"], row["product"], row["end_date"], max(days_before, 0)
            )
        label = "إيميل"
    else:
        return False, "قناة إرسال غير صحيحة."

    _upsert_log(
        dispatch_key=key,
        subscription_id=row["subscription_id"],
        client_id=row["client_id"],
        channel=label,
        trigger_type="manual",
        end_date=row["end_date"],
        days_before=days_before,
        recipient=recipient,
        status="sent" if ok else "failed",
        provider_response=response,
    )
    if ok:
        execute(
            "UPDATE dbo.Subscriptions SET LastReminderAt=SYSDATETIME(),LastReminderChannel=? WHERE Id=?",
            ("يدوي مباشر: " + label, subscription_id),
        )
    return ok, response


def send_password_reset_email(recipient, name, reset_link):
    """يرسل رابط استعادة كلمة المرور عبر إعدادات SMTP الحالية في النظام.
    يرجّع (True, رسالة) عند القبول، أو (False, سبب الفشل)."""
    cfg = _settings()
    host = (cfg.get("smtp_host") or "").strip()
    sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip()
    if not host or not sender or not recipient:
        return False, "إعداد SMTP غير مكتمل."

    port = _int(cfg.get("smtp_port"), 587, 1, 65535)
    security = smtp_security(cfg, port)

    body = (
        f"مرحبًا {name or ''}،\n\n"
        "وصلنا طلب لاستعادة كلمة المرور الخاصة بحسابك في النظام.\n"
        f"اضغط على الرابط التالي لتعيين كلمة مرور جديدة (صالح لمدة 30 دقيقة):\n{reset_link}\n\n"
        "إذا لم تطلب ذلك، تجاهل هذه الرسالة ولن يتغير شيء في حسابك.\n"
    )
    msg = EmailMessage()
    msg["Subject"] = "استعادة كلمة المرور"
    msg["From"] = f'{cfg.get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"} <{sender}>'
    msg["To"] = recipient
    msg.set_content(body)
    polish_message(msg, cfg, body)

    context = ssl.create_default_context()
    try:
        if security == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=20, context=context) as smtp:
                smtp_authenticate(smtp, cfg)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.ehlo()
                if security == "tls":
                    smtp.starttls(context=context)
                    smtp.ehlo()
                smtp_authenticate(smtp, cfg)
                smtp.send_message(msg)
        return True, "SMTP accepted message"
    except Exception as exc:
        return False, f"SMTP error: {type(exc).__name__}: {exc}"


# =====================================================================
# إشعارات المشتركين الجماعية (تحديث النظام / صيانة طارئة)
# =====================================================================
def channel_status(cfg=None):
    """يفحص اكتمال إعدادات البريد وواتساب (بدون إرسال) ويرجع ما ينقص كل قناة."""
    cfg = cfg or _settings()
    email_missing = []
    if not (cfg.get("smtp_host") or "").strip():
        email_missing.append("SMTP Host")
    if not (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip():
        email_missing.append("بريد المرسل")
    if smtp_uses_oauth(cfg):
        for key, label in (("smtp_oauth_tenant_id", "Tenant ID"), ("smtp_oauth_client_id", "Client ID"),
                           ("smtp_oauth_client_secret", "Client Secret")):
            if not (cfg.get(key) or "").strip():
                email_missing.append(label)
    elif (cfg.get("smtp_username") or "").strip() and not (cfg.get("smtp_password") or ""):
        email_missing.append("كلمة مرور SMTP")
    wa_missing = []
    if not (cfg.get("whatsapp_phone_number_id") or "").strip():
        wa_missing.append("Phone Number ID")
    if not (cfg.get("whatsapp_access_token") or "").strip():
        wa_missing.append("Access Token")
    if not (cfg.get("whatsapp_broadcast_template_name") or "").strip():
        wa_missing.append("اسم Template الإشعارات")
    return {
        "email": {"ready": not email_missing, "missing": email_missing,
                  "sender": (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip(),
                  "host": (cfg.get("smtp_host") or "").strip(), "port": cfg.get("smtp_port"),
                  "security": cfg.get("smtp_security")},
        "whatsapp": {"ready": not wa_missing, "missing": wa_missing,
                     "template": (cfg.get("whatsapp_broadcast_template_name") or "").strip(),
                     "language": (cfg.get("whatsapp_template_language") or "ar").strip() or "ar"},
    }


class SmtpSession:
    """اتصال SMTP واحد يُعاد استخدامه لكل رسائل الحملة (أسرع وأقل عرضة للحظر)،
    ويُعاد فتحه تلقائيًا إذا انقطع."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.smtp = None

    def _open(self):
        cfg = self.cfg
        host = (cfg.get("smtp_host") or "").strip()
        port = _int(cfg.get("smtp_port"), 587, 1, 65535)
        security = smtp_security(cfg, port)
        context = ssl.create_default_context()
        if security == "ssl":
            smtp = smtplib.SMTP_SSL(host, port, timeout=25, context=context)
        else:
            smtp = smtplib.SMTP(host, port, timeout=25)
            smtp.ehlo()
            if security == "tls":
                smtp.starttls(context=context)
                smtp.ehlo()
        smtp_authenticate(smtp, cfg)
        self.smtp = smtp

    def send(self, recipient, subject, body, html=None, images=None):
        """html: نسخة مصمَّمة (اختيارية). images: {cid: png bytes} صور مضمّنة داخل الرسالة
        يشير لها الـ HTML بـ src="cid:<cid>" (تظهر داخل النص وليست مرفقات)."""
        cfg = self.cfg
        sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or "").strip()
        if not (cfg.get("smtp_host") or "").strip() or not sender or not recipient:
            return False, "إعداد SMTP أو بريد المرسل/المستلم غير مكتمل."
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f'{cfg.get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"} <{sender}>'
        msg["To"] = recipient
        msg.set_content(body)
        polish_message(msg, cfg, body, html=html)
        if html and images:
            html_part = next(p for p in msg.iter_parts() if p.get_content_type() == "text/html")
            for cid, data in images.items():
                html_part.add_related(data, "image", "png", cid=f"<{cid}>", disposition="inline")
        last_error = None
        for _attempt in range(2):
            try:
                if self.smtp is None:
                    self._open()
                self.smtp.send_message(msg)
                return True, "SMTP accepted message"
            except smtplib.SMTPRecipientsRefused as exc:
                return False, f"البريد مرفوض من الخادم: {exc}"
            except Exception as exc:
                last_error = exc
                self.close()
        return False, f"SMTP error: {type(last_error).__name__}: {last_error}"

    def close(self):
        if self.smtp is not None:
            try:
                self.smtp.quit()
            except Exception:
                pass
        self.smtp = None


def _wa_param(text, limit=1000):
    """واتساب يرفض متغيرات القالب التي فيها أسطر جديدة أو أكثر من 4 مسافات متتالية."""
    clean = " - ".join(part.strip() for part in str(text or "").splitlines() if part.strip())
    clean = " ".join(clean.split())
    return clean[:limit] or "-"


def send_whatsapp_notice(cfg, recipient, client_name, notice_text):
    """يرسل إشعارًا عبر Template واتساب الخاص بالإشعارات (متغيران: {{1}} اسم العميل، {{2}} نص الإشعار)."""
    phone_number_id = (cfg.get("whatsapp_phone_number_id") or "").strip()
    token = (cfg.get("whatsapp_access_token") or "").strip()
    template_name = (cfg.get("whatsapp_broadcast_template_name") or "").strip()
    language = (cfg.get("whatsapp_template_language") or "ar").strip() or "ar"
    version = (cfg.get("whatsapp_graph_version") or "v23.0").strip().lstrip("/")
    if not phone_number_id or not token or not template_name:
        return False, "إعداد واتساب للإشعارات غير مكتمل (Phone Number ID / Token / Template الإشعارات)."
    if not recipient:
        return False, "رقم الجوال غير صالح."
    payload = {
        "messaging_product": "whatsapp",
        "to": recipient,
        "type": "template",
        "template": {
            "name": template_name,
            "language": {"code": language},
            "components": [{
                "type": "body",
                "parameters": [
                    {"type": "text", "text": _wa_param(client_name, 200)},
                    {"type": "text", "text": _wa_param(notice_text)},
                ],
            }],
        },
    }
    req = urlrequest.Request(
        f"https://graph.facebook.com/{version}/{phone_number_id}/messages",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=25) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return 200 <= response.status < 300, f"HTTP {response.status}: {raw[:600]}"
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        return False, f"WhatsApp HTTP {exc.code}: {raw[:600]}"
    except Exception as exc:
        return False, f"WhatsApp error: {type(exc).__name__}: {exc}"

