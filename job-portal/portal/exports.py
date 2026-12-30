"""تصدير Excel/PDF واستيراد سجل التقديمات السابق."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

from flask import render_template
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import config, db, pdf
from .text import norm

STATUS = {"applied": "تم التقديم", "replied": "وصل رد", "interview": "مقابلة", "offer": "عرض وظيفي", "rejected": "اعتذار", "withdrawn": "انسحبت",
          "sending": "قيد الإرسال", "send_failed": "لم يتأكد الإرسال"}
APP_COLUMNS = [("company", "الشركة"), ("title", "الوظيفة"), ("applied_at", "تاريخ التقديم"), ("channel", "القناة"), ("cv", "السيرة المستخدمة"),
               ("status", "الحالة"), ("reply", "الرد"), ("interview", "المقابلة"), ("next_step", "الخطوة التالية"), ("next_at", "موعد الخطوة"),
               ("url", "الرابط"), ("emails", "البريد"), ("phones", "الهاتف"), ("links", "روابط أخرى"), ("notes", "ملاحظات")]
JOB_COLUMNS = [("company", "الشركة"), ("title", "المسمى"), ("city", "المدينة"), ("posted_at", "تاريخ النشر"), ("score", "الملاءمة %"), ("verdict", "التوصية"),
               ("reason", "السبب"), ("source", "المصدر"), ("url", "الرابط")]


def day(value: str | None) -> str:
    when = db.parse_iso(value)
    return when.astimezone(config.RIYADH).strftime("%Y-%m-%d") if when else ""


def application_rows(con, where: str = "1=1", args=()) -> list[dict]:
    out = []
    for a in con.execute(f"SELECT a.*, c.filename AS cv_file, (SELECT MAX(at) FROM interviews i WHERE i.application_id = a.id) AS meet"
                         f" FROM applications a LEFT JOIN cvs c ON c.id = a.cv_id WHERE {where} ORDER BY a.applied_at DESC", args):
        meet = db.parse_iso(a["meet"])
        out.append({**dict(a), "applied_at": day(a["applied_at"]), "next_at": day(a["next_at"]), "status": STATUS.get(a["status"], a["status"]),
                    "cv": a["cv_file"] or a["cv_note"], "interview": meet.astimezone(config.RIYADH).strftime("%Y-%m-%d %H:%M") if meet else "",
                    "emails": "، ".join(json.loads(a["emails"])), "phones": "، ".join("+" + x if x.startswith("966") else x for x in json.loads(a["phones"]))})
    return out


def job_rows(rows) -> list[dict]:
    return [{**dict(j), "posted_at": day(j["posted_at"]), "verdict": "قدم" if j["verdict"] == "apply" else "لا تقدم",
             "reason": json.loads(j["analysis"]).get("reason", "")} for j in rows]


def _safe(value):
    """يمنع تنفيذ نص خارجي كمعادلة عند فتح الملف في Excel."""
    if isinstance(value, str):
        value = "".join(ch for ch in value if ch in "\n\t" or ord(ch) >= 32)[:32000]
        if value[:1] in ("=", "+", "-", "@"):
            return "'" + value
    return value


def xlsx(title: str, columns, rows) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.title = title[:31]
    sheet.sheet_view.rightToLeft = True
    sheet.append([label for _k, label in columns])
    for row in rows:
        sheet.append([_safe(row.get(k)) for k, _label in columns])
    for cell in sheet[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0E4D3A")
    for i, (key, _label) in enumerate(columns, 1):
        sheet.column_dimensions[get_column_letter(i)].width = 45 if key in ("reason", "reply", "notes", "url", "links") else 22
    for line in sheet.iter_rows(min_row=2):
        for cell in line:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()


def table_pdf(title: str, columns, rows) -> bytes:
    keep = [c for c in columns if c[0] not in ("url", "links", "emails", "phones", "cv")]
    return pdf.render(render_template("table_pdf.html", title=title, columns=keep, rows=rows, fonts=pdf.font_css(),
                                      stamp=db.now().astimezone(config.RIYADH).strftime("%Y-%m-%d %H:%M")))


_ALIASES = {"company": "الشركه|اسم الشركه|company|employer", "title": "الوظيفه|المسمي|المسمي الوظيفي|title|job title|position|role",
            "applied_at": "تاريخ التقديم|التاريخ|applied|date|applied date|date submitted|applied at", "channel": "القناه|channel|source|المصدر",
            "cv": "السيره المستخدمه|السيره|cv|resume", "status": "الحاله|status|application status", "reply": "الرد|reply|response",
            "next_step": "الخطوه التاليه|next step|next action", "next_at": "موعد الخطوه|follow-up date|next date", "url": "الرابط|رابط|link|url|vacancy url",
            "emails": "البريد|الايميل|email|emails", "phones": "الهاتف|رقم التواصل|الجوال|phone|phones", "links": "روابط اخري|links", "notes": "ملاحظات|notes"}


def read_table(filename: str, data: bytes) -> list[dict]:
    if filename.lower().endswith(".csv"):
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1256", "replace")     # CSV العربي من Excel القديم
        table = list(csv.reader(io.StringIO(text)))
    elif filename.lower().endswith(".xlsx"):
        try:
            book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as exc:    # openpyxl/zipfile يرميان أنواعًا مختلفة للملف التالف
            raise ValueError("تعذرت قراءة ملف Excel") from exc
        table = [list(r) for r in book.active.iter_rows(max_row=5001, values_only=True)]
        book.close()
    else:
        raise ValueError("ارفع ملف .xlsx أو .csv")
    if not table:
        raise ValueError("الملف فارغ")
    names = {alias: key for key, value in _ALIASES.items() for alias in value.split("|")}
    head = [names.get(norm(c)) for c in table[0]]
    if "company" not in head or "title" not in head:
        raise ValueError("الصف الأول يجب أن يحتوي على عمودي «الشركة» و«الوظيفة»")
    out = []
    for line in table[1:]:
        row = {}
        for key, value in zip(head, line):
            if key and value is not None:
                text = value.strftime("%Y-%m-%d") if isinstance(value, datetime) else str(value).strip()
                row[key] = text[1:] if text[:2] in ("'=", "'+", "'-", "'@") else text
        if row.get("company") or row.get("title"):
            out.append(row)
    return out


def status_key(label: str) -> str:
    value = norm(label)
    return next((k for k, v in STATUS.items() if value in (norm(v), k)), "applied")
