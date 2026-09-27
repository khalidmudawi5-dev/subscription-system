# نشر نظام DS مجانًا للعامة عبر Tailscale Funnel

الهدف: إبقاء التطبيق وMicrosoft SQL Server على جهازك، مع توفير رابط HTTPS عام يمكن فتحه من أي مكان.

## المكونات
- Flask application (نفس النظام الحالي)
- Waitress كخادم Production على Windows
- Microsoft SQL Server المحلي كما هو
- Tailscale Funnel لنشر النظام للعامة عبر HTTPS

## الترتيب لأول مرة
1. اقفل أي نسخة قديمة من النظام تعمل على المنفذ 5088.
2. شغّل `run_windows.bat` واتركه يعمل. هذه النسخة تستخدم Waitress بدل Flask development server.
3. شغّل `01_install_tailscale.bat` وثبّت Tailscale وسجّل الدخول بالحساب المجاني.
4. شغّل `02_check_tailscale.bat` وتأكد أن الجهاز Connected.
5. شغّل `03_enable_public_funnel.bat`.
6. سيظهر رابط عام HTTPS شبيهًا بـ:
   `https://your-device.your-tailnet.ts.net`
7. افتح الرابط من جوالك على بيانات الهاتف للتأكد أنه يعمل من خارج شبكة المكتب.

## لجعل Tailscale أكثر ثباتًا بعد إعادة التشغيل
شغّل `06_enable_tailscale_unattended_ADMIN.bat` مرة واحدة كمسؤول.

## لجعل DS يبدأ تلقائيًا بعد تسجيل دخولك إلى Windows
شغّل `07_install_DS_autostart.bat` مرة واحدة.

> ملاحظة مهمة: قاعدة SQL Server تستخدم Windows Authentication، لذلك تشغيل DS تلقائيًا بعد تسجيل دخول مستخدم Windows الحالي هو الخيار الأبسط والأكثر أمانًا في هذه النسخة.

## معرفة الرابط في أي وقت
شغّل `04_public_status.bat`.

## إيقاف النشر العام
شغّل `05_disable_public_funnel.bat`.

## ملاحظات أمنية
- لا تفتح منفذ SQL Server 1433 للإنترنت.
- لا تعمل Port Forwarding للمنفذ 5000 من الراوتر.
- أعطِ كل موظف حسابه الخاص داخل النظام.
- استخدم كلمات مرور قوية.
- ملفات عملاء Odoo لا يمكن تنزيلها أو عرضها إلا بعد تسجيل الدخول للنظام.

## متى يتوقف الرابط؟
الرابط العام يحتاج أن يكون:
- جهاز السيرفر شغالًا.
- الإنترنت متصلًا.
- SQL Server يعمل.
- تطبيق DS يعمل.
- Tailscale متصلًا.
