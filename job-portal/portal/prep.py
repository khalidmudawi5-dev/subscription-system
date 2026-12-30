"""نصوص التقديم وتحضير المقابلة، من الحقائق المؤكدة فقط."""
from __future__ import annotations

import json
from urllib.parse import quote_plus

from . import db, net, rules, scoring

APPROVAL = "approve"


def _facts(con, keys: list[str], ar: bool, limit: int = 3) -> list[str]:
    rows = [r for r in con.execute("SELECT * FROM facts WHERE confirmed = 1 AND kind IN ('experience', 'achievement') ORDER BY sort, id")
            if r["text_ar" if ar else "text_en"]]
    rows.sort(key=lambda r: -len(set(r["tags"].split()) & set(keys)))
    return [r["text_ar" if ar else "text_en"] for r in rows[:limit]]


def _keys(job) -> list[str]:
    analysis = json.loads(job["analysis"])
    return analysis.get("asked", []) + scoring.ROLE_SKILLS.get(analysis.get("role") or "", [])


def cover(con, job) -> dict:
    """عنوان الرسالة ونصها بلغة الإعلان."""
    p, ar = db.get_profile(con), job["lang"] == "ar"
    points = "\n".join(f"- {x}" for x in _facts(con, _keys(job), ar))
    known = job["company"] != "شركة غير معلنة"
    phones = " / ".join(p["phones"])
    if ar:
        return {"subject": f"التقديم على وظيفة {job['title']} - {p['short_name']}", "body": (
            f"السادة {'/ ' + job['company'] if known else 'فريق التوظيف'}،\nالسلام عليكم ورحمة الله وبركاته،\n\n"
            f"أتقدم لوظيفة {job['title']}. لدي أكثر من {p['years']} سنوات من الخبرة في السعودية، وأحمل شهادتي PMP® وOdoo 18.\n\n"
            f"أقرب خبراتي لهذا الدور:\n{points}\n\nأرفقت سيرتي الذاتية، ويسعدني ترتيب لقاء لمناقشة احتياجكم.\n\n"
            f"مع التحية،\n{p['name_ar']}\n{phones}\n{p['email']}")}
    return {"subject": f"Application for {job['title']} - {p['name_en']}", "body": (
        f"Dear {job['company'] + ' Hiring Team' if known else 'Hiring Team'},\n\n"
        f"I am applying for the {job['title']} role. I have more than {p['years']} years of experience in Saudi Arabia and hold the PMP® and Odoo 18 certifications.\n\n"
        f"Most relevant to this role:\n{points}\n\nMy CV is attached, and I would welcome a conversation about your needs.\n\n"
        f"Kind regards,\n{p['name_en']}\n{phones}\n{p['email']}")}


def form_fields(con, job) -> list[tuple[str, str]]:
    """قيم جاهزة للنسخ في نموذج التقديم الرسمي. غير المعروف يُترك ظاهرًا ولا يُخمَّن."""
    p, ar = db.get_profile(con), job["lang"] == "ar"
    current = next((e for e in p["experience"] if e.get("current")), {})
    first, *rest = p["name_ar" if ar else "name_en"].split()
    unknown = "أكمله بنفسك"
    return [("الاسم الكامل", p["name_ar" if ar else "name_en"]), ("الاسم الأول", first), ("اسم العائلة", rest[-1] if rest else ""),
            ("البريد", p["email"]), ("الجوال", p["phones"][0]), ("جوال بديل", p["phones"][1] if len(p["phones"]) > 1 else ""),
            ("المدينة", p["city_ar" if ar else "city_en"]), ("المسمى المهني", p["headline_ar" if ar else "headline_en"]),
            ("الشركة الحالية", current.get("company", "")), ("سنوات الخبرة", f"{p['years']}+"), ("LinkedIn", p.get("linkedin") or unknown),
            ("الراتب المتوقع", p.get("salary") or unknown), ("فترة الإشعار", p.get("notice") or unknown), ("الجنسية وحالة الإقامة", unknown)]


# ---------- المقابلات ----------
def lookup_company(name: str) -> list[dict]:
    """نتائج مرشحة من ويكيبيديا فقط؛ خالد يقرر إن كانت عن الشركة نفسها."""
    out = []
    for lang in ("ar", "en"):
        data = net.api("GET", f"https://{lang}.wikipedia.org/w/api.php", tries=2, params={
            "action": "query", "generator": "search", "gsrsearch": name, "gsrlimit": 2, "prop": "extracts|info", "inprop": "url",
            "exintro": 1, "explaintext": 1, "exchars": 900, "format": "json"})
        for page in (data.get("query") or {}).get("pages", {}).values():
            if page.get("extract"):
                out.append({"title": page["title"], "text": page["extract"], "url": page.get("fullurl", "")})
    return out


def research_links(name: str) -> list[tuple[str, str]]:
    q = lambda extra: "https://www.google.com/search?q=" + quote_plus(f'"{name}" {extra}')     # noqa: E731
    return [("الموقع الرسمي", q("السعودية الموقع الرسمي")), ("المنتجات والخدمات", q("products services منتجات خدمات")),
            ("المنافسون", q("competitors منافسين السعودية")), ("آخر الأخبار", f"https://news.google.com/search?q={quote_plus(name)}&hl=ar&gl=SA&ceid=SA:ar"),
            ("آراء الموظفين", q("employee reviews interview questions")), ("LinkedIn", q("site:linkedin.com/company"))]


