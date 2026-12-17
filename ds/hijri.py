"""التاريخ الهجري (تقويم أم القرى) بجانب الميلادي.

يستخدم مكتبة hijridate (تقويم أم القرى الرسمي في المملكة) إن كانت مثبتة، وإلا يرجع
للتقويم الهجري الحسابي (قد يختلف يومًا واحدًا عن أم القرى) حتى لا يتعطل العرض.
"""
from datetime import date, datetime

HIJRI_MONTHS = (
    "محرم", "صفر", "ربيع الأول", "ربيع الآخر", "جمادى الأولى", "جمادى الآخرة",
    "رجب", "شعبان", "رمضان", "شوال", "ذو القعدة", "ذو الحجة",
)

try:  # pragma: no cover - يعتمد على البيئة
    from hijridate import Gregorian as _Gregorian
except Exception:  # pragma: no cover
    _Gregorian = None


def _tabular(d):
    """التحويل الحسابي (الخوارزمية الكويتية) — احتياطي فقط."""
    jd = d.toordinal() + 1721425  # رقم اليوم اليولياني
    l_ = jd - 1948440 + 10632
    n = (l_ - 1) // 10631
    l_ = l_ - 10631 * n + 354
    j = ((10985 - l_) // 5316) * ((50 * l_) // 17719) + (l_ // 5670) * ((43 * l_) // 15238)
    l_ = l_ - ((30 - j) // 15) * ((17719 * j) // 50) - (j // 16) * ((15238 * j) // 43) + 29
    month = (24 * l_) // 709
    day = l_ - (709 * month) // 24
    year = 30 * n + j - 30
    return year, month, day


def to_hijri(value):
    """يرجع (سنة، شهر، يوم) هجري لتاريخ ميلادي، أو None إن لم يكن تاريخًا صالحًا."""
    if isinstance(value, datetime):
        value = value.date()
    elif not isinstance(value, date):
        text = str(value or "").strip()[:10]
        try:
            value = date.fromisoformat(text)
        except ValueError:
            return None
    if _Gregorian is not None:
        try:
            h = _Gregorian(value.year, value.month, value.day).to_hijri()
            return h.year, h.month, h.day
        except (OverflowError, ValueError):
            pass
    return _tabular(value)


def hijri_text(value):
    """نص التاريخ الهجري مثل: 26 جمادى الآخرة 1448هـ (فارغ إن تعذّر التحويل)."""
    parts = to_hijri(value)
    if not parts:
        return ""
    year, month, day = parts
    if not 1 <= month <= 12:
        return ""
    return f"{day} {HIJRI_MONTHS[month - 1]} {year}هـ"
