"""Alerts: rules that watch the Cookies and the Mother, and where to send each alert.

A rule is either an *event* rule (it fires when something happens, e.g. the fridge is opened) or a
*condition* rule (it is active while something is true, e.g. a battery is low, and ends by itself).
Each rule has default settings: thresholds and destinations ("channels"), which the owner can change.

Channels:
- "mother":    an eye animation on the Mother, with a sound when the rule has one
- "dashboard": a banner on the dashboard until the alert ends or is acknowledged
- "browser":   a system notification from the browser (needs the dashboard open somewhere)
- "phone":     a push notification through ntfy (https://ntfy.sh or a self-hosted server)
Every alert is kept in the history whatever its channels.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import time
import urllib.request
from dataclasses import dataclass

from . import protocol as p
from .apps import GESTURE_GAP, app_params, barometer_forecast, coffee_stock, coffees, local_midnight, someone_home, walk_days, walk_summary
from .store import Store

log = logging.getLogger("mother_station")

CHANNELS = ("mother", "dashboard", "browser", "phone")
SEVERITIES = ("info", "warning", "alert")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


@dataclass(frozen=True)
class Rule:
    id: str
    kind: str                 # "event" or "condition"
    severity: str
    app: str | None           # Cookie application concerned (None: not a Cookie rule)
    channels: tuple           # channels on by default
    params: dict              # default thresholds
    mother_channel: bool = True   # False when the Mother cannot be used (e.g. she is offline)
    available: bool = True        # False: not reliable yet with the data Cookies send
    enabled: bool = True


RULES = [
    Rule("fridge_opened", "event", "info", "fridge", ("mother",), {"sound": False}),
    Rule("fridge_open_long", "condition", "warning", "fridge", ("mother", "dashboard", "browser", "phone"),
         {"minutes": 2}, available=False, enabled=False),
    Rule("night_snack", "event", "info", "fridge", (), {"start": "23:00", "end": "06:00"}),
    Rule("fridge_warm", "condition", "alert", "fridge", ("dashboard", "browser", "phone"), {"max_c": 8, "minutes": 15}),
    Rule("battery_low", "condition", "warning", None, ("dashboard", "browser"), {"volts": 2.6}),
    Rule("cookie_silent", "condition", "warning", None, ("dashboard", "browser"), {"hours": 6}),
    Rule("mother_offline", "condition", "alert", None, ("dashboard", "browser", "phone"), {"minutes": 10},
         mother_channel=False),
    Rule("medication_missed", "condition", "warning", "medication", ("mother", "dashboard", "phone"),
         {"time": "09:00", "grace": 30}),
    Rule("plant_water", "condition", "info", "plant", ("mother", "dashboard"), {"days": 3, "time": "09:00"}),
    Rule("intrusion", "event", "alert", "intrusion", ("mother", "dashboard", "browser", "phone"), {}),
    Rule("welcome_home", "event", "info", "presence", ("mother",), {"away_minutes": 10, "place": "home", "place_name": ""}),
    Rule("door_while_away", "event", "alert", "door", ("mother", "dashboard", "browser", "phone"), {}),
    Rule("walk_goal", "event", "info", "walk", ("mother",), {}),
    Rule("coffee_made", "event", "info", "coffee", ("mother",), {"sound": True}),
    Rule("coffee_water", "condition", "warning", "coffee", ("mother", "dashboard", "browser"), {}),
    Rule("coffee_beans", "condition", "warning", "coffee", ("mother", "dashboard", "browser"), {}),
    Rule("storm_likely", "condition", "warning", "barometer", ("mother", "dashboard", "browser"), {}),
]
RULES_BY_ID = {r.id: r for r in RULES}

# Eye animations on the Mother: (colour, number of blinks, on ms, off ms, sound or None, fade)
ANIMATIONS = {
    "fridge_opened": ("255,255,255", 1, 250, 250, "fridge", False),
    "fridge_open_long": ("255,140,0", 6, 400, 300, "fridge", False),
    "medication_missed": ("150,80,255", 4, 900, 600, "medication", True),
    "plant_water": ("0,220,90", 4, 900, 600, "plant", True),
    "intrusion": ("255,0,0", 10, 200, 150, "generic", False),
    "welcome_home": ("0,220,90", 2, 400, 300, "presencein", False),
    "door_while_away": ("255,0,0", 10, 200, 150, "door", False),
    "walk_goal": ("0,220,90", 3, 500, 300, "walk", True),
    "coffee_made": ("255,140,0", 2, 400, 300, "coffee", True),
    "coffee_water": ("0,120,255", 4, 600, 400, "water", True),
    "coffee_beans": ("150,75,0", 4, 600, 400, "coffee", True),
    "storm_likely": ("255,200,0", 6, 250, 250, "down", False),
}
# Sound of each rule, on the Mother (with her animation) and in the browser; the owner can choose
# another one per rule, or none ("").
DEFAULT_SOUNDS = {
    "fridge_opened": "fridge", "fridge_open_long": "fridge", "night_snack": "fridge", "fridge_warm": "temperature",
    "battery_low": "down", "cookie_silent": "hum", "mother_offline": "down", "medication_missed": "medication",
    "plant_water": "plant", "intrusion": "generic", "welcome_home": "presencein",
    "door_while_away": "door", "walk_goal": "walk",
    "coffee_made": "coffee", "coffee_water": "water", "coffee_beans": "down", "storm_likely": "down",
}

# Rules allowed to use the Mother in night mode (silently for all but intrusion)
NIGHT_ALLOWED = {"intrusion", "door_while_away"}

# Texts for phone notifications (the web interface has its own translations)
TEXTS = {
    "fr": {
        "fridge_opened": "{name} : le frigo vient d'être ouvert",
        "fridge_open_long": "{name} : le frigo est resté ouvert",
        "night_snack": "{name} : frigo ouvert pendant la nuit",
        "fridge_warm": "{name} : il fait {value} °C dans le frigo",
        "battery_low": "{name} : pile faible ({value} V)",
        "cookie_silent": "{name} : aucune nouvelle depuis {value} h",
        "mother_offline": "La Mother est déconnectée",
        "medication_missed": "{name} : médicament pas encore pris",
        "plant_water": "{name} : pensez à arroser",
        "intrusion": "{name} : mouvement détecté !",
        "welcome_home": "{name} est de retour {place}",
        "door_while_away": "{name} : porte ouverte alors que personne n'est à la maison !",
        "walk_goal": "{name} : objectif de pas atteint, bravo !",
        "coffee_made": "{name} : un café !",
        "coffee_water": "{name} : plus d'eau dans le réservoir ({value} cafés depuis le remplissage)",
        "coffee_beans": "{name} : plus de grains de café ({value} cafés depuis le remplissage)",
        "storm_likely": "{name} : orage probable, la pression a chuté de {value} hPa en 3 h",
        "test": "Test de notification Mother station",
    },
    "en": {
        "fridge_opened": "{name}: the fridge was just opened",
        "fridge_open_long": "{name}: the fridge was left open",
        "night_snack": "{name}: fridge opened during the night",
        "fridge_warm": "{name}: it is {value} °C in the fridge",
        "battery_low": "{name}: low battery ({value} V)",
        "cookie_silent": "{name}: no news for {value} h",
        "mother_offline": "The Mother is disconnected",
        "medication_missed": "{name}: medication not taken yet",
        "plant_water": "{name}: time to water",
        "intrusion": "{name}: movement detected!",
        "welcome_home": "{name} is back {place}",
        "door_while_away": "{name}: door opened while nobody is home!",
        "walk_goal": "{name}: step goal reached, well done!",
        "coffee_made": "{name}: a coffee!",
        "coffee_water": "{name}: the water tank is empty ({value} coffees since it was filled)",
        "coffee_beans": "{name}: out of coffee beans ({value} coffees since the hopper was filled)",
        "storm_likely": "{name}: storm likely, the pressure fell {value} hPa in 3 h",
        "test": "Mother station test notification",
    },
}

SCHEMA = """
create table if not exists alerts (
    id integer primary key,
    rule text not null,
    node text not null default '',
    severity text not null,
    started real not null,
    ended real,
    acked real,
    params text not null default '{}'
);
create index if not exists alerts_open on alerts (rule, node, ended);
"""


def default_settings(rule: Rule) -> dict:
    return {"enabled": rule.enabled and rule.available, "params": dict(rule.params),
            "channels": {c: c in rule.channels for c in CHANNELS}, "sound": DEFAULT_SOUNDS.get(rule.id, "generic")}


# Parameters that are a choice among a few values, or a short free text
PARAM_CHOICES = {"place": ("home", "office", "other")}
PARAM_TEXTS = {"place_name": 40}
PLACES = {
    "fr": {"home": "à la maison", "office": "au bureau", "other": "à {name}"},
    "en": {"home": "home", "office": "at the office", "other": "at {name}"},
}


def place_words(params: dict, language: str) -> str:
    """'à la maison', 'au bureau' or 'à <the name typed>' (the place of a Presence App)."""
    words = PLACES.get(language, PLACES["en"])
    place = params.get("place", "home")
    name = str(params.get("place_name") or "").strip()
    if place == "other" and not name:
        place = "home"
    return words.get(place, words["home"]).format(name=name)


def _clean_params(rule: Rule, params: dict) -> dict:
    clean = dict(rule.params)
    for key, default in rule.params.items():
        if key not in params:
            continue
        value = params[key]
        if key in PARAM_CHOICES:
            if value not in PARAM_CHOICES[key]:
                raise ValueError(f"invalid value for {key}")
            clean[key] = value
        elif key in PARAM_TEXTS:
            clean[key] = " ".join(str(value or "").split())[:PARAM_TEXTS[key]]
        elif isinstance(default, bool):
            clean[key] = bool(value)
        elif isinstance(default, (int, float)):
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"invalid value for {key}") from None
            if not 0 <= number <= 100000:
                raise ValueError(f"invalid value for {key}")
            clean[key] = int(number) if isinstance(default, int) and number == int(number) else number
        elif isinstance(default, str):
            if not TIME_RE.match(str(value)):
                raise ValueError(f"invalid time for {key}")
            clean[key] = str(value)
    return clean


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _in_window(now: dt.datetime, start: str, end: str) -> bool:
    minute = now.hour * 60 + now.minute
    a, b = _minutes(start), _minutes(end)
    return a <= minute < b if a <= b else minute >= a or minute < b


class Alerts:
    def __init__(self, store: Store, hub, language: str = "fr"):
        self.store = store
        self.hub = hub
        self.language = language if language in TEXTS else "en"
        self._coffee_seen: dict[str, float] = {}   # node -> start of the last coffee announced
        store.db.executescript(SCHEMA)

    # --- settings --------------------------------------------------------------------------------

    def _known_sounds(self) -> tuple[str, ...]:
        sounds = self.hub.all_sounds() if hasattr(self.hub, "all_sounds") else p.SOUNDS
        return ("", *sounds)

    def _merge(self, rule: Rule, s: dict, mine: dict) -> dict:
        s["enabled"] = bool(mine.get("enabled", s["enabled"])) and rule.available
        s["params"].update({k: v for k, v in (mine.get("params") or {}).items() if k in rule.params})
        s["channels"].update({k: bool(v) for k, v in (mine.get("channels") or {}).items() if k in CHANNELS})
        if mine.get("sound") in self._known_sounds():
            s["sound"] = mine["sound"]
        if not rule.mother_channel:
            s["channels"]["mother"] = False
        return s

    def settings(self) -> dict:
        """Station-wide settings of every rule. For the rules of an application they are the values
        each installation starts from; an installation can then change its own (see effective)."""
        saved = self.store.get("alert_rules") or {}
        return {rule.id: self._merge(rule, default_settings(rule), saved.get(rule.id) or {}) for rule in RULES}

    def effective(self, rule_id: str, node: str, base: dict | None = None) -> dict:
        """Settings of a rule for one Cookie: those of its installation when the rule belongs to an application."""
        rule = RULES_BY_ID[rule_id]
        s = json.loads(json.dumps((base or self.settings())[rule_id]))
        if rule.app and node:
            inst = self.store.find_installation(rule.app, node)
            if inst:
                self._merge(rule, s, (inst["settings"].get("alerts") or {}).get(rule_id) or {})
        return s

    def _change(self, rule: Rule, mine: dict, enabled, params, channels, sound=None) -> dict:
        if sound is not None:
            if sound not in self._known_sounds():
                raise ValueError("unknown sound")
            mine["sound"] = sound
        if enabled is not None:
            mine["enabled"] = bool(enabled) and rule.available
        if params is not None:
            if not isinstance(params, dict):
                raise ValueError("invalid params")
            mine["params"] = _clean_params(rule, {**(mine.get("params") or {}), **params})
        if channels is not None:
            if not isinstance(channels, dict):
                raise ValueError("invalid channels")
            mine["channels"] = {**(mine.get("channels") or {}),
                                **{k: bool(v) for k, v in channels.items() if k in CHANNELS}}
        return mine

    def set_rule(self, rule_id: str, enabled=None, params=None, channels=None, sound=None) -> dict:
        """Station-wide settings (general rules; starting values for the rules of applications)."""
        rule = RULES_BY_ID.get(rule_id)
        if rule is None:
            raise ValueError("unknown rule")
        saved = self.store.get("alert_rules") or {}
        saved[rule_id] = self._change(rule, saved.get(rule_id) or {}, enabled, params, channels, sound)
        self.store.put("alert_rules", saved)
        return self.settings()[rule_id]

    def set_installation_rule(self, inst_id: int, rule_id: str, enabled=None, params=None, channels=None,
                              sound=None) -> dict:
        inst = self.store.installation(inst_id)
        rule = RULES_BY_ID.get(rule_id)
        if inst is None:
            raise ValueError("unknown installation")
        if rule is None or rule.app != inst["app"]:
            raise ValueError("unknown rule for this application")
        settings = inst["settings"]
        alerts = settings.setdefault("alerts", {})
        alerts[rule_id] = self._change(rule, alerts.get(rule_id) or {}, enabled, params, channels, sound)
        self.store.update_installation(inst["id"], settings=settings)
        return self.effective(rule_id, inst["node"])

    def public_rule(self, rule: Rule, s: dict) -> dict:
        return {"id": rule.id, "kind": rule.kind, "severity": rule.severity, "app": rule.app,
                "available": rule.available, "mother": rule.mother_channel and rule.id in ANIMATIONS, **s}

    def installation_rules(self, inst: dict) -> list:
        """The alerts of one installation, with its own settings."""
        base = self.settings()
        return [self.public_rule(r, self.effective(r.id, inst["node"], base)) for r in RULES if r.app == inst["app"]]

    @property
    def phone(self) -> dict:
        return {"server": "https://ntfy.sh", "topic": "", **(self.store.get("phone_notify") or {})}

    def set_phone(self, server: str, topic: str) -> dict:
        server = str(server or "").strip().rstrip("/")
        topic = str(topic or "").strip()
        if server and not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d+)?(/[A-Za-z0-9._\-/]*)?", server):
            raise ValueError("invalid server address")
        if topic and not re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", topic):
            raise ValueError("invalid topic: letters, digits, - and _ only")
        self.store.put("phone_notify", {"server": server or "https://ntfy.sh", "topic": topic})
        return self.phone

    # --- alert records ---------------------------------------------------------------------------

    def _open(self, rule_id: str, node: str):
        row = self.store.db.execute("select * from alerts where rule=? and node=? and ended is null", (rule_id, node)).fetchone()
        return dict(row) if row else None

    def _recently_ended(self, rule_id: str, node: str, seconds: float, now: float) -> bool:
        row = self.store.db.execute("select max(ended) from alerts where rule=? and node=? and ended is not null",
                                    (rule_id, node)).fetchone()
        return bool(row and row[0] and now - row[0] < seconds)

    def _record(self, rule: Rule, node: str, params: dict, now: float, ended: bool) -> int:
        cur = self.store.db.execute(
            "insert into alerts (rule, node, severity, started, ended, params) values (?,?,?,?,?,?)",
            (rule.id, node, rule.severity, now, now if ended else None, json.dumps(params)))
        return cur.lastrowid

    def _end(self, alert_id: int, now: float) -> None:
        self.store.db.execute("update alerts set ended=? where id=?", (now, alert_id))

    def ack(self, alert_id: int) -> None:
        self.store.db.execute("update alerts set acked=? where id=? and acked is null", (time.time(), int(alert_id)))

    def ack_all(self) -> None:
        self.store.db.execute("update alerts set acked=? where acked is null", (time.time(),))

    def listing(self, now: float | None = None, history: int = 100) -> dict:
        now = time.time() if now is None else now
        rows = [self._public(dict(r)) for r in self.store.db.execute(
            "select * from alerts order by started desc limit ?", (history,))]
        base = self.settings()
        def on_banner(a):
            # active conditions, and important events of the last 24 h, until acknowledged
            if a["acked"] is not None or not self.effective(a["rule"], a["node"], base)["channels"]["dashboard"]:
                return False
            if RULES_BY_ID[a["rule"]].kind == "condition":
                return a["ended"] is None
            return a["severity"] != "info" and now - a["started"] < 86400
        banner = [a for a in rows if a["rule"] in RULES_BY_ID and on_banner(a)]
        return {"banner": banner, "history": rows}

    def feed(self, after: float) -> list:
        """New alerts for the browser channel, started after `after`."""
        base = self.settings()
        rows = self.store.db.execute("select * from alerts where started>? order by started", (after,))
        return [self._public(dict(r)) for r in rows
                if r["rule"] in RULES_BY_ID and self.effective(r["rule"], r["node"], base)["channels"]["browser"]]

    def _public(self, a: dict) -> dict:
        a["params"] = json.loads(a.get("params") or "{}")
        rule = RULES_BY_ID.get(a["rule"])
        inst = self.store.find_installation(rule.app, a["node"]) if rule and rule.app and a["node"] else None
        a["installation"] = inst["id"] if inst else None
        a["name"] = self.store.use_name(rule.app if rule else None, a["node"]) if a["node"] else ""
        a["text"] = self.text(a["rule"], a["name"], a["params"])
        a["sound"] = self.effective(a["rule"], a["node"])["sound"] if rule else ""
        return a

    def text(self, rule_id: str, name: str, params: dict) -> str:
        template = TEXTS[self.language].get(rule_id, rule_id)
        value = params.get("value", "")
        if self.language == "fr" and isinstance(value, float):
            value = str(value).replace(".", ",")
        return template.format(name=name or "Mother", value=value, place=place_words(params, self.language))

    # --- detection -------------------------------------------------------------------------------

    def _cookies(self) -> list:
        """Cookies that are not paused."""
        return [c for c in self.store.cookies() if not c["paused"]]

    def _installed(self, app: str) -> list:
        """Cookies on which an application runs (neither the Cookie nor the installation paused)."""
        active = {c["node"]: c for c in self._cookies()}
        return [active[i["node"]] for i in self.store.installations(app=app) if not i["paused"] and i["node"] in active]

    async def on_event(self, event: p.Event, now: float | None = None) -> None:
        """Called by the hub after each event is stored; `now` is the event's reception time."""
        now = time.time() if now is None else now
        if not event.node:
            return
        cookie = self.store.cookie(event.node)
        if cookie is None or cookie["paused"]:
            return
        base = self.settings()
        apps = {i["app"] for i in self.store.installations(node=event.node) if not i["paused"]}
        moved = event.feed_type in (p.Event.MOVE, p.Event.SHOCK)
        # a new gesture: no other movement of this Cookie in the previous GESTURE_GAP seconds
        new_gesture = moved and not [ts for ts, *_ in self.store.events(event.node, (p.Event.MOVE, p.Event.SHOCK),
                                                                         since=now - GESTURE_GAP) if ts < now]
        local = dt.datetime.fromtimestamp(now)
        if "fridge" in apps and new_gesture:
            await self._fire("fridge_opened", event.node, {}, base, now)
            s = self.effective("night_snack", event.node, base)
            if s["enabled"] and _in_window(local, s["params"]["start"], s["params"]["end"]):
                await self._fire("night_snack", event.node, {}, base, now)
        if "intrusion" in apps and new_gesture:
            await self._fire("intrusion", event.node, {}, base, now)
        if "door" in apps and new_gesture and someone_home(self.store, now) is False:
            await self._fire("door_while_away", event.node, {}, base, now)
        if "coffee" in apps and event.feed_type == p.Event.MOVE:
            made = coffees(self.store, event.node, now - 600)
            if made and made[-1] != self._coffee_seen.get(event.node) and now - made[-1] < 180:
                self._coffee_seen[event.node] = made[-1]
                await self._fire("coffee_made", event.node, {}, base, now)
                await self.evaluate(now)      # water and beans
        if "walk" in apps and event.feed_type == p.Event.MOVE and walk_summary(event.value):
            inst = self.store.find_installation("walk", event.node)
            params = app_params(inst)
            midnight = local_midnight(now)
            today = walk_days(self.store, event.node, params, midnight, 1)[0]["steps"]
            before = today - round(walk_summary(event.value)[0] * params["factor"])
            if before < params["goal"] <= today:     # crossed with this summary: once a day
                await self._fire("walk_goal", event.node, {}, base, now)
        if "presence" in apps:
            away = self.effective("welcome_home", event.node, base)["params"]["away_minutes"] * 60
            before = self.store.db.execute("select max(ts) from events where node=? and ts<?",
                                           (event.node, now)).fetchone()[0]
            if before and now - before > away:
                s = self.effective("welcome_home", event.node, base)["params"]
                await self._fire("welcome_home", event.node, {"place": s["place"], "place_name": s["place_name"]}, base, now)

    async def _fire(self, rule_id: str, node: str, params: dict, base: dict, now: float) -> None:
        s = self.effective(rule_id, node, base)
        if not s["enabled"]:
            return
        rule = RULES_BY_ID[rule_id]
        alert_id = self._record(rule, node, params, now, ended=True)
        await self._notify(rule, node, params, s, alert_id)

    async def evaluate(self, now: float | None = None) -> None:
        """Check condition rules: open new alerts, end those whose condition is over. The rules of an
        application are checked on each of its installations, with that installation's settings."""
        now = time.time() if now is None else now
        base = self.settings()
        active = {}
        for rule in RULES:
            if rule.kind != "condition":
                continue
            if rule.app:
                targets = [(c, self.effective(rule.id, c["node"], base)) for c in self._installed(rule.app)]
            else:
                targets = [(None, base[rule.id])]
            for cookie, s in targets:
                if not s["enabled"]:
                    continue
                cookies = [cookie] if cookie else self._cookies()
                for node, params in self._check(rule, s["params"], now, cookies):
                    active[(rule.id, node)] = (params, s)
        for row in self.store.db.execute("select id, rule, node from alerts where ended is null").fetchall():
            if (row["rule"], row["node"]) not in active and RULES_BY_ID.get(row["rule"], None) is not None \
                    and RULES_BY_ID[row["rule"]].kind == "condition":
                self._end(row["id"], now)
        for (rule_id, node), (params, s) in active.items():
            if self._open(rule_id, node) or self._recently_ended(rule_id, node, 1800, now):
                continue
            rule = RULES_BY_ID[rule_id]
            alert_id = self._record(rule, node, params, now, ended=False)
            await self._notify(rule, node, params, s, alert_id)

    def _check(self, rule: Rule, params: dict, now: float, cookies: list):
        local = dt.datetime.fromtimestamp(now)
        midnight = local.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        if rule.id == "fridge_warm":
            for c in cookies:
                temps = [p.fahrenheit_hundredths_to_celsius(v) for _, _, v, _ in
                         self.store.events(c["node"], (p.Event.TEMPERATURE,), since=now - params["minutes"] * 60)]
                temps = [t for t in temps if t is not None]
                if len(temps) >= 2 and min(temps) > params["max_c"]:
                    yield c["node"], {"value": temps[-1]}
        elif rule.id == "battery_low":
            for c in cookies:
                last = self.store.last_event(c["node"], (p.Event.BATTERY,))
                try:
                    volts = round(float(last[2]) / 1000, 2) if last else None
                except ValueError:
                    volts = None
                if volts is not None and volts < params["volts"]:
                    yield c["node"], {"value": volts}
        elif rule.id == "cookie_silent":
            for c in cookies:
                last = self.store.last_event(c["node"])
                if last and now - last[0] > params["hours"] * 3600:
                    yield c["node"], {"value": int((now - last[0]) // 3600)}
        elif rule.id == "mother_offline":
            mothers = self.store.mothers()
            if mothers and not self.hub.connected:
                last_seen = max(m["last_seen"] for m in mothers)
                if now - last_seen > params["minutes"] * 60:
                    yield "", {}
        elif rule.id == "medication_missed":
            due = midnight + _minutes(params["time"]) * 60 + params["grace"] * 60
            if now >= due:
                for c in cookies:
                    if not self.store.events(c["node"], (p.Event.MOVE, p.Event.SHOCK), since=midnight, limit=1):
                        yield c["node"], {}
        elif rule.id == "plant_water":
            if now >= midnight + _minutes(params["time"]) * 60:
                for c in cookies:
                    last = self.store.last_event(c["node"], (p.Event.MOVE, p.Event.SHOCK))
                    if last is None or now - last[0] > params["days"] * 86400:
                        yield c["node"], {}
        elif rule.id in ("coffee_water", "coffee_beans"):
            what = "water" if rule.id == "coffee_water" else "beans"
            for c in cookies:
                inst = self.store.find_installation("coffee", c["node"])
                if inst:
                    stock = coffee_stock(self.store, inst, now)[what]
                    if stock["left"] == 0:
                        yield c["node"], {"value": stock["used"]}
        elif rule.id == "storm_likely":
            for c in cookies:
                inst = self.store.find_installation("barometer", c["node"])
                fc = barometer_forecast(self.store, c["node"], app_params(inst), now) if inst else None
                if fc and fc["storm"]:
                    yield c["node"], {"value": abs(fc["trend"])}
        # fridge_open_long: not available yet (the Cookie gives no reliable "door still open" signal)

    # --- delivery --------------------------------------------------------------------------------

    async def _notify(self, rule: Rule, node: str, params: dict, s: dict, alert_id: int) -> None:
        name = self.store.use_name(rule.app, node) if node else ""
        log.info("alert %s %s", rule.id, name or "")
        if s["channels"]["mother"] and rule.mother_channel:
            await self.animate(rule.id, with_sound=s["params"].get("sound", True), sound=s["sound"])
        if s["channels"]["phone"]:
            await self.send_phone(self.text(rule.id, name, params), rule.severity)

    async def animate(self, rule_id: str, with_sound: bool = True, sound: str | None = None) -> bool:
        spec = ANIMATIONS.get(rule_id)
        if spec is None or not self.hub.connected:
            return False
        color, blinks, on_ms, off_ms, sound_id, fade = spec
        if sound is not None:
            sound_id = sound
        look = self.hub.look
        if look["night"] and rule_id not in NIGHT_ALLOWED:
            return False
        normal = p.OFF if look["night"] else look["eyes"]
        smile = p.OFF if look["night"] else (look["mouth"] or p.ORIGINAL_SMILE)
        steps = []
        for _ in range(blinks):
            steps.append({"leftEye": color, "rightEye": color, "smile": smile, "transition": "fade" if fade else None,
                          "transitionDuration": on_ms // 2 if fade else None, "finalDuration": on_ms})
            steps.append({"leftEye": p.OFF, "rightEye": p.OFF, "smile": smile, "transition": "fade" if fade else None,
                          "transitionDuration": off_ms // 2 if fade else None, "finalDuration": off_ms})
        steps.append({"leftEye": normal, "rightEye": normal, "smile": smile, "transition": "fade",
                      "transitionDuration": 300, "finalDuration": 500})
        await self.hub.broadcast(lambda serial: p.gateway("animation", [
            {"type": "light", "repetition": 0, "probability": 100, "sequence": steps}], serial))
        duration = blinks * (on_ms + off_ms) / 1000 + 1
        if sound_id and with_sound and not look["night"] and look["volume"] > 0:
            await self.hub.broadcast(lambda serial: p.sound(serial, sound_id, level=look["volume"]))
            if hasattr(self.hub, "_sound_seconds"):
                duration = max(duration, self.hub._sound_seconds(sound_id) + 1)
        if hasattr(self.hub, "note_alert"):
            self.hub.note_alert(duration)
        asyncio.get_running_loop().call_later(duration, lambda: asyncio.ensure_future(self.hub.apply_light()))
        return True

    async def send_phone(self, text: str, severity: str = "info") -> bool:
        conf = self.phone
        if not conf["topic"]:
            return False
        url = f"{conf['server']}/{conf['topic']}"
        priority = {"info": "default", "warning": "high", "alert": "urgent"}.get(severity, "default")
        tags = {"info": "information_source", "warning": "warning", "alert": "rotating_light"}.get(severity, "bell")

        def post():
            req = urllib.request.Request(url, data=text.encode("utf-8"), method="POST",
                                         headers={"Title": "Mother station", "Priority": priority, "Tags": tags})
            with urllib.request.urlopen(req, timeout=10) as res:
                return 200 <= res.status < 300
        try:
            return await asyncio.get_running_loop().run_in_executor(None, post)
        except Exception as exc:   # network errors must never stop the station
            log.warning("phone notification failed: %s", exc)
            return False

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(30)
            try:
                await self.evaluate()
            except Exception:
                log.exception("alert evaluation failed")

