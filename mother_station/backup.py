"""Configuration backup of a station: export to a JSON document, restore from it.

The document holds what the owner has set up (names, colours, Apps and their alerts, alarms, the
Mother's look, phone notifications), not the history of events, which stays in the database. It is the
file that mother-hub keeps, encrypted (see hublink.py).
"""

from __future__ import annotations

import json
import time

from . import __version__
from .apps import APPS, COLORS

FORMAT = "mother-station-backup"
VERSION = 1

# Settings (store.get/put) that belong to the owner's configuration
SETTINGS = ("mother_look", "alarms", "alert_rules", "phone_notify", "pending_mother_name", "legacy_mother_name")


class BackupError(ValueError):
    """The document cannot be restored (wrong format, newer version, invalid content)."""


def export_config(store) -> dict:
    """The station's configuration, as a JSON-serialisable document."""
    return {
        "format": FORMAT,
        "version": VERSION,
        "created": int(time.time()),
        "station_version": __version__,
        "mothers": [{"serial": m["serial"], "nickname": m["nickname"]} for m in store.mothers()],
        "cookies": [{"node": c["node"], "printed_name": c["printed_name"], "nickname": c["nickname"],
                     "color": c["color"], "paused": bool(c["paused"])} for c in store.cookies()],
        "installations": [{"app": i["app"], "node": i["node"], "title": i["title"], "settings": i["settings"],
                           "paused": i["paused"], "position": i["position"]} for i in store.installations()],
        "settings": {key: store.get(key) for key in SETTINGS if store.get(key) is not None},
    }


def _text(value, limit: int = 100) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise BackupError("invalid text")
    return value.strip()


def check(document) -> dict:
    """Validates a backup document; returns it cleaned. Raises BackupError."""
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise BackupError("not a Mother station backup")
    if not isinstance(document.get("version"), int) or document["version"] > VERSION:
        raise BackupError("backup made by a newer version of Mother station")
    try:
        mothers = [{"serial": _text(m["serial"], 64), "nickname": _text(m.get("nickname", ""), 40)}
                   for m in document.get("mothers", [])]
        cookies = []
        for c in document.get("cookies", []):
            node = _text(c["node"], 32).upper()
            if not node or not node.isalnum():
                raise BackupError("invalid Cookie id")
            cookies.append({"node": node, "printed_name": _text(c.get("printed_name", ""), 40),
                            "nickname": _text(c.get("nickname", ""), 40),
                            "color": c.get("color") if c.get("color") in COLORS else "grey",
                            "paused": bool(c.get("paused", False))})
        known = {c["node"] for c in cookies}
        installs, seen = [], set()
        for i in document.get("installations", []):
            app, node = i["app"], _text(i["node"], 32).upper()
            if app not in APPS or app == "none" or node not in known or (app, node) in seen:
                continue   # unknown application, or a Cookie that is not in the backup: skipped
            seen.add((app, node))
            settings = i.get("settings") or {}
            if not isinstance(settings, dict):
                raise BackupError("invalid App settings")
            installs.append({"app": app, "node": node, "title": _text(i.get("title", ""), 40), "settings": settings,
                             "paused": bool(i.get("paused", False)), "position": int(i.get("position", 0))})
        settings = {k: v for k, v in (document.get("settings") or {}).items() if k in SETTINGS}
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        if isinstance(exc, BackupError):
            raise
        raise BackupError("invalid backup content") from None
    return {"mothers": mothers, "cookies": cookies, "installations": installs, "settings": settings,
            "created": document.get("created"), "station_version": document.get("station_version", "")}


def summary(document: dict) -> dict:
    """What a backup holds, to show before restoring it."""
    clean = check(document)
    return {"created": clean["created"], "station_version": clean["station_version"],
            "mothers": len(clean["mothers"]), "cookies": len(clean["cookies"]),
            "installations": len(clean["installations"]), "alarms": len(clean["settings"].get("alarms") or [])}


def restore_config(store, document) -> dict:
    """Replaces the configuration with the backup's, in one transaction. Events are kept.

    Cookies and Mothers of the backup are created when unknown; those that exist here but not in the
    backup are kept, without Apps."""
    clean = check(document)
    now = time.time()
    db = store.db
    db.execute("begin")
    try:
        for m in clean["mothers"]:
            db.execute("insert or ignore into mothers (serial, first_seen, last_seen) values (?, ?, ?)", (m["serial"], now, 0))
            db.execute("update mothers set nickname=? where serial=?", (m["nickname"], m["serial"]))
        for c in clean["cookies"]:
            db.execute("insert or ignore into cookies (node, first_seen) values (?, ?)", (c["node"], now))
            db.execute("update cookies set printed_name=?, nickname=?, color=?, paused=? where node=?",
                       (c["printed_name"], c["nickname"], c["color"], int(c["paused"]), c["node"]))
        db.execute("delete from installations")
        for i in sorted(clean["installations"], key=lambda i: i["position"]):
            db.execute("insert into installations (app, node, title, settings, paused, position, created) values (?,?,?,?,?,?,?)",
                       (i["app"], i["node"], i["title"], json.dumps(i["settings"]), int(i["paused"]),
                        i["position"], now))
        for key in SETTINGS:
            db.execute("delete from settings where key=?", (key,))
        for key, value in clean["settings"].items():
            db.execute("insert into settings values (?, ?)", (key, json.dumps(value)))
        db.execute("commit")
    except BaseException:
        db.execute("rollback")
        raise
    return {"mothers": len(clean["mothers"]), "cookies": len(clean["cookies"]),
            "installations": len(clean["installations"])}
