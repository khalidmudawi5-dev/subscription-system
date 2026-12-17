"""فحوص الصحة، حالة النظام، النسخ الاحتياطي وإعادة التشغيل."""
import os
import subprocess
from pathlib import Path

from flask import Response, flash, redirect, render_template, url_for

from db import fetchall, fetchone
from migrations import applied_migrations
from ds.common import _maintenance_status
from ds.config import APP_PORT, BASE_DIR
from ds.security import audit, current_user, login_required, require_permission
from ds.web import app


@app.get("/healthz")
def healthz():
    # Liveness endpoint: confirms the DS web server itself is up.
    # Database readiness is exposed separately at /readyz.
    return Response("ok", status=200, mimetype="text/plain")


@app.get("/readyz")
def readyz():
    try:
        row = fetchone("SELECT 1 AS ok")
        if row and row.get("ok") == 1:
            return Response("ready", status=200, mimetype="text/plain")
    except Exception as exc:
        return Response(f"database unavailable: {type(exc).__name__}", status=503, mimetype="text/plain")
    return Response("database unavailable", status=503, mimetype="text/plain")


@app.get("/system/status")
@login_required
@require_permission("settings.system_control")
def system_status():
    return render_template("system_status.html", status=_maintenance_status())


@app.post("/system/backup")
@login_required
@require_permission("settings.system_control")
def system_backup():
    python_exe = BASE_DIR / ".venv" / "Scripts" / "python.exe"
    if not python_exe.exists():
        python_exe = Path(os.sys.executable)
    try:
        result = subprocess.run(
            [str(python_exe), str(BASE_DIR / "maintenance.py"), "backup"],
            cwd=str(BASE_DIR), capture_output=True, text=True, timeout=180, errors="ignore"
        )
        if result.returncode == 0:
            audit("إنشاء نسخة احتياطية", "system", None, current_user()["email"])
            flash("تم إنشاء النسخة الاحتياطية بنجاح.", "success")
        else:
            message = (result.stderr or result.stdout or "تعذر إنشاء النسخة الاحتياطية")[-500:]
            flash(f"فشل النسخ الاحتياطي: {message}", "error")
    except Exception as exc:
        flash(f"تعذر إنشاء النسخة الاحتياطية: {exc}", "error")
    return redirect(url_for("system_status"))


@app.post("/system/restart")
@login_required
@require_permission("settings.system_control")
def system_restart():
    audit("طلب إعادة تشغيل النظام", "system", None, current_user()["email"])
    pythonw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    if not pythonw.exists():
        pythonw = Path(os.sys.executable)
    helper = BASE_DIR / "restart_helper.py"
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(
            [str(pythonw), str(helper), str(APP_PORT), str(BASE_DIR)],
            cwd=str(BASE_DIR), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, close_fds=True, creationflags=flags
        )
    except Exception as exc:
        flash(f"تعذر بدء إعادة التشغيل: {exc}", "error")
        return redirect(url_for("system_status"))
    return Response("""<!doctype html><html lang='ar' dir='rtl'><meta charset='utf-8'><title>إعادة تشغيل DS</title>
    <style>body{font-family:Tahoma,Arial;background:#f3f8f5;display:grid;place-items:center;min-height:100vh;color:#173629}.box{background:#fff;padding:32px;border-radius:18px;box-shadow:0 15px 45px #17362918;text-align:center}.spin{font-size:38px}.muted{color:#718178}</style>
    <div class='box'><div class='spin'>↻</div><h2>جاري إعادة تشغيل نظام DS</h2><p class='muted'>سيعود النظام خلال ثوانٍ. سيتم تحديث الصفحة تلقائيًا.</p></div>
    <script>setTimeout(()=>location.href='/system/status',9000)</script></html>""", mimetype="text/html")


@app.get("/system/database")
@login_required
@require_permission("settings.system_control")
def database_info():
    counts = {
        "clients": fetchone("SELECT COUNT(*) AS c FROM dbo.Clients")["c"],
        "subscriptions": fetchone("SELECT COUNT(*) AS c FROM dbo.Subscriptions")["c"],
        "users": fetchone("SELECT COUNT(*) AS c FROM dbo.Users")["c"],
        "support_contracts": fetchone("SELECT COUNT(*) AS c FROM dbo.SupportContracts")["c"],
        "support_tickets": fetchone("SELECT COUNT(*) AS c FROM dbo.SupportTickets")["c"],
    }
    return render_template("database_info.html", counts=counts, migrations=applied_migrations(fetchall))
