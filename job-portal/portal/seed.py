"""بيانات البداية: الملف الشخصي وبنك الحقائق والمصادر من seed/profile.json."""
from __future__ import annotations

import json

from . import config


def load(con) -> None:
    from . import db

    path = config.BASE_DIR / "seed" / "profile.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    db.set_profile(con, data["profile"])
    for i, f in enumerate(data["facts"]):
        con.execute(
            "INSERT INTO facts (kind, text_ar, text_en, tags, confirmed, origin, sort) VALUES (?,?,?,?,?,?,?)",
            (f["kind"], f["ar"], f["en"], " ".join(f["tags"]), int(f["confirmed"]), f["origin"], i * 10))
    for s in data["sources"]:
        con.execute("INSERT INTO sources (kind, name, target, enabled) VALUES (?,?,?,1)",
                    (s["kind"], s["name"], s["target"]))
    for key, value in data["settings"].items():
        db.set_setting(con, key, value)
