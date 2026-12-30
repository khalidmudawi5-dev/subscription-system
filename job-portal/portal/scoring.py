"""تحليل الوظيفة وحساب الملاءمة بقواعد ثابتة قابلة للشرح، بلا ذكاء اصطناعي خارجي.

كل نقطة قوة مبنية على حقيقة مؤكدة، وكل مهارة غير موجودة في بنك الحقائق تظهر فجوة."""
from __future__ import annotations

import re

from . import db, rules
from .text import clean, norm

# المفتاح: (النمط، العربي، الإنجليزي)
SKILLS = {
    "erp": (r"\berp\b|تخطيط موارد", "أنظمة ERP", "ERP Systems"),
    "odoo": (r"\bodoo\b|اودو", "Odoo", "Odoo"),
    "pmp": (r"\bpmp\b", "PMP", "PMP"),
    "pm": (r"project manag|project plan|project deliver|program manag|اداره (?:ال)?مشاريع|اداره (?:ال)?مشروع|خطط المشاريع", "إدارة المشاريع", "Project Management"),
    "dx": (r"digital transformation|digiti[sz]ation|تحول (?:ال)?رقمي", "التحول الرقمي", "Digital Transformation"),
    "cs": (r"customer success|client success|customer retention|customer satisfaction|account manage|\bchurn\b|renewals?\b|نجاح العملاء|رضا العملاء|علاقات العملاء", "نجاح العملاء", "Customer Success"),
    "support": (r"technical support|customer support|application support|help ?desk|service desk|incident|troubleshoot|دعم (?:ال)?فني|الدعم التقني", "الدعم الفني", "Technical Support"),
    "delivery": (r"service delivery|service management|\bslas?\b|service level|تقديم الخدم|مستوي الخدمه", "تقديم الخدمات", "Service Delivery"),
    "product_ops": (r"product operations?|product manage|تشغيل المنتج|اداره المنتج", "تشغيل المنتجات", "Product Operations"),
    "sales": (r"\bsales\b|presales|pre-sales|business development|upsell|مبيعات", "مبيعات الحلول", "Solution Sales"),
    "pmo": (r"\be?pmo\b|governance|portfolio|مكتب (?:اداره )?(?:ال)?مشاريع|حوكمه", "PMO وحوكمة المشاريع", "PMO & Project Governance"),
    "requirements": (r"requirements? (?:gather|analys|elicit|manage)|gather(?:ing)? requirements|business analysis|جمع (?:ال)?متطلبات|تحليل (?:ال)?متطلبات", "جمع المتطلبات وتحليلها", "Requirements Gathering"),
    "stakeholders": (r"stakeholder|اصحاب المصلحه", "إدارة أصحاب المصلحة", "Stakeholder Management"),
    "agile": (r"\bagile\b|\bscrum\b|اجايل|سكرم", "Agile / Scrum", "Agile / Scrum"),
    "sql": (r"\bsql\b", "SQL", "SQL Server"),
    "powerbi": (r"power ?bi\b", "Power BI", "Power BI"),
    "msproject": (r"\bms project\b|microsoft project", "Microsoft Project", "Microsoft Project"),
    "budget": (r"\bbudget|cost control|ميزاني", "إدارة الميزانيات", "Budget Management"),
    "risk": (r"risk manage|\brisks?\b|المخاطر", "إدارة المخاطر", "Risk Management"),
    "vendor": (r"\bvendors?\b|supplier|الموردين", "إدارة الموردين", "Vendor Management"),
    "change": (r"change management|اداره التغيير", "إدارة التغيير", "Change Management"),
    "jira": (r"\bjira\b", "Jira", "Jira"),
    "cloud": (r"\baws\b|\bazure\b|\bgcp\b|cloud (?:infra|platform|service)", "المنصات السحابية", "Cloud Platforms"),
    "sap": (r"\bsap\b|s/4 ?hana", "SAP", "SAP"),
    "oracle": (r"\boracle\b", "Oracle", "Oracle"),
    "dynamics": (r"\bdynamics\b", "Microsoft Dynamics", "Microsoft Dynamics"),
    "salesforce": (r"\bsalesforce\b", "Salesforce", "Salesforce"),
    "servicenow": (r"\bservice ?now\b", "ServiceNow", "ServiceNow"),
    "itil": (r"\bitil\b", "ITIL", "ITIL"),
    "cyber": (r"cyber ?security|information security|\bsiem\b|امن سيبراني|الامن السيبراني", "الأمن السيبراني", "Cybersecurity"),
}
_SKILL_RE = {k: re.compile(v[0]) for k, v in SKILLS.items()}
# خبرات لا تُدّعى إلا إذا أضافها خالد حقيقةً مؤكدة.
SENSITIVE = ("servicenow", "itil", "sap", "salesforce", "cyber", "oracle", "dynamics")

