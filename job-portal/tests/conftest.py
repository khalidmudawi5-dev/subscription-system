import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ["PORTAL_ENV_FILE"] = os.devnull       # لا يُقرأ .env الحقيقي في الاختبارات أبدًا

from portal import db, net, security  # noqa: E402

PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    for key in list(os.environ):
        if key.startswith(("SMTP_", "IMAP_", "TELEGRAM_", "TRANSLATE_", "PORTAL_", "NOTIFY_", "LIBRETRANSLATE")) or key in ("RAPIDAPI_KEY", "JOOBLE_API_KEY"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("PORTAL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("PORTAL_PASSWORD_HASH", security.hash_password(PASSWORD))
    monkeypatch.setattr(net, "verify_link", lambda url: ("ok", "الرابط يعمل"))
    security._fails.clear()
    db.init()


@pytest.fixture
def client():
    from portal.web import create_app
    app = create_app()
    app.testing = True
    c = app.test_client()
    c.get("/login")

    def post(url, data=None, **kw):
        with c.session_transaction() as s:
            token = s.get("csrf")
        if not token:
            c.get("/backup")
            with c.session_transaction() as s:
                token = s["csrf"]
        return c.post(url, data={**(data or {}), "csrf": token}, **kw)

    c.send = post
    assert post("/login", {"password": PASSWORD}).status_code == 302
    return c


JD = """We are hiring an ERP Project Manager in Riyadh.
Responsibilities:
- Lead Odoo ERP project delivery and manage stakeholders
Requirements:
- 7+ years of experience in project management
- PMP certification required
- Bachelor's degree
- Excellent English communication
""" + "The role works closely with customers and internal teams. " * 5


@pytest.fixture
def job():
    def make(**kw):
        base = {"title": "ERP Project Manager", "company": "Acme Systems Co.", "location": "Riyadh, Saudi Arabia", "url": "https://acme.example/jobs/erp-pm-101",
                "posted": db.now() - timedelta(days=1), "description": JD, "complete": True}
        return {**base, **kw}
    return make
