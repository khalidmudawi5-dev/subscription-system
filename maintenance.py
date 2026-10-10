import os
import re
import sys
import time
import shutil
import zipfile
import tempfile
import subprocess
import urllib.request
from pathlib import Path
from datetime import datetime

from db import connect, DB_NAME

BASE_DIR = Path(__file__).resolve().parent
BACKUP_DIR = BASE_DIR / "backups"
APP_BACKUP_DIR = BACKUP_DIR / "app"
LOG_DIR = BASE_DIR / "logs"
APP_PORT = int(os.getenv("APP_PORT", "5088"))
TASK_NAME = "DS_Production"
# .git مستثنى: ملفاته للقراءة فقط، ونسخه أو استعادته يفشل بـ Permission denied
EXCLUDE_TOP = {".venv", "data", "backups", "updates", "logs", "__pycache__", ".git"}
PRESERVE_FILES = {"settings.cmd"}


def log(msg):
    print(msg, flush=True)


def timestamp():
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def create_app_backup():
    APP_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    target = APP_BACKUP_DIR / f"DS_app_{timestamp()}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for p in BASE_DIR.rglob("*"):
            if not p.is_file():
                continue
            rel = p.relative_to(BASE_DIR)
            if rel.parts and rel.parts[0] in EXCLUDE_TOP:
                continue
            if p.suffix.lower() in {".pyc"}:
                continue
            z.write(p, rel)
    log(f"Application backup: {target}")
    return target


def create_sql_backup():
    # SQL Server writes backups using its service account, so use its configured default backup path.
    try:
        with connect("master", autocommit=True) as con:
            cur = con.cursor()
            cur.execute("SELECT CAST(SERVERPROPERTY('InstanceDefaultBackupPath') AS nvarchar(4000))")
            row = cur.fetchone()
            folder = (row[0] if row else None) or ""
            if not folder:
                log("WARNING: SQL Server default backup path is unavailable. Database backup skipped.")
                return None
            folder = str(folder).rstrip("\\/")
            filename = f"DS_{DB_NAME}_{timestamp()}.bak"
            full_path = folder + "\\" + filename
            safe_db = re.sub(r"[^A-Za-z0-9_]", "", DB_NAME)
            if safe_db != DB_NAME:
                raise RuntimeError("Unsafe database name")
            safe_path = full_path.replace("'", "''")
            sql = f"BACKUP DATABASE [{safe_db}] TO DISK=N'{safe_path}' WITH COPY_ONLY, INIT, CHECKSUM, STATS=10"
            cur.execute(sql)
            while cur.nextset():
                pass
            log(f"SQL Server backup: {full_path}")
            return full_path
    except Exception as exc:
        log(f"WARNING: SQL Server backup was not created: {exc}")
        return None


def backup_all():
    app_backup = create_app_backup()
    db_backup = create_sql_backup()
    return app_backup, db_backup


