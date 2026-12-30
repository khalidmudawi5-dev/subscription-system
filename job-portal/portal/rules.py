"""قواعد الاستبعاد الثابتة: الجنسية، الدفع، الإغلاق، والأدوار غير المستهدفة."""
from __future__ import annotations

import re

from .text import norm

_SA = r"(?:saudi|ksa)"
# عبارات تفتح الباب لغير السعوديين أو تجعلها مجرد أفضلية؛ تُزال قبل الفحص.
_OPEN = [
    rf"\b{_SA}s?(?: nationals?| citizens?)? (?:and|or|&|/) (?:non[- ]?saudis?|expats?|expatriates?|other nationalit\w+|all nationalit\w+)[^.\n]*",
    r"\bnon[- ]?saudis?(?: nationals?)?(?: (?:and|or|&|/) saudis?(?: nationals?| only)?)?",
    rf"\b{_SA}s?(?: nationals?| nationality| citizens?| candidates?| applicants?)?,? (?:is |are |will be )?(?:highly |strongly )?(?:preferred|preferable|a plus|an advantage|encouraged)\b",
    rf"\b(?:prefer(?:ably|ence|red)?|priority)\b[^.\n]{{0,30}}\b{_SA}s?(?: nationals?| nationality| citizens?| candidates?)?",
    r"\bsaudi national (?:bank|day|cent(?:er|re)|company|museum)\b",
    r"\b(?:not (?:restricted|limited) to|open to more than) saudis?(?: nationals?)?",
    r"(?:للسعوديين|سعوديين|سعودي(?:ه)?) (?:و|او|/|و ?ال)\s?(?:لغير|غير|المقيمين|للمقيمين|مقيمين|مقيم)[^.\n]*",
    r"(?:يفضل|الافضليه|الاولويه|افضليه|اولويه)[^.\n]{0,30}سعودي\w*(?: الجنسيه)?",
    r"(?:لا (?:يشترط|تشترط)|غير مشترط\w*)[^.\n]{0,40}(?:الجنسيه|سعودي\w*)(?: السعوديه)?",
    r"غير (?:ال)?سعودي\w*",
    r"جميع الجنسيات",
]
_ONLY = [
    rf"\b(?:only|exclusively|strictly)\W+(?:for |open to |to |considering )?(?:the )?{_SA}(?:s\b|\W+(?:nationals?|citizens?|nationality|candidates?|applicants?)\b)",
    rf"\b(?:saudis|{_SA}\W+(?:nationals?|citizens?|nationality|candidates?|applicants?))\b\W*(?:is |are )?(?:only|required|mandatory|must|exclusively)\b",
    r"\bsaudi only\b", r"\bsaudis only\b", r"\bonly saudis?\b(?! arabia)",
    r"\b(?:must|should|shall|need(?:s)? to|has to|have to)\W+(?:be|hold|have)\W+(?:an? )?saudi\b(?! arabia| council| driv| licen| iqama| market| experience)",
    r"\bnationality\W{0,5}(?:required\W{0,3})?(?:is )?saudi\b(?! arabia)",
    r"\b(?:required|requires|requirement)\W{0,4}saudi nation\w+",
    r"\bsaudi nationality\b", r"\bsaudi (?:nationals?|citizens?)\b", r"\bksa nationals?\b",
    r"\b(?:for|to) saudis\b", r"\btamheer\b",
    r"للسعوديين", r"للسعوديات", r"(?:ال)?سعوديين فقط", r"سعودي(?:ه)? فقط", r"سعودي(?:ه)? الجنسيه",
    r"(?:ال)?جنسيه\s*[:\-]?\s*(?:المطلوبه\s*[:\-]?\s*)?سعودي", r"الجنسيه السعوديه",
    r"(?:ان يكون|تكون|يكون)[^.\n]{0,25}سعودي(?:ه|ا)?\b(?! بالم)", r"مواطن(?:ا|ين|ه)? سعودي", r"للمواطنين", r"\bتمهير\b",
]
_OPEN_RE = [re.compile(p) for p in _OPEN]
_ONLY_RE = [re.compile(p) for p in _ONLY]


def saudi_only(*texts: str) -> bool:
    """True إذا كان الإعلان يشترط الجنسية السعودية. الأفضلية وحدها ليست شرطًا."""
    text = norm("\n".join(t or "" for t in texts).replace("\n", " . "))
    for pattern in _OPEN_RE:
        text = pattern.sub(" ", text)
    return any(p.search(text) for p in _ONLY_RE)


