import os
import threading
import traceback
from datetime import datetime
from pathlib import Path

from waitress import serve
from app import app
from db import initialize_all, DB_NAME, SQL_SERVER, execute, fetchall
from ds.secret_box import migrate_plaintext_secrets
from notification_service import scheduler_loop
from odoo_leads_sync import scheduler_loop as odoo_leads_scheduler_loop
from renewal_service import scheduler_loop as renewal_scheduler_loop
from odoo_invoice_sync import scheduler_loop as odoo_invoice_scheduler_loop
from sla_service import scheduler_loop as sla_scheduler_loop
from support_reminder_service import scheduler_loop as support_reminder_scheduler_loop
from report_service import scheduler_loop as report_scheduler_loop

# خلف بوابة (APP_BEHIND_PROXY=1) يستمع النظام على 127.0.0.1 فقط افتراضيًا: لو فُتح المنفذ
# للخارج يقدر أي أحد يتجاوز البوابة ويزوّر ترويسة X-Forwarded-For.
_BEHIND_PROXY = os.getenv("APP_BEHIND_PROXY", "0") == "1"
HOST = os.getenv("APP_HOST", "127.0.0.1" if _BEHIND_PROXY else "0.0.0.0")
PORT = int(os.getenv("APP_PORT", "5088"))
THREADS = int(os.getenv("APP_THREADS", "8"))
BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "data" / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)
STARTUP_LOG = LOG_DIR / "ds_startup.log"


def _log(message):
    line = f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}"
    print(line, flush=True)
    try:
        with STARTUP_LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def _background_bootstrap():
    # Do not block the HTTP listener while SQL schema checks run.
    _log("Background database initialization started.")
    try:
        initialize_all()
        _log("Database initialization completed successfully.")
        encrypted = migrate_plaintext_secrets(fetchall, execute)
        if encrypted:
            _log(f"Encrypted {encrypted} stored secret setting(s).")
    except Exception as exc:
        _log(f"Database initialization warning: {type(exc).__name__}: {exc}")
        try:
            with STARTUP_LOG.open("a", encoding="utf-8") as f:
                traceback.print_exc(file=f)
        except Exception:
            pass

    _log("Automatic reminder scheduler started.")
    try:
        scheduler_loop()
    except Exception as exc:
        _log(f"Reminder scheduler stopped unexpectedly: {type(exc).__name__}: {exc}")


def _odoo_leads_bootstrap():
    _log("Odoo CRM leads sync scheduler started.")
    try:
        odoo_leads_scheduler_loop()
    except Exception as exc:
        _log(f"Odoo leads scheduler stopped unexpectedly: {type(exc).__name__}: {exc}")


def _renewal_bootstrap():
    _log("Renewal quotes scheduler started.")
    try:
        renewal_scheduler_loop()
    except Exception as exc:
        _log(f"Renewal quotes scheduler stopped unexpectedly: {type(exc).__name__}: {exc}")


def _odoo_invoices_bootstrap():
    _log("Odoo invoices sync scheduler started.")
    try:
        odoo_invoice_scheduler_loop()
    except Exception as exc:
        _log(f"Odoo invoices scheduler stopped unexpectedly: {type(exc).__name__}: {exc}")


def _sla_bootstrap():
    _log("Support SLA alerts scheduler started.")
    try:
        sla_scheduler_loop()
    except Exception as exc:
        _log(f"SLA alerts scheduler stopped unexpectedly: {type(exc).__name__}: {exc}")


def _support_reminders_bootstrap():
    _log("Support contract reminders scheduler started.")
    try:
        support_reminder_scheduler_loop()
    except Exception as exc:
        _log(f"Support reminders scheduler stopped unexpectedly: {type(exc).__name__}: {exc}")


def _report_bootstrap():
    _log("Scheduled e-mail report scheduler started.")
    try:
        report_scheduler_loop()
    except Exception as exc:
        _log(f"Scheduled report scheduler stopped unexpectedly: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    print("=" * 58, flush=True)
    print(" DS Subscriptions - Production Server", flush=True)
    print("=" * 58, flush=True)
    print(f"SQL Server : {SQL_SERVER}", flush=True)
    print(f"Database   : {DB_NAME}", flush=True)
    print(f"Listen     : http://{HOST}:{PORT}", flush=True)
    print(f"Proxy mode : {'ON (behind IIS/Nginx)' if _BEHIND_PROXY else 'OFF'}", flush=True)
    print("=" * 58, flush=True)
    _log("Starting HTTP listener immediately; database checks will continue in background.")
    threading.Thread(target=_background_bootstrap, name="DS-Bootstrap", daemon=True).start()
    threading.Thread(target=_odoo_leads_bootstrap, name="DS-OdooLeadsSync", daemon=True).start()
    threading.Thread(target=_renewal_bootstrap, name="DS-RenewalQuotes", daemon=True).start()
    threading.Thread(target=_odoo_invoices_bootstrap, name="DS-OdooInvoicesSync", daemon=True).start()
    threading.Thread(target=_sla_bootstrap, name="DS-SlaAlerts", daemon=True).start()
    threading.Thread(target=_support_reminders_bootstrap, name="DS-SupportReminders", daemon=True).start()
    threading.Thread(target=_report_bootstrap, name="DS-ScheduledReport", daemon=True).start()
    try:
        serve(
            app,
            host=HOST,
            port=PORT,
            threads=THREADS,
            channel_timeout=120,
            cleanup_interval=30,
        )
    except Exception as exc:
        _log(f"Waitress server stopped: {type(exc).__name__}: {exc}")
        raise
