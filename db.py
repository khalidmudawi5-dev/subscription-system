import os
import re
import csv
import random
from pathlib import Path
from datetime import datetime

try:
    import pyodbc
except ImportError:
    pyodbc = None

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
SEED_PATH = DATA_DIR / "seed_clients.csv"
DB_NAME = os.getenv("SQL_DATABASE", "RASD_SUBSCRIPTIONS")
SQL_SERVER = os.getenv("SQL_SERVER", r"localhost,1433")
SQL_USER = os.getenv("SQL_USER", "").strip()
SQL_PASSWORD = os.getenv("SQL_PASSWORD", "").strip()


def _validate_db_name(name):
    if not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise ValueError("SQL_DATABASE must contain only letters, numbers, or underscores")
    return name


def choose_driver():
    requested = os.getenv("SQL_DRIVER", "").strip()
    if requested:
        return requested
    if pyodbc is None:
        return "ODBC Driver 18 for SQL Server"
    installed = pyodbc.drivers()
    preferred = [
        "ODBC Driver 18 for SQL Server",
        "ODBC Driver 17 for SQL Server",
        "SQL Server Native Client 11.0",
        "SQL Server",
    ]
    for d in preferred:
        if d in installed:
            return d
    return preferred[0]


def _yes_no(env_name, default):
    value = (os.getenv(env_name, default) or default).strip().lower()
    return "yes" if value in {"1", "yes", "true", "mandatory", "strict"} else "no"


def connection_string(database=None):
    database = database or DB_NAME
    driver = choose_driver()
    parts = [
        f"DRIVER={{{driver}}}",
        f"SERVER={SQL_SERVER}",
        f"DATABASE={database}",
        # SQL_ENCRYPT=yes إلزامي عند نقل القاعدة لسيرفر سحابي (OCI) أو أي اتصال عبر الشبكة.
        # SQL_TRUST_CERT=no عند وجود شهادة موثوقة على SQL Server (يتحقق من هوية السيرفر).
        f"Encrypt={_yes_no('SQL_ENCRYPT', 'no')}",
        f"TrustServerCertificate={_yes_no('SQL_TRUST_CERT', 'yes')}",
    ]
    if SQL_USER:
        parts += [f"UID={SQL_USER}", f"PWD={SQL_PASSWORD}"]
    else:
        parts += ["Trusted_Connection=yes"]
    return ";".join(parts) + ";"


def connect(database=None, autocommit=False):
    if pyodbc is None:
        raise RuntimeError("pyodbc is not installed. Run: pip install -r requirements.txt")
    return pyodbc.connect(connection_string(database), autocommit=autocommit, timeout=10)


def dict_row(cursor, row):
    if row is None:
        return None
    cols = [c[0] for c in cursor.description]
    return {cols[i]: row[i] for i in range(len(cols))}


def fetchone(sql, params=()):
    with connect() as con:
        cur = con.cursor()
        cur.execute(sql, params)
        return dict_row(cur, cur.fetchone())


def fetchall(sql, params=()):
    with connect() as con:
        cur = con.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall()
        cols = [c[0] for c in cur.description]
        return [{cols[i]: row[i] for i in range(len(cols))} for row in rows]


def execute(sql, params=()):
    with connect() as con:
        cur = con.cursor()
        cur.execute(sql, params)
        con.commit()
        return cur.rowcount


def execute_many(statements):
    """ينفّذ عدة عبارات SQL على اتصال واحد بدل فتح اتصال جديد لكل عبارة، ثم يُثبّت
    (commit) مرة واحدة في النهاية. كل عنصر في statements هو (sql, params).
    يستخدم لعمليات مثل حذف كل صلاحيات دور ثم إعادة إدراجها دفعة واحدة —
    استدعاء execute() داخل حلقة يفتح اتصالاً جديدًا بقاعدة البيانات في كل مرة،
    وهذا بطيء جدًا (ثوانٍ) عند وجود عشرات العبارات، بينما هذي الدالة تنفّذها
    كلها على نفس الاتصال خلال أجزاء من الثانية."""
    if not statements:
        return
    with connect() as con:
        cur = con.cursor()
        for sql, params in statements:
            cur.execute(sql, params)
        con.commit()


def create_database_if_needed():
    name = _validate_db_name(DB_NAME)
    with connect("master", autocommit=True) as con:
        cur = con.cursor()
        cur.execute("SELECT DB_ID(?)", (name,))
        if cur.fetchone()[0] is None:
            cur.execute(f"CREATE DATABASE [{name}]")


