"""طبقة SQLite: المخطط والاتصال وأدوات الوقت."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import config

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE profile (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL);

-- بنك الحقائق: السيرة لا تُبنى إلا من صف confirmed = 1
CREATE TABLE facts (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, text_ar TEXT NOT NULL, text_en TEXT NOT NULL DEFAULT '',
  tags TEXT NOT NULL DEFAULT '', confirmed INTEGER NOT NULL DEFAULT 0,
  origin TEXT NOT NULL DEFAULT '', sort INTEGER NOT NULL DEFAULT 100);

CREATE TABLE resumes (
  id INTEGER PRIMARY KEY, label TEXT NOT NULL, filename TEXT NOT NULL, stored TEXT NOT NULL,
  sha256 TEXT NOT NULL UNIQUE, text TEXT NOT NULL, extracted TEXT NOT NULL,
  is_primary INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);

CREATE TABLE sources (
  id INTEGER PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL, target TEXT NOT NULL DEFAULT '',
  enabled INTEGER NOT NULL DEFAULT 1, last_ok TEXT, last_error TEXT, last_error_at TEXT,
  fails INTEGER NOT NULL DEFAULT 0, UNIQUE (kind, target));

CREATE TABLE jobs (
  id INTEGER PRIMARY KEY, source TEXT NOT NULL, source_ref TEXT NOT NULL DEFAULT '',
  company TEXT NOT NULL, company_key TEXT NOT NULL, title TEXT NOT NULL, title_key TEXT NOT NULL,
  city TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '', url_key TEXT,
  apply_url TEXT NOT NULL DEFAULT '', apply_key TEXT,
  posted_at TEXT NOT NULL, posted_basis TEXT NOT NULL DEFAULT 'source',
  description TEXT NOT NULL DEFAULT '', description_ar TEXT NOT NULL DEFAULT '',
  translation TEXT NOT NULL DEFAULT 'pending', translation_tries INTEGER NOT NULL DEFAULT 0,
  lang TEXT NOT NULL DEFAULT 'en', complete INTEGER NOT NULL DEFAULT 1,
  emails TEXT NOT NULL DEFAULT '[]', phones TEXT NOT NULL DEFAULT '[]',
  analysis TEXT NOT NULL DEFAULT '{}', score INTEGER NOT NULL DEFAULT 0, verdict TEXT NOT NULL DEFAULT 'skip',
  link_status TEXT NOT NULL DEFAULT 'unchecked', link_note TEXT NOT NULL DEFAULT '', link_checked_at TEXT,
  state TEXT NOT NULL DEFAULT 'new', created_at TEXT NOT NULL);
CREATE UNIQUE INDEX ux_jobs_url ON jobs(url_key) WHERE url_key IS NOT NULL;
CREATE INDEX ix_jobs_company ON jobs(company_key);
CREATE INDEX ix_jobs_list ON jobs(state, link_status, posted_at);

-- بصمة ما استُبعد (شرط الجنسية، قديم، مغلق...) بدون عرضه: للعدّ ومنع إعادة الفحص فقط
CREATE TABLE rejections (fingerprint TEXT PRIMARY KEY, reason TEXT NOT NULL, at TEXT NOT NULL);

CREATE TABLE cvs (
  id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
  field TEXT NOT NULL, lang TEXT NOT NULL, filename TEXT NOT NULL, stored TEXT NOT NULL DEFAULT '',
  content TEXT NOT NULL, pages INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'draft',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);

CREATE TABLE applications (
  id INTEGER PRIMARY KEY, job_id INTEGER UNIQUE REFERENCES jobs(id) ON DELETE SET NULL,
  company TEXT NOT NULL, company_key TEXT NOT NULL, title TEXT NOT NULL, title_key TEXT NOT NULL,
  url TEXT NOT NULL DEFAULT '', url_key TEXT, apply_key TEXT,
  emails TEXT NOT NULL DEFAULT '[]', phones TEXT NOT NULL DEFAULT '[]',
  applied_at TEXT NOT NULL, channel TEXT NOT NULL DEFAULT '',
  cv_id INTEGER REFERENCES cvs(id) ON DELETE SET NULL, cv_note TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'applied', reply TEXT NOT NULL DEFAULT '', reply_at TEXT,
  next_step TEXT NOT NULL DEFAULT '', next_at TEXT, notes TEXT NOT NULL DEFAULT '',
  links TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX ix_app_company ON applications(company_key);

-- سجل الموافقات الصريحة قبل أي تقديم
CREATE TABLE approvals (
  id INTEGER PRIMARY KEY, job_id INTEGER, action TEXT NOT NULL, detail TEXT NOT NULL, at TEXT NOT NULL);

CREATE TABLE interviews (
  id INTEGER PRIMARY KEY, application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
  company TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', at TEXT NOT NULL,
  people TEXT NOT NULL DEFAULT '', place TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'scheduled',
  research TEXT NOT NULL DEFAULT '{}', prep TEXT NOT NULL DEFAULT '{}', notes TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL);

CREATE TABLE notifications (
  id INTEGER PRIMARY KEY, dedupe TEXT UNIQUE, kind TEXT NOT NULL, title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '', seen INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL);
CREATE TABLE deliveries (
  id INTEGER PRIMARY KEY, notification_id INTEGER NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
  channel TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', tries INTEGER NOT NULL DEFAULT 0,
  next_try TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', UNIQUE (notification_id, channel));

CREATE TABLE runs (
  id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, trigger TEXT NOT NULL,
  found INTEGER NOT NULL DEFAULT 0, added INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'running', stats TEXT NOT NULL DEFAULT '{}');
CREATE TABLE logs (
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, level TEXT NOT NULL, area TEXT NOT NULL, message TEXT NOT NULL);
CREATE TABLE mail_seen (message_id TEXT PRIMARY KEY, at TEXT NOT NULL);
"""