def task_exists():
    result = subprocess.run(["schtasks", "/Query", "/TN", TASK_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return result.returncode == 0


def stop_server(port=APP_PORT):
    if task_exists():
        subprocess.run(["schtasks", "/End", "/TN", TASK_NAME], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1)
    try:
        output = subprocess.check_output(["netstat", "-ano", "-p", "tcp"], text=True, errors="ignore")
    except Exception:
        output = ""
    pids = set()
    needle = f":{port}"
    for line in output.splitlines():
        if "LISTENING" not in line.upper() or needle not in line:
            continue
        parts = line.split()
        if parts and parts[-1].isdigit():
            pids.add(parts[-1])
    for pid in pids:
        subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if pids:
        log(f"Stopped DS process(es): {', '.join(sorted(pids))}")
    time.sleep(2)


def start_server():
    if task_exists():
        result = subprocess.run(["schtasks", "/Run", "/TN", TASK_NAME], capture_output=True, text=True, errors="ignore")
        if result.returncode == 0:
            log("Started DS using Windows background task.")
            return
    vbs = BASE_DIR / "start_production_hidden.vbs"
    if vbs.exists():
        subprocess.Popen(["wscript.exe", str(vbs)], cwd=str(BASE_DIR), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("Started DS in hidden mode.")
    else:
        subprocess.Popen(["cmd.exe", "/c", str(BASE_DIR / "start_production_only.bat")], cwd=str(BASE_DIR), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("Started DS.")


def health_check(timeout=60):
    url = f"http://127.0.0.1:{APP_PORT}/healthz"
    deadline = time.time() + timeout
    last_error = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as res:
                body = res.read().decode("utf-8", errors="ignore")
                if res.status == 200 and body.strip() == "ok":
                    return True, "OK"
        except Exception as exc:
            last_error = str(exc)
        time.sleep(2)
    return False, last_error


def normalize_update_root(extract_dir: Path):
    children = [p for p in extract_dir.iterdir() if p.name not in {"__MACOSX"}]
    if len(children) == 1 and children[0].is_dir():
        candidate = children[0]
        if (candidate / "app.py").exists() or (candidate / "templates").exists():
            return candidate
    return extract_dir


def copy_update_files(source: Path):
    for p in source.rglob("*"):
        rel = p.relative_to(source)
        if not rel.parts:
            continue
        if rel.parts[0] in EXCLUDE_TOP:
            continue
        if rel.as_posix() in PRESERVE_FILES:
            continue
        dest = BASE_DIR / rel
        if p.is_dir():
            dest.mkdir(parents=True, exist_ok=True)
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, dest)


def restore_app_backup(backup_zip: Path):
    with tempfile.TemporaryDirectory(prefix="ds_restore_") as td:
        with zipfile.ZipFile(backup_zip, "r") as z:
            z.extractall(td)
        source = Path(td)
        # Do not touch persistent data or local settings.
        copy_update_files(source)
    log(f"Restored application backup: {backup_zip}")


def validate_code():
    result = subprocess.run([sys.executable, "-m", "py_compile", str(BASE_DIR / "app.py"), str(BASE_DIR / "production_server.py")], capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr or result.stdout or "Python compile check failed")


def update_from_zip(zip_path: Path):
    zip_path = zip_path.expanduser().resolve()
    if not zip_path.exists() or zip_path.suffix.lower() != ".zip":
        raise RuntimeError("Update ZIP file was not found.")
    log("1/6 Creating backups...")
    app_backup, _ = backup_all()
    log("2/6 Stopping DS...")
    stop_server()
    try:
        log("3/6 Extracting update...")
        with tempfile.TemporaryDirectory(prefix="ds_update_") as td:
            with zipfile.ZipFile(zip_path, "r") as z:
                z.extractall(td)
            source = normalize_update_root(Path(td))
            copy_update_files(source)
        log("4/6 Validating code...")
        validate_code()
        log("5/6 Starting DS...")
        start_server()
        ok, message = health_check()
        if not ok:
            raise RuntimeError(f"Health check failed: {message}")
        log("6/6 Update completed successfully. Public URL remains unchanged.")
        return True
    except Exception as exc:
        log(f"UPDATE FAILED: {exc}")
        log("Rolling back application files...")
        stop_server()
        restore_app_backup(app_backup)
        start_server()
        ok, message = health_check()
        log("Rollback health check: " + ("OK" if ok else f"FAILED: {message}"))
        raise


def latest_backup():
    APP_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(APP_BACKUP_DIR.glob("DS_app_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def rollback(backup_path=None):
    backup = Path(backup_path).resolve() if backup_path else latest_backup()
    if not backup or not backup.exists():
        raise RuntimeError("No application backup was found.")
    stop_server()
    restore_app_backup(backup)
    validate_code()
    start_server()
    ok, message = health_check()
    if not ok:
        raise RuntimeError(f"Rollback completed but health check failed: {message}")
    log("Rollback completed successfully. Database data was not rolled back.")


def main():
    if len(sys.argv) < 2:
        print("Usage: maintenance.py backup | update <zip> | rollback [backup.zip]")
        return 2
    cmd = sys.argv[1].lower()
    try:
        if cmd == "backup":
            backup_all()
        elif cmd == "update":
            if len(sys.argv) < 3:
                raise RuntimeError("Provide the update ZIP path.")
            update_from_zip(Path(sys.argv[2]))
        elif cmd == "rollback":
            rollback(sys.argv[2] if len(sys.argv) > 2 else None)
        else:
            raise RuntimeError("Unknown command")
        return 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
