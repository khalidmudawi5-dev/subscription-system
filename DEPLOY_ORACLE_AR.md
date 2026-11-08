# رفع نظام DS على سيرفر Oracle Cloud (Windows Server + SQL Server)

الهدف: يفتح الجميع النظام من رابط ثابت مثل `https://ds.worldofss.com` بدل Tailscale/Cloudflare.

> **لمسؤول الاستضافة:** الدليل المحدَّث مع السكربتات الجاهزة في
> [`deploy/server/README_SERVER_AR.md`](deploy/server/README_SERVER_AR.md). يتضمن:
> - تشغيلًا تلقائيًا مع إقلاع السيرفر.
> - إعداد IIS بسكربت.
> - نسخًا احتياطيًا يوميًا، وفحص الحالة، والتحديث.
>
> هذا الملف يبقى للشرح العام.

```
المستخدم ──HTTPS 443──▶ IIS (شهادة SSL) ──▶ http://127.0.0.1:5088 (DS / waitress) ──▶ SQL Server (localhost)
```

---

## 1) Oracle Cloud (من لوحة OCI)

1. **Reserved Public IP**: اربط السيرفر بعنوان IP محجوز حتى لا يتغير بعد إعادة التشغيل.
2. **Security List / NSG** للشبكة: أضف Ingress للمنفذين **443** و **80** (من `0.0.0.0/0`).
   - لا تفتح **5088** (منفذ النظام) ولا **1433** (SQL Server) للعامة.
   - **3389 (RDP)**: افتحه فقط لعناوين IP مكتبكم، أو استخدم OCI Bastion.
3. **DNS**: أنشئ سجل `A` للنطاق الفرعي (مثل `ds.worldofss.com`) يشير إلى الـ IP المحجوز.

## 2) تجهيز Windows Server

ثبّت بالترتيب:

| البرنامج | ملاحظة |
|---|---|
| Python 3.12 (64-bit) | فعّل خيار *Add to PATH* |
| Microsoft ODBC Driver 18 for SQL Server | للاتصال بقاعدة البيانات |
| Microsoft Edge أو Google Chrome | لإنشاء ملفات PDF (Edge موجود غالبًا في Windows Server 2022) |
| IIS + **URL Rewrite** + **Application Request Routing (ARR)** | البوابة الأمامية بـ HTTPS |
| **win-acme** | شهادة Let's Encrypt مجانية وتجديد تلقائي |

**Windows Firewall**: اسمح بالدخول على 80 و 443 فقط (IIS يضيفها غالبًا تلقائيًا).

## 3) قاعدة البيانات

1. على جهازك الحالي: SSMS ← قاعدة `RASD_SUBSCRIPTIONS` ← **Tasks ← Back Up** (ملف `.bak`).
2. انسخ الملف للسيرفر، ثم في SSMS على السيرفر: **Restore Database** بنفس الاسم.
3. يُفضّل مستخدم SQL خاص بالنظام (بدل Windows Authentication):
   ```sql
   CREATE LOGIN ds_app WITH PASSWORD = 'كلمة-مرور-قوية';
   USE RASD_SUBSCRIPTIONS;
   CREATE USER ds_app FOR LOGIN ds_app;
   ALTER ROLE db_owner ADD MEMBER ds_app;
   ```
4. اترك SQL Server يستمع على `localhost` فقط (لا حاجة لفتحه للخارج).

## 4) ملفات النظام

1. انسخ مجلد النظام كاملًا للسيرفر، مثل `C:\DS\Subscription System`
   - **مهم**: انسخ مجلد `data` (المرفقات، ملفات العروض، السجلات) و `static\quote` (الشعارات والتوقيع).
   - لا تنسخ `.venv` — أنشئه من جديد على السيرفر.
2. افتح CMD داخل المجلد:
   ```
   python -m venv .venv
   call .venv\Scripts\activate
   pip install -r requirements.txt
   ```
3. أنشئ `settings.cmd` (انسخه من `settings.cmd.example`) واضبط:
   ```
   set SQL_SERVER=localhost,1433
   set SQL_DATABASE=RASD_SUBSCRIPTIONS
   set SQL_USER=ds_app
   set SQL_PASSWORD=كلمة-مرور-قوية
   set APP_PORT=5088

   set APP_HOST=127.0.0.1
   set APP_BEHIND_PROXY=1
   set DS_LOCAL_DESKTOP=0
   set APP_SECURE_COOKIES=1
   ```
   | المتغير | معناه |
   |---|---|
   | `APP_HOST=127.0.0.1` | النظام لا يُفتح مباشرة من الخارج — فقط عبر IIS |
   | `APP_BEHIND_PROXY=1` | يقرأ عنوان المستخدم الحقيقي و HTTPS من IIS |
   | `DS_LOCAL_DESKTOP=0` | زر Outlook يحمّل الرسالة جاهزة على جهاز المستخدم، وزر واتساب يحمّل PDF (بدل فتحها على السيرفر) |
   | `APP_SECURE_COOKIES=1` | الدخول يعمل عبر HTTPS فقط (إلزامي مع الرابط العام) |