# المهارات المتوقعة لكل دور، وتُستخدم لمّا يكون نص الإعلان قصيرًا.
ROLE_SKILLS = {
    "erp_pm": ["erp", "odoo", "pm", "pmp"], "dx": ["dx", "pm", "erp"], "pmo": ["pm", "pmp", "pmo"], "it_pm": ["pm", "pmp", "erp"],
    "cs": ["cs", "support", "sales"], "support": ["support", "delivery", "cs"], "delivery": ["delivery", "support", "pm"],
    "product_ops": ["product_ops", "cs", "support"], "pm": ["pm", "pmp"], "tech_sales": ["sales", "cs", "erp"],
}

_REQ_HEAD = re.compile(r"^\W*(?:(?:job |key |minimum |basic |preferred |role )?(?:requirements?|qualifications?)|what (?:we|you).{0,25}(?:look|need|bring|have)|who you are|must have|"
                       r"skills\b.{0,30}|experience(?: required)?|(?:ال)?متطلبات.{0,25}|(?:ال)?موهلات.{0,25}|(?:ال)?مهارات.{0,25}|الشروط.{0,20}|شروط.{0,20})\W*$")
_ANY_HEAD = re.compile(r"^\W*(?:(?:key |main |job )?(?:responsibilities|duties)|(?:job |role )?(?:description|summary|purpose|overview)|about (?:us|the|you)?.{0,30}|benefits.{0,20}|"
                       r"what (?:we offer|you.?ll do).{0,20}|(?:ال)?مهام.{0,20}|(?:ال)?مسووليات.{0,20}|عن الشركه.{0,20}|(?:ال)?مزايا.{0,20}|(?:ال)?وصف.{0,20}|نبذه.{0,20})\W*$")
_REQ_LINE = re.compile(r"\b(?:years?|degree|bachelor|master|certif\w*|required|must|proven|fluen\w*|proficien\w*|knowledge of|experience (?:in|with)|ability to|strong)\b|"
                       r"خبره|بكالوريوس|شهاده|اجاده|القدره علي|معرفه|مهارات|يشترط|يجب")


def _lines(text: str) -> list[str]:
    out = []
    for line in clean(text).splitlines():
        line = line.strip()
        parts = re.split(r"(?<=[.؛;!؟])\s+", line) if len(line) > 220 else [line]
        out += [re.sub(r"^[\s•\-–*·▪●◦]+", "", p).strip() for p in parts]
    return [x for x in out if x]


def requirements(text: str) -> list[str]:
    lines, inside, picked = _lines(text), False, []
    for line in lines:
        key = norm(line)
        if len(key) < 70 and _REQ_HEAD.match(key):
            inside = True
        elif len(key) < 70 and _ANY_HEAD.match(key):
            inside = False
        elif inside and len(line) > 3:
            picked.append(line)
    if len(picked) < 2:
        picked = [x for x in lines if len(x) > 12 and _REQ_LINE.search(norm(x))]
    return list(dict.fromkeys(x[:400] for x in picked))[:25]


