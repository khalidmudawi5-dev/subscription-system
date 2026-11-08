"""الأدوار والصلاحيات (RBAC)."""
import threading

from flask import g

from db import execute, fetchall, fetchone

# ===========================================================================
# RBAC — الأدوار والصلاحيات (Phase 1 من تطوير CRM)
# ---------------------------------------------------------------------------
# طبقة صلاحيات إضافية فوق الأدوار الحالية (viewer/staff/manager/admin) دون أي
# تغيير على عمود dbo.Users.Role نفسه، وبدون حذف منطق الأدوار القديم — تُخزَّن
# الصلاحيات في جداول (Roles/Permissions/RolePermissions/UserPermissions) بحيث
# يمكن لاحقًا إنشاء أدوار مخصصة والتحكم باستثناءات لكل مستخدم من واجهة الإدارة.
# ===========================================================================


ROLE_RANK = {"viewer": 1, "staff": 2, "manager": 3, "admin": 4}


ROLE_LABELS = {"viewer": "مشاهدة فقط", "staff": "موظف متابعة", "manager": "مدير", "admin": "مدير النظام"}


# التبويبات/الوحدات (Modules) — تُستخدم لإظهار/إخفاء التبويب بالكامل من الشريط
# الجانبي ومنع الوصول المباشر عبر الرابط إن لم تكن لدى المستخدم صلاحية view.
MODULES = {
    "clients": "العملاء والاشتراكات",
    "leads": "الفرص",
    "quotes": "عروض الأسعار",
    "odoo_clients": "عملاء أودو",
    "support": "الدعم الفني",
    "reports": "التقارير",
    "settings": "إعدادات النظام",
    "users": "المستخدمون والصلاحيات",
    "requirements": "تقرير المتطلبات",
}


# الصلاحيات على مستوى الإجراء داخل كل وحدة (Action Level)
MODULE_ACTIONS = {
    "clients": [
        ("view", "عرض"), ("create", "إضافة"), ("edit", "تعديل"), ("delete", "حذف"),
        ("export", "تصدير"), ("contact", "تواصل (اتصال/واتساب/إيميل)"), ("assign", "إسناد لمسؤول"),
    ],
    "leads": [
        ("view", "عرض"), ("create", "إضافة"), ("edit", "تعديل"), ("delete", "حذف"),
        ("export", "تصدير"), ("contact", "تواصل"), ("assign", "إسناد لمسؤول"), ("change_status", "تغيير الحالة"),
    ],
    "quotes": [
        ("view", "عرض"), ("create", "إنشاء"), ("edit", "تعديل"), ("delete", "حذف"),
        ("send", "إرسال للعميل (إيميل/واتساب)"),
    ],
    "odoo_clients": [("view", "عرض")],
    "support": [("view", "عرض"), ("create", "إضافة"), ("change_status", "تغيير الحالة / إغلاق")],
    "reports": [("view", "عرض"), ("export", "تصدير")],
    "settings": [
        ("view", "عرض"), ("edit", "تعديل"),
        ("manage_integrations", "إدارة التكاملات (Odoo، الويب هوك...)"),
        ("system_control", "التحكم بالنظام (نسخ احتياطي/إعادة تشغيل/قاعدة البيانات)"),
    ],
    "users": [
        ("view", "عرض"), ("create", "إضافة"), ("edit", "تعديل"), ("delete", "حذف"),
        ("manage_permissions", "إدارة الأدوار والصلاحيات"),
    ],
    "requirements": [
        ("view", "عرض"), ("manage", "إضافة وتعديل وحذف"), ("export", "توليد التقرير"),
    ],
}


def _all_permission_keys():
    return [f"{module}.{action}" for module, actions in MODULE_ACTIONS.items() for action, _label in actions]


# الصلاحيات الافتراضية للأدوار الأساسية — مطابقة تمامًا لما كان يعمل به النظام
# سابقًا عبر require_role، حتى لا يفقد أي مستخدم حالي أي وصول كان يملكه.
_VIEWER_DEFAULT_PERMS = [
    "clients.view", "clients.export",
    "leads.view", "leads.export",
    "quotes.view",
    "odoo_clients.view",
    "support.view",
    "reports.view", "reports.export",
]


_STAFF_DEFAULT_PERMS = _VIEWER_DEFAULT_PERMS + [
    "clients.create", "clients.edit", "clients.contact", "clients.assign",
    "leads.create", "leads.edit", "leads.contact", "leads.assign", "leads.change_status",
    "support.create", "support.change_status",
    "quotes.create", "quotes.edit", "quotes.send",
]


_MANAGER_DEFAULT_PERMS = _STAFF_DEFAULT_PERMS + ["clients.delete", "quotes.delete"]


ROLE_DEFAULT_PERMISSIONS = {
    "viewer": _VIEWER_DEFAULT_PERMS,
    "staff": _STAFF_DEFAULT_PERMS,
    "manager": _MANAGER_DEFAULT_PERMS,
    "admin": _all_permission_keys(),
}


