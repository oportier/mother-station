"""Cookie applications: turn raw events into a status card.

Texts are returned as translation keys with parameters ({"key": ..., "params": {...}}) so that the
web interface can show them in French or English. Times are Unix timestamps.
"""

from __future__ import annotations

import datetime as dt

from .protocol import Event, fahrenheit_hundredths_to_celsius
from .store import Store

APPS = ["none", "temperature", "fridge", "door", "medication", "plant", "coffee", "activity",
        "intrusion", "presence", "object", "walk", "humidity", "barometer", "electricity"]

# What a radio sensor (RFXCOM) can do: measures only, no movement. Apps of measures they do not send
# (a barometer on a thermometer) are allowed but say "no measure yet".
PROBE_APPS = {"temperature", "fridge", "humidity", "barometer", "electricity"}
PROBE_ONLY = {"humidity", "barometer", "electricity"}


def is_probe(node: str) -> bool:
    return node.startswith("RF")


# What a radio sensor measures, from its packet type (the 3rd and 4th characters of its name, "RF54…")
PROBE_MEASURES = {"50": {"temperature"}, "51": {"humidity"}, "52": {"temperature", "humidity"},
                  "54": {"temperature", "humidity", "pressure"}, "5A": {"power"}, "5B": {"power"}}
APP_NEEDS = {"temperature": "temperature", "fridge": "temperature", "humidity": "humidity",
             "barometer": "pressure", "electricity": "power"}


def app_fits(app: str, node: str) -> bool:
    """Whether an App can run on this object: movement Apps need a Cookie; on a radio sensor, only the Apps
    of the measures it sends (a barometer needs a sensor that sends the pressure)."""
    if not is_probe(node):
        return app not in PROBE_ONLY
    return app in PROBE_APPS and APP_NEEDS[app] in PROBE_MEASURES.get(node[2:4], set())

# Settings of an App, chosen when it is installed: name -> (default, minimum, maximum, type)
APP_PARAMS = {
    "coffee": {
        "water_cups": (10, 1, 100, int),        # coffees a full water tank makes
        "bean_cups": (15, 1, 300, int),         # coffees a full bean hopper makes
    },
    "barometer": {
        "altitude": (0, -100, 5000, int),        # metres, of the home (found from the town with Open-Meteo)
        "floor": (0, 0, 80, int),                # floor of the flat: about 3 m each
        "city": ("", None, None, str),           # town the altitude was taken from, shown in the settings
    },
    "walk": {
        "goal": (10000, 500, 100000, int),       # steps per day
        "factor": (0.5, 0.1, 2.0, float),        # steps per stride counted by the Cookie (calibration)
        "step_m": (0.73, 0.3, 1.3, float),       # length of a step, in metres
    },
}


def clean_params(app: str, given: dict | None) -> dict:
    """An App's settings, each within its range; missing or invalid ones take their default."""
    out = {}
    for name, (default, low, high, kind) in APP_PARAMS.get(app, {}).items():
        value = (given or {}).get(name, default)
        if kind is str:
            out[name] = " ".join(str(value).split())[:80]
            continue
        try:
            value = kind(value)
        except (TypeError, ValueError):
            value = default
        out[name] = min(high, max(low, value)) if value == value else default
    return out


def app_params(inst: dict) -> dict:
    return clean_params(inst["app"], (inst.get("settings") or {}).get("params"))
COLORS = {"green": "#2fa36b", "orange": "#e8772e", "blue": "#2f7fb0", "yellow": "#e9b52a",
          "red": "#d4483b", "purple": "#8559c9", "pink": "#d9629e", "grey": "#8f8a82"}

GESTURE_GAP = 40          # seconds: movements closer than this are one gesture
ONLINE_WINDOW = 300       # seconds without news before a cookie counts as out of range
FRIDGE_MAX_C = 8.0
HUMID_MIN, HUMID_MAX = 30, 70    # % : comfortable indoor air between the two