def init_schema():
    ddl = r"""
IF OBJECT_ID('dbo.Users','U') IS NULL
BEGIN
    CREATE TABLE dbo.Users(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        Name NVARCHAR(160) NOT NULL,
        Email NVARCHAR(320) NOT NULL UNIQUE,
        PasswordHash NVARCHAR(500) NOT NULL,
        Role NVARCHAR(30) NOT NULL CONSTRAINT DF_Users_Role DEFAULT N'staff',
        IsActive BIT NOT NULL CONSTRAINT DF_Users_IsActive DEFAULT 1,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Users_CreatedAt DEFAULT SYSDATETIME(),
        LastLogin DATETIME2 NULL
    );
END;

IF OBJECT_ID('dbo.Clients','U') IS NULL
BEGIN
    CREATE TABLE dbo.Clients(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        CompanyName NVARCHAR(300) NOT NULL,
        CompanyNameEn NVARCHAR(300) NULL,
        CommercialRegistration NVARCHAR(80) NULL,
        VatNumber NVARCHAR(80) NULL,
        Email NVARCHAR(320) NULL,
        Mobile NVARCHAR(80) NULL,
        Subdomain NVARCHAR(160) NULL,
        RegistrationDate DATE NULL,
        SourceOverallStatus NVARCHAR(80) NULL,
        DeletedFlag NVARCHAR(80) NULL,
        IdentityUsers INT NOT NULL CONSTRAINT DF_Clients_IdentityUsers DEFAULT 0,
        EmployeeCount INT NOT NULL CONSTRAINT DF_Clients_EmployeeCount DEFAULT 0,
        AccountOwner NVARCHAR(160) NULL,
        CustomerType NVARCHAR(30) NOT NULL CONSTRAINT DF_Clients_CustomerType DEFAULT N'RASD',
        RecentLoginBy NVARCHAR(200) NULL,
        LastLogin DATE NULL,
        Notes NVARCHAR(MAX) NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Clients_CreatedAt DEFAULT SYSDATETIME()
    );
    CREATE INDEX IX_Clients_CompanyName ON dbo.Clients(CompanyName);
    CREATE INDEX IX_Clients_Email ON dbo.Clients(Email);
    CREATE INDEX IX_Clients_CR ON dbo.Clients(CommercialRegistration);
END;

IF COL_LENGTH('dbo.Clients','CustomerType') IS NULL
BEGIN
    ALTER TABLE dbo.Clients ADD CustomerType NVARCHAR(30) NOT NULL
        CONSTRAINT DF_Clients_CustomerType_Migrated DEFAULT N'RASD' WITH VALUES;
END;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_Clients_CustomerType' AND object_id=OBJECT_ID('dbo.Clients'))
BEGIN
    CREATE INDEX IX_Clients_CustomerType ON dbo.Clients(CustomerType);
END;

IF OBJECT_ID('dbo.Subscriptions','U') IS NULL
BEGIN
    CREATE TABLE dbo.Subscriptions(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        Product NVARCHAR(120) NOT NULL,
        PlanName NVARCHAR(160) NULL,
        SubscriptionType NVARCHAR(80) NULL,
        SourceStatus NVARCHAR(80) NULL,
        StartDate DATE NULL,
        EndDate DATE NULL,
        LastReminderAt DATETIME2 NULL,
        LastReminderChannel NVARCHAR(40) NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Subscriptions_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_Subscriptions_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
    CREATE INDEX IX_Subscriptions_ClientId ON dbo.Subscriptions(ClientId);
    CREATE INDEX IX_Subscriptions_EndDate ON dbo.Subscriptions(EndDate);
    CREATE INDEX IX_Subscriptions_Status ON dbo.Subscriptions(SourceStatus);
END;

IF OBJECT_ID('dbo.SupportContracts','U') IS NULL
BEGIN
    CREATE TABLE dbo.SupportContracts(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        StartDate DATE NULL,
        EndDate DATE NULL,
        Status NVARCHAR(80) NOT NULL CONSTRAINT DF_SupportContracts_Status DEFAULT N'نشط',
        Owner NVARCHAR(160) NULL,
        Notes NVARCHAR(MAX) NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_SupportContracts_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_SupportContracts_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
    CREATE INDEX IX_SupportContracts_EndDate ON dbo.SupportContracts(EndDate);
END;

IF OBJECT_ID('dbo.SupportTickets','U') IS NULL
BEGIN
    CREATE TABLE dbo.SupportTickets(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        Subject NVARCHAR(500) NOT NULL,
        Priority NVARCHAR(40) NOT NULL CONSTRAINT DF_SupportTickets_Priority DEFAULT N'متوسط',
        Status NVARCHAR(40) NOT NULL CONSTRAINT DF_SupportTickets_Status DEFAULT N'مفتوح',
        Owner NVARCHAR(160) NULL,
        Notes NVARCHAR(MAX) NULL,
        OpenedAt DATETIME2 NOT NULL CONSTRAINT DF_SupportTickets_OpenedAt DEFAULT SYSDATETIME(),
        ClosedAt DATETIME2 NULL,
        CONSTRAINT FK_SupportTickets_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
END;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_SupportContracts_ClientId' AND object_id=OBJECT_ID('dbo.SupportContracts'))
    CREATE INDEX IX_SupportContracts_ClientId ON dbo.SupportContracts(ClientId,EndDate);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_SupportTickets_ClientId' AND object_id=OBJECT_ID('dbo.SupportTickets'))
    CREATE INDEX IX_SupportTickets_ClientId ON dbo.SupportTickets(ClientId,Status,OpenedAt DESC);

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_Clients_AccountOwner' AND object_id=OBJECT_ID('dbo.Clients'))
    CREATE INDEX IX_Clients_AccountOwner ON dbo.Clients(AccountOwner);

IF OBJECT_ID('dbo.ClientAttachments','U') IS NULL
BEGIN
    CREATE TABLE dbo.ClientAttachments(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        OriginalFileName NVARCHAR(500) NOT NULL,
        StoredFileName NVARCHAR(260) NOT NULL,
        FileExtension NVARCHAR(20) NULL,
        MimeType NVARCHAR(160) NULL,
        FileSizeBytes BIGINT NOT NULL CONSTRAINT DF_ClientAttachments_Size DEFAULT 0,
        UploadedByUserId INT NULL,
        UploadedAt DATETIME2 NOT NULL CONSTRAINT DF_ClientAttachments_UploadedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_ClientAttachments_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id),
        CONSTRAINT FK_ClientAttachments_Users FOREIGN KEY(UploadedByUserId) REFERENCES dbo.Users(Id)
    );
    CREATE INDEX IX_ClientAttachments_ClientId ON dbo.ClientAttachments(ClientId,UploadedAt DESC);
END;

IF OBJECT_ID('dbo.AuditLogs','U') IS NULL
BEGIN
    CREATE TABLE dbo.AuditLogs(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        UserId INT NULL,
        ActionName NVARCHAR(160) NOT NULL,
        EntityName NVARCHAR(80) NULL,
        EntityId INT NULL,
        Details NVARCHAR(MAX) NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_AuditLogs_CreatedAt DEFAULT SYSDATETIME()
    );
END;

IF OBJECT_ID('dbo.AppSettings','U') IS NULL
BEGIN
    CREATE TABLE dbo.AppSettings(
        SettingKey NVARCHAR(120) PRIMARY KEY,
        SettingValue NVARCHAR(MAX) NULL,
        UpdatedAt DATETIME2 NOT NULL CONSTRAINT DF_AppSettings_UpdatedAt DEFAULT SYSDATETIME()
    );
END;


IF OBJECT_ID('dbo.ReminderDispatchLog','U') IS NULL
BEGIN
    CREATE TABLE dbo.ReminderDispatchLog(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        DispatchKey NVARCHAR(260) NOT NULL UNIQUE,
        SubscriptionId INT NOT NULL,
        ClientId INT NOT NULL,
        Channel NVARCHAR(40) NOT NULL,
        TriggerType NVARCHAR(40) NOT NULL,
        SubscriptionEndDate DATE NULL,
        DaysBefore INT NULL,
        Recipient NVARCHAR(500) NULL,
        Status NVARCHAR(40) NOT NULL,
        ProviderResponse NVARCHAR(MAX) NULL,
        AttemptCount INT NOT NULL CONSTRAINT DF_ReminderDispatchLog_AttemptCount DEFAULT 1,
        LastAttemptAt DATETIME2 NOT NULL CONSTRAINT DF_ReminderDispatchLog_LastAttemptAt DEFAULT SYSDATETIME(),
        SentAt DATETIME2 NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_ReminderDispatchLog_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_ReminderDispatchLog_Subscriptions FOREIGN KEY(SubscriptionId) REFERENCES dbo.Subscriptions(Id),
        CONSTRAINT FK_ReminderDispatchLog_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
    CREATE INDEX IX_ReminderDispatchLog_Subscription ON dbo.ReminderDispatchLog(SubscriptionId,CreatedAt DESC);
    CREATE INDEX IX_ReminderDispatchLog_Status ON dbo.ReminderDispatchLog(Status,CreatedAt DESC);
END;

IF OBJECT_ID('dbo.Invoices','U') IS NULL
BEGIN
    CREATE TABLE dbo.Invoices(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        SubscriptionId INT NULL,
        InvoiceNumber NVARCHAR(80) NOT NULL,
        Amount DECIMAL(12,2) NOT NULL CONSTRAINT DF_Invoices_Amount DEFAULT 0,
        Currency NVARCHAR(10) NOT NULL CONSTRAINT DF_Invoices_Currency DEFAULT N'SAR',
        PaymentReference NVARCHAR(200) NULL,
        Source NVARCHAR(60) NOT NULL CONSTRAINT DF_Invoices_Source DEFAULT N'يدوي',
        IssuedAt DATETIME2 NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Invoices_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_Invoices_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id),
        CONSTRAINT FK_Invoices_Subscriptions FOREIGN KEY(SubscriptionId) REFERENCES dbo.Subscriptions(Id)
    );
    CREATE INDEX IX_Invoices_ClientId ON dbo.Invoices(ClientId,CreatedAt DESC);
    CREATE UNIQUE INDEX UX_Invoices_InvoiceNumber ON dbo.Invoices(InvoiceNumber);
END;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_Invoices_PaymentReference' AND object_id=OBJECT_ID('dbo.Invoices'))
    CREATE INDEX IX_Invoices_PaymentReference ON dbo.Invoices(PaymentReference) WHERE PaymentReference IS NOT NULL;

-- الفوترة الإلكترونية (ZATCA المرحلة الأولى): تفصيل الضريبة ونوع الفاتورة.
-- أعمدة اختيارية: الفواتير القديمة تبقى كما هي وتُحسب ضريبتها عند العرض من الإعدادات.
-- تسعير الاشتراكات (لحساب الإيراد الشهري المتكرر MRR والإيراد المعرّض للخطر).
-- Price = قيمة الاشتراك قبل الضريبة لكل دورة فوترة؛ BillingCycle: monthly/quarterly/semiannual/annual.
IF COL_LENGTH('dbo.Subscriptions','Price') IS NULL
    ALTER TABLE dbo.Subscriptions ADD Price DECIMAL(12,2) NULL;
IF COL_LENGTH('dbo.Subscriptions','BillingCycle') IS NULL
    ALTER TABLE dbo.Subscriptions ADD BillingCycle NVARCHAR(20) NULL;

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

IF OBJECT_ID('dbo.Leads','U') IS NULL
BEGIN
    CREATE TABLE dbo.Leads(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        CompanyName NVARCHAR(300) NOT NULL,
        ContactName NVARCHAR(200) NULL,
        Email NVARCHAR(320) NULL,
        Mobile NVARCHAR(80) NULL,
        Interest NVARCHAR(160) NULL,
        Source NVARCHAR(60) NOT NULL CONSTRAINT DF_Leads_Source DEFAULT N'يدوي',
        SourceReference NVARCHAR(200) NULL,
        Status NVARCHAR(40) NOT NULL CONSTRAINT DF_Leads_Status DEFAULT N'جديدة',
        Owner NVARCHAR(160) NULL,
        Notes NVARCHAR(MAX) NULL,
        ConvertedClientId INT NULL,
        ConvertedAt DATETIME2 NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Leads_CreatedAt DEFAULT SYSDATETIME(),
        UpdatedAt DATETIME2 NULL,
        CONSTRAINT FK_Leads_Clients FOREIGN KEY(ConvertedClientId) REFERENCES dbo.Clients(Id)
    );
    CREATE INDEX IX_Leads_Status ON dbo.Leads(Status,CreatedAt DESC);
    CREATE INDEX IX_Leads_Source ON dbo.Leads(Source);
    CREATE INDEX IX_Leads_Owner ON dbo.Leads(Owner);
    CREATE UNIQUE INDEX UX_Leads_SourceReference ON dbo.Leads(SourceReference) WHERE SourceReference IS NOT NULL;
END;

IF OBJECT_ID('dbo.Cities','U') IS NULL
BEGIN
    CREATE TABLE dbo.Cities(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        Name NVARCHAR(120) NOT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Cities_CreatedAt DEFAULT SYSDATETIME()
    );
    CREATE UNIQUE INDEX UX_Cities_Name ON dbo.Cities(Name);
END;

IF COL_LENGTH('dbo.Leads','CityId') IS NULL
    ALTER TABLE dbo.Leads ADD CityId INT NULL;
IF COL_LENGTH('dbo.Leads','SubscriptionPeriod') IS NULL
    ALTER TABLE dbo.Leads ADD SubscriptionPeriod NVARCHAR(40) NULL;
IF COL_LENGTH('dbo.Leads','PreferredStartDate') IS NULL
    ALTER TABLE dbo.Leads ADD PreferredStartDate DATE NULL;
IF COL_LENGTH('dbo.Leads','PreferredEndDate') IS NULL
    ALTER TABLE dbo.Leads ADD PreferredEndDate DATE NULL;
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_Leads_City')
    ALTER TABLE dbo.Leads ADD CONSTRAINT FK_Leads_City FOREIGN KEY(CityId) REFERENCES dbo.Cities(Id);

IF COL_LENGTH('dbo.Clients','CityId') IS NULL
    ALTER TABLE dbo.Clients ADD CityId INT NULL;
IF COL_LENGTH('dbo.Clients','BusinessActivity') IS NULL
    ALTER TABLE dbo.Clients ADD BusinessActivity NVARCHAR(200) NULL;
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_Clients_City')
    ALTER TABLE dbo.Clients ADD CONSTRAINT FK_Clients_City FOREIGN KEY(CityId) REFERENCES dbo.Cities(Id);

IF OBJECT_ID('dbo.LeadNotes','U') IS NULL
BEGIN
    CREATE TABLE dbo.LeadNotes(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        LeadId INT NOT NULL,
        UserId INT NULL,
        Body NVARCHAR(MAX) NOT NULL,
        IsSystem BIT NOT NULL CONSTRAINT DF_LeadNotes_IsSystem DEFAULT 0,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_LeadNotes_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_LeadNotes_Leads FOREIGN KEY(LeadId) REFERENCES dbo.Leads(Id),
        CONSTRAINT FK_LeadNotes_Users FOREIGN KEY(UserId) REFERENCES dbo.Users(Id)
    );
    CREATE INDEX IX_LeadNotes_LeadId ON dbo.LeadNotes(LeadId,CreatedAt DESC);
END;

-- ---------------------------------------------------------------------
-- RBAC (Roles & Permissions) — Phase 1 of the CRM upgrade. Additive only:
-- dbo.Users.Role stays a plain NVARCHAR column exactly as before (no FK,
-- no data migration needed) so every existing user/session keeps working
-- unchanged; these tables only add a data-driven permissions layer on top.
-- ---------------------------------------------------------------------
IF OBJECT_ID('dbo.Roles','U') IS NULL
BEGIN
    CREATE TABLE dbo.Roles(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        Name NVARCHAR(60) NOT NULL,
        Label NVARCHAR(160) NOT NULL,
        IsSystem BIT NOT NULL CONSTRAINT DF_Roles_IsSystem DEFAULT 0,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Roles_CreatedAt DEFAULT SYSDATETIME()
    );
    CREATE UNIQUE INDEX UX_Roles_Name ON dbo.Roles(Name);
END;

IF OBJECT_ID('dbo.Permissions','U') IS NULL
BEGIN
    CREATE TABLE dbo.Permissions(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        PermKey NVARCHAR(120) NOT NULL,
        Module NVARCHAR(60) NOT NULL,
        Action NVARCHAR(60) NOT NULL,
        Label NVARCHAR(200) NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Permissions_CreatedAt DEFAULT SYSDATETIME()
    );
    CREATE UNIQUE INDEX UX_Permissions_PermKey ON dbo.Permissions(PermKey);
    CREATE INDEX IX_Permissions_Module ON dbo.Permissions(Module);
END;

IF OBJECT_ID('dbo.RolePermissions','U') IS NULL
BEGIN
    CREATE TABLE dbo.RolePermissions(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        RoleName NVARCHAR(60) NOT NULL,
        PermKey NVARCHAR(120) NOT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_RolePermissions_CreatedAt DEFAULT SYSDATETIME()
    );
    CREATE UNIQUE INDEX UX_RolePermissions_Role_Perm ON dbo.RolePermissions(RoleName,PermKey);
    CREATE INDEX IX_RolePermissions_RoleName ON dbo.RolePermissions(RoleName);
END;

IF OBJECT_ID('dbo.UserPermissions','U') IS NULL
BEGIN
    CREATE TABLE dbo.UserPermissions(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        UserId INT NOT NULL,
        PermKey NVARCHAR(120) NOT NULL,
        Effect NVARCHAR(10) NOT NULL CONSTRAINT DF_UserPermissions_Effect DEFAULT N'allow',
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_UserPermissions_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_UserPermissions_Users FOREIGN KEY(UserId) REFERENCES dbo.Users(Id)
    );
    CREATE UNIQUE INDEX UX_UserPermissions_User_Perm ON dbo.UserPermissions(UserId,PermKey);
END;

-- ---------------------------------------------------------------------
-- Customer 360 — Phase 2 من تطوير CRM. إضافية بالكامل فوق جدول Clients
-- الحالي (بدون أي حذف أو تعديل مدمر عليه): جهات اتصال متعددة، ملاحظات،
-- مهام/متابعات، وسجل تواصل موحّد يخدم العميل والفرصة معًا (يُستخدم لاحقًا
-- في مركز التواصل بالمرحلة 4 أيضًا دون الحاجة لجدول جديد).
-- ---------------------------------------------------------------------
IF OBJECT_ID('dbo.ClientContacts','U') IS NULL
BEGIN
    CREATE TABLE dbo.ClientContacts(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        Name NVARCHAR(200) NOT NULL,
        JobTitle NVARCHAR(160) NULL,
        Mobile NVARCHAR(80) NULL,
        Email NVARCHAR(320) NULL,
        IsPrimary BIT NOT NULL CONSTRAINT DF_ClientContacts_IsPrimary DEFAULT 0,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_ClientContacts_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_ClientContacts_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
    CREATE INDEX IX_ClientContacts_ClientId ON dbo.ClientContacts(ClientId);
END;

IF OBJECT_ID('dbo.ClientNotes','U') IS NULL
BEGIN
    CREATE TABLE dbo.ClientNotes(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        UserId INT NULL,
        Body NVARCHAR(MAX) NOT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_ClientNotes_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_ClientNotes_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id),
        CONSTRAINT FK_ClientNotes_Users FOREIGN KEY(UserId) REFERENCES dbo.Users(Id)
    );
    CREATE INDEX IX_ClientNotes_ClientId ON dbo.ClientNotes(ClientId,CreatedAt DESC);
END;

IF OBJECT_ID('dbo.ClientTasks','U') IS NULL
BEGIN
    CREATE TABLE dbo.ClientTasks(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NOT NULL,
        Title NVARCHAR(400) NOT NULL,
        DueDate DATE NULL,
        Status NVARCHAR(20) NOT NULL CONSTRAINT DF_ClientTasks_Status DEFAULT N'مفتوحة',
        AssignedTo NVARCHAR(160) NULL,
        Notes NVARCHAR(MAX) NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_ClientTasks_CreatedAt DEFAULT SYSDATETIME(),
        CompletedAt DATETIME2 NULL,
        CONSTRAINT FK_ClientTasks_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id)
    );
    CREATE INDEX IX_ClientTasks_ClientId ON dbo.ClientTasks(ClientId,Status,DueDate);
END;

IF OBJECT_ID('dbo.CommunicationLog','U') IS NULL
BEGIN
    CREATE TABLE dbo.CommunicationLog(
        Id BIGINT IDENTITY(1,1) PRIMARY KEY,
        ClientId INT NULL,
        LeadId INT NULL,
        Channel NVARCHAR(30) NOT NULL,
        Direction NVARCHAR(20) NOT NULL CONSTRAINT DF_CommunicationLog_Direction DEFAULT N'outbound',
        Summary NVARCHAR(MAX) NULL,
        UserId INT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_CommunicationLog_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_CommunicationLog_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id),
        CONSTRAINT FK_CommunicationLog_Leads FOREIGN KEY(LeadId) REFERENCES dbo.Leads(Id),
        CONSTRAINT FK_CommunicationLog_Users FOREIGN KEY(UserId) REFERENCES dbo.Users(Id)
    );
    CREATE INDEX IX_CommunicationLog_ClientId ON dbo.CommunicationLog(ClientId,CreatedAt DESC);
    CREATE INDEX IX_CommunicationLog_LeadId ON dbo.CommunicationLog(LeadId,CreatedAt DESC);
END;

-- فرصة (Lead) يمكن فتحها مباشرة على عميل حالي (وليس فقط تتحول لعميل جديد لاحقًا) —
-- عمود إضافي فقط، لا يمس ConvertedClientId الحالي ولا منطق التحويل الحالي.
IF COL_LENGTH('dbo.Leads','ClientId') IS NULL
    ALTER TABLE dbo.Leads ADD ClientId INT NULL;
IF NOT EXISTS (SELECT 1 FROM sys.foreign_keys WHERE name='FK_Leads_ExistingClient')
    ALTER TABLE dbo.Leads ADD CONSTRAINT FK_Leads_ExistingClient FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id);

-- ---------------------------------------------------------------------
-- تقرير المتطلبات - رصد التواجد: سجل متطلبات/تحسينات يُدخله المستخدم يدويًا
-- (مو مستوردًا من نظام آخر)، قابل للتعديل، مع تتبّع آخر من عدّل ومتى، ويُستخدم
-- لاحقًا لتوليد تقرير مصنّف حسب الأقسام يختارها المستخدم وقت التوليد.
-- جدول جديد بالكامل — إضافي فقط، لا يمسّ أي جدول موجود.
-- ---------------------------------------------------------------------
IF OBJECT_ID('dbo.RequirementLog','U') IS NULL
BEGIN
    CREATE TABLE dbo.RequirementLog(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        ClientOrTeam NVARCHAR(255) NULL,
        RequirementText NVARCHAR(MAX) NOT NULL,
        Status NVARCHAR(50) NULL,
        Priority NVARCHAR(50) NULL,
        RequirementType NVARCHAR(50) NULL,
        Goal NVARCHAR(MAX) NULL,
        ProposedSolution NVARCHAR(MAX) NULL,
        RequirementDate DATE NULL,
        MonthLabel NVARCHAR(50) NULL,
        Sprint NVARCHAR(100) NULL,
        ExecutionStatus NVARCHAR(50) NULL,
        ExecutionDate DATE NULL,
        ReleaseStatus NVARCHAR(50) NULL,
        Comment NVARCHAR(MAX) NULL,
        LastReportSection NVARCHAR(80) NULL,
        CreatedBy INT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_RequirementLog_CreatedAt DEFAULT SYSDATETIME(),
        UpdatedBy INT NULL,
        UpdatedAt DATETIME2 NULL,
        IsDeleted BIT NOT NULL CONSTRAINT DF_RequirementLog_IsDeleted DEFAULT 0,
        CONSTRAINT FK_RequirementLog_CreatedBy FOREIGN KEY(CreatedBy) REFERENCES dbo.Users(Id),
        CONSTRAINT FK_RequirementLog_UpdatedBy FOREIGN KEY(UpdatedBy) REFERENCES dbo.Users(Id)
    );
    CREATE INDEX IX_RequirementLog_Status ON dbo.RequirementLog(Status);
    CREATE INDEX IX_RequirementLog_IsDeleted ON dbo.RequirementLog(IsDeleted);
END;

-- استعادة كلمة المرور: يُخزَّن هاش الرمز فقط (SHA-256) وليس الرمز نفسه،
-- ولكل رمز مدة صلاحية وحالة استخدام (لا يُستخدم أكثر من مرة).
IF OBJECT_ID('dbo.PasswordResets','U') IS NULL
BEGIN
    CREATE TABLE dbo.PasswordResets(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        UserId INT NOT NULL,
        TokenHash CHAR(64) NOT NULL,
        ExpiresAt DATETIME2 NOT NULL,
        UsedAt DATETIME2 NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_PasswordResets_CreatedAt DEFAULT SYSDATETIME(),
        CONSTRAINT FK_PasswordResets_User FOREIGN KEY(UserId) REFERENCES dbo.Users(Id)
    );
    CREATE INDEX IX_PasswordResets_TokenHash ON dbo.PasswordResets(TokenHash);
END;

-- مرفقات الصور للمتطلبات: تُخزَّن داخل قاعدة البيانات حتى تدخل في النسخ الاحتياطي
-- لقاعدة البيانات. Layout = طريقة عرض الصورة في ملحق التقرير (1 أو 2 أو 3 صور بالصفحة).
IF OBJECT_ID('dbo.RequirementAttachments','U') IS NULL
BEGIN
    CREATE TABLE dbo.RequirementAttachments(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        RequirementId INT NOT NULL,
        FileName NVARCHAR(255) NOT NULL,
        ContentType NVARCHAR(100) NOT NULL,
        SizeBytes INT NOT NULL,
        Layout NVARCHAR(10) NOT NULL CONSTRAINT DF_ReqAttach_Layout DEFAULT 'single',
        Data VARBINARY(MAX) NOT NULL,
        CreatedBy INT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_ReqAttach_CreatedAt DEFAULT SYSDATETIME(),
        IsDeleted BIT NOT NULL CONSTRAINT DF_ReqAttach_IsDeleted DEFAULT 0,
        CONSTRAINT FK_ReqAttach_Requirement FOREIGN KEY(RequirementId) REFERENCES dbo.RequirementLog(Id)
    );
    CREATE INDEX IX_ReqAttach_Requirement ON dbo.RequirementAttachments(RequirementId);
END;

-- تصنيف المتطلب حسب النظام (رصد التواجد / رصد الفوترة / رصد اللجان) — عمود
-- إضافي فقط ويقبل NULL، ما يمسّ أي عمود أو بيانات موجودة. كل الصفوف المسجّلة
-- قبل هذا التعديل هي متطلبات "رصد التواجد" (الوحدة كانت مخصصة له وحده)، فتُعبّأ
-- مرة واحدة فقط للصفوف الفاضية حتى تظهر في التاب الصحيح بدل ما تختفي.
IF COL_LENGTH('dbo.RequirementLog','SystemName') IS NULL
BEGIN
    ALTER TABLE dbo.RequirementLog ADD SystemName NVARCHAR(100) NULL;
END;

-- ترتيب العرض اليدوي للمتطلبات (السحب والإفلات في صفحة تقرير المتطلبات).
-- عمود إضافي فقط ويقبل NULL، ولا يغيّر أي بيانات موجودة. الصفوف التي قيمتها
-- NULL (كل الصفوف الحالية، وأي متطلب جديد) تظهر أولاً بنفس الترتيب السابق
-- (الأحدث تاريخًا)، ثم الصفوف المرتبة يدويًا حسب هذا الرقم. هذا رقم تسلسل
-- للعرض فقط، ولا علاقة له بالمعرّف Id.
IF COL_LENGTH('dbo.RequirementLog','SortOrder') IS NULL
BEGIN
    ALTER TABLE dbo.RequirementLog ADD SortOrder INT NULL;
END;

-- ---------------------------------------------------------------------
-- إشعارات المشتركين (Broadcasts): حملة إشعار جماعي (تحديث/صيانة) عبر البريد
-- وواتساب، وسجل لكل مستلم. جداول جديدة بالكامل — إضافية فقط، ولا تُنشأ إن كانت موجودة.
-- ---------------------------------------------------------------------
IF OBJECT_ID('dbo.BroadcastCampaigns','U') IS NULL
BEGIN
    CREATE TABLE dbo.BroadcastCampaigns(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        Kind NVARCHAR(40) NULL,
        Subject NVARCHAR(500) NULL,
        Body NVARCHAR(MAX) NULL,
        Channels NVARCHAR(100) NULL,
        ProductFilter NVARCHAR(200) NULL,
        Status NVARCHAR(50) NOT NULL CONSTRAINT DF_BroadcastCampaigns_Status DEFAULT N'قيد الإرسال',
        CreatedBy INT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_BroadcastCampaigns_CreatedAt DEFAULT SYSDATETIME(),
        FinishedAt DATETIME2 NULL
    );
END;

IF OBJECT_ID('dbo.BroadcastRecipients','U') IS NULL
BEGIN
    CREATE TABLE dbo.BroadcastRecipients(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        CampaignId INT NOT NULL,
        ClientId INT NULL,
        CompanyName NVARCHAR(300) NULL,
        Product NVARCHAR(120) NULL,
        Channel NVARCHAR(30) NOT NULL,
        Recipient NVARCHAR(320) NULL,
        Status NVARCHAR(20) NOT NULL CONSTRAINT DF_BroadcastRecipients_Status DEFAULT N'pending',
        Detail NVARCHAR(1000) NULL,
        SentAt DATETIME2 NULL
    );
END;

-- تفاصيل الحملة (التاريخ ووقت البداية والنهاية) بصيغة JSON — لعرضها في بطاقة البريد المصمَّم
IF COL_LENGTH('dbo.BroadcastCampaigns','Details') IS NULL
BEGIN
    ALTER TABLE dbo.BroadcastCampaigns ADD Details NVARCHAR(MAX) NULL;
END;

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_BroadcastRecipients_Campaign' AND object_id=OBJECT_ID('dbo.BroadcastRecipients'))
    CREATE INDEX IX_BroadcastRecipients_Campaign ON dbo.BroadcastRecipients(CampaignId, Status);

-- ---------------------------------------------------------------------
-- عروض الأسعار (Quotations): عرض سعر لعميل حالي أو فرصة أو جهة جديدة،
-- يُصدَّر PDF ويُرسل بالإيميل أو واتساب. جدول جديد بالكامل — إضافي فقط.
-- ---------------------------------------------------------------------
IF OBJECT_ID('dbo.Quotations','U') IS NULL
BEGIN
    CREATE TABLE dbo.Quotations(
        Id INT IDENTITY(1,1) PRIMARY KEY,
        QuoteNumber NVARCHAR(40) NULL,
        ClientId INT NULL,
        LeadId INT NULL,
        CompanyName NVARCHAR(300) NOT NULL,
        ContactName NVARCHAR(200) NULL,
        Email NVARCHAR(320) NULL,
        Mobile NVARCHAR(80) NULL,
        Product NVARCHAR(120) NOT NULL CONSTRAINT DF_Quotations_Product DEFAULT N'رصد التواجد',
        PackageName NVARCHAR(200) NULL,
        FingerprintEnabled BIT NOT NULL CONSTRAINT DF_Quotations_Fingerprint DEFAULT 1,
        FaceEnabled BIT NOT NULL CONSTRAINT DF_Quotations_Face DEFAULT 0,
        EmployeeCount INT NOT NULL CONSTRAINT DF_Quotations_Employees DEFAULT 0,
        UsersCount INT NOT NULL CONSTRAINT DF_Quotations_Users DEFAULT 0,
        BillingCycle NVARCHAR(20) NOT NULL CONSTRAINT DF_Quotations_Cycle DEFAULT N'annual',
        PeriodCount INT NOT NULL CONSTRAINT DF_Quotations_Periods DEFAULT 1,
        BonusMonths INT NOT NULL CONSTRAINT DF_Quotations_Bonus DEFAULT 0,
        PricePerEmployee DECIMAL(18,2) NOT NULL CONSTRAINT DF_Quotations_Price DEFAULT 0,
        VatRate DECIMAL(5,2) NOT NULL CONSTRAINT DF_Quotations_VatRate DEFAULT 15,
        PricesIncludeVat BIT NOT NULL CONSTRAINT DF_Quotations_IncludeVat DEFAULT 1,
        ManualTotal BIT NOT NULL CONSTRAINT DF_Quotations_ManualTotal DEFAULT 0,
        Subtotal DECIMAL(18,2) NOT NULL CONSTRAINT DF_Quotations_Subtotal DEFAULT 0,
        VatAmount DECIMAL(18,2) NOT NULL CONSTRAINT DF_Quotations_VatAmount DEFAULT 0,
        Total DECIMAL(18,2) NOT NULL CONSTRAINT DF_Quotations_Total DEFAULT 0,
        QuoteDate DATE NOT NULL CONSTRAINT DF_Quotations_QuoteDate DEFAULT CAST(SYSDATETIME() AS DATE),
        ValidUntil DATE NULL,
        Notes NVARCHAR(MAX) NULL,
        Status NVARCHAR(30) NOT NULL CONSTRAINT DF_Quotations_Status DEFAULT N'مسودة',
        PublicToken NVARCHAR(64) NULL,
        LastSentAt DATETIME2 NULL,
        LastSentChannel NVARCHAR(30) NULL,
        CreatedBy INT NULL,
        CreatedAt DATETIME2 NOT NULL CONSTRAINT DF_Quotations_CreatedAt DEFAULT SYSDATETIME(),
        UpdatedAt DATETIME2 NULL,
        IsDeleted BIT NOT NULL CONSTRAINT DF_Quotations_IsDeleted DEFAULT 0,
        CONSTRAINT FK_Quotations_Clients FOREIGN KEY(ClientId) REFERENCES dbo.Clients(Id),
        CONSTRAINT FK_Quotations_Leads FOREIGN KEY(LeadId) REFERENCES dbo.Leads(Id),
        CONSTRAINT FK_Quotations_CreatedBy FOREIGN KEY(CreatedBy) REFERENCES dbo.Users(Id)
    );
    CREATE INDEX IX_Quotations_ClientId ON dbo.Quotations(ClientId);
    CREATE INDEX IX_Quotations_LeadId ON dbo.Quotations(LeadId);
    CREATE INDEX IX_Quotations_Status ON dbo.Quotations(Status,CreatedAt DESC);
    CREATE UNIQUE INDEX UX_Quotations_PublicToken ON dbo.Quotations(PublicToken) WHERE PublicToken IS NOT NULL;
END;

-- عروض الأسعار: خيار بصمة الصوت + ربط العرض بالاشتراك الذي تحوّل إليه (أعمدة إضافية فقط)
IF COL_LENGTH('dbo.Quotations','VoiceEnabled') IS NULL
    ALTER TABLE dbo.Quotations ADD VoiceEnabled BIT NOT NULL CONSTRAINT DF_Quotations_Voice DEFAULT 0;
IF COL_LENGTH('dbo.Quotations','ConvertedSubscriptionId') IS NULL
    ALTER TABLE dbo.Quotations ADD ConvertedSubscriptionId INT NULL;
IF COL_LENGTH('dbo.Quotations','ConvertedAt') IS NULL
    ALTER TABLE dbo.Quotations ADD ConvertedAt DATETIME2 NULL;
IF COL_LENGTH('dbo.Quotations','SubscriptionStart') IS NULL
    ALTER TABLE dbo.Quotations ADD SubscriptionStart DATE NULL;
IF COL_LENGTH('dbo.Quotations','SubscriptionEnd') IS NULL
    ALTER TABLE dbo.Quotations ADD SubscriptionEnd DATE NULL;
-- رد العميل على العرض عبر الرابط العام (موافقة / رفض) — أعمدة إضافية فقط
IF COL_LENGTH('dbo.Quotations','ResponseAt') IS NULL
    ALTER TABLE dbo.Quotations ADD ResponseAt DATETIME2 NULL;
IF COL_LENGTH('dbo.Quotations','ResponseName') IS NULL
    ALTER TABLE dbo.Quotations ADD ResponseName NVARCHAR(200) NULL;
IF COL_LENGTH('dbo.Quotations','ResponseReason') IS NULL
    ALTER TABLE dbo.Quotations ADD ResponseReason NVARCHAR(120) NULL;
IF COL_LENGTH('dbo.Quotations','ResponseNote') IS NULL
    ALTER TABLE dbo.Quotations ADD ResponseNote NVARCHAR(1000) NULL;
IF COL_LENGTH('dbo.Quotations','ResponseIp') IS NULL
    ALTER TABLE dbo.Quotations ADD ResponseIp NVARCHAR(64) NULL;
IF COL_LENGTH('dbo.Quotations','ResponseSeen') IS NULL
    ALTER TABLE dbo.Quotations ADD ResponseSeen BIT NOT NULL CONSTRAINT DF_Quotations_ResponseSeen DEFAULT 1;
-- التحقق الثنائي (TOTP): المفتاح يُحفظ مشفّرًا (ds/secret_box.py)
IF COL_LENGTH('dbo.Users','TotpSecret') IS NULL
    ALTER TABLE dbo.Users ADD TotpSecret NVARCHAR(400) NULL;
IF COL_LENGTH('dbo.Users','TotpEnabled') IS NULL
    ALTER TABLE dbo.Users ADD TotpEnabled BIT NOT NULL CONSTRAINT DF_Users_TotpEnabled DEFAULT 0;
-- مسار التجديد: عرض السعر الذي أُنشئ لتجديد اشتراك محدد
IF COL_LENGTH('dbo.Quotations','RenewalOfSubscriptionId') IS NULL
    ALTER TABLE dbo.Quotations ADD RenewalOfSubscriptionId INT NULL;
"""
    with connect() as con:
        cur = con.cursor()
        cur.execute(ddl)
        con.commit()
        # تعبئة النظام للصفوف القديمة — في دفعة منفصلة لأن SQL Server يرفض
        # الإشارة لعمود أُضيف في نفس الدفعة. تُنفَّذ على الصفوف الفاضية فقط،
        # فلا تلمس أي متطلب صُنِّف يدويًا لاحقًا، وآمنة للتكرار.
        cur.execute(
            "IF COL_LENGTH('dbo.RequirementLog','SystemName') IS NOT NULL "
            "UPDATE dbo.RequirementLog SET SystemName=N'رصد التواجد' WHERE SystemName IS NULL"
        )
        con.commit()
        # فهرس على عمود أُضيف في الدفعة السابقة — دفعة منفصلة لنفس السبب
        cur.execute(
            "IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name='IX_Quotations_RenewalOf' "
            "AND object_id=OBJECT_ID('dbo.Quotations')) "
            "CREATE INDEX IX_Quotations_RenewalOf ON dbo.Quotations(RenewalOfSubscriptionId) "
            "WHERE RenewalOfSubscriptionId IS NOT NULL"
        )
        con.commit()


