"""مراحل التذكير التلقائي — دالة مستقلة بدون أي اعتماديات حتى تستخدمها خدمة الإشعارات
وصفحة الإعدادات معًا (ds/__init__.py لا يستورد شيئًا، فاستيرادها خفيف)."""


def parse_reminder_stages(value, default=(1,)):
    """مراحل التذكير من نص مثل "30,14,7,1" (يقبل الفاصلة العربية والأرقام العربية).

    رقم واحد (الإعداد القديم) يبقى يعمل كما هو. يرجع قائمة مرتبة تنازليًا بدون تكرار،
    بحد أقصى 6 مراحل، كل مرحلة بين 0 و 365 يوم."""
    text = str(value if value is not None else "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩،", "0123456789,"))
    stages = set()
    for part in text.replace(" ", ",").split(","):
        part = part.strip()
        if part.isdigit() and 0 <= int(part) <= 365:
            stages.add(int(part))
    return sorted(stages, reverse=True)[:6] or list(default)