_ROLE_Q = {
    "erp_pm": ["كيف تدير مشروع ERP من جمع المتطلبات حتى الإطلاق؟", "كيف تتعامل مع طلبات التخصيص التي توسّع نطاق المشروع؟", "كيف تضمن جاهزية البيانات والمستخدمين قبل الإطلاق؟"],
    "dx": ["كيف تحدد أولويات مبادرات التحول الرقمي؟", "كيف تتعامل مع مقاومة التغيير؟", "كيف تقيس أثر التحول؟"],
    "pmo": ["كيف تنشئ أو تطور مكتب إدارة مشاريع؟", "ما المؤشرات التي ترفعها للإدارة؟", "كيف ترتب أولويات محفظة المشاريع؟"],
    "it_pm": ["كيف تدير النطاق والوقت والتكلفة عند تعارضها؟", "كيف تتعامل مع مورد متأخر؟", "كيف تتابع مخاطر المشروع؟"],
    "cs": ["كيف تكتشف أن عميلًا على وشك المغادرة؟", "كيف ترفع نسبة التجديد؟", "كيف تتعامل مع عميل غاضب؟"],
    "support": ["كيف ترتب أولويات البلاغات؟", "كيف تقلل تكرار نفس المشكلة؟", "كيف تدير تصعيدًا حرجًا؟"],
    "delivery": ["كيف تلتزم بمستوى الخدمة SLA؟", "كيف تراجع أداء الخدمة مع العميل؟", "كيف تتصرف عند انقطاع خدمة؟"],
    "product_ops": ["كيف تنقل ملاحظات العملاء لفريق المنتج؟", "كيف تنظم إطلاق ميزة جديدة؟", "ما المؤشرات اليومية التي تتابعها؟"],
    "tech_sales": ["كيف تؤهل فرصة بيع لحل تقني؟", "كيف تتعامل مع اعتراض السعر؟", "كيف تسلّم العميل لفريق التنفيذ؟"],
    "pm": ["كيف تبدأ مشروعًا متعثرًا؟", "كيف تدير أصحاب مصلحة متعارضين؟", "كيف تتابع التقدم وترفعه للإدارة؟"],
}


def interview_pack(con, row, job, research: dict) -> dict:
    p = db.get_profile(con)
    match = rules.match_role(row["title"])
    role = match[0] if match else "erp_pm"
    keys = _keys(job) if job else scoring.ROLE_SKILLS[role]
    facts = _facts(con, keys, True, 5)
    analysis = json.loads(job["analysis"]) if job else {}
    company, title = row["company"], row["title"] or "هذا الدور"
    about = (research.get("about") or "").strip()
    why = f"تابعت أن {company} {about.splitlines()[0][:220]}" if about else f"[أضف هنا معلومة واحدة تحققت منها عن {company}]"
    questions = ["عرّفنا بنفسك.", f"لماذا تريد العمل في {company}؟", "ما أبرز مشروع أدرته؟ وما دورك فيه؟"] + _ROLE_Q.get(role, _ROLE_Q["pm"])
    questions += [f"ما خبرتك في: {g.split(':')[0]}؟" for g in analysis.get("gaps", []) if ":" in g][:4]
    questions += ["ما توقعاتك للراتب وفترة الإشعار؟", "هل لديك أسئلة لنا؟"]
    return {
        "links": [f"{scoring.SKILLS[k][1]}" for k in dict.fromkeys(keys) if k in scoring.SKILLS and k in scoring.evidence(con)[0]],
        "facts": facts, "gaps": analysis.get("gaps", []), "questions": questions,
        "script": (
            f"السلام عليكم، أنا {p['short_name']}، مدير مشاريع ERP وتحول رقمي، وأعمل حاليًا في {p['experience'][0]['company'] if p['experience'] else ''}.\n\n"
            f"خبرتي أكثر من {p['years']} سنوات في السعودية، بين إدارة مشاريع ERP وOdoo ونجاح العملاء والدعم الفني وتشغيل المنتجات. وأحمل شهادتي PMP® وOdoo 18.\n\n"
            "أقرب ما في خبرتي لهذا الدور:\n" + "\n".join(f"- {f}" for f in facts[:3]) +
            f"\n\nاهتمامي بدور {title}: {why}.\n\n"
            "وإذا سُئلت عن خبرة ليست لدي: «لم أعمل عليها مباشرة حتى الآن. الأقرب لها في خبرتي هو [اذكر حقيقة من القائمة]، وهذه خطتي لتغطيتها خلال أول 90 يومًا».\n\n"
            "في الختام: «ما أهم نتيجة تتوقعونها ممن يشغل هذا الدور خلال أول ستة أشهر؟»"),
        "ask": ["ما أكبر تحدٍ يواجه الفريق الآن؟", "كيف يُقاس النجاح في هذا الدور؟", "ممن يتكون الفريق؟ ولمن يرفع الدور تقاريره؟", "ما الخطوة التالية ومتى تتوقعون القرار؟"],
        "thanks": (f"السادة / {company}،\n\nأشكركم على وقتكم اليوم ومناقشة دور {title}. زاد اللقاء اهتمامي بالفرصة، خصوصًا [اذكر نقطة نوقشت في المقابلة].\n\n"
                   f"يسعدني تزويدكم بأي معلومة إضافية، وأتطلع للخطوة التالية.\n\nمع التحية،\n{p['name_ar']}\n{' / '.join(p['phones'])}\n{p['email']}"),
        "thanks_en": (f"Dear {company} Team,\n\nThank you for your time today and for discussing the {title} role. Our conversation strengthened my interest, especially [mention one point discussed].\n\n"
                      f"I would be glad to share anything further you need, and I look forward to the next step.\n\nKind regards,\n{p['name_en']}\n{' / '.join(p['phones'])}\n{p['email']}"),
    }
