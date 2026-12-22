"""The hub: connected Mothers, the desired look of the Mother, alarms, and the command whitelist."""

from __future__ import annotations

import asyncio
import collections
import datetime as dt
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import library
from . import protocol as p
from . import rfxcom
from .alerts import ANIMATIONS as COMMAND_ANIMATIONS
from .alerts import Alerts
from .config import Settings
from .hublink import HubError, HubLink
from .store import Store
from .websocket import ConnectionClosed, WebSocket

log = logging.getLogger("mother_station")

DEFAULT_LOOK = {"eyes": "0,255,0", "volume": 30, "mouth": None, "night": False}
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# An event measured more than this many seconds ago is history, not news: no alert for it.
LATE_EVENT = 120
RFX_STORE_EVERY, RFX_STORE_EVERY_ENERGY = 120, 60   # seconds between two stored measures of a radio sensor
# A Mother talks at least every minute (her presence event): a connection silent this long is dead.
IDLE_TIMEOUT = 300


def event_time(event: p.Event, now: float) -> float:
    """When the event happened: the Mother's timestamp when it is plausible (her clock set, not in the
    future, less than 31 days old), else the time it arrived."""
    when = event.when
    if when is not None and now - 31 * 86400 < when <= now + 300:
        return min(when, now)
    return now


class CommandError(ValueError):
    pass


@dataclass
class Connection:
    ws: WebSocket
    session: p.Session = field(default_factory=p.Session)
    connected_at: float = field(default_factory=time.time)
    last_message: float = field(default_factory=time.time)


