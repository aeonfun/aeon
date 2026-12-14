#!/usr/bin/env python3
"""scripts/lib/names.py resolves old (Aeon) and new (Diel Cloud) names the same way
as names.sh and apps/dashboard/lib/names.ts: env override, legacy aeon.yml wins
while present, diel-cloud.yml when alone, a warning when both exist."""

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "lib"))
import names  # noqa: E402


class NamesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def touch(self, rel, body="x\n"):
        p = Path(self.root, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body)

    def j(self, rel):
        return os.path.join(self.root, rel)

    def test_config_env_override(self):
        self.touch("aeon.yml")
        env = {"DIELCLOUD_CONFIG": "x.yml", "AEON_YML": "y.yml"}
        self.assertEqual(names.config_path(self.root, env), self.j("x.yml"))
        self.assertEqual(names.config_path(self.root, {"AEON_YML_PATH": "/abs/z.yml"}), "/abs/z.yml")
        self.assertEqual(names.config_path(self.root, {"AEON_YML": "y.yml"}), self.j("y.yml"))

    def test_config_legacy_wins_and_both_warn(self):
        self.touch("aeon.yml")
        self.assertEqual(names.config_path(self.root, {}), self.j("aeon.yml"))
        self.assertIsNone(names.config_warning(self.root))
        self.touch("diel-cloud.yml")
        self.assertEqual(names.config_path(self.root, {}), self.j("aeon.yml"))
        self.assertTrue(names.both_configs(self.root))
        self.assertIn("both aeon.yml and diel-cloud.yml exist", names.config_warning(self.root))

    def test_config_new_when_alone(self):
        self.assertEqual(names.config_path(self.root, {}), self.j("diel-cloud.yml"))
        self.touch("diel-cloud.yml")
        self.assertEqual(names.config_path(self.root, {}), self.j("diel-cloud.yml"))

    def test_db_state_branches_env(self):
        self.assertEqual(names.db_path(self.root, {}), self.j("diel-cloud.db"))
        self.touch("aeon.db")
        self.assertEqual(names.db_path(self.root, {}), self.j("aeon.db"))
        self.assertEqual(names.update_state_read_path(self.root), self.j(names.UPDATE_STATE_NEW))
        self.touch(names.UPDATE_STATE_LEGACY, "{}")
        self.assertEqual(names.update_state_read_path(self.root), self.j(names.UPDATE_STATE_LEGACY))
        self.touch(names.UPDATE_STATE_NEW, "{}")
        self.assertEqual(names.update_state_read_path(self.root), self.j(names.UPDATE_STATE_NEW))
        self.assertTrue(names.is_update_branch("aeon-update/sync-abc1234"))
        self.assertTrue(names.is_update_sync_branch("diel-cloud-update/sync-abc1234"))
        self.assertFalse(names.is_update_sync_branch("diel-cloud-update/migrate-names"))
        self.assertFalse(names.is_update_branch("main"))
        self.assertEqual(names.env("MODEL", environ={"DIELCLOUD_MODEL": "a", "AEON_MODEL": "b"}), "a")
        self.assertEqual(names.env("MODEL", environ={"DIELCLOUD_MODEL": "", "AEON_MODEL": "b"}), "b")
        self.assertEqual(names.env("MODEL", "d", environ={}), "d")

    def test_aliases(self):
        on_disk = json.loads((ROOT / "scripts/lib/skill-aliases.json").read_text())["aliases"]
        self.assertEqual(on_disk, {"aeon-update": "diel-cloud-update", "aeon-doctor": "diel-cloud-doctor",
                                   "weekly-aeoncard": "weekly-card"})
        self.assertEqual(names.load_aliases(self.root), on_disk, "falls back to the copy next to names.py")
        self.touch("skills/aeon-update/SKILL.md")
        self.assertEqual(names.skill_name("aeon-update", self.root), "aeon-update")
        self.touch("skills/diel-cloud-update/SKILL.md")
        self.assertEqual(names.skill_name("aeon-update", self.root), "diel-cloud-update")
        self.touch("skills/aeon-doctor/SKILL.md")
        self.assertEqual(names.skill_name("diel-cloud-doctor", self.root), "aeon-doctor")
        self.assertEqual(names.skill_name("other", self.root), "other")
        self.assertEqual(names.legacy_skill_name("weekly-card"), "weekly-aeoncard")


if __name__ == "__main__":
    unittest.main()
