"""تغييرات قاعدة البيانات المرقّمة."""
import pytest


@pytest.fixture
def mig(app_module):
    import migrations
    return migrations


class _Cur:
    def __init__(self, done=(), fail_on=None):
        self.done, self.fail_on, self.sql, self._rows = list(done), fail_on, [], []

    def execute(self, sql, params=()):
        if self.fail_on and self.fail_on in sql:
            raise ValueError("boom")
        self.sql.append((sql, params))
        self._rows = [(d,) for d in self.done] if "SELECT Id FROM dbo.SchemaMigrations" in sql else []

    def fetchall(self):
        return self._rows


class _Con:
    def __init__(self, cur):
        self.cur, self.commits, self.rollbacks = cur, 0, 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def cursor(self):
        return self.cur

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1


def test_ids_are_unique_and_ordered(mig):
    mig._validate()
    assert all(m[0][:4].isdigit() for m in mig.MIGRATIONS)


def test_applies_only_pending_in_order(mig, monkeypatch):
    first = mig.MIGRATIONS[0][0]
    cur = _Cur(done=[first])
    monkeypatch.setattr(mig, "connect", lambda: _Con(cur))
    applied = mig.apply_migrations(log=None)
    assert applied == [m[0] for m in mig.MIGRATIONS[1:]]
    recorded = [p[0] for sql, p in cur.sql if sql.startswith("INSERT INTO dbo.SchemaMigrations")]
    assert recorded == applied


def test_nothing_to_do_when_all_applied(mig, monkeypatch):
    cur = _Cur(done=[m[0] for m in mig.MIGRATIONS])
    monkeypatch.setattr(mig, "connect", lambda: _Con(cur))
    assert mig.apply_migrations(log=None) == []


def test_failure_rolls_back_and_stops(mig, monkeypatch):
    cur = _Cur(fail_on="dbo.Subscriptions ADD Price")
    con = _Con(cur)
    monkeypatch.setattr(mig, "connect", lambda: con)
    with pytest.raises(RuntimeError, match="0002_subscription_pricing"):
        mig.apply_migrations(log=None)
    recorded = [p[0] for sql, p in cur.sql if sql.startswith("INSERT INTO dbo.SchemaMigrations")]
    assert recorded == ["0001_invoice_vat_breakdown"] and con.rollbacks == 1


def test_every_batch_is_rerunnable(mig):
    # كل ALTER/CREATE محمي بشرط IF حتى لو طُبّق التغيير يدويًا قبل تسجيله
    for _id, _desc, batches in mig.MIGRATIONS:
        for batch in batches:
            for line in batch.strip().splitlines():
                if line.strip().startswith(("ALTER", "CREATE")):
                    assert "IF " in batch


def test_applied_migrations_report(mig):
    rows = [{"id": "0001_invoice_vat_breakdown", "description": "x", "applied_at": None},
            {"id": "0000_removed", "description": "y", "applied_at": None}]
    report = mig.applied_migrations(lambda sql, p=(): rows)
    assert [m["id"] for m in report["pending"]] == [m[0] for m in mig.MIGRATIONS[1:]]
    assert report["unknown"] == ["0000_removed"]
