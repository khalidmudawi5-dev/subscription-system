# نظام DS — إدارة العملاء والاشتراكات

نظام داخلي لإدارة عملاء رصد وأودو: الاشتراكات والتجديدات، عروض الأسعار، الفواتير الضريبية، الفرص، الدعم الفني، التعاميم، والتقارير. واجهة عربية (RTL) على Microsoft SQL Server.

- الإصدار الحالي: انظر `VERSION.txt`.
- سجل التحديثات بالتفصيل: [`README_AR.md`](README_AR.md).

## التقنيات
- Python + Flask، وخادم Waitress (`production_server.py`).
- Microsoft SQL Server عبر `pyodbc` (ODBC Driver 17/18).
- PDF عبر Chrome/Edge المثبّت (headless)، Excel عبر `openpyxl`، QR عبر `segno`، التشفير عبر `cryptography`.

## هيكل المشروع
| المسار | المحتوى |
|---|---|
| `app.py` | نقطة التشغيل: تجمع الحزمة `ds` وتسجّل الـ hooks. |
| `ds/` | المشترك: الإعدادات، الأمان والجلسات، الصلاحيات (RBAC)، التشفير، 2FA، الإيرادات. |
| `ds/routes/` | أقسام النظام: ملف لكل قسم (العملاء، العروض، الفواتير، الإيرادات، الحساب، ...). |
| `db.py` | الاتصال بقاعدة البيانات والجداول الأساسية. |
| `migrations.py` | تغييرات قاعدة البيانات المرقّمة (من v7.11) — تُطبّق تلقائيًا مرة واحدة. |
| `*_service.py`, `odoo_leads_sync.py` | خدمات الخلفية: الإشعارات، العروض، الفواتير، التجديد، مزامنة Odoo. |
| `templates/`, `static/` | الواجهات (Jinja2) والملفات الثابتة. |
| `tests/` | اختبارات `pytest` (تعمل بدون SQL Server). |
| `deploy/server/` | التشغيل على سيرفر سحابي (IIS + مهام مجدولة + نسخ احتياطي). |

## التشغيل على جهاز Windows
1. انسخ `settings.cmd.example` إلى `settings.cmd` وعدّل بيانات SQL Server.
2. شغّل `run_windows.bat` (ينشئ البيئة ويثبّت المكتبات ويشغّل النظام على المنفذ 5088).
3. للتشغيل التلقائي بالخلفية: `09_install_DS_background_task_ADMIN.bat` كمسؤول.

للنشر على سيرفر: [`DEPLOY_ORACLE_AR.md`](DEPLOY_ORACLE_AR.md) و [`deploy/server/README_SERVER_AR.md`](deploy/server/README_SERVER_AR.md). للرابط العام: [`PUBLIC_DEPLOYMENT_AR.md`](PUBLIC_DEPLOYMENT_AR.md).

## ملفات التشغيل (.bat)
بقيت في نفس مكانها لأن المهام المجدولة والاختصارات المثبّتة على الأجهزة تشير لمساراتها.

| الغرض | الملفات |
|---|---|
| التشغيل والتحديث | `run_windows.bat`, `DS_Update.bat`, `DS_Rollback.bat`, `DS_Backup_Now.bat`, `DS_Status.bat` |
| التشغيل التلقائي بالخلفية | `09_install_DS_background_task_ADMIN.bat`, `10_remove_DS_background_task_ADMIN.bat`, `11_DS_SINGLE_STARTUP_ADMIN.bat`, `RESTART_DS_BACKGROUND.bat` |
| يستخدمها النظام داخليًا (لا تشغّلها يدويًا) | `start_production_only.bat`, `start_production_hidden.vbs`, `start_ds_background.cmd`, `start_ds_hidden.vbs` |
| الرابط العام — Cloudflare | `12_install_public_link_ADMIN.bat`, `13_public_link_status.bat`, `14_remove_public_link_ADMIN.bat` |
| الرابط العام — Tailscale | `01_install_tailscale.bat` … `06_enable_tailscale_unattended_ADMIN.bat` |
| تشخيص وإصلاح | `00_check_DS_port.bat`, `CHECK_NOTIFICATION_SERVICE.bat`, `FIX_PYODBC.bat` |
| قديمة (تحوّل للطريقة الجديدة) | `07_install_DS_autostart.bat`, `08_remove_DS_autostart.bat`, `INSTALL_DS_AUTOSTART.bat`, `REMOVE_DS_AUTOSTART.bat` |

## الاختبارات
```
pip install -r requirements-dev.txt
python -m pyflakes *.py ds/*.py ds/routes/*.py tests/*.py
python -m pytest -q
```

## تغيير على قاعدة البيانات
أضف عنصرًا جديدًا في آخر `MIGRATIONS` داخل `migrations.py` برقم أكبر (مثل `0005_...`)، واكتب SQL آمن للتكرار (`IF COL_LENGTH(...) IS NULL`). لا تعدّل تغييرًا طُبّق سابقًا.
