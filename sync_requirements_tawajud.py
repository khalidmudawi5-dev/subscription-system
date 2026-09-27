# -*- coding: utf-8 -*-
"""
مقارنة ومزامنة متطلبات ورقة "رصد التواجد" مع سجل المتطلبات في قاعدة البيانات.

الغرض: التأكد إن كل متطلب موجود في ملف الإكسل موجود أيضًا في النظام، وإضافة
الناقص فقط — بدون لمس أي متطلب موجود مسبقًا إطلاقًا (لا تعديل ولا حذف)، حتى لو
كانت بياناته في النظام مختلفة عن الملف.

طريقة التشغيل (من نفس مجلد مشروع DS):

    call settings.cmd
    call .venv\\Scripts\\activate

    1) معاينة فقط (ما يكتب أي شي بقاعدة البيانات — يعرض لك التقرير بس):
       python sync_requirements_tawajud.py

    2) التنفيذ الفعلي (يضيف الناقص فقط):
       python sync_requirements_tawajud.py --apply

آمن للتشغيل أكثر من مرة: المقارنة تتم على نص المتطلب بعد تطبيع الفراغات وعلامات
التنصيص، عشان ما يتكرر متطلب موجود أصلًا بصيغة كتابة مختلفة بسيطة.
"""
import re
import sys
from datetime import date

# نفس db.py المستخدم في التطبيق — نفس إعدادات الاتصال بـ SQL Server بالضبط.
from db import fetchall, fetchone, execute


