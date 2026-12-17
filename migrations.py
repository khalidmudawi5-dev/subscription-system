"""تغييرات قاعدة البيانات المرقّمة (Migrations) لنظام DS.

لماذا؟ db.init_schema() دفعة SQL واحدة كبيرة تُنفَّذ كاملة مع كل تشغيل، ولا يُعرف منها أي
تغيير طُبّق ومتى، ولا يمكن داخلها الإشارة لعمود أُضيف في نفس الدفعة. من الإصدار 7.11:

- كل تغيير جديد على الجداول يُضاف هنا كعنصر جديد في MIGRATIONS (رقم تسلسلي + وصف + SQL).
- يُنفَّذ كل تغيير مرة واحدة فقط، في دفعة مستقلة، داخل transaction، ويُسجَّل في dbo.SchemaMigrations.
- SQL كل تغيير مكتوب بطريقة آمنة للتكرار (IF COL_LENGTH ... IS NULL) لأمان إضافي.
- لا تعدّل تغييرًا طُبّق سابقًا: أضف تغييرًا جديدًا برقم أكبر.
- init_schema() يبقى كما هو (الأساس) — هذا الملف لا يغيّر أي شيء قديم.

صفحة «معلومات قاعدة البيانات» تعرض التغييرات المطبّقة.
"""
from __future__ import annotations

from db import connect

