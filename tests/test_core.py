"""Unit tests: WebSocket framing, protocol, storage, applications, authentication, legacy import."""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import os
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from mother_station import protocol as p
from mother_station.apps import card, gestures
from mother_station.auth import Sessions, check_password, hash_password, write_password
from mother_station.config import load_settings
from mother_station.legacy import import_legacy
from mother_station.store import Store
from mother_station.websocket import OP_TEXT, encode_frame, read_frame


def reader_with(data: bytes) -> asyncio.StreamReader:
    reader = asyncio.StreamReader()
    reader.feed_data(data)
    reader.feed_eof()
    return reader


class WebSocketTest(unittest.IsolatedAsyncioTestCase):
    async def test_mother_style_frame(self):
        # The Mother masks with a zero key and always uses a 16-bit length, even for short messages.
        payload = b'{"resource" : "time", "method" : "get"}'
        frame = bytes([0x81, 0xFE]) + len(payload).to_bytes(2, "big") + b"\0\0\0\0" + payload
        fin, opcode, data = await read_frame(reader_with(frame))
        self.assertTrue(fin)
        self.assertEqual(opcode, OP_TEXT)
        self.assertEqual(data, payload)

    async def test_round_trip_masked_and_long(self):
        text = "x" * 70000
        fin, opcode, data = await read_frame(reader_with(encode_frame(text, mask=b"\1\2\3\4")))
        self.assertEqual(data.decode(), text)


class ProtocolTest(unittest.TestCase):
    def run_session(self, messages):
        session = p.Session()
        out, events = [], []
        for m in messages:
            r, e = session.handle(m, state_message=lambda: p.state(session.serial, eyes="0,255,0", volume=10,
                                                                    server_url="192.168.0.10", server_port=80),
                                  library_collection=lambda kind: [{"id": kind}])
            out += r
            events += e
        return session, out, events

    def test_full_sequence(self):
        session, out, _ = self.run_session([
            {"resource": "auth", "method": "post", "body": {"serial": "MO0004A3FF1234", "firmware": "414"}},
            {"resource": "login", "method": "post", "body": {"encToken": "x"}},
            {"resource": "registration", "method": "get"},
            {"resource": "planning", "method": "get"},
            {"resource": "library/resident", "method": "get", "body": {"version": "103"}},
            {"resource": "library/sound", "method": "get", "body": {"version": "102"}},
            {"resource": "time", "method": "get"},
        ])
        self.assertEqual(session.serial, "MO0004A3FF1234")
        self.assertEqual(out[0]["resource"], "login")
        self.assertEqual(out[0]["method"], "get")
        self.assertEqual(out[1]["body"], {"status": 200})
        self.assertEqual(out[2], p.REGISTRATION_TEXT)
        self.assertEqual(out[3]["auth"], "MO0004A3FF1234")
        self.assertEqual(out[4]["body"]["serverUrl"], "192.168.0.10")
        self.assertEqual(out[5]["body"]["collection"], [])
        self.assertEqual(out[-1]["resource"], "time")
        self.assertIn("ready", session.steps)
        self.assertFalse(session.blank)

    def test_blank_mother_gets_library(self):
        session, out, _ = self.run_session([
            {"resource": "auth", "body": {"serial": "MO1"}},
            {"resource": "library/resident", "method": "get", "body": {"version": "0"}},
        ])
        self.assertTrue(session.blank)
        self.assertEqual(out[-1]["body"]["collection"], [{"id": "resident"}])

    def test_events_and_presence_ack(self):
        _, out, events = self.run_session([{"resource": "events", "body": [
            {"node": "3c4d5e6f", "feed_type": "1", "value": "1", "signal": "-53"},
            {"node": "1A2B3C4D", "feed_type": 5, "value": "7113"},
            {"feed_type": 99, "value": "Nb Cookie : 2"},
            {"node": "bad node!", "feed_type": 1},
            "garbage"]}])
        self.assertEqual(out, [p.PRESENCE_ACK])
        self.assertEqual([(e.node, e.feed_type) for e in events], [("3C4D5E6F", 1), ("1A2B3C4D", 5), ("", 99)])

    def test_colors_and_temperature(self):
        self.assertTrue(p.is_color("0,255,0"))
        self.assertFalse(p.is_color("0,256,0"))
        self.assertFalse(p.is_color("red"))
        self.assertEqual(p.fahrenheit_hundredths_to_celsius("7113"), 21.7)


