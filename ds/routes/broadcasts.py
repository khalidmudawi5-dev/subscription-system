"""إشعارات المشتركين (حملات بريد/واتساب)."""
import base64
import csv
import io
import json
import re
import threading
import time
import traceback
from datetime import date, timedelta
from urllib.parse import quote, urlencode

from flask import abort, flash, jsonify, redirect, render_template, request, send_file, url_for
from openpyxl import load_workbook

from db import connect, execute, execute_many, fetchall, fetchone
from ds import secret_box
import notification_service as nsvc
import quote_service as qsvc
from ds.config import BASE_DIR
from ds.security import audit, current_user, login_required, require_permission
from ds.settings_store import DEFAULT_SETTINGS, get_setting
from ds.utils import safe_date
from ds.web import app


BROADCAST_KINDS = {
    "maintenance": {
        "label": "تحديث منظومة رصد إلى إصدار جديد",
        "subject": "منظومة رصد السحابية",
        # ثلاث فقرات: المقدمة (تنتهي بنقطتين فتأتي بعدها "موعد التحديث" وبطاقة الموعد)، ثم الملاحظة (مربع
        # مميّز)، ثم الخاتمة. **نص** يظهر عريضًا. في الواتساب والنص العادي يُكتب الموعد سطورًا.
        "body": "نحيطكم علماً بأنه سيتم تحديث منظومة رصد السحابية إلى إصدار جديد يتضمن تحسينات في الأداء "
                "وتجربة الاستخدام، وذلك ضمن جهودنا المستمرة لتطوير خدماتنا ورفع كفاءتها، وفق الموعد الموضّح أدناه:\n"
                "⏳ ستكون الخدمة غير متاحة طوال فترة التحديث، وبعد اكتماله يمكنكم الدخول إلى المنظومة "
                "باستخدام بيانات الدخول الحالية **دون الحاجة لأي إجراء من طرفكم**.\n"
                "شاكرين لكم حسن تفهمكم وتعاونكم، ونعتذر عن أي إزعاج قد ينتج عن ذلك.",
        # عناصر التصميم الخاصة بهذا النوع (لا تُكتب في خانة النص). highlight: جزء من العنوان يظهر بالأزرق
        "badge": "✨ قريبًا",
        "subtitle": "إصدار جديد",
        "schedule_label": "📅 موعد التحديث:",
    },
    "update": {
        "label": "تحديث مجدول للنظام",
        "subject": "إشعار تحديث نظام {النظام}",
        "body": "نود إعلامكم بأنه سيتم تحديث نظام {النظام} يوم {التاريخ} {الوقت}، "
                "وقد تتوقف الخدمة مؤقتًا خلال فترة التحديث. نعتذر عن أي إزعاج، وشكرًا لتفهمكم.",
    },
    "emergency": {
        "label": "صيانة طارئة / ضغط على النظام",
        "subject": "تنبيه: صيانة طارئة على نظام {النظام}",
        "body": "نود إعلامكم بأن نظام {النظام} يشهد حاليًا ضغطًا مرتفعًا ويخضع لأعمال صيانة طارئة {الوقت}، "
                "وقد تلاحظون بطئًا أو توقفًا مؤقتًا في الخدمة. فريقنا يعمل على استعادة الخدمة بأسرع وقت، "
                "وسنوافيكم فور الانتهاء. نعتذر عن أي إزعاج.",
    },
    "restored": {
        "label": "عودة منظومة رصد للعمل بعد التحديث",
        "subject": "منظومة رصد السحابية",
        # نفس هوية بطاقة التحديث بمحتوى مبسّط: مقدمة ← مربع ملاحظة ← خاتمة، وبدون بطاقة موعد
        "body": "يسعدنا إعلامكم بأنه تم الانتهاء من تحديث منظومة رصد السحابية بنجاح، "
                "وعادت الخدمة للعمل بشكل طبيعي.\n"
                "✅ يمكنكم الدخول الآن باستخدام بيانات الدخول الحالية **دون الحاجة لأي إجراء من طرفكم**.\n"
                "شاكرين لكم حسن تفهمكم وتعاونكم.",
        "badge": "✅ عادت الخدمة",
        "subtitle": "اكتمل التحديث بنجاح",
        "no_schedule": True,
        # زر رابط تحت مربع الملاحظة (وسطر بالرابط في النص العادي)
        "link_label": "مرفق لكم رابط أنظمة رصد السحابية",
        "link_text": "الدخول إلى منظومة رصد",
        "link_url": "https://rassd.sa/home",
    },
    "custom": {
        "label": "رسالة مخصصة — تحديث منظومة رصد السحابية",
        "subject": "إشعار تحديث منظومة رصد السحابية",
        "body": "السلام عليكم ورحمة الله وبركاته،\n"
                "حرصًا منا على تقديم أفضل تجربة لكم، نود إعلامكم بأنه سيتم إجراء تحديثات تحسينية على "
                "منظومة رصد السحابية يوم {التاريخ} {الوقت}، وقد تتوقف بعض الخدمات مؤقتًا خلال فترة التحديث.\n"
                "وسنقوم بإشعاركم فور عودة الخدمة.\n"
                "نعتذر عن أي إزعاج قد يسببه ذلك، ونشكر لكم تفهمكم وثقتكم الدائمة.",
    },
}


BROADCAST_STATES = {"active": "الاشتراكات السارية فقط", "all": "كل المشتركين", "expired": "المنتهية فقط"}


