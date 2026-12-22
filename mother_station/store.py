"""SQLite storage: cookies, events, Mothers seen, and settings."""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

SCHEMA_VERSION = 4   # 2: applications using several Cookies; 3: one installation per application and Cookie;
                     # 4: only the Cookies added on purpose are kept (others nearby are ignored)

SCHEMA = """
create table if not exists meta (key text primary key, value text);
create table if not exists cookies (
    node text primary key,
    first_seen real not null,
    printed_name text not null default '',
    nickname text not null default '',
    color text not null default 'grey',
    app text not null default 'none',
    paused integer not null default 0
);
create table if not exists events (
    id integer primary key,
    ts real not null,
    node text not null,
    feed_type integer not null,
    value text not null default '',
    signal text not null default ''
);
create index if not exists events_node_feed_ts on events (node, feed_type, ts);
create index if not exists events_ts on events (ts);
create table if not exists mothers (
    serial text primary key,
    firmware text not null default '',
    first_seen real not null,
    last_seen real not null,
    last_ip text not null default '',
    nickname text not null default ''
);
create table if not exists settings (key text primary key, value text not null);
create table if not exists app_installs (
    app text primary key,
    installed real not null,
    settings text not null default '{}'
);
create table if not exists app_cookies (
    app text not null,
    node text not null,
    primary key (app, node)
);
create table if not exists outages (
    start real not null,
    end real not null,
    reason text not null         -- "station": the station was not running; "mother": no Mother connected
);

create table if not exists installations (
    id integer primary key,
    app text not null,
    node text not null,
    title text not null default '',
    settings text not null default '{}',
    paused integer not null default 0,
    position integer not null default 0,
    created real not null,
    unique (app, node)
);
"""

