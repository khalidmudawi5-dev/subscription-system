# -*- coding: utf-8 -*-
"""
سكربت لمرة واحدة: إضافة المتطلبات الناقصة من رقم 15 حتى نهاية الملف
(ملف الإكسل "رصد التواجد") التي لم تُحفظ في قاعدة البيانات سابقًا.

طريقة التشغيل (من نفس مجلد مشروع DS، بعد تفعيل البيئة الافتراضية):
    call settings.cmd
    call .venv\\Scripts\\activate
    python add_missing_requirements_15_to_22.py

آمن للتشغيل أكثر من مرة: السكربت يتحقق أولاً من نص كل متطلب في جدول
RequirementLog، ويتجاوز أي متطلب موجود بالفعل (بنفس النص تمامًا) بدل ما
يكرره - لا يحذف ولا يعدّل أي بيانات موجودة، فقط يضيف الناقص.
"""
import sys
from datetime import date

# يستخدم نفس db.py الموجود في مشروع DS بالضبط (نفس إعدادات الاتصال
# بـ SQL Server المستخدمة فعليًا في التطبيق) بدل تكرار منطق اتصال منفصل.
from db import fetchone, execute

_ARABIC_MONTHS = {
    "يناير": 1, "فبراير": 2, "مارس": 3, "أبريل": 4, "ابريل": 4, "مايو": 5,
    "يونيو": 6, "يوليو": 7, "أغسطس": 8, "اغسطس": 8, "سبتمبر": 9,
    "أكتوبر": 10, "اكتوبر": 10, "نوفمبر": 11, "ديسمبر": 12,
}

# السنة المستخدمة في باقي تواريخ نفس الملف (مثال: 15 يونيو 2026 لعناصر سابقة
# لنفس الدفعة) - اضبطها هنا إذا كانت السنة الصحيحة مختلفة.
DEFAULT_YEAR = 2026


def parse_arabic_date(text):
    """يحوّل نص مثل '23 اغسطس' إلى تاريخ حقيقي. يرجع None إذا تعذّر الفهم
    بدل ما يفشل السكربت كامل بسبب صف واحد."""
    if not text:
        return None
    parts = str(text).strip().split()
    if len(parts) < 2:
        return None
    day_str, month_word = parts[0], parts[1]
    month = _ARABIC_MONTHS.get(month_word.strip())
    if not month:
        return None
    try:
        day = int(day_str)
    except ValueError:
        return None
    try:
        return date(DEFAULT_YEAR, month, day)
    except ValueError:
        return None


