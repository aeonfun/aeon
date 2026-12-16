#!/usr/bin/env python3
"""diel_cloud_update.py plans and applies an upstream sync without the model scripting it.

Builds a real upstream repo (BASELINE + HEAD commits) and an instance cloned
from BASELINE with operator edits, then runs `plan` and `apply` against the
local upstream (DIELCLOUD_UPDATE_UPSTREAM_GIT) with no eyebrow binary, so the
lock fail-safe path runs.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "diel_cloud_update.py"
LINES = "".join(f"line {i}\n" for i in range(1, 11))
OLD_STATE = "memory/topics/aeon-update-state.json"
NEW_STATE = "memory/topics/diel-cloud-update-state.json"


def lock(*entries):
    return {"version": 1, "artifacts": [
        {"discoveredFrom": f"skills/{slug}/SKILL.md", "name": slug, "capabilities": caps, "findings": findings}
        for slug, caps, findings in entries
    ]}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.env = {
            **os.environ,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_SYSTEM": os.devnull,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
            "DIELCLOUD_UPDATE_WORK": str(self.root / "work"),
            "DIELCLOUD_UPDATE_EYEBROW_BIN": "none",
        }
        self.up = self.root / "upstream"
        self.inst = self.root / "instance"
        self.env["DIELCLOUD_UPDATE_UPSTREAM_GIT"] = str(self.up)

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, cwd, *args):
        return subprocess.run(["git", *args], cwd=cwd, env=self.env, text=True, capture_output=True, check=True).stdout.strip()

    def write(self, base, files):
        for path, body in files.items():
            p = base / path
            if body is None:
                if p.exists():
                    p.unlink()
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body if isinstance(body, str) else json.dumps(body, indent=2) + "\n")

    def tool(self, *args):
        p = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=self.inst, env=self.env, text=True, capture_output=True)
        out = json.loads(p.stdout) if p.stdout.strip() else None
        return p.returncode, out, p.stderr


class DielCloudUpdateTest(Fixture):
    def build(self):
        base_files = {
            "scripts/a.sh": "a1\n",
            "scripts/b.sh": LINES,
            "scripts/c.sh": LINES,
            "scripts/old.sh": "old\n",
            "scripts/edited-old.sh": "old\n",
            "scripts/resolved.sh": "r1\n",
            "scripts/still.sh": "s1\n",
            "docs/x.md": "moved\n",
            "skills/retired/SKILL.md": "retired\n",
            "skills/custom/SKILL.md": LINES,
            "aeon.yml": "skills:\n  retired: { enabled: true }\n",
            "catalog/skill-packs.json": {"packs": [{"repo": "a/one"}]},
            "catalog/skill-icons.json": {"version": 1, "icons": {"custom": "<path d='c'/>"}},
            "eyebrowlock.json": lock(("custom", {}, [{"line": 3}])),
        }
        self.git(self.root, "init", "-q", "-b", "main", str(self.up))
        self.write(self.up, base_files)
        os.chmod(self.up / "scripts/a.sh", 0o755)
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "base")
        self.base = self.git(self.up, "rev-parse", "HEAD")

        self.git(self.root, "clone", "-q", str(self.up), str(self.inst))
        self.write(self.inst, {
            "scripts/b.sh": LINES.replace("line 2\n", "line 2 operator\n"),
            "scripts/c.sh": LINES.replace("line 3\n", "line 3 operator\n"),
            "scripts/edited-old.sh": "old operator\n",
            "scripts/collide.sh": "mine\n",
            "scripts/still.sh": "s1 operator\n",
            "skills/custom/SKILL.md": LINES.replace("line 1\n", "line 1 operator\n"),
            "aeon.yml": "skills:\n  retired: { enabled: true }\n  mine: { enabled: true }\n",
            "memory/topics/aeon-update-state.json": {
                "baseline_sha": self.base, "upstream": "acme/aeon", "keep": "me",
                "pending_conflicts": [
                    {"path": "scripts/resolved.sh", "reason": "operator-customized"},
                    {"path": "scripts/still.sh", "reason": "operator-customized"},
                ],
            },
        })
        self.git(self.inst, "add", "-A")
        self.git(self.inst, "commit", "-qm", "operator edits")

        head_files = {
            "scripts/a.sh": "a2\n",
            "scripts/b.sh": LINES.replace("line 9\n", "line 9 upstream\n"),
            "scripts/c.sh": LINES.replace("line 3\n", "line 3 upstream\n"),
            "scripts/old.sh": None,
            "scripts/edited-old.sh": None,
            "scripts/resolved.sh": "r1\n",
            "scripts/still.sh": "s2\n",
            "scripts/new.sh": "new\n",
            "scripts/collide.sh": "theirs\n",
            "docs/x.md": None,
            "docs/y.md": "moved\n",
            "skills/retired/SKILL.md": None,
            "skills/custom/SKILL.md": LINES.replace("line 9\n", "line 9 upstream\n"),
            "skills/fresh/SKILL.md": "fresh <b>\n",
            "skills/fresh/helper.md": "helper\n",
            "conf/bad.json": "{not json\n",
            "aeon.yml": "skills:\n  retired: { enabled: false }\n  fresh: { enabled: false }\n",
            "catalog/skill-packs.json": {"packs": [{"repo": "a/one"}, {"repo": "b/two"}]},
            "catalog/skill-icons.json": {"version": 1, "icons": {"custom": "<path d='c'/>", "fresh": "<path d='f'/>"}},
            "eyebrowlock.json": lock(("custom", {}, [{"line": 3}]), ("fresh", {"network": ["x.dev"]}, [])),
        }
        self.write(self.up, head_files)
        os.chmod(self.up / "scripts/new.sh", 0o755)
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "upstream work")
        self.git(self.up, "commit", "-q", "--allow-empty", "-m", "second")
        self.head = self.git(self.up, "rev-parse", "HEAD")
        # the instance's frozen pack registry predates the baseline copy
        self.write(self.inst, {"catalog/skill-packs.json": {"packs": []}})
        self.git(self.inst, "commit", "-qam", "frozen registry")

    def test_plan_then_apply(self):
        self.build()
        rc, plan, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", self.base, "--head", self.head)
        self.assertEqual(rc, 0, err)
        self.assertEqual(plan["status"], "DIELCLOUD_UPDATE_PLANNED")
        self.assertEqual(plan["ahead"], 2)
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "", "plan must not touch the repo")
        clean = plan["clean"]
        self.assertEqual(sorted(clean["CLEAN-ADD"]), ["conf/bad.json", "docs/y.md", "scripts/new.sh",
                                                      "skills/fresh/SKILL.md", "skills/fresh/helper.md"])
        self.assertEqual(sorted(clean["CLEAN-UPDATE"]), ["catalog/skill-packs.json", "scripts/a.sh"])
        self.assertEqual(sorted(clean["CLEAN-MERGE"]), ["scripts/b.sh", "skills/custom/SKILL.md"])
        self.assertEqual(sorted(clean["CLEAN-DELETE"]), ["docs/x.md", "scripts/old.sh"])
        reasons = {c["path"]: c["reason"] for c in plan["conflicts"]}
        self.assertEqual(reasons, {
            "scripts/c.sh": "operator-customized",
            "scripts/edited-old.sh": "removed-upstream-local-edited",
            "scripts/collide.sh": "local-collision",
            "scripts/still.sh": "operator-customized",
            "skills/retired/SKILL.md": "enabled-skill-removed-upstream",
        })
        c = next(x for x in plan["conflicts"] if x["path"] == "scripts/c.sh")
        self.assertIn("+line 3 upstream", Path(c["diff"]).read_text())
        self.assertEqual(len(c["upstream_commits"]), 1)
        self.assertIn("aeon.yml", [o["path"] for o in plan["operator"]])
        self.assertNotIn("eyebrowlock.json", json.dumps(plan["clean"]))

        rc, out, err = self.tool("apply")
        self.assertEqual(rc, 2, "apply must refuse to run on main")
        self.git(self.inst, "checkout", "-qb", f"diel-cloud-update/sync-{self.head[:7]}")
        rc, res, err = self.tool("apply")
        self.assertEqual(rc, 0, err)
        self.assertEqual(res["status"], "DIELCLOUD_UPDATE_APPLIED")
        f = lambda p: (self.inst / p).read_text()  # noqa: E731
        self.assertEqual(f("scripts/a.sh"), "a2\n")
        self.assertTrue(os.access(self.inst / "scripts/a.sh", os.X_OK))
        self.assertTrue(os.access(self.inst / "scripts/new.sh", os.X_OK))
        self.assertIn("line 2 operator", f("scripts/b.sh"))
        self.assertIn("line 9 upstream", f("scripts/b.sh"))
        self.assertEqual(f("scripts/c.sh"), LINES.replace("line 3\n", "line 3 operator\n"))
        self.assertFalse((self.inst / "scripts/old.sh").exists())
        self.assertFalse((self.inst / "docs/x.md").exists())
        self.assertEqual(f("docs/y.md"), "moved\n")
        self.assertTrue((self.inst / "skills/retired/SKILL.md").exists())
        self.assertEqual(f("aeon.yml"), "skills:\n  retired: { enabled: true }\n  mine: { enabled: true }\n")
        self.assertFalse((self.inst / "conf/bad.json").exists())
        self.assertEqual(json.loads(f("catalog/skill-packs.json"))["packs"][1]["repo"], "b/two")

        # eyebrow unavailable: the untouched new skill carries upstream's lock entry and
        # glyph; the operator-customized skill with findings is held back
        self.assertEqual(res["eyebrow_carried"], ["fresh"])
        self.assertEqual(res["eyebrow_held"], ["custom"])
        self.assertEqual(f("skills/custom/SKILL.md"), LINES.replace("line 1\n", "line 1 operator\n"))
        lk = f("eyebrowlock.json")
        self.assertIn('"x.dev"', lk)
        self.assertEqual(json.loads(lk)["artifacts"][1]["discoveredFrom"], "skills/fresh/SKILL.md")
        self.assertEqual(json.loads(f("catalog/skill-icons.json"))["icons"]["fresh"], "<path d='f'/>")
        self.assertEqual(res["glyphs_carried"], ["fresh"])

        reasons = {c["path"]: c["reason"] for c in res["conflicts"]}
        self.assertEqual(reasons["skills/custom/SKILL.md"], "needs-eyebrowlock-scan")
        self.assertEqual(reasons["conf/bad.json"], "parse-failed")
        state = json.loads(f(NEW_STATE))
        self.assertEqual(state["baseline_sha"], self.head)
        self.assertEqual(state["keep"], "me")
        self.assertIsNone(state["last_pr"])
        self.assertEqual(state["applied"], {"added": 4, "updated": 2, "merged": 1, "deleted": 2})
        pending = {p["path"] for p in state["pending_conflicts"]}
        self.assertIn("scripts/still.sh", pending)
        self.assertNotIn("scripts/resolved.sh", pending)
        self.assertIn("skills/custom/SKILL.md", pending)
        self.assertIn("skills/retired/SKILL.md", pending)
        self.assertIn("D  scripts/old.sh", self.git(self.inst, "status", "--porcelain"))

    def test_stale_copy_takes_head(self):
        """A copy byte-identical to an older upstream version is stale, not customized.

        Before: stale.sh went through a 3-way merge against BASELINE, which kept the
        lines it lacked out (a silent revert of v2), and held.sh, untouched upstream
        in range, stayed in pending_conflicts on every run.
        """
        v1 = LINES
        v2 = LINES.replace("line 2\n", "line 2 v2\n")
        v3 = v2.replace("line 9\n", "line 9 v3\n")
        self.git(self.root, "init", "-q", "-b", "main", str(self.up))
        self.write(self.up, {"scripts/stale.sh": v1, "scripts/held.sh": v1, "scripts/mine.sh": v1, "aeon.yml": "skills:\n"})
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "v1")
        self.write(self.up, {"scripts/stale.sh": v2, "scripts/held.sh": v2, "scripts/mine.sh": v2})
        self.git(self.up, "commit", "-qam", "v2")
        base = self.git(self.up, "rev-parse", "HEAD")
        self.git(self.root, "clone", "-q", str(self.up), str(self.inst))
        self.write(self.up, {"scripts/stale.sh": v3, "scripts/new.sh": "new\n"})
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "v3")
        head = self.git(self.up, "rev-parse", "HEAD")
        mine = v1.replace("line 5\n", "line 5 operator\n")
        self.write(self.inst, {
            "scripts/stale.sh": v1, "scripts/held.sh": v1, "scripts/mine.sh": mine,
            "memory/topics/aeon-update-state.json": {"baseline_sha": base, "pending_conflicts": [
                {"path": "scripts/held.sh", "reason": "operator-customized"},
                {"path": "scripts/mine.sh", "reason": "operator-customized"},
            ]},
        })
        self.git(self.inst, "add", "-A")
        self.git(self.inst, "commit", "-qm", "old copies")

        rc, plan, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", base, "--head", head)
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(plan["clean"]["CLEAN-UPDATE"]), ["scripts/held.sh", "scripts/stale.sh"])
        self.assertEqual(sorted(plan["stale_copies"]), ["scripts/held.sh", "scripts/stale.sh"])
        self.assertNotIn("CLEAN-MERGE", plan["clean"])
        self.assertEqual([p["path"] for p in plan["pending_conflicts"]], ["scripts/mine.sh"])

        self.git(self.inst, "checkout", "-qb", f"diel-cloud-update/sync-{head[:7]}")
        rc, res, err = self.tool("apply")
        self.assertEqual(rc, 0, err)
        self.assertEqual(res["status"], "DIELCLOUD_UPDATE_APPLIED")
        self.assertEqual(sorted(res["stale_copies"]), ["scripts/held.sh", "scripts/stale.sh"])
        f = lambda p: (self.inst / p).read_text()  # noqa: E731
        self.assertEqual(f("scripts/stale.sh"), v3, "the v2 line must not be reverted")
        self.assertEqual(f("scripts/held.sh"), v2)
        self.assertEqual(f("scripts/mine.sh"), mine, "a real customization is never overwritten")
        state = json.loads(f(NEW_STATE))
        self.assertEqual([p["path"] for p in state["pending_conflicts"]], ["scripts/mine.sh"])
        self.assertEqual(state["applied"], {"added": 1, "updated": 2, "merged": 0, "deleted": 0})

    def test_keep_local(self):
        """Paths on the instance's keep_local list are never conflicts again.

        Before: rewritten docs and files the instance deleted on purpose were CONFLICT
        on every sync and pending_conflicts only grew (aeon-agent 14, miroshark-aeon
        25), burying the workflow and harness drift that needs a human.
        """
        cust = lambda s: LINES.replace("line 4\n", f"line 4 {s}\n")  # noqa: E731
        paths = ["CHANGELOG.md", "AGENTS.md", "docs/setup.md", "docs/deep/guide.md",
                 "scripts/gone.sh", "harness-adapter/harnesses.json", "skills/dropped/SKILL.md"]
        self.git(self.root, "init", "-q", "-b", "main", str(self.up))
        self.write(self.up, {**{p: LINES for p in paths}, "aeon.yml": "skills:\n"})
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "base")
        base = self.git(self.up, "rev-parse", "HEAD")
        self.git(self.root, "clone", "-q", str(self.up), str(self.inst))
        self.write(self.up, {p: cust("upstream") for p in paths})
        self.git(self.up, "commit", "-qam", "upstream edits")
        head = self.git(self.up, "rev-parse", "HEAD")
        self.write(self.inst, {
            **{p: cust("operator") for p in paths},
            "scripts/gone.sh": None, "skills/dropped/SKILL.md": None,
            "memory/topics/aeon-update-state.json": {
                "baseline_sha": base,
                "keep_local": ["CHANGELOG.md", "docs/**", "scripts/gone.sh", "skills/dropped/", 7, ""],
                "pending_conflicts": [
                    {"path": "CHANGELOG.md", "reason": "operator-customized"},
                    {"path": "scripts/gone.sh", "reason": "deleted-locally"},
                    {"path": "docs/old.md", "reason": "deleted-locally"},
                ],
            },
        })
        self.git(self.inst, "add", "-A")
        self.git(self.inst, "commit", "-qm", "instance docs + deletions")

        rc, plan, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", base, "--head", head)
        self.assertEqual(rc, 0, err)
        self.assertEqual(sorted(plan["kept_local"]), ["CHANGELOG.md", "docs/deep/guide.md", "docs/setup.md",
                                                      "scripts/gone.sh", "skills/dropped/SKILL.md"])
        # workflow/harness drift first, instance docs last
        self.assertEqual([c["path"] for c in plan["conflicts"]], ["harness-adapter/harnesses.json", "AGENTS.md"])
        self.assertEqual([p["path"] for p in plan["pending_conflicts"]], ["harness-adapter/harnesses.json", "AGENTS.md"])
        self.assertNotIn("KEEP-LOCAL", plan["clean"])

        self.git(self.inst, "checkout", "-qb", f"diel-cloud-update/sync-{head[:7]}")
        rc, res, err = self.tool("apply")
        self.assertEqual(rc, 0, err)
        self.assertEqual(res["status"], "DIELCLOUD_UPDATE_MANUAL_ONLY")
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "", "kept paths are never written")
        self.assertFalse((self.inst / "scripts/gone.sh").exists())

        # in sync: a kept path is dropped from the carried list too
        rc, out, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", head, "--head", head)
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_IN_SYNC"), err)
        self.assertEqual(out["pending_conflicts"], [])

    def test_carried_deleted_locally_refreshed(self):
        """A held deleted-locally path that is back in the tree is a local edit now.

        Before: diel-cloud-aeon flagged its tracked AGENTS.md as deleted locally on
        every in-sync run for months (feedback #608).
        """
        self.build()
        self.write(self.inst, {"memory/topics/aeon-update-state.json": {
            "baseline_sha": self.base, "upstream": "acme/aeon",
            "pending_conflicts": [{"path": "scripts/still.sh", "reason": "deleted-locally"}]}})
        rc, out, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", self.head, "--head", self.head)
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_IN_SYNC"), err)
        self.assertEqual(out["pending_conflicts"], [{"path": "scripts/still.sh", "reason": "operator-customized"}])

    def test_in_sync_and_unreachable(self):
        self.build()
        rc, out, _ = self.tool("plan", "--upstream", "acme/aeon", "--baseline", self.head, "--head", self.head)
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_IN_SYNC"))
        # resolved.sh now matches HEAD, still.sh does not
        self.assertEqual([p["path"] for p in out["pending_conflicts"]], ["scripts/still.sh"])
        rc, out, _ = self.tool("plan", "--upstream", "acme/aeon", "--baseline", "deadbeef", "--head", self.head)
        self.assertEqual((rc, out["status"]), (3, "DIELCLOUD_UPDATE_BASELINE_UNREACHABLE"))
        rc, out, _ = self.tool("plan", "--upstream", "acme/aeon", "--baseline", "x;y", "--head", self.head)
        self.assertEqual(rc, 2)

    # --- Diel Cloud bridge -----------------------------------------------------

    def small(self, base_files, head_files, inst_files=None):
        """Upstream BASELINE -> HEAD and an instance cloned at BASELINE."""
        self.git(self.root, "init", "-q", "-b", "main", str(self.up))
        self.write(self.up, base_files)
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "base")
        base = self.git(self.up, "rev-parse", "HEAD")
        self.git(self.root, "clone", "-q", str(self.up), str(self.inst))
        if inst_files:
            self.write(self.inst, inst_files)
            self.git(self.inst, "add", "-A")
            self.git(self.inst, "commit", "-qm", "instance")
        self.write(self.up, head_files)
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "head")
        return base, self.git(self.up, "rev-parse", "HEAD")

    def test_bridge_new_names_operator_and_owned(self):
        """Upstream's diel-cloud.yml and diel-cloud.db are OPERATOR (surfaced, never
        dropped next to the instance's aeon.yml); .claude/skills/diel-cloud/ is OWNED
        and added like .claude/skills/aeon/, other .claude/ paths stay operator."""
        base, head = self.small(
            {"aeon.yml": "skills:\n", ".claude/skills/aeon/SKILL.md": "a\n", "scripts/x.sh": "x\n"},
            {"diel-cloud.yml": "skills:\n  up: { enabled: true }\n", "diel-cloud.db": "db\n",
             ".claude/skills/diel-cloud/SKILL.md": "dc\n", ".claude/skills/aeon/SKILL.md": "a2\n",
             ".claude/settings.json": "{}\n"},
            {"aeon.yml": "skills:\n  mine: { enabled: true }\n"},
        )
        rc, plan, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", base, "--head", head)
        self.assertEqual(rc, 0, err)
        self.assertEqual(plan["status"], "DIELCLOUD_UPDATE_PLANNED")
        self.assertEqual(sorted(o["path"] for o in plan["operator"]),
                         [".claude/settings.json", "diel-cloud.db", "diel-cloud.yml"])
        self.assertEqual(plan["clean"]["CLEAN-ADD"], [".claude/skills/diel-cloud/SKILL.md"])
        self.assertEqual(plan["clean"]["CLEAN-UPDATE"], [".claude/skills/aeon/SKILL.md"])
        self.assertEqual(plan["workflow_scope"], "not-needed")
        self.git(self.inst, "checkout", "-qb", f"diel-cloud-update/sync-{head[:7]}")
        rc, res, err = self.tool("apply")
        self.assertEqual((rc, res["status"]), (0, "DIELCLOUD_UPDATE_APPLIED"), err)
        self.assertFalse((self.inst / "diel-cloud.yml").exists(), "never written next to aeon.yml")
        self.assertFalse((self.inst / "diel-cloud.db").exists())
        self.assertFalse((self.inst / ".claude/settings.json").exists())
        self.assertEqual((self.inst / ".claude/skills/diel-cloud/SKILL.md").read_text(), "dc\n")

    def test_bridge_state_moves_to_new_path(self):
        """State is read from the legacy path when the new one is missing, written to
        the new path, and the legacy file is git rm'd in the same branch."""
        base, head = self.small({"aeon.yml": "skills:\n", "scripts/x.sh": "x\n"}, {"scripts/x.sh": "x2\n"})
        self.write(self.inst, {OLD_STATE: {"baseline_sha": base, "keep": "me", "pending_conflicts": []}})
        self.git(self.inst, "add", "-A")
        self.git(self.inst, "commit", "-qm", "legacy state")
        rc, plan, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", base, "--head", head)
        self.assertEqual(rc, 0, err)
        self.git(self.inst, "checkout", "-qb", f"diel-cloud-update/sync-{head[:7]}")
        rc, res, err = self.tool("apply")
        self.assertEqual((rc, res["status"]), (0, "DIELCLOUD_UPDATE_APPLIED"), err)
        state = json.loads((self.inst / NEW_STATE).read_text())
        self.assertEqual((state["baseline_sha"], state["keep"]), (head, "me"))
        self.assertFalse((self.inst / OLD_STATE).exists())
        self.assertIn(f"D  {OLD_STATE}", self.git(self.inst, "status", "--porcelain"))
        # the next plan reads the new path (in sync from the new baseline)
        self.git(self.inst, "add", "-A")
        self.git(self.inst, "commit", "-qm", "sync")
        rc, out, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", head, "--head", head)
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_IN_SYNC"), err)
        # new path wins when both exist
        self.write(self.inst, {OLD_STATE: {"baseline_sha": "stale", "pending_conflicts": [
            {"path": "scripts/x.sh", "reason": "operator-customized"}]}})
        rc, out, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", head, "--head", head)
        self.assertEqual(out["pending_conflicts"], [], "the legacy file is ignored once the new one exists")

    def test_bridge_apply_on_both_prefixes(self):
        """apply runs on aeon-update/sync-* and diel-cloud-update/sync-*, nowhere else."""
        base, head = self.small({"aeon.yml": "skills:\n", "scripts/x.sh": "x\n"}, {"scripts/x.sh": "x2\n"})
        for branch in (f"diel-cloud-update/sync-{head[:7]}", f"aeon-update/sync-{head[:7]}"):
            self.git(self.inst, "checkout", "-q", "-f", "main")
            self.git(self.inst, "clean", "-qfd")
            rc, plan, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", base, "--head", head)
            self.assertEqual(rc, 0, err)
            self.git(self.inst, "checkout", "-qb", branch)
            rc, res, err = self.tool("apply")
            self.assertEqual((rc, res["status"]), (0, "DIELCLOUD_UPDATE_APPLIED"), f"{branch}: {err}")
            self.assertEqual((self.inst / "scripts/x.sh").read_text(), "x2\n")
        self.git(self.inst, "checkout", "-q", "-f", "main")
        self.git(self.inst, "checkout", "-qb", "feature/other")
        rc, out, _ = self.tool("apply")
        self.assertEqual((rc, out["status"]), (2, "DIELCLOUD_UPDATE_ERROR"))

    def test_bridge_workflow_scope_preflight(self):
        """A plan that writes .github/workflows/ with a token lacking the workflow
        scope returns NEEDS_WORKFLOW_SCOPE and writes nothing (no plan to apply)."""
        base, head = self.small(
            {"aeon.yml": "skills:\n", ".github/workflows/run.yml": "name: a\n", "scripts/x.sh": "x\n"},
            {".github/workflows/run.yml": "name: b\n", "scripts/x.sh": "x2\n"},
        )
        self.env["AEON_UPDATE_TOKEN_SCOPES"] = "repo, read:org"
        rc, out, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", base, "--head", head)
        self.assertEqual(rc, 0, err)
        self.assertEqual(out["status"], "DIELCLOUD_UPDATE_NEEDS_WORKFLOW_SCOPE")
        self.assertEqual(out["workflow_paths"], [".github/workflows/run.yml"])
        self.assertIn("workflow", out["fix"])
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "")
        self.assertFalse((self.root / "work" / "plan.json").exists())
        self.git(self.inst, "checkout", "-qb", f"diel-cloud-update/sync-{head[:7]}")
        rc, out, _ = self.tool("apply")
        self.assertEqual((rc, out["status"]), (2, "DIELCLOUD_UPDATE_ERROR"), "nothing to apply")
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "")
        # the new env prefix is read first; the scope present, or no header, plans normally
        for scopes, want in (("repo, workflow", "ok"), ("none", "unknown")):
            self.env["DIELCLOUD_UPDATE_TOKEN_SCOPES"] = scopes
            rc, out, err = self.tool("plan", "--upstream", "acme/aeon", "--baseline", base, "--head", head)
            self.assertEqual((rc, out["status"], out["workflow_scope"]), (0, "DIELCLOUD_UPDATE_PLANNED", want), err)
            self.assertIn(".github/workflows/run.yml", out["clean"]["CLEAN-UPDATE"])


