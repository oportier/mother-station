"""The Mother protocol: JSON messages exchanged over the WebSocket. Pure functions, no I/O.

See docs/protocol.md for the full description. Every server message that targets a specific
Mother carries her serial number in the "auth" field.
"""

from __future__ import annotations

import datetime as dt
import re
import time
from dataclasses import dataclass, field

# Login challenge token: the value observed to work with firmware 414 (an interoperability constant).
# The Mother answers with an "encToken" that the station currently does not check.
# Whether any 32-character token works is still to be tested (see docs/protocol.md).
LOGIN_TOKEN = "hn3mnbvzkdd1pqlbzp70la81okvzlpbn"
REGISTRATION_TEXT = "Asking for registration state"
PRESENCE_ACK = "\n"

# Library versions announced to Mothers that already hold their sounds and animations.
SOUND_LIBRARY_VERSION = 102
ANIMATION_LIBRARY_VERSION = 103

# Sound identifiers known to the Mother firmware.
SOUNDS = ["wakeup", "start", "asleep", "generic", "duck", "hawaii", "piano", "saxo", "xylo", "metalo",
          "ah", "hum", "mmm", "medication", "teeth", "sleep", "presencein", "presenceout", "door", "down",
          "up", "water", "coffee", "temperature", "fridge", "check", "plant", "walk", "registration"]
# The Mother knows three sounds by a shorter name than their file in the original Sen.se library
# (checked on a real Mother: "ah" plays, "ahh" does not).
SOUND_FILES = {"ah": "ahh", "hum": "um", "mmm": "mm"}
# Animation identifiers a factory-reset Mother asks for.
ANIMATIONS = ["idle", "newstate", "nonetwork", "noplateform", "noregistration", "registration",
              "start", "upgrading", "demo", "wakeup", "sleep"]

# Duration of a long light animation, in ms. Re-sent before it ends to keep a custom mouth colour.
LONG_LIGHT_MS = 900_000
ORIGINAL_SMILE = "255,0,0"
OFF = "0,0,0"

COLOR_RE = re.compile(r"^(\d{1,3}),(\d{1,3}),(\d{1,3})$")


def is_color(value) -> bool:
    match = COLOR_RE.match(str(value))
    return bool(match) and all(0 <= int(x) <= 255 for x in match.groups())


def gateway(resource: str, body, serial: str) -> dict:
    return {"body": body, "type": "gateway", "resource": resource, "method": "post", "auth": serial}


def login_challenge() -> dict:
    return {"body": {"token": LOGIN_TOKEN}, "resource": "login", "method": "get"}


def login_accepted() -> dict:
    return {"body": {"status": 200}, "resource": "login", "method": "post"}


def registration(serial: str) -> dict:
    return gateway("registration", 1, serial)


def time_reply(now: float | None = None) -> dict:
    return {"body": int(now if now is not None else time.time()), "resource": "time", "method": "post"}


def state(serial: str, *, eyes: str, volume: int, server_url: str, server_port: int,
          frequency: int = 180) -> dict:
    body = {"stateFrequency": frequency, "smileLed": ORIGINAL_SMILE, "rightLed": eyes, "leftLed": eyes,
            "rfPower": 100, "maxConn": 24, "soundLevel": volume}
    if server_url:
        body.update(serverUrl=server_url, serverPort=server_port)
    return gateway("state", body, serial)


def partial_state(serial: str, **values) -> dict:
    return gateway("state", values, serial)


def library(kind: str, serial: str, collection: list | None = None, version: int | None = None) -> dict:
    if version is None:
        version = SOUND_LIBRARY_VERSION if kind == "sound" else ANIMATION_LIBRARY_VERSION
    return gateway(f"library/{kind}", {"version": version, "collection": collection or []}, serial)


def light(serial: str, *, eyes: str, smile: str, fade_ms: int = 1000, hold_ms: int = LONG_LIGHT_MS) -> dict:
    """A light animation. Colours must be explicit: the firmware's "use configured colour" value
    turns the LEDs off when it comes from the server."""
    step = {"leftEye": eyes, "rightEye": eyes, "smile": smile, "transition": "fade",
            "transitionDuration": fade_ms, "finalDuration": hold_ms}
    return gateway("animation", [{"type": "light", "repetition": 0, "probability": 100, "sequence": [step]}],
                   serial)


def sound(serial: str, sound_id: str, *, level: int, repeat: int = 0) -> dict:
    step = {"soundId": sound_id, "soundLevel": level, "transition": None, "transitionDuration": None,
            "playDuration": None}
    return gateway("animation", [{"type": "sound", "repetition": repeat, "probability": 100, "sequence": [step]}],
                   serial)


