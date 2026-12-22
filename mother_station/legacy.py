"""Import data collected by the 2026 prototype server (mother.db + applications.json)."""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

from .store import Store

APP_NAMES = {"aucune": "none", "temperature": "temperature", "frigo": "fridge", "porte": "door",
             "medicament": "medication", "plante": "plant", "cafe": "coffee", "activite": "activity",
             "intrusion": "intrusion", "presence": "presence", "objet": "object"}
COLOR_NAMES = {"vert": "green", "orange": "orange", "bleu": "blue", "jaune": "yellow", "rouge": "red",
               "violet": "purple", "rose": "pink", "gris": "grey"}


def _ts(text: str) -> float | None:
    try:
        return dt.datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return None


def import_legacy(folder: str | Path, store: Store, force: bool = False) -> str:
    """Import the prototype's data. Raises FileNotFoundError when the folder holds neither file.

    Events already present (same time, Cookie, type and value) are skipped, so a forced re-import
    does not duplicate them.
    """
    folder = Path(folder).expanduser().resolve()
    db_path = folder / "mother.db"
    apps_path = folder / "applications.json"
    if not db_path.is_file() and not apps_path.is_file():
        raise FileNotFoundError(f"neither mother.db nor applications.json found in {folder}")
    if store.get("legacy_imported") and not force:
        return "Already imported: nothing done (use --force to import again)."
    lines = [f"Importing from {folder}"]
    if db_path.is_file():
        source = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        count = 0
        with store.db:
            for node, first_seen in source.execute("select node, first_seen from cookies"):
                ts = _ts(first_seen) or 0
                store.db.execute("insert or ignore into cookies (node, first_seen) values (?, ?)", (str(node).upper(), ts))
            for date, node, feed, signal, value in source.execute(
                    "select date, node, feed_type, signal, value from events order by date"):
                ts = _ts(date)
                try:
                    feed = int(feed)
                except (TypeError, ValueError):
                    continue
                if ts is None:
                    continue
                row = (ts, str(node or "").upper(), feed, str(value or ""), str(signal or ""))
                cursor = store.db.execute(
                    "insert into events (ts, node, feed_type, value, signal) select ?,?,?,?,? where not exists "
                    "(select 1 from events where ts=? and node=? and feed_type=? and value=?)", row + row[:4])
                count += cursor.rowcount
        source.close()
        lines.append(f"{count} events imported from {db_path.name}")
    else:
        lines.append(f"{db_path} not found")

    if apps_path.is_file():
        data = json.loads(apps_path.read_text(encoding="utf-8"))
        for node, conf in data.items():
            if node.startswith("_") or not isinstance(conf, dict):
                continue
            store.update_cookie(node.upper(), printed_name=str(conf.get("naissance", ""))[:40],
                                nickname=str(conf.get("nom", ""))[:40],
                                color=COLOR_NAMES.get(conf.get("couleur"), "grey"),
                                app=APP_NAMES.get(conf.get("app"), "none"), paused=1 if conf.get("pause") else 0)
        mother = data.get("_mother", {})
        look = {}
        if mother.get("yeux"):
            look["eyes"] = mother["yeux"]
        if "volume" in mother:
            look["volume"] = int(mother["volume"])
        if "nuit" in mother:
            look["night"] = bool(mother["nuit"])
        if mother.get("bouche") not in (None, "255,0,0"):
            look["mouth"] = mother["bouche"]
        if look:
            store.put("mother_look", {**(store.get("mother_look") or {}), **look})
        alarms = mother.get("reveils") or ([mother["reveil"]] if mother.get("reveil") else [])
        store.put("alarms", [{"id": f"a{i}", "label": a.get("nom", ""), "enabled": bool(a.get("actif")),
                              "time": a.get("heure", "07:00"), "days": a.get("jours", []),
                              "sound": a.get("son", "wakeup")} for i, a in enumerate(alarms)])
        if mother.get("nom"):
            store.put("legacy_mother_name", mother["nom"])
        lines.append(f"settings imported from {apps_path.name} ({len(alarms)} alarms)")
    else:
        lines.append(f"{apps_path} not found")
    store.put("legacy_imported", True)
    return "\n".join(lines)