def seed_rbac_defaults():
    """يزرع الأدوار الأساسية، وكل مفاتيح الصلاحيات المعروفة، والصلاحيات الافتراضية
    لكل دور — بشكل متكرر وآمن (idempotent) تمامًا مثل بقية دوال التهيئة في db.py.
    يُزرع لكل دور صلاحياته الافتراضية مرة واحدة فقط (أول مرة لا يوجد له أي صف في
    RolePermissions) حتى لا يُستبدل أي تخصيص لاحق يجريه المدير عند إعادة التشغيل."""
    for role_name, label in ROLE_LABELS.items():
        if not fetchone("SELECT 1 AS x FROM dbo.Roles WHERE Name=?", (role_name,)):
            execute("INSERT INTO dbo.Roles(Name,Label,IsSystem) VALUES(?,?,1)", (role_name, label))

    for perm_key in _all_permission_keys():
        if fetchone("SELECT 1 AS x FROM dbo.Permissions WHERE PermKey=?", (perm_key,)):
            continue
        module, action = perm_key.split(".", 1)
        action_label = dict(MODULE_ACTIONS[module]).get(action, action)
        execute(
            "INSERT INTO dbo.Permissions(PermKey,Module,Action,Label) VALUES(?,?,?,?)",
            (perm_key, module, action, f"{MODULES[module]} — {action_label}"),
        )

    for role_name, perm_keys in ROLE_DEFAULT_PERMISSIONS.items():
        existing = fetchone("SELECT COUNT(*) AS c FROM dbo.RolePermissions WHERE RoleName=?", (role_name,))
        if existing and existing["c"] > 0:
            continue
        for perm_key in perm_keys:
            execute("INSERT INTO dbo.RolePermissions(RoleName,PermKey) VALUES(?,?)", (role_name, perm_key))

    # وحدة "عروض الأسعار" أُضيفت بعد زرع صلاحيات الأدوار الحالية، فتُمنح صلاحياتها
    # الافتراضية للأدوار الموجودة مرة واحدة فقط (علامة rbac_quotes_granted) — بعدها
    # أي تعديل يجريه المدير على صلاحيات الدور يبقى كما هو.
    if not fetchone("SELECT 1 AS x FROM dbo.AppSettings WHERE SettingKey=N'rbac_quotes_granted'"):
        for role_name, perm_keys in ROLE_DEFAULT_PERMISSIONS.items():
            for perm_key in perm_keys:
                if not perm_key.startswith("quotes."):
                    continue
                if not fetchone("SELECT 1 AS x FROM dbo.RolePermissions WHERE RoleName=? AND PermKey=?", (role_name, perm_key)):
                    execute("INSERT INTO dbo.RolePermissions(RoleName,PermKey) VALUES(?,?)", (role_name, perm_key))
        execute("INSERT INTO dbo.AppSettings(SettingKey,SettingValue) VALUES(N'rbac_quotes_granted',N'1')")


_rbac_seeded = False


_rbac_seed_lock = threading.Lock()


def _load_permission_set(user):
    try:
        role_perms = {
            row["PermKey"] for row in fetchall(
                "SELECT PermKey FROM dbo.RolePermissions WHERE RoleName=?", (user["role"],)
            )
        }
        overrides = fetchall(
            "SELECT PermKey, Effect FROM dbo.UserPermissions WHERE UserId=?", (user["id"],)
        )
    except Exception:
        return None
    for row in overrides:
        if row["Effect"] == "allow":
            role_perms.add(row["PermKey"])
        else:
            role_perms.discard(row["PermKey"])
    return role_perms


def has_permission(user, perm_key):
    """يتحقق من صلاحية المستخدم لمفتاح 'وحدة.إجراء'. مدير النظام (admin) يملك كل
    الصلاحيات دائمًا (superuser) حتى لا يقع أي قفل كامل للنظام بالخطأ."""
    if not user:
        return False
    if user.get("role") == "admin":
        return True
    if not hasattr(g, "_perm_set"):
        g._perm_set = _load_permission_set(user)
    if g._perm_set is None:
        # فشل عابر (غالبًا أثناء إقلاع النظام قبل اكتمال إنشاء جداول الصلاحيات) —
        # نتصرف بأمان: نمنع الوصول لغير المدير بدل السماح بشكل غير مقصود.
        return False
    return perm_key in g._perm_set


def _ensure_rbac_seeded():
    global _rbac_seeded
    if _rbac_seeded:
        return
    with _rbac_seed_lock:
        if _rbac_seeded:
            return
        try:
            seed_rbac_defaults()
            _rbac_seeded = True
        except Exception:
            # جداول RBAC قد لا تكون جاهزة بعد أثناء إقلاع الخادم بالخلفية —
            # ستتم إعادة المحاولة تلقائيًا مع الطلب التالي دون كسر هذا الطلب.
            pass
