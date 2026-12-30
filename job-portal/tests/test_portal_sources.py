from datetime import timedelta

import httpx
import pytest

from portal import db, net
from portal.sources import ats, feeds, jsonld, mail

REAL_VERIFY = net.verify_link


def test_linkedin_style_alert():
    html = """<html><body><table>
    <tr><td><a href="https://www.linkedin.com/comm/jobs/view/4011111111/?trackingId=a"><img></a>
      <a href="https://www.linkedin.com/comm/jobs/view/4011111111/?trk=b">ERP Project Manager</a><p>Acme Systems · Riyadh, Saudi Arabia</p></td></tr>
    <tr><td><a href="https://www.linkedin.com/comm/jobs/view/4022222222/">Customer Success Manager</a><p>Beta</p><p>Jeddah</p><a href="https://www.linkedin.com/comm/jobs/view/4022222222/">View job</a></td></tr>
    <tr><td><a href="https://evil.example/jobs/view/4033333333/">PMO Manager</a></td></tr></table></body></html>"""
    host, board, pattern = mail.board_of("jobalerts-noreply@linkedin.com")
    rows = mail.parse_alert(html, host, board, pattern, db.now())
    assert [(r["title"], r["company"]) for r in rows] == [("ERP Project Manager", "Acme Systems"), ("Customer Success Manager", "Beta")]
    assert "Riyadh" in rows[0]["location"] and rows[1]["location"] == "Jeddah" and not rows[0]["complete"]
    assert mail.board_of("x@notlinkedin.com") is None


def test_jsonld():
    page = """<script type="application/ld+json">{"@graph":[{"@type":"JobPosting","title":"PMO Manager","hiringOrganization":{"name":"Acme"},"datePosted":"2026-12-01",
    "validThrough":"2026-12-05","jobLocation":[{"address":{"addressLocality":"Riyadh","addressCountry":"SA"}}],"description":"<p>Hi</p><ul><li>PMP</li></ul>"}]}</script>"""
    row = jsonld.postings(page, "https://acme.example/jobs/9")[0]
    assert (row["company"], row["location"], row["url"]) == ("Acme", "Riyadh, SA", "https://acme.example/jobs/9") and "• PMP" in row["description"] and row["valid_through"]


def test_ats_mapping(monkeypatch):
    replies = {
        "greenhouse": {"jobs": [{"id": 1, "title": "T", "absolute_url": "https://g/1", "first_published": "2026-12-28T10:00:00-05:00", "content": "&lt;p&gt;Hello&lt;/p&gt;", "location": {"name": "Riyadh"}}]},
        "lever": [{"id": "1", "text": "T", "hostedUrl": "https://l/1", "applyUrl": "https://l/1/apply", "createdAt": 1766900000000, "categories": {"location": "Riyadh"}, "descriptionPlain": "Hello", "lists": []}],
        "ashby": {"jobs": [{"title": "T", "jobUrl": "https://a/1", "applyUrl": "https://a/1/x", "publishedAt": "2026-12-28T10:00:00Z", "location": "Riyadh", "descriptionPlain": "Hello"}, {"isListed": False}]},
        "workable": {"name": "W", "jobs": [{"title": "T", "url": "https://w/1", "shortcode": "X", "published_on": "2026-12-28", "city": "Riyadh", "country": "Saudi Arabia", "description": "<p>Hello</p>"}]},
    }
    for kind, reply in replies.items():
        monkeypatch.setattr(ats, "api", lambda *a, _r=reply, **k: _r)
        rows = getattr(ats, kind)("x", "Name")
        assert len(rows) == 1 and rows[0]["title"] == "T" and "Hello" in rows[0]["description"] and rows[0]["posted"].tzinfo and "Riyadh" in rows[0]["location"], kind


def test_jsearch_falls_back_to_old_path(monkeypatch):
    seen = []

    def api(method, url, **kw):
        seen.append(url.rsplit("/", 1)[-1])
        if url.endswith("v2"):
            raise net.NetError("HTTP 404")
        return {"data": [{"job_title": "T", "employer_name": "C", "job_apply_link": "https://c/1", "job_city": "Riyadh", "job_posted_at_timestamp": 1766900000, "job_description": "d"}]}
    monkeypatch.setattr(feeds, "api", api)
    assert feeds.jsearch(["q"])[0]["company"] == "C" and seen == ["search-v2", "search"]


def fake(monkeypatch, handler):
    transport = httpx.MockTransport(lambda r: httpx.Response(404) if r.url.path == "/robots.txt" else handler(r))
    monkeypatch.setattr(net, "_client", lambda timeout=20: httpx.Client(transport=transport, follow_redirects=False))
    monkeypatch.setattr(net, "_check_public", lambda u: None)
    net._robots.clear()


@pytest.mark.parametrize("reply,expected", [
    (httpx.Response(200, text="<h1>PM</h1>Apply"), "ok"), (httpx.Response(404), "closed"), (httpx.Response(403), "manual"), (httpx.Response(503), "broken"),
    (httpx.Response(200, text="This position has been filled"), "closed"), (httpx.Response(302, headers={"location": "/careers"}), "closed"),
])
def test_verify_link(monkeypatch, reply, expected):
    fake(monkeypatch, lambda r: httpx.Response(200, text="All jobs") if r.url.path == "/careers" else reply)
    assert REAL_VERIFY("https://acme.example/jobs/12")[0] == expected


def test_protected_sites_never_fetched(monkeypatch):
    fake(monkeypatch, lambda r: pytest.fail("fetched"))
    for url in ("https://www.linkedin.com/jobs/view/1234567", "https://sa.indeed.com/viewjob?jk=1", "https://www.bayt.com/en/job-1234567"):
        assert REAL_VERIFY(url)[0] == "manual"


def test_internal_addresses_blocked(monkeypatch):
    for proxy in ("", "http://p:1"):
        monkeypatch.setenv("HTTPS_PROXY", proxy)
        monkeypatch.delenv("https_proxy", raising=False)
        for url in ("http://127.0.0.1/x/1", "http://169.254.169.254/latest/meta", "http://10.0.0.5/a/1", "http://[::1]/a/1", "http://localhost/a/1"):
            with pytest.raises(net.NetError):
                net._check_public(url)


def test_api_retry(monkeypatch):
    codes = iter([500, 429, 200])
    fake(monkeypatch, lambda r: httpx.Response(next(codes), json={"a": 1}))
    waits = []
    assert net.api("GET", "https://x.example/1", sleep=waits.append) == {"a": 1} and len(waits) == 2
    fake(monkeypatch, lambda r: httpx.Response(401))
    with pytest.raises(net.NetError):
        net.api("GET", "https://x.example/1", sleep=lambda _w: pytest.fail("retried"))


def test_rss(monkeypatch):
    when = (db.now() - timedelta(days=1)).strftime("%a, %d %b %Y %H:%M:%S +0000")
    xml = f"<rss><channel><title>Acme</title><item><title>PMO Manager</title><link>https://a.example/j/1</link><pubDate>{when}</pubDate><description>Riyadh</description></item></channel></rss>"
    monkeypatch.setattr(feeds, "fetch_page", lambda u: (200, u, xml))
    assert feeds.rss("u")[0]["title"] == "PMO Manager"
    monkeypatch.setattr(feeds, "fetch_page", lambda u: (200, u, '<!DOCTYPE a [<!ENTITY b SYSTEM "file:///etc/passwd">]><a>&b;</a>'))
    with pytest.raises(net.NetError):
        feeds.rss("u")
