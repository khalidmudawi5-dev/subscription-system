"""تصحيح التعارض بين منفذ SMTP ونوع الحماية (SSL مع 587 كان يفشل: WRONG_VERSION_NUMBER)."""
import importlib.util
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def nsvc(monkeypatch):
    # notification_service الحقيقي (conftest يستبدله بوهمي لاختبارات app)، مع db وهمي
    fake_db = types.ModuleType("db")
    for name in ("fetchone", "fetchall", "execute", "connect"):
        setattr(fake_db, name, lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "db", fake_db)
    spec = importlib.util.spec_from_file_location("ns_real", ROOT / "notification_service.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("port, chosen, expected", [
    (587, "ssl", "tls"),    # الحالة التي ظهرت: Office 365 على 587 مع اختيار SSL
    (587, "tls", "tls"),
    (465, "tls", "ssl"),
    (465, "ssl", "ssl"),
    (25, "none", "none"),
    (2525, "ssl", "ssl"),   # منفذ غير معروف: يُحترم اختيار المستخدم
    (587, "", "tls"),
])
def test_security_matches_port(nsvc, port, chosen, expected):
    assert nsvc.smtp_security({"smtp_security": chosen}, port) == expected
