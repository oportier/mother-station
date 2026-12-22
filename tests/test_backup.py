"""Configuration backup: export, check, restore."""

from __future__ import annotations

import json
import unittest

from mother_station import backup
from mother_station.store import Store


def sample_store() -> Store:
    store = Store(":memory:")
    store.mother_seen("MO1", "1.0", "192.168.0.9")
    store.update_mother("MO1", "Rose")
    store.update_cookie("A1", nickname="Cuisine", printed_name="hello world", color="yellow")
    store.update_cookie("B2", nickname="Frigo", color="blue", paused=True)
    store.add_installation("temperature", "A1", "Cuisine")
    inst = store.add_installation("fridge", "B2")
    store.update_installation(inst, settings={"alerts": {"fridge_warm": {"params": {"max_c": 6}}}})
    store.put("alarms", [{"time": "07:00", "days": [0, 1], "sound": "wakeup", "enabled": True}])
    store.put("mother_look", {"eyes": "255,140,0", "night": True})
    store.add_event("A1", 5, "7000")
    return store


class BackupTest(unittest.TestCase):
    def test_round_trip_keeps_configuration_and_events(self):
        source = sample_store()
        document = json.loads(json.dumps(backup.export_config(source)))
        self.assertEqual(document["format"], "mother-station-backup")
        self.assertEqual(backup.summary(document)["installations"], 2)

        target = Store(":memory:")
        target.update_cookie("A1", nickname="old")
        target.add_installation("door", "A1")
        target.add_event("A1", 5, "6000")
        result = backup.restore_config(target, document)
        self.assertEqual(result, {"mothers": 1, "cookies": 2, "installations": 2})
        self.assertEqual(target.mothers()[0]["nickname"], "Rose")
        self.assertEqual(target.cookie("A1")["nickname"], "Cuisine")
        self.assertTrue(target.cookie("B2")["paused"])
        self.assertEqual([(i["app"], i["node"], i["title"]) for i in target.installations()],
                         [("temperature", "A1", "Cuisine"), ("fridge", "B2", "")])
        self.assertEqual(target.find_installation("fridge", "B2")["settings"]["alerts"]["fridge_warm"]["params"]["max_c"], 6)
        self.assertEqual(target.get("alarms")[0]["time"], "07:00")
        self.assertEqual(len(target.events("A1", (5,))), 1, "events are not touched")

    def test_invalid_documents_change_nothing(self):
        target = sample_store()
        before = backup.export_config(target)
        for bad in (None, {}, {"format": "other"}, {"format": "mother-station-backup", "version": 99},
                    {"format": "mother-station-backup", "version": 1, "cookies": [{"node": "../x"}]},
                    {"format": "mother-station-backup", "version": 1, "cookies": "nope"}):
            with self.assertRaises(backup.BackupError):
                backup.restore_config(target, bad)
        after = backup.export_config(target)
        before.pop("created"), after.pop("created")
        self.assertEqual(before, after)

    def test_unknown_apps_and_cookies_are_skipped(self):
        document = backup.export_config(sample_store())
        document["installations"] += [{"app": "teleport", "node": "A1"}, {"app": "door", "node": "ZZ9"}]
        target = Store(":memory:")
        self.assertEqual(backup.restore_config(target, document)["installations"], 2)


if __name__ == "__main__":
    unittest.main()
