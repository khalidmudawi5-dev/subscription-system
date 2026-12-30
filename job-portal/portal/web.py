"""تطبيق الويب: كل الشاشات."""
from __future__ import annotations

import hashlib
import json
import math
import secrets
import uuid
from datetime import timedelta
from io import BytesIO

import httpx
from flask import Flask, abort, flash, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException

from . import __version__, apps, backup, config, cv, db, exports, jobs, net, pdf, prep, scoring, security, sources, translate
from .text import clean, plural, safe_url

CHANNELS = ["موقع الشركة", "LinkedIn", "Indeed", "Bayt", "Tanqeeb", "GulfTalent", "بريد", "واتساب", "ترشيح", "أخرى"]
MEET_STATUS = {"scheduled": "مجدولة", "done": "تمت", "cancelled": "ألغيت"}
FACT_KINDS = {"experience": "خبرة", "achievement": "إنجاز", "skill": "مهارة", "cert": "شهادة", "training": "تدريب"}
RUN_STATUS = {"ok": "نجحت", "partial": "نجحت جزئيًا", "failed": "فشلت", "running": "تعمل الآن", "interrupted": "انقطعت", "unconfigured": "لا مصادر مضبوطة"}


def _secret_key() -> str:
    value = config.env("PORTAL_SECRET_KEY")
    if value:
        return value
    path = config.data_dir() / "secret.key"
    if not path.is_file():
        path.write_text(secrets.token_hex(32), encoding="ascii")
        path.chmod(0o600)
    return path.read_text(encoding="ascii").strip()


def create_app() -> Flask:
    db.init()
    app = Flask(__name__, template_folder=str(config.BASE_DIR / "templates"), static_folder=str(config.BASE_DIR / "static"))
    app.config.update(SECRET_KEY=_secret_key(), MAX_CONTENT_LENGTH=220 * 1024 * 1024, MAX_FORM_MEMORY_SIZE=2_000_000,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_NAME="job_portal",
                      SESSION_COOKIE_SECURE=config.env_bool("PORTAL_HTTPS"), PERMANENT_SESSION_LIFETIME=timedelta(days=14))
    if config.env_bool("PORTAL_BEHIND_PROXY"):
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    security.init_app(app)
    _filters(app)
    _routes(app)
    return app


