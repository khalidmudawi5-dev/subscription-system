"""رموز التحقق الثنائي (TOTP — RFC 6238) المتوافقة مع Google Authenticator و Microsoft Authenticator.

مكتبة بايثون القياسية فقط: رمز من 6 أرقام يتغير كل 30 ثانية، ونقبل فرق ±30 ثانية في ساعة الجوال.
"""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

DIGITS = 6
STEP = 30


def generate_secret() -> str:
    """مفتاح سري جديد (160 bit) بصيغة Base32 كما تتوقعه تطبيقات المصادقة."""
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret: str) -> bytes:
    clean = secret.replace(" ", "").upper()
    return base64.b32decode(clean + "=" * (-len(clean) % 8))


def code_at(secret: str, for_time=None) -> str:
    counter = int((time.time() if for_time is None else for_time) // STEP)
    digest = hmac.new(_key(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return str(number % (10 ** DIGITS)).zfill(DIGITS)


def verify(secret: str, code, window: int = 1, for_time=None) -> bool:
    """يتحقق من الرمز (يقبل الأرقام العربية والمسافات)."""
    if not secret:
        return False
    text = str(code or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")).replace(" ", "")
    if len(text) != DIGITS or not text.isdigit():
        return False
    now = time.time() if for_time is None else for_time
    return any(hmac.compare_digest(code_at(secret, now + i * STEP), text) for i in range(-window, window + 1))


def provisioning_uri(secret: str, account: str, issuer: str = "DS") -> str:
    """رابط otpauth:// يُعرض كـ QR لتطبيق المصادقة."""
    label = quote(f"{issuer}:{account}")
    return f"otpauth://totp/{label}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}&period={STEP}"


def pretty_secret(secret: str) -> str:
    return " ".join(secret[i:i + 4] for i in range(0, len(secret), 4))