_AR_WEEKDAYS = ["الاثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


_broadcast_running = set()


_broadcast_lock = threading.Lock()


def _ar_time(value):
    try:
        h, m = [int(x) for x in str(value).split(":")[:2]]
    except (TypeError, ValueError):
        return ""
    suffix = "صباحًا" if h < 12 else "مساءً"
    return f"{(h % 12) or 12}:{m:02d} {suffix}"


def _broadcast_date_text(raw):
    d = safe_date(raw)
    if not d:
        return ""
    return f"{_AR_WEEKDAYS[d.weekday()]} {d.day} {qsvc.AR_MONTHS[d.month - 1]} {d.year}"


def _broadcast_time_text(time_from, time_to):
    a, b = _ar_time(time_from), _ar_time(time_to)
    if a and b:
        return f"من الساعة {a} حتى الساعة {b}"
    if a:
        return f"ابتداءً من الساعة {a}"
    return ""


def _clean_time(value):
    m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*", str(value or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return ""
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def _ar_minutes(minutes):
    """مدة بالعربي: 12 ساعة، ساعتان، 3 ساعات، 30 دقيقة، ساعة واحدة و30 دقيقة."""
    if not minutes or minutes <= 0:
        return ""
    h, m = divmod(int(minutes), 60)
    hours = {0: "", 1: "ساعة واحدة", 2: "ساعتان"}.get(h) if h < 3 else (f"{h} ساعات" if h <= 10 else f"{h} ساعة")
    mins = f"{m} دقيقة" if m else ""
    return f"{hours} و{mins}" if hours and mins else (hours or mins)


def _hours_minutes(hours):
    try:
        value = float(str(hours or "").replace("،", ".").strip())
    except ValueError:
        return 0
    return int(round(value * 60)) if 0 < value <= 72 else 0


def _ar_duration(time_from, time_to, hours=None):
    """مدة التوقف بالعربي. من وقت البداية والنهاية إن وُجدا (إذا كانت النهاية قبل البداية
    فالتوقف يمتد لليوم التالي: 10:30 مساءً ← 10:30 صباحًا = 12 ساعة)، وإلا من خانة المدة بالساعات."""
    return _ar_minutes(_duration_minutes(time_from, time_to, hours))


def _duration_minutes(time_from, time_to, hours=None):
    a, b = _clean_time(time_from), _clean_time(time_to)
    if a and b:
        minutes = (int(b[:2]) * 60 + int(b[3:])) - (int(a[:2]) * 60 + int(a[3:]))
        return minutes if minutes > 0 else minutes + 24 * 60
    return _hours_minutes(hours)


def _update_days_text(d, time_from, minutes):
    """يوم التحديث: "الخميس"، أو "من الخميس إلى الجمعة" إذا امتد التحديث لليوم التالي
    (البداية + المدة تتجاوز منتصف الليل). بدون وقت بداية لا يمكن معرفة ذلك فيُكتب يوم البداية."""
    start = _clean_time(time_from)
    if not start or not minutes:
        return _AR_WEEKDAYS[d.weekday()]
    extra_days = (int(start[:2]) * 60 + int(start[3:]) + minutes - 1) // (24 * 60)
    if extra_days < 1:
        return _AR_WEEKDAYS[d.weekday()]
    return f"{_AR_WEEKDAYS[d.weekday()]} – {_AR_WEEKDAYS[(d.weekday() + extra_days) % 7]}"


def _broadcast_start_text(time_from):
    t = _ar_time(_clean_time(time_from))
    return f"من الساعة {t}" if t else ""


def _campaign_details(camp):
    try:
        details = json.loads((camp or {}).get("details") or "{}")
    except (TypeError, ValueError):
        return {}
    return details if isinstance(details, dict) else {}


def _end_date(d, details, minutes):
    """تاريخ نهاية التحديث: من نص "يوم التحديث" إذا ذكر يومين (الخميس – الجمعة ← اليوم التالي)،
    وإلا من وقت البداية + المدة إذا تجاوزت منتصف الليل. بدونهما: نفس يوم البداية."""
    days = details.get("days") or ""
    found = sorted((days.find(name), i) for i, name in enumerate(_AR_WEEKDAYS) if name in days)
    if len(found) >= 2 and found[0][1] == d.weekday():
        return d + timedelta(days=(found[-1][1] - found[0][1]) % 7)
    start = _clean_time(details.get("time_from"))
    if start and minutes:
        return d + timedelta(days=(int(start[:2]) * 60 + int(start[3:]) + minutes - 1) // (24 * 60))
    return d


def _date_range_text(d, end):
    months = qsvc.AR_MONTHS
    if end <= d:
        return f"{d.day} {months[d.month - 1]} {d.year}"
    if (end.month, end.year) == (d.month, d.year):
        return f"{d.day} – {end.day} {months[d.month - 1]} {d.year}"
    if end.year == d.year:
        return f"{d.day} {months[d.month - 1]} – {end.day} {months[end.month - 1]} {d.year}"
    return f"{d.day} {months[d.month - 1]} {d.year} – {end.day} {months[end.month - 1]} {end.year}"


def _broadcast_info(details):
    """خانات بطاقة البريد بالترتيب: يوم التحديث، التاريخ، الوقت، المدة — ما توفر منها فقط."""
    info = []
    d = safe_date(details.get("date"))
    if d:
        minutes = _duration_minutes(details.get("time_from"), details.get("time_to"), details.get("hours"))
        # النص المكتوب في خانة "يوم التحديث" له الأولوية، وإلا يُحسب من التاريخ والوقت والمدة
        info += [("اليوم", details.get("days") or _update_days_text(d, details.get("time_from"), minutes)),
                 ("التاريخ", _date_range_text(d, _end_date(d, details, minutes)))]
    start = _ar_time(_clean_time(details.get("time_from")))
    if start:
        info.append(("من الساعة", start))
    duration = _ar_duration(details.get("time_from"), details.get("time_to"), details.get("hours"))
    if duration:
        info.append(("المدة", duration))
    return info


# شعارا البريد: رصد (يسار الترويسة) وعالم النظم والبرامج (يمينها) — نفس شعار عرض السعر
BROADCAST_LOGOS = {
    "rasd_logo": BASE_DIR / "static" / "img" / "systems" / "rasd-logo.png",
    # شعار عالم النظم المحدَّث (World of Systems & Software) بخلفية شفافة — خاص بالبريد
    "co_logo": BASE_DIR / "static" / "img" / "woss-logo-email.png",
}


def _broadcast_logo(name="rasd_logo"):
    try:
        return BROADCAST_LOGOS[name].read_bytes()
    except (KeyError, OSError):
        return None


def _setting_value(key):
    """قراءة إعداد مباشرة من القاعدة — get_setting يعتمد على flask.g ولا يعمل في thread
    الإرسال بالخلفية."""
    try:
        row = fetchone("SELECT SettingValue AS v FROM dbo.AppSettings WHERE SettingKey=?", (key,))
    except Exception:
        row = None
    return (secret_box.decrypt((row or {}).get("v")) or DEFAULT_SETTINGS.get(key) or "").strip()


def _wa_digits(phone):
    """رقم واتساب لرابط wa.me: أرقام فقط بمفتاح الدولة (05xxxxxxxx ← 9665xxxxxxxx)."""
    digits = "".join(ch for ch in str(phone or "") if ch.isdigit())
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("05") and len(digits) == 10:
        digits = "966" + digits[1:]
    return digits


def _broadcast_contacts():
    """أرقام صندوق "للاستفسار والدعم الفني" من الإعدادات — ما كان فارغًا لا يظهر."""
    contacts = []
    support = _setting_value("broadcast_support_phone")
    if support:
        contacts.append({"label": "الدعم الفني", "value": support,
                         "href": "tel:" + "".join(ch for ch in support if ch.isdigit() or ch == "+"), "color": "#14234f"})
    whatsapp = _setting_value("broadcast_whatsapp")
    if whatsapp and _wa_digits(whatsapp):
        contacts.append({"label": "واتساب", "value": whatsapp, "href": "https://wa.me/" + _wa_digits(whatsapp),
                         "color": "#1f9d55"})
    return contacts


def _broadcast_message(camp, company, product, inline="cid"):
    """رسالة البريد كاملة لمستلم واحد: (subject, text, html, images).
    inline="cid": الصور مضمّنة كمرفقات داخلية (للإرسال). inline="data": داخل الـ HTML نفسه
    (للمعاينة والنسخ إلى Outlook على المتصفح)."""
    values = {"اسم العميل": company or "", "النظام": product or ""}
    subject = _broadcast_fill(camp["subject"], values)
    body = _broadcast_fill(camp["body"], values)
    details = _campaign_details(camp)
    kind = (camp.get("kind") or "").strip()
    extras = BROADCAST_KINDS.get(kind, {})
    contacts = _broadcast_contacts()
    text = _plain_markup(_broadcast_email_body(company or "", _with_schedule(body, details, kind=kind),
                                               greeting=EMAIL_GREETING, signature=False))
    if extras.get("link_url"):
        text += f"\n\n{extras.get('link_label') or 'الرابط'}: {extras['link_url']}"
    if contacts:
        text += "\n\nللاستفسار والدعم الفني: " + " — ".join(f"{c['label']}: {c['value']}" for c in contacts)
    is_rasd = "رصد" in f"{product or ''} {subject}"
    # شعار عالم النظم فقط في الترويسة (شعار رصد حُذف من التصميم بطلب المستخدم — لا يُرفق حتى لا
    # يظهر كمرفق غير مستخدم)
    images = {name: data for name, data in (("co_logo", _broadcast_logo("co_logo")),) if data}
    if inline == "cid":
        img = {cid: f"cid:{cid}" for cid in images}
    else:
        img = {cid: "data:image/png;base64," + base64.b64encode(data).decode("ascii") for cid, data in images.items()}
    sender_name = nsvc._settings().get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"
    # get_template().render بدل render_template: بدون context processors (المستخدم الحالي والجلسة)
    # لأن الإرسال التلقائي يعمل في thread بالخلفية بدون طلب HTTP
    highlight = extras.get("highlight") or ""
    # العنوان ثلاثة أجزاء: قبل الجزء المميّز ← الجزء المميّز (أزرق) ← بعده
    title_main, title_hl, title_after = subject, "", ""
    if highlight and highlight in subject:
        title_main, _sep, title_after = subject.partition(highlight)
        title_hl = highlight
    bold = "font-weight:bold;color:#14234f"
    html = app.jinja_env.get_template("broadcast_email.html").render(
        title=subject, title_main=title_main, title_highlight=title_hl, title_after=title_after,
        badge=extras.get("badge", ""), subtitle=extras.get("subtitle", ""),
        features=extras.get("features") or [], schedule_label=extras.get("schedule_label", ""),
        is_rasd=is_rasd, sender_name=sender_name, greeting=EMAIL_GREETING,
        paragraphs=[_bold_markup(p.strip(), bold) for p in body.split("\n") if p.strip()],
        info=[] if extras.get("no_schedule") else _broadcast_info(details), img=img,
        link_label=extras.get("link_label", ""), link_text=extras.get("link_text", ""),
        link_url=extras.get("link_url", ""),
        co_name=_setting_value("quote_company_name"), co_website=_setting_value("quote_website"), contacts=contacts,
    )
    return subject, text, html, images


def _broadcast_fill(text, values):
    for key, val in values.items():
        text = text.replace("{" + key + "}", val or "")
    # "ولمدة" بدون مدة (لم تُحدد) تُحذف بدل أن تبقى ناقصة: "...2026 ولمدة، ولن..." ← "...2026، ولن..."
    text = re.sub(r"\s*ولمدة\s*(?=[،,.]|$)", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r" +([،,.])", r"\1", text)
    return text.strip()


def _split_emails(raw):
    out = []
    for part in re.split(r"[;,\s]+", str(raw or "")):
        part = part.strip().strip("<>").lower()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", part):
            out.append(part)
    return out


BROADCAST_COUNTRY_CODES = [
    ("966", "السعودية"), ("971", "الإمارات"), ("965", "الكويت"), ("973", "البحرين"), ("974", "قطر"),
    ("968", "عُمان"), ("20", "مصر"), ("249", "السودان"), ("962", "الأردن"), ("964", "العراق"),
    ("963", "سوريا"), ("961", "لبنان"), ("967", "اليمن"), ("970", "فلسطين"), ("212", "المغرب"),
    ("213", "الجزائر"), ("216", "تونس"), ("218", "ليبيا"), ("90", "تركيا"), ("92", "باكستان"),
    ("91", "الهند"), ("880", "بنغلاديش"), ("63", "الفلبين"), ("62", "إندونيسيا"), ("44", "بريطانيا"),
    ("1", "أمريكا / كندا"),
]


def _manual_phones(raw, country_code):
    """أرقام مكتوبة يدويًا (رقم بكل سطر أو مفصولة بفاصلة). الرقم الذي يبدأ بـ + أو 00
    يُعامل كرقم دولي كما هو، وغيره يُضاف له مفتاح الدولة المختار (مع حذف الصفر الأول)."""
    cc = "".join(ch for ch in str(country_code or "966") if ch.isdigit()) or "966"
    out = []
    for part in re.split(r"[\n;,،/]+", str(raw or "")):
        part = part.strip()
        if not part:
            continue
        digits = "".join(ch for ch in part if ch.isdigit())
        if part.startswith("+"):
            pass
        elif digits.startswith("00"):
            digits = digits[2:]
        elif digits.startswith(cc) and len(digits) > len(cc) + 7:
            pass
        else:
            digits = cc + digits.lstrip("0")
        if 9 <= len(digits) <= 15 and digits not in out:
            out.append(digits)
    return out


def _split_phones(raw, cc=None):
    out = []
    cc = cc or get_setting("default_country_code", "966") or "966"
    for part in re.split(r"[;,/]+", str(raw or "")):
        digits = nsvc.normalize_phone(part, cc)
        if len(digits) >= 9:
            out.append(digits)
    return out


def _broadcast_clients(product="", state="active", customer_type="RASD", client_ids=None):
    """يرجع المشتركين المطابقين مع بريدهم وجوالاتهم (العميل + جهات الاتصال)."""
    where = ["c.CustomerType=?"]
    params = [customer_type]
    if product:
        where.append("s.Product=?")
        params.append(product)
    if state == "active":
        where.append("ISNULL(s.SourceStatus,N'') NOT IN (N'منتهي',N'محذوف') AND (s.EndDate IS NULL OR s.EndDate>=?)")
        params.append(date.today())
    elif state == "expired":
        where.append("(ISNULL(s.SourceStatus,N'') IN (N'منتهي',N'محذوف') OR (s.EndDate IS NOT NULL AND s.EndDate<?))")
        params.append(date.today())
    rows = fetchall(f"""
        SELECT c.Id AS id, c.CompanyName AS company_name, c.Email AS email, c.Mobile AS mobile,
               c.AccountOwner AS account_owner, s.Product AS product
        FROM dbo.Clients c INNER JOIN dbo.Subscriptions s ON s.ClientId=c.Id
        WHERE {' AND '.join(where)}
        ORDER BY c.CompanyName
    """, tuple(params))
    wanted = {int(x) for x in client_ids} if client_ids is not None else None
    clients = {}
    for r in rows:
        if wanted is not None and int(r["id"]) not in wanted:
            continue
        c = clients.setdefault(r["id"], {
            "id": r["id"], "company_name": r["company_name"], "account_owner": r["account_owner"],
            "products": [], "emails": _split_emails(r["email"]), "phones": _split_phones(r["mobile"]),
            "contact_emails": [], "contact_phones": [],
        })
        if r["product"] and r["product"] not in c["products"]:
            c["products"].append(r["product"])
    if clients:
        for ct in fetchall("SELECT ClientId AS cid, Email AS email, Mobile AS mobile FROM dbo.ClientContacts"):
            c = clients.get(ct["cid"])
            if not c:
                continue
            for e in _split_emails(ct["email"]):
                if e not in c["emails"] and e not in c["contact_emails"]:
                    c["contact_emails"].append(e)
            for p in _split_phones(ct["mobile"]):
                if p not in c["phones"] and p not in c["contact_phones"]:
                    c["contact_phones"].append(p)
    return list(clients.values())


def _broadcast_product_options():
    try:
        return [r["p"] for r in fetchall(
            "SELECT DISTINCT Product AS p FROM dbo.Subscriptions WHERE Product IS NOT NULL AND Product<>N'' ORDER BY Product")]
    except Exception:
        return []


EMAIL_GREETING = "عملاءنا الأعزاء"


def _broadcast_email_body(company, body, greeting=None, signature=True):
    """النص الكامل (تحية + نص + توقيع). البريد يبدأ بـ "عملاءنا الأعزاء" وبدون توقيع (حسب التصميم
    المعتمد)، والواتساب اليدوي باسم العميل ومع التوقيع."""
    if greeting is None:
        greeting = f"عميلنا العزيز {company}" if company else "عميلنا العزيز"
    text = f"{greeting}،\n\n{body}"
    if signature:
        sender_name = nsvc._settings().get("smtp_sender_name") or "إدارة الحلول الرقمية ونجاح العملاء"
        text += f"\n\nمع خالص التحية،\n{sender_name}"
    return text


def _broadcast_headline(subject):
    """سطر الترويسة تحت "منظومة رصد السحابية": العنوان بدون اسم المنظومة المكرر
    ("صيانة مجدولة لمنظومة رصد السحابية" ← "صيانة مجدولة")."""
    short = re.sub(r"\s*(?:على\s+|في\s+|ل)?منظومة\s+رصد(?:\s+السحابية)?\s*$", "", subject or "").strip()
    return short or subject


def _with_schedule(body, details, inline=False, kind=None):
    """إذا انتهت أول فقرة بنقطتين تُكتب بعدها المزايا وتفاصيل الموعد — للنسخ النصية (الواتساب ونص
    البريد العادي) التي ليس فيها بطاقة. inline: سطر واحد (قوالب واتساب API لا تقبل أسطرًا جديدة)."""
    info = _broadcast_info(details)
    extras = BROADCAST_KINDS.get(kind or "", {})
    paragraphs = body.split("\n")
    if not info or not paragraphs[0].rstrip().endswith(":"):
        return body
    lines = list(extras.get("features") or [])
    if extras.get("schedule_label"):
        lines.append(extras["schedule_label"])
    lines += [f"{k}: {v}" for k, v in info]
    if inline:
        return " ".join([paragraphs[0].rstrip(), "، ".join(lines) + "."] + paragraphs[1:])
    return "\n".join([paragraphs[0]] + lines + paragraphs[1:])


def _bold_markup(text, style):
    """**نص** ← نص عريض في البريد (بعد تهريب HTML)."""
    from markupsafe import Markup, escape
    parts = re.split(r"\*\*(.+?)\*\*", str(text))
    html = "".join(str(escape(p)) if i % 2 == 0 else f'<strong style="{style}">{escape(p)}</strong>'
                   for i, p in enumerate(parts))
    return Markup(html)


def _plain_markup(text, whatsapp=False):
    """**نص** في النسخ النصية: بدون نجوم في البريد، و *نص* (عريض) في الواتساب."""
    return re.sub(r"\*\*(.+?)\*\*", r"*\1*" if whatsapp else r"\1", str(text))


def _broadcast_wa_link(phone, company, body):
    return f"https://wa.me/{phone}?text={quote(_plain_markup(_broadcast_email_body(company, body), whatsapp=True))}"


def _broadcast_worker(campaign_id):
    try:
        camp = fetchone("SELECT Id AS id, Kind AS kind, Subject AS subject, Body AS body, Details AS details "
                        "FROM dbo.BroadcastCampaigns WHERE Id=?", (campaign_id,))
        if not camp:
            return
        cfg = nsvc._settings()
        smtp = nsvc.SmtpSession(cfg)
        pending = fetchall("""
            SELECT Id AS id, ClientId AS client_id, CompanyName AS company, Product AS product,
                   Channel AS channel, Recipient AS recipient
            FROM dbo.BroadcastRecipients WHERE CampaignId=? AND Status=N'pending'
              AND Channel IN (N'email', N'whatsapp') ORDER BY Id
        """, (campaign_id,))
        try:
            for r in pending:
                values = {"اسم العميل": r["company"] or "", "النظام": r["product"] or ""}
                body = _broadcast_fill(camp["body"], values)
                try:
                    if r["channel"] == "email":
                        m_subject, m_text, m_html, m_images = _broadcast_message(camp, r["company"] or "", r["product"] or "")
                        ok, detail = smtp.send(r["recipient"], m_subject, m_text, html=m_html, images=m_images)
                        time.sleep(0.3)
                    else:
                        wa_text = _plain_markup(_with_schedule(body, _campaign_details(camp), inline=True,
                                                               kind=camp.get("kind")), whatsapp=True)
                        ok, detail = nsvc.send_whatsapp_notice(cfg, r["recipient"], r["company"] or "الكريم", wa_text)
                        time.sleep(0.15)
                except Exception as exc:
                    ok, detail = False, f"{type(exc).__name__}: {exc}"
                execute(
                    "UPDATE dbo.BroadcastRecipients SET Status=?, Detail=?, SentAt=SYSDATETIME() WHERE Id=?",
                    ("sent" if ok else "failed", (detail or "")[:2000], r["id"]),
                )
        finally:
            smtp.close()
        _broadcast_refresh_status(campaign_id)
        # ملاحظة في ملف كل عميل وصله الإشعار (مرة واحدة لكل عميل في الحملة)
        try:
            done = fetchall("""
                SELECT ClientId AS cid, MAX(r.CompanyName) AS company, MAX(r.Product) AS product, STUFF((SELECT DISTINCT N'، ' + x.Channel FROM dbo.BroadcastRecipients x
                       WHERE x.CampaignId=r.CampaignId AND x.ClientId=r.ClientId AND x.Status=N'sent'
                       FOR XML PATH('')), 1, 2, N'') AS chans
                FROM dbo.BroadcastRecipients r
                WHERE r.CampaignId=? AND r.Status=N'sent' AND r.ClientId IS NOT NULL
                GROUP BY r.CampaignId, r.ClientId
            """, (campaign_id,))
            notes = [("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)",
                      (d["cid"], None, f"تم إرسال إشعار: {_broadcast_fill(camp['subject'], {'اسم العميل': d.get('company') or '', 'النظام': d.get('product') or ''})} ({(d['chans'] or '').replace('email', 'بريد').replace('whatsapp', 'واتساب')})"))
                     for d in done]
            execute_many(notes)
        except Exception:
            traceback.print_exc()
    except Exception:
        traceback.print_exc()
        try:
            execute("UPDATE dbo.BroadcastCampaigns SET Status=N'توقف بخطأ' WHERE Id=?", (campaign_id,))
        except Exception:
            pass
    finally:
        with _broadcast_lock:
            _broadcast_running.discard(campaign_id)


# قنوات يدوية: لا يرسلها الإرسال التلقائي، المستخدم يرسلها بنفسه ثم يعلّمها "تم"
MANUAL_CHANNELS = ("whatsapp_link", "email_outlook")


def _broadcast_refresh_status(campaign_id):
    """مكتمل لما ما يبقى شي — أو "بانتظار واتساب يدوي" لو باقي محادثات واتساب تُفتح يدويًا."""
    left = fetchone("""
        SELECT SUM(CASE WHEN Status=N'pending' AND Channel=N'whatsapp_link' THEN 1 ELSE 0 END) AS links,
               SUM(CASE WHEN Status IN (N'pending', N'failed') AND Channel=N'email_outlook' THEN 1 ELSE 0 END) AS outlook
        FROM dbo.BroadcastRecipients WHERE CampaignId=?
    """, (campaign_id,)) or {}
    if int(left.get("outlook") or 0):
        execute("UPDATE dbo.BroadcastCampaigns SET Status=N'بانتظار الإرسال من Outlook' WHERE Id=?", (campaign_id,))
    elif int(left.get("links") or 0):
        execute("UPDATE dbo.BroadcastCampaigns SET Status=N'بانتظار واتساب يدوي' WHERE Id=?", (campaign_id,))
    else:
        execute("UPDATE dbo.BroadcastCampaigns SET Status=N'مكتمل', FinishedAt=SYSDATETIME() WHERE Id=?", (campaign_id,))


def _start_broadcast(campaign_id):
    with _broadcast_lock:
        if campaign_id in _broadcast_running:
            return False
        _broadcast_running.add(campaign_id)
    threading.Thread(target=_broadcast_worker, args=(campaign_id,), name=f"DS-Broadcast-{campaign_id}", daemon=True).start()
    return True


def _broadcast_counts(campaign_id):
    row = fetchone("""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN Status=N'sent' THEN 1 ELSE 0 END) AS sent,
               SUM(CASE WHEN Status=N'failed' THEN 1 ELSE 0 END) AS failed,
               SUM(CASE WHEN Status=N'pending' AND Channel NOT IN (N'whatsapp_link', N'email_outlook') THEN 1 ELSE 0 END) AS pending,
               SUM(CASE WHEN Status=N'pending' AND Channel=N'whatsapp_link' THEN 1 ELSE 0 END) AS links,
               SUM(CASE WHEN Status=N'pending' AND Channel=N'email_outlook' THEN 1 ELSE 0 END) AS outlook
        FROM dbo.BroadcastRecipients WHERE CampaignId=?
    """, (campaign_id,)) or {}
    return {k: int(row.get(k) or 0) for k in ("total", "sent", "failed", "pending", "links", "outlook")}


@app.get("/broadcasts")
@login_required
@require_permission("clients.contact")
def broadcasts():
    product = (request.args.get("product") or "").strip()
    state = request.args.get("state") if request.args.get("state") in BROADCAST_STATES else "active"
    customer_type = "ODOO" if request.args.get("customer_type") == "ODOO" else "RASD"
    clients = _broadcast_clients(product, state, customer_type)
    try:
        campaigns = fetchall("""
            SELECT TOP 15 b.Id AS id, b.Kind AS kind, b.Subject AS subject, b.Channels AS channels, b.Status AS status,
                   b.CreatedAt AS created_at, u.Name AS created_by,
                   (SELECT COUNT(*) FROM dbo.BroadcastRecipients r WHERE r.CampaignId=b.Id AND r.Status=N'sent') AS sent,
                   (SELECT COUNT(*) FROM dbo.BroadcastRecipients r WHERE r.CampaignId=b.Id AND r.Status=N'failed') AS failed,
                   (SELECT COUNT(*) FROM dbo.BroadcastRecipients r WHERE r.CampaignId=b.Id) AS total
            FROM dbo.BroadcastCampaigns b LEFT JOIN dbo.Users u ON u.Id=b.CreatedBy
            ORDER BY b.Id DESC
        """)
    except Exception:
        campaigns = []
    return render_template(
        "broadcasts.html", clients=clients, products=_broadcast_product_options(), product=product,
        state=state, states=BROADCAST_STATES, customer_type=customer_type, kinds=BROADCAST_KINDS,
        channels=nsvc.channel_status(), campaigns=campaigns, today=date.today().isoformat(),
        country_codes=BROADCAST_COUNTRY_CODES, default_cc=get_setting("default_country_code", "966") or "966",
    )


def _broadcast_form_texts():
    kind = request.form.get("kind") if request.form.get("kind") in BROADCAST_KINDS else "custom"
    time_from, time_to = request.form.get("time_from"), request.form.get("time_to")
    # المدة بالساعات (افتراضي 12) تُستخدم إذا لم يُحدد وقت النهاية
    hours = (request.form.get("duration_hours") or "").strip()
    values = {
        "التاريخ": _broadcast_date_text(request.form.get("notice_date")),
        "الوقت": _broadcast_time_text(time_from, time_to),
        "البداية": _broadcast_start_text(time_from),
        "المدة": _ar_duration(time_from, time_to, hours),
    }
    subject = _broadcast_fill((request.form.get("subject") or "").strip(), values)[:300]
    body = _broadcast_fill((request.form.get("body") or "").strip(), values)
    # تُحفظ مع الحملة لتظهر في بطاقة البريد (اليوم، التاريخ، الوقت، المدة)
    notice_date = safe_date(request.form.get("notice_date"))
    details = {k: v for k, v in {"date": notice_date.isoformat() if notice_date else "",
                                 "time_from": _clean_time(time_from), "time_to": _clean_time(time_to),
                                 "hours": hours if _hours_minutes(hours) else "",
                                 # نص "يوم التحديث" كما كتبه المستخدم (مثل "من الخميس إلى الجمعة") — يظهر كما هو
                                 "days": (request.form.get("update_days") or "").strip()[:60]}.items() if v}
    return kind, subject, body, details


@app.post("/broadcasts/send")
@login_required
@require_permission("clients.contact")
def broadcasts_send():
    kind, subject, body, details = _broadcast_form_texts()
    product = (request.form.get("product") or "").strip()
    state = request.form.get("state") if request.form.get("state") in BROADCAST_STATES else "active"
    customer_type = "ODOO" if request.form.get("customer_type") == "ODOO" else "RASD"
    wa_mode = request.form.get("wa_mode") if request.form.get("wa_mode") in ("api", "link") else ""
    # البريد: "auto" = إرسال تلقائي (SMTP)، "outlook" = يدوي من Outlook على المتصفح (بدون محاولة SMTP)
    email_mode = "outlook" if request.form.get("email_mode") == "outlook" else "auto"
    email_channel = "email_outlook" if email_mode == "outlook" else "email"
    channels = ([email_channel] if request.form.get("send_email") == "1" else []) + \
               ({"api": ["whatsapp"], "link": ["whatsapp_link"]}.get(wa_mode, []))
    include_contacts = request.form.get("include_contacts") == "1"
    manual_phones = _manual_phones(request.form.get("manual_phones"), request.form.get("country_code"))
    manual_emails = _split_emails(request.form.get("manual_emails"))
    manual_name = (request.form.get("manual_name") or "").strip()[:200]
    manual_product = (request.form.get("manual_product") or "").strip() or product or \
        next(iter(_broadcast_product_options()), "")
    import_rows = _broadcast_form_import_rows(request.form.get("country_code"), manual_product)
    back = url_for("broadcasts", product=product, state=state, customer_type=customer_type)
    try:
        client_ids = [int(x) for x in request.form.getlist("client_ids")]
    except ValueError:
        client_ids = []
    if not subject or not body:
        flash("اكتب عنوان الإشعار ونصه قبل الإرسال.", "error")
        return redirect(back)
    if not channels:
        flash("اختر قناة إرسال واحدة على الأقل (البريد أو واتساب).", "error")
        return redirect(back)
    if not client_ids and not manual_phones and not manual_emails and not import_rows:
        flash("لم يتم تحديد أي مشترك ولا رقم/بريد مباشر.", "error")
        return redirect(back)
    status = nsvc.channel_status()
    not_ready = [("البريد" if c == "email" else "واتساب") + ": ينقص " + "، ".join(status[c]["missing"])
                 for c in channels if c in status and not status[c]["ready"]]
    if not_ready:
        flash("لا يمكن الإرسال قبل إكمال إعدادات القناة — " + " | ".join(not_ready), "error")
        return redirect(back)

    clients = _broadcast_clients(product, state, customer_type, client_ids=client_ids) if client_ids else []
    rows, seen = [], set()
    wa_channel = "whatsapp" if "whatsapp" in channels else ("whatsapp_link" if "whatsapp_link" in channels else "")
    for c in clients:
        prod = product or " و".join(c["products"])
        if email_channel in channels:
            for e in c["emails"] + (c["contact_emails"] if include_contacts else []):
                if ("email", e) not in seen:
                    seen.add(("email", e))
                    rows.append((c["id"], c["company_name"], prod, email_channel, e))
        if wa_channel:
            for p in c["phones"] + (c["contact_phones"] if include_contacts else []):
                if ("wa", p) not in seen:
                    seen.add(("wa", p))
                    rows.append((c["id"], c["company_name"], prod, wa_channel, p))
    # أرقام وإيميلات مكتوبة يدويًا (غير مرتبطة بعميل مسجل)
    if wa_channel:
        for p in manual_phones:
            if ("wa", p) not in seen:
                seen.add(("wa", p))
                rows.append((None, manual_name, manual_product, wa_channel, p))
    if email_channel in channels:
        for e in manual_emails:
            if ("email", e) not in seen:
                seen.add(("email", e))
                rows.append((None, manual_name, manual_product, email_channel, e))
    # قائمة مستوردة من ملف — كل صف باسمه
    for r in import_rows:
        if wa_channel and r["phone"] and ("wa", r["phone"]) not in seen:
            seen.add(("wa", r["phone"]))
            rows.append((None, r["name"], r["product"], wa_channel, r["phone"]))
        if email_channel in channels and r["email"] and ("email", r["email"]) not in seen:
            seen.add(("email", r["email"]))
            rows.append((None, r["name"], r["product"], email_channel, r["email"]))
    if not rows:
        flash("لا يوجد بريد أو جوال صالح للقنوات المختارة (تأكد من الأرقام ومفتاح الدولة).", "error")
        return redirect(back)

    me = current_user()
    with connect() as con:
        cur = con.cursor()
        cur.execute("""
            INSERT INTO dbo.BroadcastCampaigns(Kind,Subject,Body,Channels,ProductFilter,CreatedBy,Details)
            OUTPUT INSERTED.Id VALUES(?,?,?,?,?,?,?)
        """, (kind, subject, body, ",".join(channels), product or None, me["id"] if me else None,
              json.dumps(details, ensure_ascii=False) if details else None))
        campaign_id = int(cur.fetchone()[0])
        cur.fast_executemany = False
        cur.executemany(
            "INSERT INTO dbo.BroadcastRecipients(CampaignId,ClientId,CompanyName,Product,Channel,Recipient) VALUES(?,?,?,?,?,?)",
            [(campaign_id,) + r for r in rows],
        )
        con.commit()
    audit("إرسال إشعار جماعي للمشتركين", "broadcast", campaign_id,
          f"{subject} — {len(clients)} مشترك + {len(manual_phones) + len(manual_emails)} مباشر + {len(import_rows)} من ملف، {len(rows)} رسالة ({','.join(channels)})")
    auto_rows = [r for r in rows if r[3] not in MANUAL_CHANNELS]
    link_rows = [r for r in rows if r[3] == "whatsapp_link"]
    outlook_rows = [r for r in rows if r[3] == "email_outlook"]
    # رقم واحد فقط بواتساب العادي: نفتح المحادثة مباشرة بدون المرور بصفحة الحملة
    if len(rows) == 1 and link_rows:
        cid, company, prod, _ch, phone = link_rows[0]
        execute("UPDATE dbo.BroadcastRecipients SET Status=N'sent', Detail=N'فُتحت محادثة واتساب', SentAt=SYSDATETIME() "
                "WHERE CampaignId=?", (campaign_id,))
        _broadcast_refresh_status(campaign_id)
        wa_text = _with_schedule(_broadcast_fill(body, {"اسم العميل": company or "", "النظام": prod or ""}), details, kind=kind)
        return redirect(_broadcast_wa_link(phone, company or "", wa_text))
    if auto_rows:
        _start_broadcast(campaign_id)
    else:
        _broadcast_refresh_status(campaign_id)
    msg = f"تم تجهيز الإشعار: {len(rows)} رسالة."
    if outlook_rows:
        msg += f" {len(outlook_rows)} بريد جاهز للإرسال من Outlook — من قسم \"إرسال من Outlook\" بالأسفل."
    if link_rows:
        msg += f" منها {len(link_rows)} واتساب يدوي — اضغط \"فتح التالي\" لإرسالها واحدة واحدة."
    flash(msg, "success")
    return redirect(url_for("broadcast_detail", campaign_id=campaign_id))


@app.post("/broadcasts/test")
@login_required
@require_permission("clients.contact")
def broadcasts_test():
    """إرسال تجريبي لبريدك/جوالك للتأكد من الإعدادات وشكل الرسالة قبل الإرسال للمشتركين."""
    _kind, subject, body, details = _broadcast_form_texts()
    product = (request.form.get("product") or "").strip() or "رصد التواجد"
    values = {"اسم العميل": "عميل تجريبي", "النظام": product}
    test_camp = {"kind": _kind, "subject": subject or "رسالة تجريبية", "body": body or "رسالة تجريبية من DS.",
                 "details": json.dumps(details, ensure_ascii=False)}
    subject, body = _broadcast_fill(test_camp["subject"], values), _broadcast_fill(test_camp["body"], values)
    cfg = nsvc._settings()
    results = []
    test_email = (request.form.get("test_email") or "").strip()
    test_phone = (request.form.get("test_phone") or "").strip()
    if not test_email and not test_phone:
        return jsonify(ok=False, results=[{"channel": "—", "ok": False, "detail": "اكتب بريدًا أو جوالًا للتجربة."}])
    if test_email:
        smtp = nsvc.SmtpSession(cfg)
        try:
            m_subject, m_text, m_html, m_images = _broadcast_message(test_camp, "عميل تجريبي", product)
            ok, detail = smtp.send(test_email, "[تجربة] " + m_subject, m_text, html=m_html, images=m_images)
        finally:
            smtp.close()
        results.append({"channel": "البريد", "ok": ok, "detail": detail})
    if test_phone:
        phones = _manual_phones(test_phone, request.form.get("country_code"))
        if request.form.get("wa_mode") == "link":
            return jsonify(ok=True, results=results,
                           wa_link=_broadcast_wa_link(phones[0], "عميل تجريبي", _with_schedule(body, details, kind=_kind)) if phones else "")
        ok, detail = nsvc.send_whatsapp_notice(cfg, phones[0] if phones else "", "عميل تجريبي",
                                               _plain_markup(_with_schedule(body, details, inline=True, kind=_kind), whatsapp=True))
        results.append({"channel": "واتساب", "ok": ok, "detail": detail})
    return jsonify(ok=all(r["ok"] for r in results), results=results)


# ===== استيراد قائمة مستلمين من ملف Excel (اسم + جوال + بريد) =====
BROADCAST_IMPORT_MAX_ROWS = 5000


_IMPORT_HEADERS = {
    "name": ("اسم العميل", "الاسم", "العميل", "اسم", "name", "customer", "client", "company"),
    "phone": ("رقم الجوال", "الجوال", "جوال", "رقم", "الهاتف", "واتساب", "phone", "mobile", "whatsapp"),
    "email": ("البريد الإلكتروني", "البريد", "الإيميل", "ايميل", "إيميل", "email", "e-mail", "mail"),
    "product": ("النظام", "المنتج", "product", "system"),
}


_IMPORT_SAMPLE_ROWS = {("مؤسسة المثال التجارية", "0501234567"), ("شركة النموذج", "+971501234567")}


def _import_cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _import_header_map(row):
    found = {}
    for idx, cell in enumerate(row):
        txt = _import_cell(cell).lower().replace("(اختياري)", "").strip()
        if not txt:
            continue
        for key, words in _IMPORT_HEADERS.items():
            if key not in found and any(txt == w.lower() or txt.startswith(w.lower()) for w in words):
                found[key] = idx
                break
    return found if ("phone" in found or "email" in found) else None


def _broadcast_import_rows(file_storage):
    """يقرأ ملف xlsx أو csv ويرجع صفوف {name, phone, email, product}."""
    name = (file_storage.filename or "").lower()
    data = file_storage.read()
    if name.endswith(".csv"):
        text = None
        for enc in ("utf-8-sig", "cp1256", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        raw_rows = list(csv.reader(io.StringIO(text or "")))
    elif name.endswith((".xlsx", ".xlsm")):
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        raw_rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
    else:
        raise ValueError("صيغة الملف غير مدعومة — استخدم ملف Excel (xlsx) أو CSV.")
    header, start = None, 0
    for i, r in enumerate(raw_rows[:10]):
        header = _import_header_map(r)
        if header:
            start = i + 1
            break
    if not header:
        header = {"name": 0, "phone": 1, "email": 2, "product": 3}
    out = []
    for r in raw_rows[start:]:
        get = lambda k: _import_cell(r[header[k]]) if k in header and header[k] < len(r) else ""
        item = {"name": get("name")[:200], "phone": get("phone")[:40], "email": get("email")[:200], "product": get("product")[:200]}
        if not (item["phone"] or item["email"]):
            continue
        if (item["name"], item["phone"]) in _IMPORT_SAMPLE_ROWS:   # الصفوف التجريبية في القالب
            continue
        out.append(item)
        if len(out) >= BROADCAST_IMPORT_MAX_ROWS:
            break
    return out


@app.get("/broadcasts/import-template.xlsx")
@login_required
@require_permission("clients.contact")
def broadcasts_import_template():
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "المستلمون"
    ws.sheet_view.rightToLeft = True
    heads = ["اسم العميل", "رقم الجوال", "البريد الإلكتروني", "النظام (اختياري)"]
    widths = [34, 20, 34, 22]
    thin = Side(style="thin", color="D5DCE6")
    for i, (h, w) in enumerate(zip(heads, widths), start=1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF", size=12)
        c.fill = PatternFill("solid", fgColor="2F5FDB")
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = Border(top=thin, bottom=thin, left=thin, right=thin)
        ws.column_dimensions[c.column_letter].width = w
    ws.row_dimensions[1].height = 26
    samples = [("مؤسسة المثال التجارية", "0501234567", "info@example.com", ""),
               ("شركة النموذج", "+971501234567", "", "رصد التواجد")]
    for r, row in enumerate(samples, start=2):
        for col, v in enumerate(row, start=1):
            c = ws.cell(row=r, column=col, value=v)
            c.font = Font(color="8A94A6", italic=True)
    for r in range(2, 1002):
        ws.cell(row=r, column=2).number_format = "@"   # الجوال نص عشان ما يضيع الصفر الأول
    products = [p for p in _broadcast_product_options() if p][:40]
    if products:
        lists = wb.create_sheet("قوائم")
        for i, p in enumerate(products, start=1):
            lists.cell(row=i, column=1, value=p)
        lists.sheet_state = "hidden"
        dv = DataValidation(type="list", formula1=f"'قوائم'!$A$1:$A${len(products)}", allow_blank=True)
        ws.add_data_validation(dv)
        dv.add("D2:D1001")
    ws.freeze_panes = "A2"
    help_ws = wb.create_sheet("طريقة التعبئة")
    help_ws.sheet_view.rightToLeft = True
    help_ws.column_dimensions["A"].width = 95
    tips = ["طريقة تعبئة قالب المستلمين",
            "1) اكتب كل عميل في صف مستقل في ورقة «المستلمون». الصفان الرماديان أمثلة ويتم تجاهلهما تلقائيًا (تقدر تمسحهما).",
            "2) اسم العميل: يظهر في الرسالة بعد «عميلنا العزيز».",
            "3) رقم الجوال: مثل 0501234567 ويُضاف له مفتاح الدولة المختار في الصفحة، أو اكتبه دوليًا مثل +971501234567.",
            "4) البريد الإلكتروني: اختياري. لازم يكون فيه جوال أو بريد على الأقل في كل صف.",
            "5) النظام: اختياري — إذا تركته فاضي يُستخدم «النظام في الرسالة» المختار في الصفحة.",
            "6) لا تغيّر عناوين الأعمدة. الحد الأقصى 5000 صف في الملف."]
    for i, t in enumerate(tips, start=1):
        c = help_ws.cell(row=i, column=1, value=t)
        c.alignment = Alignment(wrap_text=True, vertical="center")
        if i == 1:
            c.font = Font(bold=True, size=14, color="2F5FDB")
    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return send_file(out, as_attachment=True, download_name="DS_Broadcast_Recipients_Template.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/broadcasts/import")
@login_required
@require_permission("clients.contact")
def broadcasts_import():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify(ok=False, error="اختر ملفًا أولاً."), 400
    try:
        rows = _broadcast_import_rows(f)
    except ValueError as e:
        return jsonify(ok=False, error=str(e)), 400
    except Exception:
        app.logger.exception("broadcast import failed")
        return jsonify(ok=False, error="تعذّرت قراءة الملف. تأكد إنه ملف Excel سليم أو استخدم القالب."), 400
    if not rows:
        return jsonify(ok=False, error="ما لقيت أي صف فيه جوال أو بريد. تأكد من تعبئة القالب."), 400
    return jsonify(ok=True, rows=rows, truncated=len(rows) >= BROADCAST_IMPORT_MAX_ROWS)


def _broadcast_form_import_rows(country_code, default_product):
    """صفوف الملف المستورد كما أرسلتها الصفحة (JSON): كل صف له اسمه وجواله وبريده."""
    import json
    try:
        data = json.loads(request.form.get("import_rows") or "[]")
    except ValueError:
        return []
    out = []
    for r in data[:BROADCAST_IMPORT_MAX_ROWS] if isinstance(data, list) else []:
        if not isinstance(r, dict):
            continue
        phones = _manual_phones(str(r.get("phone") or ""), country_code)
        emails = _split_emails(str(r.get("email") or ""))
        if not phones and not emails:
            continue
        out.append({"name": str(r.get("name") or "").strip()[:200],
                    "product": str(r.get("product") or "").strip()[:200] or default_product,
                    "phone": phones[0] if phones else "", "email": emails[0] if emails else ""})
    return out


# ---------------------------------------------------------------------------
# الإرسال اليدوي من Outlook (بديل عند تعطل SMTP): رسالة واحدة لكل نظام، والعملاء في
# نسخة مخفية (Bcc) فلا يرى أحد إيميلات الآخرين. المستخدم يحمّل الرسالة جاهزة (.eml)
# أو ينسخ الإيميلات/الموضوع/النص، يرسلها من Outlook، ثم يعلّمها "تم الإرسال" هنا.
# ---------------------------------------------------------------------------
OUTLOOK_BCC_BATCH = 100  # Microsoft 365 يقبل حتى 500 مستلم للرسالة؛ 100 أسلم من حظر الإرسال
OUTLOOK_SENT_DETAIL = "أُرسل يدويًا من Outlook (نسخة مخفية Bcc)"


def _parse_ids(raw):
    ids = set()
    for part in str(raw or "").split(",")[:5000]:
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


def _outlook_recipients(campaign_id, ids=None):
    """رسائل البريد التي لم تصل بعد (فاشلة أو بالانتظار) في الحملة."""
    rows = fetchall("""
        SELECT Id AS id, ClientId AS client_id, CompanyName AS company, Product AS product, Recipient AS recipient
        FROM dbo.BroadcastRecipients
        WHERE CampaignId=? AND Channel IN (N'email', N'email_outlook') AND Status IN (N'failed', N'pending')
        ORDER BY Product, Id
    """, (campaign_id,))
    if ids is not None:
        rows = [r for r in rows if r["id"] in ids]
    return rows


def _outlook_batches(camp, rows):
    """مجموعة لكل نظام (لأن {النظام} يختلف في النص)، مقسّمة إلى رسائل من 100 مستلم.
    {اسم العميل} يُترك فارغًا لأن الرسالة واحدة للجميع، والتحية تصير "عميلنا العزيز"."""
    groups = {}
    for r in rows:
        groups.setdefault((r.get("product") or "").strip(), []).append(r)
    batches = []
    for product, items in groups.items():
        # رسالة واحدة للجميع: بدون اسم عميل، والتحية "عميلنا العزيز"
        subject, body, html, _images = _broadcast_message(camp, "", product, inline="data")
        # للنسخ إلى Outlook: محتوى <body> فقط (بدون <title> و <head>)
        found = re.search(r"<body[^>]*>(.*)</body>", html, re.S)
        html = found.group(1).strip() if found else html
        # نفس الإيميل لأكثر من اشتراك في نفس النظام يستلم الرسالة مرة واحدة فقط،
        # وكل صفوفه تُعلَّم "تم الإرسال" معًا
        ids_by_email = {}
        for r in items:
            address = (r.get("recipient") or "").strip()
            if address:
                ids_by_email.setdefault(address.lower(), (address, []))[1].append(r["id"])
        unique = list(ids_by_email.values())
        for start in range(0, len(unique), OUTLOOK_BCC_BATCH):
            chunk = unique[start:start + OUTLOOK_BCC_BATCH]
            emails = [address for address, _ in chunk]
            batches.append({"product": product, "emails": emails,
                            "ids": [i for _, ids in chunk for i in ids], "subject": subject, "body": body,
                            "html": html, **_compose_links(_outlook_sender(), emails, subject, body)})
    return batches


# رابط mailto أطول من هذا قد يُقطع في Windows/Outlook (النص العربي يتضاعف عند الترميز)
MAILTO_MAX_LENGTH = 2000
# صيغة الرابط التي تفتح رسالة جديدة فعلًا (جُرّبت: to/subject/body تُعبّأ، و bcc يتجاهله Outlook
# على المتصفح — لذلك زر الفتح ينسخ الإيميلات للحافظة ليلصقها المستخدم في Bcc)
OWA_COMPOSE_URL = "https://outlook.office.com/mail/0/deeplink/compose"


def _outlook_sender():
    cfg = nsvc._settings()
    return (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or (current_user() or {}).get("email") or "").strip()


def _compose_links(sender, emails, subject, body):
    """روابط تفتح نافذة رسالة جديدة جاهزة: Outlook على المتصفح (الحساب المسجّل فيه)،
    و mailto لبرنامج البريد الافتراضي على الجهاز (Outlook الجديد). العملاء في Bcc دائمًا."""
    text = body.replace("\r\n", "\n").replace("\n", "\r\n")
    # بدون نص في رابط المتصفح: الرسالة المصمَّمة تُلصق في نص الرسالة (زر "نسخ الرسالة بالتصميم")
    owa = OWA_COMPOSE_URL + "?" + urlencode(
        {"to": sender, "bcc": ",".join(emails), "subject": subject}, quote_via=quote)
    mailto = ("mailto:" + quote(sender, safe="@") + "?bcc=" + ",".join(quote(e, safe="@") for e in emails)
              + "&subject=" + quote(subject, safe="") + "&body=" + quote(text, safe=""))
    return {"owa_url": owa, "mailto_url": mailto if len(mailto) <= MAILTO_MAX_LENGTH else ""}


def _campaign_or_404(campaign_id):
    camp = fetchone("SELECT Id AS id, Kind AS kind, Subject AS subject, Body AS body, Details AS details "
                    "FROM dbo.BroadcastCampaigns WHERE Id=?", (campaign_id,))
    if not camp:
        abort(404)
    return camp


@app.get("/broadcasts/<int:campaign_id>/outlook.eml")
@login_required
@require_permission("clients.contact")
def broadcast_outlook_eml(campaign_id):
    """رسالة غير مُرسلة (X-Unsent) تفتح في Outlook جاهزة: To = بريد المرسل، Bcc = العملاء."""
    from email.message import EmailMessage
    camp = _campaign_or_404(campaign_id)
    batches = _outlook_batches(camp, _outlook_recipients(campaign_id, _parse_ids(request.args.get("ids"))))
    if len(batches) != 1 or not batches[0]["emails"]:
        abort(404)
    batch = batches[0]
    cfg = nsvc._settings()
    sender = (cfg.get("smtp_sender_email") or cfg.get("smtp_username") or (current_user() or {}).get("email") or "").strip()
    msg = EmailMessage()
    msg["X-Unsent"] = "1"  # Outlook يفتحها كرسالة جديدة قابلة للتعديل والإرسال
    if sender:
        msg["To"] = sender
    msg["Bcc"] = ", ".join(batch["emails"])
    msg["Subject"] = batch["subject"]
    msg.set_content(batch["body"])
    nsvc.polish_message(msg, cfg, batch["body"], html=batch["html"])
    return send_file(io.BytesIO(msg.as_bytes()), mimetype="message/rfc822", as_attachment=True,
                     download_name=f"DS_broadcast_{campaign_id}_{len(batch['emails'])}.eml")


@app.get("/broadcasts/<int:campaign_id>/email-preview")
@login_required
@require_permission("clients.contact")
def broadcast_email_preview(campaign_id):
    """معاينة رسالة البريد المصمَّمة كما تصل للعميل (لأول مستلم، أو للنظام المحدد)."""
    camp = _campaign_or_404(campaign_id)
    row = fetchone("SELECT TOP 1 CompanyName AS company, Product AS product FROM dbo.BroadcastRecipients "
                   "WHERE CampaignId=? AND Channel IN (N'email', N'email_outlook') ORDER BY Id", (campaign_id,)) or {}
    product = (request.args.get("product") or row.get("product") or "").strip()
    _subject, _text, html, _images = _broadcast_message(camp, row.get("company") or "", product, inline="data")
    return html


@app.post("/broadcasts/<int:campaign_id>/outlook/mark-sent")
@login_required
@require_permission("clients.contact")
def broadcast_outlook_mark_sent(campaign_id):
    camp = _campaign_or_404(campaign_id)
    rows = _outlook_recipients(campaign_id, _parse_ids(request.form.get("ids")))
    if not rows:
        flash("لا توجد رسائل بانتظار التعليم كمُرسَلة.", "info")
        return redirect(url_for("broadcast_detail", campaign_id=campaign_id))
    statements = [(
        "UPDATE dbo.BroadcastRecipients SET Status=N'sent', Detail=?, SentAt=SYSDATETIME() "
        "WHERE Id=? AND CampaignId=? AND Channel IN (N'email', N'email_outlook') AND Status IN (N'failed', N'pending')",
        (OUTLOOK_SENT_DETAIL, r["id"], campaign_id)) for r in rows]
    # ملاحظة في ملف كل عميل (مثل الإرسال التلقائي)
    noted = set()
    for r in rows:
        if r.get("client_id") and r["client_id"] not in noted:
            noted.add(r["client_id"])
            subject = _broadcast_fill(camp["subject"], {"اسم العميل": r.get("company") or "", "النظام": r.get("product") or ""})
            statements.append(("INSERT INTO dbo.ClientNotes(ClientId,UserId,Body) VALUES(?,?,?)",
                               (r["client_id"], (current_user() or {}).get("id"), f"تم إرسال إشعار: {subject} (بريد — من Outlook)")))
    execute_many(statements)
    if not _broadcast_counts(campaign_id)["pending"]:
        _broadcast_refresh_status(campaign_id)  # "مكتمل" لما ما يبقى شي، أو "بانتظار Outlook" للدفعات الباقية
    audit("إرسال إشعار جماعي يدويًا من Outlook", "broadcast", campaign_id, f"{len(rows)} مستلم")
    flash(f"تم تعليم {len(rows)} مستلم كمُرسَل من Outlook.", "success")
    return redirect(url_for("broadcast_detail", campaign_id=campaign_id))


@app.get("/broadcasts/<int:campaign_id>")
@login_required
@require_permission("clients.contact")
def broadcast_detail(campaign_id):
    camp = fetchone("""
        SELECT b.Id AS id, b.Kind AS kind, b.Subject AS subject, b.Body AS body, b.Channels AS channels,
               b.Status AS status, b.CreatedAt AS created_at, b.FinishedAt AS finished_at, u.Name AS created_by,
               b.Details AS details
        FROM dbo.BroadcastCampaigns b LEFT JOIN dbo.Users u ON u.Id=b.CreatedBy WHERE b.Id=?
    """, (campaign_id,))
    if not camp:
        abort(404)
    recipients = fetchall("""
        SELECT Id AS id, ClientId AS client_id, CompanyName AS company, Product AS product, Channel AS channel,
               Recipient AS recipient, Status AS status, Detail AS detail, SentAt AS sent_at
        FROM dbo.BroadcastRecipients WHERE CampaignId=? ORDER BY CASE Status WHEN N'failed' THEN 0 WHEN N'pending' THEN 1 ELSE 2 END, Id
    """, (campaign_id,))
    for r in recipients:
        if r["channel"] == "whatsapp_link":
            text = _broadcast_fill(camp["body"], {"اسم العميل": r["company"] or "", "النظام": r["product"] or ""})
            r["wa_link"] = _broadcast_wa_link(r["recipient"], r["company"] or "",
                                              _with_schedule(text, _campaign_details(camp), kind=camp.get("kind")))
    with _broadcast_lock:
        running = campaign_id in _broadcast_running
    # أثناء الإرسال التلقائي لا نعرض خيار Outlook حتى لا تصل الرسالة للعميل مرتين
    outlook_batches = [] if running else _outlook_batches(camp, _outlook_recipients(campaign_id))
    return render_template("broadcast_detail.html", camp=camp, recipients=recipients,
                           counts=_broadcast_counts(campaign_id), running=running, kinds=BROADCAST_KINDS,
                           outlook_batches=outlook_batches)


@app.get("/broadcasts/<int:campaign_id>/status")
@login_required
@require_permission("clients.contact")
def broadcast_status(campaign_id):
    with _broadcast_lock:
        running = campaign_id in _broadcast_running
    return jsonify(running=running, **_broadcast_counts(campaign_id))


@app.post("/broadcasts/recipient/<int:recipient_id>/mark-sent")
@login_required
@require_permission("clients.contact")
def broadcast_mark_sent(recipient_id):
    """واتساب يدوي: يُعلَّم المستلم كمُرسَل لما يفتح المستخدم المحادثة."""
    row = fetchone("SELECT CampaignId AS cid, ClientId AS client_id FROM dbo.BroadcastRecipients WHERE Id=? AND Channel=N'whatsapp_link'",
                   (recipient_id,))
    if not row:
        return jsonify(ok=False), 404
    execute("UPDATE dbo.BroadcastRecipients SET Status=N'sent', Detail=N'فُتحت محادثة واتساب', SentAt=SYSDATETIME() WHERE Id=?",
            (recipient_id,))
    _broadcast_refresh_status(row["cid"])
    return jsonify(ok=True, **_broadcast_counts(row["cid"]))


@app.post("/broadcasts/<int:campaign_id>/retry")
@login_required
@require_permission("clients.contact")
def broadcast_retry(campaign_id):
    """يعيد إرسال الرسائل الفاشلة فقط (والمعلّقة لو توقف السيرفر أثناء الإرسال)."""
    if not fetchone("SELECT Id AS id FROM dbo.BroadcastCampaigns WHERE Id=?", (campaign_id,)):
        abort(404)
    n = execute("UPDATE dbo.BroadcastRecipients SET Status=N'pending', Detail=NULL WHERE CampaignId=? AND Status=N'failed'", (campaign_id,))
    execute("UPDATE dbo.BroadcastCampaigns SET Status=N'قيد الإرسال', FinishedAt=NULL WHERE Id=?", (campaign_id,))
    started = _start_broadcast(campaign_id)
    audit("إعادة إرسال إشعار جماعي", "broadcast", campaign_id, f"{n} رسالة فاشلة")
    flash("بدأت إعادة الإرسال." if started else "الإرسال يعمل حاليًا لهذه الحملة.", "success")
    return redirect(url_for("broadcast_detail", campaign_id=campaign_id))
