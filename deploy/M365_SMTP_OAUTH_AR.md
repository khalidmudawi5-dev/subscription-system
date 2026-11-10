# إرسال بريد DS عبر Microsoft 365 بـ OAuth (بدل كلمة المرور)

**لماذا؟** Microsoft توقف الدخول بكلمة المرور (Basic auth) لـ SMTP **افتراضيًا نهاية ديسمبر 2026**، وستلغيه نهائيًا لاحقًا. بعدها يظهر الخطأ `550 5.7.30 Basic authentication is not supported`.

**مزايا OAuth:**
- لا يحتاج كلمة مرور الحساب.
- لا يتأثر بالتحقق بخطوتين (MFA) ولا بـ Security defaults.
- صلاحية التطبيق محصورة في صندوق بريد واحد فقط.

**المدة:** حوالي 15 دقيقة. **المطلوب:** صلاحية Global Admin، أو Application Admin + Exchange Admin.

---

## 1) تسجيل التطبيق في Microsoft Entra

1. افتح **entra.microsoft.com** ← **Applications ← App registrations ← New registration**.
   - **Name:** `DS Mailer`
   - **Supported account types:** *Accounts in this organizational directory only (Single tenant)*
   - **Redirect URI:** اتركه فارغًا ← **Register**
2. من صفحة **Overview** للتطبيق، انسخ:
   - **Application (client) ID** ← هذا هو `Client ID` في DS
   - **Directory (tenant) ID** ← هذا هو `Tenant ID` في DS
3. **Certificates & secrets ← Client secrets ← New client secret**:
   - المدة: 24 شهرًا (الحد الأقصى). **اكتب تاريخ الانتهاء في التقويم.**
   - انسخ عمود **Value** فورًا، فلا يظهر مرة أخرى. لا تنسخ *Secret ID*.
4. **API permissions ← Add a permission ← APIs my organization uses**:
   - ابحث عن **Office 365 Exchange Online** ← **Application permissions** ← اختر **SMTP.SendAsApp** ← **Add permissions**.
   - اضغط **Grant admin consent for ...** ← تظهر علامة ✅ خضراء.

## 2) ربط التطبيق بصندوق البريد في Exchange Online

1. من **Entra ← Enterprise applications** ← افتح `DS Mailer` ← انسخ **Object ID**.
   ⚠️ هذا Object ID الخاص بـ *Enterprise application*، وهو **غير** Object ID الموجود في صفحة App registrations.
2. افتح PowerShell كمسؤول:
   ```powershell
   Install-Module ExchangeOnlineManagement -Scope CurrentUser   # مرة واحدة فقط
   Connect-ExchangeOnline

   # 1) تعريف التطبيق داخل Exchange
   New-ServicePrincipal -AppId <Client ID> -ObjectId <Enterprise app Object ID> -DisplayName "DS Mailer"

   # 2) السماح له بالإرسال من صندوق ds@ فقط
   Add-MailboxPermission -Identity "ds@worldofss.com" -User <Enterprise app Object ID> -AccessRights FullAccess

   # 3) تفعيل SMTP AUTH لهذا الصندوق (مطلوب أيضًا مع OAuth)
   Set-CASMailbox -Identity "ds@worldofss.com" -SmtpClientAuthenticationDisabled $false
   ```
3. قد يأخذ تطبيق الصلاحيات **حتى 30 دقيقة**.

## 3) الإعداد داخل DS

**الإعدادات ← التذكير التلقائي والقنوات ← إعداد البريد الإلكتروني SMTP:**

| الحقل | القيمة |
|---|---|
| طريقة تسجيل الدخول | **Microsoft 365 — OAuth** |
| SMTP Host | `smtp.office365.com` |
| SMTP Port | `587` |
| نوع الحماية | `STARTTLS` |
| اسم المستخدم | `ds@worldofss.com` |
| بريد المرسل | `ds@worldofss.com` (نفس الصندوق) |
| Tenant ID | من الخطوة 1 |
| Client ID | من الخطوة 1 |
| Client Secret | قيمة **Value** من الخطوة 1 |

احفظ، ثم من **إشعارات المشتركين** أرسل **رسالة تجريبية**.

## الأخطاء الشائعة

| الرسالة في DS | السبب والحل |
|---|---|
| `AADSTS7000215: Invalid client secret` | نُسخ *Secret ID* بدل **Value**: أنشئ سرًا جديدًا وانسخ Value |
| `AADSTS7000222 ... expired` | انتهت صلاحية السر: أنشئ سرًا جديدًا وضعه في DS |
| `AADSTS700016 ... not found` | Client ID أو Tenant ID خطأ |
| `AADSTS90002 ... Tenant ... not found` | Tenant ID خطأ (استخدم Directory ID أو `worldofss.com`) |
| `535 5.7.3 Authentication unsuccessful` | التطبيق لم يُربط بالصندوق (الخطوة 2)، أو لم تمر 30 دقيقة، أو اسم المستخدم ليس `ds@` |
| `5.7.139 ... SmtpClientAuthentication is disabled` | نفّذ أمر `Set-CASMailbox` في الخطوة 2 |
| `SendAsDenied` | بريد المرسل يختلف عن صندوق `ds@`: اجعله نفس الصندوق |

## التجديد

السر (Client Secret) ينتهي بعد المدة المختارة، وعندها يتوقف إرسال البريد. قبل الموعد:
1. أنشئ سرًا جديدًا من **Certificates & secrets**.
2. ضعه في DS، واحفظ.
3. احذف السر القديم بعد التأكد أن الإرسال يعمل.