def _date_or_none(value):
    value = (value or "").strip()
    if not value or value == "—":
        return None
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def seed_clients_if_needed():
    if not SEED_PATH.exists():
        return
    with connect() as con:
        cur = con.cursor()
        cur.execute("SELECT SettingValue FROM dbo.AppSettings WHERE SettingKey=N'seed_clients_v1'")
        if cur.fetchone():
            return
        cur.execute("SELECT COUNT(*) FROM dbo.Clients")
        if cur.fetchone()[0] > 0:
            cur.execute("INSERT INTO dbo.AppSettings(SettingKey,SettingValue) VALUES(N'seed_clients_v1',N'skipped-existing-data')")
            con.commit()
            return

        with SEED_PATH.open("r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for r in reader:
                cur.execute("""
                    INSERT INTO dbo.Clients(
                        CompanyName,CompanyNameEn,CommercialRegistration,VatNumber,Email,Mobile,
                        Subdomain,RegistrationDate,SourceOverallStatus,DeletedFlag,IdentityUsers,
                        EmployeeCount,AccountOwner,RecentLoginBy,LastLogin
                    )
                    OUTPUT INSERTED.Id
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    (r.get("اسم المنشأة") or "بدون اسم").strip(),
                    (r.get("الاسم (EN)") or "").strip() or None,
                    (r.get("السجل التجاري") or "").strip() or None,
                    (r.get("الرقم الضريبي") or "").strip() or None,
                    (r.get("البريد الإلكتروني") or "").strip() or None,
                    (r.get("الجوال") or "").strip() or None,
                    (r.get("النطاق الفرعي") or "").strip() or None,
                    _date_or_none(r.get("تاريخ التسجيل")),
                    (r.get("حالة الاشتراك") or "").strip() or None,
                    (r.get("محذوفة؟") or "").strip() or None,
                    int(float(r.get("مستخدمو الدخول الموحد") or 0)),
                    0,
                    None,
                    (r.get("من سجّل دخولًا مؤخرًا") or "").strip() or None,
                    _date_or_none(r.get("آخر تسجيل دخول")),
                ))
                client_id = cur.fetchone()[0]

                for product, prefix in (("رصد الفوترة", "الفوترة"), ("رصد التواجد", "التواجد")):
                    status = (r.get(f"{prefix}: الحالة") or "").strip()
                    if status and status != "—":
                        cur.execute("""
                            INSERT INTO dbo.Subscriptions(
                                ClientId,Product,PlanName,SubscriptionType,SourceStatus,StartDate,EndDate
                            ) VALUES(?,?,?,?,?,?,?)
                        """, (
                            client_id,
                            product,
                            (r.get(f"{prefix}: الباقة") or "").strip() or None,
                            (r.get(f"{prefix}: النوع") or "").strip() or None,
                            status,
                            None,
                            _date_or_none(r.get(f"{prefix}: نهاية الاشتراك")),
                        ))
        cur.execute("INSERT INTO dbo.AppSettings(SettingKey,SettingValue) VALUES(N'seed_clients_v1',N'imported')")
        con.commit()


REQUIREMENTS_SEED_DATA = [{'client_or_team': 'العميل  سرايا',
  'requirement_text': '"ظهرو عدد ايام الاجازة المتبقية للموظف في التطبيق\n'
                      'مثلا بالتطبيق موظف X  متبقى عليه بالاجازه السنوية 13 يوم\n'
                      '"',
  'status': 'مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'تحسين',
  'goal': 'تمكين الموظف من معرفة رصيد إجازاته المتبقي بشكل مباشر،',
  'proposed_solution': 'إضافة خانة في تطبيق الموظف توضح الرصيد المتبقي من الإجازة السنوية مع '
                       'إمكانية عرض تفاصيل الرصيد المستخدم والمتبقي.',
  'requirement_date': '2026-06-15',
  'month_label': 'يونيو',
  'sprint': None,
  'execution_status': 'قيد التنفيذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل مدارس الشروق',
  'requirement_text': 'يجب أن يدعم النظام تخصيص إدارات متعددة، بحيث يتم منح كل إدارة صلاحيات كاملة '
                      'داخل نطاقها فقط، مع إمكانية الاطلاع والتعديل على بياناتها الخاصة، دون '
                      'إمكانية الوصول أو الاطلاع على بيانات الإدارات الأخرى.\n'
                      'مثلا\n'
                      'مدير ادرة التشغيل يقدر يضيف ويحذف موظفيين الي تحت ادارتة دون الاطلاع على '
                      'الاداراة الاخرى\n'
                      '"',
  'status': 'مرفوع',
  'priority': 'عالية',
  'requirement_type': 'تحسين',
  'goal': 'تمكين كل إدارة من إدارة موظفيها وبياناتها دون الاطلاع على بيانات الإدارات الأخرى، مع '
          'الحفاظ على مرونة الصلاحيات.',
  'proposed_solution': 'طوير نظام الصلاحيات بحيث يمكن إنشاء صلاحيات مرتبطة بالإدارة/الفرع، وتحديد '
                       'نطاق البيانات والعمليات المتاحة لكل مدير وفق الإدارة التابعة له.',
  'requirement_date': '2026-06-15',
  'month_label': 'يونيو',
  'sprint': None,
  'execution_status': 'قيد التنفيذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'عند اضافة معتمد للطلبات وقبول الطلب تظهر بالتقارير ان الطلب تحت الاعتماد مع '
                      'عدم توضيح من المتخذ النهائي للقرار , يجب وضع تسلسل للمعتمد النهائي الصورة '
                      'المرفقة توضح الاشكالية',
  'status': 'مرفوع',
  'priority': 'عالية',
  'requirement_type': 'تحسين',
  'goal': 'تعزيز وضوح دورة اعتماد الطلب ومعرفة المرحلة الحالية والجهة أو الشخص المسؤول عن الاعتماد '
          'النهائي.',
  'proposed_solution': 'إضافة مسار اعتماد واضح للطلب يوضح جميع مستويات الاعتماد، مع تحديد المعتمد '
                       'الحالي والنهائي وحالة كل مرحلة في التقارير والطلب.',
  'requirement_date': '2026-06-15',
  'month_label': 'يونيو',
  'sprint': None,
  'execution_status': 'قيد التنفيذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'نتمنى اضافة ايقونة طباعة الطلب ( طلب عام - اجازة - استئذان )اللي بيقدمه '
                      'الموظف بكامل التفاصيل وليس فقط سجل الطلبات- نحتاج طباعة تفاصيل الطلب كاملة  '
                      'لأهمية ذلك جدا',
  'status': 'مرفوع',
  'priority': 'عالية',
  'requirement_type': 'تحسين',
  'goal': 'توفير مستند متكامل يمكن الرجوع إليه وأرشفته، ويحتوي على جميع تفاصيل طلب الإجازة.',
  'proposed_solution': 'تعديل نموذج طباعة طلب الإجازة ليشمل كافة تفاصيل الطلب مثل نوع الإجازة، '
                       'المدة، السبب، المرفقات، حالة الاعتماد، بيانات الموظف، وتسلسل الاعتماد.',
  'requirement_date': '2026-06-15',
  'month_label': 'يونيو',
  'sprint': None,
  'execution_status': 'قيد التنفيذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'إلغاء احتساب أو إظهار أي أيام أو أشهر سابقة لتاريخ تعيين الموظف كحالات غياب '
                      'بحيث يتم اعتماد تاريخ التعيين كنقطة بداية لعرض البيانات والاحتساب بالتقرير',
  'status': 'مرفوع',
  'priority': 'حرجة',
  'requirement_type': 'مشكلة',
  'goal': 'منع احتساب الغياب أو أي بيانات سابقة على تاريخ مباشرة الموظف، وضمان دقة التقارير.',
  'proposed_solution': 'اعتماد تاريخ تعيين الموظف كنقطة بداية للاحتساب، بحيث لا يتم احتساب أيام '
                       'الغياب أو البيانات السابقة لهذا التاريخ.',
  'requirement_date': '2026-06-15',
  'month_label': 'يونيو',
  'sprint': None,
  'execution_status': 'قيد التنفيذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'متطلب أمانة العاصمة المقدسة، والمتعلق بـ إقفال البصمة بعد انتهاء فترة '
                      'السماح',
  'status': 'مرفوع',
  'priority': 'عالية',
  'requirement_type': 'جديد',
  'goal': 'منع تسجيل البصمة بعد انتهاء الفترة المسموح بها.',
  'proposed_solution': 'إضافة إعداد يتيح تحديد فترة السماح لتسجيل البصمة، وبعد انتهائها يتم إيقاف '
                       'إمكانية تسجيل البصمة مع ظهور رسالة توضيحية للموظف.',
  'requirement_date': '2026-06-15',
  'month_label': 'يونيو',
  'sprint': '38&39',
  'execution_status': 'منفذ',
  'execution_date': '2026-08-21',
  'release_status': 'تم النشر',
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'اضافة شعار المنشأة المشتركة بشكل دائم في التقارير',
  'status': 'غير مرفوع',
  'priority': 'عالية',
  'requirement_type': 'جديد',
  'goal': 'شعار منشأة العميل تكون ظاهرة بشكل دائم في التقارير تلقائي وليس يدويا',
  'proposed_solution': 'إضافة شعار المنشأة تلقائيًا في رأس التقارير، بحيث يتم سحب الشعار من بيانات '
                       'المنشأة وعرضه بشكل ثابت في جميع التقارير.',
  'requirement_date': '2026-07-01',
  'month_label': 'يوليو',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'تعديل علي اعداد تقييد البصمة خلال فترة الاجازة بحيث انه يشمل ايام الاوف '
                      '(نهاية الاسبوع ) بمعني انه يمنعه النظام من تسجيل البصمة في ايام الاوف نهاية '
                      'الاسبوع - ايام weekend تكون ضمن اعداد قيد قبول البصمة اثناء الاجازة',
  'status': 'غير مرفوع',
  'priority': 'حرجة',
  'requirement_type': 'جديد',
  'goal': 'منع تسجيل البصمة  في أيام الراحة الأسبوعية، بما يتوافق مع جدول عمل الموظف.',
  'proposed_solution': 'ربط صلاحية تسجيل البصمة بجدول العمل، بحيث يتم منع تسجيل البصمة في أيام '
                       'الأوف المحددة ضمن الجدول',
  'requirement_date': '2026-07-04',
  'month_label': 'يوليو',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'توضيح رسالة للعميل بعد اي اجراء علي النظام انه يعمل اعادة معالجة مثال : اذا '
                      'العميل ضاف اجازة رسمية في نفس اليوم او لغي اجازة او عدل علي جدول العمل  '
                      'لازم رسالة توضح للعميل انه لازم يعمل اعادة معالجة للموظفين  او يحوله النظام '
                      'علي صفحة اعادة المعالجة تلقائي',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'تحسين',
  'goal': 'تقليل الأخطاء الناتجة عن عدم إعادة معالجة بيانات الموظفين بعد إجراء تعديلات تؤثر على '
          'الحضور والانصراف.',
  'proposed_solution': 'عند إجراء تعديلات مؤثرة مثل إضافة/إلغاء إجازة أو تعديل جدول العمل، يظهر '
                       'تنبيه واضح للمستخدم بضرورة إعادة المعالجة، أو يتم تحويل الموظفين المتأثرين '
                       'تلقائيًا إلى قائمة إعادة المعالجة.',
  'requirement_date': '2026-07-10',
  'month_label': 'يوليو',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'تعديل علي الشركات المشتركة اللي تظهر في موقع رصد -',
  'status': 'غير مرفوع',
  'priority': 'منخفضة',
  'requirement_type': 'تحسين',
  'goal': 'تحديث اسماء الشركات المشتركة حديثا معنا في موقع رصد',
  'proposed_solution': 'اضافة اسماء الشركات المشتركة حديثا معنا في موقع رصد',
  'requirement_date': '2026-07-10',
  'month_label': 'يوليو',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'حماية المستهلك تبين موقع الجهاز اللي استخدم النظام',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'جديد',
  'goal': 'تحسين بظهور موقع الجهاز ايضا في التقارير اللي استخدم نظام رصد التواجد',
  'proposed_solution': 'إضافة خاصية لتسجيل وعرض موقع الجهاز المستخدم للنظام، مع إظهاره في '
                       'التقارير  وفق الصلاحيات المعتمدة.',
  'requirement_date': '2026-07-15',
  'month_label': 'يوليو',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'اضافة معرف المنشأة تلقائي في النظام ولا يحتاج انرسل للبنية التحتية',
  'status': 'غير مرفوع',
  'priority': 'عالية',
  'requirement_type': 'تحسين',
  'goal': 'اضافة معرف المنشأة من خلالنا دون الحاجة الي الرجوع الي قسم البنية التحتية',
  'proposed_solution': 'إنشاء آلية لتوليد أو إضافة معرف المنشأة تلقائيًا عند إنشاء المنشأة وربطه '
                       'ببياناتها، دون الحاجة إلى تدخل يدوي من فريق البنية التحتية.',
  'requirement_date': '2026-07-15',
  'month_label': 'يوليو',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'اضافة ايام الاوف ضمن جداول العمل ( شيفت متغير )',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'جديد',
  'goal': 'تمكين النظام من التعامل مع أيام الراحة الأسبوعية ضمن جداول العمل بشكل واضح ودقيق، '
          'خصوصًا للشفتات المتغيرة',
  'proposed_solution': 'إضافة إمكانية تحديد أيام الأوف ضمن جدول الشيفت المتغير،',
  'requirement_date': None,
  'month_label': 'يونيو',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'تحسين في جزئية التقارير المصدرة انه يظهر رسالة توضح للعميل ان التقرير تم '
                      'تصدريه بالفعل في خانة التقارير المصدرة',
  'status': 'غير مرفوع',
  'priority': 'عالية',
  'requirement_type': 'تحسين',
  'goal': 'تحسين تجربة المستخدم وتوضيح حالة التقرير، وتجنب قيام العميل بتكرار عملية التصدير نتيجة '
          'عدم وضوح ما إذا كان التقرير قد تم تصديره مسبقًا.',
  'proposed_solution': 'إضافة رسالة تنبيه واضحة عند محاولة تصدير تقرير تم تصديره مسبقًا، توضح '
                       'للعميل أن التقرير تم تصديره بالفعل ويمكنه الوصول إليه من خلال خانة '
                       'التقارير المصدرة.',
  'requirement_date': None,
  'month_label': 'اغسطس',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'تحسين إعدادات التوقيت في النظام، بحيث يتم تحديد الدولة تلقائيًا بناءً على '
                      'الموقع الجغرافي، أو تظهر رسالة تنبيه للعميل أثناء تهيئة النظام بضرورة ضبط '
                      'إعدادات التوقيت أولًا.',
  'status': 'غير مرفوع',
  'priority': 'عالية',
  'requirement_type': 'تحسين',
  'goal': 'ضمان ضبط التوقيت الصحيح للمنشأة، وتفادي تأثير اختلاف التوقيت على أوقات فترات العمل '
          'والحضور والانصراف في النظام والتطبيق.',
  'proposed_solution': 'تحديد الدولة والمنطقة الزمنية تلقائيًا بناءً على الموقع الجغرافي للمنشأة، '
                       'مع إتاحة تعديلها يدويًا. وفي حال عدم ضبط إعدادات التوقيت، تظهر رسالة تنبيه '
                       'واضحة أثناء تهيئة النظام تطلب من العميل ضبط التوقيت قبل استكمال الإعدادات، '
                       'مع توضيح أن عدم ضبطه قد يؤثر على أوقات فترات العمل والتسجيلات في النظام '
                       'والتطبيق.',
  'requirement_date': None,
  'month_label': 'اغسطس',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل والفريق',
  'requirement_text': 'البصمة اوف لاين',
  'status': 'غير مرفوع',
  'priority': 'عالية',
  'requirement_type': 'جديد',
  'goal': 'تمكين الموظفين من تسجيل البصمة في حال عدم توفر اتصال بالإنترنت، وضمان عدم فقدان عمليات '
          'الحضور والانصراف.',
  'proposed_solution': 'تطوير خاصية البصمة دون اتصال بالإنترنت، بحيث يتم حفظ عملية البصمة على '
                       'الجهاز بشكل مؤقت، ثم مزامنتها تلقائيًا مع النظام عند عودة الاتصال '
                       'بالإنترنت.',
  'requirement_date': None,
  'month_label': 'اغسطس',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'في طلبات الاستئذان يكون مسموح  تحديد دقائق وليس فقط ساعات',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'جديد',
  'goal': 'توفير مرونة أكبر في تحديد مدة الاستئذان، خاصة للاستئذانات القصيرة التي لا تتطلب مدة '
          'ساعة كاملة.',
  'proposed_solution': 'تعديل طلبات الاستئذان بحيث يمكن للمستخدم تحديد المدة بالساعات والدقائق، مع '
                       'اعتماد الدقائق ضمن حساب مدة الاستئذان.',
  'requirement_date': None,
  'month_label': 'اغسطس',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل والفريق',
  'requirement_text': 'في خانة تعديل حالة الموظف نحتاج التاريخ يكون من والي لكي يتم تغيير حالة '
                      'الموظفين دفعة واحدة بدل من التعديل لكل يوم علي حدا',
  'status': 'غير مرفوع',
  'priority': 'عالية',
  'requirement_type': 'تحسين',
  'goal': 'تسهيل إدارة حالات الموظفين وتقليل الوقت والجهد الناتج عن تعديل حالة الموظف لكل يوم بشكل '
          'منفصل.',
  'proposed_solution': 'إضافة حقلي من تاريخ – إلى تاريخ عند تعديل حالة الموظف، بحيث يتم تطبيق '
                       'الحالة المحددة تلقائيًا على جميع الأيام الواقعة ضمن الفترة الزمنية '
                       'المحددة.',
  'requirement_date': None,
  'month_label': 'اغسطس',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل',
  'requirement_text': 'زيادة عدد الاحرف غي محتوي التنبيه والتعميم',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'تحسين',
  'goal': 'تمكين المستخدم من إدخال محتوى أكثر تفصيلًا في التنبيهات والتعاميم دون الحاجة إلى اختصار '
          'الرسالة أو تقسيمها.',
  'proposed_solution': 'زيادة الحد الأقصى المسموح به لعدد الأحرف في محتوى التنبيهات والتعاميم، مع '
                       'تحديث الحقل بما يتوافق مع الحد الجديد.',
  'requirement_date': None,
  'month_label': 'اغسطس',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'العميل والفريق',
  'requirement_text': 'اضافة ايقونة جديدة في النظام لاسناد مهام الموظفين اليومية',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'جديد',
  'goal': 'تنظيم ومتابعة المهام اليومية للموظفين، وتسهيل عملية توزيع المهام ومتابعة تنفيذها.',
  'proposed_solution': 'إضافة أيقونة/خاصية جديدة في النظام تتيح للمستخدم إسناد المهام للموظفين، مع '
                       'إمكانية تحديد تفاصيل المهمة وتاريخها ومتابعة حالتها وتنفيذها.',
  'requirement_date': None,
  'month_label': 'اغسطس',
  'sprint': None,
  'execution_status': 'غير منفذ',
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'العودة من بطاقة مسؤول الإدارة في الإحصائيات:\n'
                      'عند الدخول إلى بطاقة مسؤول الإدارة من قسم الإحصائيات، لا يوجد زر للعودة إلى '
                      'الصفحة السابقة، ونأمل إضافة زر "عودة" لتحسين تجربة المستخدم وسهولة التنقل.',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'تحسين',
  'goal': None,
  'proposed_solution': None,
  'requirement_date': None,
  'month_label': None,
  'sprint': None,
  'execution_status': None,
  'execution_date': None,
  'release_status': None,
  'comment': None},
 {'client_or_team': 'الفريق',
  'requirement_text': 'توجد ملاحظة سبق إرسالها قبل تحديث النسخة، والمتعلقة بالنص الظاهر "عرض '
                      'الموظفين النشطون"، والصحيح لغويًا "عرض الموظفين النشطين".',
  'status': 'غير مرفوع',
  'priority': 'متوسطة',
  'requirement_type': 'تحسين',
  'goal': None,
  'proposed_solution': None,
  'requirement_date': None,
  'month_label': None,
  'sprint': None,
  'execution_status': None,
  'execution_date': None,
  'release_status': None,
  'comment': None}]


def seed_requirements_if_needed():
    """استيراد لمرة واحدة فقط للبيانات الحقيقية التي زوّدنا بها المستخدم من ملف
    الإكسل الأصلي (ورقة "رصد التواجد") عند إضافة صفحة تقرير المتطلبات — ليست
    بيانات تجريبية أو وهمية، بل نفس المتطلبات التي كانت مسجّلة يدويًا قبل بناء
    هذه الصفحة. idempotent تمامًا مثل seed_clients_if_needed: يشغَّل مرة واحدة
    فقط بفضل علامة في AppSettings، ولا يكرر الاستيراد أو يحذف أي تعديل لاحق
    يجريه المستخدم على هذه الصفوف بعد استيرادها."""
    with connect() as con:
        cur = con.cursor()
        cur.execute("SELECT SettingValue FROM dbo.AppSettings WHERE SettingKey=N'requirements_import_v1'")
        if cur.fetchone():
            return
        for row in REQUIREMENTS_SEED_DATA:
            cur.execute(
                """
                INSERT INTO dbo.RequirementLog(
                    ClientOrTeam, RequirementText, Status, Priority, RequirementType, Goal,
                    ProposedSolution, RequirementDate, MonthLabel, Sprint, ExecutionStatus,
                    ExecutionDate, ReleaseStatus, Comment
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    row["client_or_team"], row["requirement_text"], row["status"], row["priority"],
                    row["requirement_type"], row["goal"], row["proposed_solution"],
                    _date_or_none(row["requirement_date"]), row["month_label"], row["sprint"],
                    row["execution_status"], _date_or_none(row["execution_date"]),
                    row["release_status"], row["comment"],
                ),
            )
        cur.execute("INSERT INTO dbo.AppSettings(SettingKey,SettingValue) VALUES(N'requirements_import_v1',N'imported')")
        con.commit()


def assign_missing_account_owners():
    """Fill only blank client owners; never overwrite an existing owner.

    يعمل مع كل تشغيل للنظام ويعطي أي عميل بدون مسؤول مسؤولًا عشوائيًا. يمكن إيقافه
    بـ DS_AUTO_ASSIGN_OWNERS=0 (مثلًا أثناء نقل البيانات لسيرفر جديد)."""
    if os.getenv("DS_AUTO_ASSIGN_OWNERS", "1").strip() == "0":
        return
    default_owners = ["خالد", "الهنوف", "نورهان", "عبدالله"]
    with connect() as con:
        cur = con.cursor()
        cur.execute("SELECT SettingValue FROM dbo.AppSettings WHERE SettingKey=N'account_owner_pool'")
        setting = cur.fetchone()
        if setting and setting[0]:
            raw = str(setting[0]).replace("،", ",")
            owners = [x.strip() for x in raw.split(",") if x.strip()] or default_owners
        else:
            owners = default_owners
        cur.execute("""
            SELECT Id FROM dbo.Clients
            WHERE AccountOwner IS NULL OR LTRIM(RTRIM(AccountOwner))=N''
        """)
        ids = [row[0] for row in cur.fetchall()]
        if not ids:
            return
        cur.fast_executemany = True
        cur.executemany("UPDATE dbo.Clients SET AccountOwner=? WHERE Id=?", [(random.choice(owners), client_id) for client_id in ids])
        con.commit()


def initialize_all():
    create_database_if_needed()
    init_schema()
    seed_clients_if_needed()
    seed_requirements_if_needed()
    assign_missing_account_owners()