4. جرّب التشغيل:
   ```
   call settings.cmd
   call .venv\Scripts\activate
   python production_server.py
   ```
   وافتح على السيرفر نفسه: `http://127.0.0.1:5088`

## 5) IIS (البوابة + HTTPS)

1. IIS Manager ← اسم السيرفر ← **Application Request Routing Cache** ← *Server Proxy Settings* ← فعّل **Enable proxy** ← Apply.
2. URL Rewrite ← *View Server Variables* ← أضف: `HTTP_X_FORWARDED_PROTO`.
3. أنشئ موقعًا جديدًا (مثل `DS`) مجلده فارغ (مثل `C:\inetpub\ds`)، Binding: `http` بالنطاق `ds.worldofss.com`.
4. ضع فيه هذا الملف `web.config`:
   ```xml
   <?xml version="1.0" encoding="UTF-8"?>
   <configuration>
     <system.webServer>
       <rewrite>
         <rules>
           <rule name="HTTP to HTTPS" stopProcessing="true">
             <match url="(.*)" />
             <conditions><add input="{HTTPS}" pattern="off" /></conditions>
             <action type="Redirect" url="https://{HTTP_HOST}/{R:1}" redirectType="Permanent" />
           </rule>
           <rule name="DS proxy" stopProcessing="true">
             <match url="(.*)" />
             <serverVariables>
               <set name="HTTP_X_FORWARDED_PROTO" value="https" />
             </serverVariables>
             <action type="Rewrite" url="http://127.0.0.1:5088/{R:1}" />
           </rule>
         </rules>
       </rewrite>
       <security>
         <requestFiltering>
           <requestLimits maxAllowedContentLength="31457280" />
         </requestFiltering>
       </security>
     </system.webServer>
   </configuration>
   ```
5. شغّل **win-acme** (`wacs.exe`) ← اختر موقع `DS` ← تُضاف شهادة HTTPS وتتجدد تلقائيًا.

## 6) التشغيل التلقائي مع السيرفر

شغّل `09_install_DS_background_task_ADMIN.bat` كمسؤول، ثم من **Task Scheduler** عدّل المهمة `DS_Production`:
- Triggers: غيّرها إلى **At startup** (بدل At log on — السيرفر غالبًا بدون مستخدم مسجّل).
- General: **Run whether user is logged on or not** + **Run with highest privileges**.

## 7) إعدادات داخل النظام (بعد أول دخول)

- **الإعدادات ← عروض الأسعار ← الرابط العام للنظام**: `https://ds.worldofss.com`
  (حتى تكون روابط العملاء والواتساب على النطاق الجديد).
- **الإعدادات ← التذكير التلقائي والقنوات ← SMTP**: حساب Microsoft 365 مثلًا
  `smtp.office365.com` — منفذ `587` — `TLS`. (Oracle يمنع المنفذ 25.)
- أوقف Tailscale Funnel / Cloudflare على جهازك القديم بعد التأكد.

## 8) النسخ الاحتياطي

- SQL Server Agent (أو Task Scheduler مع `sqlcmd`): نسخة يومية من القاعدة.
- انسخ مجلد `data` يوميًا.
- انقل النسخ خارج السيرفر: **OCI Object Storage** أو مجلد شبكة.

## قائمة تحقق قبل الإعلان للفريق

- [ ] `https://ds.worldofss.com` يفتح بقفل HTTPS، و `http://` يحوّل تلقائيًا.
- [ ] تسجيل الدخول يعمل.
- [ ] تحميل PDF عرض سعر يعمل (يعني Edge/Chrome موجود).
- [ ] زر «فتح الرسالة في Outlook» يحمّل ملف `.eml` يفتح بالقالب.
- [ ] «إرسال مباشر» عبر SMTP يصل للعميل والنسخ (CC).
- [ ] رابط العميل للموافقة/الرفض يفتح من جوال خارج الشبكة.
- [ ] إعادة تشغيل السيرفر ← النظام يرجع يشتغل تلقائيًا.