# --- barometer: forecast by the Zambretti method (Negretti & Zambra, 1915), as weather consoles do -------
# The pressure is brought to sea level (altitude of the home), its 3-hour trend says falling, steady or
# rising, and a formula of each gives a letter, from A (settled fine) to Z (stormy, much rain).
TREND_STEP = 1.6                 # hPa in 3 hours: beyond, the pressure is rising or falling
STORM_DROP = 6                   # hPa lost in 3 hours: storm likely, whatever the letter
ZAMBRETTI = {"falling": (127, 0.12, 1, "ABDHORUVX"), "steady": (144, 0.13, 10, "ABEKNPSWXZ"),
             "rising": (185, 0.16, 20, "ABCFGIJLMQTYZ")}
# letter -> pictogram, like the 4 of Oregon consoles plus a storm
WEATHER = {**dict.fromkeys("ABC", "sunny"), **dict.fromkeys("DEFGHIJK", "partly"),
           **dict.fromkeys("LMNOPQ", "cloudy"), **dict.fromkeys("RSTUVWX", "rain"), **dict.fromkeys("YZ", "storm")}
SENSOR_WEATHER = {1: "sunny", 2: "partly", 3: "cloudy", 4: "rain"}    # forecast byte of Oregon weather stations


def sea_level(hpa: float, altitude: float) -> float:
    """Pressure brought to sea level (standard atmosphere, 15 °C), as weather maps and consoles show it."""
    return hpa * (1 - 2.25577e-5 * altitude) ** -5.25588


def zambretti(sea_hpa: float, state: str) -> str:
    """The forecast letter for a sea-level pressure and its trend ("falling", "steady" or "rising")."""
    base, slope, first, letters = ZAMBRETTI[state]
    z = round(base - slope * sea_hpa)
    return letters[min(len(letters) - 1, max(0, z - first))]


def barometer_forecast(store: Store, node: str, params: dict, now: float) -> dict | None:
    """What the Barometer App shows; None without a recent pressure. While there are not yet 3 hours of
    measures, the trend is taken as steady ("learning")."""
    pressure = _last_number(store, node, Event.PRESSURE, now)
    if pressure is None:
        return None
    altitude = int(params.get("altitude", 0)) + 3 * int(params.get("floor", 0))
    sea = sea_level(pressure, altitude)
    trend = pressure_trend(store, node, now)
    state = "steady" if trend is None or abs(trend) < TREND_STEP else ("rising" if trend > 0 else "falling")
    letter = zambretti(sea, state)
    storm = trend is not None and trend <= -STORM_DROP
    sensor = _last_number(store, node, Event.FORECAST, now)
    return {"pressure": pressure, "sea_level": round(sea), "altitude": altitude, "trend": trend or 0, "state": state,
            "learning": trend is None, "letter": letter, "weather": "storm" if storm else WEATHER[letter], "storm": storm,
            "sensor": SENSOR_WEATHER.get(sensor)}


def t(key: str, **params) -> dict:
    return {"key": key, "params": params}


def gestures(timestamps: list[float], gap: float = GESTURE_GAP) -> list[float]:
    """Group close movement timestamps; return the start of each gesture."""
    starts: list[float] = []
    previous = None
    for ts in sorted(timestamps):
        if previous is None or ts - previous > gap:
            starts.append(ts)
        previous = ts
    return starts


def local_midnight(now: float) -> float:
    day = dt.datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0)
    return day.timestamp()


def day_of(ts: float) -> dt.date:
    return dt.datetime.fromtimestamp(ts).date()


