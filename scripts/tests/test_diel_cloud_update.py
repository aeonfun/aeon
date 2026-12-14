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


class DielCloudUpdateTest(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
