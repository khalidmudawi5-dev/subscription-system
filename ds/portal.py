"""بوابة العملاء: دخول بدون كلمة مرور عبر رابط لمرة واحدة يُرسل لبريد العميل المسجّل.

- الرابط صالح 30 دقيقة ولمرة واحدة، ويُحفظ هاش SHA-256 فقط (وليس الرمز نفسه)، مثل استعادة كلمة المرور.
- البريد يجب أن يكون بريد العميل أو إحدى جهات الاتصال المسجلة له.
- جلسة البوابة منفصلة عن جلسة موظفي النظام (مفاتيح portal_* في الجلسة) ومدتها 12 ساعة.
"""
import hashlib
import secrets
import time

from db import execute, fetchall, fetchone

TOKEN_MINUTES = 30
SESSION_HOURS = 12
MAX_CLIENTS_PER_EMAIL = 5


def hash_token(token):
    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def normalize_email(email):
    email = (email or "").strip().lower()
    return email if 3 <= len(email) <= 320 and "@" in email and " " not in email else ""


def clients_for_email(email):
    """العملاء المرتبطون بهذا البريد (بريد العميل نفسه أو جهة اتصال مسجلة)."""
    email = normalize_email(email)
    if not email:
        return []
    return fetchall(f"""
        SELECT DISTINCT TOP {MAX_CLIENTS_PER_EMAIL} c.Id AS id,c.CompanyName AS company_name
        FROM dbo.Clients c
        LEFT JOIN dbo.ClientContacts cc ON cc.ClientId=c.Id
        WHERE LOWER(LTRIM(RTRIM(c.Email)))=? OR LOWER(LTRIM(RTRIM(cc.Email)))=?
        ORDER BY c.CompanyName
    """, (email, email))


def create_login_token(client_id, email, ip=None):
    token = secrets.token_urlsafe(32)
    execute("""
        INSERT INTO dbo.PortalLoginTokens(ClientId,Email,TokenHash,ExpiresAt,RequestIp)
        VALUES(?,?,?,DATEADD(MINUTE, ?, SYSDATETIME()),?)
    """, (client_id, normalize_email(email), hash_token(token), TOKEN_MINUTES, (ip or "")[:64] or None))
    return token


def consume_login_token(token):
    """يتحقق من الرمز ويعلّمه مستخدمًا. يرجع {client_id, email, company_name} أو None."""
    if not token or len(token) > 200:
        return None
    row = fetchone("""
        SELECT t.Id AS id,t.ClientId AS client_id,t.Email AS email,c.CompanyName AS company_name
        FROM dbo.PortalLoginTokens t INNER JOIN dbo.Clients c ON c.Id=t.ClientId
        WHERE t.TokenHash=? AND t.UsedAt IS NULL AND t.ExpiresAt > SYSDATETIME()
    """, (hash_token(token),))
    if not row:
        return None
    # الشرط UsedAt IS NULL في التحديث يمنع استخدام نفس الرابط مرتين حتى لو وصل طلبان معًا
    used = execute("UPDATE dbo.PortalLoginTokens SET UsedAt=SYSDATETIME() WHERE Id=? AND UsedAt IS NULL", (row["id"],))
    if used == 0:
        return None
    return row


def session_valid(sess, now=None):
    since = sess.get("portal_since")
    if not sess.get("portal_client_id") or not since:
        return False
    return (now or time.time()) - float(since) < SESSION_HOURS * 3600


def start_session(sess, row):
    for key in [k for k in sess.keys() if k.startswith("portal_")]:
        sess.pop(key, None)
    sess["portal_client_id"] = int(row["client_id"])
    sess["portal_email"] = row["email"]
    sess["portal_company"] = row["company_name"]
    sess["portal_since"] = time.time()


def end_session(sess):
    for key in [k for k in sess.keys() if k.startswith("portal_")]:
        sess.pop(key, None)


def overview(client_id):
    """كل ما يظهر للعميل في البوابة — بيانات هذا العميل فقط."""
    client = fetchone("""
        SELECT Id AS id,CompanyName AS company_name,CompanyNameEn AS company_name_en,Email AS email,Mobile AS mobile,
               CommercialRegistration AS cr,VatNumber AS vat,Subdomain AS subdomain
        FROM dbo.Clients WHERE Id=?
    """, (client_id,))
    if not client:
        return None
    subscriptions = fetchall("""
        SELECT s.Id AS id,s.Product AS product,s.Plan AS plan,s.StartDate AS start_date,s.EndDate AS end_date,
               s.SourceStatus AS source_status
        FROM dbo.Subscriptions s WHERE s.ClientId=?
        ORDER BY CASE WHEN s.EndDate IS NULL THEN 1 ELSE 0 END, s.EndDate DESC
    """, (client_id,))
    invoices = fetchall("""
        SELECT TOP 50 i.Id AS id,i.InvoiceNumber AS invoice_number,i.Amount AS amount,i.Currency AS currency,
               COALESCE(i.IssuedAt,i.CreatedAt) AS issued_at
        FROM dbo.Invoices i WHERE i.ClientId=? ORDER BY COALESCE(i.IssuedAt,i.CreatedAt) DESC
    """, (client_id,))
    quotes = fetchall("""
        SELECT TOP 20 q.Id AS id,q.QuoteNumber AS quote_number,q.Product AS product,q.PackageName AS package_name,
               q.Total AS total,q.QuoteDate AS quote_date,q.ValidUntil AS valid_until,q.Status AS status,
               q.PublicToken AS public_token
        FROM dbo.Quotations q
        WHERE q.ClientId=? AND q.PublicToken IS NOT NULL AND q.LastSentAt IS NOT NULL
        ORDER BY q.QuoteDate DESC
    """, (client_id,))
    tickets = fetchall("""
        SELECT TOP 50 t.Id AS id,t.Subject AS subject,t.Priority AS priority,t.Status AS status,
               t.OpenedAt AS opened_at,t.ClosedAt AS closed_at,t.FirstResponseAt AS first_response_at
        FROM dbo.SupportTickets t WHERE t.ClientId=? ORDER BY t.OpenedAt DESC
    """, (client_id,))
    contracts = fetchall("""
        SELECT TOP 10 sc.StartDate AS start_date,sc.EndDate AS end_date,sc.Status AS status
        FROM dbo.SupportContracts sc WHERE sc.ClientId=? ORDER BY sc.EndDate DESC
    """, (client_id,))
    return {"client": client, "subscriptions": subscriptions, "invoices": invoices, "quotes": quotes,
            "tickets": tickets, "contracts": contracts}


def invoice_belongs(invoice_id, client_id):
    row = fetchone("SELECT ClientId AS client_id FROM dbo.Invoices WHERE Id=?", (invoice_id,))
    return bool(row) and int(row["client_id"]) == int(client_id)
