"""تطبيع النصوص والروابط للمقارنة ومنع التكرار."""
from __future__ import annotations

import html
import re
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from bs4 import BeautifulSoup

_AR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي", "ـ": None})
_DIACRITICS = re.compile("[\u064b-\u065f\u0670]")
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

_COMPANY_NOISE = set("""co company ltd limited llc inc corp corporation plc jsc cjsc est establishment ksa sa wll
the شركه موسسه المحدوده محدوده مساهمه مقفله السعوديه saudi arabia group مجموعه""".split())
_TITLE_NOISE = set("""the a an of for and in at to - m f d x remote hybrid onsite urgent hiring job vacancy needed
riyadh jeddah dammam khobar makkah madinah qassim ksa saudi arabia في من و مطلوب وظيفه الرياض جده الدمام الخبر السعوديه""".split())
# نفس الوظيفة كثيرًا ما تُنشر بالعربية في موقع والإنجليزية في آخر.
_PHRASES = [
    ("customer success", "نجاح العملاء"), ("digital transformation", "التحول الرقمي|تحول رقمي"),
    ("technical support", "الدعم الفني|دعم فني|tech support"), ("service delivery", "تقديم الخدمات|تقديم الخدمه|تسليم الخدمات"),
    ("project management office", "مكتب اداره المشاريع|pmo"),
    ("information technology", "تقنيه المعلومات|تكنولوجيا المعلومات|\\bit\\b"),
    ("project", "المشاريع|مشاريع|مشروع|projects"), ("program", "البرامج|برامج|برنامج|programme|programs"),
    ("manager", "مديره|مدير|mgr"), ("senior", "\\bsr\\b|اول"), ("operations", "العمليات|عمليات"),
    ("product", "المنتجات|المنتج|منتجات|products"), ("erp", "تخطيط موارد الموسسات|تخطيط الموارد"), ("odoo", "اودو"),
]


def clean(value) -> str:
    return _INVISIBLE.sub("", html.unescape(str(value or ""))).replace("\xa0", " ").strip()


def norm(value) -> str:
    """أحرف صغيرة، أرقام لاتينية، وعربية موحّدة الهمزات والتاء المربوطة."""
    text = _DIACRITICS.sub("", clean(value)).translate(_DIGITS).lower().translate(_AR_MAP)
    return re.sub(r"\s+", " ", text).strip()


def _tokens(value: str) -> list[str]:
    return re.findall(r"[^\W_]+(?:[+#]+)?", norm(value))


def company_key(value: str) -> str:
    # النقاط داخل الاختصار تُحذف: S.T.C → stc
    words = _tokens(re.sub(r"(?<=\w)\.(?=\w)", "", value or ""))
    kept = [w for w in words if w not in _COMPANY_NOISE]
    return " ".join(kept or words)


def title_key(value: str) -> str:
    text = norm(value)
    for target, pattern in _PHRASES:
        text = re.sub(pattern, f" {target} ", text)
    return " ".join(sorted({w for w in _tokens(text) if w not in _TITLE_NOISE}))


