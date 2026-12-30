"""منع التكرار: يقارن الرابط والشركة والمسمى والبريد والهاتف بالوظائف وسجل التقديمات."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import timedelta

from . import db
from .text import same_company, same_title

# بريد/هاتف عام لا يميّز صاحب عمل.
_GENERIC_CONTACT = ("noreply", "no-reply", "privacy@", "accommodation", "support@")


@dataclass
class Match:
    table: str      # applications | jobs
    id: int
    reason: str
    exact: bool     # True = تكرار يُمنع، False = تنبيه فقط


def _contacts(row) -> set[str]:
    values = json.loads(row["emails"]) + json.loads(row["phones"])
    return {v for v in values if not any(g in v for g in _GENERIC_CONTACT)}


def find(con, item: dict, *, skip_job: int | None = None, skip_app: int | None = None) -> Match | None:
    """item: company_key,title_key,url_key,apply_key,emails(list),phones(list).

    سجل التقديمات يُفحص أولًا وبلا حد زمني. يرجع أقوى تطابق."""
    keys = {k for k in (item.get("url_key"), item.get("apply_key")) if k}
    contacts = {v for v in [*item.get("emails", []), *item.get("phones", [])]
                if not any(g in v for g in _GENERIC_CONTACT)}
    soft = None
    # إعادة نشر بعد شهر لوظيفة لم تقدم عليها ولم تستبعدها تُعدّ فرصة جديدة؛ أما الرابط والتقديمات فبلا حد زمني.
    recent = db.iso(db.now() - timedelta(days=30))
    for table in ("applications", "jobs"):
        skip = skip_app if table == "applications" else skip_job
        for row in con.execute(f"SELECT * FROM {table} ORDER BY id DESC"):  # table ثابت من القائمة أعلاه
            if row["id"] == skip:
                continue
            if keys & {row["url_key"], row["apply_key"]}:
                return Match(table, row["id"], "نفس رابط الإعلان أو التقديم", True)
            if table == "jobs" and row["created_at"] < recent and row["state"] not in ("dismissed", "applied"):
                continue
            company = same_company(item["company_key"], row["company_key"])
            title = same_title(item["title_key"], row["title_key"])
            if company and title:
                return Match(table, row["id"], "نفس الشركة ونفس المسمى", True)
            shared = contacts & _contacts(row)
            if shared and title:
                return Match(table, row["id"], f"نفس المسمى ونفس جهة التواصل ({sorted(shared)[0]})", True)
            if table == "applications" and soft is None:
                if company:
                    soft = Match(table, row["id"], f"سبق أن قدمت على هذه الشركة: {row['title']}", False)
                elif shared:
                    soft = Match(table, row["id"], f"سبق أن تواصلت مع {sorted(shared)[0]} لوظيفة: {row['title']}", False)
    return soft
