"""بريد إشعارات المشتركين المصمَّم (بطاقة منظومة رصد): المدة، بطاقة التفاصيل، الشعار المضمّن."""
import importlib.util
import json
import sys
import types
from email import message_from_bytes, policy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CAMP = {"subject": "إشعار بأعمال صيانة وتحديث منظومة رصد",
        "body": "نود إشعاركم بأعمال صيانة وتحديث على منظومة رصد. شاكرين تفهمكم.",
        "details": json.dumps({"date": "2026-11-12", "time_from": "22:30", "time_to": "10:30"})}


@pytest.fixture
def mod(app_module, monkeypatch):
    m = sys.modules["ds.routes.broadcasts"]
    monkeypatch.setattr(m, "nsvc", types.SimpleNamespace(_settings=lambda: {"smtp_sender_name": "إدارة الحلول الرقمية"}))
    return m


@pytest.mark.parametrize("start, end, expected", [
    ("22:30", "10:30", "12 ساعة"),         # يمتد لليوم التالي (مثال التصميم)
    ("09:00", "10:00", "ساعة واحدة"),
    ("09:00", "11:00", "ساعتان"),
    ("08:00", "13:30", "5 ساعات و30 دقيقة"),
    ("10:00", "10:45", "45 دقيقة"),
    ("10:00", "", ""),
    ("25:00", "10:00", ""),
])
def test_duration(mod, start, end, expected):
    assert mod._ar_duration(start, end) == expected


def test_info_box_matches_design(mod):
    assert mod._broadcast_info(json.loads(CAMP["details"])) == [
        ("اليوم", "الخميس – الجمعة"), ("التاريخ", "12 – 13 نوفمبر 2026"), ("من الساعة", "10:30 مساءً"), ("المدة", "12 ساعة")]
    assert mod._broadcast_info({}) == []


def test_designed_message_has_logo_card_and_no_support_button(mod):
    with mod.app.app_context():
        subject, text, html, images = mod._broadcast_message(CAMP, "شركة المثال", "رصد التواجد")
    assert subject == CAMP["subject"]
    assert text.startswith("عملاءنا الأعزاء،")
    assert 'src="cid:co_logo"' in html and images["co_logo"][:8] == b"\x89PNG\r\n\x1a\n"
    for part in ("منظومة رصد", "الخميس", "12 – 13 نوفمبر 2026", "10:30 مساءً", "12 ساعة", "عملاءنا الأعزاء"):
        assert part in html
    assert "تواصل مع الدعم" not in html


def test_non_rasd_product_has_no_rasd_logo(mod):
    camp = dict(CAMP, subject="إشعار تحديث نظام {النظام}", body="تحديث {النظام}.")
    with mod.app.app_context():
        _s, _t, html, images = mod._broadcast_message(camp, "", "أودو")
    assert "rasd_logo" not in images and "cid:rasd_logo" not in html and "أودو" in html
    assert "co_logo" in images and 'src="cid:co_logo"' in html  # شعار عالم النظم دائمًا


def test_header_has_both_logos_and_cloud_title(mod):
    with mod.app.app_context():
        _s, _t, html, images = mod._broadcast_message(CAMP, "", "رصد التواجد")
    assert set(images) == {"co_logo"}  # شعار رصد حُذف من التصميم ولا يُرفق
    # الترويسة: شعار عالم النظم وحده، ثم العنوان
    assert "rasd_logo" not in html
    body_at = html.index("<body")
    assert html.index("cid:co_logo") < html.index(CAMP["subject"], body_at)
    assert "border-radius:16px" in html  # زوايا البطاقة دائرية


def test_duration_from_hours_when_no_end_time(mod):
    assert mod._ar_duration("", "", "12") == "12 ساعة"
    assert mod._ar_duration("22:00", "", "1.5") == "ساعة واحدة و30 دقيقة"
    assert mod._ar_duration("22:30", "10:30", "3") == "12 ساعة"   # وقت النهاية له الأولوية
    assert mod._ar_duration("", "", "abc") == "" and mod._ar_duration("", "", "100") == ""
    info = mod._broadcast_info({"date": "2026-11-10", "hours": "12"})
    assert info == [("اليوم", "الثلاثاء"), ("التاريخ", "10 نوفمبر 2026"), ("المدة", "12 ساعة")]


def test_dangling_duration_phrase_is_removed(mod):
    text = "يوم الثلاثاء 10 نوفمبر 2026 {البداية} ولمدة {المدة}، ولن تتوفر الخدمة."
    assert mod._broadcast_fill(text, {"البداية": "", "المدة": ""}) == "يوم الثلاثاء 10 نوفمبر 2026، ولن تتوفر الخدمة."
    assert mod._broadcast_fill(text, {"البداية": "", "المدة": "12 ساعة"}) == \
        "يوم الثلاثاء 10 نوفمبر 2026 ولمدة 12 ساعة، ولن تتوفر الخدمة."


