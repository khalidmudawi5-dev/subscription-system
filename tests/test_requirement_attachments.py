def test_image_signature_detection(app_module):
    assert app_module._detect_image_type(b"\x89PNG\r\n\x1a\n" + b"0" * 10) == ("png", "image/png")
    assert app_module._detect_image_type(b"\xff\xd8\xff\xe0" + b"0" * 10) == ("jpg", "image/jpeg")
    assert app_module._detect_image_type(b"<html>not an image</html>") is None


def test_appendix_empty_when_no_attachments(app_module, monkeypatch):
    monkeypatch.setattr(app_module, "fetchall", lambda *a, **k: [])
    items = {"urgent": [{"id": 1, "requirement_text": "x"}], "features": [], "upgrade": []}
    assert app_module._report_appendix_html(items) == ""
