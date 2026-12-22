"""433 MHz radio sensors through an RFXCOM receiver: decoding, the receiver loop, and sensors as station objects."""

from __future__ import annotations

import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path

from mother_station import protocol as p
from mother_station import rfxcom
from mother_station.apps import app_fits, card
from mother_station.auth import write_password
from mother_station.config import Settings
from mother_station.hub import CommandError
from mother_station.server import Station

# Packets as the receiver sends them (length byte first). The values are the ones of 22/12/2026 at home.
BTHGN129 = bytes([0x0D, 0x54, 0x01, 0x07, 0x9E, 0x03, 0x00, 0xBB, 0x40, 0x02, 0x03, 0xE2, 0x00, 0x79])
THN132N = bytes([0x08, 0x50, 0x02, 0x11, 0xD0, 0x01, 0x00, 0xCD, 0x79])
STATUS = bytes.fromhex("0d 01 00 01 02 53 f8 00 00 27 00 01 02 1c".replace(" ", ""))
OWL = bytes([0x11, 0x5A, 0x02, 0x03, 0x12, 0x34, 0x00]) + (1234).to_bytes(4, "big") + (2236660).to_bytes(6, "big") + bytes([0x69])


class DecodeTest(unittest.TestCase):
    def test_weather_station(self):
        r = rfxcom.decode(BTHGN129[1:])
        self.assertEqual(r.node, "RF54019E03")
        self.assertEqual((r.temperature, r.humidity, r.pressure), (18.7, 64, 994))
        self.assertEqual((r.battery, r.signal), (9, 7))
        self.assertTrue(r.model.startswith("BTHGN129"))

    def test_thermometer_and_frost(self):
        r = rfxcom.decode(THN132N[1:])
        self.assertEqual((r.node, r.temperature, r.humidity), ("RF5002D001", 20.5, None))
        frost = bytearray(THN132N[1:])
        frost[5], frost[6] = 0x80, 0x19          # sign bit: -2.5 °C
        self.assertEqual(rfxcom.decode(bytes(frost)).temperature, -2.5)

    def test_energy(self):
        r = rfxcom.decode(OWL[1:])
        self.assertEqual((r.power, r.energy), (1234, 10000.0))
        self.assertEqual(r.kind, "energy")

    def test_other_packets(self):
        self.assertIsNone(rfxcom.decode(STATUS[1:]))
        self.assertIsNone(rfxcom.decode(bytes([0x50, 0x02])))

    def test_split_keeps_partial_packets(self):
        stream = STATUS + BTHGN129 + THN132N[:4]
        packets, rest = rfxcom.split_packets(stream)
        self.assertEqual(len(packets), 2)
        self.assertEqual(rest, THN132N[:4])
        packets, rest = rfxcom.split_packets(rest + THN132N[4:])
        self.assertEqual((len(packets), rest), (1, b""))


@unittest.skipUnless(hasattr(os, "openpty"), "needs a pseudo-terminal")
class ReceiverTest(unittest.IsolatedAsyncioTestCase):
    async def test_reads_a_serial_port(self):
        master, slave = os.openpty()
        got = []

        async def on_reading(r):
            got.append(r)

        receiver = rfxcom.Receiver(os.ttyname(slave), on_reading)
        task = asyncio.create_task(receiver.run())
        try:
            await asyncio.sleep(1.3)                 # reset pause
            os.write(master, STATUS + BTHGN129[:5])
            await asyncio.sleep(0.1)
            os.write(master, BTHGN129[5:] + THN132N)
            for _ in range(50):
                if len(got) == 2:
                    break
                await asyncio.sleep(0.05)
            self.assertEqual([r.node for r in got], ["RF54019E03", "RF5002D001"])
            self.assertTrue(receiver.status()["connected"])
            self.assertEqual(receiver.firmware, 248)
            raw = list(receiver.raw)
            self.assertEqual([x["text"] for x in raw if x["dir"] == "out"], ["reset", "get status", "start receiver"])
            self.assertTrue(raw[3]["text"].startswith("status: receiver 53, firmware 248"))
            self.assertEqual(raw[4]["hex"], BTHGN129.hex(" "))
            self.assertIn("18.7 °C 64 % 994 hPa", raw[4]["text"])
        finally:
            task.cancel()
            os.close(master)
            os.close(slave)


class ForecastTest(unittest.TestCase):
    def test_zambretti(self):
        from mother_station.apps import sea_level, zambretti
        self.assertEqual(round(sea_level(994, 0)), 994)
        self.assertEqual(round(sea_level(994, 450)), 1049)
        self.assertEqual(zambretti(1030, "steady"), "A")      # high and steady: settled fine
        self.assertEqual(zambretti(1000, "falling"), "U")     # low and falling: rain getting worse
        self.assertEqual(zambretti(1015, "rising"), "F")      # middle and rising: fairly fine, improving
        self.assertEqual(zambretti(950, "falling"), "X")      # clamped to the end of the scale
        self.assertEqual(rfxcom.decode(BTHGN129[1:]).forecast, 0)


class SensorObjectTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        data = Path(self.tmp.name)
        write_password(data / "password", "test password")
        settings = Settings(host="127.0.0.1", port=0, public_address="192.168.0.10", data_dir=data,
                            library_dir=data / "library", setup_network_prefix="10.99.")
        self.station = Station(settings)
        self.hub, self.store = self.station.hub, self.station.store

    async def asyncTearDown(self):
        self.store.close()
        self.tmp.cleanup()

    async def test_heard_then_added(self):
        reading = rfxcom.decode(BTHGN129[1:])
        await self.hub.on_rfx_reading(reading)
        nearby = self.hub.nearby_cookies()
        self.assertEqual(nearby[0]["node"], "RF54019E03")
        self.assertEqual(nearby[0]["values"], {"temperature": 18.7, "humidity": 64, "pressure": 994})
        self.assertEqual(self.store.events("RF54019E03", (p.Event.TEMPERATURE,)), [])   # nothing kept before adding

        await self.hub._cmd_adopt_cookie({"node": "RF54019E03"})
        self.assertEqual(self.store.cookie("RF54019E03")["printed_name"], "BTHGN129")
        await self.hub.on_rfx_reading(reading)
        await self.hub.on_rfx_reading(reading)          # too soon: not stored twice
        self.assertEqual(len(self.store.events("RF54019E03", (p.Event.PRESSURE,))), 1)

        await self.hub._cmd_set_cookie({"node": "RF54019E03", "apps": ["temperature", "humidity", "barometer"]})
        c = card(self.store, self.store.cookie("RF54019E03"), time.time())
        self.assertEqual((c["temperature"], c["humidity"], c["pressure"]), (18.7, 64, 994))
        self.assertEqual((c["mode"], c["probe"], c["online"], c["battery_low"]), ("probe", True, True, False))
        self.assertEqual([p[1] for p in c["chart_humidity"]], [64.0])
        self.assertEqual([p[1] for p in c["chart_pressure"]], [994.0])
        titles = {u["app"]: u["title"] for u in c["uses"]}
        self.assertEqual(titles["humidity"]["params"]["value"], 64)
        barometer = [u for u in c["uses"] if u["app"] == "barometer"][0]
        self.assertEqual((barometer["forecast"]["pressure"], barometer["forecast"]["learning"]), (994, True))
        self.assertTrue(titles["barometer"]["key"].startswith("zambretti."))

    async def test_apps_suit_the_object(self):
        self.assertTrue(app_fits("temperature", "RF5002D001"))
        self.assertFalse(app_fits("door", "RF5002D001"))
        self.assertFalse(app_fits("barometer", "4D5E6F70"))
        self.assertFalse(app_fits("barometer", "RF5002D001"))     # a thermometer sends no pressure
        self.assertFalse(app_fits("humidity", "RF5002D001"))
        self.assertTrue(app_fits("barometer", "RF54019E03"))
        self.assertFalse(app_fits("temperature", "RF5A021234"))
        self.assertTrue(app_fits("electricity", "RF5A021234"))
        await self.hub.on_rfx_reading(rfxcom.decode(THN132N[1:]))
        await self.hub._cmd_adopt_cookie({"node": "RF5002D001"})
        with self.assertRaises(CommandError):
            await self.hub._cmd_set_cookie({"node": "RF5002D001", "apps": ["door"]})
        with self.assertRaises(CommandError):
            await self.hub._cmd_add_installation({"app": "walk", "node": "RF5002D001"})

    async def test_barometer_trend_and_energy(self):
        node = "RF54019E03"
        self.store.adopt_cookie(node, "BTHGN129")
        now = time.time()
        for hours, hpa in ((3.2, 1001), (2, 999), (0.01, 996)):
            self.store.add_event(node, p.Event.PRESSURE, str(hpa), "7", ts=now - hours * 3600)
        await self.hub._cmd_add_installation({"app": "barometer", "node": node, "params": {"altitude": 400, "city": "Annecy"}})
        use = card(self.store, self.store.cookie(node), now)["uses"][0]
        self.assertEqual(use["details"][0], {"key": "barometer.trend_falling", "params": {"delta": 5}})
        fc = use["forecast"]
        self.assertEqual((fc["state"], fc["sea_level"], fc["altitude"], fc["storm"]), ("falling", 1045, 400, False))
        self.assertEqual((fc["letter"], fc["weather"]), ("B", "sunny"))   # high pressure: still fine despite the fall
        self.assertEqual(self.store.installations(app="barometer")[0]["settings"]["params"]["city"], "Annecy")

        # a fast fall of 7 hPa in 3 h: storm, and the alert opens
        self.store.add_event(node, p.Event.PRESSURE, "994", "7", ts=now)
        fc = card(self.store, self.store.cookie(node), now + 1)["uses"][0]["forecast"]
        self.assertEqual((fc["storm"], fc["weather"]), (True, "storm"))
        await self.hub.alerts.evaluate(now + 1)
        rows = self.store.db.execute("select rule, node from alerts where ended is null").fetchall()
        self.assertIn(("storm_likely", node), [tuple(r) for r in rows])

        from mother_station.apps import energy_since
        owl = "RF5A021234"
        for minutes, wh in ((50, 10000), (40, 10300), (30, 0), (20, 200)):     # batteries changed in between
            self.store.add_event(owl, p.Event.ENERGY, str(wh), "6", ts=now - minutes * 60)
        self.assertEqual(energy_since(self.store, owl, now - 3600), 500)


if __name__ == "__main__":
    unittest.main()
