"""توقيع HMAC لطلبات Webhook رصد التواجد."""
import json
import time

from test_hardening import BASE_PAYLOAD, _FakeCon, _FakeCursor


def _post(app_module, monkeypatch, require="0", sign=True, ts=None, tamper=False, bad_sig=False):
    settings = {"webhook_api_enabled": "1", "webhook_api_key": "k", "webhook_require_signature": require}
    monkeypatch.setattr(app_module, "get_setting", lambda key, default=None: settings.get(key, default))
    monkeypatch.setattr(app_module, "audit", lambda *a, **k: None)
    cur = _FakeCursor([(77, 5, 9, "INV-OLD")])  # فاتورة سابقة بنفس المرجع -> رد duplicate بدون كتابة
    monkeypatch.setattr(app_module, "connect", lambda *a, **k: _FakeCon(cur))
    from ds.routes.webhook import webhook_signature
    body = json.dumps(BASE_PAYLOAD).encode()
    headers = {"X-API-Key": "k", "Content-Type": "application/json"}
    if sign:
        stamp = str(int(ts if ts is not None else time.time()))
        headers["X-DS-Timestamp"] = stamp
        headers["X-DS-Signature"] = "0" * 64 if bad_sig else webhook_signature("k", stamp, body)
    if tamper:
        body = body.replace(b"PAY-1", b"PAY-2")
    return app_module.app.test_client().post("/api/v1/rasd-tawajud/subscriptions", data=body, headers=headers)


def test_valid_signature_accepted(app_module, monkeypatch):
    assert _post(app_module, monkeypatch, require="1").status_code == 200


def test_missing_signature_rejected_when_required(app_module, monkeypatch):
    assert _post(app_module, monkeypatch, require="1", sign=False).status_code == 401


def test_missing_signature_allowed_when_optional(app_module, monkeypatch):
    assert _post(app_module, monkeypatch, require="0", sign=False).status_code == 200


def test_bad_signature_rejected_even_when_optional(app_module, monkeypatch):
    assert _post(app_module, monkeypatch, require="0", bad_sig=True).status_code == 401


def test_tampered_body_rejected(app_module, monkeypatch):
    assert _post(app_module, monkeypatch, require="1", tamper=True).status_code == 401


def test_old_timestamp_rejected(app_module, monkeypatch):
    assert _post(app_module, monkeypatch, require="1", ts=time.time() - 3600).status_code == 401
