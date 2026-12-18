"""Exercise generated Stellaris scripts without Archipelago or a game install."""

import re
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.check_coherence import CLIENT, load_apworld_modules

sys.path.insert(0, str(CLIENT))
with patch("tech_scanner.find_game_dir", return_value=None):
    from slot_generator import event_id_for, generate_mod_files


class SlotGeneratorTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(sys.modules):
            _, _, locations = load_apworld_modules()
        cls.slots = {
            data.code: dict(location_id=data.code, location_name=name,
                            item_name="Test item", location_type=data.location_type)
            for name, data in locations.ALL_LOCATIONS.items()
        }

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.mod = Path(tmp.name)
        self.icons = self.mod / "gfx/interface/icons/technologies"
        self.icons.mkdir(parents=True)
        (self.icons / "ap_slot_tech.dds").write_bytes(b"icon")

    def files(self):
        return {p.relative_to(self.mod): p.read_bytes()
                for p in self.mod.rglob("*") if p.is_file()}

    def read(self, path):
        return (self.mod / path).read_text(encoding="utf-8-sig")

    def test_all_techs_and_save_keys(self):
        blocked = generate_mod_files(list(self.slots.values()), self.mod)
        self.assertEqual(len(blocked), 598)
        techs = sorted(k for k, s in self.slots.items() if s["location_type"] == "tech")
        self.assertEqual(len(techs), 629)

        events = self.read("events/ap_dynamic_events.txt")
        effects = self.read("common/scripted_effects/ap_dynamic_effects.txt")
        research = self.read("common/technology/ap_dynamic_techs.txt")
        loc = self.read("localisation/english/ap_dynamic_l_english.yml")
        self.assertIn("namespace = ap_slot_check\n", events)
        self.assertIn("    id = ap_slot.1\n", events)
        ids = re.findall(r"^    id = ap_slot_check\.(\d+)$", events, re.M)
        calls = re.findall(r"^\tcountry_event = \{ id = ap_slot_check\.(\d+) \}$",
                           effects, re.M)
        self.assertEqual(ids, calls)
        self.assertEqual(ids, [str(k - 7_472_000 + 1) for k in techs])
        self.assertEqual(len(set(ids)), len(techs))
        self.assertTrue(all(1 <= int(i) <= 9999 for i in ids))

        for k, suffix in zip(techs, ids):
            check = f'log = "AP_CHECK|{k}|{self.slots[k]["location_name"]}"'
            self.assertIn(f"ap_slot_{k} = {{\n", research)
            self.assertIn(f"has_technology = ap_slot_{k}\n", events)
            self.assertIn(f"has_country_flag = ap_slot_{k}_sent", events)
            self.assertIn(check, events)
            self.assertIn(f"ap_on_research_ap_slot_{k} = {{\n"
                          f"\tset_country_flag = ap_slot_{k}_sent\n"
                          f"\t{check}\n"
                          f"\tcountry_event = {{ id = ap_slot_check.{suffix} }}", effects)
            self.assertIn(f"title = ap_slot_check.{k}.name\n", events)
            for key in ("name", "desc", "a"):
                self.assertIn(f" ap_slot_check.{k}.{key}:0 ", loc)

    def test_reconnect_deduplicates_and_subsets_keep_ids(self):
        low, high = self.slots[7472030], self.slots[7481597]
        generate_mod_files([low, high], self.mod)
        expected = self.files()
        generate_mod_files([high, low, high], self.mod)
        self.assertEqual(self.files(), expected)
        for slot, suffix in ((low, 31), (high, 9598)):
            generate_mod_files([slot], self.mod)
            self.assertIn(f"    id = ap_slot_check.{suffix}\n",
                          self.read("events/ap_dynamic_events.txt"))
        self.assertFalse((self.icons / "ap_slot_7472030.dds").exists())
        self.assertTrue((self.icons / "ap_slot_7481597.dds").exists())

    def test_capacity_error_leaves_previous_generation_intact(self):
        self.assertEqual(event_id_for(7472000), "ap_slot_check.1")
        self.assertEqual(event_id_for(7481998), "ap_slot_check.9999")
        generate_mod_files([self.slots[7472030]], self.mod)
        before = self.files()
        for bad in (7471999, 7481999, "unknown", 7472030.5, None):
            with self.subTest(bad=bad), self.assertLogs("StellarisClient", "ERROR"):
                slots = [self.slots[7481597], dict(self.slots[7472030], location_id=bad)]
                self.assertIsNone(generate_mod_files(slots, self.mod))
                self.assertEqual(self.files(), before)
