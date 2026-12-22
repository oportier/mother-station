"""End-to-end tests: a real station on a free port, a simulated Mother, and HTTP calls."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from mother_station import protocol as p
from mother_station.auth import write_password
from mother_station.config import Settings
from mother_station.server import Station
from mother_station.simulator import SimulatedMother

PASSWORD = "test password"


class StationTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        library = data / "library"
        (library / "sound").mkdir(parents=True)
        (library / "animation").mkdir(parents=True)
        (library / "sound" / "wakeup.wav").write_bytes(b"RIFF....WAVE")
        (library / "animation" / "idle.json").write_text("{}")
        write_password(data / "password", PASSWORD)
        self.settings = Settings(host="127.0.0.1", port=0, public_address="192.168.0.10", data_dir=data,
                                 library_dir=library, setup_network_prefix="10.99.")
        self.station = Station(self.settings)
        await self.station.start()
        self.port = self.station.server.sockets[0].getsockname()[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.cookie = None
        self.mothers = []

    async def asyncTearDown(self):
        for task in self.mothers:
            task.cancel()
        await self.station.stop()
        self.station.store.close()
        self.tmp.cleanup()

    async def start_mother(self, blank=False, serial="MO0004A3FF1234"):
        mother = SimulatedMother(serial, cookies=2, speed=50, blank=blank, seed=1)
        await mother.connect("127.0.0.1", self.port)
        self.mothers += [asyncio.create_task(mother.listen()), asyncio.create_task(mother.life())]
        await asyncio.wait_for(mother.ready.wait(), 5)
        return mother

    def _http(self, method, path, body=None, headers=None):
        req = urllib.request.Request(self.base + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        if self.cookie:
            req.add_header("Cookie", self.cookie)
        opener = urllib.request.build_opener(NoRedirect)
        try:
            with opener.open(req, timeout=5) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as err:
            return err.code, dict(err.headers), err.read()

    async def http(self, method, path, body=None, headers=None):
        return await asyncio.to_thread(self._http, method, path, body, headers)

    async def login(self):
        status, headers, _ = await self.http("POST", "/api/login", {"password": PASSWORD},
                                             {"X-Requested-With": "mother-station"})
        self.assertEqual(status, 200)
        self.cookie = headers["Set-Cookie"].split(";")[0]

    async def cmd(self, name, args=None):
        status, _, body = await self.http("POST", "/api/command", {"name": name, "args": args or {}},
                                          {"X-Requested-With": "mother-station"})
        return status, json.loads(body)

    async def test_profile_sweep(self):
        await self.login()
        await self.start_mother()
        status, body = await self.cmd("send_profile", {"node": "2b3c4d5e", "body": "97"})
        self.assertEqual((status, body["applied"]), (200, True))
        status, _ = await self.cmd("send_profile", {"node": "2B3C4D5E", "body": "300"})
        self.assertEqual(status, 400)
        status, body = await self.cmd("profile_sweep", {"node": "2B3C4D5E", "bodies": ["97,1", "99,1"], "interval": 5})
        self.assertEqual((status, body["sweep"]["bodies"]), (200, ["97,1", "99,1"]))
        status, _ = await self.cmd("profile_sweep", {"node": "2B3C4D5E", "interval": 5})
        self.assertEqual(status, 400, "one sweep at a time")
        await asyncio.sleep(0.3)
        status, body = await self.cmd("profile_sweep", {"stop": True})
        self.assertEqual(status, 200)
        await asyncio.sleep(0.1)
        self.assertIn("stopped", self.station.hub.sweep)
        sent = [json.loads(line) for line in (self.settings.data_dir / "profile-sweep.log").read_text().splitlines()]
        self.assertEqual([x["body"] for x in sent], ["97", "97,1"])
        out = [t["text"] for t in self.station.hub.traffic if t["dir"] == "out" and "profile" in t["text"]]
        self.assertIn('"body": "97,1"', out[-1])
        self.assertIn('"resource": "profile"', out[-1])

    async def test_custom_sound_library(self):
        import shutil, wave
        await self.login()
        await self.start_mother()
        sounds = self.settings.data_dir / "sounds"
        sounds.mkdir()
        with wave.open(str(sounds / "hello.wav"), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\0\0" * 1600)
        with wave.open(str(sounds / "stereo.wav"), "wb") as w:      # wrong format: ignored
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100); w.writeframes(b"\0\0\0\0" * 10)
        status, body = await self.cmd("sound_library", {})
        self.assertEqual((body["library"]["version"], body["available"]), (None, ["hello"]))
        status, body = await self.cmd("sound_library", {"publish": True})
        self.assertEqual((status, body["library"]), (200, {"version": 103, "custom": ["hello"], "synced": None}))
        await self.start_mother()          # she reconnects (the station closed her connection to update her)
        # the Mother asks again with her old version: the whole library is offered, hello included
        from mother_station import protocol as p
        session = p.Session()
        replies, _ = session.handle({"resource": "library/sound", "method": "get", "body": {"version": "102"}},
                                    state_message=dict, library_collection=lambda kind: self.station.hub._library_for(
                                        type("C", (), {"ws": type("W", (), {"remote_ip": "127.0.0.1",
                                            "writer": type("X", (), {"get_extra_info": lambda self, k: ("127.0.0.1", 80)})()})()})(), kind),
                                    library_version=self.station.hub._library_version)
        body = replies[0]["body"]
        self.assertEqual(body["version"], 103)
        self.assertEqual([x["id"] for x in body["collection"]][-1], "hello")
        self.assertEqual(len(body["collection"]), 2, "wakeup (the only original file here) + hello")
        status, lib = await self.cmd("sound_library", {})
        self.assertEqual((lib["synced"], lib["sync"]["done"], lib["sync"]["total"]), (False, 0, 2))
        self.assertEqual(self.station.hub.starting(), {"done": 0, "total": 2})
        status, body = await self.cmd("play_sound", {"sound": "wakeup"})
        self.assertEqual(status, 400, "no sound while the Mother downloads hers")
        for name in ("wakeup", "hello"):       # the Mother downloads her list, file by file
            status, _, _ = await self.http("GET", f"/library/sound/{name}.wav")
            self.assertEqual(status, 200)
        status, lib = await self.cmd("sound_library", {})
        self.assertEqual((lib["synced"], lib["sync"], lib["library"]["synced"]), (True, None, 103))
        self.assertIsNone(self.station.hub.starting())
        # once she has it, nothing more to fetch
        replies, _ = session.handle({"resource": "library/sound", "method": "get", "body": {"version": "103"}},
                                    state_message=dict, library_collection=lambda kind: 1 / 0,
                                    library_version=self.station.hub._library_version)
        self.assertEqual(replies[0]["body"]["collection"], [])
        status, _, data = await self.http("GET", "/library/sound/hello.wav")
        self.assertEqual((status, data[:4]), (200, b"RIFF"))
        status, body = await self.cmd("play_sound", {"sound": "hello"})
        self.assertEqual(status, 200)
        # removing it: a new version without hello
        status, body = await self.cmd("sound_library", {"publish": True, "remove": ["hello"]})
        self.assertEqual(body["library"], {"version": 104, "custom": [], "synced": 103})
        self.assertTrue((sounds / "removed" / "hello.wav").is_file())
        status, _, _ = await self.http("GET", "/library/sound/hello.wav")
        self.assertEqual(status, 404)

    async def test_record_and_delete_custom_sound(self):
        import base64, io, wave
        await self.login()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000); w.writeframes(b"\x10\x00" * 16000)
        data = base64.b64encode(buf.getvalue()).decode()
        status, body = await self.cmd("add_sound", {"id": "bjr_paul", "data": data})
        self.assertEqual((status, body["available"], body["pending"]), (200, ["bjr_paul"], True))
        self.assertEqual(body["seconds"]["bjr_paul"], 1.0)
        status, _, wav = await self.http("GET", "/library/sound/bjr_paul.wav")   # listen before sending
        self.assertEqual((status, wav[:4]), (200, b"RIFF"))
        for bad in ({"id": "wakeup", "data": data}, {"id": "Bonjour!", "data": data}, {"id": "x", "data": "not base64!"},
                    {"id": "bonjour_pauline", "data": data}):
            status, _ = await self.cmd("add_sound", bad)
            self.assertEqual(status, 400, bad["id"])
        stereo = io.BytesIO()
        with wave.open(stereo, "wb") as w:
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100); w.writeframes(b"\0" * 400)
        status, _ = await self.cmd("add_sound", {"id": "stereo", "data": base64.b64encode(stereo.getvalue()).decode()})
        self.assertEqual(status, 400, "not the Mother's format")
        status, body = await self.cmd("delete_sound", {"id": "bjr_paul"})
        self.assertEqual((status, body["available"], body["pending"]), (200, [], False))

    async def test_pages_require_login(self):
        status, headers, _ = await self.http("GET", "/")
        self.assertEqual((status, headers.get("Location")), (302, "/login"))
        status, _, _ = await self.http("GET", "/api/status")
        self.assertEqual(status, 401)
        status, _, _ = await self.http("POST", "/api/login", {"password": "nope"})
        self.assertEqual(status, 401)
        await self.login()
        status, _, body = await self.http("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"dashboard.js", body)
        status, headers, _ = await self.http("GET", "/board")
        self.assertEqual((status, headers.get("Location")), (302, "/"))

    async def test_post_needs_custom_header(self):
        await self.login()
        status, _, _ = await self.http("POST", "/api/command", {"name": "stop"})
        self.assertEqual(status, 403)

    async def test_mother_session_and_commands(self):
        await self.login()
        mother = await self.start_mother()
        state = next(m for m in mother.received if isinstance(m, dict) and m.get("resource") == "state")
        self.assertEqual(state["body"]["serverUrl"], "192.168.0.10")
        self.assertEqual(state["auth"], "MO0004A3FF1234")
        await asyncio.sleep(0.5)   # let cookie events arrive

        status, body = await self.cmd("set_eyes", {"color": "0,0,255"})
        self.assertEqual((status, body["applied"]), (200, True))
        status, body = await self.cmd("set_eyes", {"color": "blue"})
        self.assertEqual(status, 400)
        await self.cmd("set_night", {"on": True})
        await self.cmd("play_sound", {"sound": "duck"})
        status, _ = await self.cmd("play_sound", {"sound": "../../etc"})
        self.assertEqual(status, 400)
        await asyncio.sleep(0.2)
        anims = [m for m in mother.received if isinstance(m, dict) and m.get("resource") == "animation"]
        night = [a for a in anims if a["body"][0]["type"] == "light" and a["body"][0]["sequence"][0]["smile"] == p.OFF]
        self.assertTrue(night, "night mode sends a dark light animation")
        self.assertTrue(any(a["body"][0]["type"] == "sound" and a["body"][0]["sequence"][0]["soundId"] == "duck"
                            for a in anims))

        status, _, raw = await self.http("GET", "/api/status")
        data = json.loads(raw)
        self.assertTrue(data["mother"]["connected"])
        self.assertTrue(data["mother"]["look"]["night"])
        self.assertEqual(data["cookies"], [], "Cookies heard are not the station's until added")
        self.assertEqual(self.station.store.db.execute("select count(*) from events where node!=''").fetchone()[0], 0,
                         "nothing is kept about them")
        _, _, raw = await self.http("GET", "/api/cookies/nearby")
        nearby = json.loads(raw)["cookies"]
        self.assertEqual(sorted(c["node"] for c in nearby), sorted(c["node"] for c in mother.cookies))
        for c in nearby:
            status, _ = await self.cmd("adopt_cookie", {"node": c["node"]})
            self.assertEqual(status, 200)
        await asyncio.sleep(0.6)
        status, _, raw = await self.http("GET", "/api/status")
        data = json.loads(raw)
        self.assertEqual(len(data["cookies"]), 2)
        _, _, raw = await self.http("GET", "/api/cookies/nearby")
        self.assertEqual(json.loads(raw)["cookies"], [], "added: no longer among the Cookies nearby")
        node = data["cookies"][0]["node"]
        status, body = await self.cmd("set_cookie", {"node": node, "app": "fridge", "printed_name": "active coconut",
                                                     "color": "green"})
        self.assertEqual(status, 200)
        status, body = await self.cmd("set_app_cookies", {"app": "temperature", "cookies": [node]})
        self.assertEqual((status, body["cookies"]), (200, [node]))
        status, body = await self.cmd("set_app_cookies", {"app": "nope", "cookies": [node]})
        self.assertEqual(status, 400)
        status, body = await self.cmd("set_cookie", {"node": node, "apps": ["fridge", "door"]})
        self.assertEqual(status, 200)
        _, _, raw = await self.http("GET", "/api/apps")
        apps = {a["id"]: a for a in json.loads(raw)["apps"]}
        self.assertEqual((apps["fridge"]["cookies"], apps["temperature"]["cookies"]), ([node], []))
        self.assertIn("fridge_warm", apps["fridge"]["rules"])
        status, _ = await self.cmd("uninstall_app", {"app": "door"})
        _, _, raw = await self.http("GET", "/api/status")
        self.assertEqual(next(c for c in json.loads(raw)["cookies"] if c["node"] == node)["apps"], ["fridge"])
        installs = json.loads(raw)["installations"]     # the dashboard draws one tile per installation
        self.assertEqual([(i["app"], i["node"]) for i in installs], [("fridge", node)])
        # one installation per application and Cookie, with its own title and alert settings
        inst_id = installs[0]["id"]
        status, body = await self.cmd("add_installation", {"app": "fridge", "node": node})
        self.assertEqual(status, 400, "the fridge application is already on this Cookie")
        status, body = await self.cmd("add_installation", {"app": "temperature", "node": node, "title": "  Cuisine "})
        self.assertEqual((status, body["installation"]["title"]), (200, "Cuisine"))
        temp_id = body["installation"]["id"]
        status, body = await self.cmd("update_installation", {"id": inst_id, "title": "Frigo du bas",
            "alerts": {"fridge_warm": {"params": {"max_c": 6}, "channels": {"phone": False}}}})
        self.assertEqual(status, 200)
        status, body = await self.cmd("update_installation", {"id": inst_id, "alerts": {"intrusion": {"enabled": True}}})
        self.assertEqual(status, 400, "a rule of another application")
        _, _, raw = await self.http("GET", f"/api/installation?id={inst_id}")
        rules = {r["id"]: r for r in json.loads(raw)["rules"]}
        self.assertEqual((rules["fridge_warm"]["params"]["max_c"], rules["fridge_warm"]["channels"]["phone"]), (6, False))
        _, _, raw = await self.http("GET", "/api/alerts")
        data = json.loads(raw)
        self.assertNotIn("fridge_warm", [r["id"] for r in data["rules"]], "set per installation, not station-wide")
        self.assertEqual(len(data["installations"]), 2)
        status, _ = await self.cmd("delete_installation", {"id": temp_id})
        self.assertEqual(status, 200)
        _, _, raw = await self.http("GET", "/api/status")
        self.assertEqual([i["name"] for i in json.loads(raw)["installations"]], ["Frigo du bas"])
        status, _, raw = await self.http("GET", f"/api/history?node={node}&hours=24")
        self.assertTrue(json.loads(raw)["temperature"])

    async def test_alarms(self):
        await self.login()
        mother = await self.start_mother()
        status, body = await self.cmd("set_alarms", {"alarms": [
            {"label": "Lever", "enabled": True, "time": "07:30", "days": [0, 1, 2, 3, 4], "sound": "wakeup",
             "volume": 25}]})
        self.assertEqual(status, 200)
        self.assertEqual(body["alarms"][0]["volume"], 25)
        status, _ = await self.cmd("set_alarms", {"alarms": [{"time": "25:00"}]})
        self.assertEqual(status, 400)
        status, _ = await self.cmd("set_alarms", {"alarms": [{"time": "07:30", "volume": "loud"}]})
        self.assertEqual(status, 400)
        monday = dt.datetime(2026, 12, 14, 7, 30)
        self.assertTrue(await self.station.hub.check_alarms(monday))
        self.assertFalse(await self.station.hub.check_alarms(monday), "rings once per minute")
        self.assertFalse(await self.station.hub.check_alarms(dt.datetime(2026, 12, 19, 7, 30)), "not on Saturday")
        await asyncio.sleep(0.2)
        self.assertTrue(any(isinstance(m, dict) and m.get("resource") == "animation" and m["body"] != "stop"
                            and m["body"][0]["type"] == "sound" and m["body"][0]["repetition"] == 10
                            and m["body"][0]["sequence"][0]["soundLevel"] == 25
                            for m in mother.received))

    async def test_nickname_before_the_mother_connects(self):
        await self.login()
        status, body = await self.cmd("set_mother_name", {"nickname": "Capucine"})
        self.assertEqual((status, body["pending"]), (200, True))
        _, _, raw = await self.http("GET", "/api/status")
        self.assertEqual(json.loads(raw)["mother"]["name"], "Capucine", "name shown before she connects")
        await self.start_mother()
        _, _, raw = await self.http("GET", "/api/status")
        self.assertEqual(json.loads(raw)["mother"]["mothers"][0]["nickname"], "Capucine")

    async def test_one_mother_per_station(self):
        await self.login()
        _, _, raw = await self.http("GET", "/api/meta")
        self.assertIsNone(json.loads(raw)["mother"], "no Mother yet: the setup page is offered")
        await self.start_mother()
        _, _, raw = await self.http("GET", "/api/meta")
        self.assertEqual(json.loads(raw)["mother"]["serial"], "MO0004A3FF1234")

        intruder = SimulatedMother("MO0004A3000999", cookies=1, speed=50, seed=2)
        await intruder.connect("127.0.0.1", self.port)
        listening = asyncio.create_task(intruder.listen())
        await asyncio.sleep(0.5)
        self.assertFalse(intruder.ready.is_set(), "a second Mother is turned away")
        listening.cancel()
        _, _, raw = await self.http("GET", "/api/setup")
        data = json.loads(raw)
        self.assertEqual((data["installed"]["serial"], data["refused"]), ("MO0004A3FF1234", ["MO0004A3000999"]))
        _, _, raw = await self.http("GET", "/api/status")
        self.assertEqual(len(json.loads(raw)["mother"]["mothers"]), 1)

        status, _ = await self.cmd("forget_mother", {"serial": "MO0004A3000999"})
        self.assertEqual(status, 400)
        status, _ = await self.cmd("forget_mother", {"serial": "MO0004A3FF1234"})
        self.assertEqual(status, 200)
        _, _, raw = await self.http("GET", "/api/meta")
        self.assertIsNone(json.loads(raw)["mother"], "removed: another Mother can be installed")

    async def test_reconnection_closes_the_dead_connection(self):
        await self.start_mother()
        self.assertEqual(len(self.station.hub.connections), 1)
        await self.start_mother()     # same Mother again, the first link left half-open
        await asyncio.sleep(0.3)
        self.assertEqual(len(self.station.hub.connections), 1, "only her newest connection is kept")

    async def test_network_loss_is_a_plain_disconnection(self):
        from mother_station.websocket import WebSocket

        class Gone:
            async def readexactly(self, n):
                raise OSError(49, "Can't assign requested address")

        class Writer:
            def write(self, data): pass
            async def drain(self): raise OSError(49, "Can't assign requested address")
            def close(self): pass
            def get_extra_info(self, name, default=None): return ("192.168.0.9", 1234)

        await self.station.hub.serve_mother(WebSocket(Gone(), Writer()))   # no exception escapes
        self.assertEqual(self.station.hub.connections, [])

    async def test_blank_mother_library(self):
        mother = await self.start_mother(blank=True)
        libs = [m for m in mother.received if isinstance(m, dict) and str(m.get("resource", "")).startswith("library/")]
        sound = next(m for m in libs if m["resource"] == "library/sound")
        self.assertEqual(sound["body"]["collection"][0]["id"], "wakeup")
        url = sound["body"]["collection"][0]["url"]
        self.assertTrue(url.startswith("192.168.0.10:"))
        status, headers, body = await self.http("GET", "/library/sound/wakeup.wav")
        self.assertEqual((status, body), (200, b"RIFF....WAVE"))
        for bad in ("/library/sound/../password", "/library/sound/%2e%2e%2fpassword", "/static/../../server.py"):
            status, _, _ = await self.http("GET", bad)
            self.assertEqual(status, 404, bad)
        await self.login()
        _, _, raw = await self.http("GET", "/api/setup")
        entry = json.loads(raw)["mothers"][0]
        self.assertTrue(entry["blank"])
        self.assertIn("ready", entry["steps"])


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


if __name__ == "__main__":
    unittest.main()
