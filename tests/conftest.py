"""يجهّز التطبيق بدون SQL Server: قاعدة البيانات والوحدات الخارجية تُستبدل بوهمية."""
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


def _app_modules():
    """app.py وكل وحدات الحزمة ds المحمّلة حاليًا."""
    return [m for name, m in list(sys.modules.items())
            if m is not None and (name == "app" or name == "ds" or name.startswith("ds."))]


class AppModuleProxy:
    """يمثّل الوحدة app في الاختبارات بعد تقسيم الكود إلى الحزمة ds.

    الاختبارات تستبدل دوالًا مثل app_module.fetchone أو app_module.users_exist. بعد نقل هذه
    الدوال إلى ds/*، الكود الذي يستدعيها يعيش في وحدة أخرى، فيُطبَّق أي تعيين على app_module
    على كل وحدة تعرّف أو تستورد نفس الاسم. يعمل مع التعيين المباشر و monkeypatch.setattr
    و mock.patch.object (الذي يقرأ __dict__ ثم يعيد القيمة الأصلية عبر setattr)."""

    __slots__ = ("_primary",)

    def __init__(self, primary):
        object.__setattr__(self, "_primary", primary)

    @property
    def __dict__(self):
        # كل الأسماء من كل الوحدات (app له الأولوية) — حتى يعيد mock.patch.object القيمة
        # الأصلية لكل وحدة بعد انتهاء الاختبار حتى لو لم يعد الاسم موجودًا في app.py
        merged = {}
        for module in _app_modules():
            if module is not self._primary:
                merged.update(vars(module))
        merged.update(vars(self._primary))
        return merged

    def __getattr__(self, name):
        if hasattr(self._primary, name):
            return getattr(self._primary, name)
        for module in _app_modules():
            if name in vars(module):
                return vars(module)[name]
        raise AttributeError(name)

    def __setattr__(self, name, value):
        targets = [m for m in _app_modules() if name in vars(m)]
        if self._primary not in targets:
            targets.append(self._primary)
        for module in targets:
            setattr(module, name, value)

    def __delattr__(self, name):
        for module in _app_modules():
            if name in vars(module):
                delattr(module, name)


def fresh_app(**env):
    """يستورد app من جديد (مع ds كاملة) — لاختبار إعدادات تُقرأ من البيئة عند الاستيراد."""
    for name in [n for n in sys.modules if n == "app" or n == "ds" or n.startswith("ds.")]:
        sys.modules.pop(name, None)
    import app as module
    module.app.config.update(TESTING=True)
    return AppModuleProxy(module)


@pytest.fixture
def app_module(monkeypatch):
    monkeypatch.delenv("APP_SECURE_COOKIES", raising=False)
    _stub_modules()
    module = fresh_app()
    module._login_failures.clear()
    yield module
    module._login_failures.clear()
