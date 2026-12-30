"""قراءة البريد عبر IMAP (قراءة فقط): تنبيهات الوظائف من المواقع، وردود الشركات."""
from __future__ import annotations

import email
import imaplib
import re
from datetime import timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import parse_qsl, urlsplit

from bs4 import BeautifulSoup

from .. import config, rules
from ..db import now
from ..text import clean, html_to_text, safe_url, url_key

# النطاق المرسل → (الاسم، نمط رابط الوظيفة)
BOARDS = {
    "linkedin.com": ("LinkedIn", r"linkedin\.com/(?:comm/)?jobs/view/"),
    "indeed.com": ("Indeed", r"indeed\.com/.*(?:jk=|/viewjob|/rc/clk|/pagead)"),
    "bayt.com": ("Bayt", r"bayt\.com/.*jobs?/"),
    "gulftalent.com": ("GulfTalent", r"gulftalent\.com/.*jobs?/"),
    "tanqeeb.com": ("Tanqeeb", r"tanqeeb\.com/.*(?:jobs?|job)"),
    "naukrigulf.com": ("Naukrigulf", r"naukrigulf\.com/.*job"),
}
_BUTTON = re.compile(r"^(?:view|apply|see|show|save|unsubscribe|easy apply|عرض|تقديم|قدم|شاهد|حفظ|المزيد|التفاصيل).{0,25}$", re.I)


def board_of(address: str):
    domain = address.rsplit("@", 1)[-1].lower()
    for host, info in BOARDS.items():
        if domain == host or domain.endswith("." + host):
            return host, *info
    return None


def _header(msg, name: str) -> str:
    try:
        return clean(str(make_header(decode_header(msg.get(name, "")))))
    except (LookupError, ValueError):
        return clean(msg.get(name, ""))


def _bodies(msg) -> tuple[str, str]:
    html_body = plain = ""
    for part in msg.walk():
        if part.get_content_maintype() != "text" or part.get_filename():
            continue
        raw = part.get_payload(decode=True) or b""
        try:
            text = raw.decode(part.get_content_charset() or "utf-8", "replace")
        except LookupError:
            text = raw.decode("utf-8", "replace")
        if part.get_content_subtype() == "html":
            html_body += text
        else:
            plain += text
    return html_body, plain or html_to_text(html_body)


def _unwrap(url: str) -> str:
    """بعض الرسائل تلف الرابط داخل باراميتر؛ نستخرجه بلا فتح رابط التتبع."""
    for _key, value in parse_qsl(urlsplit(url).query):
        if value.startswith("http") and safe_url(value):
            return value
    return url


def parse_alert(html_body: str, host: str, board: str, pattern: str, sent) -> list[dict]:
    soup = BeautifulSoup(html_body, "html.parser")
    groups: dict[str, dict] = {}
    for a in soup.find_all("a", href=True):
        link = safe_url(_unwrap(a["href"]))
        link_host = (urlsplit(link).hostname or "").lower()
        if not link or not (link_host == host or link_host.endswith("." + host)) or not re.search(pattern, link, re.I):
            continue
        key = url_key(link)
        if not key:
            continue
        lines = [clean(x) for x in a.stripped_strings if clean(x)]
        group = groups.setdefault(key, {"url": link, "lines": [], "node": a, "anchors": []})
        group["anchors"].append(a)
        group["lines"] += [x for x in lines if not _BUTTON.match(x) and x not in group["lines"]]
    out = []
    for group in groups.values():
        if not group["lines"]:
            continue
        title = next((x for x in group["lines"] if rules.match_role(x)), group["lines"][0])
        # أصغر حاوية فيها هذه الوظيفة وحدها: سطورها بعد المسمى = الشركة ثم المدينة
        box, others = group["anchors"][0], {id(a) for g in groups.values() if g is not group for a in g["anchors"]}
        while box.parent is not None and box.parent.name not in ("body", "html", "[document]") \
                and not any(id(a) in others for a in box.parent.find_all("a")):
            box = box.parent
        lines = [x for x in (clean(s) for s in box.stripped_strings) if x and not _BUTTON.match(x)]
        after = [x for x in lines[lines.index(title) + 1:] if x != title] if title in lines else group["lines"][1:]
        company = location = ""
        for line in after[:5]:
            pieces = [p.strip() for p in re.split(r"\s+[·•|–-]\s+", line) if p.strip()]
            for piece in pieces:
                if rules.in_saudi(piece) and not location and (company or len(pieces) == 1):
                    location = piece
                elif not company and len(piece) > 1 and not re.match(r"^[\d\W]+$", piece):
                    company = piece
        out.append({"title": title, "company": company, "location": location, "url": group["url"], "apply_url": group["url"],
                    "posted": sent, "basis": "alert", "description": "\n".join(after[:8]), "ref": "", "complete": False,
                    "listed": False, "via": board})
    return out


def _connect():
    box = imaplib.IMAP4_SSL(config.env("IMAP_HOST"), config.env_int("IMAP_PORT", 993, 1, 65535), timeout=30)
    try:
        box.login(config.env("IMAP_USER"), config.env("IMAP_PASSWORD"))
        status, _ = box.select(f'"{config.env("IMAP_FOLDER", "INBOX")}"', readonly=True)
        if status != "OK":
            raise RuntimeError("مجلد البريد غير موجود")
    except BaseException:
        box.logout()
        raise
    return box


def _messages(days: int, limit: int, criteria: list[str]):
    """رسائل كاملة بلا تغيير حالتها (BODY.PEEK على مجلد readonly)."""
    box = _connect()
    try:
        since = (now() - timedelta(days=days)).strftime("%d-%b-%Y")
        ids: list[bytes] = []
        for rule in criteria:
            status, data = box.search(None, f"(SINCE {since}{rule})")
            if status == "OK" and data and data[0]:
                ids += data[0].split()
        for num in sorted(set(ids), key=int)[-limit:]:
            status, data = box.fetch(num, "(BODY.PEEK[])")
            if status != "OK" or not data or not isinstance(data[0], tuple):
                continue
            msg = email.message_from_bytes(data[0][1])
            try:
                sent = parsedate_to_datetime(msg.get("Date", ""))
                sent = sent if sent.tzinfo else sent.replace(tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
            yield msg, parseaddr(_header(msg, "From"))[1].lower(), min(sent, now())
    finally:
        box.logout()


def fetch_alerts() -> list[dict]:
    out = []
    for msg, sender, sent in _messages(7, 80, [f' FROM "{h}"' for h in BOARDS]):
        info = board_of(sender)
        if info:
            html_body, _plain = _bodies(msg)
            out += parse_alert(html_body, info[0], info[1], info[2], sent)
    return out


def fetch_recent(days: int = 3) -> list[dict]:
    """رسائل حديثة ليست من مواقع التوظيف، لمطابقتها بالتقديمات."""
    out = []
    for msg, sender, sent in _messages(days, 150, [""]):
        subject = _header(msg, "Subject")
        out.append({"id": msg.get("Message-ID") or f"{sender}|{sent}|{subject}", "from": sender,
                    "name": parseaddr(_header(msg, "From"))[0], "subject": subject, "sent": sent, "text": _bodies(msg)[1][:4000]})
    return out