# --- migrate (fork_migration M5) -------------------------------------------------

SHIM = "# diel-cloud: legacy dispatch shim\nname: Aeon (legacy dispatch name)\non:\n  workflow_dispatch:\njobs:\n  run:\n    uses: ./.github/workflows/diel-cloud.yml\n    secrets: inherit\n"


def runner(name, **edits):
    lines = [f"name: {name}", "on:", "  workflow_dispatch:", "  issues:", "jobs:", "  run:", "    runs-on: ubuntu-24.04", "    steps:"]
    for i in range(1, 9):
        lines += [f"      - name: step{i}", f"        run: echo {edits.get(f's{i}', f'step {i}')}"]
    return "\n".join(lines) + "\n"


OLD_RUNNER = runner("Aeon · Skill Runner")
NEW_RUNNER = runner("Diel Cloud · Skill Runner", s2="step 2 upstream")
OLD_CONFIG = ("# my config\nskills:\n  aeon-update: { enabled: true, schedule: \"0 11 * * 1\" } # weekly sync\n"
              "  aeon-doctor: { enabled: false }\n  weekly-aeoncard: { enabled: true }\n  digest: { enabled: true }\n"
              "reactive:\n  aeon-doctor:\n    trigger:\n      - { on: aeon-update, when: \"last_status = success\" }\n"
              "chains:\n  weekly:\n    steps:\n      - { parallel: [aeon-doctor, digest] }\n"
              "      - { skill: weekly-aeoncard, consume: [aeon-doctor, \"digest\"] } # aeon-update stays in comments\n"
              "      - skill: aeon-update\n"
              "model: claude-sonnet-5-5\n")
