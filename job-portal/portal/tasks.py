"""جدول المهام. المواعيد محفوظة في قاعدة البيانات، فإعادة التشغيل لا تكرر مهمة ولا تضيعها."""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

from . import backup, config, db, jobs, net, notify
from .text import company_key, norm

DIGEST_AT = (9, 25)
_FREE_MAIL = ("gmail.com", "hotmail.com", "outlook.com", "yahoo.com", "icloud.com", "live.com")


def _due(con, name: str) -> bool:
    return db.get_setting(con, f"next:{name}", "") <= db.iso()


def _next(name: str, when: datetime) -> None:
    with db.session() as con:
        db.set_setting(con, f"next:{name}", db.iso(when))


def _daily(hour: int, minute: int) -> datetime:
    local = db.now().astimezone(config.RIYADH)
    target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return target if target > local else target + timedelta(days=1)


def _guard(name: str, func) -> bool:
    """عزل المهام: فشل مهمة يُسجَّل ولا يوقف الخدمة."""
    try:
        func()
        return True
    except Exception as exc:
        with db.session() as con:
            db.log(con, "error", name, net.scrub(exc) or type(exc).__name__)
        return False


def tick() -> list[str]:
    done = []
    with db.session() as con:
        # أول تشغيل: لا نرسل ملخصًا أو نسخة قبل موعدهما.
        for name, at in (("digest", DIGEST_AT), ("backup", (3, 10))):
            if not db.get_setting(con, f"next:{name}"):
                db.set_setting(con, f"next:{name}", db.iso(_daily(*at)))
        due = {n for n in ("search", "mail", "links", "translate", "digest", "backup") if _due(con, n)}
        forced = db.get_setting(con, "search_now") == "1"
        if forced:
            db.set_setting(con, "search_now", "0")
    if "search" in due or forced:
        result = {}
        ok = _guard("search", lambda: result.update(jobs.run_search("manual" if forced else "schedule")))
        # كل المصادر تعطلت: محاولة أقرب بدل انتظار 4 ساعات.
        retry = not ok or result.get("status") == "failed"
        _next("search", db.now() + (timedelta(minutes=30) if retry else timedelta(hours=config.search_interval_hours())))
        done.append("search")
    if "mail" in due:
        if config.imap_ready():
            _guard("mail", check_replies)
        _next("mail", db.now() + timedelta(minutes=15))
        done.append("mail")
    if "links" in due:
        _guard("links", jobs.recheck_links)
        _next("links", db.now() + timedelta(hours=2))
        done.append("links")
    if "translate" in due:
        _guard("translate", jobs.translate_pending)
        _next("translate", db.now() + timedelta(minutes=2))
        done.append("translate")
    _guard("interviews", remind_interviews)
    if "digest" in due:
        if _guard("digest", digest):
            _next("digest", _daily(*DIGEST_AT))
        else:
            _next("digest", db.now() + timedelta(minutes=10))
        done.append("digest")
    if "backup" in due:
        ok = _guard("backup", backup.nightly)
        _next("backup", _daily(3, 10) if ok else db.now() + timedelta(hours=1))
        done.append("backup")
    _guard("notify", notify.deliver)
    return done


def remind_interviews() -> None:
    now = db.now()
    with db.session() as con:
        for row in con.execute("SELECT * FROM interviews WHERE status = 'scheduled' AND at > ? AND at <= ?",
                               (db.iso(now), db.iso(now + timedelta(hours=24)))).fetchall():
            at = db.parse_iso(row["at"])
            slot = "2h" if at - now <= timedelta(hours=2) else "24h"
            local = at.astimezone(config.RIYADH)
            notify.push(con, "interview", f"مقابلة {row['company']} {'خلال ساعتين' if slot == '2h' else 'خلال 24 ساعة'}",
                        f"{row['title']}\n{local:%Y-%m-%d %H:%M} بتوقيت الرياض\n{row['place']}", f"/interviews/{row['id']}",
                        dedupe=f"interview:{row['id']}:{slot}:{row['at']}")


