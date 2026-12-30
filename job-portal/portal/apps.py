"""خدمة التقديمات: تسجيل بلا تكرار، وإرسال بالبريد بعد موافقة صريحة فقط."""
from __future__ import annotations

import json
from datetime import datetime

from . import config, db, dedupe, notify
from .text import EMAIL_RE, clean, company_key, find_emails, phone_key, safe_url, title_key, url_key


class Duplicate(Exception):
    def __init__(self, match: dedupe.Match):
        super().__init__(match.reason)
        self.match = match


def local_iso(value: str, default: str | None = None) -> str | None:
    """تاريخ/وقت مُدخل بتوقيت الرياض → UTC."""
    value = clean(value).replace("/", "-")
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return db.iso(datetime.strptime(value[:16], fmt).replace(tzinfo=config.RIYADH))
        except ValueError:
            continue
    return default


def create(con, data: dict, job=None, *, status: str = "applied") -> int:
    """يرفض أي تقديم مكرر. يُستدعى داخل معاملة كتابة."""
    company, title = clean(data.get("company"))[:200], clean(data.get("title"))[:300]
    if not company or not title:
        raise ValueError("الشركة والوظيفة مطلوبتان")
    url = safe_url(data.get("url"))
    item = {"company_key": job["company_key"] if job else company_key(company), "title_key": title_key(title), "url_key": url_key(url),
            "apply_key": job["apply_key"] if job else None,
            "emails": json.loads(job["emails"]) if job else find_emails(data.get("emails", "")),
            "phones": json.loads(job["phones"]) if job else [phone_key(x) for x in clean(data.get("phones")).replace("،", ",").split(",") if phone_key(x)]}
    match = dedupe.find(con, item, skip_job=job["id"] if job else None)
    if match and match.exact and match.table == "applications":
        raise Duplicate(match)
    now = db.iso()
    app_id = con.execute(
        "INSERT INTO applications (job_id, company, company_key, title, title_key, url, url_key, apply_key, emails, phones, applied_at, channel,"
        " cv_id, cv_note, status, reply, next_step, next_at, notes, links, created_at, updated_at) VALUES (" + ",".join("?" * 22) + ")",
        (job["id"] if job else None, company, item["company_key"], title, item["title_key"], url, item["url_key"], item["apply_key"],
         db.dumps(item["emails"]), db.dumps(item["phones"]), local_iso(data.get("applied_at", ""), now), clean(data.get("channel"))[:100],
         data.get("cv_id"), clean(data.get("cv"))[:200], status, clean(data.get("reply"))[:4000], clean(data.get("next_step"))[:500],
         local_iso(data.get("next_at", "")), clean(data.get("notes"))[:4000], clean(data.get("links"))[:2000], now, now)).lastrowid
    hide_applied(con)
    return app_id


def hide_applied(con) -> int:
    """يخفي من القوائم كل وظيفة تطابق سجل التقديمات."""
    count = 0
    for job in con.execute("SELECT * FROM jobs WHERE state IN ('new', 'saved')").fetchall():
        item = {**dict(job), "emails": json.loads(job["emails"]), "phones": json.loads(job["phones"])}
        match = dedupe.find(con, item, skip_job=job["id"])
        if match and match.exact and match.table == "applications":
            con.execute("UPDATE jobs SET state = 'applied' WHERE id = ?", (job["id"],))
            count += 1
        elif match and match.table == "applications":
            analysis = json.loads(job["analysis"])
            analysis["warning"] = match.reason
            con.execute("UPDATE jobs SET analysis = ? WHERE id = ?", (db.dumps(analysis), job["id"]))
    return count


def approve(con, job, action: str, detail: str) -> None:
    con.execute("INSERT INTO approvals (job_id, action, detail, at) VALUES (?, ?, ?, ?)", (job["id"], action, detail, db.iso()))


def send_by_email(job_id: int, to: str, subject: str, body: str, cv_id: int, send=notify.send_email) -> int:
    """يُستدعى من شاشة الموافقة فقط. التقديم يُسجَّل قبل الإرسال، فلا يُرسل مرتين عند انقطاع أو ضغط مزدوج."""
    if not EMAIL_RE.fullmatch(to):
        raise ValueError("عنوان البريد غير صالح")
    with db.session() as con:
        con.execute("BEGIN IMMEDIATE")
        job = con.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        cv = con.execute("SELECT * FROM cvs WHERE id = ? AND job_id = ? AND status = 'final'", (cv_id, job_id)).fetchone()
        if not cv:
            raise ValueError("احفظ السيرة المخصصة لهذه الوظيفة أولًا")
        data = (config.data_dir() / "cvs" / cv["stored"]).read_bytes()
        approve(con, job, "email", f"إلى {to} | {subject} | {cv['filename']}")
        app_id = create(con, {"company": job["company"], "title": job["title"], "url": job["url"], "channel": f"بريد: {to}", "cv_id": cv_id},
                        job, status="sending")
        reply_to = db.get_profile(con)["email"]
    try:
        send(to, subject, body, (cv["filename"], data), reply_to)
        status = "applied"
    except Exception as exc:    # لا نعرف يقينًا هل وصلت؛ لا إعادة إرسال تلقائية
        status = "send_failed"
        from .net import scrub
        with db.session() as con:
            db.log(con, "error", "apply", scrub(exc) or type(exc).__name__)
    with db.session() as con:
        con.execute("UPDATE applications SET status = ?, next_step = ?, updated_at = ? WHERE id = ?",
                    (status, "" if status == "applied" else "افحص مجلد «المرسل» في بريدك، ثم صحّح الحالة أو أرسل يدويًا", db.iso(), app_id))
    return app_id