# البيانات مستخرجة حرفيًا من ورقة "رصد التواجد" في الملف الذي تم رفعه،
# من المتطلب رقم 15 إلى المتطلب رقم 22 (آخر صف فيه بيانات).
MISSING_REQUIREMENTS = [
    {
        "client_or_team": "الفريق",
        "requirement_text": "تحسين إعدادات التوقيت في النظام، بحيث يتم تحديد الدولة تلقائيًا بناءً على الموقع الجغرافي، أو تظهر رسالة تنبيه للعميل أثناء تهيئة النظام بضرورة ضبط إعدادات التوقيت أولًا.",
        "status": "غير مرفوع",
        "priority": "عالية",
        "requirement_type": "تحسين",
        "goal": "ضمان ضبط التوقيت الصحيح للمنشأة، وتفادي تأثير اختلاف التوقيت على أوقات فترات العمل والحضور والانصراف في النظام والتطبيق.",
        "proposed_solution": "تحديد الدولة والمنطقة الزمنية تلقائيًا بناءً على الموقع الجغرافي للمنشأة، مع إتاحة تعديلها يدويًا. وفي حال عدم ضبط إعدادات التوقيت، تظهر رسالة تنبيه واضحة أثناء تهيئة النظام تطلب من العميل ضبط التوقيت قبل استكمال الإعدادات، مع توضيح أن عدم ضبطه قد يؤثر على أوقات فترات العمل والتسجيلات في النظام والتطبيق.",
        "requirement_date_text": "23 اغسطس",
        "month_label": "اغسطس",
        "sprint": None,
        "execution_status": "غير منفذ",
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
    {
        "client_or_team": "العميل والفريق",
        "requirement_text": "البصمة اوف لاين",
        "status": "غير مرفوع",
        "priority": "عالية",
        "requirement_type": "جديد",
        "goal": "تمكين الموظفين من تسجيل البصمة في حال عدم توفر اتصال بالإنترنت، وضمان عدم فقدان عمليات الحضور والانصراف.",
        "proposed_solution": "تطوير خاصية البصمة دون اتصال بالإنترنت، بحيث يتم حفظ عملية البصمة على الجهاز بشكل مؤقت، ثم مزامنتها تلقائيًا مع النظام عند عودة الاتصال بالإنترنت.",
        "requirement_date_text": "25 اغسطس",
        "month_label": "اغسطس",
        "sprint": None,
        "execution_status": "غير منفذ",
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
    {
        "client_or_team": "العميل",
        "requirement_text": "في طلبات الاستئذان يكون مسموح  تحديد دقائق وليس فقط ساعات",
        "status": "غير مرفوع",
        "priority": "متوسطة",
        "requirement_type": "جديد",
        "goal": "توفير مرونة أكبر في تحديد مدة الاستئذان، خاصة للاستئذانات القصيرة التي لا تتطلب مدة ساعة كاملة.",
        "proposed_solution": "تعديل طلبات الاستئذان بحيث يمكن للمستخدم تحديد المدة بالساعات والدقائق، مع اعتماد الدقائق ضمن حساب مدة الاستئذان.",
        "requirement_date_text": "25 اغسطس",
        "month_label": "اغسطس",
        "sprint": None,
        "execution_status": "غير منفذ",
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
    {
        "client_or_team": "العميل والفريق",
        "requirement_text": "في خانة تعديل حالة الموظف نحتاج التاريخ يكون من والي لكي يتم تغيير حالة الموظفين دفعة واحدة بدل من التعديل لكل يوم علي حدا",
        "status": "غير مرفوع",
        "priority": "عالية",
        "requirement_type": "تحسين",
        "goal": "تسهيل إدارة حالات الموظفين وتقليل الوقت والجهد الناتج عن تعديل حالة الموظف لكل يوم بشكل منفصل.",
        "proposed_solution": "إضافة حقلي من تاريخ – إلى تاريخ عند تعديل حالة الموظف، بحيث يتم تطبيق الحالة المحددة تلقائيًا على جميع الأيام الواقعة ضمن الفترة الزمنية المحددة.",
        "requirement_date_text": "25 اغسطس",
        "month_label": "اغسطس",
        "sprint": None,
        "execution_status": "غير منفذ",
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
    {
        "client_or_team": "العميل",
        "requirement_text": "زيادة عدد الاحرف غي محتوي التنبيه والتعميم",
        "status": "غير مرفوع",
        "priority": "متوسطة",
        "requirement_type": "تحسين",
        "goal": "تمكين المستخدم من إدخال محتوى أكثر تفصيلًا في التنبيهات والتعاميم دون الحاجة إلى اختصار الرسالة أو تقسيمها.",
        "proposed_solution": "زيادة الحد الأقصى المسموح به لعدد الأحرف في محتوى التنبيهات والتعاميم، مع تحديث الحقل بما يتوافق مع الحد الجديد.",
        "requirement_date_text": "25 اغسطس",
        "month_label": "اغسطس",
        "sprint": None,
        "execution_status": "غير منفذ",
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
    {
        "client_or_team": "العميل والفريق",
        "requirement_text": "اضافة ايقونة جديدة في النظام لاسناد مهام الموظفين اليومية",
        "status": "غير مرفوع",
        "priority": "متوسطة",
        "requirement_type": "جديد",
        "goal": "تنظيم ومتابعة المهام اليومية للموظفين، وتسهيل عملية توزيع المهام ومتابعة تنفيذها.",
        "proposed_solution": "إضافة أيقونة/خاصية جديدة في النظام تتيح للمستخدم إسناد المهام للموظفين، مع إمكانية تحديد تفاصيل المهمة وتاريخها ومتابعة حالتها وتنفيذها.",
        "requirement_date_text": "25 اغسطس",
        "month_label": "اغسطس",
        "sprint": None,
        "execution_status": "غير منفذ",
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
    {
        "client_or_team": "الفريق",
        "requirement_text": "العودة من بطاقة مسؤول الإدارة في الإحصائيات:\nعند الدخول إلى بطاقة مسؤول الإدارة من قسم الإحصائيات، لا يوجد زر للعودة إلى الصفحة السابقة، ونأمل إضافة زر \"عودة\" لتحسين تجربة المستخدم وسهولة التنقل.",
        "status": "غير مرفوع",
        "priority": "متوسطة",
        "requirement_type": "تحسين",
        "goal": None,
        "proposed_solution": None,
        "requirement_date_text": None,
        "month_label": None,
        "sprint": None,
        "execution_status": None,
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
    {
        "client_or_team": "الفريق",
        "requirement_text": "توجد ملاحظة سبق إرسالها قبل تحديث النسخة، والمتعلقة بالنص الظاهر \"عرض الموظفين النشطون\"، والصحيح لغويًا \"عرض الموظفين النشطين\".",
        "status": "غير مرفوع",
        "priority": "متوسطة",
        "requirement_type": "تحسين",
        "goal": None,
        "proposed_solution": None,
        "requirement_date_text": None,
        "month_label": None,
        "sprint": None,
        "execution_status": None,
        "execution_date": None,
        "release_status": None,
        "comment": None,
    },
]


def main():
    admin_row = fetchone("SELECT TOP 1 Id AS id FROM dbo.Users WHERE Role=N'admin' ORDER BY Id")
    created_by = admin_row["id"] if admin_row else None

    added, skipped = 0, 0
    for i, item in enumerate(MISSING_REQUIREMENTS, start=15):
        existing = fetchone(
            "SELECT TOP 1 Id AS id FROM dbo.RequirementLog WHERE RequirementText=? AND IsDeleted=0",
            (item["requirement_text"],),
        )
        if existing:
            print(f"[تخطّي] المتطلب رقم {i} موجود بالفعل (Id={existing['id']}) — لم يُضَف مرة ثانية.")
            skipped += 1
            continue

        requirement_date = parse_arabic_date(item["requirement_date_text"])
        execute(
            """
            INSERT INTO dbo.RequirementLog(
                ClientOrTeam, RequirementText, Status, Priority, RequirementType, Goal,
                ProposedSolution, RequirementDate, MonthLabel, Sprint, ExecutionStatus,
                ExecutionDate, ReleaseStatus, Comment, CreatedBy
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            """,
            (
                item["client_or_team"], item["requirement_text"], item["status"], item["priority"],
                item["requirement_type"], item["goal"], item["proposed_solution"], requirement_date,
                item["month_label"], item["sprint"], item["execution_status"], item["execution_date"],
                item["release_status"], item["comment"], created_by,
            ),
        )
        print(f"[أُضيف] المتطلب رقم {i}: {item['requirement_text'][:60]}...")
        added += 1

    print(f"\nتم: {added} متطلب جديد، {skipped} كان موجودًا مسبقًا وتم تخطّيه.")


if __name__ == "__main__":
    main()
