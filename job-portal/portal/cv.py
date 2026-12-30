"""السيرة: استخراج من ملف مرفوع، وبناء سيرة لكل وظيفة من الحقائق المؤكدة فقط، وإخراج PDF من صفحتين."""
from __future__ import annotations

import io
import json
import re
import unicodedata
import zipfile

from flask import render_template

from . import db, pdf, rules, scoring
from .text import clean, detect_lang, find_emails, find_phones, norm

MAX_UPLOAD = 10 * 1024 * 1024


class CvError(Exception):
    pass


# ---------- استخراج السيرة المرفوعة ----------
def read_text(filename: str, data: bytes) -> str:
    """نوع الملف يُحدد من محتواه، لا من اسمه فقط."""
    if len(data) > MAX_UPLOAD:
        raise CvError("حجم الملف أكبر من 10MB")
    if data[:5] == b"%PDF-":
        from pypdf import PdfReader
        try:
            reader = PdfReader(io.BytesIO(data))
            if reader.is_encrypted and not reader.decrypt(""):
                raise CvError("ملف PDF محمي بكلمة مرور")
            text = "\n".join(page.extract_text() or "" for page in reader.pages[:30])
        except CvError:
            raise
        except Exception as exc:    # pypdf يرمي أنواعًا كثيرة للملف التالف
            raise CvError("تعذرت قراءة ملف PDF") from exc
    elif data[:4] == b"PK\x03\x04" and filename.lower().endswith(".docx"):
        from docx import Document
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as box:
                if sum(i.file_size for i in box.infolist()) > 100_000_000:
                    raise CvError("محتوى الملف كبير جدًا")
            doc = Document(io.BytesIO(data))
            text = "\n".join(_docx_lines(doc))
        except CvError:
            raise
        except Exception as exc:
            raise CvError("تعذرت قراءة ملف Word") from exc
    elif filename.lower().endswith(".doc"):
        raise CvError("صيغة .doc القديمة غير مدعومة. افتح الملف في Word واحفظه بصيغة .docx")
    else:
        raise CvError("الملف ليس PDF أو Word (.docx)")
    text = _logical(clean(unicodedata.normalize("NFKC", text)))
    if len(text) < 80:
        raise CvError("لم يُعثر على نص في الملف. قد يكون صورة ممسوحة ضوئيًا، فارفع نسخة نصية")
    return text


_PHRASES = ("المملكه العربيه", "العربيه السعوديه", "اداره المشاريع", "اداره مشاريع", "مدير مشاريع", "تحول رقمي", "التحول الرقمي", "نجاح العملاء",
            "الدعم الفني", "السيره الذاتيه", "الملخص المهني", "الخبرات العمليه", "الخبره المهنيه", "السجل الوظيفي", "خالد محمد", "محمد مضوي")


def _logical(text: str) -> str:
    """بعض ملفات PDF تحفظ كلمات السطر العربي معكوسة الترتيب؛ نعرف ذلك من عبارات شائعة ونعيدها."""
    def flip(line):
        if not re.search("[\u0621-\u064a]", line):
            return line
        out = []
        for word in reversed(line.split()):
            if out and not re.search("[\u0621-\u064a]", word + out[-1][-1]):
                out[-1].insert(0, word)     # العبارة الإنجليزية داخل السطر تحتفظ بترتيبها
            else:
                out.append([word])
        return " ".join(" ".join(run) for run in out)

    flipped = "\n".join(flip(x) for x in text.splitlines())
    score = lambda value: sum(norm(value).count(p) for p in _PHRASES)       # noqa: E731
    return flipped if score(flipped) > score(text) else text


def _docx_lines(doc):
    for block in doc.iter_inner_content():
        if hasattr(block, "rows"):
            for row in block.rows:
                seen = []
                for cell in row.cells:      # الخلايا المدمجة تتكرر
                    if cell.text.strip() and cell.text not in seen:
                        seen.append(cell.text)
                yield " | ".join(seen)
        else:
            yield block.text


