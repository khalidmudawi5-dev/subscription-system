"""مجمّعات الوظائف المرخّصة بمفتاح API، وخلاصات RSS."""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

from defusedxml import ElementTree

from .. import config
from ..db import parse_iso
from ..net import NetError, api, fetch_page
from ..text import html_to_text


def jsearch(queries: list[str]) -> list[dict]:
    host = "jsearch.p.rapidapi.com"
    headers = {"X-RapidAPI-Key": config.env("RAPIDAPI_KEY"), "X-RapidAPI-Host": host}
    out = []
    for query in queries:
        params = {"query": f"{query} in Saudi Arabia", "country": "sa", "date_posted": "week", "num_pages": "1"}
        try:
            data = api("GET", f"https://{host}/search-v2", headers=headers, params=params)
        except NetError as exc:
            if "404" not in str(exc):
                raise
            data = api("GET", f"https://{host}/search", headers=headers, params=params)
        rows = data.get("data") or []
        if isinstance(rows, dict):
            rows = rows.get("jobs") or []
        for j in rows:
            posted = parse_iso(j.get("job_posted_at_datetime_utc"))
            if not posted and j.get("job_posted_at_timestamp"):
                posted = datetime.fromtimestamp(int(j["job_posted_at_timestamp"]), timezone.utc)
            body = j.get("job_description") or ""
            out.append({"title": j.get("job_title", ""), "company": j.get("employer_name") or "",
                        "location": ", ".join(x for x in (j.get("job_city"), j.get("job_country") or "SA") if x),
                        "url": j.get("job_apply_link", ""), "apply_url": j.get("job_apply_link", ""), "posted": posted,
                        "basis": "source", "description": html_to_text(body) if "<" in body else body,
                        "ref": j.get("job_id", ""), "complete": len(body) > 400, "listed": False,
                        "via": j.get("job_publisher") or "JSearch"})
    return out


def jooble(queries: list[str]) -> list[dict]:
    out = []
    for query in queries:
        data = api("POST", f"https://jooble.org/api/{config.env('JOOBLE_API_KEY')}",
                   json={"keywords": query, "location": "Saudi Arabia"})
        for j in data.get("jobs", []):
            # Jooble يرسل مقتطفًا فقط، و updated هو تاريخ آخر تحديث للإعلان.
            out.append({"title": html_to_text(j.get("title", "")), "company": j.get("company", ""),
                        "location": j.get("location") or "", "url": j.get("link", ""), "apply_url": j.get("link", ""),
                        "posted": parse_iso((j.get("updated") or "")[:19]), "basis": "updated",
                        "description": html_to_text(j.get("snippet", "")), "ref": str(j.get("id", "")),
                        "complete": False, "listed": False, "via": j.get("source") or "Jooble"})
    return out


def rss(url: str) -> list[dict]:
    status, _final, body = fetch_page(url)
    if status != 200:
        raise NetError(f"HTTP {status}")
    try:
        root = ElementTree.fromstring(body.encode("utf-8"))
    except Exception as exc:   # ParseError أو محتوى ممنوع من defusedxml
        raise NetError("ملف RSS غير صالح") from exc
    channel = root.findtext(".//channel/title") or ""
    out = []
    for item in root.iter("item"):
        try:
            posted = parsedate_to_datetime(item.findtext("pubDate") or "")
            posted = posted if posted.tzinfo else posted.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            posted = None
        body = html_to_text(item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or item.findtext("description") or "")
        out.append({"title": html_to_text(item.findtext("title") or ""),
                    "company": item.findtext("{http://purl.org/dc/elements/1.1/}creator") or channel,
                    "location": item.findtext("location") or body[:600], "url": (item.findtext("link") or "").strip(), "apply_url": "",
                    "posted": posted, "basis": "source", "description": body, "ref": "", "complete": len(body) > 400, "listed": False})
    return out
