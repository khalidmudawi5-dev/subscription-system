"""حساب المستخدم: الأمان والتحقق الثنائي (2FA) بتطبيق مصادقة على الجوال."""
from flask import abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

import invoice_service as isvc
from db import execute, fetchone
from ds import secret_box, totp
from ds.security import audit, current_user, login_required, require_permission, security_log
from ds.settings_store import get_setting
from ds.web import app


def _totp_row(user_id):
    return fetchone("SELECT TotpEnabled AS enabled, TotpSecret AS secret, PasswordHash AS password_hash "
                    "FROM dbo.Users WHERE Id=?", (user_id,)) or {}


@app.route("/account/security", methods=["GET", "POST"])
@login_required
def account_security():
    user = current_user()
    row = _totp_row(user["id"])
    enabled = bool(row.get("enabled"))
    if request.method == "POST":
        action = request.form.get("action")
        if action == "start" and not enabled:
            session["totp_pending"] = totp.generate_secret()
        elif action == "confirm" and not enabled:
            secret = session.get("totp_pending")
            if secret and totp.verify(secret, request.form.get("code")):
                execute("UPDATE dbo.Users SET TotpSecret=?, TotpEnabled=1 WHERE Id=?",
                        (secret_box.encrypt(secret), user["id"]))
                session.pop("totp_pending", None)
                session.pop("must_enroll_2fa", None)
                audit("تفعيل التحقق الثنائي", "user", user["id"], None)
                security_log("2FA_ENABLED", user["email"])
                flash("تم تفعيل التحقق الثنائي ✔ — من الدخول القادم سيُطلب رمز التطبيق.", "success")
                return redirect(url_for("account_security"))
            flash("الرمز غير صحيح. تأكد أن وقت الجوال مضبوط وأدخل الرمز الحالي من التطبيق.", "error")
        elif action == "disable" and enabled:
            if get_setting("require_2fa_admins") == "1" and user.get("role") == "admin":
                flash("التحقق الثنائي إلزامي لمدراء النظام ولا يمكن إيقافه.", "error")
            elif not check_password_hash(row.get("password_hash") or "", request.form.get("password", "")):
                flash("كلمة المرور غير صحيحة.", "error")
            elif not totp.verify(secret_box.decrypt(row.get("secret") or ""), request.form.get("code")):
                flash("رمز التحقق غير صحيح.", "error")
            else:
                execute("UPDATE dbo.Users SET TotpSecret=NULL, TotpEnabled=0 WHERE Id=?", (user["id"],))
                audit("إيقاف التحقق الثنائي", "user", user["id"], None)
                security_log("2FA_DISABLED", user["email"])
                flash("تم إيقاف التحقق الثنائي.", "success")
            return redirect(url_for("account_security"))
        elif action == "cancel":
            session.pop("totp_pending", None)
            return redirect(url_for("account_security"))

    pending = None if enabled else session.get("totp_pending")
    qr_uri = ""
    if pending:
        issuer = get_setting("system_name") or "DS"
        qr_uri = isvc.qr_svg_data_uri(totp.provisioning_uri(pending, user["email"], issuer), scale=5)
    return render_template("account_security.html", enabled=enabled, pending=pending,
                           pending_pretty=totp.pretty_secret(pending) if pending else "", qr_uri=qr_uri,
                           must_enroll=bool(session.get("must_enroll_2fa")))


@app.post("/users/<int:user_id>/reset-2fa")
@login_required
@require_permission("users.edit")
def user_reset_2fa(user_id):
    """إلغاء التحقق الثنائي لمستخدم فقد جواله — فقط مدير النظام يقدر يلغيه لحساب مدير نظام."""
    from ds.routes.users import _can_manage_user, _target_user_role
    target_role = _target_user_role(user_id)
    if target_role is None:
        abort(404)
    if not _can_manage_user(current_user(), target_role):
        flash("فقط مدير النظام يقدر يلغي التحقق الثنائي لمدير نظام.", "error")
    else:
        execute("UPDATE dbo.Users SET TotpSecret=NULL, TotpEnabled=0 WHERE Id=?", (user_id,))
        audit("إلغاء التحقق الثنائي لمستخدم", "user", user_id, None)
        flash("تم إلغاء التحقق الثنائي لهذا المستخدم. يقدر يفعّله من جديد بعد الدخول.", "success")
    return redirect(url_for("users"))
