"""اختبارات إعادة ترتيب المتطلبات بالسحب والإفلات (بدون SQL Server: اتصال وهمي)."""
import json

TOKEN = "test-token-reorder"


class FakeCursor:
    def __init__(self, ids, fail_on_update=False):
        self.ids = ids
        self.fail_on_update = fail_on_update
        self.select_sql = None
        self.select_params = None
        self.updates = None

    def execute(self, sql, params=()):
        self.select_sql, self.select_params = sql, params

    def fetchall(self):
        return [(i,) for i in self.ids]

    def executemany(self, sql, rows):
        if self.fail_on_update:
            raise RuntimeError("db down")
        self.update_sql = sql
        self.updates = list(rows)


class FakeConnection:
    def __init__(self, cursor):
        self._cursor = cursor
        self.committed = False

    def cursor(self):
        return self._cursor

    def commit(self):
        self.committed = True

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _setup(app_module, ids, fail_on_update=False, can_manage=True):
    user = {"id": 1, "name": "Tester", "email": "t@example.com", "role": "admin", "active": 1,
            "password_hash": "h"}
    app_module.fetchone = lambda sql, params=(): dict(user)
    app_module.fetchall = lambda sql, params=(): []
    app_module.system_settings = lambda: {}
    app_module.has_permission = lambda u, perm: can_manage or perm != "requirements.manage"
    app_module.users_exist = lambda: True
    audits = []
    app_module.audit = lambda *a, **k: audits.append(a)
    cursor = FakeCursor(ids, fail_on_update)
    conn = FakeConnection(cursor)
    app_module.connect = lambda *a, **k: conn
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("h")
        s["_csrf_token"] = TOKEN
    return client, cursor, conn, audits


def _post(client, payload):
    return client.post("/requirements/reorder", data=json.dumps(payload),
                       content_type="application/json", headers={"X-CSRF-Token": TOKEN})


def test_move_bottom_row_to_top_saves_full_order(app_module):
    client, cursor, conn, audits = _setup(app_module, [10, 9, 8, 7, 6])
    resp = _post(client, {"system": "", "old_ids": [10, 9, 8, 7, 6], "new_ids": [6, 10, 9, 8, 7]})
    assert resp.status_code == 200 and resp.get_json()["ok"] is True
    assert cursor.updates == [(1, 6), (2, 10), (3, 9), (4, 8), (5, 7)]
    assert conn.committed and audits


def test_move_top_row_to_bottom(app_module):
    client, cursor, _, _ = _setup(app_module, [1, 2, 3, 4])
    assert _post(client, {"old_ids": [1, 2, 3, 4], "new_ids": [2, 3, 4, 1]}).status_code == 200
    assert [rid for _, rid in cursor.updates] == [2, 3, 4, 1]


def test_reorder_within_a_page_keeps_other_pages_in_place(app_module):
    # الصفحة 2 (المعرفات 3..5) فقط معروضة؛ الصفوف خارجها تبقى بمكانها.
    client, cursor, _, _ = _setup(app_module, [1, 2, 3, 4, 5, 6, 7])
    assert _post(client, {"old_ids": [3, 4, 5], "new_ids": [5, 3, 4]}).status_code == 200
    assert [rid for _, rid in cursor.updates] == [1, 2, 5, 3, 4, 6, 7]
    assert [n for n, _ in cursor.updates] == [1, 2, 3, 4, 5, 6, 7]


def test_stale_view_is_rejected_without_saving(app_module):
    # مستخدم آخر أضاف/رتّب صفًا بين الصفوف المعروضة → لا حفظ.
    client, cursor, conn, _ = _setup(app_module, [1, 99, 2, 3])
    resp = _post(client, {"old_ids": [1, 2, 3], "new_ids": [3, 1, 2]})
    assert resp.status_code == 409 and resp.get_json()["ok"] is False
    assert cursor.updates is None and not conn.committed


def test_deleted_row_is_rejected(app_module):
    client, cursor, _, _ = _setup(app_module, [1, 3])
    assert _post(client, {"old_ids": [1, 2, 3], "new_ids": [2, 1, 3]}).status_code == 409
    assert cursor.updates is None


def test_invalid_payloads_are_rejected(app_module):
    client, cursor, _, _ = _setup(app_module, [1, 2, 3])
    bad = [
        {"old_ids": [1, 2], "new_ids": [1, 3]},          # معرف مختلف
        {"old_ids": [1, 1], "new_ids": [1, 1]},          # تكرار
        {"old_ids": [1], "new_ids": [1]},                # صف واحد
        {"old_ids": ["x", 2], "new_ids": [2, "x"]},      # ليس رقمًا
        {},
    ]
    for payload in bad:
        assert _post(client, payload).status_code == 400
    assert cursor.updates is None


def test_unchanged_order_writes_nothing(app_module):
    client, cursor, _, _ = _setup(app_module, [1, 2])
    assert _post(client, {"old_ids": [1, 2], "new_ids": [1, 2]}).status_code == 200
    assert cursor.updates is None


def test_database_failure_reports_error(app_module):
    client, _, conn, _ = _setup(app_module, [1, 2, 3], fail_on_update=True)
    resp = _post(client, {"old_ids": [1, 2, 3], "new_ids": [3, 1, 2]})
    assert resp.status_code == 500 and resp.get_json()["ok"] is False
    assert not conn.committed


def test_requires_manage_permission(app_module):
    client, cursor, _, _ = _setup(app_module, [1, 2], can_manage=False)
    assert _post(client, {"old_ids": [1, 2], "new_ids": [2, 1]}).status_code == 403
    assert cursor.updates is None


def test_requires_csrf_token(app_module):
    client, cursor, _, _ = _setup(app_module, [1, 2])
    resp = client.post("/requirements/reorder", data=json.dumps({"old_ids": [1, 2], "new_ids": [2, 1]}),
                       content_type="application/json")
    assert resp.status_code == 400 and cursor.updates is None


def test_only_sort_order_is_updated_and_scoped_to_system(app_module):
    client, cursor, _, _ = _setup(app_module, [1, 2])
    _post(client, {"system": "", "old_ids": [1, 2], "new_ids": [2, 1]})
    assert cursor.update_sql.strip().startswith("UPDATE dbo.RequirementLog SET SortOrder=? WHERE Id=?")
    assert "UpdatedAt" not in cursor.update_sql and "RequirementText" not in cursor.update_sql
    assert "SystemName" in cursor.select_sql and "IsDeleted = 0" in cursor.select_sql
    assert "SortOrder" in cursor.select_sql
