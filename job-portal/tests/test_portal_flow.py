import io
import json
import re
import threading
from datetime import timedelta

import pytest

from portal import apps, backup, config, cv, db, jobs, net, notify, scoring, sources, tasks, translate


def all_jobs(where="1=1"):
    with db.session() as con:
        return con.execute(f"SELECT * FROM jobs WHERE {where}").fetchall()


def visible():
    with db.session() as con:
        return con.execute(f"SELECT * FROM jobs WHERE {jobs.VISIBLE}", {"cutoff": jobs.cutoff()}).fetchall()


def test_pipeline_outcomes(job, monkeypatch):
    assert jobs.process(job(), "t") == "added"
    assert jobs.process(job(url="https://other.example/x/9"), "t") == "duplicate"
    assert jobs.process(job(company="B", url="https://b.example/j/1", description="Saudi nationals only"), "t") == "saudi_only"
    assert jobs.process(job(company="C", url="https://b.example/j/2", posted=db.now() - timedelta(days=8)), "t") == "old"
    assert jobs.process(job(company="D", url="https://b.example/j/3", posted=None), "t") == "no_date"
    assert jobs.process(job(company="E", url="https://b.example/j/4", title="Odoo Functional Consultant"), "t") == "not_target"
    assert jobs.process(job(company="F", url="https://b.example/j/5", location="Dubai, UAE"), "t") == "outside"
    monkeypatch.setattr(net, "verify_link", lambda u: ("closed", ""))
    assert jobs.process(job(company="G", url="https://b.example/j/6"), "t") == "closed"
    monkeypatch.setattr(net, "verify_link", lambda u: ("manual", "x"))
    assert jobs.process(job(company="H", url="https://b.example/j/7"), "t") == "added"
    assert [j["company"] for j in visible()] == ["Acme Systems Co."]     # غير المؤكد لا يظهر في القائمة الرئيسية


def test_applied_never_returns(job):
    with db.session() as con:
        apps.create(con, {"company": "شركة أكمي", "title": "مدير نجاح العملاء", "url": "https://x.example/job/55", "emails": "hr@akmi.example", "phones": "0551112222"})
    base = {"title": "Customer Success Manager", "company": "Other", "description": "Lead customer success in Riyadh."}
    assert jobs.process(job(**{**base, "url": "https://x.example/job/55?utm_source=li"}), "t") == "duplicate"
    assert jobs.process(job(**{**base, "company": "أكمي", "url": "https://y.example/1"}), "t") == "duplicate"
    assert jobs.process(job(**{**base, "url": "https://y.example/2", "description": "Send CV to HR@akmi.example"}), "t") == "duplicate"
    assert jobs.process(job(**{**base, "url": "https://y.example/3", "description": "Call +966 55 111 2222"}), "t") == "duplicate"
    # وظيفة مختلفة في الشركة نفسها: تنبيه افتراضيًا، ومنع عند اختيار ذلك
    assert jobs.process(job(company="أكمي", url="https://y.example/4"), "t") == "added"
    assert "سبق" in json.loads(all_jobs()[0]["analysis"])["warning"]
    with db.session() as con:
        db.set_setting(con, "company_policy", "company")
    assert jobs.process(job(company="أكمي", title="PMO Manager", url="https://y.example/5"), "t") == "company_applied"


def test_history_import_hides_existing_job(job):
    jobs.process(job(), "t")
    assert len(visible()) == 1
    with db.session() as con:
        apps.create(con, {"company": "Acme Systems", "title": "ERP Project Manager"})
    assert not visible()


def test_expiry_is_applied_at_read_time(job):
    jobs.process(job(), "t")
    with db.session() as con:
        con.execute("UPDATE jobs SET posted_at = ?", (db.iso(db.now() - timedelta(days=7, minutes=1)),))
    assert not visible()


