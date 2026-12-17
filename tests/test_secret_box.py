"""تشفير الأسرار في AppSettings."""
import pytest

from ds import secret_box as sb


@pytest.fixture(autouse=True)
def isolated_key(tmp_path, monkeypatch):
    monkeypatch.delenv("APP_SETTINGS_KEY", raising=False)
    monkeypatch.setattr(sb, "KEY_FILE", tmp_path / ".settings_key")
    monkeypatch.setattr(sb, "_fernet", None)
    yield


def test_round_trip_and_key_file_created():
    token = sb.encrypt("كلمة-سر")
    assert token.startswith(sb.PREFIX) and "كلمة" not in token
    assert sb.decrypt(token) == "كلمة-سر"
    assert sb.KEY_FILE.exists()


def test_plaintext_and_empty_pass_through():
    assert sb.decrypt("old-plain") == "old-plain"
    assert sb.encrypt("") == "" and sb.decrypt("") == ""
    token = sb.encrypt("x")
    assert sb.encrypt(token) == token  # لا تشفير مزدوج


def test_wrong_key_returns_empty(monkeypatch):
    token = sb.encrypt("secret")
    from cryptography.fernet import Fernet
    monkeypatch.setattr(sb, "_fernet", Fernet(Fernet.generate_key()))
    assert sb.decrypt(token) == ""


def test_protect_only_secret_keys():
    assert sb.protect("smtp_host", "mail.example.com") == "mail.example.com"
    assert sb.is_encrypted(sb.protect("smtp_password", "p"))


def test_decrypt_settings_dict():
    values = {"smtp_password": sb.encrypt("p"), "smtp_host": "h", "whatsapp_access_token": "plain"}
    assert sb.decrypt_settings(values) == {"smtp_password": "p", "smtp_host": "h", "whatsapp_access_token": "plain"}


def test_migrate_plaintext_secrets():
    rows = [{"k": "smtp_password", "v": "plain"}, {"k": "webhook_api_key", "v": sb.encrypt("k")},
            {"k": "whatsapp_access_token", "v": ""}]
    updates = []
    count = sb.migrate_plaintext_secrets(lambda sql, p=(): rows, lambda sql, p=(): updates.append(p))
    assert count == 1 and updates[0][1] == "smtp_password" and sb.decrypt(updates[0][0]) == "plain"


def test_save_setting_encrypts_and_system_settings_decrypts(app_module):
    stored = {}
    app_module.execute = lambda sql, params=(): stored.__setitem__(params[0], params[1])
    with app_module.app.test_request_context("/"):
        app_module.save_setting("smtp_password", "hunter2")
        app_module.save_setting("smtp_host", "smtp.example.com")
    assert sb.is_encrypted(stored["smtp_password"]) and stored["smtp_host"] == "smtp.example.com"
    app_module.fetchall = lambda *a, **k: [{"setting_key": k, "setting_value": v} for k, v in stored.items()]
    with app_module.app.test_request_context("/"):
        settings = app_module.system_settings()
    assert settings["smtp_password"] == "hunter2"
