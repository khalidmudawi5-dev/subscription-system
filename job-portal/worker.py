"""خدمة البحث والتنبيهات المستقلة. تعمل دون متصفح ودون أي جلسة محادثة.

  python worker.py          خدمة دائمة
  python worker.py --once   دورة واحدة للمهام المستحقة (Cron أو Task Scheduler كل 10 دقائق)
  python worker.py --search بحث فوري ثم خروج
"""
from __future__ import annotations

import argparse
import os
import signal
import sys
import threading

from portal import config, db, tasks

STOP = threading.Event()


class Lock:
    """نسخة worker واحدة فقط لكل مجلد بيانات. القفل يحرره نظام التشغيل عند توقف العملية."""

    def __init__(self):
        self.handle = open(config.data_dir() / "worker.lock", "a+")

    def acquire(self) -> bool:
        try:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False


def beat() -> None:
    with db.session() as con:
        db.set_setting(con, "worker_beat", db.iso())


def _heartbeat() -> None:
    # خيط منفصل حتى لا تبدو الخدمة متوقفة أثناء بحث طويل.
    while not STOP.wait(30):
        try:
            beat()
        except Exception as exc:
            print("heartbeat:", exc, file=sys.stderr)


def main() -> int:
    config.utf8_console()
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--search", action="store_true")
    args = parser.parse_args()
    db.init()
    lock = Lock()
    if not lock.acquire():
        print("توجد نسخة worker أخرى تعمل الآن.")
        return 1
    beat()
    if args.search:
        with db.session() as con:
            db.set_setting(con, "search_now", "1")
    if args.once or args.search:
        tasks.tick()
        return 0
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: STOP.set())
    threading.Thread(target=_heartbeat, daemon=True).start()
    print(f"Worker يعمل. البحث كل {config.search_interval_hours()} ساعات. البيانات: {config.data_dir()}", flush=True)
    while not STOP.is_set():
        tasks.tick()
        STOP.wait(20)
    return 0


if __name__ == "__main__":
    sys.exit(main())