def stop_animation(serial: str) -> dict:
    return gateway("animation", "stop", serial)


@dataclass
class Event:
    """A sensor event relayed by the Mother."""
    node: str
    feed_type: int
    value: str
    signal: str = ""
    # When the Cookie measured it, from the Mother's "timestamp" (UTC), if readable. The Mother keeps
    # events while she cannot reach her server and sends them all at once when she reconnects.
    when: float | None = None

    # feed types observed on Motion Cookies
    PRESENCE, BATTERY, MOVE, SHOCK, TEMPERATURE, MOTHER, SYSTEM = 1, 2, 3, 4, 5, 6, 99
    # radio sensors heard by an RFXCOM receiver (station's own numbers; temperature uses TEMPERATURE)
    HUMIDITY, PRESSURE, POWER, ENERGY, BATTERY_LEVEL, FORECAST = 50, 51, 52, 53, 54, 55

    @classmethod
    def parse(cls, raw) -> "Event | None":
        if not isinstance(raw, dict):
            return None
        try:
            feed = int(raw.get("feed_type"))
        except (TypeError, ValueError):
            return None
        node = str(raw.get("node") or "").strip()
        if not re.fullmatch(r"[0-9A-Fa-f]{1,16}", node or "0"):
            return None
        return cls(node=node.upper(), feed_type=feed, value=str(raw.get("value", ""))[:200],
                   signal=str(raw.get("signal", ""))[:20], when=parse_timestamp(raw.get("timestamp")))


def parse_timestamp(text) -> float | None:
    """"2026-12-15 17:33:06" (UTC, the Mother's clock) → epoch seconds. None when unreadable: before her
    clock is set, the Mother sends dates such as "2006-01-37 28:84:21"."""
    if not isinstance(text, str):
        return None
    try:
        moment = dt.datetime.strptime(text.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return moment.replace(tzinfo=dt.timezone.utc).timestamp()


def fahrenheit_hundredths_to_celsius(value) -> float | None:
    """Cookies report temperatures in hundredths of degrees Fahrenheit."""
    try:
        return round((float(value) / 100 - 32) / 1.8, 1)
    except (TypeError, ValueError):
        return None


@dataclass
class Session:
    """Protocol state of one connected Mother. `handle` returns the messages to send back."""
    serial: str = ""
    firmware: str = ""
    steps: list[str] = field(default_factory=list)
    blank: bool = False   # asked for library version 0, i.e. factory-reset

    def note(self, step: str) -> None:
        if step not in self.steps:
            self.steps.append(step)

    def handle(self, message: dict, *, state_message, library_collection,
               library_version=lambda kind: None) -> tuple[list, list[Event]]:
        """Process one decoded message.

        `state_message()` returns the state to send; `library_collection(kind)` returns the files to
        offer a blank Mother. Returns (replies, events).
        """
        resource, method, body = message.get("resource"), message.get("method"), message.get("body")
        replies: list = []
        events: list[Event] = []
        if resource == "auth":
            body = body if isinstance(body, dict) else {}
            self.serial = str(body.get("serial") or self.serial)[:32]
            self.firmware = str(body.get("firmware") or "")[:16]
            self.note("auth")
            replies.append(login_challenge())
        elif resource == "login":
            self.note("login")
            replies.append(login_accepted())
        elif resource == "registration":
            self.note("registration")
            replies += [REGISTRATION_TEXT, registration(self.serial)]
        elif resource in ("planning", "state") and (method == "get" or resource == "planning"):
            self.note("state")
            replies.append(state_message())
        elif resource in ("library/resident", "library/sound") and method == "get":
            kind = "sound" if resource == "library/sound" else "resident"
            version = str((body or {}).get("version")) if isinstance(body, dict) else ""
            collection = []
            ours = library_version(kind)   # None: the original library version
            if version == "0":
                self.blank = True
                collection = library_collection(kind)
                self.note(f"library_{kind}")
            elif ours is not None and version != str(ours):
                # the station published a new library (sounds added or removed): offer all its files again
                collection = library_collection(kind)
                self.note(f"library_{kind}")
            replies.append(library(kind, self.serial, collection, ours))
            if kind == "sound":
                self.note("ready")
        elif resource == "time" and method == "get":
            replies.append(time_reply())
        elif resource == "events":
            for raw in body if isinstance(body, list) else [body]:
                event = Event.parse(raw)
                if event is None:
                    continue
                events.append(event)
                if event.feed_type == Event.PRESENCE and event.value == "1":
                    replies.append(PRESENCE_ACK)
        return replies, events
