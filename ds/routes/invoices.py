"""الفواتير الضريبية: عرض الفاتورة وطباعتها وتحميلها PDF مع QR Code حسب متطلبات ZATCA (المرحلة الأولى)."""
import io
import subprocess

from flask import Response, abort, flash, redirect, render_template, request, send_file, url_for
from markupsafe import Markup, escape

import invoice_service as isvc
import odoo_invoice_sync
import quote_service as qsvc
from db import fetchone
from ds.hijri import hijri_text
from ds.common import _report_browser_executable
from ds.security import audit, login_required, require_permission
from ds.settings_store import get_setting, system_settings
from ds.web import app


def _seller():
    s = system_settings()
    return {
        "name": s.get("quote_company_name") or s.get("organization_name") or "",
        "vat": s.get("quote_vat_number", ""), "cr": s.get("quote_cr", ""),
        "address": s.get("quote_address", ""), "phone": s.get("quote_phone", ""),
        "email": s.get("quote_email", ""), "website": s.get("quote_website", ""),
    }


def _invoice_row(invoice_id):
    return fetchone("""
        SELECT i.Id AS id, i.ClientId AS client_id, i.SubscriptionId AS subscription_id,
               i.InvoiceNumber AS invoice_number, i.Amount AS amount, i.Currency AS currency,
               i.PaymentReference AS payment_reference, i.Source AS source,
               CONVERT(varchar(19), COALESCE(i.IssuedAt, i.CreatedAt), 126) AS issued_at,
               i.SubtotalAmount AS subtotal_amount, i.VatRate AS vat_rate, i.VatAmount AS vat_amount,
               i.InvoiceType AS invoice_type, i.Description AS description,
               i.OdooMoveId AS odoo_move_id, i.OdooSyncError AS odoo_sync_error,
               c.CompanyName AS buyer_name, c.CompanyNameEn AS buyer_name_en, c.VatNumber AS buyer_vat,
               c.CommercialRegistration AS buyer_cr, c.Email AS buyer_email, c.Mobile AS buyer_mobile,
               s.Product AS product, s.StartDate AS start_date, s.EndDate AS end_date
        FROM dbo.Invoices i
        JOIN dbo.Clients c ON c.Id = i.ClientId
        LEFT JOIN dbo.Subscriptions s ON s.Id = i.SubscriptionId
        WHERE i.Id = ?
    """, (invoice_id,))


