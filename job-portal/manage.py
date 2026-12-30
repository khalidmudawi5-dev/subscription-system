"""أوامر الإدارة:
  python manage.py init            ينشئ .env وقاعدة البيانات
  python manage.py set-password    يحفظ hash كلمة المرور في .env
  python manage.py check           يفحص الإعدادات والمتصفح
  python manage.py backup          نسخة احتياطية الآن
  python manage.py restore FILE    استعادة نسخة بعد التأكيد
"""
from __future__ import annotations

import getpass
import secrets
import shutil
import sys
from pathlib import Path

from portal import backup, config, db, pdf, sources, translate
from portal.security import hash_password


def _write_env(key: str, value: str) -> None:
    path = config.ENV_FILE
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.is_file() else []
    row = f"{key}={value}"
    for i, line in enumerate(lines):
        if line.split("=", 1)[0].strip() == key:
            lines[i] = row
            break
    else:
        lines.append(row)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)


def init() -> None:
    if not config.ENV_FILE.exists():
        shutil.copy(config.BASE_DIR / ".env.example", config.ENV_FILE)
        print("أُنشئ ملف .env")
    if not config.env("PORTAL_SECRET_KEY"):
        _write_env("PORTAL_SECRET_KEY", secrets.token_hex(32))
    db.init()
    print("قاعدة البيانات جاهزة:", db.db_path())


def set_password() -> None:
    first = getpass.getpass("كلمة المرور الجديدة (12 حرفًا على الأقل، لن تظهر أثناء الكتابة): ")
    if len(first) < 12:
        sys.exit("كلمة المرور أقصر من 12 حرفًا.")
    if first != getpass.getpass("أعد كتابتها: "):
        sys.exit("الكلمتان غير متطابقتين.")
    _write_env("PORTAL_PASSWORD_HASH", hash_password(first))
    print("حُفظت. أعد تشغيل البوابة لتعمل كلمة المرور الجديدة.")


def check() -> None:
    try:
        print("المتصفح لإنشاء PDF:", pdf.browser())
    except pdf.PdfError as exc:
        print("المتصفح لإنشاء PDF: ناقص -", exc)
    print("كلمة المرور:", "مضبوطة" if config.env("PORTAL_PASSWORD_HASH") else "ناقصة - شغّل set-password")
    for kind in ("mail", "jsearch", "jooble"):
        print(f"{sources.KINDS[kind]}:", sources.missing(kind) or "مضبوط")
    print("Telegram:", "مضبوط" if config.telegram_ready() else "غير مضبوط")
    print("إرسال البريد:", "مضبوط" if config.smtp_ready() else "غير مضبوط")
    print("الترجمة:", translate.provider() or "غير مضبوطة")


def main() -> None:
    config.utf8_console()
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "init":
        init()
    elif command == "set-password":
        set_password()
    elif command == "check":
        check()
    elif command == "backup":
        db.init()
        print("النسخة:", backup.create())
    elif command == "restore" and len(sys.argv) == 3:
        db.init()
        if input("سيستبدل هذا بياناتك الحالية (مع حفظ نسخة أمان). اكتب نعم للمتابعة: ").strip() != "نعم":
            sys.exit("أُلغيت العملية.")
        print("تمت الاستعادة. نسخة الأمان:", backup.restore(Path(sys.argv[2]).read_bytes()))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