def now() -> datetime:
    return datetime.now(timezone.utc)


def iso(value: datetime | None = None) -> str:
    return (value or now()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def db_path() -> Path:
    return config.data_dir() / "portal.db"


def connect() -> sqlite3.Connection:
    con = sqlite3.connect(db_path(), timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 20000")
    return con


@contextmanager
def session():
    """اتصال يُثبَّت عند النجاح ويُلغى عند الخطأ ثم يُغلق دائمًا."""
    con = connect()
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def init() -> None:
    con = connect()
    try:
        con.execute("PRAGMA journal_mode = WAL")
        # قفل كتابة قبل الفحص حتى لا ينشئ الويب والـ worker المخطط معًا.
        con.execute("BEGIN IMMEDIATE")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise RuntimeError("قاعدة البيانات من إصدار أحدث من البرنامج. حدّث الكود أولًا.")
        if version == 0:
            for stmt in _statements(SCHEMA):
                con.execute(stmt)
            from . import seed
            seed.load(con)
            con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def _statements(script: str):
    buf = ""
    for line in script.splitlines(keepends=True):
        buf += line
        if sqlite3.complete_statement(buf):
            yield buf
            buf = ""


def get_setting(con, key: str, default: str = "") -> str:
    row = con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row[0] if row else default


def set_setting(con, key: str, value) -> None:
    con.execute("INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, str(value)))


def get_profile(con) -> dict:
    return json.loads(con.execute("SELECT data FROM profile WHERE id = 1").fetchone()[0])


def set_profile(con, data: dict) -> None:
    con.execute("INSERT INTO profile VALUES (1, ?) ON CONFLICT(id) DO UPDATE SET data = excluded.data",
                (json.dumps(data, ensure_ascii=False),))


def log(con, level: str, area: str, message: str) -> None:
    con.execute("INSERT INTO logs (at, level, area, message) VALUES (?, ?, ?, ?)",
                (iso(), level, area, str(message)[:1000]))


def dumps(value) -> str:
    return json.dumps(value, ensure_ascii=False)
