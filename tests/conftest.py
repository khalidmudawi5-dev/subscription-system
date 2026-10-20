"""يجهّز التطبيق بدون SQL Server: قاعدة البيانات والوحدات الخارجية تُستبدل بوهمية."""
import os
import sys
import types
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _stub_modules():
    fake_db = types.ModuleType("db")
    for name in ["initialize_all", "connect", "fetchone", "fetchall", "execute", "execute_many"]:
        setattr(fake_db, name, mock.MagicMock(return_value=None))
    fake_db.DB_NAME = "test"
    fake_db.SQL_SERVER = "test"
    sys.modules["db"] = fake_db

    class _Stub(types.ModuleType):
        def __getattr__(self, name):
            return mock.MagicMock()

    for name in ["notification_service", "odoo_leads_sync"]:
        sys.modules[name] = _Stub(name)


@pytest.fixture
def app_module(monkeypatch):
    monkeypatch.delenv("APP_SECURE_COOKIES", raising=False)
    _stub_modules()
    sys.modules.pop("app", None)
    import app as module
    module.app.config.update(TESTING=True)
    module._login_failures.clear()
    yield module
    module._login_failures.clear()
