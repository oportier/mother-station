"""Alert rules: detection, states, settings and delivery to the Mother."""

from __future__ import annotations

import datetime as dt
import time
import unittest

from mother_station import protocol as p
from mother_station.alerts import Alerts
from mother_station.store import Store


class FakeHub:
    def __init__(self):
        self.connected = True
        self.look = {"eyes": "0,255,0", "volume": 30, "mouth": None, "night": False}
        self.sent = []
        self.custom_sounds = []

    def all_sounds(self):
        return list(p.SOUNDS) + list(self.custom_sounds)

    async def broadcast(self, build):
        self.sent.append(build("MO1"))
        return True

    async def apply_light(self):
        self.sent.append("restore")


def at(hour, minute=0, day=16):
    return dt.datetime(2026, 12, day, hour, minute).timestamp()


class AlertsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.hub = FakeHub()
        self.alerts = Alerts(self.store, self.hub, "fr")
        self.phone = []

        async def fake_phone(text, severity="info"):
            self.phone.append((text, severity))
            return True
        self.alerts.send_phone = fake_phone

    def tearDown(self):
        self.store.close()

    async def move(self, node, ts):
        self.store.add_event(node, p.Event.MOVE, "20,2,1000", ts=ts)
        await self.alerts.on_event(p.Event(node, p.Event.MOVE, "20,2,1000"), now=ts)

    def rules(self):
        return [a["rule"] for a in self.alerts.listing(at(23, 59))["history"]]

    async def test_fridge_opening_winks_once_per_gesture(self):
        self.store.update_cookie("F1", app="fridge", nickname="Frigo")
        await self.move("F1", at(12))
        await self.move("F1", at(12) + 5)        # same gesture
        await self.move("F1", at(12) + 120)      # a new opening
        self.assertEqual(self.rules().count("fridge_opened"), 2)
        animations = [m for m in self.hub.sent if isinstance(m, dict) and m["resource"] == "animation"]
        self.assertEqual(len(animations), 2, "eye animation, no sound by default")
        self.assertEqual(animations[0]["body"][0]["sequence"][-1]["leftEye"], "0,255,0", "ends on the normal eyes")
        self.assertEqual(self.phone, [])

    async def test_night_snack_only_at_night(self):
        self.store.update_cookie("F1", app="fridge")
        await self.move("F1", at(14))
        await self.move("F1", at(23, 30))
        self.assertEqual(self.rules().count("night_snack"), 1)

    async def test_night_mode_keeps_the_mother_quiet(self):
        self.store.update_cookie("F1", app="fridge")
        self.hub.look["night"] = True
        await self.move("F1", at(12))
        self.assertEqual(self.hub.sent, [])
        self.store.update_cookie("I1", app="intrusion")
        await self.move("I1", at(12, 5))
        self.assertTrue(self.hub.sent, "intrusion still shows on the Mother at night")
        self.assertFalse([m for m in self.hub.sent if isinstance(m, dict) and m["body"][0]["type"] == "sound"],
                         "but silently")

    async def test_fridge_warm_starts_and_ends(self):
        self.store.update_cookie("F1", app="fridge")
        for i in range(6):   # 10 °C (5000 = 50 °F) every 3 minutes
            self.store.add_event("F1", p.Event.TEMPERATURE, "5000", ts=at(10) + i * 180)
        await self.alerts.evaluate(now=at(10, 16))
        listing = self.alerts.listing(at(10, 16))
        self.assertEqual([a["rule"] for a in listing["banner"]], ["fridge_warm"])
        self.assertIn("10,0 °C", self.phone[0][0])
        self.assertEqual(self.phone[0][1], "alert")
        await self.alerts.evaluate(now=at(10, 17))
        self.assertEqual(len(self.phone), 1, "no repeat while active")
        self.store.add_event("F1", p.Event.TEMPERATURE, "3900", ts=at(10, 20))   # back to 3.9 °C
        await self.alerts.evaluate(now=at(10, 36))
        self.assertEqual(self.alerts.listing(at(10, 36))["banner"], [], "ended alerts leave the banner")

    async def test_battery_and_silent_cookie(self):
        self.store.add_event("B1", p.Event.BATTERY, "2500", ts=at(1))
        await self.alerts.evaluate(now=at(8))
        rules = sorted(a["rule"] for a in self.alerts.listing(at(8))["banner"])
        self.assertEqual(rules, ["battery_low", "cookie_silent"])
        self.assertEqual(self.phone, [], "dashboard and browser only by default")
        feed = self.alerts.feed(0)
        self.assertEqual(len(feed), 2, "both go to the browser")

    async def test_medication_missed(self):
        self.store.update_cookie("M1", app="medication")
        await self.alerts.evaluate(now=at(9, 20))
        self.assertEqual(self.alerts.listing(at(9, 20))["banner"], [], "not before 9:30")
        await self.alerts.evaluate(now=at(9, 31))
        self.assertEqual([a["rule"] for a in self.alerts.listing(at(9, 31))["banner"]], ["medication_missed"])
        await self.move("M1", at(9, 40))
        await self.alerts.evaluate(now=at(9, 41))
        self.assertEqual(self.alerts.listing(at(9, 41))["banner"], [])

    async def test_settings_and_ack(self):
        with self.assertRaises(ValueError):
            self.alerts.set_rule("battery_low", params={"volts": "abc"})
        with self.assertRaises(ValueError):
            self.alerts.set_rule("nope")
        s = self.alerts.set_rule("battery_low", params={"volts": 3.0}, channels={"phone": True})
        self.assertEqual((s["params"]["volts"], s["channels"]["phone"]), (3.0, True))
        self.assertFalse(self.alerts.set_rule("fridge_open_long", enabled=True)["enabled"], "not available yet")
        self.store.add_event("B1", p.Event.BATTERY, "2900", ts=at(10))
        await self.alerts.evaluate(now=at(10, 1))
        banner = self.alerts.listing(at(10, 1))["banner"]
        self.assertEqual(len(banner), 1)
        self.alerts.ack(banner[0]["id"])
        self.assertEqual(self.alerts.listing(at(10, 2))["banner"], [])
        with self.assertRaises(ValueError):
            self.alerts.set_phone("ftp://x", "topic")
        with self.assertRaises(ValueError):
            self.alerts.set_phone("https://ntfy.sh", "bad topic!")
        self.assertEqual(self.alerts.set_phone("https://ntfy.sh/", "maison-42")["server"], "https://ntfy.sh")

    async def test_welcome_home(self):
        self.store.update_cookie("K1", app="presence", nickname="Clés")
        self.store.add_event("K1", p.Event.PRESENCE, "1", ts=at(8))
        self.store.add_event("K1", p.Event.PRESENCE, "1", ts=at(18))
        await self.alerts.on_event(p.Event("K1", p.Event.PRESENCE, "1"), now=at(18))
        self.assertEqual(self.rules(), ["welcome_home"])
        self.assertEqual(self.alerts.listing(at(23, 59))["history"][0]["text"], "Clés est de retour à la maison")
        with self.assertRaises(ValueError):
            self.alerts.set_rule("welcome_home", params={"place": "moon"})
        self.alerts.set_rule("welcome_home", params={"place": "other", "place_name": "  l'atelier  "})
        self.store.add_event("K1", p.Event.PRESENCE, "1", ts=at(20))
        await self.alerts.on_event(p.Event("K1", p.Event.PRESENCE, "1"), now=at(20))
        self.assertEqual(self.alerts.listing(at(23, 59))["history"][0]["text"], "Clés est de retour à l'atelier")
        self.alerts.set_rule("welcome_home", params={"place": "office"})
        self.assertEqual(self.alerts.text("welcome_home", "Léa", {"place": "office"}), "Léa est de retour au bureau")


    async def test_door_opened_while_nobody_is_home(self):
        from mother_station.apps import door_week, someone_home
        self.store.update_cookie("D1", nickname="Porte d'entrée")
        self.store.add_installation("door", "D1")
        await self.move("D1", at(9))
        self.assertIsNone(someone_home(self.store, at(9)), "no Presence App: unknown")
        self.assertNotIn("door_while_away", self.rules(), "unknown is not away")

        self.store.update_cookie("K1", nickname="Paul")
        self.store.add_installation("presence", "K1")
        for minute in range(0, 120):              # the key ring is home from 10:00 to 11:59
            self.store.add_event("K1", p.Event.PRESENCE, "2", ts=at(10) + minute * 60)
        await self.move("D1", at(10, 30))         # someone home: a plain opening
        await self.move("D1", at(14))             # nobody home
        self.assertEqual(self.rules().count("door_while_away"), 1)

        week = door_week(self.store, "D1", at(15))
        self.assertTrue(week["presence"])
        self.assertEqual([(o["at"], o["away"]) for o in week["openings"]],
                         [(round(at(9)), True), (round(at(10, 30)), False), (round(at(14)), True)])
        self.assertEqual(week["home"], [[round(at(10)), round(at(11, 59))]])
        self.assertEqual(week["days"][0], round(at(0)))

    async def test_walk_steps_week_and_goal(self):
        from mother_station.apps import card, clean_params, walk_week
        self.assertEqual(clean_params("walk", {"goal": "abc", "factor": 9}), {"goal": 10000, "factor": 2.0, "step_m": 0.73})
        self.store.update_cookie("B1", nickname="Paul")
        inst_id = self.store.add_installation("walk", "B1", settings={"params": clean_params("walk", {"goal": 500, "factor": 2.0})})

        async def summary(value, ts):
            self.store.add_event("B1", p.Event.MOVE, value, ts=ts)
            await self.alerts.on_event(p.Event("B1", p.Event.MOVE, value), now=ts)
        await summary("101,300,60", at(10))
        await summary("85,300,50", at(11))
        self.assertNotIn("walk_goal", self.rules())
        await summary("34,300,25", at(12))          # 220 strides x 2 = 440 steps: not yet
        self.assertNotIn("walk_goal", self.rules())
        await summary("31,300,20", at(12, 30))      # 251 x 2 = 502: goal crossed
        await summary("40,300,30", at(13))
        self.assertEqual(self.rules().count("walk_goal"), 1, "once a day")
        await summary("30,2,1246", at(14))          # a movement of an object Cookie is not a summary

        week = walk_week(self.store, self.store.installation(inst_id), at(20))
        today = week["days"][-1]
        self.assertEqual((today["steps"], today["minutes"], today["km"]), (582, 3, 0.42))
        self.assertEqual((week["total"]["reached"], week["goal"]), (1, 500))
        self.assertEqual(dt.datetime.fromtimestamp(week["from"]).weekday(), 0, "weeks start on Monday")
        use = card(self.store, self.store.cookie("B1"), at(20))["uses"][0]
        self.assertEqual((use["status"], use["title"]["key"]), ("ok", "walk.reached"))

    def test_presence_tile_follows_the_place(self):
        from mother_station.apps import card
        self.store.update_cookie("K1", nickname="Paul")
        inst_id = self.store.add_installation("presence", "K1")
        self.store.add_event("K1", p.Event.PRESENCE, "1", ts=time.time() - 30)
        title = lambda: card(self.store, self.store.cookie("K1"), time.time())["uses"][0]["title"]
        self.assertEqual(title()["key"], "presence.home")
        settings = self.store.installation(inst_id)["settings"]
        settings["alerts"] = {"welcome_home": {"params": {"place": "office"}}}
        self.store.update_installation(inst_id, settings=settings)
        self.assertEqual(title()["key"], "presence.at_office")
        settings["alerts"] = {"welcome_home": {"params": {"place": "other", "place_name": " l'atelier "}}}
        self.store.update_installation(inst_id, settings=settings)
        self.assertEqual((title()["key"], title()["params"]["place"]), ("presence.at_other", "l'atelier"))
        self.store.add_event("K1", p.Event.PRESENCE, "1", ts=time.time() - 3600)
        self.store.db.execute("delete from events where node='K1' and ts > ?", (time.time() - 60,))
        self.assertEqual(title()["key"], "presence.not_other")

    async def test_coffee_detection_stock_and_refill(self):
        from mother_station.apps import card, clean_params, coffee_stock, coffees
        self.store.update_cookie("C1", nickname="Machine à café")
        inst_id = self.store.add_installation("coffee", "C1", settings={"params": clean_params("coffee", {"water_cups": 2})})
        self.store.update_installation(inst_id, settings={**self.store.installation(inst_id)["settings"]})
        self.store.db.execute("update installations set created=? where id=?", (at(16), inst_id))

        async def move(value, ts):
            self.store.add_event("C1", p.Event.MOVE, value, ts=ts)
            await self.alerts.on_event(p.Event("C1", p.Event.MOVE, value), now=ts)
        # measured on 18/12 (Cookie on a bean machine): switching on and the rinse, then a coffee
        for second, value in ((0, "359,20,1615"), (64, "250,13,1488"), (146, "280,20,1610"), (288, "377,20,1159"),
                              (294, "151,8,1155"), (2, "98,6,1932")):
            await move(value, at(16, 34) + second)
        self.assertEqual(coffees(self.store, "C1", at(16)), [], "switching on is not a coffee")
        for second, value in ((44, "307,15,1172"), (65, "311,20,1173"), (76, "348,20,1154"), (86, "308,20,1154"),
                              (96, "329,20,1192"), (103, "156,10,1099")):
            await move(value, at(16, 41) + second)
        self.assertEqual(coffees(self.store, "C1", at(16)), [at(16, 41) + 44])
        self.assertEqual(self.rules().count("coffee_made"), 1, "announced once")
        self.assertNotIn("coffee_water", self.rules())

        for second in (0, 12, 24, 36, 48):           # a second coffee, ten minutes later
            await move("320,20,1200", at(16, 52) + second)
        stock = coffee_stock(self.store, self.store.installation(inst_id), at(17))
        self.assertEqual((stock["water"]["used"], stock["water"]["left"], stock["beans"]["left"]), (2, 0, 13))
        self.assertEqual(self.rules().count("coffee_made"), 2)
        self.assertIn("coffee_water", self.rules(), "the tank holds 2 coffees")
        use = card(self.store, self.store.cookie("C1"), at(17))["uses"][0]
        self.assertEqual((use["status"], use["title"]["key"]), ("warning", "coffee.water_empty"))

        from mother_station.hub import Hub
        fake = type("H", (), {"store": self.store, "alerts": self.alerts, "_installation": Hub._installation})()
        await Hub._cmd_coffee_refill(fake, {"id": inst_id, "what": "water"})
        self.assertEqual(coffee_stock(self.store, self.store.installation(inst_id), time.time())["water"]["used"], 0)
        open_alerts = [a for a in self.alerts.listing(time.time())["history"] if a["rule"] == "coffee_water"]
        self.assertTrue(all(a["ended"] for a in open_alerts), "filled: the alert ends")

    async def test_settings_per_installation(self):
        """Two fridges, two thresholds: each installation has its own alert settings."""
        self.store.update_cookie("F1", app="fridge", nickname="Frigo")
        self.store.update_cookie("F2", app="fridge", nickname="Cave")
        cave = self.store.find_installation("fridge", "F2")
        self.store.update_installation(cave["id"], title="Cave à vin")
        self.alerts.set_installation_rule(cave["id"], "fridge_warm", params={"max_c": 14})
        now = at(12)
        for node in ("F1", "F2"):
            for minutes in (20, 10, 1):                 # 10 °C for 20 minutes
                self.store.add_event(node, p.Event.TEMPERATURE, "5000", ts=now - minutes * 60)
        await self.alerts.evaluate(now)
        warm = [a for a in self.alerts.listing(now)["history"] if a["rule"] == "fridge_warm"]
        self.assertEqual([a["node"] for a in warm], ["F1"], "10 °C is fine in the wine cellar (14 °C)")
        with self.assertRaises(ValueError):
            self.alerts.set_installation_rule(cave["id"], "intrusion", enabled=True)
        self.assertEqual(self.alerts.effective("fridge_warm", "F1")["params"]["max_c"], 8)
        # the alert carries the installation's title
        self.alerts.set_installation_rule(cave["id"], "fridge_warm", params={"max_c": 8})
        await self.alerts.evaluate(now + 60)
        texts = [t for t, _ in self.phone]
        self.assertIn("Cave à vin : il fait 10,0 °C dans le frigo", texts)

    async def test_sound_per_alert(self):
        self.store.update_cookie("F1", app="fridge")
        inst = self.store.find_installation("fridge", "F1")
        self.assertEqual(self.alerts.effective("fridge_opened", "F1")["sound"], "fridge")
        self.alerts.set_installation_rule(inst["id"], "fridge_opened", params={"sound": True}, sound="duck")
        with self.assertRaises(ValueError):
            self.alerts.set_installation_rule(inst["id"], "fridge_opened", sound="nope")
        await self.move("F1", at(12))
        sounds = [m for m in self.hub.sent if isinstance(m, dict) and m["body"][0]["type"] == "sound"]
        self.assertIn("duck", str(sounds), "the Mother plays the chosen sound")
        self.assertEqual(self.alerts.listing(at(13))["history"][0]["sound"], "duck", "and the browser gets it")

    async def test_custom_sound_per_alert(self):
        self.hub.custom_sounds.append("bjr_paul")
        self.store.update_cookie("P1", app="presence", nickname="Paul")
        inst = self.store.find_installation("presence", "P1")
        self.alerts.set_installation_rule(inst["id"], "welcome_home", sound="bjr_paul")
        self.assertEqual(self.alerts.effective("welcome_home", "P1")["sound"], "bjr_paul")
        self.store.add_event("P1", p.Event.PRESENCE, "1", ts=at(10))
        await self.alerts.on_event(p.Event("P1", p.Event.PRESENCE, "1"), now=at(12))
        sounds = [m for m in self.hub.sent if isinstance(m, dict) and m["body"][0]["type"] == "sound"]
        self.assertIn("bjr_paul", str(sounds), "the Mother plays the custom sound")
        self.assertEqual(self.alerts.listing(at(13))["history"][0]["sound"], "bjr_paul")
        # removed custom sound falls back to the rule's default
        self.hub.custom_sounds.clear()
        self.assertEqual(self.alerts.effective("welcome_home", "P1")["sound"], "presencein")
        with self.assertRaises(ValueError):
            self.alerts.set_installation_rule(inst["id"], "welcome_home", sound="bjr_paul")

    async def test_nose_touch_stops_alarm_and_alert(self):
        from mother_station.hub import Hub
        stopped = []

        async def fake_broadcast(build):
            msg = build("MO1")
            stopped.append(msg)
            return True

        async def fake_apply_light():
            stopped.append("light")

        hub = Hub.__new__(Hub)
        hub.alarm_ringing = False
        hub._alert_until = 0.0
        hub._touch_stopped_at = 0.0
        hub._relight_handle = None
        hub.broadcast = fake_broadcast
        hub.apply_light = fake_apply_light

        # Nothing active: nose touch does nothing
        await hub._on_mother_touch(p.Event("", p.Event.MOTHER, "200"))
        self.assertEqual(stopped, [])

        # Ringing alarm: first touch stops it, burst touch is debounced
        hub.alarm_ringing = True
        await hub._on_mother_touch(p.Event("", p.Event.MOTHER, "427"))
        await hub._on_mother_touch(p.Event("", p.Event.MOTHER, "277"))
        self.assertFalse(hub.alarm_ringing)
        self.assertEqual(len([m for m in stopped if isinstance(m, dict) and m.get("body") == "stop"]), 1)
        self.assertEqual(stopped[-1], "light")

        # Active alert animation/sound (no alarm): also stopped
        stopped.clear()
        hub._touch_stopped_at = 0.0
        hub.note_alert(10.0)
        await hub._on_mother_touch(p.Event("", p.Event.MOTHER, "151"))
        self.assertEqual(hub._alert_until, 0.0)
        self.assertEqual(len([m for m in stopped if isinstance(m, dict) and m.get("body") == "stop"]), 1)

    async def test_alarm_volume_per_alarm(self):
        from mother_station.hub import CommandError, Hub
        sent = []

        async def fake_broadcast(build):
            sent.append(build("MO1"))
            return True

        hub = Hub.__new__(Hub)
        hub.store = self.store
        hub.alarm_ringing = False
        hub.all_sounds = lambda: list(p.SOUNDS)
        hub.broadcast = fake_broadcast

        # Save alarms with explicit volume, clamped volume, and default (Mother's volume = 30)
        res = await Hub._cmd_set_alarms(hub, {"alarms": [
            {"label": "Doux", "enabled": True, "time": "07:00", "days": [0], "sound": "wakeup", "volume": 20},
            {"label": "Défaut", "enabled": True, "time": "08:00", "days": [0], "sound": "wakeup"},
            {"label": "Plafond", "enabled": True, "time": "09:00", "days": [0], "sound": "wakeup", "volume": 150},
        ]})
        self.assertEqual([a["volume"] for a in res["alarms"]], [20, 30, 100])
        with self.assertRaises(CommandError):
            await Hub._cmd_set_alarms(hub, {"alarms": [{"time": "07:00", "volume": "loud"}]})

        await hub.ring("wakeup", volume=20)
        sound_msgs = [m for m in sent if m["body"][0]["type"] == "sound"]
        self.assertEqual(sound_msgs[-1]["body"][0]["sequence"][0]["soundLevel"], 20)
        await hub.ring("wakeup")
        sound_msgs = [m for m in sent if m["body"][0]["type"] == "sound"]
        self.assertEqual(sound_msgs[-1]["body"][0]["sequence"][0]["soundLevel"], 30)


if __name__ == "__main__":
    unittest.main()