NEW_CONFIG = ("# my config\nskills:\n  diel-cloud-update: { enabled: true, schedule: \"0 11 * * 1\" } # weekly sync\n"
              "  diel-cloud-doctor: { enabled: false }\n  weekly-card: { enabled: true }\n  digest: { enabled: true }\n"
              "reactive:\n  diel-cloud-doctor:\n    trigger:\n      - { on: diel-cloud-update, when: \"last_status = success\" }\n"
              "chains:\n  weekly:\n    steps:\n      - { parallel: [diel-cloud-doctor, digest] }\n"
              "      - { skill: weekly-card, consume: [diel-cloud-doctor, \"digest\"] } # aeon-update stays in comments\n"
              "      - skill: diel-cloud-update\n"
              "model: claude-sonnet-5-5\n")
TEMPLATE = "skills:\n  diel-cloud-update: { enabled: false }\n"


class MigrateBase(Fixture):

    def setUp(self):
        super().setUp()
        self.env["DIELCLOUD_UPDATE_TOKEN_SCOPES"] = "repo, workflow"
        self.env["DIELCLOUD_UPDATE_REPO_NAMES"] = "AEON_RUNNER,AEON_FEE_BPS,AEON_X402_WALLET_PRIVATE_KEY,XAI_API_KEY"

    def build_upstream(self):
        """BASELINE has the old names, HEAD the renamed tree with the shims."""
        self.git(self.root, "init", "-q", "-b", "main", str(self.up))
        self.write(self.up, {
            "aeon.yml": "skills:\n  aeon-update: { enabled: false }\n",
            ".github/workflows/aeon.yml": OLD_RUNNER,
            ".claude/skills/aeon/SKILL.md": "operator skill v1\n",
            ".claude/skills/aeon/ref.md": "ref v1\n",
            "scripts/x.sh": "x\n",
        })
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "old names")
        self.base = self.git(self.up, "rev-parse", "HEAD")
        self.write(self.up, {
            "aeon.yml": None, "diel-cloud.yml": TEMPLATE,
            ".github/workflows/aeon.yml": SHIM, ".github/workflows/diel-cloud.yml": NEW_RUNNER,
            ".claude/skills/aeon/SKILL.md": None, ".claude/skills/aeon/ref.md": None,
            ".claude/skills/diel-cloud/SKILL.md": "operator skill v2\n",
            ".claude/skills/diel-cloud/ref.md": "ref v2\n",
        })
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "rename")
        self.head = self.git(self.up, "rev-parse", "HEAD")

    def transitioned(self, extra=None, workflow=None):
        """An instance after the transition sync merged: HEAD's tree plus what the
        old script left (operator config, legacy state, the old .claude dir)."""
        self.build_upstream()
        self.git(self.root, "clone", "-q", str(self.up), str(self.inst))
        files = {
            "aeon.yml": OLD_CONFIG,
            OLD_STATE: {"baseline_sha": self.head, "upstream": "acme/diel-cloud", "pending_conflicts": []},
            ".claude/skills/aeon/SKILL.md": "operator skill v1\n",
            ".claude/skills/aeon/ref.md": "ref v1\n",
            ".claude/skills/diel-cloud/SKILL.md": None, ".claude/skills/diel-cloud/ref.md": None,
            "aeon.db": "db\n",
        }
        if workflow is not None:
            files[".github/workflows/aeon.yml"] = workflow
        files.update(extra or {})
        self.write(self.inst, files)
        self.git(self.inst, "add", "-A")
        self.git(self.inst, "commit", "-qm", "transition merged")

    def migrate(self, *flags, branch=True):
        if branch and "--dry-run" not in flags:
            self.git(self.inst, "checkout", "-qB", "diel-cloud-update/migrate-names")
        return self.tool("migrate", "--upstream", "acme/diel-cloud", "--head", self.head, *flags)

    def staged(self):
        return self.git(self.inst, "diff", "--cached", "--name-status", "-M")

    def f(self, p):
        return (self.inst / p).read_text()