def saudi_preferred(text: str) -> bool:
    value = norm(text)
    return bool(re.search(r"prefer[^.]{0,30}saudi|saudi[^.]{0,25}prefer|(?:يفضل|الاولويه|الافضليه)[^.]{0,30}سعودي", value))


_FEE = re.compile(
    r"\b(?:registration|application|processing|screening|training|visa|recruitment)\s+fees?\b(?![^.]{0,30}\b(?:free|covered|paid by|no)\b)|"
    r"\bpay\b[^.]{0,25}\b(?:to apply|for (?:the )?(?:application|screening|interview))|"
    r"رسوم (?:ال)?(?:تسجيل|تقديم|فرز|مقابله|توظيف|تدريب)|(?:دفع|تحويل|سداد) (?:مبلغ|رسوم)")
_NO_FEE = re.compile(r"\b(?:no|without|never|don'?t|not)\b[^.]{0,40}\bfees?\b[^.]*|(?:بدون|لا|دون)[^.]{0,20}رسوم[^.]*")


def asks_payment(text: str) -> bool:
    value = _NO_FEE.sub(" ", norm((text or "").replace("\n", " . ")))
    return bool(_FEE.search(value))


_CLOSED = re.compile(
    r"no longer accepting applications|(?:job|position|vacancy|posting|role)(?: \w+)? (?:is |has |has been |is now |was )?"
    r"(?:no longer (?:available|active|open)|closed|expired|been (?:filled|closed|removed)|filled)\b|"
    r"applications? (?:are|is|have) (?:now )?closed|(?:job|page) (?:you are looking for |you requested )?(?:was |could )?not (?:be )?found|"
    r"انتهي التقديم|انتهت (?:فتره|مده) التقديم|تم اغلاق (?:الوظيفه|التقديم|الاعلان)|الوظيفه (?:مغلقه|غير متاحه|منتهيه|لم تعد متاحه)|التقديم مغلق")


def looks_closed(text: str) -> bool:
    return bool(_CLOSED.search(norm(text)))


# ---- الأدوار المستهدفة ----
# (المفتاح، الاسم العربي، الاسم الإنجليزي، النمط، وزن الدور من 35)
ROLES = [
    ("erp_pm", "إدارة مشاريع ERP", "ERP Project Management",
     r"\b(?:erp|odoo)\b.*\b(?:project|program|programme|implementation|delivery)\b.*\b(?:manager|lead|director|head)|\b(?:project|program|implementation|delivery) (?:manager|lead|director)\b.*\b(?:erp|odoo)\b|"
     r"مدير.*(?:erp|اودو|تخطيط (?:ال)?موارد)", 35),
    ("dx", "التحول الرقمي", "Digital Transformation",
     r"\bdigital (?:transformation|project|program|programme|solutions|delivery)\b.*\b(?:manager|lead|director|head|specialist)|\b(?:manager|lead|director|head)\b.*\bdigital transformation|(?:مدير|رييس|قايد).*(?:تحول (?:ال)?رقمي|التحول الرقمي)", 34),
    ("pmo", "مكتب إدارة المشاريع PMO", "PMO Management", r"\be?pmo\b|project management office|مكتب (?:اداره )?(?:ال)?مشاريع", 33),
    ("it_pm", "إدارة مشاريع تقنية المعلومات", "IT Project Management",
     r"\b(?:it|ict|technical|technology|software|systems?|saas|application|applications|information technology)\b.*\b(?:project|program|programme|implementation|delivery) (?:manager|lead|director)|"
     r"\b(?:project|program|implementation) (?:manager|lead|director)\b.*\b(?:it|ict|technology|software|systems?|saas|digital|applications?)\b|مدير.*مشاريع.*(?:تقني|برمجي|انظمه|نظم|معلومات)|مدير.*تنفيذ.*انظمه", 34),
    ("cs", "نجاح العملاء", "Customer Success",
     r"\b(?:customer|client) (?:success|experience|onboarding)\b.*\b(?:manager|lead|director|head)|\b(?:head|director|manager|vp) (?:of )?(?:customer|client) (?:success|onboarding)|مدير.*(?:نجاح|علاقات|تجربه) (?:ال)?عملاء", 34),
    ("support", "إدارة الدعم الفني", "Technical Support Management",
     r"\b(?:technical|application|applications|it|product|customer|software) support\b.*\b(?:manager|lead|director|head|supervisor)|\b(?:manager|head|director)\b.*\b(?:technical|it|application) support|\bit service (?:desk )?manager|(?:مدير|رييس|مشرف).*(?:دعم (?:ال)?(?:فني|تقني)|الدعم)", 34),
    ("delivery", "إدارة تقديم الخدمات", "Service Delivery Management",
     r"\b(?:service|services|solution|solutions) delivery\b|\bdelivery (?:manager|lead|director|head)\b|مدير.*(?:تقديم|تسليم) (?:ال)?خدم", 34),
    ("product_ops", "تشغيل المنتجات", "Product Operations",
     r"\bproduct operations?\b.*(?:manager|lead|head)|\b(?:head|manager) (?:of )?product operations|مدير.*(?:تشغيل|عمليات) (?:ال)?منتج", 30),
    ("pm", "إدارة المشاريع", "Project Management", r"\b(?:project|program|programme|implementation|portfolio) (?:manager|lead|director|head)\b|\b(?:head|manager) of (?:projects|implementation)|مدير (?:ال)?(?:مشروع|مشاريع|برامج|برنامج)", 24),
    ("tech_sales", "مبيعات الحلول التقنية", "Technology Solutions Sales",
     r"\b(?:saas|software|erp|odoo|solutions?|technology|it)\b.*\b(?:sales|account|business development) (?:manager|lead|director|head)|مدير.*مبيعات.*(?:حلول|تقني|برمج|انظمه)", 26),
]
_ROLES = [(k, ar, en, re.compile(p), w) for k, ar, en, p, w in ROLES]
ROLE_NAMES = {k: (ar, en) for k, ar, en, _p, _w in ROLES}

