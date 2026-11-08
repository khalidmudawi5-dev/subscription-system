"""تقرير المتطلبات: السجل، المرفقات، الترتيب، وتوليد التقرير."""
import html as html_lib
import io
import os
import subprocess
from datetime import date
from urllib.parse import quote

from flask import Response, abort, flash, jsonify, redirect, render_template, request, send_file, url_for

from db import connect, execute, execute_many, fetchall, fetchone
import quote_service as qsvc
from ds.common import _report_browser_executable
from ds.config import BASE_DIR
from ds.security import audit, current_user, login_required, require_permission
from ds.settings_store import get_int_setting
from ds.utils import safe_date
from ds.web import app


# ===========================================================================
# تقرير المتطلبات - رصد التواجد — سجل متطلبات/تحسينات يُدخله المستخدم يدويًا،
# قابل للتعديل، يحفظ آخر من عدّل ومتى، ويُستخدم لاحقًا لتوليد تقرير مصنّف حسب
# أقسام يختارها المستخدم بنفسه وقت توليد كل تقرير (وليس تصنيفًا ثابتًا مخزّنًا).
# ===========================================================================
REQUIREMENT_STATUS_OPTIONS = ["غير مرفوع", "مرفوع", "معتمد", "مرفوض"]


REQUIREMENT_PRIORITY_OPTIONS = ["منخفضة", "متوسطة", "عالية", "حرجة"]


REQUIREMENT_TYPE_OPTIONS = ["مشكلة", "تحسين", "جديد"]


REQUIREMENT_EXECUTION_STATUS_OPTIONS = ["قيد الدراسة", "قيد التنفيذ", "منفذ", "مؤجل", "غير منفذ"]


REQUIREMENT_RELEASE_STATUS_OPTIONS = ["نسخة stage", "تم النشر"]


# الأنظمة التي يُتابَع لها سجل متطلبات — كل نظام له تاب مستقل في الصفحة وتقرير
# مستقل عند التوليد. الترتيب هنا هو ترتيب ظهور التابات.
REQUIREMENT_SYSTEMS = ["رصد التواجد", "رصد الفوترة", "رصد اللجان"]


DEFAULT_REQUIREMENT_SYSTEM = REQUIREMENT_SYSTEMS[0]


def _normalize_requirement_system(value):
    """يرجّع اسم نظام صالح دائمًا. أي قيمة فاضية أو غير معروفة (رابط قديم
    محفوظ، أو صف قديم قبل إضافة عمود النظام) ترجع للنظام الافتراضي بدل ما
    تعطي صفحة فاضية."""
    value = (value or "").strip()
    return value if value in REQUIREMENT_SYSTEMS else DEFAULT_REQUIREMENT_SYSTEM


# أقسام التقرير — تُختار يدويًا لكل عنصر عند توليد كل تقرير (نفس فكرة تقرير
# "رصد التواجد" الدوري)، وليست حقلاً ثابتًا يُخزَّن مع المتطلب.
REQUIREMENT_REPORT_SECTIONS = [
    ("urgent", "مشاكل تحتاج معالجة - أولوية عاجلة للتشغيل"),
    ("features", "ميزات إضافية وتحسينات تطويرية"),
    ("upgrade", "جدولة ترقية النظام"),
]


REQUIREMENT_REPORT_SECTION_LABELS = dict(REQUIREMENT_REPORT_SECTIONS)


_ARABIC_MONTHS = [
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
]


def _arabic_month_name(d):
    if not d:
        return None
    return _ARABIC_MONTHS[d.month - 1]


def _requirement_suggest_section(requirement_type):
    """اقتراح افتراضي فقط (يظهر كقيمة مبدئية في قائمة الاختيار عند بناء
    التقرير) — المستخدم يقدر يغيّره بحرية لكل تقرير، تمامًا كما طلب."""
    if requirement_type == "مشكلة":
        return "urgent"
    if requirement_type in ("تحسين", "جديد"):
        return "features"
    return ""


# ترتيب عرض المتطلبات: الصفوف بدون ترتيب يدوي (SortOrder IS NULL — كل الصفوف
# القديمة وأي متطلب جديد) أولاً بنفس الترتيب السابق تمامًا (الأحدث تاريخًا)،
# ثم الصفوف المرتبة يدويًا بالسحب والإفلات حسب SortOrder. يُستخدم نفس الترتيب
# في صفحة السجل وصفحة بناء التقرير وفي التحقق عند حفظ الترتيب.
_REQUIREMENT_ORDER_SQL = (
    "CASE WHEN r.SortOrder IS NULL THEN 0 ELSE 1 END, r.SortOrder ASC, "
    "r.RequirementDate DESC, r.Id DESC"
)


def _requirement_row_query(extra_where="", params=(), offset=None, limit=None):
    """يبني استعلام سجل المتطلبات. بدون offset/limit يرجع كل الصفوف المطابقة
    (تُستخدم هكذا في صفحة بناء التقرير/الطباعة حيث يحتاج المستخدم كل العناصر
    أمامه ليختار منها). مع تمرير offset/limit يُضاف OFFSET...FETCH NEXT لصفحة
    واحدة فقط (تُستخدم في صفحة سجل المتطلبات الرئيسية لدعم الترقيم)."""
    paging_sql = " OFFSET ? ROWS FETCH NEXT ? ROWS ONLY" if limit is not None else ""
    sql = f"""
        SELECT r.Id AS id, r.ClientOrTeam AS client_or_team, r.RequirementText AS requirement_text,
               r.Status AS status, r.Priority AS priority, r.RequirementType AS requirement_type,
               r.Goal AS goal, r.ProposedSolution AS proposed_solution,
               r.RequirementDate AS requirement_date, r.MonthLabel AS month_label, r.Sprint AS sprint,
               r.ExecutionStatus AS execution_status, r.ExecutionDate AS execution_date,
               r.ReleaseStatus AS release_status, r.Comment AS comment,
               r.SystemName AS system_name,
               (SELECT COUNT(*) FROM dbo.RequirementAttachments a WHERE a.RequirementId = r.Id AND a.IsDeleted = 0) AS attachment_count,
               r.LastReportSection AS last_report_section,
               r.CreatedAt AS created_at, cu.Name AS created_by_name,
               r.UpdatedAt AS updated_at, uu.Name AS updated_by_name
        FROM dbo.RequirementLog r
        LEFT JOIN dbo.Users cu ON cu.Id = r.CreatedBy
        LEFT JOIN dbo.Users uu ON uu.Id = r.UpdatedBy
        WHERE r.IsDeleted = 0 {extra_where}
        ORDER BY {_REQUIREMENT_ORDER_SQL}{paging_sql}
    """
    call_params = list(params)
    if limit is not None:
        call_params += [offset or 0, limit]
    return fetchall(sql, tuple(call_params))


def _requirement_count(extra_where="", params=()):
    row = fetchone(
        f"SELECT COUNT(*) AS c FROM dbo.RequirementLog r WHERE r.IsDeleted = 0 {extra_where}",
        tuple(params),
    )
    return row["c"] if row else 0