_SECTIONS = {
    "experience": r"(?:work |professional )?experience|employment(?: history)?|work history|(?:ال)?خبرات?(?: (?:ال)?(?:مهنيه|عمليه))?|السجل الوظيفي",
    "education": r"education|academic.*|(?:ال)?تعليم|(?:ال)?موهلات?(?: (?:ال)?علميه)?",
    "certs": r"certifi\w*|licenses.*|courses.*|training.*|(?:ال)?شهادات.*|(?:ال)?دورات.*",
    "skills": r"(?:key |core |technical )?(?:skills|competenc\w*)|(?:ال)?مهارات.*",
    "summary": r"(?:professional |executive )?(?:summary|profile)|objective|(?:ال)?ملخص.*|نبذه.*|الملف المهني",
    "languages": r"languages|(?:ال)?لغات",
}


def extract(text: str) -> dict:
    sections, current = {k: [] for k in _SECTIONS}, None
    for line in (x.strip() for x in text.splitlines()):
        if not line:
            continue
        key = re.sub(r"[:\-–|]+$", "", norm(line)).strip()
        head = next((name for name, p in _SECTIONS.items() if len(key) < 45 and re.fullmatch(p, key)), None)
        if head:
            current = head
        elif current:
            sections[current].append(re.sub(r"^[•\-–*·▪●◦\uf0b7]\s*", "", line))
    value = norm(text)
    return {"emails": find_emails(text), "phones": find_phones(text), "lang": detect_lang(text),
            "skills_found": [k for k, (p, *_x) in scoring.SKILLS.items() if re.search(p, value)],
            "sections": {k: v[:60] for k, v in sections.items() if v}}


# ---------- بناء السيرة ----------
def build(con, job) -> dict:
    """محتوى قابل للتعديل. كل جملة إما من الملف الشخصي أو من حقيقة مؤكدة."""
    lang = job["lang"]
    p, ar = db.get_profile(con), lang == "ar"
    analysis = json.loads(job["analysis"])
    role = analysis.get("role") or "erp_pm"
    asked = analysis.get("asked", [])
    want = list(dict.fromkeys(asked + scoring.ROLE_SKILLS.get(role, [])))
    facts = [f for f in con.execute("SELECT * FROM facts WHERE confirmed = 1 ORDER BY sort, id") if f["text_ar" if ar else "text_en"]]

    def rank(f):
        tags = set(f["tags"].split())
        return (-len(tags & set(asked)) * 2 - len(tags & set(want)), f["sort"])

    text = lambda f: f["text_ar" if ar else "text_en"]      # noqa: E731
    have = {t for f in facts for t in f["tags"].split()}
    ordered = [k for k in want if k in have] + [k for k in scoring.SKILLS if k in have and k not in want]
    skills = [scoring.SKILLS[k][1 if ar else 2] for k in ordered if k in scoring.SKILLS]
    skills += [text(f) for f in sorted((f for f in facts if f["kind"] == "skill"), key=rank)]
    top = skills[:3]
    years = p.get("years")
    summary = p.get("summary_ar" if ar else "summary_en") or (
        f"مدير مشاريع ERP وتحول رقمي بخبرة تتجاوز {years} سنوات في المملكة العربية السعودية، تشمل إدارة مشاريع ERP وOdoo والتحول الرقمي "
        f"ونجاح العملاء والدعم الفني وتشغيل المنتجات والمبيعات. حاصل على شهادتي PMP® وOdoo 18. أركز في هذا الدور على {'، و'.join(top)}."
        if ar else
        f"ERP and digital transformation project manager with more than {years} years of experience in Saudi Arabia, spanning ERP and Odoo projects, "
        f"digital transformation, customer success, technical support, product operations and sales. PMP® and Odoo 18 certified. "
        f"Relevant strengths for this role: {', '.join(top)}.")
    return {
        "lang": lang, "field": rules.ROLE_NAMES[role][0], "name": p["name_ar" if ar else "name_en"],
        "headline": p["headline_ar" if ar else "headline_en"], "city": p["city_ar" if ar else "city_en"],
        "phones": p["phones"], "email": p["email"], "linkedin": p.get("linkedin", ""),
        "summary": summary, "skills": list(dict.fromkeys(skills))[:16],
        "highlights": [text(f) for f in sorted((f for f in facts if f["kind"] in ("experience", "achievement")), key=rank)][:14],
        "experience": [{"title": e["title_ar" if ar else "title_en"], "company": e["company"], "dates": _dates(e, ar),
                        "bullets": e.get("bullets_ar" if ar else "bullets_en", [])} for e in p["experience"]],
        "certs": [text(f) for f in facts if f["kind"] == "cert"], "training": [text(f) for f in facts if f["kind"] == "training"],
        "education": [x["ar" if ar else "en"] for x in p.get("education", []) if x.get("ar" if ar else "en")],
        "languages": [x["ar" if ar else "en"] for x in p.get("languages", []) if x.get("ar" if ar else "en")],
    }