# (المعرّف، الوصف، [دفعات SQL]) — المعرّف يبدأ برقم تسلسلي حتى يكون الترتيب واضحًا.
MIGRATIONS = [
    ("0001_invoice_vat_breakdown", "الفاتورة الضريبية: تفصيل الضريبة ونوع الفاتورة (ZATCA المرحلة الأولى)", ["""
IF COL_LENGTH('dbo.Invoices','SubtotalAmount') IS NULL
    ALTER TABLE dbo.Invoices ADD SubtotalAmount DECIMAL(12,2) NULL;
IF COL_LENGTH('dbo.Invoices','VatRate') IS NULL
    ALTER TABLE dbo.Invoices ADD VatRate DECIMAL(5,2) NULL;
IF COL_LENGTH('dbo.Invoices','VatAmount') IS NULL
    ALTER TABLE dbo.Invoices ADD VatAmount DECIMAL(12,2) NULL;
IF COL_LENGTH('dbo.Invoices','InvoiceType') IS NULL
    ALTER TABLE dbo.Invoices ADD InvoiceType NVARCHAR(20) NULL;
IF COL_LENGTH('dbo.Invoices','Description') IS NULL
    ALTER TABLE dbo.Invoices ADD Description NVARCHAR(400) NULL;
"""]),
    ("0002_subscription_pricing", "تسعير الاشتراكات: السعر قبل الضريبة ودورة الفوترة (MRR)", ["""
IF COL_LENGTH('dbo.Subscriptions','Price') IS NULL
    ALTER TABLE dbo.Subscriptions ADD Price DECIMAL(12,2) NULL;
IF COL_LENGTH('dbo.Subscriptions','BillingCycle') IS NULL
    ALTER TABLE dbo.Subscriptions ADD BillingCycle NVARCHAR(20) NULL;
"""]),
    ("0003_quote_renewal_link", "مسار التجديد: ربط عرض السعر بالاشتراك الذي يجدده", ["""
IF COL_LENGTH('dbo.Quotations','RenewalOfSubscriptionId') IS NULL
    ALTER TABLE dbo.Quotations ADD RenewalOfSubscriptionId INT NULL;
""", """
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_Quotations_RenewalOf' AND object_id=OBJECT_ID('dbo.Quotations'))
    CREATE INDEX IX_Quotations_RenewalOf ON dbo.Quotations(RenewalOfSubscriptionId) WHERE RenewalOfSubscriptionId IS NOT NULL;
"""]),
    ("0004_users_totp", "التحقق الثنائي: مفتاح TOTP (مشفّر) وحالة التفعيل لكل مستخدم", ["""
IF COL_LENGTH('dbo.Users','TotpSecret') IS NULL
    ALTER TABLE dbo.Users ADD TotpSecret NVARCHAR(400) NULL;
IF COL_LENGTH('dbo.Users','TotpEnabled') IS NULL
    ALTER TABLE dbo.Users ADD TotpEnabled BIT NOT NULL CONSTRAINT DF_Users_TotpEnabled DEFAULT 0;
"""]),
    ("0005_invoice_odoo_sync", "إرسال الفواتير لمحاسبة Odoo: رقم الفاتورة في Odoo وحالة الإرسال", ["""
IF COL_LENGTH('dbo.Invoices','OdooMoveId') IS NULL
    ALTER TABLE dbo.Invoices ADD OdooMoveId INT NULL;
IF COL_LENGTH('dbo.Invoices','OdooSyncedAt') IS NULL
    ALTER TABLE dbo.Invoices ADD OdooSyncedAt DATETIME2 NULL;
IF COL_LENGTH('dbo.Invoices','OdooSyncError') IS NULL
    ALTER TABLE dbo.Invoices ADD OdooSyncError NVARCHAR(500) NULL;
"""]),
    ("0006_support_ticket_sla", "SLA لتذاكر الدعم: وقت أول رد ومواعيد الاستحقاق وتنبيه التجاوز", ["""
IF COL_LENGTH('dbo.SupportTickets','FirstResponseAt') IS NULL
    ALTER TABLE dbo.SupportTickets ADD FirstResponseAt DATETIME2 NULL;
IF COL_LENGTH('dbo.SupportTickets','ResponseDueAt') IS NULL
    ALTER TABLE dbo.SupportTickets ADD ResponseDueAt DATETIME2 NULL;
IF COL_LENGTH('dbo.SupportTickets','ResolveDueAt') IS NULL
    ALTER TABLE dbo.SupportTickets ADD ResolveDueAt DATETIME2 NULL;
IF COL_LENGTH('dbo.SupportTickets','SlaAlertedAt') IS NULL
    ALTER TABLE dbo.SupportTickets ADD SlaAlertedAt DATETIME2 NULL;
""", """
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_SupportTickets_SlaDue' AND object_id=OBJECT_ID('dbo.SupportTickets'))
    CREATE INDEX IX_SupportTickets_SlaDue ON dbo.SupportTickets(Status,ResolveDueAt);
"""]),
    ("0007_support_contract_reminders", "تذكير العملاء بقرب انتهاء الدعم الفني: سجل الإرسال وآخر تذكير", ["""
IF COL_LENGTH('dbo.SupportContracts','LastReminderAt') IS NULL
    ALTER TABLE dbo.SupportContracts ADD LastReminderAt DATETIME2 NULL;
IF COL_LENGTH('dbo.SupportContracts','LastReminderChannel') IS NULL
    ALTER TABLE dbo.SupportContracts ADD LastReminderChannel NVARCHAR(120) NULL;
IF OBJECT_ID('dbo.SupportReminderLog','U') IS NULL
BEGIN
    CREATE TABLE dbo.SupportReminderLog(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        DispatchKey NVARCHAR(260) NOT NULL,
        ContractId INT NOT NULL,
        ClientId INT NOT NULL,
        Channel NVARCHAR(40) NOT NULL,
        TriggerType NVARCHAR(40) NOT NULL,
        EndDate DATE NULL,
        DaysBefore INT NULL,
        Recipient NVARCHAR(500) NULL,
        Status NVARCHAR(40) NOT NULL,
        ProviderResponse NVARCHAR(2000) NULL,
        AttemptCount INT NOT NULL CONSTRAINT DF_SupportReminderLog_AttemptCount DEFAULT 1,
        LastAttemptAt DATETIME2 NOT NULL CONSTRAINT DF_SupportReminderLog_LastAttemptAt DEFAULT SYSDATETIME(),
        SentAt DATETIME2 NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_SupportReminderLog_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT UX_SupportReminderLog_DispatchKey UNIQUE(DispatchKey),
        CONSTRAINT FK_SupportReminderLog_Contracts FOREIGN KEY(ContractId) REFERENCES dbo.SupportContracts(Id),
        CONSTRAINT FK_SupportReminderLog_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
    CREATE INDEX IX_SupportReminderLog_Contract ON dbo.SupportReminderLog(ContractId,CreatedAt DESC);
END;
"""]),
    ("0008_customer_surveys", "قياس رضا العملاء: استبيانات CSAT بعد الدعم و NPS", ["""
IF OBJECT_ID('dbo.CustomerSurveys','U') IS NULL
BEGIN
    CREATE TABLE dbo.CustomerSurveys(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        Token NVARCHAR(64) NOT NULL,
        Kind NVARCHAR(10) NOT NULL,
        ClientId INT NOT NULL,
        TicketId INT NULL,
        Recipient NVARCHAR(320) NULL,
        Score INT NULL,
        Comment NVARCHAR(1000) NULL,
        SentAt DATETIME2 NULL,
        RespondedAt DATETIME2 NULL,
        CreatedBy INT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_CustomerSurveys_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT UX_CustomerSurveys_Token UNIQUE(Token),
        CONSTRAINT FK_CustomerSurveys_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id),
        CONSTRAINT FK_CustomerSurveys_Tickets FOREIGN KEY(TicketId) REFERENCES dbo.SupportTickets(Id)
    );
    CREATE INDEX IX_CustomerSurveys_SentAt ON dbo.CustomerSurveys(SentAt DESC) INCLUDE(Kind,Score);
    CREATE INDEX IX_CustomerSurveys_Ticket ON dbo.CustomerSurveys(TicketId) WHERE TicketId IS NOT NULL;
END;
"""]),
    ("0009_customer_portal", "بوابة العملاء: روابط دخول لمرة واحدة بالبريد، ومصدر طلب الدعم", ["""
IF OBJECT_ID('dbo.PortalLoginTokens','U') IS NULL
BEGIN
    CREATE TABLE dbo.PortalLoginTokens(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        Email NVARCHAR(320) NOT NULL,
        TokenHash CHAR(64) NOT NULL,
        ExpiresAt DATETIME2 NOT NULL,
        UsedAt DATETIME2 NULL,
        RequestIp NVARCHAR(64) NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_PortalLoginTokens_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT UX_PortalLoginTokens_Hash UNIQUE(TokenHash),
        CONSTRAINT FK_PortalLoginTokens_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
END;
IF COL_LENGTH('dbo.SupportTickets','Channel') IS NULL
    ALTER TABLE dbo.SupportTickets ADD Channel NVARCHAR(40) NULL;
"""]),
]

