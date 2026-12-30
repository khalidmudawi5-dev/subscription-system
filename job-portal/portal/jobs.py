"""خدمة الوظائف: الإدخال والفلترة والتحقق والبحث المجدول."""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta

from . import config, db, dedupe, net, notify, rules, scoring, sources, translate
from .text import clean, company_key, detect_lang, find_emails, find_phones, safe_url, title_key, url_key

MAX_AGE_DAYS = 7
REASONS = {
    "saudi_only": "تشترط الجنسية السعودية", "old": "أقدم من 7 أيام", "no_date": "بلا تاريخ نشر", "outside": "خارج السعودية",
    "not_target": "خارج الأدوار المستهدفة", "payment": "تطلب دفع رسوم", "closed": "التقديم مغلق", "duplicate": "مكررة أو سبق التقديم عليها",
    "low_score": "ملاءمة ضعيفة", "company_applied": "شركة سبق التقديم عليها", "invalid": "بيانات ناقصة",
}
# شرط الظهور في القوائم: حديثة، ورابطها مؤكد، ولم يُتخذ فيها قرار. يُستخدم في كل استعلام عرض.
VISIBLE = "link_status = 'ok' AND posted_at >= :cutoff AND state IN ('new', 'saved')"
NEEDS_CHECK = "link_status IN ('manual', 'broken', 'unchecked') AND posted_at >= :cutoff AND state IN ('new', 'saved')"


class Rejected(Exception):
    def __init__(self, reason: str, match: dedupe.Match | None = None):
        super().__init__(REASONS.get(reason, reason))
        self.reason, self.match = reason, match


def cutoff() -> str:
    return db.iso(db.now() - timedelta(days=MAX_AGE_DAYS))


def prepare(raw: dict) -> dict:
    text = clean(raw.get("description"))[:60000]
    title, company = clean(raw.get("title"))[:300], clean(raw.get("company"))[:200]
    url, apply_url = safe_url(raw.get("url")), safe_url(raw.get("apply_url"))
    location = clean(raw.get("location"))
    return {
        "title": title, "company": company or "شركة غير معلنة", "company_key": company_key(company) if company else "",
        "title_key": title_key(title), "city": rules.saudi_city(location) or rules.saudi_city(title) or location[:80],
        "location": location, "url": url, "apply_url": apply_url or url, "url_key": url_key(url), "apply_key": url_key(apply_url or url),
        "description": text, "lang": detect_lang(f"{title}\n{text}"), "posted": raw.get("posted"), "basis": raw.get("basis", "source"),
        "emails": find_emails(text + " " + clean(raw.get("email"))), "phones": find_phones(text + " " + clean(raw.get("phone"))),
        "complete": bool(raw.get("complete", True)), "ref": clean(raw.get("ref")), "via": clean(raw.get("via")),
    }


def _fingerprint(item: dict) -> str:
    base = item["url_key"] or f"{item['company_key']}|{item['title_key']}|{item['city']}"
    return hashlib.sha256(base.encode()).hexdigest()


def screen(con, item: dict, *, manual: bool = False) -> dict:
    """كل الفحوص التي لا تحتاج الإنترنت. يرجع التحليل أو يرمي Rejected."""
    if not item["title"] or not (item["url"] or item["emails"]):
        raise Rejected("invalid")
    if rules.saudi_only(item["title"], item["description"]):
        raise Rejected("saudi_only")
    if not item["posted"]:
        raise Rejected("no_date")
    if item["posted"] < db.now() - timedelta(days=MAX_AGE_DAYS):
        raise Rejected("old")
    if rules.asks_payment(item["description"]):
        raise Rejected("payment")
    if rules.looks_closed(item["description"]):
        raise Rejected("closed")
    if not manual:
        if not rules.match_role(item["title"]):
            raise Rejected("not_target")
        if item["location"] and not rules.in_saudi(item["location"]):
            raise Rejected("outside")
    match = dedupe.find(con, item)
    if match and match.exact:
        raise Rejected("duplicate", match)
    if match and not manual and db.get_setting(con, "company_policy", "job") == "company":
        raise Rejected("company_applied", match)
    analysis = scoring.analyse(con, {**item, "posted_at": db.iso(item["posted"])})
    if match:
        analysis["warning"] = match.reason
    if not manual and analysis["score"] < int(db.get_setting(con, "min_score", "45")):
        raise Rejected("low_score")
    return analysis