def _requirement_system_where(system):
    """شرط تصفية المتطلبات على نظام واحد. النظام الافتراضي يشمل أيضًا الصفوف
    التي لم يُسجَّل لها نظام (صفوف قديمة أو مُدخلة قبل هذا التحديث) حتى لا
    يختفي أي متطلب موجود من الصفحة بأي حال."""
    if system == DEFAULT_REQUIREMENT_SYSTEM:
        return " AND (r.SystemName=? OR r.SystemName IS NULL OR LTRIM(RTRIM(r.SystemName))=N'')", [system]
    return " AND r.SystemName=?", [system]


def _requirement_system_counts():
    """عدد المتطلبات في كل نظام — يظهر كعدّاد بجانب اسم التاب."""
    counts = {}
    for system in REQUIREMENT_SYSTEMS:
        where, params = _requirement_system_where(system)
        counts[system] = _requirement_count(where, tuple(params))
    return counts


def _requirements_filters():
    return {
        "system": _normalize_requirement_system(request.values.get("system")),
        "status": (request.values.get("status") or "").strip(),
        "priority": (request.values.get("priority") or "").strip(),
        "requirement_type": (request.values.get("requirement_type") or "").strip(),
        "execution_status": (request.values.get("execution_status") or "").strip(),
        "q": (request.values.get("q") or "").strip(),
    }