class AppsTest(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")

    def tearDown(self):
        self.store.close()

    def test_gestures_group_close_movements(self):
        self.assertEqual(gestures([0, 10, 30, 100, 105, 300]), [0, 100, 300])

    def test_fridge_card(self):
        now = time.time()
        node = "1A2B3C4D"
        self.store.add_event(node, p.Event.TEMPERATURE, "4100", ts=now - 600)   # 5 °C
        self.store.add_event(node, p.Event.BATTERY, "3207", ts=now - 500)
        self.store.add_event(node, p.Event.MOVE, "33,2,1010", ts=now - 60)
        self.store.update_cookie(node, app="fridge", printed_name="active coconut", color="green")
        c = card(self.store, self.store.cookie(node), now)
        self.assertEqual(c["status"], "warning")
        self.assertEqual(c["title"]["key"], "fridge.just_opened")
        self.assertEqual(c["battery_v"], 3.21)
        self.assertEqual(c["temperature"], 5.0)
        self.assertEqual(c["name"], "active coconut")
        self.assertTrue(c["online"])

    def test_one_cookie_several_apps(self):
        now = time.time()
        node = "1A2B3C4D"
        self.store.add_event(node, p.Event.TEMPERATURE, "5000", ts=now - 300)   # 10 °C: too warm for a fridge
        self.store.add_event(node, p.Event.MOVE, "33,2,1010", ts=now - 3600)
        self.store.set_cookie_apps(node, ["temperature", "fridge", "door"])
        c = card(self.store, self.store.cookie(node), now)
        self.assertEqual(c["apps"], ["temperature", "fridge", "door"])
        self.assertEqual([u["app"] for u in c["uses"]], ["temperature", "fridge", "door"])
        self.assertEqual(c["status"], "alert", "the card shows its most serious use")
        self.assertEqual(c["title"]["key"], "fridge.too_warm")
        self.assertTrue(c["chart"])
        self.store.set_cookie_apps(node, [])
        self.assertEqual(card(self.store, self.store.cookie(node), now)["uses"][0]["app"], "none")

    def test_migration_from_one_app_per_cookie(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "old.db"
            old = sqlite3.connect(path)
            old.executescript("create table cookies (node text primary key, first_seen real not null, printed_name text "
                              "not null default '', nickname text not null default '', color text not null default "
                              "'grey', app text not null default 'none', paused integer not null default 0);"
                              "insert into cookies (node, first_seen, app) values ('A1', 0, 'fridge'), ('B2', 0, 'none');")
            old.commit()
            old.close()
            store = Store(path)
            self.assertEqual(store.cookie_apps("A1"), ["fridge"])
            self.assertEqual(store.cookie_apps("B2"), [])
            store.set_cookie_apps("A1", ["temperature"])
            store.close()
            store = Store(path)   # the migration runs once only
            self.assertEqual(store.cookie_apps("A1"), ["temperature"])
            store.close()

    def test_migration_to_installations(self):
        """Version 2 (an application shared by several Cookies) becomes one installation per link."""
        import sqlite3
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "v2.db"
            Store(path).close()
            old = sqlite3.connect(path)
            old.executescript("delete from meta where key='installations_migrated'; delete from installations;"
                              "insert into cookies (node, first_seen) values ('A1', 0), ('B2', 0);"
                              "insert into app_installs (app, installed) values ('temperature', 1), ('door', 2);"
                              "insert into app_cookies values ('temperature', 'A1'), ('temperature', 'B2'), ('door', 'A1');")
            old.commit()
            old.close()
            store = Store(path)
            self.assertEqual([(i["app"], i["node"]) for i in store.installations()],
                             [("temperature", "A1"), ("temperature", "B2"), ("door", "A1")])
            store.update_installation(store.installations()[0]["id"], title="Cuisine")
            self.assertEqual(store.use_name("temperature", "A1"), "Cuisine")
            self.assertEqual(store.use_name("door", "A1"), "A1")
            store.close()
            store = Store(path)   # runs once only
            self.assertEqual(len(store.installations()), 3)
            store.close()

    def test_paused_installation(self):
        now = time.time()
        self.store.add_event("A1", p.Event.TEMPERATURE, "7000", ts=now - 60)
        self.store.set_cookie_apps("A1", ["temperature", "door"])
        inst = self.store.find_installation("door", "A1")
        self.store.update_installation(inst["id"], paused=True)
        uses = {u["app"]: u for u in card(self.store, self.store.cookie("A1"), now)["uses"]}
        self.assertEqual((uses["temperature"]["status"], uses["door"]["status"]), ("ok", "paused"))
        self.assertEqual(uses["door"]["installation"], inst["id"])

    def test_reorder_installations(self):
        import asyncio
        from mother_station.hub import CommandError, Hub
        id1 = self.store.add_installation("temperature", "A1")
        id2 = self.store.add_installation("door", "A2")
        id3 = self.store.add_installation("fridge", "A3")
        self.assertEqual([i["id"] for i in self.store.installations()], [id1, id2, id3])
        # reorder with duplicates, unknown id, and an omitted id (kept at the end)
        ordered = self.store.reorder_installations([id3, 999999, id3, id1])
        self.assertEqual([i["id"] for i in ordered], [id3, id1, id2])
        self.assertEqual([i["position"] for i in ordered], [0, 1, 2])
        # hub command validates input and persists order
        hub = Hub.__new__(Hub)
        hub.store = self.store
        res = asyncio.run(Hub._cmd_reorder_installations(hub, {"ids": [id2, id3, id1]}))
        self.assertEqual(res, {"order": [id2, id3, id1]})
        self.assertEqual([i["id"] for i in self.store.installations()], [id2, id3, id1])
        for bad in ({"ids": "nope"}, {"ids": [id1, "x"]}, {"ids": [True]}):
            with self.assertRaises(CommandError):
                asyncio.run(Hub._cmd_reorder_installations(hub, bad))

    def test_every_app_renders(self):
        from mother_station.apps import APPS
        now = time.time()
        self.store.add_event("AA", p.Event.MOVE, "1,2,1000", ts=now - 3 * 86400)
        for app in APPS:
            self.store.update_cookie("AA", app=app)
            c = card(self.store, self.store.cookie("AA"), now)
            self.assertIn("key", c["title"], app)


class OutagesTest(unittest.TestCase):
    def test_station_restart_and_mother_absence_are_recorded(self):
        import tempfile, time
        from mother_station.store import Store
        from mother_station.hub import Hub
        from mother_station.config import Settings
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "m.db"); self.addCleanup(store.close)
        hub = Hub.__new__(Hub)
        hub.settings, hub.store, hub.connections = Settings(data_dir=Path(tmp.name)), store, []
        now = time.time()
        store.put("outages_imported", True)
        store.put("alive_at", now - 3 * 3600)              # the station stopped 3 hours ago
        hub._note_station_start()
        self.assertEqual([o[2] for o in store.outages(0)], ["station"])
        hub._note_mother_back()                              # the Mother connects again
        spans = hub.outages(0)
        self.assertEqual(len(spans), 1, "station and Mother outages merged")
        self.assertAlmostEqual(spans[0][0], now - 3 * 3600, delta=2)
        hub._note_mother_gone()                              # she leaves: a current outage, still open
        store.put("mother_lost_at", now - 600)
        self.assertEqual(len(hub.outages(now - 3600)), 1)
        self.assertAlmostEqual(hub.outages(now - 3600)[0][1], time.time(), delta=2)
        before = len(store.outages(0))
        store.add_outage(now - 100, now - 50, "mother")      # under two minutes: not kept
        self.assertEqual(len(store.outages(0)), before)


class CookieModeTest(unittest.TestCase):
    def test_mode_from_latest_movement(self):
        import tempfile, time
        from mother_station.store import Store
        from mother_station.apps import cookie_mode
        from mother_station import protocol as p
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        store = Store(Path(tmp.name) / "m.db"); self.addCleanup(store.close)
        now = time.time()
        self.assertEqual(cookie_mode(store, "A1", now), "unknown")
        store.add_event("A1", p.Event.MOVE, "163,6,2574", ts=now - 60)
        self.assertEqual(cookie_mode(store, "A1", now), "object")
        store.add_event("B2", p.Event.MOVE, "101,300,60", ts=now - 60)
        self.assertEqual(cookie_mode(store, "B2", now), "activity")


class AdoptedCookiesTest(unittest.TestCase):
    def test_unnamed_cookies_heard_before_version_4_are_forgotten(self):
        import os, tempfile
        from mother_station.store import Store
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "s.db")
            store = Store(path)
            for node in ("AAAA0001", "AAAA0002", "AAAA0003"):
                store.add_event(node, 5, "7000")
            store.update_cookie("AAAA0001", nickname="Frigo")
            store.add_installation("door", "AAAA0002")
            store.put("cookies_adopted_v4", "")          # as a database from before version 4
            store.close()
            store = Store(path)
            self.assertEqual([c["node"] for c in store.cookies()], ["AAAA0001", "AAAA0002"])
            self.assertEqual(store.db.execute("select count(*) from events where node='AAAA0003'").fetchone()[0], 0)
            store.forget_cookie("AAAA0002")
            self.assertEqual(store.installations(), [])
            store.close()


