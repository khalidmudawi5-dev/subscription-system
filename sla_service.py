"""تنبيه تجاوز SLA لتذاكر الدعم بالبريد.

حلقة خفيفة داخل عملية DS (نفس نمط renewal_service.py): كل 15 دقيقة تبحث عن التذاكر المفتوحة
التي تجاوزت وقت أول رد أو وقت الحل ولم يُرسل عنها تنبيه، وترسل رسالة واحدة تجمعها إلى
البريد المحدد في الإعدادات، ثم تعلّمها (SlaAlertedAt) حتى لا يتكرر التنبيه لنفس التذكرة.
مقفلة افتراضيًا (sla_alerts_enabled = 0). أي خطأ هنا لا يوقف السيرفر.
"""
from __future__ import annotations

import time

from db import execute, fetchall

DEFAULTS = {"sla_alerts_enabled": "0", "sla_alert_email": "", "support_email": "", "system_name": "DS",
            "support_module_enabled": "0"}

INITIAL_DELAY_SECONDS = 240
INTERVAL_SECONDS = 15 * 60


def _settings():
    values = dict(DEFAULTS)
    try:
        for row in fetchall("SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings"):
            if row["k"] in values:
                values[row["k"]] = row["v"] if row["v"] is not None else ""
    except Exception:
        pass
    return values


def recipients(cfg):
    raw = (cfg.get("sla_alert_email") or cfg.get("support_email") or "").replace("؛", ",").replace(";", ",")
    return [r.strip() for r in raw.split(",") if "@" in r]


def breached_tickets():
    return fetchall("""
        SELECT TOP 100 t.Id AS id,t.Subject AS subject,t.Priority AS priority,t.Owner AS owner,
               CONVERT(varchar(16), t.OpenedAt, 120) AS opened_at,
               CASE WHEN t.FirstResponseAt IS NULL AND t.ResponseDueAt < SYSDATETIME() THEN 1 ELSE 0 END AS response_breached,
               CASE WHEN t.ResolveDueAt < SYSDATETIME() THEN 1 ELSE 0 END AS resolve_breached,
               c.CompanyName AS company_name
        FROM dbo.SupportTickets t
        INNER JOIN dbo.Clients c ON c.Id=t.ClientId
        WHERE t.Status=N'مفتوح' AND t.SlaAlertedAt IS NULL
          AND ((t.FirstResponseAt IS NULL AND t.ResponseDueAt < SYSDATETIME()) OR t.ResolveDueAt < SYSDATETIME())
        ORDER BY t.OpenedAt
    """)


def alert_body(tickets, system_name="DS"):
    lines = [f"تنبيه من {system_name}: {len(tickets)} طلب دعم تجاوز وقت SLA.", ""]
    for t in tickets:
        what = []
        if t.get("response_breached"):
            what.append("لم يتم الرد")
        if t.get("resolve_breached"):
            what.append("تجاوز وقت الحل")
        lines.append(f"- #{t['id']} | {t['company_name']} | {t['subject']} | الأولوية: {t['priority']}"
                     f" | {' و'.join(what)} | المسؤول: {t.get('owner') or '—'} | فُتح: {t['opened_at']}")
    lines += ["", "افتح صفحة الدعم الفني في النظام لمتابعتها."]
    return "\n".join(lines)


def run_once(force=False):
    cfg = _settings()
    if not force and (cfg.get("sla_alerts_enabled") != "1" or cfg.get("support_module_enabled") != "1"):
        return {"ok": True, "sent": 0, "message": "التنبيه غير مفعّل."}
    to = recipients(cfg)
    if not to:
        return {"ok": False, "sent": 0, "message": "لا يوجد بريد لاستلام تنبيهات SLA."}
    tickets = breached_tickets()
    if not tickets:
        return {"ok": True, "sent": 0, "message": "لا توجد تذاكر متجاوزة جديدة."}

    import notification_service as ns  # تأخير الاستيراد: إعدادات SMTP تُقرأ وقت الإرسال
    mail_cfg = ns._settings()
    session = ns.SmtpSession(mail_cfg)
    subject = f"تنبيه SLA: {len(tickets)} طلب دعم تجاوز الوقت المحدد"
    body = alert_body(tickets, cfg.get("system_name") or "DS")
    errors = []
    try:
        for recipient in to:
            ok, info = session.send(recipient, subject, body)
            if not ok:
                errors.append(f"{recipient}: {info}")
    finally:
        session.close()
    if len(errors) == len(to):
        return {"ok": False, "sent": 0, "message": "; ".join(errors)}
    ids = [int(t["id"]) for t in tickets]
    execute(f"UPDATE dbo.SupportTickets SET SlaAlertedAt=SYSDATETIME() WHERE Id IN ({','.join('?' * len(ids))})", tuple(ids))
    return {"ok": True, "sent": len(tickets), "message": f"أُرسل تنبيه عن {len(tickets)} طلب."}


def scheduler_loop():
    time.sleep(INITIAL_DELAY_SECONDS)
    while True:
        try:
            run_once()
        except Exception as exc:  # pragma: no cover - حماية الحلقة
            print(f"[SLA alerts] {type(exc).__name__}: {exc}", flush=True)
        time.sleep(INTERVAL_SECONDS)
