"""قياس رضا العملاء: CSAT بعد إغلاق طلب الدعم، و NPS لكل عميل.

- كل استبيان له رابط عام برمز عشوائي (/s/<token>) يفتحه العميل بدون تسجيل دخول، ويُجاب مرة واحدة.
- CSAT: من 1 إلى 5 (راضٍ = 4 أو 5). NPS: من 0 إلى 10 (مروّج 9–10، محايد 7–8، منتقد 0–6).
- NPS = نسبة المروّجين − نسبة المنتقدين (من −100 إلى +100).
"""
import secrets
from datetime import datetime, timedelta

from db import execute, fetchall, fetchone
from ds.settings_store import get_setting

KINDS = {
    "csat": {"label": "رضا العميل عن طلب الدعم (CSAT)", "min": 1, "max": 5},
    "nps": {"label": "احتمال التوصية بنا (NPS)", "min": 0, "max": 10},
}


def valid_days():
    try:
        return max(1, min(365, int(get_setting("survey_valid_days", "30") or 30)))
    except (TypeError, ValueError):
        return 30


def create(kind, client_id, recipient, ticket_id=None, created_by=None):
    if kind not in KINDS:
        raise ValueError("unknown survey kind")
    token = secrets.token_urlsafe(24)
    execute("""
        INSERT INTO dbo.CustomerSurveys(Token,Kind,ClientId,TicketId,Recipient,CreatedBy,SentAt)
        VALUES(?,?,?,?,?,?,SYSDATETIME())
    """, (token, kind, client_id, ticket_id, recipient or None, created_by))
    return token


def by_token(token):
    token = str(token or "")
    if not 16 <= len(token) <= 64:
        return None
    return fetchone("""
        SELECT s.Id AS id,s.Token AS token,s.Kind AS kind,s.ClientId AS client_id,s.TicketId AS ticket_id,
               s.Score AS score,s.Comment AS comment,s.SentAt AS sent_at,s.RespondedAt AS responded_at,
               c.CompanyName AS company_name,t.Subject AS ticket_subject
        FROM dbo.CustomerSurveys s
        INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        LEFT JOIN dbo.SupportTickets t ON t.Id=s.TicketId
        WHERE s.Token=?
    """, (token,))


def state(row, now=None):
    """open / answered / expired"""
    if not row:
        return "missing"
    if row.get("responded_at") or row.get("score") is not None:
        return "answered"
    sent = row.get("sent_at")
    if isinstance(sent, datetime) and (now or datetime.now()) - sent > timedelta(days=valid_days()):
        return "expired"
    return "open"


def parse_score(kind, value):
    spec = KINDS.get(kind)
    text = str(value if value is not None else "").strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    if not spec or not text.isdigit():
        return None
    score = int(text)
    return score if spec["min"] <= score <= spec["max"] else None


def record(row, score, comment):
    """يحفظ الإجابة مرة واحدة فقط (الشرط Score IS NULL يمنع الكتابة فوق إجابة سابقة)."""
    execute("""
        UPDATE dbo.CustomerSurveys SET Score=?,Comment=?,RespondedAt=SYSDATETIME()
        WHERE Id=? AND Score IS NULL
    """, (score, (comment or "").strip()[:1000] or None, row["id"]))


def nps_score(scores):
    scores = [s for s in scores if s is not None]
    if not scores:
        return None
    promoters = sum(1 for s in scores if s >= 9)
    detractors = sum(1 for s in scores if s <= 6)
    return round(100.0 * (promoters - detractors) / len(scores))


def summarize(rows):
    """rows: [{kind, score, responded_at}] → مؤشرات CSAT و NPS."""
    out = {}
    for kind in KINDS:
        group = [r for r in rows if r.get("kind") == kind]
        scores = [int(r["score"]) for r in group if r.get("score") is not None]
        item = {"sent": len(group), "answered": len(scores),
                "response_rate": round(100.0 * len(scores) / len(group)) if group else None}
        if kind == "csat":
            item["avg"] = round(sum(scores) / len(scores), 2) if scores else None
            item["satisfied_pct"] = round(100.0 * sum(1 for s in scores if s >= 4) / len(scores)) if scores else None
            item["distribution"] = {n: scores.count(n) for n in range(1, 6)}
        else:
            item["score"] = nps_score(scores)
            item["promoters"] = sum(1 for s in scores if s >= 9)
            item["passives"] = sum(1 for s in scores if 7 <= s <= 8)
            item["detractors"] = sum(1 for s in scores if s <= 6)
        out[kind] = item
    return out


def report(days=90):
    rows = fetchall("""
        SELECT TOP 5000 s.Id AS id,s.Kind AS kind,s.Score AS score,s.Comment AS comment,s.SentAt AS sent_at,
               s.RespondedAt AS responded_at,s.ClientId AS client_id,c.CompanyName AS company_name,
               t.Subject AS ticket_subject,t.Owner AS ticket_owner
        FROM dbo.CustomerSurveys s
        INNER JOIN dbo.Clients c ON c.Id=s.ClientId
        LEFT JOIN dbo.SupportTickets t ON t.Id=s.TicketId
        WHERE s.SentAt >= DATEADD(DAY, -?, SYSDATETIME())
        ORDER BY COALESCE(s.RespondedAt, s.SentAt) DESC
    """, (int(days),))
    return {"summary": summarize(rows), "responses": [r for r in rows if r.get("score") is not None][:200]}


def email_text(kind, company, link, ticket_subject=None):
    if kind == "csat":
        subject = "كيف كانت تجربتك مع الدعم الفني؟"
        intro = f"تم إغلاق طلب الدعم «{ticket_subject}». " if ticket_subject else "تم إغلاق طلب الدعم الخاص بكم. "
        body = (f"السلام عليكم {company}،\n{intro}يهمنا رأيكم: قيّموا تجربتكم من 1 إلى 5 خلال أقل من دقيقة:\n{link}\n\n"
                "شكرًا لكم.\nإدارة الحلول الرقمية ونجاح العملاء")
    else:
        subject = "سؤال واحد يهمنا: هل توصون بنا؟"
        body = (f"السلام عليكم {company}،\nمن 0 إلى 10، ما مدى احتمال أن توصوا بخدماتنا لشركة أخرى؟\n"
                f"إجابتكم تساعدنا على التحسين، وتأخذ أقل من دقيقة:\n{link}\n\nشكرًا لكم.\nإدارة الحلول الرقمية ونجاح العملاء")
    return subject, body


def send_email(kind, client_id, recipient, link_for, ticket_id=None, ticket_subject=None, company="", created_by=None):
    """ينشئ الاستبيان ويرسل الرابط بالبريد. link_for(token) يبني الرابط العام. يرجع (ok, رسالة)."""
    recipient = (recipient or "").strip()
    if "@" not in recipient:
        return False, "لا يوجد بريد إلكتروني للعميل."
    token = create(kind, client_id, recipient, ticket_id=ticket_id, created_by=created_by)
    import notification_service as ns
    session = ns.SmtpSession(ns._settings())
    try:
        subject, body = email_text(kind, company, link_for(token), ticket_subject)
        ok, info = session.send(recipient, subject, body)
    finally:
        session.close()
    if not ok:
        execute("DELETE FROM dbo.CustomerSurveys WHERE Token=? AND Score IS NULL", (token,))
        return False, f"تعذر إرسال الاستبيان: {info}"
    return True, f"تم إرسال الاستبيان إلى {recipient}."
