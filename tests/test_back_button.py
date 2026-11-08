from flask import render_template_string

ANCHOR = 'data-back-btn>رجوع</a>'


def _login(app_module):
    user = {"id": 1, "name": "Tester", "email": "t@example.com", "role": "admin", "active": 1, "password_hash": ""}
    app_module.fetchone = lambda sql, params=(): user
    app_module.fetchall = lambda sql, params=(): []
    app_module.system_settings = lambda: {}
    app_module.has_permission = lambda *a, **k: True
    app_module.users_exist = lambda: True


def test_sub_page_shows_back_button(app_module):
    _login(app_module)
    app_module.app.add_url_rule("/t/sub", "sub_page_test", lambda: render_template_string(
        '{% extends "base.html" %}{% block content %}x{% endblock %}'))
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("")
    assert ANCHOR in client.get("/t/sub").get_data(as_text=True)


def test_page_with_local_back_hides_global_button(app_module):
    _login(app_module)
    app_module.app.add_url_rule("/t/child", "child_page_test", lambda: render_template_string(
        '{% set has_back = true %}{% extends "base.html" %}{% block content %}x{% endblock %}'))
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("")
    assert ANCHOR not in client.get("/t/child").get_data(as_text=True)


def test_top_level_page_has_no_back_button(app_module):
    _login(app_module)
    client = app_module.app.test_client()
    with client.session_transaction() as s:
        s["user_id"] = 1
        s["pwf"] = app_module._password_fingerprint("")
    response = client.get("/leads")
    assert response.status_code == 200
    assert ANCHOR not in response.get_data(as_text=True)
