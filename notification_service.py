from __future__ import annotations

import json
import smtplib
import ssl
import time
import uuid
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from urllib import request as urlrequest
from urllib.error import HTTPError, URLError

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
    "whatsapp_phone_number_id": "",
    "whatsapp_access_token": "",
    "whatsapp_template_name": "",
    "whatsapp_template_language": "ar",
    "whatsapp_graph_version": "v23.0",
    "default_country_code": "966",
}


def _settings():
    values = dict(DEFAULTS)
    try:
        rows = fetchall("SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings")
        for row in rows:
            if row["k"] in values:
                values[row["k"]] = row["v"] if row["v"] is not None else ""
    except Exception:
        pass
    return values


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
    username = (cfg.get("smtp_username") or "").strip()
    password = cfg.get("smtp_password") or ""
    security = (cfg.get("smtp_security") or "tls").strip().lower()

    subject = "تذكير بانتهاء الاشتراك غدًا" if days_before == 1 else "تذكير بقرب انتهاء الاشتراك"
    body = reminder_message(company, product, end_date, days_before)
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f'{cfg.get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"} <{sender}>'
    msg["To"] = recipient
    msg.set_content(body)

    context = ssl.create_default_context()
    try:
        if security == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=20, context=context) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.ehlo()
                if security == "tls":
                    smtp.starttls(context=context)
                    smtp.ehlo()
                if username:
                    smtp.login(username, password)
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

    days_before = _int(cfg.get("auto_reminder_days"), 1, 0, 365)
    target = date.today() + timedelta(days=days_before)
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

    summary = {"enabled": True, "checked": len(rows), "sent": 0, "failed": 0, "skipped": 0, "target": target.isoformat()}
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
                ("تلقائي: " + "، ".join(successes), row["subscription_id"]),
            )

    return summary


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
    username = (cfg.get("smtp_username") or "").strip()
    password = cfg.get("smtp_password") or ""
    security = (cfg.get("smtp_security") or "tls").strip().lower()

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

    context = ssl.create_default_context()
    try:
        if security == "ssl":
            with smtplib.SMTP_SSL(host, port, timeout=20, context=context) as smtp:
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.ehlo()
                if security == "tls":
                    smtp.starttls(context=context)
                    smtp.ehlo()
                if username:
                    smtp.login(username, password)
                smtp.send_message(msg)
        return True, "SMTP accepted message"
    except Exception as exc:
        return False, f"SMTP error: {type(exc).__name__}: {exc}"
