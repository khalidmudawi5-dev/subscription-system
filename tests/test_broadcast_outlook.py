"""الإرسال اليدوي لإشعارات المشتركين من Outlook (Bcc) عند تعطل SMTP."""
import email
import sys
import types
from email import policy

import pytest

CAMP = {"id": 7, "subject": "إشعار تحديث نظام {النظام}", "body": "سيتم تحديث نظام {النظام} يا {اسم العميل}."}


def _rows(n, product="رصد التواجد", start=1, status_ok=True):
    return [{"id": start + i, "client_id": 100 + i, "company": f"شركة {i}", "product": product,
             "recipient": f"c{start + i}@example.com"} for i in range(n)]


@pytest.fixture
def bc(app_module, monkeypatch):
    """وحدة الإشعارات + مستخدم مسجّل + بيانات وهمية قابلة للتغيير."""
    client = app_module.app.test_client()
    user = {"id": 1, "name": "U", "email": "u@example.com", "role": "admin", "active": 1, "password_hash": "h"}
    state = {"rows": _rows(2), "executed": []}
    mod = sys.modules["ds.routes.broadcasts"]

    def fetchone(sql, params=()):
        if "FROM dbo.Users WHERE Id" in sql:
            return dict(user)
        if "FROM dbo.BroadcastCampaigns" in sql:
            return dict(CAMP, status="فشل", kind="update", channels="email", created_at=None,
                        finished_at=None, created_by="U")
        return {}

    def fetchall(sql, params=()):
        if "Status IN (N'failed', N'pending')" in sql:
            return [dict(r) for r in state["rows"]]
        return []

    app_module.fetchone = fetchone
    app_module.fetchall = fetchall
    app_module.users_exist = lambda: True
    app_module.execute_many = lambda statements: state["executed"].extend(statements)
    app_module.execute = lambda *a, **k: 1
    app_module.audit = lambda *a, **k: None
    cfg = {"smtp_sender_email": "ds@worldofss.com", "smtp_sender_name": "DS"}
    monkeypatch.setattr(mod, "nsvc", types.SimpleNamespace(
        _settings=lambda: cfg, polish_message=lambda msg, c, body, html=None: msg))
    with client.session_transaction() as s:
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("h")
        s["_csrf_token"] = "t"
    return types.SimpleNamespace(client=client, mod=mod, state=state)


def test_batches_group_by_system_and_split_by_100(bc):
    rows = _rows(150, "رصد التواجد") + _rows(3, "رصد الفوترة", start=1000)
    rows.append(dict(rows[0], id=9999, recipient="C1@Example.com"))  # نفس الإيميل لاشتراك ثانٍ
    with bc.mod.app.test_request_context():
        batches = bc.mod._outlook_batches(CAMP, rows)
    assert [(b["product"], len(b["emails"])) for b in batches] == [("رصد التواجد", 100), ("رصد التواجد", 50), ("رصد الفوترة", 3)]
    all_emails = [e.lower() for b in batches for e in b["emails"]]
    assert len(all_emails) == len(set(all_emails))           # لا أحد يستلم الرسالة مرتين
    assert batches[0]["ids"][:2] == [1, 9999]                  # الصفّان يُعلَّمان معًا
    assert batches[0]["subject"] == "إشعار تحديث نظام رصد التواجد"
    assert "{" not in batches[0]["body"] and "رصد التواجد" in batches[0]["body"]
    assert batches[0]["body"].startswith("عملاءنا الأعزاء،")


def test_detail_page_shows_outlook_section(bc):
    page = bc.client.get("/broadcasts/7").get_data(as_text=True)
    assert "إرسال من Outlook" in page and "c1@example.com; c2@example.com" in page


def test_outlook_section_hidden_while_sending(bc):
    with bc.mod._broadcast_lock:
        bc.mod._broadcast_running.add(7)
    try:
        page = bc.client.get("/broadcasts/7").get_data(as_text=True)
    finally:
        bc.mod._broadcast_running.discard(7)
    assert "إرسال من Outlook" not in page