def same_company(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b or a.replace(" ", "") == b.replace(" ", ""):
        return True
    return min(len(a), len(b)) >= 6 and SequenceMatcher(None, a, b).ratio() >= 0.92


def same_title(a: str, b: str) -> bool:
    x, y = set(a.split()), set(b.split())
    return bool(x and y) and len(x & y) / len(x | y) >= 0.8


_TRACKING = re.compile(
    r"^(utm_.*|trk.*|refid|trackingid|ref|referer|referrer|source|src|gh_src|lever-source.*|fbclid|gclid|mc_.*|"
    r"from|tk|campaign.*|lipi|midtoken|midsig|ebp|eid|position|pagenum|sid|lang|locale)$", re.I)


def safe_url(value) -> str:
    """رابط http/https صالح أو نص فارغ. يمنع javascript: وما شابه."""
    value = clean(value)
    try:
        parts = urlsplit(value)
        _ = parts.port
    except ValueError:
        return ""
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname or re.search(r"\s", value):
        return ""
    return value


def url_key(value) -> str | None:
    value = safe_url(value)
    if not value:
        return None
    parts = urlsplit(value)
    host = parts.hostname.lower().removeprefix("www.").removeprefix("m.")
    path = re.sub(r"/+", "/", unquote(parts.path)).rstrip("/")
    query = parse_qsl(parts.query)
    if host.endswith("linkedin.com"):
        ref = dict(query).get("currentJobId") or next(iter(re.findall(r"/jobs/view/(?:.*?-)?(\d{6,})", path)), "")
        if ref:
            return f"linkedin:{ref}"
    if re.search(r"(^|\.)indeed\.com$", host):
        ref = dict(query).get("jk") or dict(query).get("vjk")
        if ref:
            return f"indeed:{ref}"
    if host.endswith("bayt.com"):
        found = re.search(r"-(\d{6,})$", path)
        if found:
            return f"bayt:{found[1]}"
    kept = sorted((k, v) for k, v in query if not _TRACKING.match(k))
    # صفحة توظيف عامة (example.com/careers) تشترك فيها وظائف كثيرة، فلا تصلح بصمة لوظيفة.
    if not kept and len([p for p in path.split("/") if p]) <= 1 and not re.search(r"\d", path):
        return None
    return f"{host}{path}" + (f"?{urlencode(kept)}" if kept else "")


EMAIL_RE = re.compile(r"[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", re.I)


def find_emails(text: str) -> list[str]:
    return sorted({m.lower() for m in EMAIL_RE.findall(clean(text))})


def phone_key(value: str) -> str:
    """يوحّد الجوال والهاتف السعودي: 05x / +9665x / 009665x → 9665x."""
    digits = re.sub(r"\D", "", str(value or "").translate(_DIGITS))
    digits = re.sub(r"^00", "", digits)
    if digits.startswith("966"):
        return "966" + digits[3:].lstrip("0")
    if re.fullmatch(r"0?5\d{8}", digits) or re.fullmatch(r"01[1-7]\d{7}", digits):
        return "966" + digits.lstrip("0")
    return digits


def find_phones(text: str) -> list[str]:
    raw = clean(text).translate(_DIGITS)
    pattern = r"(?<![\d.])(?:(?:\+|00)?966[\s-]?(?:0)?[15]\d(?:[\s-]?\d){7}|05\d(?:[\s-]?\d){7}|01[1-7](?:[\s-]?\d){7})(?!\d)"
    return sorted({phone_key(m) for m in re.findall(pattern, raw)})


def plural(n: int, one: str, two: str, few: str, many: str) -> str:
    """صيغة العدد العربية: وظيفة واحدة، وظيفتان، 3 وظائف، 11 وظيفة."""
    return one if n == 1 else two if n == 2 else f"{n} {few}" if 3 <= n % 100 <= 10 else f"{n} {many}"


def html_to_text(value: str) -> str:
    if not value:
        return ""
    value = str(value)
    if "&lt;" in value and "<" not in value:
        value = html.unescape(value)
    soup = BeautifulSoup(value, "html.parser")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    for tag in soup.find_all("li"):
        tag.insert(0, "\n• ")
    for tag in soup.find_all(["br", "p", "div", "h1", "h2", "h3", "h4", "h5", "ul", "ol", "tr"]):
        tag.append("\n")
        if tag.name.startswith("h"):
            tag.insert(0, "\n")
    text = clean(soup.get_text())
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n\s*\n*", "\n\n", re.sub(r" *\n *", "\n", text)).strip()


def detect_lang(text: str) -> str:
    arabic = len(re.findall("[\u0621-\u064a]", text or ""))
    latin = len(re.findall("[A-Za-z]", text or ""))
    return "ar" if arabic > latin * 0.6 else "en"