class Hub:
    def __init__(self, settings: Settings, store: Store):
        self.settings = settings
        self.store = store
        self.connections: list[Connection] = []
        self.traffic: collections.deque = collections.deque(maxlen=500)
        self.setup: dict[str, dict] = {}       # serial -> progress of a Mother being set up
        self.refused: dict[str, float] = {}    # serial -> time: other Mothers turned away
        # Cookies heard but not added to the station (a neighbour's, or one not added yet): kept in
        # memory only, for "Search for a Cookie"; none of their events is stored.
        self.nearby: dict[str, dict] = {}
        self.alarm_ringing = False
        self._alert_until = 0.0
        self._touch_stopped_at = 0.0
        self._last_alarm_key = None
        self._tasks: list[asyncio.Task] = []
        self.alerts = Alerts(store, self, settings.default_language)
        self.hublink = HubLink(settings, store, self)
        # 433 MHz sensors (Oregon, OWL…) through an RFXCOM receiver, when one is set up
        self.rfx = rfxcom.Receiver(settings.rfxcom_port, self.on_rfx_reading) if settings.rfxcom_port else None
        self._rfx_stored: dict[str, float] = {}

    # --- persisted settings ----------------------------------------------------------------------

    @property
    def look(self) -> dict:
        return {**DEFAULT_LOOK, **(self.store.get("mother_look") or {})}

    def _save_look(self, **values) -> dict:
        look = {**self.look, **values}
        self.store.put("mother_look", look)
        return look

    @property
    def alarms(self) -> list[dict]:
        return self.store.get("alarms") or []

    # --- background tasks ------------------------------------------------------------------------

    # --- outages: when the station could not hear the Cookies live ------------------------------------
    # The Mother keeps only a short backlog while she has no station (about 1,100 measures, and never the
    # presence signals): charts grey these periods out, as data may be missing there.

    def _import_outages_from_log(self) -> None:
        """Once: the outages before this feature, read back from the station's log (its local time)."""
        if self.store.get("outages_imported"):
            return
        self.store.put("outages_imported", True)
        try:
            lines = self.settings.log_file.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        previous = lost = None
        for line in lines:
            try:
                t = time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S"))
            except ValueError:
                continue
            if " listening on " in line and previous:
                self.store.add_outage(previous, t, "station")
                lost = lost or previous
            elif "disconnected" in line and line.split(" INFO Mother ")[-1].startswith("MO"):
                lost = lost or t
            elif ", firmware " in line and lost:
                self.store.add_outage(lost, t, "mother")
                lost = None
            previous = t

    def _note_station_start(self) -> None:
        self._import_outages_from_log()
        now = time.time()
        alive = self.store.get("alive_at")
        if alive:
            self.store.add_outage(float(alive), now, "station")
        if not self.store.get("mother_lost_at") and alive:
            self.store.put("mother_lost_at", float(alive))   # no Mother while the station was stopped
        self.store.put("alive_at", now)

    async def _alive_loop(self) -> None:
        while True:
            await asyncio.sleep(60)
            self.store.put("alive_at", time.time())

    def _note_mother_back(self) -> None:
        lost = self.store.get("mother_lost_at")
        if lost:
            self.store.add_outage(float(lost), time.time(), "mother")
            self.store.put("mother_lost_at", 0)

    def _note_mother_gone(self) -> None:
        if not self.connected and not self.store.get("mother_lost_at"):
            self.store.put("mother_lost_at", time.time())

    def outages(self, since: float) -> list[list]:
        """Periods without live data since `since`, merged, the current one included: [[start, end, reason]]."""
        spans = [list(o) for o in self.store.outages(since)]
        lost = self.store.get("mother_lost_at")
        if lost and not self.connected:
            spans.append([float(lost), time.time(), "mother"])
        spans.sort()
        merged = []
        for start, end, reason in spans:
            if merged and start <= merged[-1][1] + 60:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end, reason])
        return [[round(s), round(e), r] for s, e, r in merged]

    def start(self) -> None:
        self._note_station_start()
        self._tasks = [asyncio.create_task(self._alive_loop()),
                       asyncio.create_task(self._refresh_light_loop()),
                       asyncio.create_task(self._alarm_loop()),
                       asyncio.create_task(self.alerts.loop()),
                       asyncio.create_task(self.hublink.loop())]
        if self.rfx:
            self._tasks.append(asyncio.create_task(self.rfx.run()))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
        for conn in list(self.connections):
            await conn.ws.close()

    async def _refresh_light_loop(self) -> None:
        # A custom mouth or night mode is a long light animation; re-send it before it ends.
        while True:
            await asyncio.sleep(p.LONG_LIGHT_MS / 1000 - 60)
            look = self.look
            if look["night"] or look["mouth"] is not None:
                await self.apply_light()

    async def _alarm_loop(self) -> None:
        while True:
            await asyncio.sleep(15)
            try:
                await self.check_alarms(dt.datetime.now())
            except Exception:   # never let a bad alarm stop the loop
                log.exception("alarm check failed")

    async def check_alarms(self, now: dt.datetime) -> bool:
        for alarm in self.alarms:
            if not alarm.get("enabled") or alarm.get("time") != now.strftime("%H:%M"):
                continue
            if now.weekday() not in alarm.get("days", []):
                continue
            key = f"{alarm.get('id')}-{now:%Y-%m-%d %H:%M}"
            if key == self._last_alarm_key:
                continue
            self._last_alarm_key = key
            await self.ring(alarm.get("sound") or "wakeup", volume=alarm.get("volume"))
            return True
        return False

    # --- Mother connections ----------------------------------------------------------------------

    async def serve_mother(self, ws: WebSocket) -> None:
        conn = Connection(ws)
        self.connections.append(conn)
        log.info("Mother connected from %s", ws.remote_ip)
        try:
            while True:
                waited = time.monotonic()
                try:
                    text = await asyncio.wait_for(ws.receive(), IDLE_TIMEOUT)
                except asyncio.TimeoutError:
                    # Since Python 3.11 a TCP timeout of the socket (the Mother stopped answering: she restarted
                    # or lost power) is the same TimeoutError as the idle timeout: tell them apart by the time
                    if time.monotonic() - waited < IDLE_TIMEOUT - 1:
                        raise ConnectionClosed("network timeout: the Mother stopped answering (restart?)") from None
                    raise ConnectionClosed(f"silent for {IDLE_TIMEOUT} s") from None
                conn.last_message = time.time()
                self._record("in", conn, text)
                try:
                    message = json.loads(text)
                except ValueError:
                    continue
                if isinstance(message, dict):
                    await self._handle(conn, message)
        except ConnectionClosed as exc:
            log.info("Mother %s disconnected (%s)", conn.session.serial or ws.remote_ip, exc)
        except OSError as exc:   # network gone under the connection
            log.info("Mother %s disconnected (network: %s)", conn.session.serial or ws.remote_ip, exc.strerror or exc)
        finally:
            if conn in self.connections:
                self.connections.remove(conn)
            if conn.session.serial:
                self._note_mother_gone()
            await ws.close()

    @property
    def mother(self) -> dict | None:
        """The Mother of this station (a station manages one Mother), or None before her setup."""
        mothers = self.store.mothers()
        return mothers[0] if mothers else None

    def mother_name(self) -> str:
        """Her nickname; before she has connected, the one chosen for her (setup page or prototype)."""
        mother = self.mother
        if mother and mother["nickname"]:
            return mother["nickname"]
        return self.store.get("pending_mother_name") or self.store.get("legacy_mother_name") or ""

    async def _handle(self, conn: Connection, message: dict) -> None:
        session = conn.session
        if message.get("resource") == "auth":
            body = message.get("body") if isinstance(message.get("body"), dict) else {}
            serial = str(body.get("serial") or "")[:32]
            mother = self.mother
            if mother and serial and serial != mother["serial"]:
                # one Mother per station: another one is not let in (her setup would replace our address)
                self.refused[serial] = time.time()
                log.warning("Mother %s refused: this station already manages Mother %s", serial, mother["serial"])
                raise ConnectionClosed("another Mother is already installed on this station")
        replies, events = session.handle(message, state_message=lambda: self._state_for(conn),
                                         library_collection=lambda kind: self._library_for(conn, kind),
                                         library_version=self._library_version)
        for reply in replies:
            await self._send(conn, reply)
        if message.get("resource") == "auth" and session.serial:
            self.store.mother_seen(session.serial, session.firmware, conn.ws.remote_ip)
            for key in ("pending_mother_name", "legacy_mother_name"):
                # a nickname chosen on the setup page before the Mother appeared, or from the prototype
                name = self.store.get(key)
                if name:
                    self.store.update_mother(session.serial, name)
                    self.store.put(key, "")
                    break
            log.info("Mother %s, firmware %s", session.serial, session.firmware)
            self._note_mother_back()
            for old in [c for c in self.connections if c is not conn and c.session.serial == session.serial]:
                # she reconnected: the previous connection is dead (half-open after a network change)
                log.info("Mother %s: closing her previous connection", session.serial)
                self.connections.remove(old)
                await old.ws.close()
        if message.get("resource") == "library/sound" and message.get("method") == "get":
            asked = (message.get("body") or {}).get("version") if isinstance(message.get("body"), dict) else None
            ours = self.sound_library["version"]
            if ours is not None and str(asked) == str(ours):
                self._library_synced(ours)      # she already has this version
        if "ready" in session.steps and message.get("resource") == "library/sound":
            await self.apply_light([conn])
        for event in events:
            ts = event_time(event, time.time())
            if event.node and self.store.cookie(event.node) is None:
                self._heard_nearby(event, ts)
                continue
            self.store.add_event(event.node, event.feed_type, event.value, event.signal, ts=ts)
            if time.time() - ts > LATE_EVENT:
                continue   # sent again after a disconnection: kept in the history, too late for an alert
            if event.feed_type == p.Event.MOTHER and not event.node:
                await self._on_mother_touch(event)
                continue
            try:
                await self.alerts.on_event(event, now=ts)
            except Exception:   # an alert problem must never cut the Mother off
                log.exception("alert check failed")
        if session.serial:
            self._track_setup(conn)

    def _heard_nearby(self, event: p.Event, ts: float) -> None:
        """A Cookie that is not the station's: remember only that it is near (for the search)."""
        now = time.time()
        entry = self.nearby.setdefault(event.node, {"node": event.node, "first_heard": now, "moved": None})
        entry["last_heard"] = now
        if event.signal:
            entry["signal"] = event.signal
        if event.feed_type in (p.Event.MOVE, p.Event.SHOCK, p.Event.SYSTEM) and now - ts < LATE_EVENT:
            entry["moved"] = now
        for node in [n for n, e in self.nearby.items() if now - e["last_heard"] > 3600]:
            del self.nearby[node]

    async def on_rfx_reading(self, r: "rfxcom.Reading") -> None:
        """A radio sensor spoke. Not the station's: remembered as nearby (for the search). The station's:
        its measures are stored like a Cookie's, at most one set per RFX_STORE_EVERY seconds."""
        now = time.time()
        values = {k: v for k, v in (("temperature", r.temperature), ("humidity", r.humidity), ("pressure", r.pressure),
                                    ("power", r.power)) if v is not None}
        if self.store.cookie(r.node) is None:
            entry = self.nearby.setdefault(r.node, {"node": r.node, "first_heard": now, "moved": None})
            entry.update(last_heard=now, kind="probe", model=r.model, values=values, level=r.signal, battery_level=r.battery)
            for node in [n for n, e in self.nearby.items() if now - e["last_heard"] > 3600]:
                del self.nearby[node]
            return
        every = RFX_STORE_EVERY_ENERGY if r.power is not None else RFX_STORE_EVERY
        if now - self._rfx_stored.get(r.node, 0) < every:
            return
        self._rfx_stored[r.node] = now
        signal = str(r.signal)
        if r.temperature is not None:
            fahrenheit = str(round((r.temperature * 1.8 + 32) * 100))
            self.store.add_event(r.node, p.Event.TEMPERATURE, fahrenheit, signal, ts=now)
        for feed, value in ((p.Event.HUMIDITY, r.humidity), (p.Event.PRESSURE, r.pressure),
                            (p.Event.POWER, r.power), (p.Event.ENERGY, r.energy), (p.Event.FORECAST, r.forecast)):
            if value is not None:
                self.store.add_event(r.node, feed, str(value), signal, ts=now)
        self.store.add_event(r.node, p.Event.BATTERY_LEVEL, str(r.battery), signal, ts=now)
        if r.temperature is not None:
            try:
                await self.alerts.on_event(p.Event(r.node, p.Event.TEMPERATURE, fahrenheit, signal, when=now), now=now)
            except Exception:
                log.exception("alert check failed")

    def nearby_cookies(self) -> list[dict]:
        """Cookies heard in the last 10 minutes that are not the station's; the one just shaken first."""
        now = time.time()
        found = [dict(e, just_moved=bool(e["moved"] and now - e["moved"] < 30)) for e in self.nearby.values()
                 if now - e["last_heard"] < 600 and self.store.cookie(e["node"]) is None]
        return sorted(found, key=lambda e: (-(e["moved"] or 0), -e["last_heard"]))

    def _state_for(self, conn: Connection) -> dict:
        look = self.look
        return p.state(conn.session.serial, eyes=p.OFF if look["night"] else look["eyes"], volume=look["volume"],
                       server_url=self._server_address(conn), server_port=self.settings.port,
                       frequency=self.settings.state_frequency)

    def _on_setup_network(self, conn: Connection) -> bool:
        prefix = self.settings.setup_network_prefix
        return bool(prefix) and conn.ws.remote_ip.startswith(prefix)

    def _server_address(self, conn: Connection) -> str:
        """Address the Mother must remember: the station's address on the home network."""
        return self.settings.public_address

    def _library_host(self, conn: Connection) -> str:
        if self._on_setup_network(conn):
            return self.settings.setup_address
        local = conn.ws.writer.get_extra_info("sockname")
        return self.settings.public_address or (local[0] if local else "")

    def _library_for(self, conn: Connection, kind: str) -> list:
        root = self.settings.library_dir
        if not root:
            log.warning("blank Mother asked for its %s library, but no library_dir is configured", kind)
            return []
        folder, ids, ext = ("sound", p.SOUNDS, ".wav") if kind == "sound" else ("animation", p.ANIMATIONS, ".json")
        base = f"{self._library_host(conn)}:{self.settings.port}/library/{folder}"
        files = library.available(root, folder)
        if len(files) < len(ids):
            log.warning("%s library incomplete: %d of %d files", kind, len(files), len(ids))
        if kind == "sound":
            files = files + [i for i in self.sound_library["custom"] if i not in files]
            # the Mother now downloads these files one by one: followed until the last one
            self.library_sync = {"version": self.sound_library["version"], "files": list(files), "done": [],
                                 "ip": conn.ws.remote_ip, "started": time.time(), "last": time.time()}
        return [{"url": f"{base}/{i}{ext}", "flash": 1, "id": i} for i in files]

    def starting(self) -> dict | None:
        """While the Mother downloads her sounds (after a library update): {done, total}; None otherwise.
        She cannot play a sound she has not received yet. A download silent for 2 minutes no longer counts."""
        sync = getattr(self, "library_sync", None)
        if not sync or not self.connected or time.time() - sync["last"] > 120:
            return None
        return {"done": len(sync["done"]), "total": len(sync["files"])}

    def _not_while_starting(self) -> None:
        if self.starting():
            raise CommandError("the Mother is starting: she is downloading her sounds, try again in a moment")

    def library_downloaded(self, folder: str, item: str, ip: str) -> None:
        """A library file was served: when the Mother takes the last one of her list, her sounds are in sync."""
        sync = getattr(self, "library_sync", None)
        if folder != "sound" or not sync or ip != sync["ip"] or item not in sync["files"]:
            return
        if item not in sync["done"]:
            sync["done"].append(item)
        sync["last"] = time.time()
        if len(sync["done"]) == len(sync["files"]):
            self._library_synced(sync["version"])

    def _library_synced(self, version) -> None:
        self.library_sync = None
        lib = self.store.get("sound_library") or {}
        if version is not None and lib.get("synced") != version:
            lib["synced"] = version
            self.store.put("sound_library", lib)
            log.info("sound library %s: the Mother has all her sounds", version)

    # --- custom sounds (experimental) ------------------------------------------------------------------
    @property
    def sound_library(self) -> dict:
        """The sound library the station offers: its version (None = the original one), custom sound ids and
        the version the Mother is known to have downloaded completely (synced)."""
        return {"version": None, "custom": [], "synced": None, **(self.store.get("sound_library") or {})}

    def _library_version(self, kind: str):
        return self.sound_library["version"] if kind == "sound" else None

    def all_sounds(self) -> list[str]:
        return list(p.SOUNDS) + [i for i in self.sound_library["custom"] if i not in p.SOUNDS]

    MAX_CUSTOM_SECONDS = 15

    async def _cmd_add_sound(self, args):
        """Save a custom sound recorded in the browser: id (a-z, 0-9, _; 12 characters) and data (the WAV file,
        16 kHz mono 16-bit, base64). It reaches the Mother at the next publication (sound_library)."""
        import base64
        import binascii
        sound_id = str(args.get("id", ""))
        if not library.CUSTOM_ID.fullmatch(sound_id) or sound_id in p.SOUNDS:
            raise CommandError("id: 1 to 12 characters a-z, 0-9 or _, not the name of an original sound")
        try:
            data = base64.b64decode(str(args.get("data", "")), validate=True)
        except (binascii.Error, ValueError):
            raise CommandError("data: a base64 WAV file") from None
        if len(data) > 44 + 32000 * self.MAX_CUSTOM_SECONDS:
            raise CommandError(f"too long: {self.MAX_CUSTOM_SECONDS} seconds at most")
        folder = library.custom_dir(self.settings.data_dir)
        folder.mkdir(parents=True, exist_ok=True)
        tmp = folder / f".{sound_id}.tmp"
        tmp.write_bytes(data)
        problem = library.wav_problem(tmp)
        if problem:
            tmp.unlink()
            raise CommandError(f"not a WAV the Mother can play ({problem}): 16 kHz, mono, 16 bits")
        tmp.replace(folder / f"{sound_id}.wav")
        log.info("custom sound %s saved (%d bytes)", sound_id, len(data))
        return await self._cmd_sound_library({})

    async def _cmd_delete_sound(self, args):
        """Take a custom sound out (moved to sounds/removed/); the Mother forgets it at the next publication."""
        sound_id = str(args.get("id", ""))
        source = library.custom_dir(self.settings.data_dir) / f"{sound_id}.wav"
        if not library.CUSTOM_ID.fullmatch(sound_id) or not source.is_file():
            raise CommandError("unknown custom sound")
        (source.parent / "removed").mkdir(exist_ok=True)
        source.replace(source.parent / "removed" / source.name)
        return await self._cmd_sound_library({})

    async def _cmd_sound_library(self, args):
        """Publish the custom sounds found in <data_dir>/sounds (publish: true), optionally removing some
        (remove: [ids], moved to sounds/removed/), as a new library version: the whole library (original
        sounds + custom ones) is offered again, and the Mother is asked to reconnect to fetch it.
        No argument: the current state."""
        lib = self.sound_library
        if not args.get("publish"):
            available = library.custom_sounds(self.settings.data_dir)
            sync = getattr(self, "library_sync", None)
            synced = lib.get("synced") is not None and lib.get("synced") == lib["version"]
            return {"library": lib, "available": available, "synced": synced,
                    "sync": {"done": len(sync["done"]), "total": len(sync["files"]), "started": sync["started"],
                             "last": sync["last"]} if sync and not synced else None,
                    "seconds": {i: round(self._sound_seconds(i, custom=True), 1) for i in available},
                    "pending": sorted(available) != sorted(lib["custom"])}
        if not self.settings.library_dir:
            raise CommandError("library_dir is not set: the original sounds could not be offered again")
        folder = library.custom_dir(self.settings.data_dir)
        for sound_id in args.get("remove") or []:
            sound_id = str(sound_id)
            source = folder / f"{sound_id}.wav"
            if library.CUSTOM_ID.fullmatch(sound_id) and source.is_file():
                (folder / "removed").mkdir(exist_ok=True)
                source.replace(folder / "removed" / source.name)
        current = lib["version"] or p.SOUND_LIBRARY_VERSION
        lib = {"version": current + 1, "custom": library.custom_sounds(self.settings.data_dir), "synced": lib.get("synced")}
        self.library_sync = None
        self.store.put("sound_library", lib)
        log.warning("sound library %s published: original sounds + %s", lib["version"], lib["custom"] or "none")
        reconnecting = [c for c in self.connections if c.session.serial]
        for conn in reconnecting:      # she asks for her library only when she connects
            await conn.ws.close()
        return {"library": lib, "reconnecting": len(reconnecting)}

    def _track_setup(self, conn: Connection) -> None:
        s = conn.session
        entry = self.setup.setdefault(s.serial, {"serial": s.serial, "first": time.time()})
        entry.update(steps=list(s.steps), ip=conn.ws.remote_ip, firmware=s.firmware, last=time.time(),
                     blank=s.blank, setup_network=self._on_setup_network(conn),
                     address=self._server_address(conn))

    async def _send(self, conn: Connection, message) -> None:
        text = message if isinstance(message, str) else json.dumps(message)
        self._record("out", conn, text)
        await conn.ws.send(text)

    def _record(self, direction: str, conn: Connection, text: str) -> None:
        self.traffic.append({"ts": time.time(), "dir": direction, "serial": conn.session.serial,
                             "ip": conn.ws.remote_ip, "text": text[:2000]})

    async def broadcast(self, build) -> bool:
        """Send `build(serial)` to every connected Mother. Returns False when none is connected."""
        targets = [c for c in self.connections if c.session.serial]
        for conn in targets:
            try:
                await self._send(conn, build(conn.session.serial))
            except (ConnectionError, RuntimeError):
                pass
        return bool(targets)

    @property
    def connected(self) -> bool:
        return any(c.session.serial for c in self.connections)

    # --- the Mother's look -----------------------------------------------------------------------

    async def apply_light(self, targets: list[Connection] | None = None) -> None:
        look = self.look
        eyes = p.OFF if look["night"] else look["eyes"]
        if look["night"]:
            smile, hold = p.OFF, p.LONG_LIGHT_MS
        elif look["mouth"] is not None:
            smile, hold = look["mouth"], p.LONG_LIGHT_MS
        else:
            smile, hold = p.ORIGINAL_SMILE, 2000   # short: the Mother's own idle animation takes over
        for conn in targets if targets is not None else [c for c in self.connections if c.session.serial]:
            try:
                await self._send(conn, p.partial_state(conn.session.serial, leftLed=eyes, rightLed=eyes))
                await self._send(conn, p.light(conn.session.serial, eyes=eyes, smile=smile, hold_ms=hold))
            except (ConnectionError, RuntimeError):
                pass

    @staticmethod
    def _parse_alarm_volume(value) -> int | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            raise CommandError("invalid volume")
        try:
            return max(0, min(100, int(value)))
        except (TypeError, ValueError):
            raise CommandError("invalid volume") from None

    async def ring(self, sound_id: str, volume: int | None = None) -> bool:
        if sound_id not in self.all_sounds():
            sound_id = "wakeup"
        self.alarm_ringing = True
        look = self.look
        level = look["volume"] if volume is None else max(0, min(100, int(volume)))
        log.info("alarm: %s (volume=%d)", sound_id, level)
        await self.broadcast(lambda s: p.light(s, eyes=look["eyes"], smile=p.ORIGINAL_SMILE, fade_ms=3000, hold_ms=60000))
        return await self.broadcast(lambda s: p.sound(s, sound_id, level=level, repeat=10))

    # --- commands: the only actions the web interface (and later the cloud link) may trigger ----

    async def command(self, name: str, args: dict) -> dict:
        handler = COMMANDS.get(name)
        if handler is None:
            raise CommandError("unknown command")
        try:
            return await handler(self, args or {})
        except HubError as exc:
            raise CommandError(str(exc)) from None

    async def _cmd_set_eyes(self, args):
        color = str(args.get("color", ""))
        if not p.is_color(color):
            raise CommandError("invalid color")
        self._save_look(eyes=color)
        await self.apply_light()
        return {"applied": self.connected}

    async def _cmd_set_mouth(self, args):
        color = args.get("color")
        if color in (None, "", "original"):
            color = None
        elif not p.is_color(color):
            raise CommandError("invalid color")
        self._save_look(mouth=color)
        await self.apply_light()
        return {"applied": self.connected}

    async def _cmd_set_night(self, args):
        self._save_look(night=bool(args.get("on")))
        await self.apply_light()
        return {"applied": self.connected}

    async def _cmd_set_volume(self, args):
        try:
            level = max(0, min(100, int(args.get("level"))))
        except (TypeError, ValueError):
            raise CommandError("invalid level") from None
        self._save_look(volume=level)
        return {"applied": await self.broadcast(lambda s: p.partial_state(s, soundLevel=level))}

    async def _cmd_play_sound(self, args):
        sound_id = str(args.get("sound", ""))
        if sound_id not in self.all_sounds():
            raise CommandError("unknown sound")
        self._not_while_starting()
        applied = await self.broadcast(lambda s: p.sound(s, sound_id, level=self.look["volume"]))
        # a sound replaces the light animation (night mode, chosen mouth): when it ends, the Mother's own idle
        # animation would light the mouth red again, so the light is sent again once the sound is over
        self._relight_after(self._sound_seconds(sound_id) + 1)
        return {"applied": applied}

    def note_alert(self, seconds: float) -> None:
        self._alert_until = max(self._alert_until, time.time() + seconds)

    async def stop_animation(self) -> bool:
        self.alarm_ringing = False
        self._alert_until = 0.0
        old = getattr(self, "_relight_handle", None)
        if old:
            old.cancel()
            self._relight_handle = None
        applied = await self.broadcast(p.stop_animation)
        await self.apply_light()
        return applied

    async def _on_mother_touch(self, event: p.Event) -> None:
        """Touching the Mother's nose (feed_type 6, no node) interrupts a ringing alarm or active alert."""
        now = time.time()
        if now - self._touch_stopped_at < 1.5:
            return
        if not (self.alarm_ringing or now < self._alert_until):
            return
        self._touch_stopped_at = now
        was_alarm = self.alarm_ringing
        await self.stop_animation()
        log.info("mother nose touch (value=%s): stopped %s", event.value, "alarm" if was_alarm else "alert")

    def _sound_seconds(self, sound_id: str, custom: bool = False) -> float:
        """Length of a sound, from its WAV file (5 s when the file is not known)."""
        import wave
        path = None if custom else library.find(self.settings.library_dir, "sound", sound_id)
        if path is None:
            path = library.custom_dir(self.settings.data_dir) / f"{sound_id}.wav"
        try:
            with wave.open(str(path)) as w:
                return min(60.0, w.getnframes() / w.getframerate())
        except (wave.Error, EOFError, OSError, TypeError):
            return 5.0

    def _relight_after(self, seconds: float) -> None:
        self.note_alert(seconds)
        old = getattr(self, "_relight_handle", None)
        if old:
            old.cancel()
        loop = asyncio.get_running_loop()
        self._relight_handle = loop.call_later(seconds, lambda: asyncio.ensure_future(self.apply_light()))

    async def _cmd_send_profile(self, args):
        """Experimental: send raw bytes to one Cookie through the Mother ("profile", see docs/protocol.md).
        body = decimal numbers separated by commas, e.g. "98,1,2"; the first is a command code for the Cookie."""
        node = str(args.get("node", "")).upper()
        if not re.fullmatch(r"[0-9A-F]{8}", node):
            raise CommandError("node: 8 hexadecimal characters")
        return {"applied": await self._send_profile(node, self._profile_body(args.get("body", "")))}

    # --- experimental: sweep of profile codes on one Cookie (finding its mode codes) -------------------
    SWEEP_DEFAULT = [f"{c},1" for c in range(97, 123) if c != 98]      # "a,1" ... "z,1", without 98 (time)

    @staticmethod
    def _profile_body(body) -> str:
        body = str(body).replace(" ", "")
        numbers = body.split(",")
        if not body or len(numbers) > 12 or not all(n.isdigit() and int(n) <= 255 for n in numbers):
            raise CommandError("body: 1 to 12 numbers from 0 to 255, separated by commas")
        return body

    async def _send_profile(self, node: str, body: str) -> bool:
        log.warning("experimental profile for %s: %s", node, body)
        with open(self.settings.data_dir / "profile-sweep.log", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": round(time.time(), 1), "node": node, "body": body}) + "\n")
        return await self.broadcast(lambda s: {"resource": "profile", "method": "post", "type": "node",
                                               "auth": node, "body": body})

    async def _sweep_loop(self, node: str, bodies: list[str], interval: float) -> None:
        sweep = self.sweep
        try:
            for i, body in enumerate(bodies):
                sweep.update(index=i, body=body, sent_at=time.time())
                await self._send_profile(node, body)
                await asyncio.sleep(interval)
            sweep["finished"] = time.time()
        except asyncio.CancelledError:
            sweep["stopped"] = time.time()
            raise

    async def _cmd_profile_sweep(self, args):
        """Start (bodies, interval in s), stop (stop: true) or read (no args) a sweep of profile codes."""
        if args.get("stop"):
            task = getattr(self, "_sweep_task", None)
            if task and not task.done():
                task.cancel()
            return {"sweep": getattr(self, "sweep", None)}
        if "node" not in args:
            return {"sweep": getattr(self, "sweep", None)}
        node = str(args.get("node", "")).upper()
        if not re.fullmatch(r"[0-9A-F]{8}", node):
            raise CommandError("node: 8 hexadecimal characters")
        bodies = [self._profile_body(b) for b in (args.get("bodies") or self.SWEEP_DEFAULT)]
        interval = float(args.get("interval", 300))
        if not 5 <= interval <= 3600:
            raise CommandError("interval: 5 to 3600 seconds")
        task = getattr(self, "_sweep_task", None)
        if task and not task.done():
            raise CommandError("a sweep is already running: stop it first")
        self.sweep = {"node": node, "bodies": bodies, "interval": interval, "started": time.time(), "index": 0}
        self._sweep_task = asyncio.create_task(self._sweep_loop(node, bodies, interval))
        self._tasks.append(self._sweep_task)
        return {"sweep": self.sweep, "ends_at": time.time() + interval * len(bodies)}

    async def _cmd_stop(self, args):
        applied = await self.stop_animation()
        return {"applied": applied}

    async def _cmd_test_alarm(self, args):
        self._not_while_starting()
        volume = self._parse_alarm_volume(args.get("volume"))
        return {"applied": await self.ring(str(args.get("sound") or "wakeup"), volume=volume)}

    async def _cmd_set_alarms(self, args):
        alarms = args.get("alarms")
        if not isinstance(alarms, list) or len(alarms) > 20:
            raise CommandError("invalid alarms")
        clean = []
        for a in alarms:
            if not isinstance(a, dict) or not TIME_RE.match(str(a.get("time", ""))):
                raise CommandError("invalid time")
            days = sorted({int(d) for d in a.get("days", []) if str(d).isdigit() and 0 <= int(d) <= 6})
            sound_id = str(a.get("sound") or "wakeup")
            volume = self._parse_alarm_volume(a.get("volume"))
            clean.append({"id": str(a.get("id") or uuid.uuid4().hex[:8])[:16], "label": str(a.get("label", ""))[:40],
                          "enabled": bool(a.get("enabled")), "time": a["time"], "days": days,
                          "sound": sound_id if sound_id in self.all_sounds() else "wakeup",
                          "volume": self.look["volume"] if volume is None else volume})
        self.store.put("alarms", clean)
        return {"alarms": clean}

    async def _cmd_coffee_refill(self, args):
        """The water tank and/or the bean hopper of a coffee App were just filled: counters back to zero."""
        inst = self._installation(args)
        if inst["app"] != "coffee":
            raise CommandError("not a coffee App")
        what = args.get("what")
        parts = {"water": ["water"], "beans": ["beans"], "both": ["water", "beans"]}.get(what)
        if parts is None:
            raise CommandError("what: water, beans or both")
        settings = inst["settings"]
        refill = settings.setdefault("refill", {})
        for part in parts:
            refill[part] = time.time()
        self.store.update_installation(inst["id"], settings=settings)
        await self.alerts.evaluate()
        return {"refilled": parts}

    async def _cmd_adopt_cookie(self, args):
        node = str(args.get("node", "")).upper()
        if not re.fullmatch(r"[0-9A-F]{1,16}|RF[0-9A-F]{8}", node):
            raise CommandError("unknown cookie")
        heard = self.nearby.get(node) or {}
        self.store.adopt_cookie(node, printed_name=heard.get("model", "").split(",")[0] if node.startswith("RF") else "")
        self.nearby.pop(node, None)
        log.info("Cookie %s added to the station", node)
        return {"node": node}

    async def _cmd_forget_cookie(self, args):
        node = str(args.get("node", "")).upper()
        if self.store.cookie(node) is None:
            raise CommandError("unknown cookie")
        self.store.forget_cookie(node)
        log.info("Cookie %s removed from the station", node)
        return {"node": node}

    async def _cmd_set_cookie(self, args):
        from .apps import APPS, COLORS, app_fits
        node = str(args.get("node", "")).upper()
        if not re.fullmatch(r"[0-9A-F]{1,16}|RF[0-9A-F]{8}", node) or self.store.cookie(node) is None:
            raise CommandError("unknown cookie")
        values = {}
        for key in ("printed_name", "nickname"):
            if key in args:
                values[key] = str(args[key]).strip()[:40]
        if "color" in args:
            if args["color"] not in COLORS:
                raise CommandError("invalid color")
            values["color"] = args["color"]
        if "app" in args:   # former single application, kept for compatibility
            if args["app"] not in APPS:
                raise CommandError("unknown app")
            values["app"] = args["app"]
        if "apps" in args:
            apps = args["apps"]
            if not isinstance(apps, list) or any(a not in APPS or a == "none" for a in apps):
                raise CommandError("unknown app")
            kept = set(self.store.cookie_apps(node))      # Apps already there stay, even if they no longer suit
            if any(not app_fits(a, node) for a in apps if a not in kept):
                raise CommandError("this application does not suit this object")
            self.store.set_cookie_apps(node, list(dict.fromkeys(apps)))
        if "paused" in args:
            values["paused"] = 1 if args["paused"] else 0
        self.store.update_cookie(node, **values)
        return {"node": node}

    async def _cmd_set_mother_name(self, args):
        """Nickname of a Mother. Without a serial, it is kept for the next Mother that connects."""
        serial = str(args.get("serial") or "")
        nickname = str(args.get("nickname", "")).strip()[:40]
        if not serial:
            self.store.put("pending_mother_name", nickname)
            return {"pending": True}
        if not any(m["serial"] == serial for m in self.store.mothers()):
            raise CommandError("unknown mother")
        self.store.update_mother(serial, nickname)
        self._sync_hub()
        return {"serial": serial}

    # --- applications ----------------------------------------------------------------------------

    def _app_name(self, args) -> str:
        from .apps import APPS
        app = str(args.get("app", ""))
        if app not in APPS or app == "none":
            raise CommandError("unknown app")
        return app

    async def _cmd_install_app(self, args):
        """Former model: install an application on a list of Cookies (one installation each)."""
        app = self._app_name(args)
        if "cookies" in args:
            return await self._cmd_set_app_cookies(args)
        return {"app": app}

    async def _cmd_uninstall_app(self, args):
        app = self._app_name(args)
        self.store.uninstall_app(app)
        await self.alerts.evaluate()
        return {"app": app}

    async def _cmd_set_app_cookies(self, args):
        app = self._app_name(args)
        nodes = args.get("cookies")
        known = {c["node"] for c in self.store.cookies()}
        if not isinstance(nodes, list) or any(str(n).upper() not in known for n in nodes):
            raise CommandError("unknown cookie")
        self.store.set_app_cookies(app, [str(n).upper() for n in dict.fromkeys(nodes)])
        await self.alerts.evaluate()
        return {"app": app, "cookies": self.store.app_cookies(app)}

    # mother-hub (see hublink.py)

    def _sync_hub(self) -> None:
        """Send the Mother's name to mother-hub now (it is also sent at every check-in)."""
        if self.hublink.link.get("token"):
            task = asyncio.create_task(self.hublink.check())
            self._tasks.append(task)

    async def _cmd_forget_mother(self, args):
        """Removes the Mother from the station (to install another one). Cookies, Apps and history stay."""
        mother = self.mother
        if mother is None or str(args.get("serial", "")) != mother["serial"]:
            raise CommandError("unknown Mother")
        for conn in [c for c in self.connections if c.session.serial == mother["serial"]]:
            await conn.ws.close()
        with self.store.db:
            self.store.db.execute("delete from mothers where serial=?", (mother["serial"],))
        log.info("Mother %s removed from the station", mother["serial"])
        self._sync_hub()
        return {"forgotten": mother["serial"]}

    async def _cmd_hub_preview(self, args):
        return await self.hublink.preview(str(args.get("code", "")))

    async def _cmd_hub_pair(self, args):
        return await self.hublink.pair(str(args.get("code", "")))

    async def _cmd_hub_unlink(self, args):
        return await self.hublink.unlink()

    async def _cmd_hub_check(self, args):
        return await self.hublink.check()

    async def _cmd_hub_passphrase(self, args):
        return await self.hublink.set_passphrase(args.get("passphrase"))

    async def _cmd_hub_schedule(self, args):
        return self.hublink.set_schedule(args.get("enabled"), args.get("hour"))

    async def _cmd_hub_backup_now(self, args):
        return await self.hublink.backup_now(str(args.get("label", "") or "manuelle"))

    # One installation = one application on one Cookie (a dashboard tile)

    def _known_cookie(self, args) -> str:
        node = str(args.get("node", "")).upper()
        if not self.store.cookie(node):
            raise CommandError("unknown cookie")
        return node

    def _installation(self, args) -> dict:
        try:
            inst = self.store.installation(int(args.get("id")))
        except (TypeError, ValueError):
            inst = None
        if inst is None:
            raise CommandError("unknown installation")
        return inst

    @staticmethod
    def _title(args) -> str:
        title = args.get("title") or ""
        if not isinstance(title, str) or len(title.strip()) > 40:
            raise CommandError("title: 40 characters at most")
        return " ".join(title.split())

    async def _cmd_add_installation(self, args):
        app = self._app_name(args)
        node = self._known_cookie(args)
        if self.store.find_installation(app, node):
            raise CommandError("this application is already on this Cookie")
        from .apps import APP_PARAMS, app_fits, clean_params
        if not app_fits(app, node):
            raise CommandError("this application does not suit this object")
        settings = {"params": clean_params(app, args.get("params"))} if app in APP_PARAMS else None
        inst_id = self.store.add_installation(app, node, self._title(args), settings)
        if "alerts" in args:
            await self._cmd_update_installation({"id": inst_id, "alerts": args["alerts"]})
        await self.alerts.evaluate()
        return {"installation": self.store.installation(inst_id)}

    async def _cmd_update_installation(self, args):
        inst = self._installation(args)
        values = {}
        if "title" in args:
            values["title"] = self._title(args)
        if "node" in args:
            node = self._known_cookie(args)
            other = self.store.find_installation(inst["app"], node)
            if other and other["id"] != inst["id"]:
                raise CommandError("this application is already on this Cookie")
            from .apps import app_fits
            if not app_fits(inst["app"], node):
                raise CommandError("this application does not suit this object")
            values["node"] = node
        if "paused" in args:
            values["paused"] = bool(args["paused"])
        if isinstance(args.get("params"), dict):
            from .apps import APP_PARAMS, clean_params
            if inst["app"] in APP_PARAMS:
                current = (inst["settings"] or {}).get("params") or {}
                values["settings"] = {**inst["settings"], "params": clean_params(inst["app"], {**current, **args["params"]})}
        self.store.update_installation(inst["id"], **values)
        alerts = args.get("alerts")
        if alerts is not None:
            if not isinstance(alerts, dict):
                raise CommandError("invalid alerts")
            try:
                for rule_id, change in alerts.items():
                    if not isinstance(change, dict):
                        raise ValueError("invalid alert settings")
                    self.alerts.set_installation_rule(inst["id"], rule_id, change.get("enabled"),
                                                      change.get("params"), change.get("channels"), change.get("sound"))
            except ValueError as exc:
                raise CommandError(str(exc)) from None
        await self.alerts.evaluate()
        return {"installation": self.store.installation(inst["id"])}

    async def _cmd_delete_installation(self, args):
        inst = self._installation(args)
        self.store.delete_installation(inst["id"])
        await self.alerts.evaluate()
        return {"deleted": inst["id"]}

    async def _cmd_reorder_installations(self, args):
        raw_ids = args.get("ids")
        if not isinstance(raw_ids, list) or len(raw_ids) > 200:
            raise CommandError("invalid order")
        ids = []
        for value in raw_ids:
            if isinstance(value, bool) or not isinstance(value, int):
                raise CommandError("invalid order")
            ids.append(value)
        ordered = self.store.reorder_installations(ids)
        return {"order": [i["id"] for i in ordered]}

    # --- alerts ----------------------------------------------------------------------------------

    async def _cmd_set_alert_rule(self, args):
        try:
            rule = self.alerts.set_rule(str(args.get("rule", "")), enabled=args.get("enabled"),
                                        params=args.get("params"), channels=args.get("channels"), sound=args.get("sound"))
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        await self.alerts.evaluate()
        return {"rule": rule}

    async def _cmd_ack_alert(self, args):
        if args.get("all"):
            self.alerts.ack_all()
        else:
            try:
                self.alerts.ack(int(args.get("id")))
            except (TypeError, ValueError):
                raise CommandError("invalid alert") from None
        return {}

    async def _cmd_set_phone(self, args):
        try:
            return {"phone": self.alerts.set_phone(args.get("server", ""), args.get("topic", ""))}
        except ValueError as exc:
            raise CommandError(str(exc)) from None

    async def _cmd_test_phone(self, args):
        return {"sent": await self.alerts.send_phone(self.alerts.text("test", "", {}), "info")}

    async def _cmd_test_animation(self, args):
        rule = str(args.get("rule", ""))
        if rule not in COMMAND_ANIMATIONS:
            raise CommandError("unknown animation")
        return {"applied": await self.alerts.animate(rule)}


COMMANDS = {
    "set_eyes": Hub._cmd_set_eyes,
    "set_mouth": Hub._cmd_set_mouth,
    "set_night": Hub._cmd_set_night,
    "set_volume": Hub._cmd_set_volume,
    "play_sound": Hub._cmd_play_sound,
    "stop": Hub._cmd_stop,
    "send_profile": Hub._cmd_send_profile,
    "profile_sweep": Hub._cmd_profile_sweep,
    "sound_library": Hub._cmd_sound_library,
    "add_sound": Hub._cmd_add_sound,
    "delete_sound": Hub._cmd_delete_sound,
    "test_alarm": Hub._cmd_test_alarm,
    "set_alarms": Hub._cmd_set_alarms,
    "set_cookie": Hub._cmd_set_cookie,
    "adopt_cookie": Hub._cmd_adopt_cookie,
    "coffee_refill": Hub._cmd_coffee_refill,
    "forget_cookie": Hub._cmd_forget_cookie,
    "set_mother_name": Hub._cmd_set_mother_name,
    "set_alert_rule": Hub._cmd_set_alert_rule,
    "install_app": Hub._cmd_install_app,
    "uninstall_app": Hub._cmd_uninstall_app,
    "set_app_cookies": Hub._cmd_set_app_cookies,
    "forget_mother": Hub._cmd_forget_mother,
    "hub_preview": Hub._cmd_hub_preview,
    "hub_pair": Hub._cmd_hub_pair,
    "hub_unlink": Hub._cmd_hub_unlink,
    "hub_check": Hub._cmd_hub_check,
    "hub_passphrase": Hub._cmd_hub_passphrase,
    "hub_schedule": Hub._cmd_hub_schedule,
    "hub_backup_now": Hub._cmd_hub_backup_now,
    "add_installation": Hub._cmd_add_installation,
    "update_installation": Hub._cmd_update_installation,
    "delete_installation": Hub._cmd_delete_installation,
    "reorder_installations": Hub._cmd_reorder_installations,
    "ack_alert": Hub._cmd_ack_alert,
    "set_phone": Hub._cmd_set_phone,
    "test_phone": Hub._cmd_test_phone,
    "test_animation": Hub._cmd_test_animation,
}