def insert(con, item: dict, analysis: dict, source: str, link: tuple[str, str]) -> int:
    now = db.iso()
    arabic = item["lang"] == "ar"
    cur = con.execute(
        "INSERT INTO jobs (source, source_ref, company, company_key, title, title_key, city, url, url_key, apply_url, apply_key,"
        " posted_at, posted_basis, description, description_ar, translation, lang, complete, emails, phones, analysis, score,"
        " verdict, link_status, link_note, link_checked_at, created_at) VALUES (" + ",".join("?" * 27) + ")",
        (source, item["ref"], item["company"], item["company_key"], item["title"], item["title_key"], item["city"], item["url"],
         item["url_key"], item["apply_url"], item["apply_key"], db.iso(min(item["posted"], db.now())), item["basis"], item["description"],
         item["description"] if arabic else "", "done" if arabic or not item["description"] else "pending", item["lang"],
         int(item["complete"]), db.dumps(item["emails"]), db.dumps(item["phones"]), db.dumps(analysis), analysis["score"],
         analysis["verdict"], link[0], link[1], now, now))
    return cur.lastrowid


def add_manual(raw: dict) -> int:
    """إضافة يدوية بنفس الفحوص. ترمي Rejected بسبب واضح."""
    item = prepare(raw)
    with db.session() as con:
        screen(con, item, manual=True)
    link = net.verify_link(item["apply_url"]) if item["apply_url"] else ("ok", "التقديم عبر البريد")
    if link[0] == "closed":
        raise Rejected("closed")
    with db.session() as con:
        con.execute("BEGIN IMMEDIATE")
        analysis = screen(con, item, manual=True)
        job_id = insert(con, item, analysis, "إضافة يدوية", link)
        notify_strong(con, job_id)
    return job_id


def notify_strong(con, job_id: int) -> None:
    job = con.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    if job["link_status"] != "ok" or job["verdict"] != "apply" or not job["complete"] \
            or job["score"] < int(db.get_setting(con, "strong_score", "80")):
        return
    notify.push(con, "job", f"وظيفة قوية {job['score']}%: {job['title']}",
                f"{job['company']} - {job['city']}\n{json.loads(job['analysis'])['reason']}", f"/jobs/{job_id}", dedupe=f"job:{job_id}")


