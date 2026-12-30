"""نسخ احتياطي كامل (القاعدة + الملفات) في ZIP واحد، واستعادة بعد فحص. الأسرار (.env) لا تدخل النسخة."""
from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import tempfile
import zipfile
from pathlib import Path

from . import config, db

FOLDERS = ("uploads", "cvs")
MAX_TOTAL = 1_000_000_000


class BackupError(Exception):
    pass


def create(prefix: str = "backup") -> Path:
    root = config.data_dir()
    local = db.now().astimezone(config.RIYADH)
    target = root / "backups" / f"{prefix}-{local:%Y%m%d-%H%M%S-%f}.zip"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "portal.db"
        src, dst = db.connect(), sqlite3.connect(copy)
        try:
            src.backup(dst)         # نسخة متسقة حتى أثناء عمل الـ worker
            dst.execute("PRAGMA journal_mode = DELETE")
        finally:
            dst.close()
            src.close()
        files = {"portal.db": copy}
        for folder in FOLDERS:
            files.update({f"{folder}/{f.name}": f for f in (root / folder).iterdir() if f.is_file()})
        sums = {}
        part = target.with_suffix(".part")
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as box:
            for name, path in files.items():
                data = path.read_bytes()
                sums[name] = hashlib.sha256(data).hexdigest()
                box.writestr(name, data)
            box.writestr("manifest.json", json.dumps({"app": "job-portal", "schema": db.SCHEMA_VERSION, "at": db.iso(), "files": sums}))
        part.replace(target)
    return target


def nightly() -> Path:
    path = create("auto")
    keep = config.env_int("BACKUP_KEEP", 14, 3, 365)
    for old in sorted((config.data_dir() / "backups").glob("auto-*.zip"))[:-keep]:
        old.unlink(missing_ok=True)     # الآلية فقط؛ النسخ اليدوية لا تُحذف أبدًا
    return path


def read(data: bytes) -> dict[str, bytes]:
    """يفحص النسخة كاملة قبل لمس أي بيانات حالية."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as box:
            if sum(i.file_size for i in box.infolist()) > MAX_TOTAL:
                raise BackupError("النسخة أكبر من المسموح")
            files = {i.filename: box.read(i) for i in box.infolist() if not i.is_dir()}
            manifest = json.loads(files.pop("manifest.json"))
    except (zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise BackupError("الملف ليس نسخة احتياطية صالحة من البوابة") from exc
    if manifest.get("app") != "job-portal" or "portal.db" not in files:
        raise BackupError("الملف ليس نسخة احتياطية صالحة من البوابة")
    if manifest.get("schema", 0) > db.SCHEMA_VERSION:
        raise BackupError("النسخة من إصدار أحدث. حدّث البوابة أولًا")
    if set(manifest.get("files", {})) != set(files):
        raise BackupError("محتويات النسخة لا تطابق الفهرس")
    for name, body in files.items():
        if name != "portal.db" and not re.fullmatch(r"(?:uploads|cvs)/[0-9a-f]{32}\.(?:pdf|docx)", name):
            raise BackupError("النسخة تحتوي ملفًا غير متوقع")
        if hashlib.sha256(body).hexdigest() != manifest["files"][name]:
            raise BackupError(f"ملف تالف داخل النسخة: {name}")
    return files


def restore(data: bytes) -> Path:
    """يستبدل البيانات الحالية بعد حفظ نسخة أمان منها. يرجع مسار نسخة الأمان."""
    files = read(data)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        path = Path(tmp) / "in.db"
        path.write_bytes(files.pop("portal.db"))
        src = sqlite3.connect(path)
        try:
            try:
                good = src.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
                version = src.execute("PRAGMA user_version").fetchone()[0]
                src.execute("SELECT 1 FROM profile, applications LIMIT 1").fetchall()
            except sqlite3.DatabaseError as exc:
                raise BackupError("قاعدة البيانات داخل النسخة تالفة") from exc
            if not good or version != db.SCHEMA_VERSION:
                raise BackupError("قاعدة البيانات داخل النسخة غير متوافقة")
            safety = create("before-restore")
            root = config.data_dir()
            for name, body in files.items():        # الملفات أولًا: أسماؤها فريدة فلا تطغى على شيء
                (root / name).write_bytes(body)
            dst = db.connect()
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    return safety