def years_required(text: str) -> int:
    value = norm(text)
    found = [int(m) for m in re.findall(
        r"(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to|الي)\s*\d{1,2}\s*\+?\s*)?(?:years?|yrs?|سنوات|سنه|اعوام)(?=[^.\n]{0,60}(?:experience|exp\b|خبر)|\W*(?:of|in|\+))", value)]
    found += [int(m) for m in re.findall(r"خبره[^.\n]{0,30}?(\d{1,2})\s*(?:سنوات|سنه|اعوام)", value)]
    return max([y for y in found if y <= 25], default=0)


def conditions(text: str, city: str) -> list[str]:
    value, out = norm(text), []
    years = years_required(text)
    if years:
        out.append(f"خبرة لا تقل عن {years} سنوات")
    if re.search(r"bachelor|\bbsc\b|\bdegree\b|بكالوريوس", value):
        out.append("شهادة جامعية (بكالوريوس)")
    if re.search(r"(?:fluen|proficien|excellent|strong|good|command)[^.\n]{0,40}english|english[^.\n]{0,40}(?:fluen|proficien|required|must)|(?:اجاده|اتقان)[^.\n]{0,25}الانجليزي", value):
        out.append("إجادة اللغة الإنجليزية")
    if re.search(r"(?:fluen|proficien|native|speak|command)[^.\n]{0,40}arabic|arabic[^.\n]{0,40}(?:fluen|speak|required|must|native)", value):
        out.append("إجادة اللغة العربية")
    if re.search(r"transferable iqama|transferr?able (?:residen|visa)|iqama|(?:اقامه|نقل كفاله|نقل خدمات)", value):
        out.append("إقامة سارية أو قابلة للنقل")
    if re.search(r"driv(?:ing|er'?s?) licen|رخصه قياده", value):
        out.append("رخصة قيادة")
    if re.search(r"immediate(?:ly)? (?:join|avail|start)|مباشره فوريه|التفرغ الفوري", value):
        out.append("مباشرة فورية")
    if re.search(r"\btravel", value):
        out.append("الاستعداد للسفر")
    if rules.saudi_preferred(text):
        out.append("أفضلية للسعوديين (ليست شرطًا)")
    if city and city != "الرياض":
        out.append(f"العمل في {city}")
    return out


def evidence(con) -> tuple[dict[str, list[str]], set[str]]:
    """(مفتاح المهارة → الحقائق المؤكدة)، ومفاتيح الحقائق غير المؤكدة."""
    sure, maybe = {}, set()
    for row in con.execute("SELECT * FROM facts ORDER BY sort, id"):
        for tag in row["tags"].split():
            if row["confirmed"]:
                sure.setdefault(tag, []).append(row["text_ar"])
            else:
                maybe.add(tag)
    return sure, maybe - set(sure)