def rescore(con, job_id: int) -> None:
    row = dict(con.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
    analysis = scoring.analyse(con, row)
    item = {**row, "emails": json.loads(row["emails"]), "phones": json.loads(row["phones"])}
    match = dedupe.find(con, item, skip_job=job_id)
    if match and match.table == "applications" and not match.exact:
        analysis["warning"] = match.reason
    con.execute("UPDATE jobs SET analysis = ?, score = ?, verdict = ? WHERE id = ?",
                (db.dumps(analysis), analysis["score"], analysis["verdict"], job_id))


def rescore_all(con) -> None:
    con.execute("DELETE FROM rejections WHERE reason IN ('low_score', 'not_target', 'company_applied')")
    for (job_id,) in con.execute("SELECT id FROM jobs WHERE state IN ('new', 'saved')").fetchall():
        rescore(con, job_id)


def complete_description(job_id: int, text: str) -> None:
    """إضافة الوصف الكامل لوظيفة وصلت مختصرة، مع إعادة كل الفحوص عليها."""
    text = clean(text)[:60000]
    with db.session() as con:
        job = con.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        reason = "saudi_only" if rules.saudi_only(job["title"], text) else "payment" if rules.asks_payment(text) \
            else "closed" if rules.looks_closed(text) else ""
        if reason:
            con.execute("UPDATE jobs SET state = 'excluded' WHERE id = ?", (job_id,))
        else:
            lang = detect_lang(f"{job['title']}\n{text}")
            con.execute("UPDATE jobs SET description = ?, description_ar = ?, translation = ?, translation_tries = 0, lang = ?, complete = 1,"
                        " emails = ?, phones = ? WHERE id = ?",
                        (text, text if lang == "ar" else "", "done" if lang == "ar" else "pending", lang,
                         db.dumps(find_emails(text)), db.dumps(find_phones(text)), job_id))
            rescore(con, job_id)
            notify_strong(con, job_id)
    if reason:
        raise Rejected(reason)


def set_link(con, job_id: int, status: str, note: str) -> None:
    con.execute("UPDATE jobs SET link_status = ?, link_note = ?, link_checked_at = ? WHERE id = ?", (status, note, db.iso(), job_id))
    if status == "ok":
        notify_strong(con, job_id)


def recheck_links(limit: int = 40) -> int:
    """إعادة فحص روابط الوظائف المعروضة؛ المغلقة تختفي من القوائم."""
    with db.session() as con:
        rows = con.execute(
            "SELECT * FROM jobs WHERE state IN ('new', 'saved') AND link_status IN ('ok', 'broken') AND apply_url != '' AND posted_at >= ?"
            " AND (link_checked_at IS NULL OR link_checked_at < ?) ORDER BY link_checked_at LIMIT ?",
            (cutoff(), db.iso(db.now() - timedelta(hours=11)), limit)).fetchall()
    for job in rows:
        status, note = net.verify_link(job["apply_url"])
        # ما أكّده خالد أو ظهر في واجهة الشركة لا يُلغى لأن الموقع يمنع الفحص أو تعطل مؤقتًا.
        if job["link_status"] == "ok" and status in ("manual", "broken"):
            status, note = "ok", job["link_note"]
        with db.session() as con:
            set_link(con, job["id"], status, note)
    return len(rows)


def _pick_queries(con, kind: str) -> list[str]:
    """تدوير عبارات البحث حتى لا تُستهلك الحصة المجانية للمفتاح."""
    queries = [q.strip() for q in db.get_setting(con, "queries").splitlines() if q.strip()]
    if not queries:
        return []
    count = config.env_int("API_QUERIES_PER_RUN", 1, 1, 20)
    start = int(db.get_setting(con, f"cursor:{kind}", "0"))
    db.set_setting(con, f"cursor:{kind}", (start + count) % len(queries))
    return [queries[(start + i) % len(queries)] for i in range(min(count, len(queries)))]


def process(raw: dict, source_name: str) -> str:
    """يمر عنصر واحد بكل المراحل ويرجع النتيجة: added أو سبب الاستبعاد."""
    item = prepare(raw)
    mark = _fingerprint(item)
    try:
        with db.session() as con:
            known = con.execute("SELECT reason FROM rejections WHERE fingerprint = ?", (mark,)).fetchone()
            if known:
                return known[0]
            screen(con, item)
        link = ("ok", "منشورة الآن في واجهة التوظيف الرسمية للشركة") if raw.get("listed") else net.verify_link(item["apply_url"])
        if link[0] == "closed":
            raise Rejected("closed")
        with db.session() as con:
            con.execute("BEGIN IMMEDIATE")
            analysis = screen(con, item)     # إعادة الفحص تحت القفل: لا تكرار مع عملية موازية
            job_id = insert(con, item, analysis, item["via"] or source_name, link)
            notify_strong(con, job_id)
        return "added"
    except Rejected as exc:
        if exc.reason not in ("duplicate", "invalid"):
            with db.session() as con:
                con.execute("INSERT OR IGNORE INTO rejections VALUES (?, ?, ?)", (mark, exc.reason, db.iso()))
        return exc.reason


def run_search(trigger: str = "schedule", fetch=sources.fetch) -> dict:
    """جولة بحث كاملة. تعطل مصدر لا يوقف البقية."""
    with db.session() as con:
        # جولة بقيت "running" بعد انقطاع الكهرباء مثلًا.
        con.execute("UPDATE runs SET status = 'interrupted', finished_at = ? WHERE status = 'running'", (db.iso(),))
        con.execute("DELETE FROM rejections WHERE at < ?", (db.iso(db.now() - timedelta(days=30)),))
        run_id = con.execute("INSERT INTO runs (started_at, trigger) VALUES (?, ?)", (db.iso(), trigger)).lastrowid
        rows = con.execute("SELECT * FROM sources WHERE enabled = 1 ORDER BY id").fetchall()
    stats, found, ok, failed = {}, 0, 0, 0
    for source in rows:
        with db.session() as con:
            queries = _pick_queries(con, source["kind"]) if source["kind"] in ("jsearch", "jooble") and not sources.missing(source["kind"]) else []
        try:
            items = fetch(source, queries)
        except sources.NotConfigured:
            continue
        except Exception as exc:     # حد عزل: أي عطل في مصدر خارجي يُسجَّل وتستمر الجولة
            failed += 1
            message = net.scrub(exc) or type(exc).__name__
            with db.session() as con:
                con.execute("UPDATE sources SET last_error = ?, last_error_at = ?, fails = fails + 1 WHERE id = ?", (message, db.iso(), source["id"]))
                db.log(con, "error", "search", f"{source['name']}: {message}")
            continue
        ok += 1
        for raw in items:
            found += 1
            try:
                result = process(raw, source["name"])
            except Exception as exc:
                result = "error"
                with db.session() as con:
                    db.log(con, "error", "search", f"{source['name']}: {net.scrub(exc) or type(exc).__name__}")
            stats[result] = stats.get(result, 0) + 1
        with db.session() as con:
            con.execute("UPDATE sources SET last_ok = ?, last_error = NULL, last_error_at = NULL, fails = 0 WHERE id = ?", (db.iso(), source["id"]))
    status = "unconfigured" if not ok and not failed else "failed" if not ok else "partial" if failed else "ok"
    with db.session() as con:
        con.execute("UPDATE runs SET finished_at = ?, found = ?, added = ?, status = ?, stats = ? WHERE id = ?",
                    (db.iso(), found, stats.get("added", 0), status, db.dumps(stats), run_id))
        if status == "failed":
            notify.push(con, "system", "تعذر البحث في كل المصادر", "ستُعاد المحاولة خلال 30 دقيقة. التفاصيل في صفحة المصادر.", "/sources",
                        dedupe=f"search-failed:{db.iso()[:10]}")
    return {"run": run_id, "status": status, "found": found, "stats": stats}


def translate_pending(limit: int = 5) -> int:
    if not translate.ready():
        return 0
    with db.session() as con:
        rows = con.execute("SELECT id, description FROM jobs WHERE translation = 'pending' AND translation_tries < 6 AND description != ''"
                           " AND state IN ('new', 'saved', 'applied') ORDER BY score DESC LIMIT ?", (limit,)).fetchall()
    for row in rows:
        try:
            result = translate.to_arabic(row["description"])
        except Exception as exc:
            with db.session() as con:
                con.execute("UPDATE jobs SET translation_tries = translation_tries + 1 WHERE id = ?", (row["id"],))
                db.log(con, "error", "translate", net.scrub(exc) or type(exc).__name__)
            break
        with db.session() as con:
            # الشرط الأخير يمنع كتابة ترجمة نص تغيّر أثناء العمل.
            con.execute("UPDATE jobs SET description_ar = ?, translation = 'done' WHERE id = ? AND description = ?",
                        (result, row["id"], row["description"]))
    return len(rows)
