"""المستخدمون والأدوار والصلاحيات."""
import re
from urllib.parse import quote

from flask import Response, abort, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash

from db import execute, execute_many, fetchall, fetchone
from ds.rbac import ROLE_RANK, _all_permission_keys, has_permission
from ds.security import _password_fingerprint, audit, current_user, login_required, require_permission
from ds.web import app


def get_roles():
    return fetchall("SELECT Id AS id, Name AS name, Label AS label, IsSystem AS is_system FROM dbo.Roles ORDER BY IsSystem DESC, Label")


def valid_role_names():
    return {r["name"] for r in get_roles()}


def get_role_permissions_matrix():
    """{role_name: set(perm_key)} لكل الأدوار — تُستخدم في مصفوفة تحرير الصلاحيات."""
    matrix = {}
    for row in fetchall("SELECT RoleName, PermKey FROM dbo.RolePermissions"):
        matrix.setdefault(row["RoleName"], set()).add(row["PermKey"])
    return matrix


def get_user_permission_overrides(user_id):
    return fetchall("SELECT PermKey, Effect FROM dbo.UserPermissions WHERE UserId=? ORDER BY PermKey", (user_id,))


def _users_accounts_context():
    rows = fetchall("""
        SELECT Id AS id,Name AS name,Email AS email,Role AS role,IsActive AS active,
               CreatedAt AS created_at,CONVERT(varchar(16), LastLogin, 120) AS last_login,
               TotpEnabled AS totp_enabled
        FROM dbo.Users ORDER BY CreatedAt DESC
    """)
    overrides_count = {}
    user_overrides = {}
    for row in fetchall("SELECT UserId, PermKey, Effect FROM dbo.UserPermissions"):
        user_overrides.setdefault(row["UserId"], {})[row["PermKey"]] = row["Effect"]
        overrides_count[row["UserId"]] = overrides_count.get(row["UserId"], 0) + 1
    return dict(users=rows, roles=get_roles(), overrides_count=overrides_count, user_overrides=user_overrides)


def _users_accounts_fragment_response(toast_message=None, toast_category="success"):
    html = render_template("_users_accounts_panel.html", **_users_accounts_context())
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


def _users_roles_context():
    return dict(roles=get_roles(), role_perms=get_role_permissions_matrix())


def _users_roles_fragment_response(toast_message=None, toast_category="success"):
    html = render_template("_users_roles_panel.html", **_users_roles_context())
    resp = Response(html, mimetype="text/html")
    if toast_message:
        resp.headers["X-Toast-Message"] = quote(toast_message)
        resp.headers["X-Toast-Category"] = toast_category
    return resp


@app.get("/users/accounts-panel")
@login_required
@require_permission("users.view")
def users_accounts_panel():
    """يعيد فقرة جدول الحسابات فقط — تُستخدم لتحديث الجدول بعد تعديل مستخدم من
    النافذة المنبثقة بدون تحميل الصفحة كاملة."""
    return _users_accounts_fragment_response()


@app.route("/users", methods=["GET", "POST"])
@login_required
@require_permission("users.view")
def users():
    if request.method == "POST":
        if not has_permission(current_user(), "users.create"):
            abort(403)
        is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
        f = request.form
        name = f.get("name", "").strip()
        email = f.get("email", "").strip().lower()
        password = f.get("password", "")
        role = f.get("role", "staff")
        if not name or "@" not in email or len(password) < 8 or role not in valid_role_names():
            message, category = "تحقق من الاسم والبريد وكلمة المرور والصلاحية.", "error"
        elif not _can_manage_user(current_user(), None, role):
            message, category = "فقط مدير النظام يقدر ينشئ حساب مدير نظام.", "error"
        else:
            try:
                execute("""
                    INSERT INTO dbo.Users(Name,Email,PasswordHash,Role,IsActive)
                    VALUES(?,?,?,?,1)
                """, (name, email, generate_password_hash(password), role))
                message, category = "تم إنشاء المستخدم.", "success"
            except Exception:
                message, category = "البريد مستخدم مسبقًا أو تعذر إنشاء المستخدم.", "error"
        if is_ajax:
            return _users_accounts_fragment_response(message, category)
        flash(message, category)
        return redirect(url_for("users"))

    active_tab = request.args.get("tab", "users")
    ctx = {**_users_accounts_context(), **_users_roles_context()}
    return render_template("users.html", active_tab=active_tab, **ctx)