def _use(app: str, c: dict) -> tuple[str, dict, list]:
    """Status of one application of a Cookie: (status, title, details)."""
    now, today, starts, celsius, current = c["now"], c["today"], c["starts"], c["celsius"], c["current"]
    midnight, last_ts, display_name = c["midnight"], c["last_ts"], c["display_name"]
    status, title, details = "waiting", t("card.waiting"), [t("card.waiting_detail")]

    if app in ("temperature", "fridge"):
        if current is None:
            title, details = t("card.no_temperature"), [t("card.no_temperature_detail")]
        else:
            status, title = "ok", t("card.temperature", value=current)
            details = [t("card.temperature_range", min=min(celsius), max=max(celsius))]
            if app == "fridge":
                if current > FRIDGE_MAX_C:
                    status, title = "alert", t("fridge.too_warm", value=current)
                details.append(t("fridge.openings", count=len(today)))
                if starts and now - starts[-1] < 120:
                    status, title = "warning", t("fridge.just_opened")
    elif app == "door":
        if not today:
            status, title, details = "ok", t("door.quiet"), [t("door.none_today")]
        else:
            status, title, details = "info", t("door.passages", count=len(today)), [t("door.last", at=today[-1])]
        if c["away_today"]:
            status, title = "alert", t("door.away", at=c["away_today"][-1])
            details = [t("door.away_count", count=len(c["away_today"])), t("door.passages", count=len(today))]
    elif app == "medication":
        days = {day_of(g) for g in starts}
        streak = sum(1 for i in range(7) if day_of(midnight - i * 86400 + 3600) in days)
        if today:
            status, title = "ok", t("medication.taken", at=today[0])
        else:
            status, title = "warning", t("medication.not_yet")
        details = [t("medication.regularity", count=streak)]
    elif app == "plant":
        if starts:
            days = (day_of(midnight + 3600) - day_of(starts[-1])).days
            status, title = ("warning", t("plant.water")) if days >= 3 else ("ok", t("plant.watered"))
            details = [t("plant.last", at=starts[-1])]
        else:
            status, title, details = "warning", t("plant.none"), [t("plant.none_detail")]
    elif app == "coffee":
        week = coffees(c["store"], c["node"], midnight - 6 * 86400)
        made_today = [g for g in week if g >= midnight]
        status, title = "info", t("coffee.today", count=len(made_today))
        details = [t("coffee.average", value=round(len(week) / 7, 1))]
        stock = coffee_stock(c["store"], c["inst"], now)
        for what in ("water", "beans"):
            left = stock[what]["left"]
            details.append(t(f"coffee.{what}_left", count=left) if left else t(f"coffee.{what}_empty"))
            if left == 0:
                status, title = "warning", t(f"coffee.{what}_empty")
            elif left <= 2 and status == "info":
                status = "warning"
    elif app == "activity":
        before = [g for g in starts if g < midnight]
        if not before:
            status, title, details = "info", t("activity.today", count=len(today)), [t("activity.learning")]
        else:
            average = len(before) / max(1, len({day_of(g) for g in before}))
            if len(today) > average * 1.3:
                status, title = "ok", t("activity.busier")
            elif len(today) < average * 0.7:
                status, title = "warning", t("activity.calmer")
            else:
                status, title = "ok", t("activity.usual")
            details = [t("activity.compare", count=len(today), average=round(average))]
    elif app == "intrusion":
        recent = [g for g in starts if now - g < 3600]
        if recent:
            status, title, details = "alert", t("intrusion.detected", at=recent[-1]), [t("intrusion.count", count=len(recent))]
        else:
            status, title = "ok", t("intrusion.calm")
            details = [t("intrusion.last", at=starts[-1]) if starts else t("intrusion.none")]
    elif app == "presence":
        place, place_name = presence_place(c["store"], c.get("inst"))
        here, away = {"home": ("presence.home", "presence.away"), "office": ("presence.at_office", "presence.not_office"),
                      "other": ("presence.at_other", "presence.not_other")}[place]
        if last_ts and now - last_ts < ONLINE_WINDOW:
            status, title, details = "ok", t(here, name=display_name, place=place_name), [t("presence.last", at=last_ts)]
        else:
            status, title = "info", t(away, name=display_name, place=place_name)
            details = [t("presence.since", at=last_ts) if last_ts else t("presence.never")]
    elif app == "walk":
        today = walk_days(c["store"], c["node"], c["params"], midnight, 1)[0]
        goal = c["params"]["goal"]
        status = "ok" if today["steps"] >= goal else "info"
        title = t("walk.reached", steps=today["steps"]) if today["steps"] >= goal else t("walk.today", steps=today["steps"])
        details = [t("walk.goal", percent=min(999, round(100 * today["steps"] / goal)), goal=goal),
                   t("walk.distance", km=today["km"], minutes=today["minutes"])]
    elif app == "humidity":
        hum = c["humidity"]
        if hum is None:
            title, details = t("card.no_measure"), [t("card.no_measure_detail")]
        else:
            status, title = "ok", t("humidity.now", value=hum)
            if hum >= HUMID_MAX:
                status, title = "warning", t("humidity.humid", value=hum)
            elif hum <= HUMID_MIN:
                status, title = "warning", t("humidity.dry", value=hum)
            details = [t("humidity.range", min=min(c["humidities"]), max=max(c["humidities"]))]
    elif app == "barometer":
        fc = barometer_forecast(c["store"], c["node"], c["params"], now)
        if fc is None:
            title, details = t("card.no_measure"), [t("card.no_measure_detail")]
        else:
            status = {"storm": "warning", "rain": "info"}.get(fc["weather"], "ok")
            title = t("zambretti." + fc["letter"]) if not fc["storm"] else t("barometer.storm")
            delta = abs(fc["trend"]) if fc["state"] != "steady" else f"{fc['trend']:+d}" if fc["trend"] else "0"
            details = [t("barometer.trend_" + fc["state"], delta=delta) if not fc["learning"] else t("barometer.learning")]
            details.append(t("barometer.altitude", local=fc["pressure"], altitude=fc["altitude"]) if fc["altitude"]
                           else t("barometer.no_altitude"))
    elif app == "electricity":
        power = c["power"]
        if power is None:
            title, details = t("card.no_measure"), [t("card.no_measure_detail")]
        else:
            status, title = "info", t("electricity.now", value=power)
            used = energy_since(c["store"], c["node"], midnight)
            details = [t("electricity.today", kwh=round(used / 1000, 1)) if used is not None else t("electricity.learning")]
    elif app == "object":
        if starts and now - starts[-1] < 86400:
            status, title, details = "warning", t("object.moved"), [t("object.last", at=starts[-1])]
        else:
            status, title = "ok", t("object.still")
            details = [t("object.last", at=starts[-1]) if starts else t("object.none")]

    return status, title, details