class MigrateTest(MigrateBase):
    """`migrate` moves an instance's old names to the new ones in one staged
    change, and every failure leaves the repo as it was (nothing staged)."""

    def test_full_migrate(self):
        self.transitioned(extra={"diel-cloud.yml": TEMPLATE})
        rc, out, err = self.migrate("--dry-run")
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATE_PLANNED"), err)
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "", "dry run writes nothing")
        rc, out, err = self.migrate(branch=False)
        self.assertEqual((rc, out["status"]), (2, "DIELCLOUD_UPDATE_ERROR"), "refuses to write on main")
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "")

        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
        # (1) config: the template diel-cloud.yml is an upstream version, so it is replaced
        self.assertFalse((self.inst / "aeon.yml").exists())
        # (2) keys in skills, reactive and chains, comments and everything else kept
        self.assertEqual(self.f("diel-cloud.yml"), NEW_CONFIG)
        # (3) state moved, watermark untouched
        self.assertFalse((self.inst / OLD_STATE).exists())
        self.assertEqual(json.loads(self.f(NEW_STATE))["baseline_sha"], self.head)
        # (4) tracked db moved
        self.assertEqual(self.f("diel-cloud.db"), "db\n")
        # (5) .claude backfilled from HEAD, the unedited old copy removed
        self.assertEqual(self.f(".claude/skills/diel-cloud/SKILL.md"), "operator skill v2\n")
        self.assertFalse((self.inst / ".claude/skills/aeon").exists())
        # (7) advisory names: AEON_ only, kept names left out
        self.assertEqual(out["advisory_names"], ["AEON_RUNNER"])
        self.assertEqual(out["workflow_scope"], "not-needed", "the runner is already the shim")
        st = self.staged()
        for want in ("D\taeon.yml", "M\tdiel-cloud.yml", f"{OLD_STATE}\t{NEW_STATE}", "aeon.db\tdiel-cloud.db",
                     "A\t.claude/skills/diel-cloud/ref.md", "D\t.claude/skills/aeon/ref.md"):
            self.assertIn(want, st)
        self.assertEqual(self.git(self.inst, "status", "--porcelain", "--untracked-files=all").count("??"), 0,
                         "everything is staged for the one commit")
        # idempotent: once merged, nothing is left to migrate
        self.git(self.inst, "commit", "-qm", "migrate")
        rc, out, err = self.migrate("--dry-run")
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATE_NOT_NEEDED"), err)

    def test_config_absent_new_name(self):
        self.transitioned(extra={"diel-cloud.yml": None})
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
        self.assertEqual(self.f("diel-cloud.yml"), NEW_CONFIG)
        self.assertRegex(self.staged(), r"(?m)^(A\tdiel-cloud\.yml|R\d+\taeon\.yml\tdiel-cloud\.yml)$")
        self.assertIn({"what": "config", "from": "aeon.yml", "to": "diel-cloud.yml"}, out["moved"])

    def test_both_configs_conflict_writes_nothing(self):
        self.transitioned(extra={"diel-cloud.yml": "skills:\n  mine-too: { enabled: true }\n"})
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATE_CONFLICT"), err)
        self.assertEqual([c["reason"] for c in out["conflicts"]], ["both-configs"])
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "")
        self.assertEqual(self.f("aeon.yml"), OLD_CONFIG)

    def test_config_override_skips_move(self):
        self.transitioned()
        self.env["AEON_YML"] = "aeon.yml"
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
        self.assertTrue((self.inst / "aeon.yml").exists())
        self.assertEqual(self.f("diel-cloud.yml"), TEMPLATE, "the template is not touched")
        self.assertIn("config-override", [m["reason"] for m in out["manual"]])
        self.assertIn("diel-cloud-update:", self.f("aeon.yml"), "keys are still renamed in place")

    def test_both_skill_keys_left_alone(self):
        cfg = "skills:\n  aeon-update: { enabled: true }\n  diel-cloud-update: { enabled: false }\n  aeon-doctor: { enabled: true }\n"
        self.transitioned(extra={"aeon.yml": cfg})
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
        self.assertEqual(self.f("diel-cloud.yml"), cfg.replace("aeon-doctor", "diel-cloud-doctor"))
        self.assertIn("both-skill-keys", [m["reason"] for m in out["manual"]])

    def test_edited_claude_skill_kept(self):
        self.transitioned(extra={".claude/skills/aeon/ref.md": "my own notes\n"})
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
        self.assertEqual(self.f(".claude/skills/aeon/ref.md"), "my own notes\n")
        self.assertFalse((self.inst / ".claude/skills/aeon/SKILL.md").exists())
        self.assertIn("claude-skill-edited", [m["reason"] for m in out["manual"]])

    def test_edited_workflow_carried(self):
        edited = OLD_RUNNER.replace("echo step 7", "echo step 7 operator")
        self.transitioned(workflow=edited)
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
        self.assertEqual(out["workflow_scope"], "ok")
        new = self.f(".github/workflows/diel-cloud.yml")
        self.assertIn("echo step 7 operator", new, "operator edit carried")
        self.assertIn("echo step 2 upstream", new, "upstream change kept")
        self.assertIn("name: Diel Cloud · Skill Runner", new)
        self.assertEqual(self.f(".github/workflows/aeon.yml.edited"), edited, "old copy parked")
        self.assertEqual(self.f(".github/workflows/aeon.yml"), SHIM, "dispatch name kept as the shim")

    def test_edited_workflow_overlap_untouched(self):
        edited = OLD_RUNNER.replace("echo step 2", "echo step 2 operator")
        self.transitioned(workflow=edited)
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
        self.assertIn("workflow-edits-overlap", [m["reason"] for m in out["manual"]])
        self.assertEqual(self.f(".github/workflows/aeon.yml"), edited)
        self.assertEqual(self.f(".github/workflows/diel-cloud.yml"), NEW_RUNNER)
        self.assertFalse((self.inst / ".github/workflows/aeon.yml.edited").exists())
        self.assertNotIn(".github/", self.staged())

    def test_workflow_scope_missing_lands_the_rest(self):
        """Without workflow scope (or with --skip-workflows) steps 1-5 still land and
        the workflow carry is listed as manual; no workflow file is touched."""
        edited = OLD_RUNNER.replace("echo step 7", "echo step 7 operator")
        for flags, scopes in (((), "repo"), (("--skip-workflows",), "repo, workflow")):
            with self.subTest(flags=flags):
                self.tearDown()
                self.setUp()
                self.env["DIELCLOUD_UPDATE_TOKEN_SCOPES"] = scopes
                self.transitioned(workflow=edited)
                rc, out, err = self.migrate(*flags)
                self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATED"), err)
                self.assertIn("needs-workflow-scope", [m["reason"] for m in out["manual"]])
                self.assertNotIn(".github/", self.staged())
                self.assertEqual(self.f(".github/workflows/aeon.yml"), edited)
                self.assertEqual(self.f("diel-cloud.yml"), NEW_CONFIG)

    def test_only_manual_items_opens_no_pr(self):
        edited = OLD_RUNNER.replace("echo step 2", "echo step 2 operator")
        self.transitioned(workflow=edited, extra={
            "aeon.yml": None, "diel-cloud.yml": "skills:\n  digest: { enabled: true }\n", OLD_STATE: None,
            ".claude/skills/aeon/SKILL.md": None, ".claude/skills/aeon/ref.md": None,
            ".claude/skills/diel-cloud/SKILL.md": "operator skill v2\n", ".claude/skills/diel-cloud/ref.md": "ref v2\n",
            "aeon.db": None})
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (0, "DIELCLOUD_UPDATE_MIGRATE_MANUAL_ONLY"), err)
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "")

    def test_upstream_error_is_a_no_op(self):
        self.transitioned()
        self.head = "0" * 40
        rc, out, err = self.migrate()
        self.assertEqual((rc, out["status"]), (2, "DIELCLOUD_UPDATE_ERROR"))
        self.assertEqual(self.git(self.inst, "status", "--porcelain"), "")

    def test_legacy_shim_keeps_old_statuses(self):
        """scripts/aeon_update.py runs the new script and prints AEON_UPDATE_* for
        an old skill copy an operator kept."""
        self.transitioned()
        p = subprocess.run([sys.executable, str(ROOT / "scripts" / "aeon_update.py"), "migrate", "--dry-run",
                            "--upstream", "acme/diel-cloud", "--head", self.head],
                           cwd=self.inst, env=self.env, text=True, capture_output=True)
        self.assertEqual(json.loads(p.stdout)["status"], "AEON_UPDATE_MIGRATE_PLANNED", p.stderr)


