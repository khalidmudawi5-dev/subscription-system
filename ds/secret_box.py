"""تشفير كلمات السر والمفاتيح المحفوظة في dbo.AppSettings (SMTP، WhatsApp، OAuth، Odoo، Webhook).

- التشفير: Fernet (AES-128-CBC + HMAC-SHA256) من مكتبة cryptography.
- المفتاح خارج قاعدة البيانات: متغير البيئة APP_SETTINGS_KEY، أو الملف data/.settings_key
  (يُنشأ تلقائيًا أول مرة). فلو تسرّبت نسخة من قاعدة البيانات وحدها، تبقى الأسرار مشفّرة.
- القيم المشفّرة تبدأ بـ "enc:v1:". القيم القديمة غير المشفّرة تُقرأ كما هي (توافق كامل)
  وتُشفَّر تلقائيًا عند تشغيل السيرفر (migrate_plaintext_secrets).
- بدون مكتبة cryptography يعمل النظام كما كان (بدون تشفير) ولا يتعطل شيء.

ملف بدون أي استيراد من ds حتى تستخدمه خدمات الخلفية (الإشعارات، مزامنة Odoo) مباشرة.
مهم: انسخ data/.settings_key مع النسخ الاحتياطية؛ بدونه يجب إعادة إدخال كلمات السر.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover - النظام يعمل بدونها (بدون تشفير)
    Fernet = None
    InvalidToken = Exception

PREFIX = "enc:v1:"
SECRET_KEYS = frozenset({
    "smtp_password", "smtp_oauth_client_secret", "whatsapp_access_token",
    "odoo_leads_api_key", "webhook_api_key",
})
KEY_FILE = Path(__file__).resolve().parent.parent / "data" / ".settings_key"

_lock = threading.Lock()
_fernet = None


def available() -> bool:
    return Fernet is not None


def _get_fernet():
    global _fernet
    if _fernet is not None or Fernet is None:
        return _fernet
    with _lock:
        if _fernet is None:
            key = (os.getenv("APP_SETTINGS_KEY") or "").strip()
            if not key:
                if KEY_FILE.exists():
                    key = KEY_FILE.read_text(encoding="utf-8").strip()
                else:
                    key = Fernet.generate_key().decode("ascii")
                    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
                    KEY_FILE.write_text(key, encoding="utf-8")
            _fernet = Fernet(key.encode("ascii"))
    return _fernet


def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def encrypt(value):
    """يشفّر قيمة سرية. الفارغ والمشفّر مسبقًا يبقى كما هو، وبدون المكتبة تُرجع القيمة نفسها."""
    if not value or is_encrypted(value):
        return value
    f = _get_fernet()
    if f is None:
        return value
    return PREFIX + f.encrypt(str(value).encode("utf-8")).decode("ascii")


def decrypt(value):
    """يفك التشفير. قيمة قديمة غير مشفّرة تُرجع كما هي؛ وإذا تعذّر الفك (مفتاح مختلف) يُرجع نص فارغ
    حتى لا تُستخدم سلسلة مشفّرة ككلمة مرور."""
    if not is_encrypted(value):
        return value
    f = _get_fernet()
    if f is None:
        return ""
    try:
        return f.decrypt(value[len(PREFIX):].encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def decrypt_settings(values: dict) -> dict:
    """يفك تشفير مفاتيح الأسرار داخل قاموس إعدادات (يعدّل القاموس نفسه ويُرجعه)."""
    for key in SECRET_KEYS:
        if key in values:
            values[key] = decrypt(values[key])
    return values


def protect(key, value):
    """القيمة كما تُحفظ في القاعدة: الأسرار مشفّرة، وغيرها بدون تغيير."""
    return encrypt(value) if key in SECRET_KEYS else value


def migrate_plaintext_secrets(fetchall, execute) -> int:
    """يشفّر أي سر محفوظ كنص صريح (من إصدارات سابقة). يرجع عدد القيم التي شُفّرت."""
    if not available():
        return 0
    keys = sorted(SECRET_KEYS)
    placeholders = ",".join("?" for _ in keys)
    rows = fetchall(
        f"SELECT SettingKey AS k, SettingValue AS v FROM dbo.AppSettings WHERE SettingKey IN ({placeholders})",
        tuple(keys),
    )
    count = 0
    for row in rows:
        value = row.get("v")
        if value and not is_encrypted(value):
            execute("UPDATE dbo.AppSettings SET SettingValue=?, UpdatedAt=SYSDATETIME() WHERE SettingKey=?",
                    (encrypt(value), row["k"]))
            count += 1
    return count