def analyse(con, job: dict) -> dict:
    """job: title, description, city, posted_at, complete."""
    profile = db.get_profile(con)
    title, body = job["title"], job.get("description") or ""
    text = norm(f"{title}\n{body}")
    sure, maybe = evidence(con)
    role = rules.match_role(title)
    strengths, gaps, blockers, parts = [], [], [], {}

    parts["الدور"] = (role[3] if role else 0, 35)
    if role:
        strengths.append(f"المسمى ضمن أدوارك المستهدفة: {role[1]}")
    else:
        blockers.append("المسمى خارج الأدوار المستهدفة")

    asked = [k for k, p in _SKILL_RE.items() if p.search(text)]
    pool = list(dict.fromkeys(asked + (ROLE_SKILLS.get(role[0], []) if role and len(body) < 400 else [])))
    credit = 0.0
    for key in pool:
        name = SKILLS[key][1]
        if key in sure:
            credit += 1
            if key in asked:
                strengths.append(f"{name}: {sure[key][0]}")
        elif key in maybe:
            credit += 0.5
            gaps.append(f"{name}: موجودة في بنك الحقائق لكنها غير مؤكدة، أكّدها لتُحتسب")
        else:
            gaps.append(f"{name}: مطلوبة ولا يوجد ما يثبتها في حقائقك")
    parts["المهارات"] = (round(35 * credit / len(pool)) if pool else 12, 35)

    # خبرة حساسة مشروطة أو في المسمى نفسه توقف التوصية.
    unsupported = [k for k in asked if k in SENSITIVE and k not in sure]
    title_norm = norm(title)
    for key in unsupported:
        name, pattern = SKILLS[key][1], _SKILL_RE[key]
        if pattern.search(title_norm):
            blockers.append(f"{name} في صلب المسمى وليست ضمن خبرتك المؤكدة")
            continue
        for line in _lines(body):
            value = norm(line)
            if pattern.search(value) and re.search(r"\b(?:must|required|mandatory|essential|years?|certified|hands-on|proven)\b|يشترط|الزامي|سنوات|خبره", value) \
                    and not re.search(r"\b(?:prefer\w*|plus|nice|advantage|bonus|desirable|or similar|such as|e\.g)\b|\bor\b|يفضل|ميزه|\bاو\b|مثل", value):
                blockers.append(f"{name} شرط أساسي وليست ضمن خبرتك المؤكدة")
                break

    years, mine = years_required(body), int(profile.get("years") or 0)
    if years > mine:
        parts["الخبرة"] = (max(0, 12 - 3 * (years - mine)), 12)
        gaps.append(f"المطلوب {years} سنة خبرة، والمثبت لديك أكثر من {mine}")
        if years >= mine + 5:
            blockers.append(f"سنوات الخبرة المطلوبة ({years}) أعلى بكثير من المثبت")
    else:
        parts["الخبرة"] = (12, 12)
        if years:
            strengths.append(f"خبرتك (أكثر من {mine} سنوات) تغطي شرط {years} سنوات")

    city = job.get("city") or ""
    parts["الموقع"] = (10 if city == "الرياض" else 6, 10)
    strengths += ["الوظيفة في الرياض"] if city == "الرياض" else []
    if city and city != "الرياض":
        gaps.append(f"الموقع {city} وليس الرياض")

    posted = db.parse_iso(job.get("posted_at"))
    age = (db.now() - posted).days if posted else 7
    parts["الحداثة"] = (8 if age <= 2 else 6 if age <= 4 else 3, 8)

    terms = conditions(body, city)
    if "شهادة جامعية (بكالوريوس)" in terms and not profile.get("education"):
        gaps.append("المؤهل الجامعي مطلوب ولم تُدخله في ملفك بعد")
    if "إجادة اللغة الإنجليزية" in terms and not any("نجليزي" in str(x) or "nglish" in str(x) for x in profile.get("languages", [])):
        gaps.append("مستوى الإنجليزية مطلوب ولم تحدده في ملفك بعد")
    if rules.asks_payment(body):
        blockers.append("الإعلان يذكر رسومًا أو دفعًا، ولا دفع مقابل التوظيف")

    # شرط موجود في الإعلان ولم تحسمه في ملفك: خصم صغير حتى لا تبدو الملاءمة كاملة.
    open_terms = sum(g.startswith(("المؤهل الجامعي", "مستوى الإنجليزية")) for g in gaps)
    score = max(0, min(100, sum(v for v, _ in parts.values())) - 4 * open_terms)
    if blockers:
        score = min(score, 50)
    incomplete = not job.get("complete", 1)
    apply = score >= 60 and not blockers
    if blockers:
        why = "؛ ".join(blockers)
    elif apply:
        why = ("تطابق قوي" if score >= 80 else "تطابق جيد") + f" ({score}%): " + "، ".join(
            [SKILLS[k][1] for k in asked if k in sure][:4] or [role[1]])
        if gaps:
            why += f". قبل التقديم راجع: {gaps[0]}"
    else:
        why = f"الملاءمة {score}% أقل من حد التقديم 60%. " + (gaps[0] if gaps else "المتطلبات بعيدة عن خبرتك المؤكدة")
    if incomplete:
        why += ". الوصف مختصر، فأكمله لتصبح التوصية نهائية"
    return {
        "score": score, "verdict": "apply" if apply else "skip", "reason": why, "role": role[0] if role else "",
        "parts": parts, "requirements": requirements(body), "conditions": terms,
        "strengths": list(dict.fromkeys(strengths))[:8], "gaps": gaps[:10], "blockers": blockers, "asked": asked,
    }