@app.post("/users/roles/create")
@login_required
@require_permission("users.manage_permissions")
def role_create():
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    name = (request.form.get("name") or "").strip().lower()
    label = (request.form.get("label") or "").strip()
    name = re.sub(r"[^a-z0-9_]+", "_", name).strip("_")
    if not name or not label:
        message, category = "اسم الدور (بالإنجليزية) والاسم الظاهر مطلوبان.", "error"
    elif name in ROLE_RANK:
        message, category = "هذا الاسم محجوز لأحد الأدوار الأساسية، اختر اسمًا آخر.", "error"
    else:
        try:
            execute("INSERT INTO dbo.Roles(Name,Label,IsSystem) VALUES(?,?,0)", (name, label))
            audit("إنشاء دور مخصص", "role", None, label)
            message, category = "تم إنشاء الدور. حدّد صلاحياته من مصفوفة الصلاحيات أدناه.", "success"
        except Exception:
            message, category = "تعذر إنشاء الدور (قد يكون الاسم مستخدمًا مسبقًا).", "error"
    if is_ajax:
        return _users_roles_fragment_response(message, category)
    flash(message, category)
    return redirect(url_for("users", tab="roles"))


def _target_user_role(user_id):
    row = fetchone("SELECT Role AS role FROM dbo.Users WHERE Id=?", (user_id,))
    return row["role"] if row else None


def _can_manage_user(me, target_role, new_role=None):
    """مدير النظام (admin) فقط يقدر يعدّل حساب admin آخر أو يمنح دور admin.
    بدون هذا الشرط، من يملك صلاحية users.edit (لو أُعطيت لدور مخصص) يقدر يرفع
    حساب أي شخص — أو حسابًا آخر يتحكم به — إلى مدير النظام أو يغيّر كلمة مرور المدير."""
    if me and me.get("role") == "admin":
        return True
    return target_role != "admin" and new_role != "admin"