def _requirements_context():
    filters = _requirements_filters()
    where, params = _requirement_system_where(filters["system"])
    if filters["status"]:
        where += " AND r.Status=?"; params.append(filters["status"])
    if filters["priority"]:
        where += " AND r.Priority=?"; params.append(filters["priority"])
    if filters["requirement_type"]:
        where += " AND r.RequirementType=?"; params.append(filters["requirement_type"])
    if filters["execution_status"]:
        where += " AND r.ExecutionStatus=?"; params.append(filters["execution_status"])
    if filters["q"]:
        where += " AND (r.RequirementText LIKE ? OR r.ClientOrTeam LIKE ? OR r.Goal LIKE ?)"
        like = f"%{filters['q']}%"
        params += [like, like, like]

    try:
        page = max(int(request.values.get("page", "1") or 1), 1)
    except (TypeError, ValueError):
        page = 1
    default_per_page = min(max(get_int_setting("page_size", 20), 10), 100)
    try:
        requested_per_page = int(request.values.get("per_page", default_per_page) or default_per_page)
    except (TypeError, ValueError):
        requested_per_page = default_per_page
    per_page = requested_per_page if requested_per_page in {10, 20, 50, 100} else default_per_page

    total = _requirement_count(where, tuple(params))
    pages = max((total + per_page - 1) // per_page, 1)
    if page > pages:
        page = pages
    offset = (page - 1) * per_page
    rows = _requirement_row_query(where, tuple(params), offset=offset, limit=per_page)

    return {
        "requirements": rows,
        "filters": filters,
        "systems": REQUIREMENT_SYSTEMS,
        "current_system": filters["system"],
        "system_counts": _requirement_system_counts(),
        "status_options": REQUIREMENT_STATUS_OPTIONS,
        "priority_options": REQUIREMENT_PRIORITY_OPTIONS,
        "type_options": REQUIREMENT_TYPE_OPTIONS,
        "execution_status_options": REQUIREMENT_EXECUTION_STATUS_OPTIONS,
        "release_status_options": REQUIREMENT_RELEASE_STATUS_OPTIONS,
        "total": total,
        "page": page,
        "pages": pages,
        "per_page": per_page,
        "offset": offset,
        "page_start": max(1, page - 2),
        "page_end": min(pages, page + 2),
    }


def _requirements_fragment_response(toast_message=None, toast_category="success"):
    html = render_template("_requirements_panel.html", **_requirements_context())
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


def _requirement_form_fields():
    requirement_date = safe_date(request.form.get("requirement_date"))
    execution_date = safe_date(request.form.get("execution_date"))
    month_label = (request.form.get("month_label") or "").strip() or _arabic_month_name(requirement_date)
    return {
        "system_name": _normalize_requirement_system(request.form.get("system_name")),
        "client_or_team": (request.form.get("client_or_team") or "").strip() or None,
        "requirement_text": (request.form.get("requirement_text") or "").strip(),
        "status": (request.form.get("status") or "").strip() or None,
        "priority": (request.form.get("priority") or "").strip() or None,
        "requirement_type": (request.form.get("requirement_type") or "").strip() or None,
        "goal": (request.form.get("goal") or "").strip() or None,
        "proposed_solution": (request.form.get("proposed_solution") or "").strip() or None,
        "requirement_date": requirement_date,
        "month_label": month_label,
        "sprint": (request.form.get("sprint") or "").strip() or None,
        "execution_status": (request.form.get("execution_status") or "").strip() or None,
        "execution_date": execution_date,
        "release_status": (request.form.get("release_status") or "").strip() or None,
        "comment": (request.form.get("comment") or "").strip() or None,
    }


@app.get("/requirements")
@login_required
@require_permission("requirements.view")
def requirements():
    context = _requirements_context()
    # طلب AJAX (روابط الترقيم/الفلترة عبر ds-ajax-list.js) يجب أن يرجع مقطع
    # الجدول (panel) فقط، تمامًا مثل صفحة الاشتراكات (_render_subscription_list).
    # بدون هذا الفرع، كان الرابط نفسه يرجع الصفحة كاملة (بما فيها القائمة
    # الجانبية وشريط العنوان) فتُحقن داخل الحاوية الجزئية نفسها، فتظهر عناصر
    # الصفحة مكررة (Duplicate) عند الضغط على أي رقم صفحة أو رابط ترقيم.
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return Response(render_template("_requirements_panel.html", **context), mimetype="text/html")
    return render_template("requirements.html", **context)


@app.post("/requirements/add")
@login_required
@require_permission("requirements.manage")
def requirement_add():
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    fields = _requirement_form_fields()
    if not fields["requirement_text"]:
        message, category = "اكتب نص المتطلب.", "error"
    else:
        me = current_user()
        execute(
            """
            INSERT INTO dbo.RequirementLog(
                ClientOrTeam, RequirementText, Status, Priority, RequirementType, Goal,
                ProposedSolution, RequirementDate, MonthLabel, Sprint, ExecutionStatus,
                ExecutionDate, ReleaseStatus, Comment, SystemName, CreatedBy
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                fields["client_or_team"], fields["requirement_text"], fields["status"], fields["priority"],
                fields["requirement_type"], fields["goal"], fields["proposed_solution"], fields["requirement_date"],
                fields["month_label"], fields["sprint"], fields["execution_status"], fields["execution_date"],
                fields["release_status"], fields["comment"], fields["system_name"], me["id"],
            ),
        )
        audit("إضافة متطلب", "requirement", None, fields["requirement_text"][:120])
        message, category = "تمت إضافة المتطلب بنجاح.", "success"
    if is_ajax:
        return jsonify({"message": message, "category": category})
    flash(message, category)
    return redirect(url_for("requirements", system=_normalize_requirement_system(request.values.get("system_name") or request.values.get("system"))))


@app.get("/requirements/panel")
@login_required
@require_permission("requirements.view")
def requirements_panel():
    return Response(render_template("_requirements_panel.html", **_requirements_context()), mimetype="text/html")


@app.post("/requirements/<int:requirement_id>/edit")
@login_required
@require_permission("requirements.manage")
def requirement_edit(requirement_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    existing = fetchone("SELECT Id, SystemName FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0", (requirement_id,))
    if not existing:
        abort(404)
    fields = _requirement_form_fields()
    # لو انتقل المتطلب لنظام آخر، رقم ترتيبه القديم لا معنى له في النظام الجديد،
    # فيُصفَّر ليظهر أعلى قائمة النظام الجديد مثل أي متطلب جديد.
    system_changed = _normalize_requirement_system(existing.get("SystemName")) != fields["system_name"]
    if not fields["requirement_text"]:
        message, category = "اكتب نص المتطلب.", "error"
    else:
        me = current_user()
        execute(
            """
            UPDATE dbo.RequirementLog SET
                ClientOrTeam=?, RequirementText=?, Status=?, Priority=?, RequirementType=?, Goal=?,
                ProposedSolution=?, RequirementDate=?, MonthLabel=?, Sprint=?, ExecutionStatus=?,
                ExecutionDate=?, ReleaseStatus=?, Comment=?, SystemName=?, UpdatedBy=?, UpdatedAt=SYSDATETIME(),
                SortOrder=CASE WHEN ?=1 THEN NULL ELSE SortOrder END
            WHERE Id=?
            """,
            (
                fields["client_or_team"], fields["requirement_text"], fields["status"], fields["priority"],
                fields["requirement_type"], fields["goal"], fields["proposed_solution"], fields["requirement_date"],
                fields["month_label"], fields["sprint"], fields["execution_status"], fields["execution_date"],
                fields["release_status"], fields["comment"], fields["system_name"], me["id"],
                1 if system_changed else 0, requirement_id,
            ),
        )
        audit("تعديل متطلب", "requirement", requirement_id, fields["requirement_text"][:120])
        message, category = "تم حفظ تعديلات المتطلب.", "success"
    if is_ajax:
        return jsonify({"message": message, "category": category})
    flash(message, category)
    return redirect(url_for("requirements", system=_normalize_requirement_system(request.values.get("system_name") or request.values.get("system"))))


# صفحة توليد التقرير ترسل كل صفوف النظام دفعة واحدة، لذلك الحد أعلى من حجم صفحة السجل.
REQUIREMENT_REORDER_MAX_ROWS = 5000


class _ReorderConflict(Exception):
    pass


def _apply_requirement_reorder(system, old_ids, new_ids):
    """يحفظ ترتيبًا جديدًا لمجموعة صفوف متتالية (الصفحة المعروضة) داخل نظام واحد.

    old_ids: معرّفات الصفوف كما كانت معروضة قبل السحب (بالترتيب).
    new_ids: نفس المعرّفات بالترتيب الجديد بعد الإفلات.

    يقرأ الترتيب الحالي الكامل للنظام داخل نفس المعاملة (مع قفل الصفوف)،
    ويتأكد أن old_ids ما زالت متتالية وبنفس الترتيب — أي أن ما رآه المستخدم
    هو الحالة الحالية فعلاً (لم يُضف/يُحذف/يُرتَّب شيء من مستخدم آخر بينها).
    إن لم تكن كذلك يرفع _ReorderConflict ولا يُحفظ أي شيء. بعدها يُعاد ترقيم
    كل صفوف النظام 1..N في معاملة واحدة (كلها أو لا شيء). لا يغيّر المحتوى
    ولا Id ولا UpdatedAt/UpdatedBy — ترتيب العرض فقط."""
    where, params = _requirement_system_where(system)
    with connect() as con:
        cur = con.cursor()
        cur.execute(
            f"SELECT r.Id FROM dbo.RequirementLog r WITH (UPDLOCK, HOLDLOCK) "
            f"WHERE r.IsDeleted = 0 {where} ORDER BY {_REQUIREMENT_ORDER_SQL}",
            tuple(params),
        )
        current = [int(row[0]) for row in cur.fetchall()]
        if not old_ids or old_ids[0] not in current:
            raise _ReorderConflict()
        start = current.index(old_ids[0])
        if current[start:start + len(old_ids)] != old_ids:
            raise _ReorderConflict()
        updated = current[:start] + new_ids + current[start + len(old_ids):]
        cur.executemany(
            "UPDATE dbo.RequirementLog SET SortOrder=? WHERE Id=? AND IsDeleted=0",
            [(index + 1, rid) for index, rid in enumerate(updated)],
        )
        con.commit()
    return updated


@app.post("/requirements/reorder")
@login_required
@require_permission("requirements.manage")
def requirements_reorder():
    payload = request.get_json(silent=True) or {}
    system = _normalize_requirement_system(payload.get("system"))
    try:
        old_ids = [int(x) for x in (payload.get("old_ids") or [])]
        new_ids = [int(x) for x in (payload.get("new_ids") or [])]
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "بيانات الترتيب غير صالحة.", "category": "error"}), 400
    if (
        len(old_ids) < 2
        or len(old_ids) > REQUIREMENT_REORDER_MAX_ROWS
        or len(set(old_ids)) != len(old_ids)
        or sorted(old_ids) != sorted(new_ids)
    ):
        return jsonify({"ok": False, "message": "بيانات الترتيب غير صالحة.", "category": "error"}), 400
    if old_ids == new_ids:
        return jsonify({"ok": True, "message": "لم يتغير الترتيب.", "category": "success"})
    try:
        _apply_requirement_reorder(system, old_ids, new_ids)
    except _ReorderConflict:
        return jsonify({
            "ok": False,
            "message": "تغيّرت قائمة المتطلبات منذ فتح الصفحة، فلم يُحفظ الترتيب. تم تحديث الجدول، أعد المحاولة.",
            "category": "error",
        }), 409
    except Exception:
        app.logger.exception("requirements reorder failed")
        return jsonify({"ok": False, "message": "تعذّر حفظ الترتيب. لم يتغير شيء، حاول مرة أخرى.", "category": "error"}), 500
    moved = next((rid for i, rid in enumerate(new_ids) if old_ids[i] != rid), None)
    try:
        audit("إعادة ترتيب المتطلبات", "requirement", moved, f"{system}")
    except Exception:
        app.logger.exception("audit for requirements reorder failed")
    return jsonify({"ok": True, "message": "تم حفظ الترتيب الجديد.", "category": "success"})


@app.post("/requirements/<int:requirement_id>/delete")
@login_required
@require_permission("requirements.manage")
def requirement_delete(requirement_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    row = fetchone("SELECT Id, RequirementText FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0", (requirement_id,))
    if not row:
        abort(404)
    me = current_user()
    execute(
        "UPDATE dbo.RequirementLog SET IsDeleted=1, UpdatedBy=?, UpdatedAt=SYSDATETIME() WHERE Id=?",
        (me["id"], requirement_id),
    )
    audit("حذف متطلب", "requirement", requirement_id, (row["RequirementText"] or "")[:120])
    if is_ajax:
        return _requirements_fragment_response("تم حذف المتطلب.", "success")
    flash("تم حذف المتطلب.", "success")
    return redirect(url_for("requirements", system=_normalize_requirement_system(request.values.get("system_name") or request.values.get("system"))))


# ===========================================================================
# مرفقات الصور للمتطلبات (صور فقط: JPG / PNG) — تظهر في ملحق تقرير المتطلبات
# ===========================================================================
REQ_ATTACH_MAX_BYTES = 5 * 1024 * 1024


REQ_ATTACH_LAYOUTS = {"single": 1, "double": 2, "triple": 3}


REQ_ATTACH_LAYOUT_LABELS = {"single": "صورة واحدة بالصفحة", "double": "صورتان بالصفحة", "triple": "ثلاث صور بالصفحة"}


def _requirement_or_404(requirement_id):
    row = fetchone("SELECT Id AS id, RequirementText AS requirement_text FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0", (requirement_id,))
    if not row:
        abort(404)
    return row


def _detect_image_type(data):
    """يتحقق من محتوى الملف الفعلي (وليس اسمه فقط) — يرجّع (ext, content_type) أو None."""
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg", "image/jpeg"
    return None


@app.get("/requirements/<int:requirement_id>/attachments")
@login_required
@require_permission("requirements.manage")
def requirement_attachments(requirement_id):
    req = _requirement_or_404(requirement_id)
    rows = fetchall(
        "SELECT Id AS id, FileName AS file_name, SizeBytes AS size_bytes, Layout AS layout, CreatedAt AS created_at "
        "FROM dbo.RequirementAttachments WHERE RequirementId=? AND IsDeleted=0 ORDER BY Id",
        (requirement_id,),
    )
    return render_template("requirement_attachments.html", requirement=req, attachments=rows,
                           layouts=REQ_ATTACH_LAYOUT_LABELS, max_mb=REQ_ATTACH_MAX_BYTES // (1024 * 1024))


@app.post("/requirements/<int:requirement_id>/attachments/upload")
@login_required
@require_permission("requirements.manage")
def requirement_attachment_upload(requirement_id):
    _requirement_or_404(requirement_id)
    f = request.files.get("file")
    layout = (request.form.get("layout") or "single").strip()
    if layout not in REQ_ATTACH_LAYOUTS:
        layout = "single"
    if not f or not f.filename:
        flash("اختر ملف صورة أولاً.", "error")
        return redirect(url_for("requirement_attachments", requirement_id=requirement_id))
    data = f.read(REQ_ATTACH_MAX_BYTES + 1)
    if len(data) > REQ_ATTACH_MAX_BYTES:
        flash(f"حجم الصورة أكبر من الحد المسموح ({REQ_ATTACH_MAX_BYTES // (1024 * 1024)} ميجا).", "error")
        return redirect(url_for("requirement_attachments", requirement_id=requirement_id))
    detected = _detect_image_type(data)
    if not detected:
        flash("الملف ليس صورة صالحة. المسموح: JPG أو PNG فقط.", "error")
        return redirect(url_for("requirement_attachments", requirement_id=requirement_id))
    _ext, ctype = detected
    safe_name = os.path.basename(f.filename)[:255]
    me = current_user()
    execute(
        "INSERT INTO dbo.RequirementAttachments(RequirementId, FileName, ContentType, SizeBytes, Layout, Data, CreatedBy) "
        "VALUES(?,?,?,?,?,?,?)",
        (requirement_id, safe_name, ctype, len(data), layout, data, me["id"] if me else None),
    )
    audit("إضافة مرفق متطلب", "requirement", requirement_id, safe_name)
    flash("تم رفع الصورة.", "success")
    return redirect(url_for("requirement_attachments", requirement_id=requirement_id))


@app.post("/requirements/attachments/<int:attachment_id>/layout")
@login_required
@require_permission("requirements.manage")
def requirement_attachment_layout(attachment_id):
    row = fetchone("SELECT RequirementId AS rid FROM dbo.RequirementAttachments WHERE Id=? AND IsDeleted=0", (attachment_id,))
    if not row:
        abort(404)
    layout = (request.form.get("layout") or "single").strip()
    if layout not in REQ_ATTACH_LAYOUTS:
        layout = "single"
    execute("UPDATE dbo.RequirementAttachments SET Layout=? WHERE Id=?", (layout, attachment_id))
    flash("تم تحديث طريقة العرض.", "success")
    return redirect(url_for("requirement_attachments", requirement_id=row["rid"]))


@app.post("/requirements/attachments/<int:attachment_id>/delete")
@login_required
@require_permission("requirements.manage")
def requirement_attachment_delete(attachment_id):
    row = fetchone("SELECT RequirementId AS rid, FileName AS file_name FROM dbo.RequirementAttachments WHERE Id=? AND IsDeleted=0", (attachment_id,))
    if not row:
        abort(404)
    execute("UPDATE dbo.RequirementAttachments SET IsDeleted=1 WHERE Id=?", (attachment_id,))
    audit("حذف مرفق متطلب", "requirement", row["rid"], row["file_name"])
    flash("تم حذف المرفق.", "success")
    return redirect(url_for("requirement_attachments", requirement_id=row["rid"]))


@app.get("/requirements/attachments/<int:attachment_id>/file")
@login_required
@require_permission("requirements.view")
def requirement_attachment_file(attachment_id):
    row = fetchone("SELECT ContentType AS ctype, Data AS data FROM dbo.RequirementAttachments WHERE Id=? AND IsDeleted=0", (attachment_id,))
    if not row:
        abort(404)
    resp = Response(bytes(row["data"]), mimetype=row["ctype"])
    resp.headers["Cache-Control"] = "private, max-age=3600"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


def _report_appendix_html(items_by_section):
    """يبني ملحق المرفقات: يجمع صور المتطلبات المختارة بنفس ترتيب التقرير، ويعرضها
    بالطريقة التي اختارها المستخدم لكل صورة (صورة / صورتان / ثلاث صور بالصفحة)."""
    import base64 as _b64
    esc = lambda v: html_lib.escape(str(v)) if v is not None else ""
    ordered = []
    for key, _label in REQUIREMENT_REPORT_SECTIONS:
        ordered.extend(items_by_section.get(key) or [])
    if not ordered:
        return ""
    ids = [int(it["id"]) for it in ordered]
    placeholders = ",".join("?" for _ in ids)
    rows = fetchall(
        f"SELECT Id AS id, RequirementId AS rid, FileName AS file_name, ContentType AS ctype, Layout AS layout, Data AS data "
        f"FROM dbo.RequirementAttachments WHERE IsDeleted=0 AND RequirementId IN ({placeholders}) ORDER BY Id",
        tuple(ids),
    )
    by_req = {}
    for r in rows:
        by_req.setdefault(r["rid"], []).append(r)
    if not by_req:
        return ""

    parts = ["<div class='appendix-title'><h2>ملحق: مرفقات المتطلبات</h2><p>صور داعمة للمتطلبات الواردة في التقرير</p></div>"]
    number = 0
    for item in ordered:
        number += 1
        atts = by_req.get(int(item["id"]))
        if not atts:
            continue
        head = (
            f"<div class='att-head'><span class='att-num'>#{number}</span>"
            f"<span class='att-text'>{esc((item.get('requirement_text') or '')[:220])}</span></div>"
        )
        # تقسيم المرفقات إلى صفحات حسب طريقة العرض لكل صورة (نفس المتطلب يتبع أول صورة)
        parts.append("<div class='att-group'>")
        i = 0
        while i < len(atts):
            layout = atts[i]["layout"] if atts[i]["layout"] in REQ_ATTACH_LAYOUTS else "single"
            per_page = REQ_ATTACH_LAYOUTS[layout]
            chunk = atts[i:i + per_page]
            imgs = []
            for a in chunk:
                b64 = _b64.b64encode(bytes(a["data"])).decode("ascii")
                imgs.append(f"<figure class='att-fig'><img src='data:{a['ctype']};base64,{b64}' alt='{esc(a['file_name'])}'></figure>")
            parts.append(f"<section class='att-page att-{layout}'>{head}<div class='att-grid'>{''.join(imgs)}</div></section>")
            i += per_page
        parts.append("</div>")
    return "".join(parts)


@app.get("/requirements/report/build")
@login_required
@require_permission("requirements.export")
def requirements_report_build():
    # التقرير يُبنى لنظام واحد فقط في كل مرة (نفس فكرة التابات في صفحة السجل)،
    # حتى لا تختلط متطلبات أنظمة مختلفة في تقرير واحد يُرسل للعميل.
    system = _normalize_requirement_system(request.values.get("system"))
    system_where, system_params = _requirement_system_where(system)
    rows = _requirement_row_query(system_where, tuple(system_params))
    default_title = f"التقرير الدوري للمتطلبات والتحسينات — {system}"
    return render_template(
        "requirements_report_build.html",
        requirements=rows,
        systems=REQUIREMENT_SYSTEMS,
        current_system=system,
        system_counts=_requirement_system_counts(),
        sections=REQUIREMENT_REPORT_SECTIONS,
        suggest_section=_requirement_suggest_section,
        default_title=default_title,
        today_ar=f"{date.today().isoformat()}",
        priority_options=REQUIREMENT_PRIORITY_OPTIONS,
        type_options=REQUIREMENT_TYPE_OPTIONS,
    )


def _collect_report_selection():
    """يقرأ العناصر المختارة وقسم كل عنصر من نموذج بناء التقرير، ويحدّث
    LastReportSection كتذكير مبدئي فقط (لا يفرض شيئًا على التقرير القادم)."""
    selected_ids = request.form.getlist("include")
    items_by_section = {key: [] for key, _label in REQUIREMENT_REPORT_SECTIONS}
    updates = []
    for raw_id in selected_ids:
        try:
            rid = int(raw_id)
        except ValueError:
            continue
        section = (request.form.get(f"section__{rid}") or "").strip()
        if section not in REQUIREMENT_REPORT_SECTION_LABELS:
            continue
        row = fetchone(
            "SELECT * FROM (SELECT Id AS id, ClientOrTeam AS client_or_team, RequirementText AS requirement_text, "
            "Status AS status, Priority AS priority, RequirementType AS requirement_type, Goal AS goal, "
            "ProposedSolution AS proposed_solution, RequirementDate AS requirement_date, ExecutionStatus AS execution_status "
            "FROM dbo.RequirementLog WHERE Id=? AND IsDeleted=0) x", (rid,),
        )
        if not row:
            continue
        items_by_section[section].append(row)
        updates.append(("UPDATE dbo.RequirementLog SET LastReportSection=? WHERE Id=?", (section, rid)))
    if updates:
        execute_many(updates)
    title = (request.form.get("report_title") or "").strip() or "التقرير الدوري للمتطلبات والتحسينات"
    subtitle = (request.form.get("report_subtitle") or "").strip()
    # إظهار/إخفاء رقم تسلسلي لكل متطلب في التقرير المطبوع/PDF — يتحكم به المستخدم
    # عبر صندوق اختيار في صفحة بناء التقرير (requirements_report_build.html).
    show_numbers = (request.form.get("show_req_numbers") or "").strip() == "1"
    return items_by_section, title, subtitle, show_numbers


_PRIORITY_COLORS = {
    "حرجة": ("#fde7e7", "#b94549"),
    "عالية": ("#fdeee0", "#c1631a"),
    "متوسطة": ("#fff2d2", "#9a7110"),
    "منخفضة": ("#eef1ef", "#5c6b62"),
}


_SECTION_COLORS = {
    "urgent": ("linear-gradient(90deg,#0B2A6B,#1E63D6)", "#0B2A6B"),
    "features": ("linear-gradient(90deg,#1E63D6,#3F86E8)", "#1E63D6"),
    "upgrade": ("linear-gradient(90deg,#2B4C8C,#5B7FB8)", "#2B4C8C"),
}


def _report_font_css():
    """يضمّن خط IBM Plex Sans Arabic (الموجود في static/quote) داخل HTML التقرير
    كـ data URI، لأن المتصفح الذي يطبع PDF يفتح ملف HTML مؤقت من القرص ولا يستطيع
    الوصول لروابط /static."""
    import base64 as _b64
    base = BASE_DIR / "static" / "quote"
    files = [
        ("400", "ibm-plex-sans-arabic-arabic-400-normal.woff2", "U+0600-06FF,U+0750-077F,U+FB50-FDFF,U+FE70-FEFF"),
        ("700", "ibm-plex-sans-arabic-arabic-700-normal.woff2", "U+0600-06FF,U+0750-077F,U+FB50-FDFF,U+FE70-FEFF"),
        ("400", "ibm-plex-sans-arabic-latin-400-normal.woff2", "U+0000-00FF,U+2000-206F"),
        ("700", "ibm-plex-sans-arabic-latin-700-normal.woff2", "U+0000-00FF,U+2000-206F"),
    ]
    rules = []
    for weight, name, unicode_range in files:
        path = base / name
        if not path.exists():
            continue
        data = _b64.b64encode(path.read_bytes()).decode("ascii")
        rules.append(
            "@font-face{font-family:'RPT';font-weight:%s;font-style:normal;"
            "src:url(data:font/woff2;base64,%s) format('woff2');unicode-range:%s}" % (weight, data, unicode_range)
        )
    return "\n".join(rules)


_REPORT_CSS = """
  :root{--brand:#0B5A59;--brand-dark:#063B4A;--accent:#20C07A;--ink:#1c2530;--muted:#66727c;--line:#e2e6ea;--soft:#f5f8f8}
  @page{size:A4;margin:12mm 11mm}
  *{box-sizing:border-box}
  html,body{margin:0;padding:0}
  body{font-family:'RPT','Segoe UI',Tahoma,Arial,sans-serif;color:var(--ink);background:#fff;font-size:11.5px;line-height:1.7;
    -webkit-print-color-adjust:exact;print-color-adjust:exact}

  /* ---------- الغلاف ---------- */
  .cover{display:flex;direction:ltr;height:262mm;overflow:hidden;page-break-after:always;break-after:page}
  .cover-left{width:36%;background:linear-gradient(165deg,var(--brand-dark),var(--brand));display:flex;align-items:center;justify-content:center;
    -webkit-print-color-adjust:exact;print-color-adjust:exact}
  .logo-mark{background:rgba(255,255,255,.12);border:1px solid rgba(255,255,255,.22);border-radius:22px;padding:24px 34px;text-align:center}
  .logo-text{color:#fff;font-size:40px;font-weight:700;letter-spacing:.5px;display:block}
  .logo-rule{width:44px;height:3px;background:var(--accent);border-radius:3px;margin:10px auto 12px}
  .logo-caption{color:rgba(255,255,255,.88);font-size:13px;font-weight:700}
  .cover-right{flex:1;direction:rtl;padding:58px 58px 48px;display:flex;flex-direction:column}
  .cover-badge{align-self:flex-end;background:#e7f4f1;color:var(--brand-dark);border-radius:999px;padding:7px 16px;font-size:12px;font-weight:700}
  .cover-spacer{flex:1}
  .cover-title{margin:0;font-size:34px;line-height:1.5;font-weight:700;color:var(--brand-dark)}
  .cover-subtitle{margin:14px 0 0;font-size:14px;color:var(--muted);line-height:1.9}
  .cover-rule{width:110px;height:4px;background:var(--accent);border-radius:4px;margin-top:22px}

  /* ---------- رأس التقرير وملخصه ---------- */
  .rhead{background:var(--brand-dark);color:#fff;border-radius:14px;padding:20px 24px;display:flex;justify-content:space-between;align-items:center;gap:16px;
    margin-bottom:16px;break-after:avoid}
  .rhead h1{margin:0;font-size:20px;font-weight:700}
  .rhead p{margin:4px 0 0;font-size:11.5px;opacity:.85}
  .rhead-tag{background:var(--accent);color:var(--brand-dark);border-radius:999px;padding:5px 12px;font-size:11px;font-weight:700;white-space:nowrap}
  .kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin-bottom:18px;break-inside:avoid}
  .kpi{border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:var(--soft);border-top:3px solid var(--brand)}
  .kpi b{display:block;font-size:20px;color:var(--brand-dark)}
  .kpi span{font-size:11px;color:var(--muted)}

  /* ---------- الأقسام والجداول ---------- */
  .sec{margin-bottom:18px}
  .sec-head{color:#fff;border-radius:10px 10px 0 0;padding:10px 16px;font-size:13.5px;font-weight:700;display:flex;justify-content:space-between;align-items:center;
    break-after:avoid;break-inside:avoid;-webkit-print-color-adjust:exact;print-color-adjust:exact}
  .sec-count{background:rgba(255,255,255,.22);border-radius:999px;padding:1px 10px;font-size:11px}
  table{width:100%;border-collapse:collapse;table-layout:fixed;border:1px solid var(--line);border-top:0;border-radius:0 0 10px 10px}
  thead{display:table-header-group}
  th{background:#f0f4f5;color:var(--brand-dark);font-size:11px;font-weight:700;padding:8px 8px;border-bottom:1px solid var(--line);text-align:right}
  td{padding:9px 8px;border-bottom:1px solid var(--line);vertical-align:top;font-size:11px;word-break:break-word}
  tr{break-inside:avoid;page-break-inside:avoid}
  tbody tr:nth-child(even) td{background:#fbfcfc}
  .c-num{text-align:center;width:34px;color:var(--muted);font-weight:700}
  .c-date{width:84px;color:var(--muted);white-space:nowrap}
  .c-pri{width:74px}
  .c-type{width:66px}
  .c-client{width:112px;color:var(--muted);font-weight:700}
  .req-text{white-space:pre-wrap;font-size:11.5px;line-height:1.75;color:var(--ink)}
  .req-meta{margin-top:6px;font-size:10.5px;color:#3d4a55;line-height:1.7}
  .req-meta b{color:var(--brand-dark)}
  .req-goal{margin-top:5px;background:#eef6f5;border-radius:6px;padding:5px 8px;color:#1f4f4e}
  .pri-badge{display:inline-block;font-size:10px;font-weight:700;border-radius:999px;padding:2px 9px}
  .empty{text-align:center;color:var(--muted);padding:44px 0}

  .appendix-title{break-before:page;page-break-before:always;background:var(--brand-dark);color:#fff;border-radius:14px;padding:18px 24px;margin-bottom:16px}
  .appendix-title h2{margin:0;font-size:18px}
  .appendix-title p{margin:4px 0 0;font-size:11px;opacity:.85}
  .att-group + .att-group{break-before:page;page-break-before:always}
  .att-page + .att-page{break-before:page;page-break-before:always}
  .att-page{margin-bottom:10px}
  .att-head{display:flex;gap:10px;align-items:flex-start;border-right:4px solid var(--accent);background:var(--soft);border-radius:8px;padding:8px 12px;margin-bottom:10px;font-size:11px;line-height:1.7}
  .att-num{font-weight:700;color:var(--brand-dark);white-space:nowrap}
  .att-text{color:var(--ink)}
  .att-grid{display:flex;flex-direction:column;gap:10px}
  .att-fig{margin:0;text-align:center;border:1px solid var(--line);border-radius:10px;padding:8px;background:#fff;break-inside:avoid}
  .att-fig img{display:block;margin:0 auto;max-width:100%;object-fit:contain}
  .att-single .att-fig img{max-height:205mm}
  .att-double .att-fig img{max-height:112mm}
  .att-triple .att-fig img{max-height:70mm}
  @media print{
    .rhead,.kpis{margin-left:0;margin-right:0}
  }
"""


# ===================== تصميم غلاف تقرير المتطلبات =====================
_REPORT_LOGO_FILE = BASE_DIR / "static" / "img" / "worldofss_logo_horizontal.png"


_REPORT_CSS_COVER = """
:root{--brand:#1E63D6;--brand-dark:#0B2A6B;--accent:#F5B52E;--ink:#0F2552;--muted:#5B6B8C;--line:#E3E9F4;--soft:#F4F7FC}
.rpt-cover,.rpt-intro{position:relative;z-index:2;width:210mm;height:296mm;max-height:296mm;overflow:hidden;background:#fff;
  page:full;page-break-after:always;break-after:page;direction:rtl;color:var(--ink);-webkit-print-color-adjust:exact;print-color-adjust:exact}
.rpt-hero{position:absolute;top:0;left:0;right:0;height:188mm;overflow:hidden;background:linear-gradient(160deg,#0B2A6B 0%,#1E63D6 100%)}
.rpt-stripes{position:absolute;inset:0;background:repeating-linear-gradient(-60deg,rgba(255,255,255,.08) 0 18mm,transparent 18mm 36mm)}
.rpt-logo-card{position:absolute;top:12mm;right:16mm;background:#fff;border-radius:5mm;padding:4mm 7mm;box-shadow:0 4mm 10mm rgba(0,0,0,.15)}
.rpt-logo{height:14mm;width:auto;display:block}
.rpt-logo-fallback{color:var(--brand-dark);font-weight:800;font-size:14pt}
.rpt-hero-text{position:absolute;top:84mm;right:16mm;left:16mm;color:#fff}
.rpt-cover-title{margin:0 0 6mm;font-size:40pt;font-weight:800;line-height:1.25;color:#fff}
.rpt-cover-title span{color:var(--accent)}
.rpt-cover-platform{font-size:19pt;font-weight:600;margin-bottom:7mm}
.rpt-cover-systems{display:inline-block;font-size:13pt;font-weight:700;padding-top:4mm;border-top:.7mm solid var(--accent)}
.rpt-cover-card{position:absolute;top:172mm;right:16mm;left:16mm;background:#fff;border:1px solid var(--line);border-radius:8mm;
  box-shadow:0 4mm 12mm rgba(11,42,107,.12);padding:8mm 10mm;display:flex;justify-content:space-between;gap:8mm}
.rpt-cover-card .lbl{font-size:9.5pt;color:var(--muted)}
.rpt-cover-card .val{font-size:14pt;font-weight:800;color:var(--brand-dark);margin-top:2mm}

.rpt-hdr{position:absolute;top:10mm;right:14mm;left:14mm;display:flex;justify-content:space-between;align-items:center;
  border-bottom:.3mm solid var(--line);padding-bottom:3mm;font-size:8.5pt;color:var(--muted)}
.rpt-hdr .rpt-logo{height:9mm}
.rpt-sys-logo{height:16mm;width:auto;display:block}
.rpt-sys-badge{background:var(--brand-dark);color:#fff;border-radius:999px;padding:2mm 7mm;font-weight:700;font-size:11pt}
.rpt-hdr-reg{text-align:left;line-height:1.7}
.rpt-hdr-reg b{color:var(--brand-dark)}
.rpt-ftr{position:absolute;bottom:9mm;right:14mm;left:14mm;display:flex;justify-content:space-between;align-items:center;
  font-size:8pt;color:var(--muted);border-top:.3mm solid var(--line);padding-top:2.5mm}
.rpt-ftr-web{color:var(--brand);font-weight:700}
.rpt-ftr-ct{direction:ltr}
.rpt-bar{position:absolute;bottom:0;left:0;right:0;height:4mm;display:flex}
.rpt-bar span{flex:1;display:block}
.rpt-bar span:nth-child(1){background:#8BC34A}
.rpt-bar span:nth-child(2){background:#F5B52E}
.rpt-bar span:nth-child(3){background:#8FB4E3}
.rpt-bar span:nth-child(4){background:#1E63D6}

.rpt-intro{color:var(--ink)}
.rpt-section-label{position:absolute;top:42mm;right:16mm;font-size:11pt;font-weight:700;color:var(--accent)}
.rpt-section-label::before{content:"";display:inline-block;width:8mm;height:.8mm;background:var(--accent);vertical-align:middle;margin-left:2mm}
.rpt-intro-title{position:absolute;top:50mm;right:16mm;left:16mm;margin:0;font-size:26pt;font-weight:800;color:var(--brand-dark)}
.rpt-intro-text{position:absolute;top:80mm;right:16mm;left:16mm;margin:0;font-size:14pt;line-height:2.1;text-align:justify}
.rpt-system-card{position:absolute;top:135mm;right:16mm;left:16mm;padding:10mm 12mm;border-radius:6mm;
  background:linear-gradient(135deg,#0B2A6B 0%,#1E63D6 100%);color:#fff;box-shadow:0 4mm 10mm rgba(11,42,107,.2)}
.rpt-system-label{font-size:11pt;font-weight:700;color:var(--accent);margin-bottom:3mm}
.rpt-system-name{font-size:26pt;font-weight:800;color:#fff}

"""


_REPORT_CSS_LAYOUT = """
@page{size:A4;margin:0}
@page full{size:A4;margin:0}
.rpt-main{display:block;padding:0;box-sizing:border-box;page:body}
.rpt-main .sec-head{break-after:avoid;page-break-after:avoid}
.rpt-main tr,.rpt-main td,.rpt-main th{break-inside:avoid;page-break-inside:avoid}
.rpt-main thead{display:table-header-group}
"""


def _report_logo_src():
    """يُرجع الشعار الأفقي كـ data URI ليظهر داخل ملف PDF، لأن Chrome لا يحمّل روابط static أثناء التحويل."""
    import base64
    try:
        data = _REPORT_LOGO_FILE.read_bytes()
    except OSError:
        return ""
    return "data:image/png;base64," + base64.b64encode(data).decode("ascii")


def _build_requirements_report_html(items_by_section, title, subtitle, show_numbers=False,
                                    report_system=None, appendix_html=""):
    esc = lambda v: html_lib.escape(str(v)) if v is not None else ""
    report_system = _normalize_requirement_system(report_system)
    today_s = date.today().isoformat()
    dash = "—"

    def fmt_date(value):
        return value.isoformat() if hasattr(value, "isoformat") else (value or dash)

    def priority_badge(pr):
        bg, fg = _PRIORITY_COLORS.get(pr, ("#eef1ef", "#5c6b62"))
        return f"<span class='pri-badge' style='background:{bg};color:{fg}'>{esc(pr)}</span>"

    def row_html(item, number):
        meta = []
        if item.get("proposed_solution"):
            meta.append(f"<div class='req-meta'><b>الحل المقترح:</b> {esc(item.get('proposed_solution'))}</div>")
        if item.get("goal"):
            meta.append(f"<div class='req-goal'><b>الهدف / المشكلة / التحسين:</b> {esc(item.get('goal'))}</div>")
        num_cell = f"<td class='c-num'>{number}</td>" if show_numbers else ""
        return f"""
          <tr>
            {num_cell}
            <td><div class='req-text'>{esc(item.get('requirement_text'))}</div>{''.join(meta)}</td>
            <td class='c-client'>{esc(item.get('client_or_team') or dash)}</td>
            <td class='c-pri'>{priority_badge(item.get('priority') or dash)}</td>
            <td class='c-type'>{esc(item.get('requirement_type') or dash)}</td>
            <td class='c-date'>{esc(fmt_date(item.get('requirement_date')))}</td>
          </tr>"""

    total = sum(len(items_by_section.get(key) or []) for key, _ in REQUIREMENT_REPORT_SECTIONS)
    urgent_count = len(items_by_section.get("urgent") or [])
    features_count = len(items_by_section.get("features") or [])
    critical_count = sum(
        1 for key, _ in REQUIREMENT_REPORT_SECTIONS
        for it in (items_by_section.get(key) or [])
        if it.get("priority") in ("حرجة", "عالية")
    )

    sections_html = []
    running = 0
    for key, label in REQUIREMENT_REPORT_SECTIONS:
        items = items_by_section.get(key) or []
        if not items:
            continue
        _grad, solid = _SECTION_COLORS.get(key, ("#666", "#666"))
        rows = []
        for it in items:
            running += 1
            rows.append(row_html(it, running))
        num_th = "<th class='c-num'>#</th>" if show_numbers else ""
        sections_html.append(f"""
        <section class="sec">
          <div class="sec-head" style="background:{solid}">
            <span>{esc(label)}</span><span class="sec-count">{len(items)} متطلب</span>
          </div>
          <table>
            <thead><tr>{num_th}<th>المتطلب</th><th class='c-client'>العميل / الفريق</th><th class='c-pri'>الأولوية</th><th class='c-type'>النوع</th><th class='c-date'>التاريخ</th></tr></thead>
            <tbody>{''.join(rows)}</tbody>
          </table>
        </section>""")

    body = "".join(sections_html) or "<div class='empty'>لا توجد عناصر مختارة لهذا التقرير.</div>"

    logo_src = _report_logo_src()
    logo_html = (f"<img class='rpt-logo' src='{logo_src}' alt='عالم النظم والبرامج'>"
                 if logo_src else "<span class='rpt-logo-fallback'>عالم النظم والبرامج</span>")
    bar_html = "<div class='rpt-bar'><span></span><span></span><span></span><span></span></div>"
    ftr_html = ("<div class='rpt-ftr'><span class='rpt-ftr-web'>www.worldofss.com</span>"
                "<span class='rpt-ftr-ct'>Riyadh - Al Qasim &nbsp;•&nbsp; Tel: +966 92 000 8656"
                " &nbsp;•&nbsp; info@worldofss.com</span></div>")

    cover_html = f"""
    <section class="rpt-cover">
      <div class="rpt-hero">
        <div class="rpt-stripes"></div>
        <div class="rpt-logo-card">{logo_html}</div>
        <div class="rpt-hero-text">
          <h1 class="rpt-cover-title">تقرير <span>المتطلبات</span></h1>
          <div class="rpt-cover-platform">منظومة رصد السحابية</div>
          <div class="rpt-cover-systems">رصد التواجد - رصد الفوترة - رصد اللجان</div>
        </div>
      </div>
      <div class="rpt-cover-card">
        <div><div class="lbl">تاريخ التقرير</div><div class="val">{today_s}</div></div>
        <div><div class="val">إدارة الحلول الرقمية وخدمة العملاء</div></div>
      </div>
      {ftr_html}
      {bar_html}
    </section>"""

    sys_file = {"رصد التواجد": "rasd-tawajud.png", "رصد الفوترة": "rasd-fawtara.png",
                "رصد اللجان": "rasd-lijan.png"}.get(report_system)
    sys_logo_path = (BASE_DIR / "static" / "img" / "systems" / sys_file) if sys_file else None
    if sys_logo_path and sys_logo_path.exists():
        import base64 as _b64
        sys_logo_html = ("<img class='rpt-sys-logo' alt='' src='data:image/png;base64,"
                         + _b64.b64encode(sys_logo_path.read_bytes()).decode("ascii") + "'>")
    else:
        sys_logo_html = f"<span class='rpt-sys-badge'>{esc(report_system)}</span>"
    sys_hdr_html = f"<div class='rpt-hdr'>{sys_logo_html}</div>"

    intro_html = f"""
    <section class="rpt-intro">
      {sys_hdr_html}
      <div class="rpt-section-label">مقدمة</div>
      <h2 class="rpt-intro-title">نبذة عن التقرير</h2>
      <p class="rpt-intro-text">يهدف هذا التقرير إلى حصر وتوثيق متطلبات منظومة رصد وتحديد الاحتياجات والتطويرات اللازمة لتحسين كفاءة الأنظمة والخدمات، بما يسهم في رفع جودة الأداء وتلبية احتياجات العملاء.</p>
      <div class="rpt-system-card">
        <div class="rpt-system-label">النظام</div>
        <div class="rpt-system-name">{esc(report_system)}</div>
      </div>
      {ftr_html}
      {bar_html}
    </section>"""

    header_sub = esc(subtitle) if subtitle else esc(today_s)
    summary_html = f"""
    <header class="rhead">
      <div><h1>{esc(title)}</h1><p>{header_sub}</p></div>
      <span class="rhead-tag">{esc(report_system)}</span>
    </header>
    <div class="kpis">
      <div class="kpi"><b>{total}</b><span>إجمالي المتطلبات المختارة</span></div>
      <div class="kpi"><b>{urgent_count}</b><span>مشكلات تحتاج معالجة</span></div>
      <div class="kpi"><b>{features_count}</b><span>ميزات وتحسينات</span></div>
      <div class="kpi"><b>{critical_count}</b><span>أولوية عالية أو حرجة</span></div>
    </div>"""

    _mb_font = "font-family:'RPT','Segoe UI',Tahoma,Arial,sans-serif;"
    layout_css = _REPORT_CSS_LAYOUT + (
        "@page body{size:A4;margin:22mm 14mm 20mm;"
        "@top-right{content:\"" + report_system.replace('"', "") + "\";" + _mb_font
        + "font-size:9pt;font-weight:700;color:#1E63D6;}"
        "@top-left{content:\"عالم النظم والبرامج\";" + _mb_font
        + "font-size:8pt;color:#5B6B8C;}"
        "@bottom-left{content:\"Riyadh - Al Qasim  •  Tel: +966 92 000 8656  •  info@worldofss.com\";"
        + _mb_font + "font-size:8pt;color:#5B6B8C;direction:ltr;}"
        "@bottom-right{content:\"صفحة \" counter(page) \" من \" counter(pages);" + _mb_font
        + "font-size:8pt;color:#5B6B8C;}"
        "}"
    )

    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>{esc(title)}</title>
<style>
{_report_font_css()}
{_REPORT_CSS}
{_REPORT_CSS_COVER}
{layout_css}
</style></head><body>
{cover_html}
{intro_html}
<main class="rpt-main">
{summary_html}
{body}
{appendix_html}
</main>
</body></html>"""


@app.post("/requirements/report/preview")
@login_required
@require_permission("requirements.export")
def requirements_report_preview():
    items_by_section, title, subtitle, show_numbers = _collect_report_selection()
    report_system = _normalize_requirement_system(request.values.get("system"))
    appendix = _report_appendix_html(items_by_section) if request.values.get("include_appendix") == "1" else ""
    html_doc = _build_requirements_report_html(items_by_section, title, subtitle, show_numbers,
                                               report_system=report_system, appendix_html=appendix)
    audit("معاينة تقرير المتطلبات", "requirement_report", None, title)
    return Response(html_doc, mimetype="text/html")


@app.post("/requirements/report/pdf")
@login_required
@require_permission("requirements.export")
def requirements_report_pdf():
    items_by_section, title, subtitle, show_numbers = _collect_report_selection()
    report_system = _normalize_requirement_system(request.values.get("system"))
    appendix = _report_appendix_html(items_by_section) if request.values.get("include_appendix") == "1" else ""
    html_doc = _build_requirements_report_html(items_by_section, title, subtitle, show_numbers,
                                               report_system=report_system, appendix_html=appendix)
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    browser = _report_browser_executable()
    if not browser:
        msg = "تعذر العثور على Chrome أو Edge لإنشاء PDF."
        if is_ajax:
            return jsonify({"message": msg, "category": "error"}), 500
        flash(msg, "error")
        return redirect(url_for("requirements_report_build", system=_normalize_requirement_system(request.values.get("system"))))
    def _fail(msg):
        if is_ajax:
            return jsonify({"message": msg, "category": "error"}), 500
        flash(msg, "error")
        return redirect(url_for("requirements_report_build", system=report_system))

    try:
        pdf_bytes = qsvc.html_to_pdf(html_doc, browser, timeout=180)
    except subprocess.TimeoutExpired:
        return _fail("استغرق إنشاء PDF وقتًا طويلًا. جرّب تقليل عدد العناصر أو استخدم المعاينة.")
    except qsvc.PdfBusyError as exc:
        return _fail(str(exc))
    except Exception as exc:
        print("Requirements PDF error:", exc)
        return _fail("تعذر إنشاء PDF. جرّب المعاينة على الشاشة بدلاً من ذلك.")
    audit("تنزيل تقرير المتطلبات PDF", "requirement_report", None, title)
    return send_file(
        io.BytesIO(pdf_bytes), as_attachment=True,
        download_name=f"requirements_report_{date.today().isoformat()}.pdf",
        mimetype="application/pdf",
    )
