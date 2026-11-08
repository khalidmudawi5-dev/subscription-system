"""DS daily backup (server): database + data folder, with retention.

Run by the DS_DailyBackup task (backup_DS_daily.bat) or by hand.

1) Database: BACKUP DATABASE through maintenance.create_sql_backup() (written by SQL Server
   into its default backup folder), then the .bak is moved to DS_BACKUP_DIR\\db.
2) Files: the data folder (attachments, quote files, uploads, secret key) zipped to
   DS_BACKUP_DIR\\files. Logs and the PDF cache are skipped.
3) Files older than DS_BACKUP_KEEP_DAYS (default 14) are deleted from DS_BACKUP_DIR.

Settings (from settings.cmd): DS_BACKUP_DIR (default C:\\DS_Backups), DS_BACKUP_KEEP_DAYS.
Copying DS_BACKUP_DIR off the server (Object Storage / network share) is still required.
Exit code 1 if any part failed, so the task shows a failed result.
"""
import os
import shutil
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

BACKUP_DIR = Path(os.getenv("DS_BACKUP_DIR") or r"C:\DS_Backups")
KEEP_DAYS = max(1, int(os.getenv("DS_BACKUP_KEEP_DAYS") or "14"))
DATA_DIR = ROOT / "data"
LOG_FILE = DATA_DIR / "logs" / "ds_backup.log"
SKIP_IN_DATA = {("logs",), ("quotes", "cache")}


def log(message):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"
    print(line, flush=True)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def backup_database(stamp):
    import maintenance  # uses SQL settings from the environment (settings.cmd)
    source = maintenance.create_sql_backup()
    if not source:
        raise RuntimeError("database backup was not created (see data\\logs for the reason)")
    target_dir = BACKUP_DIR / "db"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / Path(source).name
    shutil.move(source, target)
    log(f"Database backup: {target} ({target.stat().st_size / 1048576:.1f} MB)")


def backup_data(stamp):
    target_dir = BACKUP_DIR / "files"
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"DS_data_{stamp}.zip"
    count = 0
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for path in DATA_DIR.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(DATA_DIR)
            if any(rel.parts[:len(skip)] == skip for skip in SKIP_IN_DATA):
                continue
            try:
                z.write(path, Path("data") / rel)
                count += 1
            except OSError as exc:  # a file locked by the running app
                log(f"  skipped {rel}: {exc}")
    log(f"Data backup: {target} ({count} files, {target.stat().st_size / 1048576:.1f} MB)")


def prune():
    cutoff = time.time() - KEEP_DAYS * 86400
    removed = 0
    for path in BACKUP_DIR.rglob("*"):
        if path.is_file() and path.suffix.lower() in {".bak", ".zip"} and path.stat().st_mtime < cutoff:
            path.unlink()
            removed += 1
    if removed:
        log(f"Removed {removed} backup file(s) older than {KEEP_DAYS} days")


def main():
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log(f"=== DS daily backup started -> {BACKUP_DIR}")
    failed = False
    for step in (backup_database, backup_data):
        try:
            step(stamp)
        except Exception as exc:
            failed = True
            log(f"ERROR in {step.__name__}: {type(exc).__name__}: {exc}")
    try:
        prune()
    except Exception as exc:
        failed = True
        log(f"ERROR while removing old backups: {exc}")
    log("=== DS daily backup finished" + (" WITH ERRORS" if failed else " OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