def invoice_view(row):
    """يجهّز بيانات الفاتورة للعرض. الفواتير القديمة (قبل حفظ تفصيل الضريبة) تُحسب من الإعدادات."""
    if row.get("vat_amount") is not None and row.get("subtotal_amount") is not None:
        subtotal, vat, total = (isvc._dec(row["subtotal_amount"]), isvc._dec(row["vat_amount"]), isvc._dec(row["amount"]))
        rate = isvc._dec(row.get("vat_rate"), "15")
    else:
        rate = isvc._dec(get_setting("quote_vat_rate"), "15")
        # المبلغ المحفوظ في الفواتير القديمة هو المبلغ المدفوع فعلًا، فيُعامل كإجمالي شامل الضريبة
        subtotal, vat, total = isvc.split_vat(row.get("amount"), rate, amount_includes_vat=True)
    inv_type = row.get("invoice_type") or isvc.invoice_type_for(row.get("buyer_vat"))
    title_ar, title_en = isvc.INVOICE_TYPE_LABELS.get(inv_type, isvc.INVOICE_TYPE_LABELS[isvc.INVOICE_TYPE_SIMPLIFIED])
    seller = _seller()
    issued_at = row.get("issued_at") or ""
    qr_payload = isvc.zatca_qr_payload(seller["name"], seller["vat"], issued_at, total, vat)
    description = row.get("description")
    if not description:
        description = f"اشتراك {row.get('product')}" if row.get("product") else "خدمات اشتراك"
        if row.get("start_date") and row.get("end_date"):
            description += f" من \u2066{row['start_date']}\u2069 إلى \u2066{row['end_date']}\u2069"
    rate_label = f"{rate.normalize():f}"
    return {
        "id": row["id"], "client_id": row["client_id"], "number": row["invoice_number"],
        "type": inv_type, "title_ar": title_ar, "title_en": title_en,
        "issued_date": issued_at[:10], "issued_time": issued_at[11:16], "issued_hijri": hijri_text(issued_at[:10]),
        "currency": row.get("currency") or "SAR", "payment_reference": row.get("payment_reference") or "",
        "source": row.get("source") or "", "description": description,
        # التواريخ داخل الوصف معزولة (U+2066..U+2069) حتى لا ينقلب ترتيبها داخل النص العربي
        "description_html": Markup(str(escape(description))
                                   .replace("\u2066", '<bdi dir="ltr" class="nowrap">').replace("\u2069", "</bdi>")),
        "subtotal": f"{subtotal:,.2f}", "vat": f"{vat:,.2f}", "total": f"{total:,.2f}", "vat_rate": rate_label,
        "buyer": {
            "name": row.get("buyer_name") or "", "name_en": row.get("buyer_name_en") or "",
            "vat": row.get("buyer_vat") or "", "cr": row.get("buyer_cr") or "",
            "email": row.get("buyer_email") or "", "mobile": row.get("buyer_mobile") or "",
        },
        "seller": seller,
        "qr_payload": qr_payload,
        "qr_uri": isvc.qr_svg_data_uri(qr_payload),
        "seller_missing_vat": not seller["vat"] or not seller["name"],
        "odoo_move_id": row.get("odoo_move_id"), "odoo_sync_error": row.get("odoo_sync_error") or "",
    }


def _render_invoice(inv, for_pdf, portal=False):
    return render_template("invoice_pdf.html", inv=inv, assets=qsvc.pdf_assets(), for_pdf=for_pdf, portal=portal)


@app.get("/invoices/<int:invoice_id>")
@login_required
@require_permission("clients.view")
def invoice_print(invoice_id):
    row = _invoice_row(invoice_id)
    if not row:
        abort(404)
    return _render_invoice(invoice_view(row), for_pdf=False)


@app.get("/invoices/<int:invoice_id>/pdf")
@login_required
@require_permission("clients.view")
def invoice_pdf(invoice_id):
    row = _invoice_row(invoice_id)
    if not row:
        abort(404)
    inv = invoice_view(row)
    try:
        pdf = qsvc.html_to_pdf(_render_invoice(inv, for_pdf=True), _report_browser_executable())
    except Exception as exc:
        msg = ("استغرق إنشاء PDF وقتًا أطول من المتوقع. حاول مرة أخرى."
               if isinstance(exc, subprocess.TimeoutExpired) else f"تعذر إنشاء ملف PDF: {exc}")
        if request.args.get("download") == "1":
            return Response(msg, status=500, mimetype="text/plain; charset=utf-8")
        flash(msg, "error")
        return redirect(url_for("client_details", client_id=inv["client_id"]))
    return send_file(io.BytesIO(pdf), mimetype="application/pdf",
                     as_attachment=request.args.get("download") == "1",
                     download_name=f"{inv['number']}.pdf")


@app.post("/invoices/<int:invoice_id>/odoo")
@login_required
@require_permission("clients.edit")
def invoice_push_odoo(invoice_id):
    """إرسال الفاتورة يدويًا لمحاسبة Odoo (فاتورة عميل كمسودة)."""
    row = _invoice_row(invoice_id)
    if not row:
        abort(404)
    try:
        move_id = odoo_invoice_sync.push_invoice(invoice_id, system_settings())
        audit("إرسال فاتورة إلى Odoo", "invoice", invoice_id, f"Odoo account.move #{move_id}")
        flash(f"تم إرسال الفاتورة إلى Odoo (رقمها هناك: {move_id}) كمسودة.", "success")
    except Exception as exc:
        flash(f"تعذر الإرسال إلى Odoo: {exc}", "error")
    return redirect(url_for("invoice_print", invoice_id=invoice_id))