class ChartTest(unittest.TestCase):
    def test_tile_chart_keeps_real_times_and_gaps(self):
        from mother_station.apps import chart_points
        now = 1_800_000_000.0
        temps = [(now - 86400 * 2, 5, "4000", "")]                                   # too old
        temps += [(now - 20 * 3600 + i * 180, 5, "4500", "") for i in range(20)]   # an hour, 20 h ago
        temps += [(now - 600 + i * 30, 5, "4800", "") for i in range(20)]          # a burst, 10 min ago
        points = chart_points(temps, now)
        self.assertTrue(all(now - 86400 <= t <= now for t, _ in points))
        self.assertLessEqual(len(points), 144)
        self.assertEqual(points[0][1], 7.2)
        self.assertGreater(points[-1][0], now - 900, "recent values stay at the right end")
        self.assertGreater(points[-1][0] - points[5][0], 3600 * 18, "a gap of many hours stays a gap")


class EventTimeTest(unittest.TestCase):
    """The Mother sends the time of each measure; after a disconnection she sends a backlog at once."""

    def test_timestamp_of_the_mother(self):
        from mother_station.hub import event_time
        e = p.Event.parse({"node": "1A2B3C4D", "timestamp": "2026-12-15 17:33:06", "feed_type": "5", "value": "7005"})
        self.assertEqual(e.when, dt.datetime(2026, 12, 15, 17, 33, 6, tzinfo=dt.timezone.utc).timestamp())
        now = e.when + 3600
        self.assertEqual(event_time(e, now), e.when, "an hour-old measure keeps its own time")
        for bad in ("2006-01-37 28:84:21", "", None, 42):
            self.assertIsNone(p.Event.parse({"node": "A1", "timestamp": bad, "feed_type": "5", "value": "1"}).when)
        clock_not_set = p.Event.parse({"node": "A1", "timestamp": "2006-01-01 01:22:17", "feed_type": "5", "value": "1"})
        self.assertEqual(event_time(clock_not_set, now), now, "an implausible date: time of arrival")
        future = p.Event.parse({"node": "A1", "timestamp": "2032-12-11 05:00:32", "feed_type": "5", "value": "1"})
        self.assertEqual(event_time(future, now), now)