def digest() -> None:
    today = db.now().astimezone(config.RIYADH)
    day_ago = db.iso(db.now() - timedelta(hours=24))
    with db.session() as con:
        args = {"cutoff": jobs.cutoff(), "since": day_ago}
        fresh = con.execute(f"SELECT * FROM jobs WHERE {jobs.VISIBLE} AND created_at >= :since ORDER BY verdict = 'apply' DESC, score DESC", args).fetchall()
        check = con.execute(f"SELECT COUNT(*) FROM jobs WHERE {jobs.NEEDS_CHECK}", args).fetchone()[0]
        steps = con.execute("SELECT company, title, next_step FROM applications WHERE next_at IS NOT NULL AND next_at <= ? AND status NOT IN ('rejected','withdrawn')",
                            (db.iso(today.replace(hour=23, minute=59)),)).fetchall()
        meets = con.execute("SELECT * FROM interviews WHERE status = 'scheduled' AND at BETWEEN ? AND ? ORDER BY at",
                            (db.iso(), db.iso(db.now() + timedelta(days=2)))).fetchall()
        runs = con.execute("SELECT status, COUNT(*) FROM runs WHERE started_at >= ? GROUP BY status", (day_ago,)).fetchall()
        lines = [f"وظائف جديدة مؤكدة: {len(fresh)}"]
        lines += [f"- {j['score']}% {'قدم' if j['verdict'] == 'apply' else 'لا تقدم'}: {j['title']} - {j['company']} ({j['city']})" for j in fresh[:8]]
        if check:
            lines.append(f"بانتظار تأكيدك للرابط: {check}")
        if meets:
            lines += ["", "مقابلات قريبة:"] + [f"- {db.parse_iso(m['at']).astimezone(config.RIYADH):%m-%d %H:%M} {m['company']}" for m in meets]
        if steps:
            lines += ["", "متابعات مستحقة:"] + [f"- {s['company']}: {s['next_step'] or s['title']}" for s in steps]
        bad = sum(n for status, n in runs if status in ("failed", "partial", "interrupted"))
        lines += ["", f"جولات البحث خلال 24 ساعة: {sum(n for _, n in runs)}" + (f"، منها {bad} فيها أخطاء" if bad else "")]
        notify.push(con, "digest", f"ملخص الوظائف {today:%Y-%m-%d}", "\n".join(lines), "/", dedupe=f"digest:{today:%Y-%m-%d}")


def match_reply(message: dict, apps) -> int | None:
    """التقديم الذي تخصه الرسالة: بريد مطابق، أو نطاق الشركة، أو اسمها في المرسل/العنوان."""
    sender, domain = message["from"], message["from"].rsplit("@", 1)[-1]
    for app in apps:
        if sender in json.loads(app["emails"]):
            return app["id"]
    if domain not in _FREE_MAIL:
        for app in apps:
            if domain in {e.rsplit("@", 1)[-1] for e in json.loads(app["emails"])}:
                return app["id"]
    head = f" {company_key(message['name'] + ' ' + message['subject'] + ' ' + domain.split('.')[0])} "
    for app in apps:
        key = app["company_key"]
        if len(key) >= 3 and f" {key} " in head:
            return app["id"]
    return None


_INVITE = re.compile(r"interview|مقابله|schedule a (?:call|meeting)|teams\.microsoft|zoom\.us|meet\.google")


def check_replies(fetch=None) -> int:
    if fetch is None:
        from .sources.mail import fetch_recent as fetch
    count = 0
    messages = fetch()
    with db.session() as con:
        apps = con.execute("SELECT * FROM applications WHERE status NOT IN ('rejected', 'withdrawn') ORDER BY applied_at DESC").fetchall()
        by_id = {a["id"]: a for a in apps}
        for msg in messages:
            if con.execute("SELECT 1 FROM mail_seen WHERE message_id = ?", (msg["id"],)).fetchone():
                continue
            con.execute("INSERT INTO mail_seen VALUES (?, ?)", (msg["id"], db.iso()))
            from .sources.mail import board_of
            if board_of(msg["from"]) or msg["from"] == config.env("IMAP_USER").lower():
                continue
            app_id = match_reply(msg, apps)
            if not app_id or db.iso(msg["sent"]) < by_id[app_id]["applied_at"][:10]:
                continue
            app = by_id[app_id]
            invite = bool(_INVITE.search(norm(msg["subject"] + " " + msg["text"])))
            excerpt = f"{msg['subject']}\n{msg['text'][:600]}".strip()
            # الحالة لا تتغير آليًا إلى مقابلة أو رفض: القرار لخالد بعد قراءة الرسالة.
            con.execute("UPDATE applications SET reply = ?, reply_at = ?, updated_at = ?, status = CASE WHEN status = 'applied' THEN 'replied' ELSE status END WHERE id = ?",
                        (excerpt, db.iso(msg["sent"]), db.iso(), app_id))
            notify.push(con, "reply", ("دعوة مقابلة محتملة من " if invite else "رد من ") + app["company"],
                        f"{app['title']}\n{msg['subject']}", f"/applications/{app_id}", dedupe=f"reply:{msg['id']}")
            count += 1
        con.execute("DELETE FROM mail_seen WHERE at < ?", (db.iso(db.now() - timedelta(days=60)),))
    return count
