import pytest

from portal import rules
from portal.sources import detect
from portal.text import company_key, find_phones, phone_key, same_company, same_title, title_key, url_key


@pytest.mark.parametrize("text", [
    "Saudi nationals only", "This position is for Saudi Nationals.", "Project Manager (Saudi Only)", "Must be a Saudi national", "Only Saudi candidates will be considered",
    "Nationality: Saudi", "Saudi nationality is required", "KSA nationals", "Open to Saudis only", "للسعوديين فقط", "أن يكون سعودي الجنسية", "الجنسية: سعودي",
    "يشترط الجنسية السعودية", "أن يكون المتقدم سعوديًا", "مطلوب مدير مشاريع (للسعوديين)", "Applicants should be Saudi", "برنامج تمهير", "• Saudi National",
    "Exclusively for Saudi citizens", "Preferred: PMP.\nSaudi nationals only.",
])
def test_saudi_only_rejected(text):
    assert rules.saudi_only("ERP Project Manager", text)


@pytest.mark.parametrize("text", [
    "Saudi nationals preferred", "Preference will be given to Saudi nationals", "Open to Saudi and non-Saudi candidates", "Based in Riyadh, Saudi Arabia only",
    "الأولوية للسعوديين", "يفضل سعودي الجنسية", "للسعوديين وغير السعوديين", "لا يشترط الجنسية السعودية", "All nationalities are welcome", "Experience at Saudi National Bank",
    "Must have Saudi market experience", "Only Saudi Arabia based applicants", "Valid Saudi driving license", "Must be in Saudi Arabia", "Must have Saudi Council of Engineers membership",
    "نقل كفالة للمقيمين", "Knowledge of Saudi labor law", "خبرة في السوق السعودي",
])
def test_not_saudi_only(text):
    assert not rules.saudi_only("ERP Project Manager", text)


@pytest.mark.parametrize("title,role", [
    ("ERP Project Manager", "erp_pm"), ("Senior Odoo Implementation Manager", "erp_pm"), ("IT Project Manager", "it_pm"), ("Digital Transformation Manager", "dx"),
    ("Customer Success Manager", "cs"), ("Technical Support Manager", "support"), ("Service Delivery Manager", "delivery"), ("PMO Manager", "pmo"), ("EPMO Lead", "pmo"),
    ("مدير مشاريع تقنية المعلومات", "it_pm"), ("مدير التحول الرقمي", "dx"), ("مدير نجاح العملاء", "cs"), ("مدير الدعم الفني", "support"), ("مدير مشاريع أودو", "erp_pm"),
    ("Project Manager", "pm"), ("مدير مكتب إدارة المشاريع", "pmo"),
    ("Odoo Functional Consultant", None), ("Construction Project Manager", None), ("مدير مشاريع إنشائية", None), ("Accountant", None), ("Project Coordinator", None), ("Civil Project Manager", None),
])
def test_roles(title, role):
    found = rules.match_role(title)
    assert (found[0] if found else None) == role


def test_payment_and_closed():
    assert rules.asks_payment("A registration fee of 100 SAR applies") and rules.asks_payment("يجب سداد رسوم التقديم")
    assert not rules.asks_payment("We never charge application fees") and not rules.asks_payment("بدون أي رسوم توظيف")
    assert rules.looks_closed("This job is no longer available") and rules.looks_closed("No longer accepting applications") and rules.looks_closed("انتهى التقديم")
    assert not rules.looks_closed("Applications are reviewed weekly. Position is open.")


def test_keys():
    assert company_key("شركة الأفق المحدودة") == company_key("الافق")
    assert same_company(company_key("Acme Systems Co. Ltd"), company_key("ACME Systems"))
    assert not same_company(company_key("STC"), company_key("STC Solutions"))
    assert same_title(title_key("مدير نجاح العملاء - الرياض"), title_key("Customer Success Manager"))
    assert same_title(title_key("Sr. IT Project Manager"), title_key("Senior IT Project Manager (Riyadh)"))
    assert not same_title(title_key("ERP Project Manager"), title_key("IT Project Manager"))
    assert url_key("https://www.linkedin.com/comm/jobs/view/4012345678/?trk=x") == url_key("https://sa.linkedin.com/jobs/view/erp-manager-at-acme-4012345678")
    assert url_key("https://sa.indeed.com/viewjob?jk=abc&from=x") == url_key("https://www.indeed.com/rc/clk?jk=abc")
    assert url_key("https://a.com/jobs/1?utm_source=x&b=2") == url_key("http://www.a.com/jobs/1/?b=2")
    assert url_key("https://a.com/careers") is None and url_key("javascript:alert(1)") is None
    assert phone_key("0563034299") == phone_key("+966 56 303 4299") == phone_key("٠٥٦٣٠٣٤٢٩٩") == "966563034299"
    assert find_phones("اتصل 0563034299 أو +966-55-369-0630 أو 011 234 5678") == ["966112345678", "966553690630", "966563034299"]


def test_detect_source():
    assert detect("https://apply.workable.com/lucidya/") == ("workable", "lucidya")
    assert detect("https://job-boards.greenhouse.io/acme/jobs/12") == ("greenhouse", "acme")
    assert detect("https://acme.com/careers")[0] == "page"
