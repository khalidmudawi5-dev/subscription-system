"""تذكير العملاء بقرب انتهاء عقد/فترة الدعم الفني (تلقائي ويدوي).

نفس فكرة تذكير الاشتراكات في notification_service.py لكن لجدول dbo.SupportContracts:
- مراحل التذكير (مثل 30,7,1 يوم قبل نهاية الدعم) تُرسل مرة واحدة لكل عقد ومرحلة وقناة.
- القنوات: بريد العميل، وواتساب (نفس قالب واتساب المعتمد: الشركة، المنتج، التاريخ).
- نسخة ملخصة لفريق الدعم (بريد الدعم) بالعقود التي أُرسل لها اليوم.
- السجل في dbo.SupportReminderLog يمنع التكرار حتى لو أُعيد تشغيل النظام.
مقفل افتراضيًا (support_auto_reminders_enabled = 0). أي خطأ هنا لا يوقف السيرفر.
"""
from __future__ import annotations

import time
import uuid
from datetime import date, datetime, timedelta

from db import execute, fetchall, fetchone
from ds.reminders import parse_reminder_stages

PRODUCT_LABEL = "الدعم الفني"

DEFAULTS = {
    "support_module_enabled": "0",
    "support_auto_reminders_enabled": "0",
    "support_reminder_stages": "30,7",
    "support_reminder_email": "1",
    "support_reminder_whatsapp": "0",
    "support_reminder_notify_team": "1",
    "support_email": "",
    "auto_reminder_hour": "9",
    "default_country_code": "966",
}

CHANNEL_LABELS = {"email": "إيميل", "whatsapp": "واتساب"}


def _settings():
    values = dict(DEFAULTS)
    try:
        for row in fetchall("SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings"):
            if row["k"] in values:
                values[row["k"]] = row["v"] if row["v"] is not None else ""
    except Exception:
        pass
    return values


def _on(value):
    return str(value or "").strip() == "1"


def _date_text(value):
    if isinstance(value, datetime):
        value = value.date()
    return value.isoformat() if isinstance(value, date) else str(value or "")[:10]


def message(company, end_date, days_before):
    end_text = _date_text(end_date)
    if days_before <= 0:
        when = f"ينتهي اليوم بتاريخ {end_text}"
    elif days_before == 1:
        when = f"سينتهي غدًا بتاريخ {end_text}"
    else:
        when = f"سينتهي بتاريخ {end_text} (متبقي {days_before} يوم)"
    return (
        f"السلام عليكم {company}،\n"
        f"نود تذكيركم بأن عقد {PRODUCT_LABEL} لديكم {when}. "
        "لضمان استمرار خدمة الدعم والاستجابة لطلباتكم دون انقطاع، نأمل التواصل معنا لتجديد العقد.\n"
        "إدارة الحلول الرقمية ونجاح العملاء"
    )


def subject_for(days_before):
    return "تذكير: عقد الدعم الفني ينتهي غدًا" if days_before == 1 else "تذكير بقرب انتهاء عقد الدعم الفني"


def _dispatch_key(contract_id, channel, end_date, days_before):
    return f"SUPPORT:{contract_id}:{channel}:{_date_text(end_date)}:{days_before}"


def _was_sent(key):
    return bool(fetchone("SELECT TOP 1 Id AS id FROM dbo.SupportReminderLog WHERE DispatchKey=? AND Status=N'sent'", (key,)))


def _log(key, row, channel, trigger, days_before, recipient, ok, response):
    status = "sent" if ok else "failed"
    existing = fetchone("SELECT TOP 1 Id AS id FROM dbo.SupportReminderLog WHERE DispatchKey=?", (key,))
    if existing:
        execute("""
            UPDATE dbo.SupportReminderLog SET Status=?,Recipient=?,ProviderResponse=?,AttemptCount=AttemptCount+1,
                   LastAttemptAt=SYSDATETIME(),SentAt=CASE WHEN ?=N'sent' THEN SYSDATETIME() ELSE SentAt END
            WHERE Id=?
        """, (status, recipient or None, (response or "")[:2000], status, existing["id"]))
    else:
        execute("""
            INSERT INTO dbo.SupportReminderLog(DispatchKey,ContractId,ClientId,Channel,TriggerType,EndDate,DaysBefore,
                                               Recipient,Status,ProviderResponse,SentAt)
            VALUES(?,?,?,?,?,?,?,?,?,?,CASE WHEN ?=N'sent' THEN SYSDATETIME() ELSE NULL END)
        """, (key, row["contract_id"], row["client_id"], CHANNEL_LABELS.get(channel, channel), trigger,
              row["end_date"], days_before, recipient or None, status, (response or "")[:2000], status))
    if ok:
        execute("UPDATE dbo.SupportContracts SET LastReminderAt=SYSDATETIME(),LastReminderChannel=? WHERE Id=?",
                (f"{'يدوي' if trigger == 'manual' else f'تلقائي (قبل {days_before} يوم)'}: {CHANNEL_LABELS.get(channel, channel)}",
                 row["contract_id"]))


