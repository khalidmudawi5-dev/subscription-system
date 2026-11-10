# دليل مسؤول الاستضافة: تشغيل نظام DS على سيرفر Windows بدومين وشهادة HTTPS

```
المستخدم ──HTTPS 443──▶ IIS (الشهادة) ──▶ http://127.0.0.1:5088 (DS) ──▶ SQL Server (localhost)
```

كل الملفات المذكورة هنا في المجلد `deploy\server\` داخل مجلد النظام.

| الملف | الغرض | متى |
|---|---|---|
| `settings.server.cmd.example` | قالب إعدادات السيرفر ← يُنسخ إلى `settings.cmd` | مرة واحدة |
| `configure_IIS_for_DS_ADMIN.bat` | يجهّز IIS (البوابة) وينشئ الموقع ويضع `web.config` | مرة واحدة |
| `web.config` | إعداد IIS: تحويل HTTP إلى HTTPS، تمرير الطلبات للنظام، HSTS | ينسخه السكربت السابق |
| `install_DS_server_tasks_ADMIN.bat` | مهمتان: تشغيل النظام مع إقلاع السيرفر + نسخة احتياطية يومية | مرة واحدة |
| `backup_DS_daily.bat` / `daily_backup.py` | النسخة الاحتياطية: القاعدة + مجلد `data` | يوميًا 02:00 تلقائيًا |
| `status_DS_server.bat` | فحص سريع: المهام، النظام، HTTPS، انتهاء الشهادة، آخر نسخة | عند الحاجة |
| `update_DS_server_ADMIN.bat` | تحديث النظام من git مع نسخة احتياطية ورجوع تلقائي | عند كل تحديث |

> ملف `09_install_DS_background_task_ADMIN.bat` في جذر المشروع **لا يُستخدم على السيرفر**، لأنه يشغّل النظام فقط عند تسجيل دخول مستخدم.

---

## 1) السيرفر والشبكة

- **النظام:** Windows Server 2019 أو 2022، بحد أدنى **2 vCPU و8GB RAM** و60GB قرص.
- **عنوان IP ثابت** (Reserved / Static Public IP).
- **المنافذ المفتوحة للعامة:** `80` و `443` فقط.
  - **لا تفتح** `5088` (النظام) ولا `1433` (SQL Server).
  - `3389` (RDP) لعناوين IP المكتب فقط، أو عبر Bastion/VPN.
- **DNS:** سجل `A` للنطاق (مثل `ds.yourcompany.com`) ← IP السيرفر.

## 2) البرامج (بالترتيب)

1. **IIS** (دور Web Server) مع **URL Rewrite 2.1** و **Application Request Routing 3.0**.
2. **SQL Server** (Express مجاني حتى 10GB للقاعدة، أو نسخة مرخصة) + **SSMS**.
3. **Microsoft ODBC Driver 18 for SQL Server**.
4. **Python 3.12 (64-bit)** مع خيار *Add to PATH*.
5. **Microsoft Edge** (موجود غالبًا) ← يستخدمه النظام لإنشاء ملفات PDF.
6. **win-acme** (`wacs.exe`) ← شهادة Let's Encrypt المجانية وتجديدها التلقائي.
7. **Git** (اختياري، يسهّل التحديثات).

## 3) قاعدة البيانات

1. استرجع ملف `.bak` المستلم من الجهاز الحالي: SSMS ← **Restore Database** باسم `RASD_SUBSCRIPTIONS`.
2. أنشئ مستخدم SQL للنظام. هذا **إلزامي**، لأن مهمة التشغيل تعمل بحساب SYSTEM ولا تستطيع الدخول بـ Windows Authentication:
   ```sql
   CREATE LOGIN ds_app WITH PASSWORD = 'كلمة-مرور-قوية-وطويلة';
   USE RASD_SUBSCRIPTIONS;
   CREATE USER ds_app FOR LOGIN ds_app;
   ALTER ROLE db_owner ADD MEMBER ds_app;
   ```
   (`db_owner` مطلوب لأن النظام يضيف الجداول الجديدة عند التحديثات، ولأخذ النسخة الاحتياطية.)
3. فعّل **SQL Server and Windows Authentication mode** من خصائص السيرفر في SSMS، ثم أعد تشغيل خدمة SQL Server.
4. فعّل TCP/IP على المنفذ 1433 (SQL Server Configuration Manager). يبقى المنفذ مغلقًا من الخارج.

## 4) ملفات النظام

1. انسخ مجلد النظام إلى مثل `C:\DS\Subscription System` (أو `git clone` من المستودع).
   - **انسخ** مجلد `data` كاملًا (المرفقات وملفات العروض والمفتاح السري) و `static\quote`.
   - **لا تنسخ:** `.venv`، ملفات `*.rar` و `*.zip` و `*.bak`، مجلد `backups`، مجلد `DS_update_forgot_ratelimit`.
2. أنشئ بيئة Python:
   ```
   cd "C:\DS\Subscription System"
   python -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
3. انسخ `deploy\server\settings.server.cmd.example` إلى جذر المشروع باسم **`settings.cmd`**، وعدّل:
   `SQL_PASSWORD`، و `APP_PUBLIC_URL` (رابط الدومين بـ https)، و `DS_BACKUP_DIR` إن أردت مكانًا آخر.