def test_parallel_insert_no_duplicates(job):
    results = []
    threads = [threading.Thread(target=lambda: results.append(jobs.process(job(), "t"))) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(results) == ["added"] + ["duplicate"] * 5 and len(all_jobs()) == 1


def test_scoring_and_recommendation(job):
    with db.session() as con:
        good = scoring.analyse(con, {**job(), "city": "الرياض", "posted_at": db.iso()})
        sap = scoring.analyse(con, {**job(title="SAP Project Manager"), "city": "الرياض", "posted_at": db.iso()})
        must = scoring.analyse(con, {**job(description="Requirements:\n- ServiceNow experience is required\n- ITIL preferred"), "city": "الرياض", "posted_at": db.iso()})
    assert good["verdict"] == "apply" and good["score"] >= 70
    assert "PMP certification required" in good["requirements"] and "خبرة لا تقل عن 7 سنوات" in good["conditions"]
    assert any("الإنجليزية" in g for g in good["gaps"]) and any("المؤهل" in g for g in good["gaps"])
    assert sap["verdict"] == "skip" and any("SAP" in b for b in sap["blockers"])
    assert must["verdict"] == "skip" and any("ServiceNow" in b for b in must["blockers"]) and not any("ITIL" in b for b in must["blockers"])


def test_search_isolates_failures_and_logs(job, monkeypatch):
    monkeypatch.setenv("RAPIDAPI_KEY", "supersecretkey")

    def fetch(source, queries):
        if source["kind"] == "jsearch":
            raise net.NetError("boom supersecretkey")
        if source["kind"] == "workable":
            return [job()]
        raise sources.NotConfigured("x")
    result = jobs.run_search(fetch=fetch)
    assert result["status"] == "partial" and result["stats"] == {"added": 1}
    with db.session() as con:
        message = con.execute("SELECT message FROM logs").fetchone()[0]
        assert con.execute("SELECT fails FROM sources WHERE kind = 'jsearch'").fetchone()[0] == 1
    assert "supersecretkey" not in message and "boom" in message


def test_query_rotation():
    with db.session() as con:
        first, second = jobs._pick_queries(con, "jooble"), jobs._pick_queries(con, "jooble")
    assert len(first) == 1 and first != second


def test_scheduler(monkeypatch):
    calls = []
    outcome = {"status": "ok"}
    monkeypatch.setattr(jobs, "run_search", lambda trigger: calls.append(trigger) or outcome)
    monkeypatch.setattr(jobs, "recheck_links", lambda: 0)
    assert "search" in tasks.tick() and "search" not in tasks.tick()
    with db.session() as con:
        gap = db.parse_iso(db.get_setting(con, "next:search")) - db.now()
        assert timedelta(hours=3, minutes=58) < gap <= timedelta(hours=4)
        digest = db.parse_iso(db.get_setting(con, "next:digest")).astimezone(config.RIYADH)
        assert (digest.hour, digest.minute) == (9, 25)
        db.set_setting(con, "search_now", "1")
    outcome["status"] = "failed"
    tasks.tick()
    with db.session() as con:
        assert db.parse_iso(db.get_setting(con, "next:search")) - db.now() <= timedelta(minutes=30)
    assert calls == ["schedule", "manual"]


def test_digest_once_per_day(job):
    jobs.process(job(), "t")
    tasks.digest()
    tasks.digest()
    with db.session() as con:
        rows = con.execute("SELECT * FROM notifications WHERE kind = 'digest'").fetchall()
    assert len(rows) == 1 and "ERP Project Manager" in rows[0]["body"]


def test_delivery_retries_then_succeeds(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "1")
    with db.session() as con:
        assert notify.push(con, "job", "x", dedupe="a") and not notify.push(con, "job", "x", dedupe="a")

    def fail(*_):
        raise net.NetError("down 123456:token")
    notify.deliver(send=fail)
    with db.session() as con:
        row = con.execute("SELECT * FROM deliveries").fetchone()
        assert row["status"] == "pending" and row["tries"] == 1 and "token" not in row["error"]
        con.execute("UPDATE deliveries SET next_try = ?", (db.iso(),))
    notify.deliver(send=lambda *_: None)
    with db.session() as con:
        assert con.execute("SELECT status FROM deliveries").fetchone()[0] == "sent"


def test_interview_reminders():
    with db.session() as con:
        con.execute("INSERT INTO interviews (company, at, created_at) VALUES ('A', ?, ?)", (db.iso(db.now() + timedelta(hours=20)), db.iso()))
    tasks.remind_interviews()
    tasks.remind_interviews()
    with db.session() as con:
        assert con.execute("SELECT COUNT(*) FROM notifications").fetchone()[0] == 1
        con.execute("UPDATE interviews SET at = ?", (db.iso(db.now() + timedelta(hours=1)),))
    tasks.remind_interviews()
    with db.session() as con:
        assert "خلال ساعتين" in con.execute("SELECT title FROM notifications ORDER BY id DESC").fetchone()[0]


def test_replies_matched_and_status_not_guessed():
    with db.session() as con:
        app_id = apps.create(con, {"company": "Acme Systems", "title": "PMO Manager", "emails": "jobs@acme.example"})
    msgs = [{"id": "1", "from": "sara@acme.example", "name": "Sara", "subject": "Interview invitation", "sent": db.now(), "text": "Can we schedule a call?"},
            {"id": "2", "from": "news@shop.example", "name": "Shop", "subject": "Sale", "sent": db.now(), "text": ""}]
    assert tasks.check_replies(lambda: msgs) == 1 and tasks.check_replies(lambda: msgs) == 0
    with db.session() as con:
        assert con.execute("SELECT status FROM applications WHERE id = ?", (app_id,)).fetchone()[0] == "replied"
        assert "دعوة مقابلة محتملة" in con.execute("SELECT title FROM notifications").fetchone()[0]


def make_cv(lang_job):
    jobs.process(lang_job, "t")
    row = all_jobs()[-1]
    with db.session() as con:
        return row, cv.build(con, row)


def test_cv_only_confirmed_facts(job):
    _row, content = make_cv(job())
    text = json.dumps(content, ensure_ascii=False)
    assert content["lang"] == "en" and "World of systems and software" in text and content["phones"] == ["0563034299", "0553690630"]
    assert "25 Saudi chambers" not in text and "Power BI" not in text
    with db.session() as con:
        assert cv.audit(con, content) == ([], [])
        bad = {**content, "skills": ["ITIL", "SAP"], "summary": content["summary"] + " Saved 40%."}
        blocks, warns = cv.audit(con, bad)
        assert len(blocks) == 2 and "40" in warns[0]
        con.execute("UPDATE facts SET confirmed = 1")
        assert "25 Saudi chambers" in json.dumps(cv.build(con, all_jobs()[-1]), ensure_ascii=False)


def test_cv_pdf_two_pages_and_readable(job, client):
    from pypdf import PdfReader
    arabic = job(company="شركة النور", title="مدير مشاريع ERP", url="https://n.example/jobs/77",
                 description="نبحث عن مدير مشاريع ERP في الرياض.\nالمتطلبات:\n- خبرة 5 سنوات في إدارة المشاريع\n- شهادة PMP\n" + "العمل مع فرق متعددة وأصحاب المصلحة. " * 8)
    for item, word in ((job(), "Professional Summary"), (arabic, "الملخص المهني")):
        _row, content = make_cv(item)
        for full in (False, True):
            if full:
                content["highlights"] = (content["highlights"] * 6)[:22]
            with client.application.test_request_context():
                data = cv.to_pdf(content)
            reader = PdfReader(io.BytesIO(data))
            text = "\n".join(p.extract_text() for p in reader.pages)
            assert len(reader.pages) == 2 and abs(float(reader.pages[0].mediabox.width) - 595) < 2
            text = cv._logical(" ".join(text.split(" ")).replace("  ", " "))
            assert not re.search("[\ufb50-\ufdff\ufe70-\ufefc]", text)       # حروف عادية قابلة للبحث، لا أشكال عرض
            assert word in text and "khalidmudawi5@gmail.com" in text and "World of systems and software" in text
    assert cv.filename("إدارة مشاريع ERP") == "إدارة مشاريع ERP - خالد عثمان.pdf"
    assert "/" not in cv.filename("a/b..\\c")


def test_resume_reading():
    from docx import Document
    doc = Document()
    for line in ("Khalid Osman", "khalid@example.com 0563034299", "Experience", "Managed ERP rollout for clients", "Certifications", "PMP", "Skills", "SQL and Power BI reporting for management"):
        doc.add_paragraph(line)
    buf = io.BytesIO()
    doc.save(buf)
    found = cv.extract(cv.read_text("a.docx", buf.getvalue()))
    assert found["emails"] == ["khalid@example.com"] and found["phones"] == ["966563034299"]
    assert found["sections"]["experience"] == ["Managed ERP rollout for clients"] and {"pmp", "sql", "powerbi"} <= set(found["skills_found"])
    for name, data in (("a.pdf", b"MZ evil"), ("a.pdf", b"%PDF-1.4 broken"), ("a.docx", b"PK\x03\x04junk"), ("a.doc", b"\xd0\xcf")):
        with pytest.raises(cv.CvError):
            cv.read_text(name, data)


def test_backup_roundtrip_and_tamper(job):
    jobs.process(job(), "t")
    (config.data_dir() / "cvs" / ("a" * 32 + ".pdf")).write_bytes(b"%PDF-x")
    data = backup.create().read_bytes()
    with db.session() as con:
        con.execute("DELETE FROM jobs")
    (config.data_dir() / "cvs" / ("a" * 32 + ".pdf")).unlink()
    safety = backup.restore(data)
    assert len(all_jobs()) == 1 and (config.data_dir() / "cvs" / ("a" * 32 + ".pdf")).is_file() and safety.is_file()
    import zipfile
    for name, body in (("../evil.pdf", b"x"), ("cvs/x.exe", b"x")):
        buf = io.BytesIO(data)
        with zipfile.ZipFile(buf, "a") as box:
            box.writestr(name, body)
        with pytest.raises(backup.BackupError):
            backup.restore(buf.getvalue())
    with pytest.raises(backup.BackupError):
        backup.restore(b"not a zip")
    assert len(all_jobs()) == 1


def test_translation_queue(job, monkeypatch):
    jobs.process(job(), "t")
    assert jobs.translate_pending() == 0
    monkeypatch.setenv("TRANSLATE_PROVIDER", "libretranslate")
    monkeypatch.setenv("LIBRETRANSLATE_URL", "http://127.0.0.1:5000")
    monkeypatch.setattr(translate, "api", lambda *a, **k: {"translatedText": "نص مترجم"})
    jobs.translate_pending()
    assert all_jobs()[0]["description_ar"] == "نص مترجم"
    assert "".join(translate._chunks("a\n" * 5000)) == "a\n" * 5000 and "".join(translate._chunks("x" * 9000)) == "x" * 9000


def test_completing_description_applies_rules(job):
    jobs.process(job(complete=False, description="short"), "t")
    job_id = all_jobs()[0]["id"]
    with pytest.raises(jobs.Rejected):
        jobs.complete_description(job_id, "Long text. Saudi nationals only.")
    assert not visible()
