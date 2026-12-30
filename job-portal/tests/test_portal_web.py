import io
import re

import pytest
from openpyxl import load_workbook

from portal import apps, db, jobs, notify
from tests_util import first_id


def add(job, **kw):
    assert jobs.process(job(**kw), "t") == "added"
    return first_id("jobs")


def test_login_required_and_csrf(client):
    anon = client.application.test_client()
    for url in ("/", "/jobs", "/backup", "/export/jobs.xlsx", "/cvs/1/download"):
        assert anon.get(url).headers["Location"].endswith("/login")
    assert client.post("/sources", data={"action": "run"}).status_code == 400
    assert "Content-Security-Policy" in client.get("/").headers


def test_login_rate_limit(client):
    client.send("/logout")
    client.get("/login")
    codes = [client.send("/login", {"password": "x"}).status_code for _ in range(8)]
    assert codes[-1] == 429


def test_password_change_logs_out(client, monkeypatch):
    from portal import security
    assert client.get("/").status_code == 200
    monkeypatch.setenv("PORTAL_PASSWORD_HASH", security.hash_password("another password"))
    assert client.get("/").status_code == 302


def test_every_page_renders(client, job):
    job_id = add(job)
    cv_url = client.send(f"/jobs/{job_id}/cv").headers["Location"]
    client.send("/applications", {"company": "Z", "title": "PMO Manager"})
    meet = client.send("/interviews", {"application_id": "1", "at": "2027-01-10T10:00"}).headers["Location"]
    for url in ("/", "/jobs", "/jobs?tab=check", "/jobs?tab=saved&q=x", "/jobs/new", f"/jobs/{job_id}", f"/jobs/{job_id}/apply", "/cvs", cv_url, cv_url + "/preview", "/profile",
                "/applications", "/applications/1", "/interviews", meet, meet + "/calendar.ics", "/sources", "/notifications", "/backup", "/export/jobs.xlsx", "/export/applications.xlsx"):
        assert client.get(url).status_code == 200, url
    assert client.get("/jobs/999").status_code == 404


def test_external_text_is_escaped(client, job):
    job_id = add(job, title="ERP Project Manager <script>alert(1)</script>", description="<img src=x onerror=alert(1)> Odoo ERP in Riyadh")
    for url in ("/", "/jobs", f"/jobs/{job_id}", f"/jobs/{job_id}/apply"):
        page = client.get(url).text
        assert "<script>alert" not in page and "<img src=x" not in page


def test_manual_add_duplicate_goes_to_existing(client, job):
    form = {"action": "save", "title": "PMO Manager", "company": "Acme", "location": "Riyadh", "posted": db.iso()[:10], "url": "https://a.example/j/1", "description": "PMP and governance. " * 20}
    assert client.send("/jobs/new", form).headers["Location"] == "/jobs/1"
    assert client.send("/jobs/new", form).headers["Location"] == "/jobs/1"
    page = client.send("/jobs/new", {**form, "company": "B", "url": "https://a.example/j/2", "description": "Saudi nationals only"})
    assert "تشترط الجنسية السعودية" in page.text and first_id("jobs") == 1


def test_apply_needs_approval_and_is_single(client, job):
    job_id = add(job)
    assert client.send(f"/jobs/{job_id}/apply", {"action": "record"}).status_code == 400
    assert first_id("applications") is None
    for _ in range(2):
        client.send(f"/jobs/{job_id}/apply", {"action": "record", "approve": job_id, "channel": "موقع الشركة"})
    with db.session() as con:
        assert con.execute("SELECT COUNT(*) FROM applications").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM approvals").fetchone()[0] == 1
    assert "Acme" not in client.get("/jobs").text and "Acme" in client.get("/applications").text


def test_email_apply(client, job, monkeypatch):
    job_id = add(job, description="Odoo ERP PMP project management. Send CV to jobs@acme.example")
    monkeypatch.setenv("SMTP_HOST", "smtp.example")
    monkeypatch.setenv("SMTP_FROM", "me@example.com")
    from portal import config
    (config.data_dir() / "cvs" / "x.pdf").write_bytes(b"%PDF")
    with db.session() as con:
        cv_id = con.execute("INSERT INTO cvs (job_id, field, lang, filename, stored, content, status, created_at, updated_at) VALUES (?, 'f', 'en', 'a.pdf', 'x.pdf', '{}', 'final', ?, ?)",
                            (job_id, db.iso(), db.iso())).lastrowid
    sent = []
    good = lambda *a: sent.append(a)    # noqa: E731
    assert client.send(f"/jobs/{job_id}/apply", {"action": "email", "to": "jobs@acme.example", "cv_id": cv_id}).status_code == 400 and not sent
    apps.send_by_email(job_id, "jobs@acme.example", "s", "b", cv_id, send=good)
    with pytest.raises(apps.Duplicate):
        apps.send_by_email(job_id, "jobs@acme.example", "s", "b", cv_id, send=good)
    assert len(sent) == 1 and sent[0][3][0] == "a.pdf"


def test_smtp_header_injection(monkeypatch):
    monkeypatch.setenv("SMTP_HOST", "h")
    monkeypatch.setenv("SMTP_FROM", "a@b.co")
    with pytest.raises(ValueError):
        notify.send_email("x@y.co\nBcc: z@z.co", "s", "b")


def test_delete_needs_confirm(client):
    client.send("/applications", {"company": "Z", "title": "PMO Manager"})
    assert client.send("/applications/1/delete").status_code == 400 and first_id("applications") == 1
    assert client.send("/applications/1/delete", {"confirm": "yes"}).status_code == 302 and first_id("applications") is None


def test_excel_roundtrip_and_formula_safety(client):
    client.send("/applications", {"company": "=HYPERLINK(1)", "title": "PMO Manager", "phones": "0551112222", "applied_at": "2026-11-02"})
    data = client.get("/export/applications.xlsx").data
    sheet = load_workbook(io.BytesIO(data)).active
    assert sheet["A2"].value.startswith("'=") and sheet["C2"].value == "2026-11-02"
    client.send("/applications/1/delete", {"confirm": "yes"})
    for expected in (1, 1):
        client.send("/applications/import", {"file": (io.BytesIO(data), "a.xlsx")}, content_type="multipart/form-data")
        with db.session() as con:
            rows = con.execute("SELECT * FROM applications").fetchall()
        assert len(rows) == expected and rows[0]["company"] == "=HYPERLINK(1)" and rows[0]["phones"] == '["966551112222"]'


def test_cv_edit_block_and_save(client, job):
    job_id = add(job)
    url = client.send(f"/jobs/{job_id}/cv").headers["Location"]
    page = client.get(url).text
    values = {m[0]: m[1] for m in re.findall(r'<input name="(\w+)" type="text" value="([^"]*)"', page)}
    values |= {m[0]: m[1] for m in re.findall(r'<textarea name="(\w+)"[^>]*>([^<]*)</textarea>', page)}
    client.send(url, {**values, "skills": "ITIL", "action": "final"})
    assert client.get(url + "/download").status_code == 404
    client.send(url, {**values, "action": "final"})
    done = client.get(url + "/download")
    assert done.status_code == 200 and done.data[:5] == b"%PDF-"
    client.send(url, {**values, "summary": "New summary", "action": "draft"})
    assert client.get(url + "/download").status_code == 404      # الملف القديم لا يُقدَّم بعد التعديل