_OTHER_FIELD = re.compile(
    r"\b(?:construction|civil|mep|hvac|mechanical|electrical|fit[- ]?out|structural|infrastructure works|oil|gas|drilling|petrochemical|"
    r"marine|railway|landscape|architectural|interior|clinical|nursing|pharma\w*|real estate|restaurant|kitchen)\b|"
    r"انشا(?:ء|يي)|مدني|معماري|ميكانيك|كهرباء|مقاولات|تشييد|طرق|صحي|تمريض|مطعم|عقار")


def match_role(title: str):
    """أول دور مستهدف يطابق المسمى، أو None."""
    text = norm(title)
    if re.search(r"\bfunctional consultant\b|مستشار وظيفي|استشاري وظيفي", text) and not re.search(r"\bmanager\b|مدير", text):
        return None
    if _OTHER_FIELD.search(text):
        return None
    if re.search(r"\b(?:intern|internship|trainee|junior|assistant|coordinator)\b|متدرب|مساعد|منسق", text):
        return None
    for key, ar, en, pattern, weight in _ROLES:
        if pattern.search(text):
            return key, ar, en, weight
    return None


_SAUDI_PLACES = {
    "الرياض": r"riyadh|الرياض", "جدة": r"jeddah|jiddah|جده", "الدمام": r"dammam|الدمام", "الخبر": r"khobar|الخبر",
    "الظهران": r"dhahran|الظهران", "مكة المكرمة": r"makkah|mecca|مكه", "المدينة المنورة": r"madinah|medina|المدينه المنوره",
    "القصيم": r"qassim|buraydah|buraidah|القصيم|بريده", "تبوك": r"tabuk|تبوك", "نيوم": r"\bneom\b|نيوم",
    "أبها": r"\babha\b|ابها", "الجبيل": r"jubail|الجبيل", "ينبع": r"yanbu|ينبع", "حائل": r"\bhail\b|حايل",
    "الطائف": r"\btaif\b|الطايف", "الأحساء": r"ahsa|hofuf|الاحساء", "جازان": r"jazan|jizan|جازان", "نجران": r"najran|نجران",
}


def saudi_city(location: str) -> str:
    text = norm(location)
    for name, pattern in _SAUDI_PLACES.items():
        if re.search(pattern, text):
            return name
    return ""


def in_saudi(location: str) -> bool:
    return bool(saudi_city(location) or re.search(r"saudi|\bksa\b|السعوديه|(?:^|,\s*)sa$", norm(location)))
