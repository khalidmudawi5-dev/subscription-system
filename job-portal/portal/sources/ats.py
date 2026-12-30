"""واجهات التوظيف العامة الرسمية التي تنشر بها الشركات وظائفها."""
from __future__ import annotations

from datetime import datetime, timezone
from urllib.parse import quote

from .. import rules
from ..db import parse_iso
from ..net import api
from ..text import html_to_text


def _item(**kw) -> dict:
    # listed: ظهور الوظيفة في واجهة الشركة الآن دليل أنها مفتوحة.
    return {"basis": "source", "complete": True, "listed": True, "ref": "", "apply_url": "", **kw}


def greenhouse(board: str, name: str) -> list[dict]:
    data = api("GET", f"https://boards-api.greenhouse.io/v1/boards/{quote(board, safe='')}/jobs", params={"content": "true"})
    return [_item(title=j["title"], company=j.get("company_name") or name, location=(j.get("location") or {}).get("name", ""),
                  url=j["absolute_url"], posted=parse_iso(j.get("first_published")), ref=str(j["id"]),
                  description=html_to_text(j.get("content", ""))) for j in data.get("jobs", [])]


def lever(board: str, name: str) -> list[dict]:
    out = []
    for j in api("GET", f"https://api.lever.co/v0/postings/{quote(board, safe='')}", params={"mode": "json"}):
        body = [j.get("descriptionPlain", "")]
        body += [f"{x.get('text', '')}\n{html_to_text(x.get('content', ''))}" for x in j.get("lists", [])]
        body.append(j.get("additionalPlain", ""))
        cats = j.get("categories") or {}
        created = j.get("createdAt")
        out.append(_item(title=j["text"], company=name, location=" / ".join([cats.get("location") or "", j.get("country") or ""]).strip(" /"),
                         url=j["hostedUrl"], apply_url=j.get("applyUrl", ""), ref=j["id"],
                         posted=datetime.fromtimestamp(created / 1000, timezone.utc) if created else None,
                         description="\n\n".join(b for b in body if b)))
    return out


def ashby(board: str, name: str) -> list[dict]:
    data = api("GET", f"https://api.ashbyhq.com/posting-api/job-board/{quote(board, safe='%')}")
    out = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        places = [j.get("location", "")] + [x.get("location", "") for x in j.get("secondaryLocations") or []]
        out.append(_item(title=j["title"], company=name, location=" / ".join(p for p in places if p), url=j["jobUrl"],
                         apply_url=j.get("applyUrl", ""), posted=parse_iso(j.get("publishedAt")),
                         description=j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", ""))))
    return out


def workable(account: str, name: str) -> list[dict]:
    data = api("GET", f"https://apply.workable.com/api/v1/widget/accounts/{quote(account, safe='')}", params={"details": "true"})
    return [_item(title=j["title"], company=data.get("name") or name,
                  location=", ".join(x for x in (j.get("city"), j.get("country")) if x),
                  url=j.get("url") or j.get("shortlink", ""), apply_url=j.get("application_url", ""), ref=j.get("shortcode", ""),
                  posted=parse_iso(j.get("published_on") or j.get("created_at")),
                  description=html_to_text("\n".join(j.get(k) or "" for k in ("description", "requirements", "benefits"))))
            for j in data.get("jobs", [])]


def smartrecruiters(company: str, name: str) -> list[dict]:
    base = f"https://api.smartrecruiters.com/v1/companies/{quote(company, safe='')}/postings"
    data = api("GET", base, params={"country": "sa", "limit": 100})
    out = []
    for j in data.get("content", []):
        if not rules.match_role(j.get("name", "")):
            continue    # التفاصيل طلب منفصل، فلا نطلبها إلا لدور مستهدف
        full = api("GET", f"{base}/{quote(str(j['id']), safe='')}")
        sections = (full.get("jobAd") or {}).get("sections") or {}
        body = "\n\n".join(f"{s.get('title', '')}\n{html_to_text(s.get('text', ''))}" for s in sections.values() if s)
        loc = j.get("location") or {}
        url = full.get("postingUrl") or f"https://jobs.smartrecruiters.com/{quote(company, safe='')}/{j['id']}"
        out.append(_item(title=j["name"], company=(j.get("company") or {}).get("name") or name, ref=str(j["id"]),
                         location=f"{loc.get('city', '')}, {loc.get('country', '')}", url=url, apply_url=full.get("applyUrl", ""),
                         posted=parse_iso(j.get("releasedDate")), description=body))
    return out
