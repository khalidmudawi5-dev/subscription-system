"""
سكريبت اختبار اتصال مستقل — لا يلمس قاعدة بيانات DS ولا أي إعدادات فيها.
الهدف: التأكد من أن بيانات اتصال Odoo (الرابط / قاعدة البيانات / اسم المستخدم / API Key)
صحيحة وتعمل، قبل إدخالها في إعدادات DS.

طريقة الاستخدام:
    python odoo_connection_test.py

سيطلب منك إدخال البيانات الأربعة، ثم يحاول:
  1) تسجيل الدخول عبر xmlrpc/2/common (نفس ما يفعله odoo_leads_sync.py)
  2) قراءة أول 5 فرص (crm.lead) من نوع lead/opportunity عبر xmlrpc/2/object

لا يحتاج تثبيت أي مكتبة إضافية (xmlrpc.client من المكتبة القياسية في بايثون).
"""

import xmlrpc.client
import sys


def main():
    print("=== اختبار اتصال Odoo External API (XML-RPC) ===\n")

    url = input("رابط Odoo (مثال: https://yourcompany.odoo.com): ").strip().rstrip("/")
    db = input("اسم قاعدة البيانات (Database): ").strip()
    username = input("اسم المستخدم / البريد الإلكتروني: ").strip()
    api_key = input("API Key: ").strip()

    if not (url and db and username and api_key):
        print("\n❌ يجب تعبئة كل الحقول الأربعة.")
        sys.exit(1)

    print("\n[1/3] محاولة تسجيل الدخول عبر xmlrpc/2/common ...")
    try:
        common = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/common")
        version_info = common.version()
        print(f"    ✓ الخادم يرد ({version_info.get('server_version', '?')}) — الاتصال بالرابط سليم.")
    except Exception as exc:
        print(f"    ❌ تعذر الوصول للرابط نفسه: {type(exc).__name__}: {exc}")
        print("    تحقق من الرابط (يجب أن يبدأ بـ https:// وبدون مسار إضافي بعد النطاق).")
        sys.exit(1)

    print("\n[2/3] محاولة تسجيل الدخول بالمستخدم و API Key ...")
    try:
        uid = common.authenticate(db, username, api_key, {})
        if not uid:
            print("    ❌ فشل تسجيل الدخول — تحقق من اسم قاعدة البيانات / اسم المستخدم / API Key.")
            print("    ملاحظة: تأكد أن API Key تم إنشاؤه من: My Profile → Account Security → API Keys")
            sys.exit(1)
        print(f"    ✓ تم تسجيل الدخول بنجاح (User ID = {uid}).")
    except Exception as exc:
        print(f"    ❌ خطأ أثناء تسجيل الدخول: {type(exc).__name__}: {exc}")
        sys.exit(1)

    print("\n[3/3] محاولة قراءة الفرص (crm.lead) ...")
    try:
        models = xmlrpc.client.ServerProxy(f"{url}/xmlrpc/2/object")
        domain = [["type", "in", ["lead", "opportunity"]], ["active", "=", True]]
        fields = ["id", "name", "partner_name", "contact_name", "email_from", "phone", "mobile", "create_date"]
        records = models.execute_kw(
            db, uid, api_key, "crm.lead", "search_read",
            [domain], {"fields": fields, "limit": 5, "order": "create_date desc"},
        )
        print(f"    ✓ نجحت القراءة — تم جلب {len(records)} فرصة (حد أقصى 5 للعرض هنا).\n")
        if records:
            for rec in records:
                name = rec.get("partner_name") or rec.get("name") or "بدون اسم"
                print(f"      - #{rec.get('id')}: {name} | {rec.get('email_from') or '-'} | {rec.get('mobile') or rec.get('phone') or '-'}")
        else:
            print("      (لا توجد فرص من نوع Lead/Opportunity حاليًا في هذه القاعدة — هذا طبيعي في نسخة تجريبية فارغة)")
        print("\n=== النتيجة: كل شيء يعمل ✅ — هذه البيانات جاهزة لإدخالها في إعدادات DS. ===")
    except xmlrpc.client.Fault as exc:
        print(f"    ❌ رفض Odoo الطلب: {exc.faultString}")
        print("    الأسباب الشائعة: صلاحيات المستخدم لا تشمل CRM، أو External API غير مفعّلة على هذه القاعدة.")
        sys.exit(1)
    except Exception as exc:
        print(f"    ❌ خطأ غير متوقع: {type(exc).__name__}: {exc}")
        sys.exit(1)


if __name__ == "__main__":
    main()
