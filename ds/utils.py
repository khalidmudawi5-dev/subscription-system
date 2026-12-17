"""دوال مساعدة عامة: التواريخ، حالة الاشتراك، أرقام الجوال، نص التذكير."""
import re
from datetime import date, datetime

from ds.settings_store import get_int_setting, get_setting


def safe_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def days_left(end_date):
    d = safe_date(end_date)
    return None if d is None else (d - date.today()).days


def display_state(source_status, end_date):
    """Return one of the three customer-facing states only.

    SourceStatus is kept in the database for compatibility/import history, but the UI
    intentionally exposes only: نشط / قريب الانتهاء / منتهي.
    """
    status = (source_status or "").strip()
    days = days_left(end_date)
    if status in {"منتهي", "محذوف"}:
        return "منتهي", "expired"
    if days is not None:
        if days < 0:
            return "منتهي", "expired"
        if days <= get_int_setting("reminder_days", 15):
            return "قريب الانتهاء", "warning"
    return "نشط", "active"


_AR_MONTHS = ["يناير","فبراير","مارس","أبريل","مايو","يونيو","يوليو","أغسطس","سبتمبر","أكتوبر","نوفمبر","ديسمبر"]


def _with_hijri(text, value):
    """يضيف التاريخ الهجري (أم القرى) تحت الميلادي إن كان الإعداد مفعّلًا."""
    if str(get_setting("show_hijri_dates", "1") or "1") != "1":
        return text
    from markupsafe import Markup, escape
    from ds.hijri import hijri_text
    hijri = hijri_text(value)
    if not hijri:
        return text
    return Markup('{}<small class="hijri-date">{}</small>').format(escape(text), hijri)


def ar_date_filter(value):
    """يعرض أي تاريخ/وقت بأسماء الأشهر العربية بدل الأرقام (19 سبتمبر 2026 بدل 2026-09-19).

    التواريخ بدون وقت (بداية/نهاية الاشتراك، صلاحية العرض...) يظهر تحتها التاريخ الهجري؛
    أوقات الإنشاء والتعديل تبقى ميلادية فقط حتى لا تزدحم الجداول.
    """
    if value in (None, ""):
        return "—"
    if isinstance(value, datetime):
        text = f"{value.day} {_AR_MONTHS[value.month - 1]} {value.year} - {value.strftime('%H:%M')}"
        return text
    if isinstance(value, date):
        return _with_hijri(f"{value.day} {_AR_MONTHS[value.month - 1]} {value.year}", value)
    text = str(value).strip()
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{2}):(\d{2}))?", text)
    if m:
        y, mo, da = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if 1 <= mo <= 12:
            formatted = f"{da} {_AR_MONTHS[mo - 1]} {y}"
            if m.group(4):
                return formatted + f" - {m.group(4)}:{m.group(5)}"
            return _with_hijri(formatted, f"{y:04d}-{mo:02d}-{da:02d}")
    return text or "—"


def normalize_phone(phone):
    if not phone:
        return ""
    digits = "".join(c for c in str(phone) if c.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    country = str(get_setting("default_country_code", "966") or "966").strip().lstrip("+")
    if digits.startswith("05") and len(digits) == 10:
        digits = country + digits[1:]
    return digits


def reminder_text(company, product, end_date, days):
    end_text = safe_date(end_date).isoformat() if safe_date(end_date) else str(end_date or "")
    if days is not None and days < 0:
        return f"السلام عليكم، نود إشعاركم بأن اشتراك {company} في {product} انتهى بتاريخ {end_text}. يسعدنا مساعدتكم في إجراءات التجديد."
    return f"السلام عليكم، نود تذكيركم بأن اشتراك {company} في {product} سينتهي بتاريخ {end_text}. نأمل التواصل معنا لاستكمال إجراءات التجديد. شكرًا لكم."
