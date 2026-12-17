"""الإعدادات الثابتة ومتغيرات البيئة — تُقرأ مرة واحدة عند تشغيل النظام."""
import os
from pathlib import Path

APP_VERSION = "7.11.0"
# جذر المشروع (المجلد الذي فيه app.py) — كل المسارات (data, templates, static) نسبةً له
BASE_DIR = Path(__file__).resolve().parent.parent
APP_PORT = int(os.getenv("APP_PORT", "5088"))
TASK_NAME = "DS_Production"

# فعّل APP_SECURE_COOKIES=1 فقط عندما يُفتح النظام عبر HTTPS (مثل Tailscale Funnel).
# تفعيله مع HTTP محلي يمنع المتصفح من إرسال الجلسة فيتعطل الدخول.
SECURE_COOKIES = os.getenv("APP_SECURE_COOKIES", "0") == "1"

# APP_BEHIND_PROXY=1 عند تشغيل النظام خلف IIS/Nginx (رابط الدومين العام): يقرأ عنوان IP
# الحقيقي للمستخدم من X-Forwarded-For والبروتوكول (https) من X-Forwarded-Proto.
# بدونه يظهر كل الزوار كـ 127.0.0.1 فتتعطل حدود الطلبات حسب IP وسجل الأمان.
# لا تفعّله إذا كان النظام يُفتح مباشرة بدون بوابة، وإلا يقدر أي أحد يزوّر عنوانه.
BEHIND_PROXY = os.getenv("APP_BEHIND_PROXY", "0") == "1"

# DS_LOCAL_DESKTOP=1 (الافتراضي): النظام يعمل على جهاز المستخدم نفسه، فأزرار Outlook
# والحافظة تفتح البرامج مباشرة على هذا الجهاز. على سيرفر سحابي اجعلها 0: الأزرار تحمّل
# الرسالة (.eml) أو ملف PDF على جهاز المستخدم بدل تشغيل برامج على السيرفر.
LOCAL_DESKTOP = os.getenv("DS_LOCAL_DESKTOP", "1") == "1"

# APP_SETUP_TOKEN: رمز يُطلب في صفحة إنشاء أول مدير (/setup) عند فتحها من جهاز آخر
# غير السيرفر نفسه. بدون الرمز لا تقبل الصفحة إلا الطلبات من 127.0.0.1.
SETUP_TOKEN = (os.getenv("APP_SETUP_TOKEN") or "").strip()

ERROR_LOG_DIR = BASE_DIR / "data" / "logs"
ERROR_LOG_DIR.mkdir(parents=True, exist_ok=True)
ERROR_LOG_PATH = ERROR_LOG_DIR / "ds_errors.log"
SECURITY_LOG_PATH = ERROR_LOG_DIR / "ds_security.log"

UPLOAD_ROOT = BASE_DIR / "data" / "uploads" / "odoo"
UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
ALLOWED_ATTACHMENT_EXTENSIONS = {"pdf", "xlsx", "xls", "png", "jpg", "jpeg", "webp"}

SECRET_KEY_FILE = BASE_DIR / "data" / ".secret_key"
