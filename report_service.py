"""التقرير الدوري بالبريد (أسبوعي أو شهري) للإدارة: الاشتراكات، الإيراد، المبيعات، والدعم.

- يُرسل تلقائيًا في اليوم والساعة المحددين في الإعدادات (مقفل افتراضيًا: scheduled_report_enabled = 0).
- يغطي الفترة السابقة: آخر 7 أيام (أسبوعي) أو الشهر الماضي كاملًا (شهري).
- آخر فترة أُرسلت تُحفظ في الإعداد scheduled_report_last_key، فلا يتكرر الإرسال بعد إعادة التشغيل.
- كل قسم في التقرير مستقل: تعطل قسم (جدول غير موجود مثلًا) لا يوقف بقية التقرير.
"""
from __future__ import annotations

import time
import traceback
from datetime import date, datetime, timedelta

from db import execute, fetchall, fetchone

WEEKDAYS = ("الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد")  # weekday() 0..6
LAST_KEY = "scheduled_report_last_key"


def period_for(frequency, today):
    """(البداية، النهاية بدون احتساب، المفتاح، الوصف) للفترة التي يغطيها تقرير اليوم."""
    if frequency == "monthly":
        end = today.replace(day=1)
        start = (end - timedelta(days=1)).replace(day=1)
        return start, end, f"monthly:{start.isoformat()}", f"شهر {start.month}/{start.year}"
    end = today
    start = today - timedelta(days=7)
    return start, end, f"weekly:{start.isoformat()}", f"الأسبوع من {start.isoformat()} إلى {(end - timedelta(days=1)).isoformat()}"


def is_due(cfg, now):
    """هل حان وقت التقرير الآن؟ يرجع (due, period) — period فارغ إن لم يحن."""
    if str(cfg.get("scheduled_report_enabled") or "0") != "1":
        return False, None
    try:
        hour = max(0, min(23, int(cfg.get("scheduled_report_hour") or 8)))
    except ValueError:
        hour = 8
    if now.hour < hour:
        return False, None
    frequency = "monthly" if cfg.get("scheduled_report_frequency") == "monthly" else "weekly"
    today = now.date()
    if frequency == "monthly":
        if today.day != 1:
            return False, None
    else:
        try:
            weekday = max(0, min(6, int(cfg.get("scheduled_report_weekday") or 6)))
        except ValueError:
            weekday = 6
        if today.weekday() != weekday:
            return False, None
    period = period_for(frequency, today)
    if period[2] == (cfg.get(LAST_KEY) or ""):
        return False, None
    return True, period


def _section(fn):
    try:
        return fn()
    except Exception:
        traceback.print_exc()
        return None


def _count(sql, params=()):
    row = fetchone(sql, params) or {}
    return int(row.get("c") or 0)


def collect(start, end, today=None):
    """يجمع أرقام الفترة [start, end) وحالة اليوم."""
    from ds import revenue as rev, sla, surveys  # داخل الدالة: تحتاج سياق التطبيق (app context)
    today = today or date.today()
    data = {"start": start, "end": end, "today": today}

    def subscriptions():
        return {
            "active": _count("""SELECT COUNT(*) AS c FROM dbo.Subscriptions
                                WHERE ISNULL(SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (EndDate IS NULL OR EndDate>=?)""",
                             (today,)),
            "expiring": fetchall("""
                SELECT TOP 20 s.Id AS id,c.CompanyName AS company_name,s.Product AS product,s.EndDate AS end_date,
                       s.Price AS price,s.BillingCycle AS billing_cycle,c.AccountOwner AS owner
                FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId
                WHERE ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND s.EndDate BETWEEN ? AND ?
                ORDER BY s.EndDate
            """, (today, today + timedelta(days=30))),
            "expired": fetchall("""
                SELECT TOP 20 s.Id AS id,c.CompanyName AS company_name,s.Product AS product,s.EndDate AS end_date
                FROM dbo.Subscriptions s INNER JOIN dbo.Clients c ON c.Id=s.ClientId
                WHERE s.EndDate >= ? AND s.EndDate < ? AND s.EndDate < ?
                ORDER BY s.EndDate
            """, (start, end, today)),
            "new_clients": _count("SELECT COUNT(*) AS c FROM dbo.Clients WHERE CreatedAt >= ? AND CreatedAt < ?", (start, end)),
        }

    def revenue():
        summary = rev.revenue_summary(today)
        row = fetchone("""
            SELECT COUNT(*) AS n, COALESCE(SUM(Amount),0) AS total FROM dbo.Invoices
            WHERE COALESCE(IssuedAt,CreatedAt) >= ? AND COALESCE(IssuedAt,CreatedAt) < ?
        """, (start, end)) or {}
        return {"mrr": summary.get("mrr_label"), "arr": summary.get("arr_label"),
                "at_risk_30": (summary.get("at_risk_labels") or {}).get(30),
                "invoices": int(row.get("n") or 0), "collected": float(row.get("total") or 0)}

    def sales():
        quotes = fetchone("""
            SELECT SUM(CASE WHEN LastSentAt >= ? AND LastSentAt < ? THEN 1 ELSE 0 END) AS sent,
                   SUM(CASE WHEN Status=N'مقبول' AND ResponseAt >= ? AND ResponseAt < ? THEN 1 ELSE 0 END) AS accepted,
                   SUM(CASE WHEN Status=N'مقبول' AND ResponseAt >= ? AND ResponseAt < ? THEN Total ELSE 0 END) AS accepted_value
            FROM dbo.Quotations
        """, (start, end, start, end, start, end)) or {}
        return {
            "new_leads": _count("SELECT COUNT(*) AS c FROM dbo.Leads WHERE CreatedAt >= ? AND CreatedAt < ?", (start, end)),
            "converted_leads": _count("SELECT COUNT(*) AS c FROM dbo.Leads WHERE ConvertedAt >= ? AND ConvertedAt < ?",
                                      (start, end)),
            "quotes_sent": int(quotes.get("sent") or 0), "quotes_accepted": int(quotes.get("accepted") or 0),
            "accepted_value": float(quotes.get("accepted_value") or 0),
        }

    def support():
        rows = fetchall("""
            SELECT t.Priority AS priority,t.Status AS status,t.OpenedAt AS opened_dt,t.ClosedAt AS closed_dt,
                   t.FirstResponseAt AS first_response_at,t.ResponseDueAt AS response_due_at,t.ResolveDueAt AS resolve_due_at
            FROM dbo.SupportTickets t
            WHERE (t.OpenedAt >= ? AND t.OpenedAt < ?) OR t.Status=N'مفتوح'
        """, (start, end))
        from ds.settings_store import get_setting
        tgt = sla.targets(get_setting)
        for t in rows:
            sla.annotate(t, tgt)
        in_period = [t for t in rows if t.get("opened_dt") and start <= t["opened_dt"].date() < end]
        rep = sla.report(in_period)["totals"]
        open_now = [t for t in rows if t.get("status") == "مفتوح"]
        return {"opened": len(in_period), "closed": sum(1 for t in in_period if t.get("closed_dt")),
                "open_now": len(open_now), "breached_now": sum(1 for t in open_now if t.get("sla_state") == "breached"),
                "response_pct": rep.get("response_pct"), "resolve_pct": rep.get("resolve_pct")}

    def satisfaction():
        rows = fetchall("""SELECT Kind AS kind, Score AS score FROM dbo.CustomerSurveys
                           WHERE SentAt >= ? AND SentAt < ?""", (start, end))
        return surveys.summarize(rows)

    data["subscriptions"] = _section(subscriptions)
    data["revenue"] = _section(revenue)
    data["sales"] = _section(sales)
    data["support"] = _section(support)
    data["satisfaction"] = _section(satisfaction)
    return data