def test_eml_has_bcc_and_unsent_flag(bc):
    resp = bc.client.get("/broadcasts/7/outlook.eml?ids=1,2")
    assert resp.status_code == 200 and resp.mimetype == "message/rfc822"
    msg = email.message_from_bytes(resp.data, policy=policy.default)
    assert msg["X-Unsent"] == "1"
    assert msg["To"] == "ds@worldofss.com"
    assert msg["Bcc"] == "c1@example.com, c2@example.com"
    assert msg["Subject"] == "إشعار تحديث نظام رصد التواجد"
    assert "c1@example.com" not in (msg["To"] or "") + (msg["Cc"] or "")


def test_eml_only_includes_requested_unsent_ids(bc):
    msg = email.message_from_bytes(bc.client.get("/broadcasts/7/outlook.eml?ids=2,555").data, policy=policy.default)
    assert msg["Bcc"] == "c2@example.com"
    assert bc.client.get("/broadcasts/7/outlook.eml?ids=555").status_code == 404


def test_mark_sent_updates_only_given_recipients_and_adds_notes(bc):
    resp = bc.client.post("/broadcasts/7/outlook/mark-sent", data={"csrf_token": "t", "ids": "1"})
    assert resp.status_code == 302
    updates = [p for sql, p in bc.state["executed"] if sql.startswith("UPDATE dbo.BroadcastRecipients")]
    notes = [p for sql, p in bc.state["executed"] if "ClientNotes" in sql]
    assert [p[1] for p in updates] == [1]
    assert all("Status IN (N'failed', N'pending')" in sql for sql, _ in bc.state["executed"] if sql.startswith("UPDATE"))
    assert notes and notes[0][0] == 100 and "من Outlook" in notes[0][2]


def test_mark_sent_requires_csrf(bc):
    assert bc.client.post("/broadcasts/7/outlook/mark-sent", data={"ids": "1"}).status_code == 400
    assert bc.state["executed"] == []


def test_compose_links_put_clients_in_bcc(bc):
    from urllib.parse import parse_qs, urlsplit
    links = bc.mod._compose_links("ds@worldofss.com", ["a@x.com", "b@y.com"], "إشعار تحديث نظام رصد", "سطر 1\nسطر 2")
    owa = urlsplit(links["owa_url"])
    assert owa.netloc == "outlook.office.com" and owa.path == "/mail/0/deeplink/compose"
    q = parse_qs(owa.query)
    assert q["to"] == ["ds@worldofss.com"] and q["bcc"] == ["a@x.com,b@y.com"]
    assert q["subject"] == ["إشعار تحديث نظام رصد"] and "body" not in q  # الرسالة المصمّمة تُلصق يدويًا
    mailto = urlsplit(links["mailto_url"])
    assert mailto.scheme == "mailto" and mailto.path == "ds@worldofss.com"
    mq = parse_qs(mailto.query)
    assert mq["bcc"] == ["a@x.com,b@y.com"] and "cc" not in mq and mq["body"] == ["سطر 1\r\nسطر 2"]


def test_mailto_hidden_when_too_long(bc):
    many = [f"client{i}@example.com" for i in range(100)]
    links = bc.mod._compose_links("ds@worldofss.com", many, "موضوع", "نص " * 200)
    assert links["mailto_url"] == "" and links["owa_url"]


def test_detail_page_has_compose_buttons(bc):
    page = bc.client.get("/broadcasts/7").get_data(as_text=True)
    assert "outlook.office.com/mail/0/deeplink/compose" in page and 'href="mailto:' in page


def test_open_button_copies_emails_for_bcc(bc):
    page = bc.client.get("/broadcasts/7").get_data(as_text=True)
    assert 'data-ol-open="c1@example.com; c2@example.com"' in page