OLD_SCRIPT_REV = "837751bb"


class TransitionTest(MigrateBase):
    """P3 transition fixture: an instance at the pre-rename baseline syncs with the
    OLD aeon_update.py (from 837751bb, before the bridge) against the renamed HEAD,
    then the new script's migrate step finishes the move."""

    def old_script(self):
        p = subprocess.run(["git", "-C", str(ROOT), "show", f"{OLD_SCRIPT_REV}:scripts/aeon_update.py"],
                           capture_output=True)
        if p.returncode != 0:
            self.skipTest(f"{OLD_SCRIPT_REV} not in this clone (shallow checkout)")
        path = self.root / "old_aeon_update.py"
        path.write_bytes(p.stdout)
        return path

    def test_old_script_then_migrate(self):
        old = self.old_script()
        self.git(self.root, "init", "-q", "-b", "main", str(self.up))
        lib = ROOT / "scripts" / "lib"
        self.write(self.up, {
            "aeon.yml": "skills:\n  aeon-update: { enabled: false }\n",
            ".github/workflows/aeon.yml": OLD_RUNNER,
            ".claude/skills/aeon/SKILL.md": "operator skill v1\n",
            "scripts/aeon_update.py": old.read_text(),
            "skills/aeon-update/SKILL.md": "old skill\n",
        })
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "old names")
        base = self.git(self.up, "rev-parse", "HEAD")
        self.git(self.root, "clone", "-q", str(self.up), str(self.inst))
        self.write(self.inst, {"aeon.yml": OLD_CONFIG})
        self.git(self.inst, "commit", "-qam", "operator config")
        new_skill = (ROOT / "skills" / "diel-cloud-update" / "SKILL.md").read_text()
        self.write(self.up, {
            "aeon.yml": None, "diel-cloud.yml": TEMPLATE,
            ".github/workflows/aeon.yml": SHIM, ".github/workflows/diel-cloud.yml": NEW_RUNNER,
            ".claude/skills/aeon/SKILL.md": None, ".claude/skills/diel-cloud/SKILL.md": "operator skill v2\n",
            "scripts/aeon_update.py": (ROOT / "scripts" / "aeon_update.py").read_text(),
            "scripts/diel_cloud_update.py": SCRIPT.read_text(),
            "scripts/lib/names.py": (lib / "names.py").read_text(),
            "scripts/lib/skill-aliases.json": (lib / "skill-aliases.json").read_text(),
            "skills/aeon-update/SKILL.md": new_skill, "skills/diel-cloud-update/SKILL.md": new_skill,
        })
        self.git(self.up, "add", "-A")
        self.git(self.up, "commit", "-qm", "rename")
        self.head = self.git(self.up, "rev-parse", "HEAD")

        env = {**self.env, "AEON_UPDATE_WORK": str(self.root / "oldwork"), "AEON_UPDATE_UPSTREAM_GIT": str(self.up),
               "AEON_UPDATE_EYEBROW_BIN": "none"}

        def old_run(*a):
            p = subprocess.run([sys.executable, str(old), *a], cwd=self.inst, env=env, text=True, capture_output=True)
            return json.loads(p.stdout), p.stderr

        plan, err = old_run("plan", "--upstream", "acme/diel-cloud", "--baseline", base, "--head", self.head)
        self.assertEqual(plan["status"], "AEON_UPDATE_PLANNED", err)
        clean = plan["clean"]
        self.assertNotIn("scripts/aeon_update.py", clean.get("CLEAN-DELETE", []), "old path is never deleted")
        self.assertIn("scripts/aeon_update.py", clean["CLEAN-UPDATE"])
        self.assertIn(".github/workflows/aeon.yml", clean["CLEAN-UPDATE"])
        self.assertIn("scripts/diel_cloud_update.py", clean["CLEAN-ADD"])
        self.assertIn(".github/workflows/diel-cloud.yml", clean["CLEAN-ADD"])
        self.git(self.inst, "checkout", "-qb", f"aeon-update/sync-{self.head[:7]}")
        res, err = old_run("apply")
        self.assertEqual(res["status"], "AEON_UPDATE_APPLIED", err)
        self.git(self.inst, "add", "-A")
        self.git(self.inst, "commit", "-qm", "transition sync")
        self.git(self.inst, "checkout", "-q", "main")
        self.git(self.inst, "merge", "-q", "--ff-only", f"aeon-update/sync-{self.head[:7]}")

        # the old script dropped the template config in; legacy-wins keeps aeon.yml in use
        self.assertEqual(self.f("diel-cloud.yml"), TEMPLATE)
        self.assertEqual(self.f(".github/workflows/aeon.yml"), SHIM)
        names_py = subprocess.run([sys.executable, "-I", "-c",
                                   "import sys; sys.path.insert(0, 'scripts/lib'); import names; print(names.config_path('.'))"],
                                  cwd=self.inst, text=True, capture_output=True)
        self.assertEqual(names_py.stdout.strip(), "./aeon.yml")
        self.assertTrue((self.inst / OLD_STATE).exists(), "old script wrote the old state path")

        # the next diel-cloud-update run opens the migrate PR
        self.git(self.inst, "checkout", "-qb", "diel-cloud-update/migrate-names")
        p = subprocess.run([sys.executable, "scripts/diel_cloud_update.py", "migrate", "--upstream", "acme/diel-cloud",
                            "--head", self.head], cwd=self.inst, env=self.env, text=True, capture_output=True)
        out = json.loads(p.stdout)
        self.assertEqual(out["status"], "DIELCLOUD_UPDATE_MIGRATED", p.stderr)
        self.assertEqual(self.f("diel-cloud.yml"), NEW_CONFIG)
        self.assertFalse((self.inst / "aeon.yml").exists())
        self.assertTrue((self.inst / NEW_STATE).exists())
        self.assertEqual(self.f(".claude/skills/diel-cloud/SKILL.md"), "operator skill v2\n")


if __name__ == "__main__":
    unittest.main()