class CommandLineTest(unittest.TestCase):
    def test_port_option_and_busy_port(self):
        import socket
        from mother_station import __main__ as cli
        with tempfile.TemporaryDirectory() as d:
            busy = socket.socket()
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            port = busy.getsockname()[1]
            env = {"MOTHER_STATION_DATA_DIR": d, "MOTHER_STATION_PORT": "80"}
            with mock.patch.dict(os.environ, env), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                code = cli.main(["serve", "--port", str(port), "--host", "127.0.0.1"])
            busy.close()
            self.assertEqual(code, 1)
            self.assertIn(f"Port {port} is already in use", err.getvalue(), "--port wins over the environment")
            with mock.patch.dict(os.environ, env), mock.patch("sys.stderr", new_callable=io.StringIO) as err:
                self.assertEqual(cli.main(["serve", "--port", "70000"]), 1)
            self.assertIn("Invalid port", err.getvalue())


class LibraryTest(unittest.TestCase):
    def test_versioned_folders_newest_first(self):
        from mother_station import library
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for version, name in (("00101", "start"), ("00102", "start"), ("00102", "ahh")):
                (root / "sound" / version).mkdir(parents=True, exist_ok=True)
                (root / "sound" / version / f"{name}.wav").write_bytes(version.encode())
            self.assertEqual(library.find(root, "sound", "start").read_bytes(), b"00102")
            self.assertEqual(library.available(root, "sound"), ["start", "ah"])
            self.assertEqual(library.find(root, "sound", "ah").name, "ahh.wav")
            self.assertIsNone(library.find(root, "sound", "../start"))
            self.assertIsNone(library.find(None, "sound", "start"))