def normalize(text):
    """تطبيع نص المتطلب لغرض المقارنة فقط (ما يغيّر النص المحفوظ):
    إزالة محارف الاتجاه، توحيد علامات التنصيص، ودمج كل الفراغات/الأسطر في
    فراغ واحد. الهدف: متطلب مكتوب بنفس المعنى والصياغة لكن بفراغ أو سطر زائد
    يُعتبر "موجود" ولا يتكرر."""
    if not text:
        return ""
    s = str(text).replace("\u200f", "").replace("\u200e", "")
    for q in ('"', '\u201c', '\u201d', '\u2019', '\u2018'):
        s = s.replace(q, " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


# ---------------------------------------------------------------------------
# بيانات ورقة "رصد التواجد" كما هي في ملف الإكسل الذي زوّدنا به المستخدم
# (22 متطلبًا) — مستخرجة آليًا من الملف، بدون أي بيانات مُفترضة أو مُضافة.
# ---------------------------------------------------------------------------
EXCEL_REQUIREMENTS = [
    {
        'client_or_team': 'العميل  سرايا',
        'requirement_text': 'ظهرو عدد ايام الاجازة المتبقية للموظف في التطبيق\nمثلا بالتطبيق موظف X  متبقى عليه بالاجازه السنوية 13 يوم',
        'status': 'مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'تحسين',
        'goal': 'تمكين الموظف من معرفة رصيد إجازاته المتبقي بشكل مباشر،',
        'proposed_solution': 'إضافة خانة في تطبيق الموظف توضح الرصيد المتبقي من الإجازة السنوية مع إمكانية عرض تفاصيل الرصيد المستخدم والمتبقي.',
        'requirement_date': date(2026, 6, 15),
        'month_label': 'يونيو',
        'sprint': None,
        'execution_status': 'قيد التنفيذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل مدارس الشروق',
        'requirement_text': 'يجب أن يدعم النظام تخصيص إدارات متعددة، بحيث يتم منح كل إدارة صلاحيات كاملة داخل نطاقها فقط، مع إمكانية الاطلاع والتعديل على بياناتها الخاصة، دون إمكانية الوصول أو الاطلاع على بيانات الإدارات الأخرى.\nمثلا\nمدير ادرة التشغيل يقدر يضيف ويحذف موظفيين الي تحت ادارتة دون الاطلاع على الاداراة الاخرى',
        'status': 'مرفوع',
        'priority': 'عالية',
        'requirement_type': 'تحسين',
        'goal': 'تمكين كل إدارة من إدارة موظفيها وبياناتها دون الاطلاع على بيانات الإدارات الأخرى، مع الحفاظ على مرونة الصلاحيات.',
        'proposed_solution': 'طوير نظام الصلاحيات بحيث يمكن إنشاء صلاحيات مرتبطة بالإدارة/الفرع، وتحديد نطاق البيانات والعمليات المتاحة لكل مدير وفق الإدارة التابعة له.',
        'requirement_date': date(2026, 6, 15),
        'month_label': 'يونيو',
        'sprint': None,
        'execution_status': 'قيد التنفيذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'عند اضافة معتمد للطلبات وقبول الطلب تظهر بالتقارير ان الطلب تحت الاعتماد مع عدم توضيح من المتخذ النهائي للقرار , يجب وضع تسلسل للمعتمد النهائي الصورة المرفقة توضح الاشكالية',
        'status': 'مرفوع',
        'priority': 'عالية',
        'requirement_type': 'تحسين',
        'goal': 'تعزيز وضوح دورة اعتماد الطلب ومعرفة المرحلة الحالية والجهة أو الشخص المسؤول عن الاعتماد النهائي.',
        'proposed_solution': 'إضافة مسار اعتماد واضح للطلب يوضح جميع مستويات الاعتماد، مع تحديد المعتمد الحالي والنهائي وحالة كل مرحلة في التقارير والطلب.',
        'requirement_date': date(2026, 6, 15),
        'month_label': 'يونيو',
        'sprint': None,
        'execution_status': 'قيد التنفيذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'نتمنى اضافة ايقونة طباعة الطلب ( طلب عام - اجازة - استئذان )اللي بيقدمه الموظف بكامل التفاصيل وليس فقط سجل الطلبات- نحتاج طباعة تفاصيل الطلب كاملة  لأهمية ذلك جدا',
        'status': 'مرفوع',
        'priority': 'عالية',
        'requirement_type': 'تحسين',
        'goal': 'توفير مستند متكامل يمكن الرجوع إليه وأرشفته، ويحتوي على جميع تفاصيل طلب الإجازة.',
        'proposed_solution': 'تعديل نموذج طباعة طلب الإجازة ليشمل كافة تفاصيل الطلب مثل نوع الإجازة، المدة، السبب، المرفقات، حالة الاعتماد، بيانات الموظف، وتسلسل الاعتماد.',
        'requirement_date': date(2026, 6, 15),
        'month_label': 'يونيو',
        'sprint': None,
        'execution_status': 'قيد التنفيذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'إلغاء احتساب أو إظهار أي أيام أو أشهر سابقة لتاريخ تعيين الموظف كحالات غياب بحيث يتم اعتماد تاريخ التعيين كنقطة بداية لعرض البيانات والاحتساب بالتقرير',
        'status': 'مرفوع',
        'priority': 'حرجة',
        'requirement_type': 'مشكلة',
        'goal': 'منع احتساب الغياب أو أي بيانات سابقة على تاريخ مباشرة الموظف، وضمان دقة التقارير.',
        'proposed_solution': 'اعتماد تاريخ تعيين الموظف كنقطة بداية للاحتساب، بحيث لا يتم احتساب أيام الغياب أو البيانات السابقة لهذا التاريخ.',
        'requirement_date': date(2026, 6, 15),
        'month_label': 'يونيو',
        'sprint': None,
        'execution_status': 'قيد التنفيذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'متطلب أمانة العاصمة المقدسة، والمتعلق بـ إقفال البصمة بعد انتهاء فترة السماح',
        'status': 'مرفوع',
        'priority': 'عالية',
        'requirement_type': 'جديد',
        'goal': 'منع تسجيل البصمة بعد انتهاء الفترة المسموح بها.',
        'proposed_solution': 'إضافة إعداد يتيح تحديد فترة السماح لتسجيل البصمة، وبعد انتهائها يتم إيقاف إمكانية تسجيل البصمة مع ظهور رسالة توضيحية للموظف.',
        'requirement_date': date(2026, 6, 15),
        'month_label': 'يونيو',
        'sprint': '38&39',
        'execution_status': 'منفذ',
        'execution_date': date(2026, 8, 21),
        'release_status': 'تم النشر',
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'اضافة شعار المنشأة المشتركة بشكل دائم في التقارير',
        'status': 'غير مرفوع',
        'priority': 'عالية',
        'requirement_type': 'جديد',
        'goal': 'شعار منشأة العميل تكون ظاهرة بشكل دائم في التقارير تلقائي وليس يدويا',
        'proposed_solution': 'إضافة شعار المنشأة تلقائيًا في رأس التقارير، بحيث يتم سحب الشعار من بيانات المنشأة وعرضه بشكل ثابت في جميع التقارير.',
        'requirement_date': date(2026, 7, 1),
        'month_label': 'يوليو',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'تعديل علي اعداد تقييد البصمة خلال فترة الاجازة بحيث انه يشمل ايام الاوف (نهاية الاسبوع ) بمعني انه يمنعه النظام من تسجيل البصمة في ايام الاوف نهاية الاسبوع - ايام weekend تكون ضمن اعداد قيد قبول البصمة اثناء الاجازة',
        'status': 'غير مرفوع',
        'priority': 'حرجة',
        'requirement_type': 'جديد',
        'goal': 'منع تسجيل البصمة  في أيام الراحة الأسبوعية، بما يتوافق مع جدول عمل الموظف.',
        'proposed_solution': 'ربط صلاحية تسجيل البصمة بجدول العمل، بحيث يتم منع تسجيل البصمة في أيام الأوف المحددة ضمن الجدول',
        'requirement_date': date(2026, 7, 4),
        'month_label': 'يوليو',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'توضيح رسالة للعميل بعد اي اجراء علي النظام انه يعمل اعادة معالجة مثال : اذا العميل ضاف اجازة رسمية في نفس اليوم او لغي اجازة او عدل علي جدول العمل  لازم رسالة توضح للعميل انه لازم يعمل اعادة معالجة للموظفين  او يحوله النظام علي صفحة اعادة المعالجة تلقائي',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'تحسين',
        'goal': 'تقليل الأخطاء الناتجة عن عدم إعادة معالجة بيانات الموظفين بعد إجراء تعديلات تؤثر على الحضور والانصراف.',
        'proposed_solution': 'عند إجراء تعديلات مؤثرة مثل إضافة/إلغاء إجازة أو تعديل جدول العمل، يظهر تنبيه واضح للمستخدم بضرورة إعادة المعالجة، أو يتم تحويل الموظفين المتأثرين تلقائيًا إلى قائمة إعادة المعالجة.',
        'requirement_date': date(2026, 7, 10),
        'month_label': 'يوليو',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'تعديل علي الشركات المشتركة اللي تظهر في موقع رصد -',
        'status': 'غير مرفوع',
        'priority': 'منخفضة',
        'requirement_type': 'تحسين',
        'goal': 'تحديث اسماء الشركات المشتركة حديثا معنا في موقع رصد',
        'proposed_solution': 'اضافة اسماء الشركات المشتركة حديثا معنا في موقع رصد',
        'requirement_date': date(2026, 7, 10),
        'month_label': 'يوليو',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'حماية المستهلك تبين موقع الجهاز اللي استخدم النظام',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'جديد',
        'goal': 'تحسين بظهور موقع الجهاز ايضا في التقارير اللي استخدم نظام رصد التواجد',
        'proposed_solution': 'إضافة خاصية لتسجيل وعرض موقع الجهاز المستخدم للنظام، مع إظهاره في التقارير  وفق الصلاحيات المعتمدة.',
        'requirement_date': date(2026, 7, 15),
        'month_label': 'يوليو',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'اضافة معرف المنشأة تلقائي في النظام ولا يحتاج انرسل للبنية التحتية',
        'status': 'غير مرفوع',
        'priority': 'عالية',
        'requirement_type': 'تحسين',
        'goal': 'اضافة معرف المنشأة من خلالنا دون الحاجة الي الرجوع الي قسم البنية التحتية',
        'proposed_solution': 'إنشاء آلية لتوليد أو إضافة معرف المنشأة تلقائيًا عند إنشاء المنشأة وربطه ببياناتها، دون الحاجة إلى تدخل يدوي من فريق البنية التحتية.',
        'requirement_date': date(2026, 7, 15),
        'month_label': 'يوليو',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'اضافة ايام الاوف ضمن جداول العمل ( شيفت متغير )',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'جديد',
        'goal': 'تمكين النظام من التعامل مع أيام الراحة الأسبوعية ضمن جداول العمل بشكل واضح ودقيق، خصوصًا للشفتات المتغيرة',
        'proposed_solution': 'إضافة إمكانية تحديد أيام الأوف ضمن جدول الشيفت المتغير،',
        'requirement_date': date(2026, 6, 1),
        'month_label': 'يونيو',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'تحسين في جزئية التقارير المصدرة انه يظهر رسالة توضح للعميل ان التقرير تم تصدريه بالفعل في خانة التقارير المصدرة',
        'status': 'غير مرفوع',
        'priority': 'عالية',
        'requirement_type': 'تحسين',
        'goal': 'تحسين تجربة المستخدم وتوضيح حالة التقرير، وتجنب قيام العميل بتكرار عملية التصدير نتيجة عدم وضوح ما إذا كان التقرير قد تم تصديره مسبقًا.',
        'proposed_solution': 'إضافة رسالة تنبيه واضحة عند محاولة تصدير تقرير تم تصديره مسبقًا، توضح للعميل أن التقرير تم تصديره بالفعل ويمكنه الوصول إليه من خلال خانة التقارير المصدرة.',
        'requirement_date': date(2026, 8, 23),
        'month_label': 'اغسطس',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'تحسين إعدادات التوقيت في النظام، بحيث يتم تحديد الدولة تلقائيًا بناءً على الموقع الجغرافي، أو تظهر رسالة تنبيه للعميل أثناء تهيئة النظام بضرورة ضبط إعدادات التوقيت أولًا.',
        'status': 'غير مرفوع',
        'priority': 'عالية',
        'requirement_type': 'تحسين',
        'goal': 'ضمان ضبط التوقيت الصحيح للمنشأة، وتفادي تأثير اختلاف التوقيت على أوقات فترات العمل والحضور والانصراف في النظام والتطبيق.',
        'proposed_solution': 'تحديد الدولة والمنطقة الزمنية تلقائيًا بناءً على الموقع الجغرافي للمنشأة، مع إتاحة تعديلها يدويًا. وفي حال عدم ضبط إعدادات التوقيت، تظهر رسالة تنبيه واضحة أثناء تهيئة النظام تطلب من العميل ضبط التوقيت قبل استكمال الإعدادات، مع توضيح أن عدم ضبطه قد يؤثر على أوقات فترات العمل والتسجيلات في النظام والتطبيق.',
        'requirement_date': date(2026, 8, 23),
        'month_label': 'اغسطس',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل والفريق',
        'requirement_text': 'البصمة اوف لاين',
        'status': 'غير مرفوع',
        'priority': 'عالية',
        'requirement_type': 'جديد',
        'goal': 'تمكين الموظفين من تسجيل البصمة في حال عدم توفر اتصال بالإنترنت، وضمان عدم فقدان عمليات الحضور والانصراف.',
        'proposed_solution': 'تطوير خاصية البصمة دون اتصال بالإنترنت، بحيث يتم حفظ عملية البصمة على الجهاز بشكل مؤقت، ثم مزامنتها تلقائيًا مع النظام عند عودة الاتصال بالإنترنت.',
        'requirement_date': date(2026, 8, 25),
        'month_label': 'اغسطس',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'في طلبات الاستئذان يكون مسموح  تحديد دقائق وليس فقط ساعات',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'جديد',
        'goal': 'توفير مرونة أكبر في تحديد مدة الاستئذان، خاصة للاستئذانات القصيرة التي لا تتطلب مدة ساعة كاملة.',
        'proposed_solution': 'تعديل طلبات الاستئذان بحيث يمكن للمستخدم تحديد المدة بالساعات والدقائق، مع اعتماد الدقائق ضمن حساب مدة الاستئذان.',
        'requirement_date': date(2026, 8, 25),
        'month_label': 'اغسطس',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل والفريق',
        'requirement_text': 'في خانة تعديل حالة الموظف نحتاج التاريخ يكون من والي لكي يتم تغيير حالة الموظفين دفعة واحدة بدل من التعديل لكل يوم علي حدا',
        'status': 'غير مرفوع',
        'priority': 'عالية',
        'requirement_type': 'تحسين',
        'goal': 'تسهيل إدارة حالات الموظفين وتقليل الوقت والجهد الناتج عن تعديل حالة الموظف لكل يوم بشكل منفصل.',
        'proposed_solution': 'إضافة حقلي من تاريخ – إلى تاريخ عند تعديل حالة الموظف، بحيث يتم تطبيق الحالة المحددة تلقائيًا على جميع الأيام الواقعة ضمن الفترة الزمنية المحددة.',
        'requirement_date': date(2026, 8, 25),
        'month_label': 'اغسطس',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل',
        'requirement_text': 'زيادة عدد الاحرف غي محتوي التنبيه والتعميم',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'تحسين',
        'goal': 'تمكين المستخدم من إدخال محتوى أكثر تفصيلًا في التنبيهات والتعاميم دون الحاجة إلى اختصار الرسالة أو تقسيمها.',
        'proposed_solution': 'زيادة الحد الأقصى المسموح به لعدد الأحرف في محتوى التنبيهات والتعاميم، مع تحديث الحقل بما يتوافق مع الحد الجديد.',
        'requirement_date': date(2026, 8, 25),
        'month_label': 'اغسطس',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'العميل والفريق',
        'requirement_text': 'اضافة ايقونة جديدة في النظام لاسناد مهام الموظفين اليومية',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'جديد',
        'goal': 'تنظيم ومتابعة المهام اليومية للموظفين، وتسهيل عملية توزيع المهام ومتابعة تنفيذها.',
        'proposed_solution': 'إضافة أيقونة/خاصية جديدة في النظام تتيح للمستخدم إسناد المهام للموظفين، مع إمكانية تحديد تفاصيل المهمة وتاريخها ومتابعة حالتها وتنفيذها.',
        'requirement_date': date(2026, 8, 25),
        'month_label': 'اغسطس',
        'sprint': None,
        'execution_status': 'غير منفذ',
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'العودة من بطاقة مسؤول الإدارة في الإحصائيات:\nعند الدخول إلى بطاقة مسؤول الإدارة من قسم الإحصائيات، لا يوجد زر للعودة إلى الصفحة السابقة، ونأمل إضافة زر "عودة" لتحسين تجربة المستخدم وسهولة التنقل.',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'تحسين',
        'goal': None,
        'proposed_solution': None,
        'requirement_date': None,
        'month_label': None,
        'sprint': None,
        'execution_status': None,
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
    {
        'client_or_team': 'الفريق',
        'requirement_text': 'توجد ملاحظة سبق إرسالها قبل تحديث النسخة، والمتعلقة بالنص الظاهر "عرض الموظفين النشطون"، والصحيح لغويًا "عرض الموظفين النشطين".',
        'status': 'غير مرفوع',
        'priority': 'متوسطة',
        'requirement_type': 'تحسين',
        'goal': None,
        'proposed_solution': None,
        'requirement_date': None,
        'month_label': None,
        'sprint': None,
        'execution_status': None,
        'execution_date': None,
        'release_status': None,
        'comment': None,
    },
]


def fmt(value):
    return "—" if value in (None, "") else str(value)


def main():
    apply_changes = "--apply" in sys.argv

    existing_rows = fetchall(
        "SELECT Id AS id, RequirementText AS text FROM dbo.RequirementLog WHERE IsDeleted = 0"
    )
    existing_map = {}
    for row in existing_rows:
        key = normalize(row["text"])
        existing_map.setdefault(key, []).append(row["id"])

    print("=" * 70)
    print("مقارنة متطلبات ورقة (رصد التواجد) مع سجل المتطلبات في النظام")
    print("=" * 70)
    print(f"عدد المتطلبات في ملف الإكسل        : {len(EXCEL_REQUIREMENTS)}")
    print(f"عدد المتطلبات الموجودة حاليًا بالنظام : {len(existing_rows)}")
    print("-" * 70)

    present, missing = [], []
    for index, item in enumerate(EXCEL_REQUIREMENTS, start=1):
        key = normalize(item["requirement_text"])
        if key in existing_map:
            present.append((index, item, existing_map[key]))
        else:
            missing.append((index, item))

    print(f"موجود مسبقًا (لن يُلمس): {len(present)}")
    for index, item, ids in present:
        ids_text = "، ".join(str(i) for i in ids)
        dup = "  ← تنبيه: مكرر بالنظام أكثر من مرة" if len(ids) > 1 else ""
        print(f"  [موجود] #{index:2d} (Id={ids_text}) {normalize(item['requirement_text'])[:70]}...{dup}")

    print("-" * 70)
    print(f"ناقص وسيُضاف: {len(missing)}")
    for index, item in missing:
        print(f"  [ناقص ] #{index:2d} {normalize(item['requirement_text'])[:70]}...")
        print(f"          الحالة: {fmt(item['status'])} | الأولوية: {fmt(item['priority'])} | "
              f"النوع: {fmt(item['requirement_type'])} | التنفيذ: {fmt(item['execution_status'])} | "
              f"التاريخ: {fmt(item['requirement_date'])}")

    print("-" * 70)

    if not missing:
        print("النتيجة: كل متطلبات الملف موجودة بالفعل في النظام — ما فيه شي ناقص يُضاف.")
        return

    if not apply_changes:
        print("هذه معاينة فقط — لم تتم أي كتابة في قاعدة البيانات.")
        print("لتنفيذ الإضافة فعليًا، شغّل الأمر التالي:")
        print("    python sync_requirements_tawajud.py --apply")
        return

    admin_row = fetchone("SELECT TOP 1 Id AS id FROM dbo.Users WHERE Role=N'admin' ORDER BY Id")
    created_by = admin_row["id"] if admin_row else None

    added = 0
    for index, item in missing:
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
                item["requirement_type"], item["goal"], item["proposed_solution"],
                item["requirement_date"], item["month_label"], item["sprint"],
                item["execution_status"], item["execution_date"], item["release_status"],
                item["comment"], created_by,
            ),
        )
        print(f"  [أُضيف] #{index:2d} {normalize(item['requirement_text'])[:70]}...")
        added += 1

    print("-" * 70)
    print(f"تم بنجاح: أُضيف {added} متطلب جديد، وبقي {len(present)} متطلب موجود كما هو بدون أي تعديل.")


if __name__ == "__main__":
    main()