def _ajax_or_redirect(message, category, endpoint, **kwargs):
    """يرجع استجابة AJAX خفيفة (بدون تحديث الصفحة) عند الطلبات المرسلة عبر
    fetch (X-Requested-With)، وإلا يسلك السلوك الأصلي المضمون: flash + redirect
    كامل — نفس مبدأ التحديث الجزئي المطبّق على قوائم الفرز والملاحظات."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return jsonify({"message": message, "category": category})
    flash(message, category)
    return redirect(url_for(endpoint, **kwargs))


@app.post("/users/roles/<role_name>/permissions")
@login_required
@require_permission("users.manage_permissions")
def role_permissions_save(role_name):
    if role_name not in valid_role_names():
        abort(404)
    me = current_user()
    if me["role"] != "admin" and role_name == me["role"]:
        # تعديل صلاحيات الدور الذي يحمله المستخدم نفسه = منح نفسه صلاحيات إضافية
        return _ajax_or_redirect("لا يمكنك تعديل صلاحيات الدور الذي يحمله حسابك.", "error", "users", tab="roles")
    selected = set(request.form.getlist("perm"))
    valid_keys = set(_all_permission_keys())
    selected &= valid_keys
    statements = [("DELETE FROM dbo.RolePermissions WHERE RoleName=?", (role_name,))]
    for perm_key in selected:
        statements.append(("INSERT INTO dbo.RolePermissions(RoleName,PermKey) VALUES(?,?)", (role_name, perm_key)))
    execute_many(statements)
    audit("تعديل صلاحيات دور", "role", None, role_name)
    return _ajax_or_redirect("تم حفظ صلاحيات الدور بنجاح.", "success", "users", tab="roles")


@app.post("/users/<int:user_id>/permissions")
@login_required
@require_permission("users.manage_permissions")
def user_permissions_save(user_id):
    me = current_user()
    if me["role"] != "admin" and (me["id"] == user_id or not _can_manage_user(me, _target_user_role(user_id))):
        return _ajax_or_redirect("ليست لديك صلاحية تعديل صلاحيات هذا الحساب.", "error", "users")
    valid_keys = set(_all_permission_keys())
    statements = [("DELETE FROM dbo.UserPermissions WHERE UserId=?", (user_id,))]
    for perm_key in valid_keys:
        effect = (request.form.get(f"override__{perm_key}") or "default").strip()
        if effect in ("allow", "deny"):
            statements.append((
                "INSERT INTO dbo.UserPermissions(UserId,PermKey,Effect) VALUES(?,?,?)",
                (user_id, perm_key, effect),
            ))
    execute_many(statements)
    audit("تعديل صلاحيات مستخدم", "user", user_id, None)
    return _ajax_or_redirect("تم حفظ الصلاحيات الإضافية للمستخدم.", "success", "users")


@app.post("/users/<int:user_id>/toggle")
@login_required
@require_permission("users.edit")
def user_toggle(user_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    me = current_user()
    if me["id"] == user_id:
        if is_ajax:
            return _users_accounts_fragment_response("لا يمكنك إيقاف حسابك الحالي.", "error")
        flash("لا يمكنك إيقاف حسابك الحالي.", "error")
        return redirect(url_for("users"))
    if not _can_manage_user(me, _target_user_role(user_id)):
        if is_ajax:
            return _users_accounts_fragment_response("فقط مدير النظام يقدر يغيّر حالة حساب مدير النظام.", "error")
        flash("فقط مدير النظام يقدر يغيّر حالة حساب مدير النظام.", "error")
        return redirect(url_for("users"))
    execute("UPDATE dbo.Users SET IsActive=CASE WHEN IsActive=1 THEN 0 ELSE 1 END WHERE Id=?", (user_id,))
    if is_ajax:
        return _users_accounts_fragment_response("تم تحديث حالة الحساب.", "success")
    return redirect(url_for("users"))


@app.post("/users/<int:user_id>/reset-password")
@login_required
@require_permission("users.edit")
def reset_password(user_id):
    password = request.form.get("password", "")
    if not _can_manage_user(current_user(), _target_user_role(user_id)):
        flash("فقط مدير النظام يقدر يغيّر كلمة مرور مدير النظام.", "error")
    elif len(password) < 8:
        flash("كلمة المرور الجديدة لا تقل عن 8 أحرف.", "error")
    else:
        new_hash = generate_password_hash(password)
        execute("UPDATE dbo.Users SET PasswordHash=? WHERE Id=?", (new_hash, user_id))
        if session.get("user_id") == user_id:
            session["pwf"] = _password_fingerprint(new_hash)  # يبقى المستخدم داخل جلسته الحالية فقط
        audit("تغيير كلمة مرور مستخدم", "user", user_id, None)
        flash("تم تغيير كلمة المرور.", "success")
    return redirect(url_for("users"))


@app.post("/users/<int:user_id>/edit")
@login_required
@require_permission("users.edit")
def user_edit(user_id):
    is_ajax = request.headers.get("X-Requested-With") == "XMLHttpRequest"
    f = request.form
    name = f.get("name", "").strip()
    email = f.get("email", "").strip().lower()
    role = f.get("role", "staff")
    password = f.get("password", "").strip()

    def respond(message, category):
        if is_ajax:
            return jsonify({"message": message, "category": category})
        flash(message, category)
        return redirect(url_for("users"))

    if not name or "@" not in email or role not in valid_role_names():
        return respond("تحقق من الاسم والبريد والصلاحية.", "error")
    if password and len(password) < 8:
        return respond("كلمة المرور الجديدة لا تقل عن 8 أحرف.", "error")

    me = current_user()
    if me["id"] == user_id and role != me["role"]:
        return respond("لا يمكنك تغيير صلاحية حسابك الحالي.", "error")
    if not _can_manage_user(me, _target_user_role(user_id), role):
        return respond("فقط مدير النظام يقدر يعدّل حساب مدير النظام أو يمنح دور مدير النظام.", "error")

    try:
        if password:
            new_hash = generate_password_hash(password)
            execute("""
                UPDATE dbo.Users SET Name=?,Email=?,Role=?,PasswordHash=? WHERE Id=?
            """, (name, email, role, new_hash, user_id))
            if me["id"] == user_id:
                session["pwf"] = _password_fingerprint(new_hash)
        else:
            execute("""
                UPDATE dbo.Users SET Name=?,Email=?,Role=? WHERE Id=?
            """, (name, email, role, user_id))
        audit("تعديل مستخدم", "user", user_id, name)
        return respond("تم حفظ تعديلات المستخدم.", "success")
    except Exception:
        return respond("البريد مستخدم مسبقًا أو تعذر حفظ التعديلات.", "error")