def _send(channel, row, days_before, mail_cfg, smtp_session):
    """يرسل قناة واحدة. يرجع (ok, response, recipient)."""
    import notification_service as ns
    if channel == "email":
        recipient = (row.get("email") or "").strip()
        if not recipient:
            return False, "لا يوجد بريد إلكتروني للعميل.", ""
        ok, response = smtp_session.send(recipient, subject_for(days_before), message(row["company_name"], row["end_date"], days_before))
        return ok, response, recipient
    recipient = ns.normalize_phone(row.get("mobile"), mail_cfg.get("default_country_code") or "966")
    if not recipient:
        return False, "لا يوجد رقم جوال صالح للعميل.", ""
    ok, response = ns._send_whatsapp(mail_cfg, recipient, row["company_name"], PRODUCT_LABEL, row["end_date"], days_before)
    return ok, response, recipient


_CONTRACT_SELECT = """
    SELECT sc.Id AS contract_id,sc.ClientId AS client_id,sc.EndDate AS end_date,sc.Owner AS owner,
           c.CompanyName AS company_name,c.Email AS email,c.Mobile AS mobile
    FROM dbo.SupportContracts sc
    INNER JOIN dbo.Clients c ON c.Id=sc.ClientId
"""


def channels_for(cfg):
    channels = []
    if _on(cfg.get("support_reminder_email")):
        channels.append("email")
    if _on(cfg.get("support_reminder_whatsapp")):
        channels.append("whatsapp")
    return channels


def run_once(force=False, today=None):
    cfg = _settings()
    if not force and not (_on(cfg.get("support_auto_reminders_enabled")) and _on(cfg.get("support_module_enabled"))):
        return {"enabled": False, "sent": 0, "failed": 0, "skipped": 0, "message": "تذكير عقود الدعم غير مفعّل."}
    today = today or date.today()
    channels = channels_for(cfg)
    summary = {"enabled": True, "sent": 0, "failed": 0, "skipped": 0, "contracts": []}
    if not channels:
        summary["message"] = "لم تُحدد قناة إرسال."
        return summary

    import notification_service as ns
    mail_cfg = ns._settings()
    session = ns.SmtpSession(mail_cfg)
    try:
        for days_before in parse_reminder_stages(cfg.get("support_reminder_stages"), default=(30, 7)):
            target = today + timedelta(days=days_before)
            rows = fetchall(_CONTRACT_SELECT + """
                WHERE sc.EndDate=? AND ISNULL(sc.Status,N'') NOT IN (N'منتهي',N'موقوف')
                ORDER BY sc.Id
            """, (target,))
            for row in rows:
                for channel in channels:
                    key = _dispatch_key(row["contract_id"], channel, row["end_date"], days_before)
                    if _was_sent(key):
                        summary["skipped"] += 1
                        continue
                    ok, response, recipient = _send(channel, row, days_before, mail_cfg, session)
                    _log(key, row, channel, "automatic", days_before, recipient, ok, response)
                    summary["sent" if ok else "failed"] += 1
                    if ok:
                        summary["contracts"].append((row, days_before, CHANNEL_LABELS[channel]))
        team = (cfg.get("support_email") or "").strip()
        if summary["contracts"] and team and _on(cfg.get("support_reminder_notify_team")):
            lines = ["أُرسل اليوم تذكير بقرب انتهاء الدعم الفني إلى:", ""]
            for row, days_before, label in summary["contracts"]:
                lines.append(f"- {row['company_name']} | ينتهي {_date_text(row['end_date'])} (قبل {days_before} يوم)"
                             f" | {label} | المسؤول: {row.get('owner') or '—'}")
            session.send(team, "ملخص تذكيرات انتهاء الدعم الفني", "\n".join(lines))
    finally:
        session.close()
    summary["contracts"] = len(summary["contracts"])
    return summary


def send_manual(contract_id, channel):
    """زر «تذكير» في صفحة الدعم: يرسل الآن بالقناة المختارة ويسجّل في السجل."""
    if channel not in CHANNEL_LABELS:
        return False, "قناة غير معروفة."
    row = fetchone(_CONTRACT_SELECT + " WHERE sc.Id=?", (contract_id,))
    if not row:
        return False, "فترة الدعم غير موجودة."
    end = row["end_date"]
    if isinstance(end, datetime):
        end = end.date()
    days_before = (end - date.today()).days if isinstance(end, date) else 0
    import notification_service as ns
    mail_cfg = ns._settings()
    session = ns.SmtpSession(mail_cfg)
    try:
        ok, response, recipient = _send(channel, row, max(days_before, 0), mail_cfg, session)
    finally:
        session.close()
    _log(f"SUPPORT-MANUAL:{contract_id}:{channel}:{uuid.uuid4().hex}", row, channel, "manual", days_before, recipient, ok, response)
    return ok, (f"تم إرسال التذكير إلى {recipient}." if ok else f"تعذر الإرسال: {response}")


def scheduler_loop():
    """يعمل مرة كل 30 دقيقة بعد ساعة الإرسال المحددة (نفس ساعة تذكير الاشتراكات)."""
    time.sleep(300)
    while True:
        try:
            cfg = _settings()
            try:
                hour = max(0, min(23, int(cfg.get("auto_reminder_hour") or 9)))
            except ValueError:
                hour = 9
            if datetime.now().hour >= hour:
                run_once()
        except Exception as exc:  # pragma: no cover - حماية الحلقة
            print(f"[Support reminders] {type(exc).__name__}: {exc}", flush=True)
        time.sleep(30 * 60)