def recipients(cfg):
    raw = (cfg.get("scheduled_report_recipients") or "").replace("؛", ",").replace("،", ",").replace(";", ",").replace("\n", ",")
    return [r.strip() for r in raw.split(",") if "@" in r.strip()][:20]


def render(data, cfg, title):
    from flask import render_template
    return render_template("email_report.html", d=data, title=title, cfg=cfg)


def text_version(data, title):
    lines = [title, ""]
    subs, revn, sales, sup = (data.get(k) or {} for k in ("subscriptions", "revenue", "sales", "support"))
    if subs:
        lines.append(f"الاشتراكات النشطة: {subs.get('active')} | تنتهي خلال 30 يوم: {len(subs.get('expiring') or [])}"
                     f" | انتهت في الفترة: {len(subs.get('expired') or [])}")
    if revn:
        lines.append(f"MRR: {revn.get('mrr')} | المحصّل في الفترة: {revn.get('collected'):,.2f} ر.س ({revn.get('invoices')} فاتورة)")
    if sales:
        lines.append(f"فرص جديدة: {sales.get('new_leads')} | عروض مرسلة: {sales.get('quotes_sent')} | عروض مقبولة: {sales.get('quotes_accepted')}")
    if sup:
        lines.append(f"طلبات دعم جديدة: {sup.get('opened')} | مفتوحة الآن: {sup.get('open_now')} | متجاوزة SLA: {sup.get('breached_now')}")
    return "\n".join(lines)


def send(cfg, period, to=None):
    """يجمع التقرير ويرسله. يرجع (ok, رسالة)."""
    start, end, _key, label = period
    to = to or recipients(cfg)
    if not to:
        return False, "لا يوجد بريد مستلم للتقرير الدوري."
    data = collect(start, end)
    title = f"التقرير الدوري — {label}"
    html = render(data, cfg, title)
    import notification_service as ns
    session = ns.SmtpSession(ns._settings())
    errors = []
    try:
        for recipient in to:
            ok, info = session.send(recipient, title, text_version(data, title), html=html)
            if not ok:
                errors.append(f"{recipient}: {info}")
    finally:
        session.close()
    if len(errors) == len(to):
        return False, "; ".join(errors)
    return True, f"أُرسل التقرير إلى {len(to) - len(errors)} مستلم."


def _settings():
    from ds.settings_store import system_settings
    return dict(system_settings())


def _save_last_key(key):
    execute("""
        MERGE dbo.AppSettings AS target
        USING (SELECT ? AS SettingKey, ? AS SettingValue) AS source
        ON target.SettingKey=source.SettingKey
        WHEN MATCHED THEN UPDATE SET SettingValue=source.SettingValue,UpdatedAt=SYSDATETIME()
        WHEN NOT MATCHED THEN INSERT(SettingKey,SettingValue) VALUES(source.SettingKey,source.SettingValue);
    """, (LAST_KEY, key))


def run_once(now=None):
    from ds.web import app
    # الخيط الخلفي بلا طلب HTTP: القالب ومعالجات السياق (context processors) تحتاج سياق طلب
    with app.test_request_context("/"):
        cfg = _settings()
        due, period = is_due(cfg, now or datetime.now())
        if not due:
            return {"sent": False, "message": "ليس موعد التقرير."}
        ok, message = send(cfg, period)
        if ok:
            _save_last_key(period[2])
        return {"sent": ok, "message": message}


def scheduler_loop():
    time.sleep(360)
    while True:
        try:
            run_once()
        except Exception as exc:  # pragma: no cover - حماية الحلقة
            print(f"[Scheduled report] {type(exc).__name__}: {exc}", flush=True)
        time.sleep(20 * 60)
