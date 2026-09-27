تحديث إصلاح Python 3.14 وتصدير PDF

1) أوقف النظام وأغلق نافذة CMD.
2) انسخ الملفات app.py و requirements.txt و run_windows.bat إلى مجلد مشروعك الحالي واستبدل الملفات القديمة.
3) لا تحذف مجلد data ولا settings.cmd ولا قاعدة SQL Server.
4) شغل run_windows.bat من جديد.

التحديث يحذف الاعتماد على reportlab / arabic-reshaper / python-bidi.
إنشاء PDF يستخدم Google Chrome أو Microsoft Edge المثبت على Windows، لذلك لا يحتاج Visual Studio أو Rust.
تصدير Excel يبقى عبر openpyxl.
