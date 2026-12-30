"""التنبيهات: داخل البوابة دائمًا، وعبر Telegram والبريد إن ضُبطا، مع إعادة محاولة."""
from __future__ import annotations

import smtplib
import ssl
from datetime import timedelta
from email.message import EmailMessage

from . import config, db, net

MAX_TRIES = 6


def push(con, kind: str, title: str, body: str = "", link: str = "", dedupe: str | None = None) -> bool:
    """يسجل تنبيهًا مرة واحدة لكل dedupe ويضعه في طابور الإرسال."""
    cur = con.execute("INSERT OR IGNORE INTO notifications (dedupe, kind, title, body, link, created_at) VALUES (?,?,?,?,?,?)",
                      (dedupe, kind, title[:300], body[:3500], link, db.iso()))
    if not cur.rowcount:
        return False
    for channel, on in (("telegram", config.telegram_ready()), ("email", config.smtp_ready() and bool(config.env("NOTIFY_EMAIL")))):
        if on:
            con.execute("INSERT INTO deliveries (notification_id, channel, next_try) VALUES (?,?,?)", (cur.lastrowid, channel, db.iso()))
    return True


def send_email(to: str, subject: str, body: str, attachment: tuple[str, bytes] | None = None, reply_to: str = "") -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.env("SMTP_FROM"), to, " ".join(subject.split())
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(body)
    if attachment:
        msg.add_attachment(attachment[1], maintype="application", subtype="pdf", filename=attachment[0])
    port, context = config.env_int("SMTP_PORT", 587, 1, 65535), ssl.create_default_context()
    if port == 465:
        server = smtplib.SMTP_SSL(config.env("SMTP_HOST"), port, timeout=30, context=context)
    else:
        server = smtplib.SMTP(config.env("SMTP_HOST"), port, timeout=30)
    with server:
        if port != 465:
            server.starttls(context=context)
        if config.env("SMTP_USER"):
            server.login(config.env("SMTP_USER"), config.env("SMTP_PASSWORD"))
        server.send_message(msg)


def _send(channel: str, note) -> None:
    link = config.env("PORTAL_URL").rstrip("/") + note["link"] if note["link"] and config.env("PORTAL_URL") else ""
    text = "\n\n".join(x for x in (note["title"], note["body"], link) if x)
    if channel == "telegram":
        net.api("POST", f"https://api.telegram.org/bot{config.env('TELEGRAM_BOT_TOKEN')}/sendMessage", tries=1,
                json={"chat_id": config.env("TELEGRAM_CHAT_ID"), "text": text[:4000], "disable_web_page_preview": True})
    else:
        send_email(config.env("NOTIFY_EMAIL"), note["title"], text)


def deliver(limit: int = 20, send=_send) -> int:
    with db.session() as con:
        rows = con.execute("SELECT d.id AS did, d.channel, d.tries, n.* FROM deliveries d JOIN notifications n ON n.id = d.notification_id"
                           " WHERE d.status = 'pending' AND d.next_try <= ? ORDER BY d.id LIMIT ?", (db.iso(), limit)).fetchall()
    for row in rows:
        error = ""
        try:
            send(row["channel"], row)
        except Exception as exc:     # قناة خارجية: يُسجل الخطأ وتُعاد المحاولة لاحقًا
            error = net.scrub(exc) or type(exc).__name__
        tries = row["tries"] + 1
        status = "sent" if not error else "failed" if tries >= MAX_TRIES else "pending"
        with db.session() as con:
            con.execute("UPDATE deliveries SET status = ?, tries = ?, error = ?, next_try = ? WHERE id = ?",
                        (status, tries, error, db.iso(db.now() + timedelta(minutes=2 ** tries)), row["did"]))
            if error:
                db.log(con, "error", "notify", f"{row['channel']}: {error}")
    return len(rows)
