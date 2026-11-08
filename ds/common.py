"""دوال مساعدة يستخدمها أكثر من قسم: الرابط العام (Cloudflare/Tailscale)، حالة الصيانة، المدن، سجل التواصل وملاحظات الفرص، ومتصفح PDF."""
import os
import re
import shutil
import subprocess
import time
from datetime import datetime
from pathlib import Path

from db import execute, fetchall, fetchone
from ds.config import APP_PORT, APP_VERSION, BASE_DIR


def get_cities():
    return fetchall("SELECT Id AS id, Name AS name FROM dbo.Cities ORDER BY Name")


def _find_tailscale_exe():
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\\Program Files")) / "Tailscale" / "tailscale.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\\Program Files (x86)")) / "Tailscale" / "tailscale.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Tailscale" / "tailscale.exe",
    ]
    for candidate in candidates:
        if candidate and candidate.exists():
            return str(candidate)
    found = shutil.which("tailscale.exe") or shutil.which("tailscale")
    return found or ""


# السيرفر يشتغل بالخلفية بدون نافذة (start_ds_hidden.vbs)، وتشغيل tailscale.exe
# منه بدون console كان يطلع للمستخدم رسالة "Application Error (0xc0000142)"
# عند فتح صفحة الإعدادات/حالة النظام. CREATE_NO_WINDOW يعطيه console مخفي،
# و stdin=DEVNULL يمنع وراثة مقبض إدخال غير صالح.
_TS_RUN_KW = {"stdin": subprocess.DEVNULL}


if os.name == "nt":
    _TS_RUN_KW["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _tailscale_info():
    exe = _find_tailscale_exe()
    info = {"installed": bool(exe), "connected": False, "public_url": "", "details": ""}
    if not exe:
        return info
    try:
        status = subprocess.run([exe, "status"], capture_output=True, text=True, timeout=5, errors="ignore", **_TS_RUN_KW)
        info["connected"] = status.returncode == 0
        if status.stdout:
            info["details"] = status.stdout.splitlines()[0][:240]
    except Exception as exc:
        info["details"] = str(exc)
    try:
        funnel = subprocess.run([exe, "funnel", "status"], capture_output=True, text=True, timeout=5, errors="ignore", **_TS_RUN_KW)
        output = (funnel.stdout or "") + "\n" + (funnel.stderr or "")
        for line in output.splitlines():
            value = line.strip()
            if value.startswith("https://"):
                info["public_url"] = value.rstrip("/") + "/"
                break
    except Exception:
        pass
    return info


def _latest_app_backup():
    folder = BASE_DIR / "backups" / "app"
    if not folder.exists():
        return None
    backups = sorted(folder.glob("DS_app_*.zip"), key=lambda x: x.stat().st_mtime, reverse=True)
    return backups[0] if backups else None


def _maintenance_status():
    db_ok = False
    db_message = "غير متصل"
    try:
        row = fetchone("SELECT 1 AS ok")
        db_ok = bool(row and row.get("ok") == 1)
        db_message = "متصل" if db_ok else "تعذر التحقق"
    except Exception as exc:
        db_message = str(exc)[:180]
    tailscale = _tailscale_info()
    latest = _latest_app_backup()
    return {
        "version": APP_VERSION,
        "port": APP_PORT,
        "database_ok": db_ok,
        "database_message": db_message,
        "tailscale": tailscale,
        "latest_backup": latest.name if latest else "لا توجد نسخة بعد",
        "latest_backup_time": datetime.fromtimestamp(latest.stat().st_mtime) if latest else None,
    }


def _log_communication(client_id, channel, summary, user_id=None, lead_id=None, direction="outbound"):
    execute("""
        INSERT INTO dbo.CommunicationLog(ClientId,LeadId,Channel,Direction,Summary,UserId)
        VALUES(?,?,?,?,?,?)
    """, (client_id, lead_id, channel, direction, (summary or "").strip() or None, user_id))


def _add_lead_note(lead_id, body, is_system=False, user_id=None):
    if not body:
        return
    execute(
        "INSERT INTO dbo.LeadNotes(LeadId,UserId,Body,IsSystem) VALUES(?,?,?,?)",
        (lead_id, user_id, body, 1 if is_system else 0),
    )


def _report_browser_executable():
    candidates=[]
    for cmd in ("chrome","chrome.exe","msedge","msedge.exe","chromium","chromium.exe"):
        found=shutil.which(cmd)
        if found: candidates.append(Path(found))
    pf=os.environ.get("PROGRAMFILES",r"C:\\Program Files")
    pfx=os.environ.get("PROGRAMFILES(X86)",r"C:\\Program Files (x86)")
    local=os.environ.get("LOCALAPPDATA","")
    candidates += [Path(pf)/"Google/Chrome/Application/chrome.exe",Path(pfx)/"Google/Chrome/Application/chrome.exe",Path(local)/"Google/Chrome/Application/chrome.exe" if local else Path("__missing__"),Path(pf)/"Microsoft/Edge/Application/msedge.exe",Path(pfx)/"Microsoft/Edge/Application/msedge.exe"]
    for candidate in candidates:
        try:
            if candidate.exists(): return str(candidate)
        except OSError: pass
    return None


_PUBLIC_BASE_CACHE = {"url": "", "at": 0.0}


_CLOUDFLARED_CACHE = {"mtime": None, "url": ""}


CLOUDFLARED_LOG = BASE_DIR / "data" / "logs" / "cloudflared.log"


def _cloudflared_url():
    """رابط Cloudflare Quick Tunnel الحالي (https://xxxx.trycloudflare.com) من سجل cloudflared.
    الرابط يتغير فقط عند إعادة تشغيل cloudflared (مثلًا بعد إعادة تشغيل الجهاز)."""
    try:
        if not CLOUDFLARED_LOG.exists():
            return ""
        mtime = CLOUDFLARED_LOG.stat().st_mtime
        if _CLOUDFLARED_CACHE["mtime"] == mtime:
            return _CLOUDFLARED_CACHE["url"]
        with open(CLOUDFLARED_LOG, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - 200_000))
            text = fh.read().decode("utf-8", errors="ignore")
        found = list(re.finditer(r"https://[a-z0-9-]+\.trycloudflare\.com", text))
        url = found[-1].group(0) if found else ""
        if url:
            # تجاهل الرابط إذا توقف النفق أو رفضه Cloudflare بعد ظهوره (رابط ميت).
            tail = text[found[-1].end():]
            if ("graceful shutdown" in tail or "Tunnel not found" in tail
                    or time.time() - mtime > 3600 and "Registered tunnel connection" not in tail):
                url = ""
        _CLOUDFLARED_CACHE.update({"mtime": mtime, "url": url})
        return _CLOUDFLARED_CACHE["url"]
    except Exception:
        return ""