_TRACKING_TABLE = """
IF OBJECT_ID('dbo.SchemaMigrations','U') IS NULL
BEGIN
    CREATE TABLE dbo.SchemaMigrations(
        Id NVARCHAR(100) NOT NULL PRIMARY KEY,
        Description NVARCHAR(400) NULL,
        AppliedAt DATETIME2 NOT NULL CONSTRAINT DF_SchemaMigrations_AppliedAt DEFAULT SYSDATETIME()
    );
END;
"""


def _validate():
    ids = [m[0] for m in MIGRATIONS]
    if len(ids) != len(set(ids)):
        raise RuntimeError("Duplicate migration id in migrations.MIGRATIONS")
    if ids != sorted(ids):
        raise RuntimeError("migrations.MIGRATIONS must be ordered by id")


def apply_migrations(log=print):
    """يطبّق التغييرات التي لم تُطبّق بعد، بالترتيب. يرجع قائمة المعرّفات التي طُبّقت الآن."""
    _validate()
    applied_now = []
    with connect() as con:
        cur = con.cursor()
        cur.execute(_TRACKING_TABLE)
        con.commit()
        cur.execute("SELECT Id FROM dbo.SchemaMigrations")
        done = {row[0] for row in cur.fetchall()}
        for mig_id, description, batches in MIGRATIONS:
            if mig_id in done:
                continue
            try:
                for batch in batches:
                    cur.execute(batch)
                cur.execute("INSERT INTO dbo.SchemaMigrations(Id, Description) VALUES(?, ?)", (mig_id, description))
                con.commit()
            except Exception as exc:
                con.rollback()
                raise RuntimeError(f"Migration {mig_id} failed: {exc}") from exc
            applied_now.append(mig_id)
            if log:
                log(f"Applied database migration {mig_id}: {description}")
    return applied_now


def applied_migrations(fetchall):
    """للعرض في صفحة معلومات قاعدة البيانات (fetchall من الصفحة نفسها)."""
    try:
        rows = list(fetchall("SELECT Id AS id, Description AS description, AppliedAt AS applied_at "
                        "FROM dbo.SchemaMigrations ORDER BY Id"))
    except Exception:
        rows = []
    known = {m[0] for m in MIGRATIONS}
    applied = {r["id"] for r in rows}
    pending = [{"id": m[0], "description": m[1]} for m in MIGRATIONS if m[0] not in applied]
    return {"applied": rows, "pending": pending, "unknown": sorted(applied - known)}