4. تجربة يدوية سريعة:
   ```
   call settings.cmd
   .venv\Scripts\python production_server.py
   ```
   افتح على السيرفر `http://127.0.0.1:5088/healthz` ← يجب أن يظهر `ok`. ثم أغلق النافذة (Ctrl+C).
5. إذا كانت القاعدة **فاضية** (بدون مستخدمين): افتح `http://127.0.0.1:5088/setup` **من السيرفر نفسه** لإنشاء أول مدير.

## 5) التشغيل التلقائي والنسخ الاحتياطي

شغّل كمسؤول: **`deploy\server\install_DS_server_tasks_ADMIN.bat`**

- **`DS_Production`:** يشغّل النظام بعد دقيقة من إقلاع السيرفر، بحساب SYSTEM، بدون تسجيل دخول. إذا توقف يُعاد تشغيله كل دقيقة.
- **`DS_DailyBackup`:** كل يوم 02:00:
  - نسخة من القاعدة (`.bak`).
  - ضغط مجلد `data`.
  - حذف ما هو أقدم من 14 يومًا.
  - المكان: `C:\DS_Backups`.

> ⚠️ النسخ على نفس السيرفر لا تكفي: انقل `C:\DS_Backups` يوميًا خارج السيرفر (Object Storage / مجلد شبكة / أداة النسخ لدى المزوّد).

## 6) IIS والشهادة

1. شغّل كمسؤول:
   ```
   deploy\server\configure_IIS_for_DS_ADMIN.bat ds.yourcompany.com
   ```
   السكربت:
   - يفعّل ARR proxy.
   - يرفع المهلة إلى 3 دقائق، لأن إنشاء ملفات PDF قد يأخذ وقتًا.
   - يمرر عنوان المستخدم الحقيقي **بدون رقم المنفذ**.
   - ينشئ الموقع `DS` في `C:\inetpub\ds` ومعه `web.config`.
2. تأكد أن سجل DNS يشير للسيرفر، ثم شغّل **win-acme** كمسؤول: `N` ← اختر الموقع `DS`.
   تُضاف الشهادة وربط https، وتتجدد تلقائيًا عبر مهمة مجدولة يضيفها win-acme.
3. افتح من جهاز خارجي: `https://ds.yourcompany.com/healthz` ← `ok`، و `http://...` يتحوّل إلى https.

## 7) داخل النظام (يعملها مدير النظام بعد أول دخول)

- **الإعدادات ← عروض الأسعار ← الرابط العام للنظام:** `https://ds.yourcompany.com`
- **الإعدادات ← التذكير التلقائي والقنوات ← SMTP:** `smtp.office365.com` منفذ `587` STARTTLS (المنفذ 25 مغلق عند أغلب المزودين). مع Microsoft 365 اختر طريقة الدخول **OAuth**، لأن الدخول بكلمة المرور يتوقف نهاية ديسمبر 2026. الخطوات في `deploy/M365_SMTP_OAUTH_AR.md`.

## 8) الفحص الدوري

`deploy\server\status_DS_server.bat` يعرض:
- حالة المهمتين.
- النظام وقاعدة البيانات.
- رابط HTTPS، و**عدد الأيام المتبقية على الشهادة**.
- نتيجة آخر نسخة احتياطية، وآخر سطور السجل.

السجلات في `data\logs\`:

| الملف | المحتوى |
|---|---|
| `ds_background.log` | تشغيل النظام |
| `ds_errors.log` | الأخطاء |
| `ds_security.log` | الدخول والقفل |
| `ds_backup.log` | النسخ الاحتياطي |

## 9) التحديثات

- **إذا كان المجلد مستنسخًا بـ git:** شغّل كمسؤول `deploy\server\update_DS_server_ADMIN.bat`. السكربت:
  1. يأخذ نسخة احتياطية.
  2. يسحب آخر نسخة ويثبّت الحزم.
  3. يعيد التشغيل ويتحقق من النظام.
  4. إذا لم يرجع النظام، يعرض الرجوع للنسخة السابقة.

  (إذا ظهر خطأ *dubious ownership* من git: `git config --global --add safe.directory "C:/DS/Subscription System"`)
- **بدون git:** `DS_Update.bat` مع ملف التحديث المضغوط.

## 10) مشاكل شائعة

| العَرَض | السبب الغالب |
|---|---|
| `502` أو `502.3` من IIS | النظام متوقف ← `status_DS_server.bat` وآخر سطور `ds_background.log` |
| `Login failed for user` في السجل | `SQL_USER`/`SQL_PASSWORD` خطأ، أو SQL Authentication غير مفعّل |
| الدخول لا يعمل (يرجع لصفحة الدخول) | الموقع فُتح بـ http بدل https مع `APP_SECURE_COOKIES=1` |
| ملفات PDF تفشل | Edge غير مثبت، أو `APP_PDF_CONCURRENCY` عالية على سيرفر ضعيف |
| `502.3` عند تحميل PDF كبير | مهلة ARR. السكربت يضبطها 3 دقائق؛ تحقق من *Server Proxy Settings* في IIS |
| win-acme يفشل في التحقق | DNS لا يشير للسيرفر بعد، أو المنفذ 80 مغلق |