COOKIE_FIELDS = ("printed_name", "nickname", "color", "app", "paused")


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("pragma journal_mode=wal")
        self.db.executescript(SCHEMA)
        self.db.execute("insert or ignore into meta values ('schema_version', ?)", (str(SCHEMA_VERSION),))
        self.migrate_single_apps()
        self.migrate_installations()
        self.migrate_adopted_cookies()
        self.db.execute("update meta set value=? where key='schema_version'", (str(SCHEMA_VERSION),))

    def migrate_adopted_cookies(self) -> None:
        """Version 4: the station keeps only the Cookies added on purpose. Before, every Cookie heard was
        kept; those never named nor given an App (a neighbour's, heard by chance) are forgotten."""
        if int(self.get("cookies_adopted_v4") or 0):
            return
        named = {r[0] for r in self.db.execute("select node from cookies where printed_name!='' or nickname!=''")}
        used = {r[0] for r in self.db.execute("select node from installations")}
        for (node,) in self.db.execute("select node from cookies").fetchall():
            if node not in named | used:
                self.forget_cookie(node)
        self.put("cookies_adopted_v4", "1")

    def close(self) -> None:
        self.db.close()

    # --- events and cookies -------------------------------------------------------------------

    def add_event(self, node: str, feed_type: int, value: str, signal: str = "", ts: float | None = None) -> float:
        """Store an event; returns its timestamp. The hub only stores events of the station's Cookies
        (added on purpose) and of the Mother."""
        ts = time.time() if ts is None else ts
        with self.db:
            if node:
                self.db.execute("insert or ignore into cookies (node, first_seen) values (?, ?)", (node, ts))
            self.db.execute("insert into events (ts, node, feed_type, value, signal) values (?,?,?,?,?)",
                            (ts, node, feed_type, value, signal))
        return ts

    def adopt_cookie(self, node: str, printed_name: str = "") -> None:
        """Add a Cookie (or a radio sensor) to the station, found with "Search for a Cookie"."""
        self.db.execute("insert or ignore into cookies (node, first_seen, printed_name) values (?, ?, ?)",
                        (node, time.time(), printed_name))

    def forget_cookie(self, node: str) -> None:
        """Remove a Cookie from the station, with its history and its Apps."""
        with self.db:
            for table in ("events", "installations", "app_cookies", "cookies"):
                self.db.execute(f"delete from {table} where node=?", (node,))

    def events(self, node: str, feed_types: tuple[int, ...], since: float = 0, limit: int | None = None) -> list:
        marks = ",".join("?" * len(feed_types))
        query = f"select ts, feed_type, value, signal from events where node=? and feed_type in ({marks}) and ts>=? order by ts"
        args: list = [node, *feed_types, since]
        if limit:
            query = f"select * from ({query.replace('order by ts', 'order by ts desc')} limit ?) order by ts"
            args.append(limit)
        return [tuple(r) for r in self.db.execute(query, args)]

    def last_event(self, node: str, feed_types: tuple[int, ...] | None = None):
        if feed_types:
            marks = ",".join("?" * len(feed_types))
            row = self.db.execute(f"select ts, feed_type, value, signal from events where node=? and feed_type in ({marks}) "
                                  "order by ts desc limit 1", (node, *feed_types)).fetchone()
        else:
            row = self.db.execute("select ts, feed_type, value, signal from events where node=? order by ts desc limit 1",
                                  (node,)).fetchone()
        return tuple(row) if row else None

    def last_signal(self, node: str) -> str | None:
        row = self.db.execute("select signal from events where node=? and signal!='' order by ts desc limit 1",
                              (node,)).fetchone()
        return row[0] if row else None

    def cookies(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from cookies order by first_seen")]

    def cookie(self, node: str) -> dict | None:
        row = self.db.execute("select * from cookies where node=?", (node,)).fetchone()
        return dict(row) if row else None

    def update_cookie(self, node: str, **values) -> None:
        if "app" in values:   # former single-application field: now a link to that one application
            app = values.pop("app")
            self.db.execute("insert or ignore into cookies (node, first_seen) values (?, ?)", (node, time.time()))
            self.set_cookie_apps(node, [] if app in (None, "", "none") else [app])
        values = {k: v for k, v in values.items() if k in COOKIE_FIELDS}
        if not values:
            return
        with self.db:
            self.db.execute("insert or ignore into cookies (node, first_seen) values (?, ?)", (node, time.time()))
            sets = ", ".join(f"{k}=?" for k in values)
            self.db.execute(f"update cookies set {sets} where node=?", (*values.values(), node))

    # --- outages: periods when the station could not hear the Cookies live -------------------------

    def add_outage(self, start: float, end: float, reason: str) -> None:
        if end - start < 120:      # shorter than two minutes: a simple reconnection
            return
        with self.db:
            self.db.execute("insert into outages (start, end, reason) values (?, ?, ?)", (start, end, reason))
            self.db.execute("delete from outages where end < ?", (end - 400 * 86400,))

    def outages(self, since: float) -> list[tuple[float, float, str]]:
        return [tuple(r) for r in self.db.execute(
            "select start, end, reason from outages where end > ? order by start", (since,))]

    def history(self, node: str, feed_type: int, since: float) -> list[tuple[float, str]]:
        return [(r[0], r[1]) for r in self.db.execute(
            "select ts, value from events where node=? and feed_type=? and ts>=? order by ts", (node, feed_type, since))]

    def recent_events(self, limit: int = 200) -> list[dict]:
        rows = self.db.execute("select ts, node, feed_type, value, signal from events order by id desc limit ?", (limit,))
        return [dict(r) for r in rows]

    # --- mothers ---------------------------------------------------------------------------------

    def mother_seen(self, serial: str, firmware: str, ip: str) -> None:
        now = time.time()
        with self.db:
            self.db.execute("insert or ignore into mothers (serial, first_seen, last_seen) values (?,?,?)",
                            (serial, now, now))
            self.db.execute("update mothers set firmware=?, last_seen=?, last_ip=? where serial=?",
                            (firmware, now, ip, serial))

    def mothers(self) -> list[dict]:
        return [dict(r) for r in self.db.execute("select * from mothers order by first_seen")]

    def update_mother(self, serial: str, nickname: str) -> None:
        with self.db:
            self.db.execute("update mothers set nickname=? where serial=?", (nickname, serial))

    # --- settings --------------------------------------------------------------------------------

    def get(self, key: str, default=None):
        row = self.db.execute("select value from settings where key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key: str, value) -> None:
        with self.db:
            self.db.execute("insert into settings values (?, ?) on conflict(key) do update set value=excluded.value",
                            (key, json.dumps(value)))

    # --- applications ----------------------------------------------------------------------------
    # An *installation* is one application on one Cookie: a dashboard tile with its own title,
    # settings (alerts...) and pause. An application can be installed on several Cookies (one
    # installation each), and a Cookie can carry several applications, but each application only
    # once per Cookie. Tables app_installs and app_cookies are the version-2 model, kept read-only
    # for the migration.

    def migrate_single_apps(self) -> None:
        """Version 1: turn the former "one application per Cookie" field into links (once)."""
        if self.db.execute("select 1 from meta where key='apps_migrated'").fetchone():
            return
        with self.db:
            for node, app in self.db.execute("select node, app from cookies where app not in ('', 'none')").fetchall():
                self.db.execute("insert or ignore into app_installs (app, installed) values (?, ?)", (app, time.time()))
                self.db.execute("insert or ignore into app_cookies (app, node) values (?, ?)", (app, node))
            self.db.execute("insert or replace into meta values ('apps_migrated', '1')")

    def migrate_installations(self) -> None:
        """Version 2: one installation per (application, Cookie) link (once). The alert settings of
        the time stay as station-wide values that each installation starts from."""
        if self.db.execute("select 1 from meta where key='installations_migrated'").fetchone():
            return
        with self.db:
            links = self.db.execute("select c.app, c.node from app_cookies c join app_installs i on i.app = c.app "
                                    "order by i.installed, c.node").fetchall()
            for position, (app, node) in enumerate(links):
                self.db.execute("insert or ignore into installations (app, node, position, created) values (?,?,?,?)",
                                (app, node, position, time.time()))
            self.db.execute("insert or replace into meta values ('installations_migrated', '1')")

    @staticmethod
    def _installation(row) -> dict:
        d = dict(row)
        d["settings"] = json.loads(d["settings"] or "{}")
        d["paused"] = bool(d["paused"])
        return d

    def installations(self, app: str | None = None, node: str | None = None) -> list[dict]:
        where, args = [], []
        if app is not None:
            where.append("app=?"); args.append(app)
        if node is not None:
            where.append("node=?"); args.append(node)
        sql = "select * from installations" + (" where " + " and ".join(where) if where else "") + " order by position, id"
        return [self._installation(r) for r in self.db.execute(sql, args)]

    def installation(self, inst_id: int) -> dict | None:
        row = self.db.execute("select * from installations where id=?", (int(inst_id),)).fetchone()
        return self._installation(row) if row else None

    def find_installation(self, app: str, node: str) -> dict | None:
        row = self.db.execute("select * from installations where app=? and node=?", (app, node)).fetchone()
        return self._installation(row) if row else None

    def add_installation(self, app: str, node: str, title: str = "", settings: dict | None = None) -> int:
        """Install an application on a Cookie; returns the installation's id (the existing one if the
        application is already on that Cookie)."""
        existing = self.find_installation(app, node)
        if existing:
            return existing["id"]
        with self.db:
            self.db.execute("insert or ignore into cookies (node, first_seen) values (?, ?)", (node, time.time()))
            position = self.db.execute("select coalesce(max(position), -1) + 1 from installations").fetchone()[0]
            cur = self.db.execute("insert into installations (app, node, title, settings, position, created) "
                                  "values (?,?,?,?,?,?)", (app, node, title, json.dumps(settings or {}), position, time.time()))
        return cur.lastrowid

    def update_installation(self, inst_id: int, **values) -> None:
        values = {k: v for k, v in values.items() if k in ("node", "title", "settings", "paused", "position")}
        if "settings" in values:
            values["settings"] = json.dumps(values["settings"])
        if "paused" in values:
            values["paused"] = int(bool(values["paused"]))
        if not values:
            return
        with self.db:
            sets = ", ".join(f"{k}=?" for k in values)
            self.db.execute(f"update installations set {sets} where id=?", (*values.values(), int(inst_id)))

    def delete_installation(self, inst_id: int) -> None:
        with self.db:
            self.db.execute("delete from installations where id=?", (int(inst_id),))

    def reorder_installations(self, ordered_ids: list[int]) -> list[dict]:
        """Save the display order of installations; any omitted installation stays at the end."""
        existing = [i["id"] for i in self.installations()]
        existing_set = set(existing)
        seen: set[int] = set()
        final: list[int] = []
        for raw_id in ordered_ids:
            if raw_id in existing_set and raw_id not in seen:
                seen.add(raw_id)
                final.append(raw_id)
        for inst_id in existing:
            if inst_id not in seen:
                final.append(inst_id)
        with self.db:
            for position, inst_id in enumerate(final):
                self.db.execute("update installations set position=? where id=?", (position, inst_id))
        return self.installations()

    # Shortcuts by application or by Cookie (the "My things" checkboxes, the prototype import)

    def cookie_apps(self, node: str) -> list[str]:
        return [i["app"] for i in self.installations(node=node)]

    def app_cookies(self, app: str) -> list[str]:
        return [i["node"] for i in self.installations(app=app)]

    def installed_apps(self) -> dict:
        """{app: {"cookies": [node, ...], "installations": [id, ...]}} for applications on at least one Cookie."""
        result: dict = {}
        for i in self.installations():
            entry = result.setdefault(i["app"], {"cookies": [], "installations": []})
            entry["cookies"].append(i["node"])
            entry["installations"].append(i["id"])
        return result

    def set_cookie_apps(self, node: str, apps: list[str]) -> None:
        """Make a Cookie carry exactly these applications (keeps the installations already there)."""
        for i in self.installations(node=node):
            if i["app"] not in apps:
                self.delete_installation(i["id"])
        for app in apps:
            self.add_installation(app, node)

    def set_app_cookies(self, app: str, nodes: list[str]) -> None:
        """Install an application on exactly these Cookies (keeps the installations already there)."""
        for i in self.installations(app=app):
            if i["node"] not in nodes:
                self.delete_installation(i["id"])
        for node in nodes:
            self.add_installation(app, node)

    def uninstall_app(self, app: str) -> None:
        with self.db:
            self.db.execute("delete from installations where app=?", (app,))

    def use_name(self, app: str | None, node: str) -> str:
        """Name of a Cookie as one application shows it: the installation's title, else the Cookie's name."""
        inst = self.find_installation(app, node) if app else None
        if inst and inst["title"]:
            return inst["title"]
        cookie = self.cookie(node)
        return (cookie["nickname"] or cookie["printed_name"] or node) if cookie else ""