def test_preview_uses_inline_data_image(mod):
    with mod.app.app_context():
        _s, _t, html, images = mod._broadcast_message(CAMP, "", "رصد التواجد", inline="data")
    assert 'src="data:image/png;base64,' in html


@pytest.fixture
def real_nsvc(monkeypatch):
    fake_db = types.ModuleType("db")
    for name in ("fetchone", "fetchall", "execute", "connect"):
        setattr(fake_db, name, lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "db", fake_db)
    spec = importlib.util.spec_from_file_location("ns_real_design", ROOT / "notification_service.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_smtp_send_embeds_logo_inside_html(real_nsvc):
    sent = []
    session = real_nsvc.SmtpSession({"smtp_host": "smtp.example.com", "smtp_sender_email": "ds@example.com"})
    session.smtp = types.SimpleNamespace(send_message=lambda msg: sent.append(msg.as_bytes()))
    ok, _ = session.send("c@example.com", "موضوع", "نص", html='<img src="cid:rasd_logo">', images={"rasd_logo": b"\x89PNGdata"})
    assert ok
    msg = message_from_bytes(sent[0], policy=policy.default)
    types_ = [p.get_content_type() for p in msg.walk()]
    assert types_ == ["multipart/alternative", "text/plain", "multipart/related", "text/html", "image/png"]
    img = [p for p in msg.walk() if p.get_content_type() == "image/png"][0]
    assert img["Content-ID"] == "<rasd_logo>" and img.get_content_disposition() == "inline"


def test_worker_sends_designed_email(app_module, monkeypatch):
    mod = sys.modules["ds.routes.broadcasts"]
    sent, updates = [], []

    class FakeSmtp:
        def __init__(self, cfg):
            pass

        def send(self, recipient, subject, text, html=None, images=None):
            sent.append((recipient, subject, html, images))
            return True, "ok"

        def close(self):
            pass

    monkeypatch.setattr(mod, "nsvc", types.SimpleNamespace(_settings=lambda: {}, SmtpSession=FakeSmtp))
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(mod, "fetchone", lambda sql, p=(): dict(CAMP, id=7) if "BroadcastCampaigns" in sql else {})
    monkeypatch.setattr(mod, "fetchall", lambda sql, p=(): [
        {"id": 1, "client_id": None, "company": "شركة 1", "product": "رصد التواجد", "channel": "email", "recipient": "c1@x.com"}
    ] if "Status=N'pending'" in sql else [])
    monkeypatch.setattr(mod, "execute", lambda sql, p=(): updates.append(p))
    monkeypatch.setattr(mod, "execute_many", lambda s: None)
    mod._broadcast_running.add(7)
    mod._broadcast_worker(7)  # يعمل خارج أي طلب، كما في thread الإرسال
    assert sent and sent[0][0] == "c1@x.com" and "cid:co_logo" in sent[0][2] and "12 ساعة" in sent[0][2]
    assert updates[0][0] == "sent"


def test_tajawal_font_with_outlook_fallback(mod):
    with mod.app.app_context():
        _s, _t, html, _i = mod._broadcast_message(CAMP, "", "رصد التواجد")
    assert "fonts.googleapis.com/css2?family=Tajawal" in html
    assert "font-family:Tajawal,Tahoma,Arial,sans-serif" in html
    assert "<!--[if mso]>" in html  # Outlook على ويندوز يرجع لـ Segoe UI بدل Times New Roman


def test_styles_survive_outlook_web_paste(mod):
    """منظّف اللصق في Outlook على المتصفح كان يحذف كل ما بعد تعريف خط فيه علامات اقتباس أو
    خصائص mso — فطلعت النصوص سوداء وصغيرة. الآن: لا اقتباس ولا mso داخل style، وكل نص في span
    فيه لونه وحجمه قبل الخط."""
    import re
    with mod.app.app_context():
        _s, _t, html, _i = mod._broadcast_message(CAMP, "شركة المثال", "رصد التواجد")
    styles = re.findall(r'style="([^"]*)"', html)
    assert styles and not [s for s in styles if "'" in s or "&#39;" in s or "mso-" in s]
    for text, color in ((CAMP["subject"], "#14234f"), ("12 – 13 نوفمبر 2026", "#1f2937"),
                        ("10:30 مساءً", "#2a5bd7"), ("عملاءنا الأعزاء", "#14234f")):
        span = re.search(r'<span style="([^"]*)">' + re.escape(text) + "</span>", html)
        assert span, text
        assert span.group(1).startswith(f"color:{color};font-size:") and span.group(1).endswith("sans-serif"), span.group(1)


def test_launch_header_badge_title_subtitle(mod):
    import re
    kind = mod.BROADCAST_KINDS["maintenance"]
    camp = dict(CAMP, kind="maintenance", subject=kind["subject"], body=kind["body"])
    with mod.app.app_context():
        subject, _t, html, _i = mod._broadcast_message(camp, "", "رصد التواجد")
    assert subject == "منظومة رصد السحابية"  # عنوان البريد في صندوق الوارد
    # العنوان كحلي بحجم 28، و"إصدار جديد" سطر فرعي تحته
    main = re.search(r'<span style="([^"]*)">منظومة رصد السحابية</span>', html).group(1)
    assert main.startswith("color:#14234f;font-size:28px")
    order = ["✨ قريبًا", ">منظومة رصد السحابية<", ">إصدار جديد<", "عملاءنا الأعزاء"]
    assert "صيانة مجدولة" not in html
    positions = [html.index(part, html.index("<body")) for part in order]
    assert positions == sorted(positions)
    assert "إشعار رسمي للمشتركين" not in html


def test_no_signature_in_email(mod):
    with mod.app.app_context():
        _s, text, html, _i = mod._broadcast_message(CAMP, "", "رصد التواجد")
    for part in ("مع خالص التحية", "إدارة الحلول الرقمية ونجاح العملاء"):
        assert part not in html and part not in text
    # الواتساب اليدوي يبقى بالتوقيع
    assert "مع خالص التحية" in mod._broadcast_email_body("شركة", "نص")


def test_maintenance_content_layout(mod):
    """التصميم المرجعي: مقدمة ← موعد التحديث ← جدول الموعد ← الملاحظة (عريض) ← الخاتمة."""
    kind = mod.BROADCAST_KINDS["maintenance"]
    camp = {"kind": "maintenance", "subject": kind["subject"], "body": kind["body"],
            "details": json.dumps({"date": "2026-11-12", "time_from": "22:00", "days": "الخميس – الجمعة"})}
    with mod.app.app_context():
        _s, text, html, _i = mod._broadcast_message(camp, "", "رصد التواجد")
    order = ["عملاءنا الأعزاء", "نحيطكم علماً بأنه سيتم تحديث", "📅 موعد التحديث:",
             "الخميس – الجمعة", "12 – 13 نوفمبر 2026", "10:00 مساءً",
             "ستكون الخدمة غير متاحة", "دون الحاجة لأي إجراء من طرفكم",
             "شاكرين لكم حسن تفهمكم وتعاونكم، ونعتذر عن أي إزعاج قد ينتج عن ذلك."]
    positions = [html.index(part, html.index("<body")) for part in order]
    assert positions == sorted(positions)
    assert "<strong" in html and "**" not in html          # الجملة بين ** صارت عريضة
    assert "#f8f6ee" in html and "border-right:4px solid #c9a24a" in html  # مربع الملاحظة
    assert "المدة" not in html                              # بدون مدة لا يظهر عمودها
    assert "أداء أسرع" not in html and "تجربة استخدام أسهل" not in html  # المزايا حُذفت
    # النص العادي: موعد التحديث والتفاصيل سطورًا بعد المقدمة، وبدون نجوم
    lines = text.split("\n")
    i = next(n for n, line in enumerate(lines) if line.endswith("أدناه:"))
    assert lines[i + 1:i + 5] == ["📅 موعد التحديث:",
                                  "اليوم: الخميس – الجمعة", "التاريخ: 12 – 13 نوفمبر 2026", "من الساعة: 10:00 مساءً"]
    assert "**" not in text and "دون الحاجة لأي إجراء" in text
    # الواتساب: *عريض*
    assert "*دون الحاجة لأي إجراء من طرفكم*" in mod._plain_markup(kind["body"], whatsapp=True)


def test_whatsapp_api_text_is_single_line(mod):
    body = mod.BROADCAST_KINDS["maintenance"]["body"]
    one_line = mod._with_schedule(body, {"date": "2026-11-12", "hours": "12"}, inline=True)
    assert "\n" not in one_line and "التاريخ: 12 نوفمبر 2026" in one_line
    assert mod._with_schedule("نص بدون نقطتين", {"date": "2026-11-12"}) == "نص بدون نقطتين"


def test_sent_email_matches_preview_and_outlook_copy(mod):
    """نفس المحتوى والتصميم في المعاينة والإرسال التلقائي والنسخ إلى Outlook — الفرق الوحيد طريقة
    تضمين الشعار (cid عند الإرسال، data للمعاينة والنسخ)."""
    import re
    kind = mod.BROADCAST_KINDS["maintenance"]
    camp = {"kind": "maintenance", "subject": kind["subject"], "body": kind["body"],
            "details": json.dumps({"date": "2026-11-12", "time_from": "22:00", "hours": "12"})}
    with mod.app.test_request_context():
        s1, t1, sent_html, _ = mod._broadcast_message(camp, "", "رصد التواجد", inline="cid")
        s2, t2, preview_html, _ = mod._broadcast_message(camp, "", "رصد التواجد", inline="data")
        batch = mod._outlook_batches(camp, [{"id": 1, "client_id": None, "company": "", "product": "رصد التواجد",
                                             "recipient": "a@x.com"}])[0]
    normalize = lambda h: re.sub(r'src="(cid:|data:image/png;base64,)[^"]*"', 'src="LOGO"', h)
    assert (s1, t1) == (s2, t2) and normalize(sent_html) == normalize(preview_html)
    body_only = re.search(r"<body[^>]*>(.*)</body>", preview_html, re.S).group(1).strip()
    assert batch["html"] == body_only and batch["subject"] == s1


@pytest.mark.parametrize("start, hours, day, date", [
    ("22:00", "12", "الخميس – الجمعة", "12 – 13 نوفمبر 2026"),   # الخميس 10 مساءً + 12 ساعة
    ("08:00", "12", "الخميس", "12 نوفمبر 2026"),                 # ينتهي 8 مساءً نفس اليوم
    ("12:00", "12", "الخميس", "12 نوفمبر 2026"),                 # ينتهي منتصف الليل تمامًا
    ("23:00", "30", "الخميس – السبت", "12 – 14 نوفمبر 2026"),
    ("", "12", "الخميس", "12 نوفمبر 2026"),                      # بدون وقت بداية: يوم البداية فقط
])
def test_update_day_spans_days(mod, start, hours, day, date):
    info = dict(mod._broadcast_info({"date": "2026-11-12", "time_from": start, "hours": hours}))
    assert info["اليوم"] == day and info["التاريخ"] == date


def test_contact_box_from_settings(mod, monkeypatch):
    values = {"broadcast_support_phone": "920032894", "broadcast_whatsapp": "0501234567"}
    monkeypatch.setattr(mod, "_setting_value", lambda key: values.get(key, ""))
    with mod.app.app_context():
        _s, text, html, _i = mod._broadcast_message(CAMP, "", "رصد التواجد")
    assert "للاستفسار والدعم الفني" in html
    assert 'href="tel:920032894"' in html and 'href="https://wa.me/966501234567"' in html
    assert "الدعم الفني: 920032894" in text and "واتساب: 0501234567" in text
    values["broadcast_whatsapp"] = ""   # الواتساب الفارغ لا يظهر
    with mod.app.app_context():
        _s, _t, html, _i = mod._broadcast_message(CAMP, "", "رصد التواجد")
    assert "wa.me" not in html and "920032894" in html


def test_update_days_text_shown_as_written(mod):
    info = dict(mod._broadcast_info({"date": "2026-11-12", "days": "الخميس – الجمعة"}))
    assert info["اليوم"] == "الخميس – الجمعة"                 # بدون وقت أو مدة
    assert info["التاريخ"] == "12 – 13 نوفمبر 2026"           # يومان في النص ← نطاق تاريخ
    info = dict(mod._broadcast_info({"date": "2026-11-12", "time_from": "08:00", "hours": "2", "days": "الخميس فقط"}))
    assert info["اليوم"] == "الخميس فقط" and info["التاريخ"] == "12 نوفمبر 2026"
    info = dict(mod._broadcast_info({"date": "2026-11-30", "days": "الاثنين – الثلاثاء"}))
    assert info["التاريخ"] == "30 نوفمبر – 1 ديسمبر 2026"     # نطاق عبر شهرين


def test_restored_message_keeps_identity_without_schedule_card(mod):
    k = mod.BROADCAST_KINDS["restored"]
    camp = dict(CAMP, kind="restored", subject=k["subject"], body=k["body"])
    with mod.app.app_context():
        _s, _t, html, images = mod._broadcast_message(camp, "", "رصد التواجد")
    for part in ("منظومة رصد السحابية", "✅ عادت الخدمة", "اكتمل التحديث بنجاح", "عملاءنا الأعزاء"):
        assert part in html
    assert 'src="cid:co_logo"' in html
    assert "من الساعة" not in html and "12 ساعة" not in html  # بدون بطاقة موعد


def test_restored_message_has_rasd_link(mod):
    k = mod.BROADCAST_KINDS["restored"]
    camp = dict(CAMP, kind="restored", subject=k["subject"], body=k["body"])
    with mod.app.app_context():
        _s, text, html, _i = mod._broadcast_message(camp, "", "رصد التواجد")
    assert 'href="https://rassd.sa/home"' in html and "مرفق لكم رابط أنظمة رصد السحابية" in html
    assert "https://rassd.sa/home" in text