def _filters(app: Flask) -> None:
    def local(value, fmt="%Y-%m-%d %H:%M"):
        when = db.parse_iso(value)
        return when.astimezone(config.RIYADH).strftime(fmt) if when else ""

    def ago(value):
        when = db.parse_iso(value)
        if not when:
            return "لم يحدث بعد"
        minutes = max(0, int((db.now() - when).total_seconds() // 60))
        if minutes < 1:
            return "الآن"
        if minutes < 60:
            return "قبل " + plural(minutes, "دقيقة", "دقيقتين", "دقائق", "دقيقة")
        if minutes < 1440:
            return "قبل " + plural(minutes // 60, "ساعة", "ساعتين", "ساعات", "ساعة")
        return "قبل " + plural(minutes // 1440, "يوم", "يومين", "أيام", "يومًا")

    app.jinja_env.filters.update(local=local, ago=ago, day=lambda v: local(v, "%Y-%m-%d"), dtlocal=lambda v: local(v, "%Y-%m-%dT%H:%M"),
                                 fromjson=json.loads, safeurl=safe_url)
    app.jinja_env.globals.update(STATUS=exports.STATUS, MEET_STATUS=MEET_STATUS, RUN_STATUS=RUN_STATUS, FACT_KINDS=FACT_KINDS, REASONS=jobs.REASONS,
                                 SKILLS=scoring.SKILLS, plural=plural, version=__version__)

    @app.context_processor
    def shell():
        if not session.get("ok"):
            return {}
        with db.session() as con:
            beat = db.parse_iso(db.get_setting(con, "worker_beat"))
            return {"unseen": con.execute("SELECT COUNT(*) FROM notifications WHERE seen = 0").fetchone()[0],
                    "to_check": con.execute(f"SELECT COUNT(*) FROM jobs WHERE {jobs.NEEDS_CHECK}", {"cutoff": jobs.cutoff()}).fetchone()[0],
                    "worker_ok": bool(beat and db.now() - beat < timedelta(minutes=15))}


def _row(con, table: str, row_id: int):
    row = con.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone()     # table ثابت في الكود
    return row or abort(404)


def _confirmed() -> None:
    """الحذف والاستبدال لا يتمان إلا بتأكيد صريح من النموذج، حتى لو تعطل JavaScript."""
    if request.form.get("confirm") != "yes":
        abort(400, "لم يُنفذ شيء: هذا الإجراء يحتاج تأكيدك")


def _download(data: bytes, name: str, mime: str):
    return send_file(BytesIO(data), mimetype=mime, as_attachment=True, download_name=name)


XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _job_query(args) -> tuple[str, dict]:
    tab = args.get("tab", "fresh")
    where = {"check": jobs.NEEDS_CHECK, "saved": jobs.VISIBLE + " AND state = 'saved'"}.get(tab, jobs.VISIBLE)
    params = {"cutoff": jobs.cutoff()}
    if clean(args.get("q")):
        where += " AND (title LIKE :q OR company LIKE :q OR description LIKE :q OR description_ar LIKE :q)"
        params["q"] = f"%{clean(args['q'])}%"
    if args.get("city"):
        where += " AND city = :city"
        params["city"] = args["city"]
    if args.get("verdict") in ("apply", "skip"):
        where += " AND verdict = :verdict"
        params["verdict"] = args["verdict"]
    if (args.get("min") or "").isdigit():
        where += " AND score >= :min"
        params["min"] = int(args["min"])
    order = "posted_at DESC" if args.get("sort") == "date" else "verdict = 'apply' DESC, score DESC, posted_at DESC"
    return f"SELECT * FROM jobs WHERE {where} ORDER BY {order}", params


def _app_query(args) -> tuple[str, list]:
    where, params = ["1=1"], []
    if clean(args.get("q")):
        where.append("(a.company LIKE ? OR a.title LIKE ? OR a.notes LIKE ?)")
        params += [f"%{clean(args['q'])}%"] * 3
    if args.get("status") in exports.STATUS:
        where.append("a.status = ?")
        params.append(args["status"])
    return " AND ".join(where), params


def _routes(app: Flask) -> None:
    @app.errorhandler(HTTPException)
    def http_error(exc):
        text = {404: "الصفحة غير موجودة أو حُذف العنصر.", 413: "حجم الملف أكبر من المسموح."}.get(exc.code) or exc.description
        return render_template("error.html", code=exc.code, text=text), exc.code

    @app.errorhandler(Exception)
    def crash(exc):
        app.logger.exception("unhandled")
        try:
            with db.session() as con:
                db.log(con, "error", "web", f"{request.path}: {net.scrub(exc) or type(exc).__name__}")
        except Exception:
            app.logger.exception("log failed")
        return render_template("error.html", code=500, text="حدث خطأ غير متوقع وسُجل في سجل الأخطاء. بياناتك لم تتغير."), 500

    @app.get("/health")
    def health():
        with db.session() as con:
            con.execute("SELECT 1 FROM settings LIMIT 1")
        return {"ok": True}

    # ---------- الرئيسية ----------
    @app.get("/")
    def home():
        args = {"cutoff": jobs.cutoff()}
        with db.session() as con:
            top = con.execute(f"SELECT * FROM jobs WHERE {jobs.VISIBLE} AND verdict = 'apply' ORDER BY score DESC, posted_at DESC LIMIT 6", args).fetchall()
            counts = dict(con.execute("SELECT status, COUNT(*) FROM applications GROUP BY status").fetchall())
            meets = con.execute("SELECT * FROM interviews WHERE status = 'scheduled' AND at >= ? ORDER BY at LIMIT 4", (db.iso(db.now() - timedelta(hours=2)),)).fetchall()
            steps = con.execute("SELECT * FROM applications WHERE next_at IS NOT NULL AND next_at <= ? AND status NOT IN ('rejected','withdrawn') ORDER BY next_at LIMIT 6",
                                (db.iso(db.now() + timedelta(days=2)),)).fetchall()
            visible = con.execute(f"SELECT COUNT(*) FROM jobs WHERE {jobs.VISIBLE}", args).fetchone()[0]
            run = con.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 1").fetchone()
            todo = {"facts": con.execute("SELECT COUNT(*) FROM facts WHERE confirmed = 0").fetchone()[0],
                    "resume": not con.execute("SELECT 1 FROM resumes LIMIT 1").fetchone(),
                    "history": not con.execute("SELECT 1 FROM applications LIMIT 1").fetchone(),
                    "source": all(sources.missing(k) for k in ("mail", "jsearch", "jooble"))}
            next_run = db.get_setting(con, "next:search")
        return render_template("home.html", top=top, counts=counts, meets=meets, steps=steps, visible=visible, run=run, todo=todo, next_run=next_run)

    # ---------- الوظائف ----------
    @app.get("/jobs")
    def job_list():
        page = max(1, request.args.get("page", 1, type=int))
        sql, params = _job_query(request.args)
        with db.session() as con:
            rows = con.execute(sql, params).fetchall()
            cities = [r[0] for r in con.execute("SELECT DISTINCT city FROM jobs WHERE city != '' AND posted_at >= ? ORDER BY city", (jobs.cutoff(),))]
        pages = max(1, math.ceil(len(rows) / 25))
        return render_template("jobs.html", rows=rows[(page - 1) * 25:page * 25], total=len(rows), page=page, pages=pages, cities=cities,
                               tab=request.args.get("tab", "fresh"))

    @app.route("/jobs/new", methods=["GET", "POST"])
    def job_new():
        form = {"posted": db.now().astimezone(config.RIYADH).strftime("%Y-%m-%d")}
        if request.method == "POST" and request.form.get("action") == "read":
            url = safe_url(request.form.get("url"))
            form.update(url=url)
            try:
                status, final, page = net.fetch_page(url)
                found = sources.jsonld.postings(page, final) if status == 200 else []
                if found:
                    j = found[0]
                    form.update(title=j["title"], company=j["company"], location=j["location"], description=j["description"])
                    form["posted"] = j["posted"].astimezone(config.RIYADH).strftime("%Y-%m-%d") if j["posted"] else ""
                    flash("قُرئت بيانات الإعلان. راجعها ثم احفظ.", "good")
                else:
                    flash("الصفحة لا تنشر بيانات منظمة. انسخ تفاصيل الإعلان يدويًا.", "warn")
            except (net.NetError, httpx.HTTPError, httpx.InvalidURL) as exc:
                flash(f"تعذرت القراءة الآلية ({net.scrub(exc) or 'خطأ اتصال'}). انسخ تفاصيل الإعلان يدويًا.", "warn")
        elif request.method == "POST":
            form = {k: request.form.get(k, "") for k in ("url", "title", "company", "location", "posted", "description", "email", "phone")}
            posted = db.parse_iso(apps.local_iso(form["posted"]) or "")
            try:
                job_id = jobs.add_manual({**form, "posted": min(posted, db.now()) if posted else None, "basis": "manual", "complete": len(form["description"]) > 200})
                flash("أُضيفت الوظيفة وحُللت.", "good")
                return redirect(url_for("job_view", job_id=job_id))
            except jobs.Rejected as exc:
                if exc.match:
                    flash(f"لم تُضف: {exc.match.reason}.", "bad")
                    return redirect(url_for("application_view", app_id=exc.match.id) if exc.match.table == "applications" else url_for("job_view", job_id=exc.match.id))
                flash({"invalid": "أدخل المسمى، ورابط التقديم أو بريده.", "no_date": "أدخل تاريخ نشر صحيحًا."}.get(exc.reason, f"لم تُضف الوظيفة: {exc}."), "bad")
        return render_template("job_new.html", form=form)

    @app.get("/jobs/<int:job_id>")
    def job_view(job_id):
        with db.session() as con:
            job = _row(con, "jobs", job_id)
            if job["state"] == "excluded":
                abort(404)
            application = con.execute("SELECT * FROM applications WHERE job_id = ?", (job_id,)).fetchone()
            cvs = con.execute("SELECT * FROM cvs WHERE job_id = ? ORDER BY id DESC", (job_id,)).fetchall()
        return render_template("job.html", job=job, a=json.loads(job["analysis"]), application=application, cvs=cvs,
                               old=job["posted_at"] < jobs.cutoff(), can_translate=translate.ready())

    @app.post("/jobs/<int:job_id>/state")
    def job_state(job_id):
        state = request.form.get("state")
        if state not in ("new", "saved", "dismissed"):
            abort(400)
        with db.session() as con:
            if _row(con, "jobs", job_id)["state"] in ("applied", "excluded"):
                abort(400, "هذه الوظيفة في سجل التقديمات")
            con.execute("UPDATE jobs SET state = ? WHERE id = ?", (state, job_id))
        flash({"saved": "حُفظت الوظيفة.", "dismissed": "استُبعدت الوظيفة ولن تظهر مرة أخرى.", "new": "أُعيدت الوظيفة للقائمة."}[state], "good")
        return redirect(url_for("job_list") if state == "dismissed" else url_for("job_view", job_id=job_id))

    @app.post("/jobs/<int:job_id>/link")
    def job_link(job_id):
        with db.session() as con:
            job = _row(con, "jobs", job_id)
        action = request.form.get("action")
        if action == "works":
            result = ("ok", "أكّده خالد يدويًا")
        elif action == "closed":
            result = ("closed", "أكّد خالد أن التقديم مغلق")
        elif action == "check":
            result = net.verify_link(job["apply_url"])
        else:
            abort(400)
        with db.session() as con:
            jobs.set_link(con, job_id, *result)
        flash({"ok": "الرابط مؤكد، والوظيفة في القائمة الرئيسية.", "closed": "أُخفيت الوظيفة لأن التقديم مغلق."}.get(result[0], result[1]), "good" if result[0] == "ok" else "warn")
        return redirect(url_for("job_list", tab="check") if result[0] == "closed" else url_for("job_view", job_id=job_id))

    @app.post("/jobs/<int:job_id>/description")
    def job_description(job_id):
        text = clean(request.form.get("description"))
        if len(text) < 100:
            flash("الوصف قصير جدًا. الصق نص الإعلان كاملًا.", "bad")
            return redirect(url_for("job_view", job_id=job_id))
        with db.session() as con:
            _row(con, "jobs", job_id)
        try:
            jobs.complete_description(job_id, text)
        except jobs.Rejected as exc:
            flash(f"استُبعدت الوظيفة: {exc}.", "bad")
            return redirect(url_for("job_list"))
        flash("اكتمل الوصف وأُعيد حساب الملاءمة.", "good")
        return redirect(url_for("job_view", job_id=job_id))

    # ---------- السير ----------
    @app.post("/jobs/<int:job_id>/cv")
    def cv_create(job_id):
        with db.session() as con:
            job = _row(con, "jobs", job_id)
            content = cv.build(con, job)
            cv_id = con.execute("INSERT INTO cvs (job_id, field, lang, filename, content, created_at, updated_at) VALUES (?,?,?,?,?,?,?)",
                                (job_id, content["field"], content["lang"], cv.filename(content["field"]), db.dumps(content), db.iso(), db.iso())).lastrowid
        return redirect(url_for("cv_edit", cv_id=cv_id))

    @app.get("/cvs")
    def cv_list():
        with db.session() as con:
            rows = con.execute("SELECT c.*, j.title AS job_title, j.company FROM cvs c LEFT JOIN jobs j ON j.id = c.job_id ORDER BY c.id DESC").fetchall()
            resumes = con.execute("SELECT * FROM resumes ORDER BY is_primary DESC, id DESC").fetchall()
        return render_template("cvs.html", rows=rows, resumes=resumes)

    @app.route("/cvs/<int:cv_id>", methods=["GET", "POST"])
    def cv_edit(cv_id):
        with db.session() as con:
            row = _row(con, "cvs", cv_id)
            job = con.execute("SELECT * FROM jobs WHERE id = ?", (row["job_id"],)).fetchone()
            content = json.loads(row["content"])
            blocks, warns = cv.audit(con, content)
        if request.method == "POST":
            content = cv.from_form(request.form, content)
            with db.session() as con:
                # أي تعديل يعيدها مسودة: الملف النهائي يطابق دائمًا آخر نص محفوظ.
                con.execute("UPDATE cvs SET content = ?, field = ?, filename = ?, status = 'draft', updated_at = ? WHERE id = ?",
                            (db.dumps(content), content["field"], cv.filename(content["field"]), db.iso(), cv_id))
                blocks, warns = cv.audit(con, content)
            if request.form.get("action") != "final":
                flash("حُدّثت المعاينة.", "good")
            elif blocks:
                flash("لم يُحفظ PDF: " + "؛ ".join(blocks), "bad")
            elif warns and request.form.get("sure") != "1":
                flash("راجع الأرقام أسفل النموذج وأكّد صحتها قبل الحفظ.", "bad")
            else:
                try:
                    data = cv.to_pdf(content)
                except (cv.CvError, pdf.PdfError) as exc:
                    flash(f"لم يُحفظ PDF: {exc}", "bad")
                    return redirect(url_for("cv_edit", cv_id=cv_id))
                stored = f"{uuid.uuid4().hex}.pdf"
                (config.data_dir() / "cvs" / stored).write_bytes(data)
                with db.session() as con:
                    con.execute("UPDATE cvs SET stored = ?, pages = ?, status = 'final' WHERE id = ?", (stored, pdf.page_count(data), cv_id))
                flash("حُفظت السيرة PDF في صفحتين.", "good")
            return redirect(url_for("cv_edit", cv_id=cv_id))
        return render_template("cv_edit.html", cv=row, c=content, job=job, blocks=blocks, warns=warns)

    @app.get("/cvs/<int:cv_id>/preview")
    def cv_preview(cv_id):
        with db.session() as con:
            return cv.to_html(json.loads(_row(con, "cvs", cv_id)["content"]))

    @app.get("/cvs/<int:cv_id>/download")
    def cv_download(cv_id):
        with db.session() as con:
            row = _row(con, "cvs", cv_id)
        path = config.data_dir() / "cvs" / row["stored"]
        if row["status"] != "final" or not path.is_file():
            abort(404)
        return send_file(path, mimetype="application/pdf", as_attachment=request.args.get("view") != "1", download_name=row["filename"])

    @app.post("/resumes")
    def resume_upload():
        file = request.files.get("file")
        if not file or not file.filename:
            flash("اختر ملف السيرة أولًا.", "bad")
            return redirect(url_for("cv_list"))
        data = file.read(cv.MAX_UPLOAD + 1)
        try:
            text = cv.read_text(file.filename, data)
        except cv.CvError as exc:
            flash(f"لم تُرفع السيرة: {exc}.", "bad")
            return redirect(url_for("cv_list"))
        digest = hashlib.sha256(data).hexdigest()
        stored = uuid.uuid4().hex + (".pdf" if data[:5] == b"%PDF-" else ".docx")
        with db.session() as con:
            con.execute("BEGIN IMMEDIATE")
            old = con.execute("SELECT id FROM resumes WHERE sha256 = ?", (digest,)).fetchone()
            if old:
                flash("هذه النسخة مرفوعة من قبل.", "warn")
                return redirect(url_for("resume_view", resume_id=old["id"]))
            (config.data_dir() / "uploads" / stored).write_bytes(data)
            first = not con.execute("SELECT 1 FROM resumes LIMIT 1").fetchone()
            name = clean(file.filename)[-150:]
            resume_id = con.execute("INSERT INTO resumes (label, filename, stored, sha256, text, extracted, is_primary, created_at) VALUES (?,?,?,?,?,?,?,?)",
                                    (clean(request.form.get("label"))[:100] or name, name, stored, digest, text, db.dumps(cv.extract(text)), int(first), db.iso())).lastrowid
        flash("رُفعت السيرة واستُخرجت بياناتها. اختر ما تريد إضافته لبنك الحقائق.", "good")
        return redirect(url_for("resume_view", resume_id=resume_id))

    @app.route("/resumes/<int:resume_id>", methods=["GET", "POST"])
    def resume_view(resume_id):
        with db.session() as con:
            row = _row(con, "resumes", resume_id)
            data = json.loads(row["extracted"])
            action = request.form.get("action") if request.method == "POST" else ""
            if action == "primary":
                con.execute("UPDATE resumes SET is_primary = (id = ?)", (resume_id,))
                flash("هذه هي السيرة الأساسية الآن.", "good")
            elif action == "facts":
                kinds = {"experience": "experience", "certs": "cert", "skills": "skill"}
                added = 0
                for pick in request.form.getlist("pick"):
                    section, _, index = pick.partition(":")
                    lines = data["sections"].get(section, [])
                    if section not in kinds or not index.isdigit() or int(index) >= len(lines):
                        continue
                    line = lines[int(index)]
                    if con.execute("SELECT 1 FROM facts WHERE text_ar = ? OR text_en = ?", (line, line)).fetchone():
                        continue
                    tags = " ".join(cv.extract(line)["skills_found"])
                    arabic = data["lang"] == "ar"
                    con.execute("INSERT INTO facts (kind, text_ar, text_en, tags, confirmed, origin) VALUES (?,?,?,?,1,?)",
                                (kinds[section], line if arabic else "", "" if arabic else line, tags, f"من السيرة: {row['label']}"))
                    added += 1
                jobs.rescore_all(con)
                flash(f"أُضيفت {added} حقيقة مؤكدة. أضف ترجمتها من صفحة «ملفي» لتظهر في السير باللغتين.", "good")
            if action:
                return redirect(url_for("resume_view", resume_id=resume_id))
        return render_template("resume.html", r=row, d=data)

    @app.get("/resumes/<int:resume_id>/file")
    def resume_file(resume_id):
        with db.session() as con:
            row = _row(con, "resumes", resume_id)
        return send_file(config.data_dir() / "uploads" / row["stored"], as_attachment=True, download_name=row["filename"])

    @app.post("/<any(resumes, cvs, applications, interviews):kind>/<int:row_id>/delete")
    def delete(kind, row_id):
        _confirmed()
        folder = {"resumes": "uploads", "cvs": "cvs"}.get(kind)
        with db.session() as con:
            row = _row(con, kind, row_id)
            con.execute(f"DELETE FROM {kind} WHERE id = ?", (row_id,))      # kind محصور بالمسار
            if kind == "applications" and row["job_id"]:
                con.execute("UPDATE jobs SET state = 'dismissed' WHERE id = ?", (row["job_id"],))
        if folder and row["stored"]:
            (config.data_dir() / folder / row["stored"]).unlink(missing_ok=True)
        flash("تم الحذف.", "good")
        return redirect(url_for({"resumes": "cv_list", "cvs": "cv_list", "applications": "application_list", "interviews": "interview_list"}[kind]))

    # ---------- ملفي ----------
    @app.route("/profile", methods=["GET", "POST"])
    def profile():
        with db.session() as con:
            p = db.get_profile(con)
            if request.method == "POST":
                f = request.form
                for key in ("name_ar", "name_en", "headline_ar", "headline_en", "city_ar", "city_en", "email", "linkedin", "summary_ar", "summary_en", "salary", "notice"):
                    p[key] = clean(f.get(key))[:2500]
                p["phones"] = [clean(x) for x in f.get("phones", "").splitlines() if clean(x)][:3]
                p["years"] = f.get("years", type=int) or p["years"]
                for key in ("education", "languages"):
                    pairs = [x.split("|", 1) for x in f.get(key, "").splitlines() if x.strip()]
                    p[key] = [{"ar": clean(x[0]), "en": clean(x[-1])} for x in pairs][:12]
                rows = []
                for i in range(len(p["experience"]) + 1):
                    company = clean(f.get(f"e{i}_company"))[:200]
                    if company:
                        rows.append({"company": company, "current": f.get(f"e{i}_current") == "1",
                                     **{k: clean(f.get(f"e{i}_{k}"))[:200] for k in ("title_ar", "title_en", "start", "end")},
                                     **{k: [clean(x) for x in f.get(f"e{i}_{k}", "").splitlines() if clean(x)][:12] for k in ("bullets_ar", "bullets_en")}})
                p["experience"] = rows
                if not p["name_ar"] or not p["name_en"] or not p["phones"] or not p["email"]:
                    flash("الاسم بالعربية والإنجليزية والجوال والبريد مطلوبة.", "bad")
                else:
                    db.set_profile(con, p)
                    jobs.rescore_all(con)
                    flash("حُفظ ملفك وأُعيد حساب الملاءمة.", "good")
                    return redirect(url_for("profile"))
            facts = con.execute("SELECT * FROM facts ORDER BY confirmed, sort, id").fetchall()
        return render_template("profile.html", p=p, facts=facts)

    @app.post("/facts")
    def fact_save():
        f, action = request.form, request.form.get("action")
        fact_id = f.get("id", type=int)
        with db.session() as con:
            if action == "delete":
                _confirmed()
                con.execute("DELETE FROM facts WHERE id = ?", (fact_id,))
                message = "حُذفت الحقيقة."
            elif action == "unconfirm":
                con.execute("UPDATE facts SET confirmed = 0 WHERE id = ?", (fact_id,))
                message = "لن تُستخدم هذه الحقيقة حتى تؤكدها."
            else:
                ar, en, kind = clean(f.get("text_ar"))[:600], clean(f.get("text_en"))[:600], f.get("kind")
                if not (ar or en) or kind not in FACT_KINDS:
                    abort(400, "اكتب نص الحقيقة واختر نوعها")
                tags = " ".join(dict.fromkeys(t for t in f.getlist("tags") if t in scoring.SKILLS))
                if fact_id:
                    con.execute("UPDATE facts SET text_ar=?, text_en=?, kind=?, tags=?, confirmed=1 WHERE id=?", (ar, en, kind, tags, fact_id))
                else:
                    con.execute("INSERT INTO facts (kind, text_ar, text_en, tags, confirmed, origin) VALUES (?,?,?,?,1,'أدخلها خالد')", (kind, ar, en, tags))
                message = "أُكدت الحقيقة وستُستخدم في السير."
            jobs.rescore_all(con)
        flash(message, "good")
        return redirect(url_for("profile") + "#facts")

    # ---------- التقديم ----------
    @app.get("/jobs/<int:job_id>/apply")
    def apply_page(job_id):
        with db.session() as con:
            job = _row(con, "jobs", job_id)
            if job["state"] in ("applied", "excluded"):
                return redirect(url_for("job_view", job_id=job_id))
            cvs = con.execute("SELECT * FROM cvs WHERE job_id = ? AND status = 'final' ORDER BY id DESC", (job_id,)).fetchall()
            return render_template("apply.html", job=job, a=json.loads(job["analysis"]), cvs=cvs, cover=prep.cover(con, job), fields=prep.form_fields(con, job),
                                   emails=json.loads(job["emails"]), smtp=config.smtp_ready(), channels=CHANNELS)

    @app.post("/jobs/<int:job_id>/apply")
    def apply_record(job_id):
        action = request.form.get("action")
        if request.form.get("approve") != str(job_id):
            abort(400, "لم يُرسل أو يُسجل شيء: ضع علامة الموافقة على هذه الوظيفة أولًا")
        cv_id = request.form.get("cv_id", type=int)
        try:
            if action == "email":
                if not config.smtp_ready():
                    abort(400, "إعدادات البريد غير مضبوطة")
                app_id = apps.send_by_email(job_id, clean(request.form.get("to")), clean(request.form.get("subject"))[:300], request.form.get("body", "")[:10000], cv_id)
                with db.session() as con:
                    sent = _row(con, "applications", app_id)["status"] == "applied"
                flash("أُرسل التقديم وسُجل." if sent else "لم يتأكد الإرسال. افحص مجلد «المرسل» قبل أي محاولة جديدة.", "good" if sent else "bad")
            elif action == "record":
                with db.session() as con:
                    con.execute("BEGIN IMMEDIATE")
                    job = _row(con, "jobs", job_id)
                    if cv_id and not con.execute("SELECT 1 FROM cvs WHERE id = ? AND job_id = ?", (cv_id, job_id)).fetchone():
                        cv_id = None
                    apps.approve(con, job, "record", f"قدّم خالد بنفسه: {job['apply_url']}")
                    app_id = apps.create(con, {"company": job["company"], "title": job["title"], "url": job["url"], "channel": request.form.get("channel"), "cv_id": cv_id,
                                               "notes": request.form.get("notes")}, job)
                flash("سُجل التقديم، ولن تظهر هذه الوظيفة كجديدة مرة أخرى.", "good")
            else:
                abort(400)
        except apps.Duplicate as exc:
            flash(f"لم يُسجل: سبق التقديم ({exc.match.reason}).", "bad")
            app_id = exc.match.id
        except ValueError as exc:
            flash(str(exc), "bad")
            return redirect(url_for("apply_page", job_id=job_id))
        return redirect(url_for("application_view", app_id=app_id))

    @app.get("/applications")
    def application_list():
        where, params = _app_query(request.args)
        with db.session() as con:
            rows = con.execute(f"SELECT a.*, c.filename AS cv_file FROM applications a LEFT JOIN cvs c ON c.id = a.cv_id WHERE {where} ORDER BY a.applied_at DESC", params).fetchall()
        return render_template("applications.html", rows=rows, channels=CHANNELS, today=db.now().astimezone(config.RIYADH).strftime("%Y-%m-%d"))

    @app.post("/applications")
    def application_new():
        try:
            with db.session() as con:
                con.execute("BEGIN IMMEDIATE")
                app_id = apps.create(con, request.form.to_dict())
            flash("أُضيف التقديم للسجل.", "good")
        except apps.Duplicate as exc:
            flash(f"موجود في السجل من قبل: {exc.match.reason}.", "bad")
            app_id = exc.match.id
        except ValueError as exc:
            flash(str(exc), "bad")
            return redirect(url_for("application_list"))
        return redirect(url_for("application_view", app_id=app_id))

    @app.post("/applications/import")
    def application_import():
        file = request.files.get("file")
        try:
            rows = exports.read_table(file.filename or "", file.read(10_000_001)[:10_000_000]) if file else []
        except ValueError as exc:
            flash(f"لم يُستورد شيء: {exc}.", "bad")
            return redirect(url_for("application_list"))
        added = dup = bad = 0
        with db.session() as con:
            con.execute("BEGIN IMMEDIATE")
            for row in rows:
                try:
                    apps.create(con, row, status=exports.status_key(row.get("status", "")))
                    added += 1
                except apps.Duplicate:
                    dup += 1
                except ValueError:
                    bad += 1
        flash(f"أُضيف {added} تقديم. مكرر: {dup}. ناقص: {bad}.", "good" if added else "warn")
        return redirect(url_for("application_list"))

    @app.route("/applications/<int:app_id>", methods=["GET", "POST"])
    def application_view(app_id):
        with db.session() as con:
            row = _row(con, "applications", app_id)
            if request.method == "POST":
                f = request.form
                status = f.get("status") if f.get("status") in exports.STATUS else row["status"]
                reply = clean(f.get("reply"))[:4000]
                con.execute("UPDATE applications SET status=?, channel=?, applied_at=?, reply=?, reply_at=?, next_step=?, next_at=?, notes=?, links=?, updated_at=? WHERE id=?",
                            (status, clean(f.get("channel"))[:100], apps.local_iso(f.get("applied_at", ""), row["applied_at"]), reply,
                             (row["reply_at"] or db.iso()) if reply else None, clean(f.get("next_step"))[:500], apps.local_iso(f.get("next_at", "")),
                             clean(f.get("notes"))[:4000], clean(f.get("links"))[:2000], db.iso(), app_id))
                flash("حُفظت المتابعة.", "good")
                return redirect(url_for("application_view", app_id=app_id))
            cv_row = con.execute("SELECT * FROM cvs WHERE id = ?", (row["cv_id"],)).fetchone()
            meets = con.execute("SELECT * FROM interviews WHERE application_id = ? ORDER BY at", (app_id,)).fetchall()
        return render_template("application.html", a=row, cv=cv_row, meets=meets, channels=CHANNELS)

    # ---------- المقابلات ----------
    @app.route("/interviews", methods=["GET", "POST"])
    def interview_list():
        with db.session() as con:
            if request.method == "POST":
                f = request.form
                at = apps.local_iso(f.get("at", ""))
                app_row = con.execute("SELECT * FROM applications WHERE id = ?", (f.get("application_id", type=int),)).fetchone()
                company = clean(f.get("company"))[:200] or (app_row["company"] if app_row else "")
                title = clean(f.get("title"))[:300] or (app_row["title"] if app_row else "")
                if not at or not company:
                    flash("اختر التقديم أو اكتب الشركة، وحدد الموعد.", "bad")
                    return redirect(url_for("interview_list"))
                meet_id = con.execute("INSERT INTO interviews (application_id, company, title, at, people, place, created_at) VALUES (?,?,?,?,?,?,?)",
                                      (app_row["id"] if app_row else None, company, title, at, clean(f.get("people"))[:500], clean(f.get("place"))[:500], db.iso())).lastrowid
                if app_row and app_row["status"] in ("applied", "replied"):
                    con.execute("UPDATE applications SET status = 'interview', updated_at = ? WHERE id = ?", (db.iso(), app_row["id"]))
                _prepare(con, meet_id)
                flash("أُضيفت المقابلة وجُهز التحضير.", "good")
                return redirect(url_for("interview_view", meet_id=meet_id))
            rows = con.execute("SELECT * FROM interviews ORDER BY status = 'scheduled' DESC, at DESC").fetchall()
            choices = con.execute("SELECT id, company, title FROM applications WHERE status NOT IN ('rejected', 'withdrawn') ORDER BY applied_at DESC").fetchall()
        return render_template("interviews.html", rows=rows, choices=choices, picked=request.args.get("app", type=int))

    def _prepare(con, meet_id):
        row = _row(con, "interviews", meet_id)
        job = con.execute("SELECT j.* FROM jobs j JOIN applications a ON a.job_id = j.id WHERE a.id = ?", (row["application_id"],)).fetchone()
        con.execute("UPDATE interviews SET prep = ? WHERE id = ?", (db.dumps(prep.interview_pack(con, row, job, json.loads(row["research"]))), meet_id))

    @app.route("/interviews/<int:meet_id>", methods=["GET", "POST"])
    def interview_view(meet_id):
        with db.session() as con:
            row = _row(con, "interviews", meet_id)
        research, pack = json.loads(row["research"]), json.loads(row["prep"])
        if request.method == "POST":
            f, action = request.form, request.form.get("action")
            if action == "lookup":
                try:
                    research["found"] = prep.lookup_company(row["company"])
                    flash("راجع النتائج واختر ما يخص الشركة فعلًا." if research["found"] else "لا نتائج في ويكيبيديا. استخدم روابط البحث.", "good" if research["found"] else "warn")
                except net.NetError as exc:
                    flash(f"تعذر البحث: {exc}", "bad")
            elif action == "save":
                research.update({k: clean(f.get(k))[:4000] for k in ("about", "products", "competitors", "news")})
                pack.update({k: f.get(k, "").replace("\r\n", "\n")[:8000] for k in ("script", "thanks", "thanks_en")})
            with db.session() as con:
                if action == "save":
                    con.execute("UPDATE interviews SET at=?, people=?, place=?, status=?, notes=?, prep=? WHERE id=?",
                                (apps.local_iso(f.get("at", ""), row["at"]), clean(f.get("people"))[:500], clean(f.get("place"))[:500],
                                 f.get("status") if f.get("status") in MEET_STATUS else row["status"], clean(f.get("notes"))[:6000], db.dumps(pack), meet_id))
                    flash("حُفظت المقابلة.", "good")
                con.execute("UPDATE interviews SET research = ? WHERE id = ?", (db.dumps(research), meet_id))
                if action == "rebuild":
                    _prepare(con, meet_id)
                    flash("أُعيد تجهيز السكريبت والأسئلة من حقائقك الحالية.", "good")
            return redirect(url_for("interview_view", meet_id=meet_id))
        return render_template("interview.html", meet=row, r=research, p=pack, links=prep.research_links(row["company"]))

    @app.get("/interviews/<int:meet_id>/calendar.ics")
    def interview_ics(meet_id):
        with db.session() as con:
            m = _row(con, "interviews", meet_id)
        esc = lambda v: v.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")   # noqa: E731
        start = db.parse_iso(m["at"])
        stamp = lambda d: d.strftime("%Y%m%dT%H%M%SZ")      # noqa: E731
        body = "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//job-portal//AR", "BEGIN:VEVENT", f"UID:interview-{meet_id}@job-portal", f"DTSTAMP:{stamp(db.now())}",
                            f"DTSTART:{stamp(start)}", f"DTEND:{stamp(start + timedelta(hours=1))}", f"SUMMARY:{esc('مقابلة ' + m['company'])}",
                            f"LOCATION:{esc(m['place'])}", f"DESCRIPTION:{esc(m['title'])}", "END:VEVENT", "END:VCALENDAR", ""])
        return _download(body.encode(), "interview.ics", "text/calendar")

    # ---------- المصادر والبحث ----------
    @app.route("/sources", methods=["GET", "POST"])
    def source_page():
        with db.session() as con:
            if request.method == "POST":
                f, action = request.form, request.form.get("action")
                if action == "run":
                    db.set_setting(con, "search_now", "1")
                    flash("طُلب البحث، وسيبدأ خلال نصف دقيقة إن كانت خدمة البحث تعمل.", "good")
                elif action == "add":
                    url = safe_url(f.get("url"))
                    if not url:
                        flash("أدخل رابط صفحة وظائف صحيحًا.", "bad")
                    elif net.is_manual(url):
                        flash("شروط هذا الموقع تمنع القراءة الآلية. فعّل تنبيهات الوظائف منه إلى بريدك، وستقرؤها البوابة.", "warn")
                    else:
                        kind, target = sources.detect(url)
                        done = con.execute("INSERT OR IGNORE INTO sources (kind, name, target) VALUES (?,?,?)", (kind, clean(f.get("name"))[:100] or target[:100], target)).rowcount
                        flash(f"أُضيف المصدر ({sources.KINDS[kind]})." if done else "المصدر موجود من قبل.", "good" if done else "warn")
                elif action == "toggle":
                    con.execute("UPDATE sources SET enabled = 1 - enabled WHERE id = ?", (f.get("id", type=int),))
                elif action == "delete":
                    _confirmed()
                    con.execute("DELETE FROM sources WHERE id = ?", (f.get("id", type=int),))
                    flash("حُذف المصدر.", "good")
                elif action == "settings":
                    db.set_setting(con, "queries", "\n".join(clean(x)[:100] for x in f.get("queries", "").splitlines() if clean(x)))
                    db.set_setting(con, "company_policy", "company" if f.get("company_policy") == "company" else "job")
                    for key in ("strong_score", "min_score"):
                        db.set_setting(con, key, max(0, min(100, f.get(key, 0, type=int))))
                    jobs.rescore_all(con)
                    flash("حُفظت إعدادات البحث.", "good")
                return redirect(url_for("source_page"))
            return render_template("sources.html", rows=con.execute("SELECT * FROM sources ORDER BY id").fetchall(), kinds=sources.KINDS, missing=sources.missing,
                                   runs=con.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 15").fetchall(),
                                   logs=con.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 40").fetchall(),
                                   beat=db.get_setting(con, "worker_beat"), next_run=db.get_setting(con, "next:search"), hours=config.search_interval_hours(),
                                   s={k: db.get_setting(con, k) for k in ("queries", "company_policy", "strong_score", "min_score")},
                                   channels={"Telegram": config.telegram_ready(), "البريد": config.smtp_ready() and bool(config.env("NOTIFY_EMAIL")), "الترجمة": translate.ready(),
                                             "قراءة الردود": config.imap_ready()})

    @app.route("/notifications", methods=["GET", "POST"])
    def notification_list():
        with db.session() as con:
            if request.method == "POST":
                con.execute("UPDATE notifications SET seen = 1 WHERE seen = 0")
                return redirect(url_for("notification_list"))
            rows = con.execute("SELECT n.*, (SELECT GROUP_CONCAT(channel || ':' || status) FROM deliveries d WHERE d.notification_id = n.id) AS sent"
                               " FROM notifications n ORDER BY id DESC LIMIT 100").fetchall()
        return render_template("notifications.html", rows=rows)

    # ---------- التصدير والنسخ ----------
    @app.get("/export/<any(jobs, applications):kind>.<any(xlsx, pdf):ext>")
    def export(kind, ext):
        with db.session() as con:
            if kind == "jobs":
                sql, params = _job_query(request.args)
                title, columns, rows = "الوظائف", exports.JOB_COLUMNS, exports.job_rows(con.execute(sql, params))
            else:
                where, params = _app_query(request.args)
                title, columns, rows = "التقديمات", exports.APP_COLUMNS, exports.application_rows(con, where, params)
        name = f"{title}-{db.now().astimezone(config.RIYADH):%Y-%m-%d}.{ext}"
        if ext == "xlsx":
            return _download(exports.xlsx(title, columns, rows), name, XLSX)
        try:
            return _download(exports.table_pdf(title, columns, rows), name, "application/pdf")
        except pdf.PdfError as exc:
            flash(f"تعذر إنشاء PDF: {exc}", "bad")
            return redirect(url_for("job_list" if kind == "jobs" else "application_list"))

    @app.route("/backup", methods=["GET", "POST"])
    def backup_page():
        folder = config.data_dir() / "backups"
        if request.method == "POST":
            if request.form.get("action") == "create":
                flash(f"أُنشئت النسخة {backup.create().name}.", "good")
            elif request.form.get("action") == "restore":
                _confirmed()
                file = request.files.get("file")
                try:
                    safety = backup.restore(file.read() if file else b"")
                    flash(f"استُعيدت البيانات. نسخة الأمان مما كان قبلها: {safety.name}", "good")
                except backup.BackupError as exc:
                    flash(f"لم تتغير بياناتك: {exc}.", "bad")
            return redirect(url_for("backup_page"))
        files = sorted(folder.glob("*.zip"), key=lambda f: f.stat().st_mtime, reverse=True)
        return render_template("backup.html", files=[(f.name, f.stat().st_size, f.stat().st_mtime) for f in files], folder=folder)

    @app.get("/backup/<name>")
    def backup_file(name):
        path = next((f for f in (config.data_dir() / "backups").glob("*.zip") if f.name == name), None) or abort(404)
        return send_file(path, as_attachment=True, download_name=name)