def _number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def chart_points(rows: list, now: float, buckets: int = 144, convert=fahrenheit_hundredths_to_celsius) -> list:
    """The last 24 hours of a measure for a tile (temperatures by default): one averaged point per 10 minutes,
    at its real time (missing periods stay missing: the drawing leaves a gap there)."""
    width = 86400 / buckets
    sums: dict[int, list[float]] = {}
    for ts, value in ((r[0], r[2]) for r in rows):
        number = convert(value)
        if number is None or ts < now - 86400:
            continue
        sums.setdefault(int((ts - (now - 86400)) // width), []).append(number)
    return [[round(now - 86400 + (i + .5) * width), round(sum(v) / len(v), 1)] for i, v in sorted(sums.items())]


# --- coffee (Cookie in object mode on the machine) ---------------------------------------------------
# A coffee = the machine vibrating for a while: at least COFFEE_MOVES movements lasting COFFEE_DURATION
# or more (2nd number of the summary) within COFFEE_WINDOW seconds. Measured on 18/12 on a bean machine:
# a coffee gives 5 to 6 of them in about a minute; switching it on, its rinse or a door gives 0 to 2.
COFFEE_MOVES, COFFEE_DURATION, COFFEE_WINDOW, COFFEE_GAP = 4, 15, 60, 90


def _long_move(value: str) -> bool:
    parts = value.split(",")
    return len(parts) == 3 and parts[1].strip().isdigit() and int(parts[1]) >= COFFEE_DURATION and int(parts[1]) < 60 * 5


def coffees(store: Store, node: str, since: float) -> list[float]:
    """Start time of each coffee detected since `since`."""
    moves = [ts for ts, _f, value, _s in store.events(node, (Event.MOVE,), since=since - COFFEE_WINDOW) if _long_move(value)]
    found: list[float] = []
    last_counted = None
    for i, ts in enumerate(moves):
        if last_counted is not None and ts - last_counted < COFFEE_GAP:
            last_counted = ts   # still the same coffee
            continue
        window = [t for t in moves[i:] if t - ts <= COFFEE_WINDOW]
        if len(window) >= COFFEE_MOVES:
            if ts >= since:
                found.append(ts)
            last_counted = window[-1]
    return found


def coffee_stock(store: Store, inst: dict, now: float) -> dict:
    """Coffees made since the water tank and the bean hopper were last filled, against their capacity."""
    params = app_params(inst)
    refill = (inst.get("settings") or {}).get("refill") or {}
    out = {}
    for what, capacity in (("water", params["water_cups"]), ("beans", params["bean_cups"])):
        since = float(refill.get(what) or inst.get("created") or 0)
        used = len(coffees(store, inst["node"], since))
        out[what] = {"used": used, "capacity": capacity, "left": max(0, capacity - used), "since": round(since)}
    return out


# --- presence at home (Presence Apps) and the door -------------------------------------------------

def presence_nodes(store: Store) -> list[str]:
    """Cookies carried by the household: those with an active Presence App."""
    active = {c["node"] for c in store.cookies() if not c["paused"]}
    return sorted({i["node"] for i in store.installations(app="presence") if not i["paused"] and i["node"] in active})


def presence_place(store: Store, inst: dict | None) -> tuple[str, str]:
    """Where a Presence App is ('home', 'office' or 'other') and the name typed for 'other', as chosen in its
    "Coming back" alert (or station-wide, for an App that kept the station's settings)."""
    station = ((store.get("alert_rules") or {}).get("welcome_home") or {}).get("params") or {}
    mine = ((((inst or {}).get("settings") or {}).get("alerts") or {}).get("welcome_home") or {}).get("params") or {}
    params = {**station, **mine}
    place, name = params.get("place", "home"), str(params.get("place_name") or "").strip()
    if place not in ("home", "office", "other") or (place == "other" and not name):
        return "home", ""
    return place, name if place == "other" else ""


def home_intervals(store: Store, since: float, until: float) -> list[list[float]]:
    """Periods when at least one Presence Cookie was within reach of the Mother. A Cookie in reach sends
    something at least every minute; a silence longer than ONLINE_WINDOW means it left."""
    spans = []
    for node in presence_nodes(store):
        rows = store.db.execute("select ts from events where node=? and ts>=? and ts<=? order by ts",
                                (node, since - ONLINE_WINDOW, until)).fetchall()
        start = previous = None
        for (ts,) in rows:
            if start is None:
                start = ts
            elif ts - previous > ONLINE_WINDOW:
                spans.append([start, previous])
                start = ts
            previous = ts
        if start is not None:
            spans.append([start, previous if until - previous > ONLINE_WINDOW else until])
    merged: list[list[float]] = []
    for a, b in sorted(spans):
        a, b = max(a, since), min(b, until)
        if b < a:
            continue
        if merged and a <= merged[-1][1] + 60:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def someone_home(store: Store, ts: float) -> bool | None:
    """True or False at a moment; None when no Presence App is installed (unknown)."""
    nodes = presence_nodes(store)
    if not nodes:
        return None
    marks = ",".join("?" * len(nodes))
    return store.db.execute(f"select 1 from events where node in ({marks}) and ts>? and ts<=? limit 1",
                            (*nodes, ts - ONLINE_WINDOW, ts)).fetchone() is not None


def door_week(store: Store, node: str, now: float) -> dict:
    """The last 7 days of a door: openings (gestures), each marked when nobody was home, and the
    periods when someone was home. Days start at local midnight; the newest comes first."""
    midnight = local_midnight(now)
    start = midnight - 6 * 86400
    moves = [row[0] for row in store.events(node, (Event.MOVE, Event.SHOCK), since=start)]
    presence = bool(presence_nodes(store))
    return {
        "node": node,
        "days": [round(midnight - i * 86400) for i in range(7)],
        "now": round(now),
        "presence": presence,
        "home": [[round(a), round(b)] for a, b in home_intervals(store, start, now)] if presence else [],
        "openings": [{"at": round(g), "away": someone_home(store, g) is False} for g in gestures(moves)],
    }


# --- walk (Cookie in activity mode: a summary every 5 minutes, "strides,300,active seconds") -------

def walk_summary(value: str) -> tuple[int, int] | None:
    """(strides, active seconds) of an activity summary, or None for a movement of an object Cookie."""
    parts = value.split(",")
    if len(parts) != 3 or not all(x.strip().isdigit() for x in parts) or int(parts[1]) < 60:
        return None
    return int(parts[0]), int(parts[2])


def pressure_trend(store: Store, node: str, now: float) -> int | None:
    """Change of the pressure over the last 3 hours, in hPa; None while there are not 3 hours of measures."""
    rows = store.events(node, (Event.PRESSURE,), since=now - 3.5 * 3600)
    old = [int(v) for ts, _f, v, _s in rows if ts <= now - 2.75 * 3600 and v.isdigit()]
    if not old or not rows[-1][2].isdigit():
        return None
    return int(rows[-1][2]) - old[0]


def energy_since(store: Store, node: str, since: float) -> float | None:
    """Wh used since `since`, from the total counted by an energy sensor (None without two measures)."""
    rows = [float(v) for _ts, _f, v, _s in store.events(node, (Event.ENERGY,), since=since)]
    if len(rows) < 2:
        return None
    used = 0.0
    for before, after in zip(rows, rows[1:]):
        if after >= before:          # the counter restarts at 0 when the sensor's batteries are changed
            used += after - before
    return used


def _last_number(store: Store, node: str, feed: int, now: float, window: float = 1800):
    row = store.last_event(node, (feed,))
    if not row or now - row[0] > window:
        return None
    try:
        return int(float(row[2]))
    except ValueError:
        return None


def cookie_mode(store: Store, node: str, now: float) -> str:
    """How the Cookie was set up by Sen.se, read from its latest movement (30 days): "activity" (one summary
    `strides,300,seconds` per 5 minutes), "object" (each gesture live, `intensity,duration,force`) or "unknown".
    A radio sensor (RFXCOM) is a "probe"."""
    if is_probe(node):
        return "probe"
    moves = store.events(node, (Event.MOVE,), since=now - 30 * 86400)
    for _ts, _feed, value, _signal in reversed(moves):
        parts = value.split(",")
        if len(parts) != 3 or not all(x.strip().isdigit() for x in parts):
            continue
        return "activity" if walk_summary(value) else "object"
    return "unknown"


def walk_days(store: Store, node: str, params: dict, start: float, days: int) -> list[dict]:
    """Steps, distance and active minutes per local day, from the day of `start`."""
    first = day_of(start)
    dates = [first + dt.timedelta(days=i) for i in range(days)]
    out = [{"day": round(dt.datetime.combine(d, dt.time()).timestamp()), "steps": 0, "km": 0.0, "minutes": 0} for d in dates]
    seconds = [0] * days
    for ts, _feed, value, _signal in store.events(node, (Event.MOVE,), since=out[0]["day"]):
        summary = walk_summary(value)
        index = (day_of(ts) - first).days
        if summary is not None and 0 <= index < days:
            out[index]["steps"] += summary[0]
            seconds[index] += summary[1]
    for d, s in zip(out, seconds):
        d["steps"] = round(d["steps"] * params["factor"])
        d["km"] = round(d["steps"] * params["step_m"] / 1000, 2)
        d["minutes"] = round(s / 60)
    return out


def walk_week(store: Store, inst: dict, now: float, offset: int = 0) -> dict:
    """A week of walking, Monday to Sunday; offset 1 = the week before. Days to come are left out."""
    params = app_params(inst)
    today = day_of(now)
    monday = today - dt.timedelta(days=today.weekday() + 7 * offset)
    days = [d for d in walk_days(store, inst["node"], params, dt.datetime.combine(monday, dt.time()).timestamp(), 7)
            if d["day"] <= now]
    return {"installation": inst["id"], "offset": offset, "from": round(dt.datetime.combine(monday, dt.time()).timestamp()),
            "goal": params["goal"], "params": params, "days": days,
            "total": {"steps": sum(d["steps"] for d in days), "km": round(sum(d["km"] for d in days), 2),
                      "minutes": sum(d["minutes"] for d in days),
                      "reached": sum(1 for d in days if d["steps"] >= params["goal"])}}


def card(store: Store, cookie: dict, now: float) -> dict:
    node = cookie["node"]
    installs = [i for i in store.installations(node=node) if i["app"] in APPS and i["app"] != "none"]
    apps = [i["app"] for i in installs]
    midnight = local_midnight(now)
    week_start = midnight - 6 * 86400
    last = store.last_event(node)
    last_ts = last[0] if last else None
    battery = store.last_event(node, (Event.BATTERY,))
    temps = store.events(node, (Event.TEMPERATURE,), since=now - 86400)
    moves = [row[0] for row in store.events(node, (Event.MOVE, Event.SHOCK), since=week_start)]
    starts = gestures(moves)
    today = [g for g in starts if g >= midnight]
    celsius = [c for c in (fahrenheit_hundredths_to_celsius(row[2]) for row in temps) if c is not None]
    current = celsius[-1] if celsius else None
    display_name = cookie["nickname"] or cookie["printed_name"] or f"Cookie {node}"
    humidities = [int(r[2]) for r in store.events(node, (Event.HUMIDITY,), since=now - 86400) if r[2].isdigit()]
    probe = is_probe(node)
    level = _last_number(store, node, Event.BATTERY_LEVEL, now, 86400) if probe else None

    away_today = [g for g in today if someone_home(store, g) is False] if "door" in apps else []
    ctx = {"now": now, "today": today, "starts": starts, "celsius": celsius, "current": current,
           "midnight": midnight, "last_ts": last_ts, "display_name": display_name, "away_today": away_today,
           "humidities": humidities, "humidity": humidities[-1] if humidities else None,
           "pressure": _last_number(store, node, Event.PRESSURE, now) if probe else None,
           "power": _last_number(store, node, Event.POWER, now, 600) if probe else None}
    uses = []
    for inst in installs:
        status, title, details = _use(inst["app"], {**ctx, "store": store, "node": node, "params": app_params(inst), "inst": inst})
        if cookie["paused"] or inst["paused"]:
            status, title, details = "paused", t("card.paused"), [t("card.paused_detail")]
        uses.append({"app": inst["app"], "installation": inst["id"], "label": inst["title"], "paused": inst["paused"],
                     "status": status, "title": title, "details": details,
                     "forecast": barometer_forecast(store, node, app_params(inst), now) if inst["app"] == "barometer" else None})
    if not uses:
        uses = [{"app": "none", "status": "neutral", "title": t("card.free"), "details": [t("card.free_detail")]}]
    severity = ["alert", "warning", "info", "ok", "waiting", "neutral", "paused"]
    main = min(uses, key=lambda u: severity.index(u["status"]) if u["status"] in severity else 9)
    status, title, details = main["status"], main["title"], main["details"]

    signal = store.last_signal(node)
    return {
        "node": node,
        "name": display_name,
        "printed_name": cookie["printed_name"],
        "nickname": cookie["nickname"],
        "color": cookie["color"] if cookie["color"] in COLORS else "grey",
        "app": apps[0] if apps else "none",
        "apps": apps,
        "uses": uses,
        "paused": bool(cookie["paused"]),
        "mode": cookie_mode(store, node, now),
        "status": status,
        "title": title,
        "details": details,
        "battery_v": round(float(battery[2]) / 1000, 2) if battery and battery[2].replace(".", "", 1).isdigit() else None,
        "battery_low": bool(level is not None and level <= 1),
        "probe": probe,
        "humidity": ctx["humidity"],
        "pressure": ctx["pressure"],
        "power": ctx["power"],
        "signal": int(signal) if signal and signal.lstrip("-").isdigit() else None,
        "last_seen": last_ts,
        "online": bool(last_ts and now - last_ts < ONLINE_WINDOW),
        "just_moved": bool(store.events(node, (Event.MOVE, Event.SHOCK, Event.SYSTEM), since=now - 90, limit=1)),
        "temperature": current,
        "chart": chart_points(temps, now) if {"temperature", "fridge"} & set(apps) else [],
        "chart_humidity": chart_points(store.events(node, (Event.HUMIDITY,), since=now - 86400), now, convert=_number)
        if "humidity" in apps else [],
        "chart_pressure": chart_points(store.events(node, (Event.PRESSURE,), since=now - 86400), now, convert=_number)
        if "barometer" in apps else [],
        "chart_from": round(now - 86400),
        "chart_to": round(now),
    }
