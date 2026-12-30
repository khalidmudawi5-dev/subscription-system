"""إعدادات البوابة. كل سر يُقرأ من البيئة أو ملف .env، ولا يُكتب في الكود أو قاعدة البيانات."""
from __future__ import annotations

import os
import sys
from datetime import timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = Path(os.environ.get("PORTAL_ENV_FILE") or BASE_DIR / ".env")
# الرياض UTC+3 طوال السنة (لا توقيت صيفي)، فلا نحتاج حزمة tzdata على Windows.
RIYADH = timezone(timedelta(hours=3))


def parse_env(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key.strip()] = value
    return out


def load_env() -> None:
    if ENV_FILE.is_file():
        for key, value in parse_env(ENV_FILE.read_text(encoding="utf-8-sig")).items():
            if not os.environ.get(key):
                os.environ[key] = value


load_env()


def env(name: str, default: str = "") -> str:
    # قيمة فارغة في .env تعني "غير مضبوط"، فنرجع للافتراضي.
    return os.environ.get(name, "").strip() or default


def env_int(name: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(env(name, str(default)))))
    except ValueError:
        return default


def env_bool(name: str, default: bool = False) -> bool:
    return env(name, "1" if default else "0").lower() in ("1", "true", "yes", "on")


def data_dir() -> Path:
    path = Path(env("PORTAL_DATA_DIR", str(BASE_DIR / "data")))
    if not path.is_absolute():
        path = BASE_DIR / path
    for sub in ("", "uploads", "cvs", "backups"):
        (path / sub).mkdir(parents=True, exist_ok=True)
    return path


def search_interval_hours() -> int:
    return env_int("SEARCH_INTERVAL_HOURS", 4, 3, 4)


def smtp_ready() -> bool:
    return bool(env("SMTP_HOST") and env("SMTP_FROM"))


def imap_ready() -> bool:
    return bool(env("IMAP_HOST") and env("IMAP_USER") and env("IMAP_PASSWORD"))


def telegram_ready() -> bool:
    return bool(env("TELEGRAM_BOT_TOKEN") and env("TELEGRAM_CHAT_ID"))


def utf8_console() -> None:
    """نافذة cmd في Windows قد لا تدعم العربية، والطباعة لا يجوز أن توقف الخدمة."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