class AuthTest(unittest.TestCase):
    def test_hash(self):
        stored = hash_password("correct horse")
        self.assertTrue(check_password("correct horse", stored))
        self.assertFalse(check_password("wrong", stored))
        self.assertFalse(check_password("x", "garbage"))

    def test_sessions_and_throttling(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "password"
            sessions = Sessions(path)
            self.assertFalse(sessions.configured)
            self.assertIsNone(sessions.login("anything"))
            with self.assertRaises(ValueError):
                write_password(path, "short")
            write_password(path, "long enough")
            token = sessions.login("long enough")
            self.assertTrue(sessions.valid(token))
            for _ in range(10):
                sessions.login("bad")
            self.assertTrue(sessions.throttled())
            self.assertIsNone(sessions.login("long enough"))


class ConfigTest(unittest.TestCase):
    def test_file_then_environment(self):
        with tempfile.TemporaryDirectory() as d:
            cfg = Path(d) / "config.toml"
            cfg.write_text('port = 8080\npublic_address = "192.168.0.10"\nlibrary_dir = ""\n')
            s = load_settings(cfg, env={"MOTHER_STATION_PORT": "9000"})
            self.assertEqual(s.port, 9000)
            self.assertEqual(s.public_address, "192.168.0.10")
            self.assertIsNone(s.library_dir)

    def test_fallback_reader_without_tomllib(self):
        from mother_station import config
        text = '# comment\nport = 8080  # inline\npublic_address = "192.168.0.10"\nlibrary_dir = ""\nname = \'été\'\n'
        self.assertEqual(config.parse_simple_toml(text),
                         {"port": 8080, "public_address": "192.168.0.10", "library_dir": "", "name": "été"})
        with self.assertRaises(ValueError):
            config.parse_simple_toml("port = [1, 2]")
        saved, config.tomllib = config.tomllib, None
        try:
            with tempfile.TemporaryDirectory() as d:
                cfg = Path(d) / "config.toml"
                cfg.write_text('port = 8081\npublic_address = "10.0.0.2"\n', encoding="utf-8")
                s = load_settings(cfg, env={})
                self.assertEqual((s.port, s.public_address), (8081, "10.0.0.2"))
        finally:
            config.tomllib = saved


class LegacyImportTest(unittest.TestCase):
    def test_import(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            with sqlite3.connect(folder / "mother.db") as c:
                c.execute("create table cookies (node text primary key, name text, first_seen text)")
                c.execute("create table events (date text, node text, feed_type text, signal text, value text, raw text)")
                c.execute("insert into cookies values ('1A2B3C4D', '1A2B3C4D', '2026-12-15T18:27:00')")
                c.execute("insert into events values ('2026-12-15T18:28:00', '1A2B3C4D', '5', '-60', '7113', '{}')")
            (folder / "applications.json").write_text(json.dumps({
                "1A2B3C4D": {"nom": "Frigo", "naissance": "active coconut", "app": "frigo", "couleur": "vert"},
                "_mother": {"nom": "Maman", "yeux": "0,0,255", "volume": 0, "nuit": True,
                            "reveils": [{"nom": "Lever", "actif": True, "heure": "07:00", "son": "wakeup", "jours": [0, 1]}]}}))
            store = Store(":memory:")
            report = import_legacy(folder, store)
            self.assertIn("1 events", report)
            cookie = store.cookie("1A2B3C4D")
            self.assertEqual((cookie["nickname"], cookie["color"]), ("Frigo", "green"))
            self.assertEqual(store.cookie_apps("1A2B3C4D"), ["fridge"])
            self.assertEqual(store.get("mother_look")["eyes"], "0,0,255")
            self.assertTrue(store.get("mother_look")["night"])
            self.assertEqual(store.get("alarms")[0]["time"], "07:00")
            self.assertIn("Already", import_legacy(folder, store))
            self.assertIn("0 events", import_legacy(folder, store, force=True))   # no duplicates
            store.close()

    def test_missing_folder_is_an_error(self):
        store = Store(":memory:")
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FileNotFoundError):
                import_legacy(d, store)
        self.assertIsNone(store.get("legacy_imported"))
        store.close()


if __name__ == "__main__":
    unittest.main()
