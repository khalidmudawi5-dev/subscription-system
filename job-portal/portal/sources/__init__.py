"""مصادر الوظائف. كل دالة ترجع قائمة عناصر موحّدة:
title, company, location, url, apply_url, posted(datetime), basis, description, ref, complete, listed"""
from __future__ import annotations

from .. import config

KINDS = {
    "mail": "تنبيهات البريد", "jsearch": "JSearch API", "jooble": "Jooble API", "greenhouse": "Greenhouse",
    "lever": "Lever", "ashby": "Ashby", "workable": "Workable", "smartrecruiters": "SmartRecruiters",
    "rss": "RSS", "page": "صفحة وظائف شركة",
}


class NotConfigured(Exception):
    """المصدر يحتاج مفتاحًا أو إعدادًا في .env."""


def missing(kind: str) -> str:
    """ما ينقص المصدر ليعمل، أو نص فارغ."""
    if kind == "mail" and not config.imap_ready():
        return "أضف IMAP_HOST وIMAP_USER وIMAP_PASSWORD في .env"
    if kind == "jsearch" and not config.env("RAPIDAPI_KEY"):
        return "أضف RAPIDAPI_KEY في .env"
    if kind == "jooble" and not config.env("JOOBLE_API_KEY"):
        return "أضف JOOBLE_API_KEY في .env"
    return ""


def fetch(source, queries: list[str]) -> list[dict]:
    from . import ats, feeds, jsonld, mail
    kind = source["kind"]
    if missing(kind):
        raise NotConfigured(missing(kind))
    if kind == "mail":
        return mail.fetch_alerts()
    if kind in ("jsearch", "jooble"):
        return getattr(feeds, kind)(queries)
    if kind == "rss":
        return feeds.rss(source["target"])
    if kind == "page":
        return jsonld.crawl(source["target"])
    return getattr(ats, kind)(source["target"], source["name"])


def detect(url: str) -> tuple[str, str]:
    """يعرف نوع المصدر من رابط صفحة وظائف الشركة."""
    import re
    for kind, pattern in (
        ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
        ("lever", r"jobs(?:\.eu)?\.lever\.co/([\w.-]+)"), ("ashby", r"jobs\.ashbyhq\.com/([\w.%-]+)"),
        ("workable", r"apply\.workable\.com/([\w-]+)"), ("workable", r"//([\w-]+)\.workable\.com"),
        ("smartrecruiters", r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)"),
    ):
        found = re.search(pattern, url)
        if found:
            return kind, found[1]
    return ("rss", url) if re.search(r"(?:rss|feed|\.xml)(?:$|[/?])", url, re.I) else ("page", url)