def _dates(e: dict, ar: bool) -> str:
    end = ("حتى الآن" if ar else "Present") if e.get("current") else e.get("end", "")
    if not e.get("start"):
        return ("الوظيفة الحالية" if ar else "Current role") if e.get("current") else end
    return " – ".join(x for x in (e["start"], end) if x)


def audit(con, content: dict) -> tuple[list[str], list[str]]:
    """(ما يمنع الحفظ، ما يحتاج تأكيدًا): يحرس السيرة من ادعاء غير مثبت بعد التعديل اليدوي."""
    sure, _maybe = scoring.evidence(con)
    whole = norm(json.dumps(content, ensure_ascii=False))
    blocks = [f"{scoring.SKILLS[k][1]}: مذكورة في السيرة ولا توجد حقيقة مؤكدة تثبتها"
              for k in scoring.SENSITIVE if k not in sure and re.search(scoring.SKILLS[k][0], whole)]
    if not content["name"].strip() or not content["summary"].strip():
        blocks.append("الاسم والملخص مطلوبان")
    known = norm(json.dumps(db.get_profile(con), ensure_ascii=False) + " ".join(
        f"{r[0]} {r[1]}" for r in con.execute("SELECT text_ar, text_en FROM facts WHERE confirmed = 1")))
    allowed = set(re.findall(r"\d+", known))
    body = norm(json.dumps({k: content[k] for k in ("headline", "summary", "skills", "highlights", "experience", "certs", "training", "education")}, ensure_ascii=False))
    fresh = sorted(set(re.findall(r"\d+", body)) - allowed)
    return blocks, [f"أرقام غير موجودة في حقائقك المؤكدة: {'، '.join(fresh)}"] if fresh else []


def from_form(form, base: dict) -> dict:
    """يحوّل نموذج التعديل لمحتوى سيرة. سطر لكل عنصر."""
    lines = lambda name: [clean(x)[:500] for x in form.get(name, "").splitlines() if clean(x)][:30]    # noqa: E731
    out = {**base}
    for key in ("field", "headline", "summary", "city", "linkedin"):
        out[key] = clean(form.get(key))[:2500]
    for key in ("skills", "highlights", "certs", "training", "education", "languages"):
        out[key] = lines(key)
    out["experience"] = [{"title": clean(form.get(f"exp{i}_title"))[:200], "company": e["company"],
                          "dates": clean(form.get(f"exp{i}_dates"))[:80], "bullets": lines(f"exp{i}_bullets")}
                         for i, e in enumerate(base["experience"])]
    out["field"] = out["field"] or base["field"]
    return out


def filename(field: str) -> str:
    safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", field).strip(" .")[:80] or "سيرة"
    return f"{re.sub(r' +', ' ', safe)} - خالد عثمان.pdf"


def to_html(content: dict, scale: float = 1.0, split: bool = False) -> str:
    return render_template("cv_pdf.html", c=content, ar=content["lang"] == "ar", scale=scale, split=split, fonts=pdf.font_css())


def to_pdf(content: dict) -> bytes:
    """يضبط الكثافة ليخرج في صفحتين A4 تمامًا."""
    data = pdf.render(to_html(content))
    pages = pdf.page_count(data)
    if pages == 1:      # محتوى قليل: الصفحة الثانية تبدأ من السجل الوظيفي
        data = pdf.render(to_html(content, 1.08, split=True))
        pages = pdf.page_count(data)
    for scale in (0.94, 0.88, 0.83):
        if pages <= 2:
            break
        data = pdf.render(to_html(content, scale))
        pages = pdf.page_count(data)
    if pages != 2:
        raise CvError("المحتوى أطول من صفحتين. اختصر الملخص أو بعض النقاط")
    return data
