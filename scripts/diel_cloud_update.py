#!/usr/bin/env python3
"""
diel_cloud_update - the mechanical half of the diel-cloud-update skill (S4-S8, M).

The skill used to spell these steps out as shell snippets: helper functions,
per-file loops, redirects into /tmp files. Claude Code's permission layer
refuses every one of those shapes in a skill run, so the model wrote its own
script and ran it with `bash`, which is refused as well. Two runs on
miroshark-aeon (2026-10-21) ended green with nothing synced. This script does
the whole compare/classify/apply pass in one allowed command
(`Bash(python3:*)` is in the write tier), so every disposition is decided by
code, not by the model's reading of the steps.

  python3 scripts/diel_cloud_update.py plan --upstream OWNER/REPO --baseline SHA --head SHA
      S4-S6. Diffs upstream's BASELINE and HEAD trees, partitions the changed
      paths, 3-way classifies each OWNED file (a byte-identical copy of an older
      upstream version, held or not, is stale and takes HEAD) and stages every
      blob the apply step needs under $WORK. Mutates nothing in the repo, so `report` mode
      stops here. Prints a JSON summary; the full plan is $WORK/plan.json.

  python3 scripts/diel_cloud_update.py apply
      S7-S8, on the checked-out diel-cloud-update/sync-* branch. Writes the CLEAN
      files, carries new skills' glyphs, regenerates the catalogs, runs the
      pack-registry and eyebrow-lock checks (reverting what would go red),
      runs validate-config, recomputes pending_conflicts (minus the state
      file's keep_local globs) and writes
      memory/topics/diel-cloud-update-state.json. Prints a JSON result; the full
      result is $WORK/result.json. Stages nothing except deletions.

  python3 scripts/diel_cloud_update.py migrate --upstream OWNER/REPO --head SHA [--dry-run] [--skip-workflows]
      M (one-time name migration, fork_migration M5). Finds the old Aeon names
      still in this repo and moves them to the Diel Cloud ones: root aeon.yml ->
      diel-cloud.yml (only when diel-cloud.yml is absent or byte-identical to an
      upstream version; an edited one is CONFLICT both-configs and nothing is
      written), old skill keys in the config, the update state file, a tracked
      aeon.db, the .claude/skills/diel-cloud backfill (and .claude/skills/aeon
      removal when it is an unedited upstream copy), and an edited non-shim
      .github/workflows/aeon.yml (its edits 3-way merged into diel-cloud.yml, the
      old file parked as aeon.yml.edited and the shim put back; skipped without
      workflow scope or with --skip-workflows). AEON_* repo secrets and variables
      are listed as advisory only. --dry-run (any branch) reports what it would
      do; without it, it runs on a diel-cloud-update/migrate-* branch and stages
      its changes. Never touches the sync watermark (baseline_sha).

$WORK is $DIELCLOUD_UPDATE_WORK, else ${RUNNER_TEMP:-/tmp}/diel-cloud-update.
Exit codes: 0 done (read "status"), 2 usage or environment error,
3 baseline is not an ancestor of HEAD (plan only).

Statuses are DIELCLOUD_UPDATE_*. The legacy shim scripts/aeon_update.py sets
DIELCLOUD_UPDATE_LEGACY_STATUS=1, which prints the same statuses as
AEON_UPDATE_*, for an old aeon-update skill copy an operator kept.

Names (all through scripts/lib/names.py):
  - the operator config is aeon.yml while it exists, else diel-cloud.yml;
    both, and both db names, are OPERATOR-owned, so a sync never drops
    upstream's diel-cloud.yml next to an instance's aeon.yml;
  - .claude/skills/aeon/ and .claude/skills/diel-cloud/ are both OWNED;
  - state is read from memory/topics/diel-cloud-update-state.json, else the
    legacy aeon-update-state.json; apply writes the new path and `git rm`s
    the legacy one in the same sync branch;
  - apply runs on diel-cloud-update/* and legacy aeon-update/* branches;
  - workflow-scope preflight: a plan that would write .github/workflows/
    checks the push token (classic PAT X-OAuth-Scopes) and stops with
    DIELCLOUD_UPDATE_NEEDS_WORKFLOW_SCOPE, writing no plan, when it lacks
    `workflow`; App and fine-grained tokens show no scopes ("unknown").
Every DIELCLOUD_UPDATE_* env name below is also read as AEON_UPDATE_* (new first).

Test hooks: DIELCLOUD_UPDATE_UPSTREAM_GIT=<dir> reads upstream from a local git
repo instead of `gh api`; DIELCLOUD_UPDATE_EYEBROW_BIN=<path|none> picks the
eyebrow binary (none = unavailable, exercises the fail-safe);
DIELCLOUD_UPDATE_TOKEN_SCOPES=<comma list|none> stands in for the token's
X-OAuth-Scopes header (none = no header, an App or fine-grained token);
DIELCLOUD_UPDATE_REPO_NAMES=<comma list|none> stands in for the repo's secret
and variable names (migrate advisory).
"""
import argparse
import concurrent.futures
import difflib
import fnmatch
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
try:
    import names
except ImportError:  # scripts/lib held back by a partial sync: old names only
    class names:  # noqa: N801 - stands in for the module
        CONFIG_LEGACY, CONFIG_NEW, DB_LEGACY, DB_NEW = "aeon.yml", "diel-cloud.yml", "aeon.db", "diel-cloud.db"
        UPDATE_STATE_LEGACY = "memory/topics/aeon-update-state.json"
        UPDATE_STATE_NEW = "memory/topics/diel-cloud-update-state.json"
        OPERATOR_SKILL_DIRS = (".claude/skills/aeon/", ".claude/skills/diel-cloud/")

        @staticmethod
        def env(suffix, default=None):
            return os.environ.get("DIELCLOUD_" + suffix) or os.environ.get("AEON_" + suffix) or default

        @staticmethod
        def config_path(root="."):
            p = os.path.join(root, "aeon.yml")
            return p if os.path.isfile(p) or not os.path.isfile(os.path.join(root, "diel-cloud.yml")) else os.path.join(root, "diel-cloud.yml")

        @staticmethod
        def update_state_read_path(root="."):
            new = os.path.join(root, names.UPDATE_STATE_NEW)
            old = os.path.join(root, names.UPDATE_STATE_LEGACY)
            return old if os.path.isfile(old) and not os.path.isfile(new) else new

        @staticmethod
        def is_update_branch(branch):
            return branch.startswith(("aeon-update/", "diel-cloud-update/"))

        @staticmethod
        def load_aliases(root="."):
            return {"aeon-update": "diel-cloud-update", "aeon-doctor": "diel-cloud-doctor", "weekly-aeoncard": "weekly-card"}

# Status names: DIELCLOUD_UPDATE_*, or AEON_UPDATE_* when run through the legacy shim.
ST = "AEON_UPDATE_" if names.env("UPDATE_LEGACY_STATUS") else "DIELCLOUD_UPDATE_"
# Written by apply; read new-then-legacy (state_read_path).
STATE_FILE = names.UPDATE_STATE_NEW
LEGACY_STATE_FILE = names.UPDATE_STATE_LEGACY
PACK_UNIT = (
    "catalog/skill-packs.json",
    "docs/community-skill-packs.md",
    "scripts/validate-skill-packs.mjs",
    "scripts/tests/test_validate_skill_packs.sh",
    ".github/workflows/ci-skill-packs.yml",
)
OPERATOR_FILES = {
    names.CONFIG_LEGACY, names.CONFIG_NEW, "STRATEGY.md", ".mcp.json", names.DB_LEGACY, names.DB_NEW,
    "skills.lock", "eyebrowlock.json", ".github/dependabot.yml",
}
WORKFLOW_DIR = ".github/workflows/"
SCOPE_FIX = ("add a GH_GLOBAL repo secret: a classic personal access token with the repo and workflow scopes "
             "(a GitHub App or fine-grained token needs Workflows: read and write)")
OPERATOR_DIRS = ("soul/", "memory/", "output/", "apps/dashboard/outputs/")
# Conflicts that touch how runs execute are listed first, instance docs last, so
# real drift is not buried under the README and CHANGELOG an instance rewrote.
DRIFT_FIRST = (".github/workflows/", "harness-adapter/")
CLEAN = ("CLEAN-ADD", "CLEAN-UPDATE", "CLEAN-MERGE", "CLEAN-DELETE")
CATALOG_GENERATORS = (
    ["bin/generate-skills-json"],
    ["bin/generate-packs-json"],
    ["bin/generate-skill-icons"],
)


def die(msg, code=2):
    print(json.dumps({"status": ST + "ERROR", "error": msg}))
    sys.exit(code)


def run(cmd, cwd=None, input=None, check=False, env=None):
    p = subprocess.run(cmd, check=False, cwd=cwd, input=input, capture_output=True, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd)}: {p.stderr.decode(errors='replace').strip()[-300:]}")
    return p


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def work_dir():
    base = names.env("UPDATE_WORK") or os.path.join(os.environ.get("RUNNER_TEMP") or "/tmp", "diel-cloud-update")
    return Path(base)


def today():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# --- upstream backends --------------------------------------------------------

class GhUpstream:
    """Reads upstream through `gh api` (auth from GITHUB_TOKEN / GH_TOKEN)."""

    def __init__(self, repo):
        self.repo = repo

    def _api(self, path, raw=False):
        cmd = ["gh", "api", f"repos/{self.repo}/{path}"]
        if raw:
            cmd[2:2] = ["-H", "Accept: application/vnd.github.raw"]
        p = run(cmd)
        if p.returncode != 0:
            err = (p.stderr + p.stdout).decode(errors="replace")
            if "HTTP 404" in err or '"status":"404"' in err.replace(" ", ""):
                return None
            raise RuntimeError(f"gh api {path}: {err.strip()[-300:]}")
        return p.stdout if raw else json.loads(p.stdout or b"null")

    def compare(self, base, head):
        c = self._api(f"compare/{base}...{head}")
        if c is None:
            return None
        return {
            "status": c.get("status"),
            "ahead": c.get("ahead_by", 0),
            "behind": c.get("behind_by", 0),
            "commits": [
                {"sha": x["sha"], "msg": x["commit"]["message"].split("\n")[0], "date": x["commit"]["author"]["date"]}
                for x in c.get("commits") or []
            ],
        }

    def tree(self, sha):
        t = self._api(f"git/trees/{sha}?recursive=1")
        if t is None:
            raise RuntimeError(f"tree {sha} not found")
        if t.get("truncated"):
            raise RuntimeError(f"tree {sha} is truncated (repo too large for one recursive tree call)")
        return {e["path"]: (e["mode"], e["sha"]) for e in t["tree"] if e["type"] in ("blob", "commit")}

    def blob(self, sha):
        data = self._api(f"git/blobs/{sha}", raw=True)
        if data is None:
            raise RuntimeError(f"blob {sha} not found")
        return data

    def path_commits(self, path, head):
        rows = self._api(f"commits?sha={head}&path={urllib.parse.quote(path)}&per_page=30") or []
        return [r["sha"] for r in rows]

    def blob_history(self, paths, head):
        """{path: blob shas the path had in its last 30 commits up to HEAD}, in one
        GraphQL call per 20 paths instead of a REST call per (path, commit)."""
        owner, name = self.repo.split("/", 1)
        out = {}
        for i in range(0, len(paths), 20):
            chunk = paths[i:i + 20]
            fields = " ".join(
                f"p{j}: history(path: {json.dumps(p)}, first: 30) {{ nodes {{ file(path: {json.dumps(p)}) {{ oid }} }} }}"
                for j, p in enumerate(chunk)
            )
            q = ("query($o: String!, $n: String!, $h: GitObjectID!) { repository(owner: $o, name: $n) "
                 "{ object(oid: $h) { ... on Commit { " + fields + " } } } }")
            r = run(["gh", "api", "graphql", "-f", f"query={q}", "-f", f"o={owner}", "-f", f"n={name}", "-f", f"h={head}"])
            # A commit where the path is gone (a delete or rename) comes back as a
            # NOT_FOUND error next to the data, and gh exits 1: keep the data.
            try:
                data = (json.loads(r.stdout or b"null") or {}).get("data")
            except ValueError:
                data = None
            if not data:
                raise RuntimeError(f"graphql history: {(r.stderr + r.stdout).decode(errors='replace').strip()[-300:]}")
            obj = (data.get("repository") or {}).get("object") or {}
            for j, path in enumerate(chunk):
                nodes = (obj.get(f"p{j}") or {}).get("nodes") or []
                out[path] = {n["file"]["oid"] for n in nodes if n.get("file")}
        return out


class GitUpstream:
    """Reads upstream from a local clone (tests, or an operator dry run)."""

    def __init__(self, path):
        self.path = path

    def _git(self, *args, check=True):
        return run(["git", *args], cwd=self.path, check=check)

    def compare(self, base, head):
        if self._git("cat-file", "-e", f"{base}^{{commit}}", check=False).returncode != 0:
            return None
        if base == head:
            return {"status": "identical", "ahead": 0, "behind": 0, "commits": []}
        if self._git("merge-base", "--is-ancestor", base, head, check=False).returncode != 0:
            return {"status": "diverged", "ahead": 0, "behind": 1, "commits": []}
        log = self._git("log", "--reverse", "--format=%H%x09%aI%x09%s", f"{base}..{head}").stdout.decode()
        commits = []
        for line in log.splitlines():
            sha, date, msg = line.split("\t", 2)
            commits.append({"sha": sha, "msg": msg, "date": date})
        return {"status": "ahead", "ahead": len(commits), "behind": 0, "commits": commits}

    def tree(self, sha):
        out = self._git("ls-tree", "-r", "-z", sha).stdout.decode()
        tree = {}
        for rec in out.split("\0"):
            if not rec:
                continue
            meta, path = rec.split("\t", 1)
            mode, _typ, obj = meta.split(" ")
            tree[path] = (mode, obj)
        return tree

    def blob(self, sha):
        return self._git("cat-file", "blob", sha).stdout

    def path_commits(self, path, head):
        return self._git("log", "--format=%H", "-n", "30", head, "--", path).stdout.decode().split()

    def blob_history(self, paths, head):
        out = {}
        for path in paths:
            shas = set()
            for c in self.path_commits(path, head):
                r = self._git("rev-parse", "--verify", "-q", f"{c}:{path}", check=False)
                if r.returncode == 0:
                    shas.add(r.stdout.decode().strip())
            out[path] = shas
        return out


def upstream_backend(repo):
    local = names.env("UPDATE_UPSTREAM_GIT")
    return GitUpstream(local) if local else GhUpstream(repo)


# --- local tree ---------------------------------------------------------------

def local_entry(path):
    """(mode, sha) of the working-tree copy, or None when absent."""
    if os.path.islink(path):
        return ("120000", blob_sha(os.readlink(path).encode()))
    if os.path.isdir(path):
        return ("040000", "dir")
    if not os.path.isfile(path):
        return None
    data = Path(path).read_bytes()
    mode = "100755" if os.stat(path).st_mode & stat.S_IXUSR else "100644"
    return (mode, blob_sha(data))


def same(a, b):
    """Two entries are the same file when content and the exec bit agree."""
    if a is None or b is None:
        return a is b
    return a[1] == b[1] and (a[0] == "100755") == (b[0] == "100755")


def operator_owned(p):
    if p in OPERATOR_FILES:
        return True
    if "/" not in p and p.startswith(".env"):
        return True
    if p.startswith(OPERATOR_DIRS):
        return True
    if p.startswith(".claude/") and not p.startswith(tuple(names.OPERATOR_SKILL_DIRS)):
        return True
    if p.startswith("catalog/") and p.count("/") == 1 and p.endswith(".json") and p != "catalog/skill-packs.json":
        return True
    return False


def keep_local_globs(state=None):
    """The instance's `keep_local` list in the state file: glob patterns for OWNED
    paths it keeps its own way on purpose (rewritten docs, files it deleted). `*`
    also matches `/`, so `docs/**` and `docs/*` both cover the whole tree, and a
    pattern ending in `/` is a directory prefix. Anything else in the key is ignored."""
    raw = (load_state() if state is None else state).get("keep_local")
    if not isinstance(raw, list):
        return ()
    return tuple(g.strip() for g in raw if isinstance(g, str) and g.strip())


def kept_local(p, globs):
    for g in globs:
        if g.endswith("/"):
            if p.startswith(g):
                return True
        elif fnmatch.fnmatchcase(p, g):
            return True
    return False


def drift_rank(p):
    if p.startswith(DRIFT_FIRST):
        return 0
    if p.startswith("docs/") or (p.endswith(".md") and not p.startswith("skills/")):
        return 2
    return 1


def skill_of(p):
    m = re.match(r"skills/([^/]+)/", p)
    return m.group(1) if m else None


def config_file():
    """The operator config, repo-relative (aeon.yml while it exists)."""
    return os.path.relpath(names.config_path("."))


def enabled_skills():
    try:
        text = Path(config_file()).read_text()
    except OSError:
        return set()
    on = set(re.findall(r"^  ([A-Za-z0-9_-]+): *\{[^}]*enabled: true", text, re.MULTILINE))
    # An enabled old key keeps its renamed skill (and the reverse) from being deleted.
    for old, new in names.load_aliases(".").items():
        if old in on or new in on:
            on |= {old, new}
    return on


def write_blob(work, sha, data):
    d = work / "blobs"
    d.mkdir(parents=True, exist_ok=True)
    (d / sha).write_bytes(data)


def read_blob(work, sha):
    return (work / "blobs" / sha).read_bytes()


def safe_name(p):
    return p.replace("/", "__")


def text_diff(a, b, path):
    if b"\0" in a[:8000] or b"\0" in b[:8000]:
        return f"(binary file {path} changed)\n"
    return "".join(difflib.unified_diff(
        a.decode(errors="replace").splitlines(True), b.decode(errors="replace").splitlines(True),
        f"a/{path}", f"b/{path}", n=2,
    ))


def state_read_path():
    return os.path.relpath(names.update_state_read_path("."))


def load_state():
    try:
        return json.loads(Path(state_read_path()).read_text())
    except (OSError, ValueError):
        return {}


def write_state(state):
    """Write the new state path; drop the legacy one in the same branch (staged)."""
    Path(STATE_FILE).parent.mkdir(parents=True, exist_ok=True)
    Path(STATE_FILE).write_text(json.dumps(state, indent=2) + "\n")
    if os.path.lexists(LEGACY_STATE_FILE):
        if run(["git", "ls-files", "--error-unmatch", "--", LEGACY_STATE_FILE]).returncode == 0:
            run(["git", "rm", "-q", "--", LEGACY_STATE_FILE], check=True)
        else:
            os.remove(LEGACY_STATE_FILE)


def token_workflow_scope():
    """Can the push token write .github/workflows/? "ok" / "missing" / "unknown".

    Only a classic PAT reports its scopes (the X-OAuth-Scopes header of
    `gh api -i user`); GitHub App, Actions and fine-grained tokens report none,
    so they are "unknown" and the push itself is the test (SKILL.md S9)."""
    forced = names.env("UPDATE_TOKEN_SCOPES")
    if forced is not None:
        header = None if forced == "none" else forced
    else:
        p = run(["gh", "api", "-i", "user"])
        header = None
        for line in p.stdout.decode(errors="replace").splitlines():
            if not line.strip():
                break
            k, _, v = line.partition(":")
            if k.strip().lower() == "x-oauth-scopes":
                header = v.strip()
    if header is None:
        return "unknown"
    scopes = {s.strip() for s in header.split(",")}
    return "ok" if "workflow" in scopes else "missing"


# --- plan (S4-S6) -------------------------------------------------------------

def classify(path, base, head, local, enabled, head_tree):
    """Disposition for one OWNED path from its BASELINE, HEAD and local entries."""
    if base is not None and head is not None and same(base, head):
        return "SKIP", "unchanged-upstream"
    for e in (base, head):
        if e is not None and e[0] == "160000":
            return ("SKIP", "already-synced") if same(local, head) else ("CONFLICT", "submodule")
    if local is not None and local[0] == "040000":
        return "CONFLICT", "local-directory"
    if head is None:
        if local is None:
            return "SKIP", "already-removed"
        if not same(local, base):
            return "CONFLICT", "removed-upstream-local-edited"
        slug = skill_of(path)
        if slug and slug in enabled and f"skills/{slug}/SKILL.md" not in head_tree:
            return "CONFLICT", "enabled-skill-removed-upstream"
        return "CLEAN-DELETE", ""
    if base is None:
        if local is None:
            return "CLEAN-ADD", ""
        if same(local, head):
            return "SKIP", "already-synced"
        return "CONFLICT", "local-collision"
    if same(local, head):
        return "SKIP", "already-synced"
    if local is None:
        return "CONFLICT", "deleted-locally"
    if same(local, base):
        return "CLEAN-UPDATE", ""
    return "MERGE", ""


def three_way(work, path, base_data, head_data, idx):
    d = work / "merge" / str(idx)
    d.mkdir(parents=True, exist_ok=True)
    (d / "base").write_bytes(base_data)
    (d / "head").write_bytes(head_data)
    shutil.copyfile(path, d / "local")
    p = run(["git", "merge-file", "-p", "--diff3", str(d / "local"), str(d / "base"), str(d / "head")])
    if p.returncode == 0:
        (d / "merged").write_bytes(p.stdout)
        return True, str(d / "merged")
    return False, None


def packs_subset(local_bytes, head_bytes):
    try:
        lp = {x.get("repo") for x in json.loads(local_bytes).get("packs", [])}
        hp = {x.get("repo") for x in json.loads(head_bytes).get("packs", [])}
    except (ValueError, AttributeError):
        return False
    return lp <= hp


def cmd_plan(args):
    work = work_dir()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    up = upstream_backend(args.upstream)
    try:
        cmp = up.compare(args.baseline, args.head)
    except RuntimeError as e:
        die(str(e))
    if cmp is None or cmp["status"] in ("diverged", "behind"):
        print(json.dumps({"status": ST + "BASELINE_UNREACHABLE", "baseline": args.baseline, "head": args.head,
                          "compare_status": cmp and cmp["status"]}))
        sys.exit(3)
    if cmp["status"] == "identical":
        # Nothing to apply, but a prior conflict may have been resolved by hand since.
        try:
            head_tree = up.tree(args.head)
        except RuntimeError as e:
            die(str(e))
        prior = load_state().get("pending_conflicts") or []
        print(json.dumps({"status": ST + "IN_SYNC", "baseline": args.baseline, "head": args.head,
                          "pending_conflicts": compute_pending([], prior, head_tree, enabled_skills(),
                                                               keep_local_globs())}, indent=1))
        return
    try:
        base_tree = up.tree(args.baseline)
        head_tree = up.tree(args.head)
    except RuntimeError as e:
        die(str(e))

    changed = {p for p in set(base_tree) | set(head_tree) if base_tree.get(p) != head_tree.get(p)}
    if changed & set(PACK_UNIT):
        changed |= set(PACK_UNIT)
    changed.add("catalog/skill-packs.json")
    enabled = enabled_skills()
    keep = keep_local_globs()

    entries, fetch = [], set()
    for path in sorted(changed):
        base, head = base_tree.get(path), head_tree.get(path)
        local = local_entry(path)
        e = {"path": path, "base": base, "head": head, "local": local, "reason": ""}
        if operator_owned(path):
            e["disposition"] = "OPERATOR" if base != head else "SKIP"
        elif kept_local(path, keep):
            # Never written, never a conflict: the instance chose its own copy (or
            # its deletion). Listed under `kept_local` so the choice stays visible.
            e["disposition"], e["reason"] = "KEEP-LOCAL", "keep_local"
        else:
            e["disposition"], e["reason"] = classify(path, base, head, local, enabled, head_tree)
        if e["disposition"] == "SKIP":
            continue
        entries.append(e)

    # Stale copies. A local file byte-identical to an older upstream version of
    # itself was never customized: an earlier sync held it back, or it predates the
    # baseline. A 3-way merge against BASELINE reads the upstream lines it lacks as
    # local deletions and keeps them out (miroshark-aeon#222 auto-merged
    # scripts/langfuse-otel.sh and dropped the trigger-label block that way), and a
    # held file upstream did not touch in range was never looked at again, so it
    # sat in pending_conflicts for good (aeon-agent's trigger-label and otel-span
    # fixes). Both take HEAD's copy: CLEAN-UPDATE `stale-copy`. Without the history
    # (API error) nothing changes: merge or hold, never a blind overwrite.
    held, planned = {}, {e["path"] for e in entries}
    for p in load_state().get("pending_conflicts") or []:
        path = p.get("path")
        if not path or path in planned or operator_owned(path) or kept_local(path, keep) or path not in head_tree:
            continue
        local = local_entry(path)
        if local is None or local[0] == "040000" or head_tree[path][0] == "160000" or same(local, head_tree[path]):
            continue
        held[path] = local
    cand = sorted({e["path"] for e in entries if e["disposition"] == "MERGE"} | set(held))
    try:
        history = up.blob_history(cand, args.head) if cand else {}
    except RuntimeError:
        history = {}
    for e in entries:
        if e["disposition"] == "MERGE" and e["local"][1] in history.get(e["path"], ()):
            e["disposition"], e["reason"] = "CLEAN-UPDATE", "stale-copy"
    for path, local in sorted(held.items()):
        if local[1] in history.get(path, ()):
            entries.append({"path": path, "base": base_tree.get(path), "head": head_tree[path], "local": local,
                            "disposition": "CLEAN-UPDATE", "reason": "stale-copy"})

    for e in entries:
        for side in ("base", "head"):
            if e[side] and e[side][0] != "160000":
                fetch.add(e[side][1])
    if "catalog/skill-icons.json" in head_tree:
        fetch.add(head_tree["catalog/skill-icons.json"][1])
    if "eyebrowlock.json" in head_tree:
        fetch.add(head_tree["eyebrowlock.json"][1])
    if "eyebrowlock.json" in base_tree:
        fetch.add(base_tree["eyebrowlock.json"][1])

    unreadable = {}

    def get(sha):
        try:
            write_blob(work, sha, up.blob(sha))
        except RuntimeError as e:
            unreadable[sha] = str(e)

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(get, sorted(fetch)))

    for i, e in enumerate(entries):
        need = [e[s][1] for s in ("base", "head") if e[s] and e[s][0] != "160000"]
        if any(sha in unreadable for sha in need):
            e["disposition"], e["reason"] = "UNREADABLE", "; ".join(unreadable[s] for s in need if s in unreadable)
            continue
        if e["disposition"] == "MERGE":
            path, base_data, head_data = e["path"], read_blob(work, e["base"][1]), read_blob(work, e["head"][1])
            if path == "catalog/skill-packs.json" and packs_subset(Path(path).read_bytes(), head_data):
                e["disposition"], e["reason"] = "CLEAN-UPDATE", "stale-copy"
                continue
            ok, merged = three_way(work, path, base_data, head_data, i)
            if ok:
                e["disposition"], e["merged"] = "CLEAN-MERGE", merged
            else:
                e["disposition"], e["reason"] = "CONFLICT", "operator-customized"

    unit = [e for e in entries if e["path"] in PACK_UNIT]
    if any(e["disposition"] == "CONFLICT" for e in unit):
        for e in unit:
            if e["disposition"] in CLEAN:
                e["disposition"], e["reason"] = "CONFLICT", "skill-packs-unit"

    # Workflow-scope preflight: a push that writes .github/workflows/ without the
    # scope is refused after all the work, no PR opens and the baseline never
    # moves. Stop here instead, with the exact fix, and leave no plan to apply.
    workflows = sorted(e["path"] for e in entries if e["disposition"] in CLEAN and e["path"].startswith(WORKFLOW_DIR))
    scope = token_workflow_scope() if workflows else "not-needed"
    if scope == "missing":
        print(json.dumps({"status": ST + "NEEDS_WORKFLOW_SCOPE", "upstream": args.upstream,
                          "range": f"{args.baseline[:7]}..{args.head[:7]}", "workflow_paths": workflows,
                          "fix": SCOPE_FIX}, indent=1))
        return

    in_range = {c["sha"] for c in cmp["commits"]}
    diffs = work / "diffs"
    diffs.mkdir()
    surfaced = [e for e in entries if e["disposition"] in ("CONFLICT", "OPERATOR")]

    def describe(e):
        try:
            e["upstream_commits"] = [s[:7] for s in up.path_commits(e["path"], args.head) if s in in_range]
        except RuntimeError:
            e["upstream_commits"] = []
        a = read_blob(work, e["base"][1]) if e["base"] and e["base"][0] != "160000" else b""
        b = read_blob(work, e["head"][1]) if e["head"] and e["head"][0] != "160000" else b""
        e["diff"] = str(diffs / (safe_name(e["path"]) + ".diff"))
        Path(e["diff"]).write_text(text_diff(a, b, e["path"]))

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        list(pool.map(describe, surfaced))

    plan = {
        "upstream": args.upstream, "baseline": args.baseline, "head": args.head,
        "ahead": cmp["ahead"], "commits": cmp["commits"], "entries": entries,
        "head_icons": head_tree.get("catalog/skill-icons.json"),
        "head_lock": head_tree.get("eyebrowlock.json"),
        "base_lock": base_tree.get("eyebrowlock.json"),
        "head_tree": head_tree,
    }
    (work / "plan.json").write_text(json.dumps(plan, indent=2))
    prior = load_state().get("pending_conflicts") or []
    pending = compute_pending(entries, prior, head_tree, enabled_skills(), keep)
    print(json.dumps(summary(plan, entries, pending, work, {"workflow_scope": scope}), indent=1))


def summary(plan, entries, pending, work, extra=None):
    by = {}
    for e in entries:
        by.setdefault(e["disposition"], []).append(e["path"])
    out = {
        "status": ST + "PLANNED",
        "upstream": plan["upstream"],
        "range": f"{plan['baseline'][:7]}..{plan['head'][:7]}",
        "ahead": plan["ahead"],
        "counts": {k: len(v) for k, v in sorted(by.items())},
        "clean": {k: by[k] for k in CLEAN if k in by},
        "stale_copies": [e["path"] for e in entries if e["disposition"] == "CLEAN-UPDATE" and e["reason"] == "stale-copy"],
        "conflicts": sorted((
            {"path": e["path"], "reason": e["reason"], "upstream_commits": e.get("upstream_commits", []), "diff": e.get("diff")}
            for e in entries if e["disposition"] == "CONFLICT"
        ), key=lambda c: drift_rank(c["path"])),
        "kept_local": [e["path"] for e in entries if e["disposition"] == "KEEP-LOCAL"],
        "operator": [{"path": e["path"], "diff": e.get("diff")} for e in entries if e["disposition"] == "OPERATOR"],
        "unreadable": [{"path": e["path"], "error": e["reason"]} for e in entries if e["disposition"] == "UNREADABLE"],
        "pending_conflicts": pending,
        "commits": [f"{c['sha'][:7]} {c['msg']}" for c in plan["commits"]],
        "work": str(work),
    }
    if extra:
        out.update(extra)
    return out


def compute_pending(entries, prior, head_tree, enabled, keep=()):
    """S8: this run's conflicts plus prior entries that are still divergent, workflow
    and harness paths first. A prior entry the instance has since put on its
    `keep_local` list is dropped: it was a choice, not drift."""
    now = {e["path"]: e for e in entries}
    out = [
        {"path": e["path"], "reason": e["reason"], "upstream_commits": e.get("upstream_commits", [])}
        for e in entries if e["disposition"] == "CONFLICT"
    ]
    seen = {x["path"] for x in out}
    for p in prior:
        path = p.get("path")
        if not path or path in seen or kept_local(path, keep):
            continue
        e = now.get(path)
        if e and e["disposition"] in CLEAN:
            continue
        if p.get("reason") == "enabled-skill-removed-upstream":
            slug = skill_of(path)
            if slug in enabled and path not in head_tree:
                out.append(p)
                seen.add(path)
            continue
        local = local_entry(path)
        if not same(local, head_tree.get(path)):
            # A carried reason can go stale: a file held as deleted-locally that is
            # back in the tree (diel-cloud-aeon's AGENTS.md, flagged deleted for months
            # while tracked) is now a local edit, so say so.
            if p.get("reason") == "deleted-locally" and local is not None:
                p = {**p, "reason": "operator-customized"}
            out.append(p)
            seen.add(path)
    return sorted(out, key=lambda x: drift_rank(x["path"]))


# --- apply (S7-S8) ------------------------------------------------------------

def parses(path, data):
    try:
        if path.endswith(".json"):
            json.loads(data)
        elif path.endswith((".yml", ".yaml")):
            try:
                import yaml
            except ImportError:
                return True
            list(yaml.safe_load_all(data))
    except Exception:  # noqa: BLE001 - any parse error means "do not ship it"
        return False
    return True


class Tree:
    """Applies entries and remembers each original so any of them can be reverted."""

    def __init__(self, work):
        self.work = work
        self.saved = {}

    def _save(self, path):
        if path in self.saved:
            return
        if os.path.islink(path):
            self.saved[path] = ("link", os.readlink(path))
        elif os.path.isfile(path):
            self.saved[path] = ("file", Path(path).read_bytes(), os.stat(path).st_mode)
        else:
            self.saved[path] = ("absent",)

    def put(self, path, data, mode):
        self._save(path)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        if os.path.islink(path) or os.path.exists(path):
            os.remove(path)
        if mode == "120000":
            os.symlink(data.decode(), path)
            return
        Path(path).write_bytes(data)
        if mode == "100755":
            os.chmod(path, os.stat(path).st_mode | 0o111)

    def delete(self, path):
        self._save(path)
        tracked = run(["git", "ls-files", "--error-unmatch", "--", path]).returncode == 0
        if tracked:
            run(["git", "rm", "-q", "--", path], check=True)
        elif os.path.lexists(path):
            os.remove(path)

    def revert(self, path):
        s = self.saved.pop(path, None)
        if s is None:
            return
        run(["git", "reset", "-q", "--", path])
        if os.path.islink(path) or os.path.exists(path):
            os.remove(path)
        if s[0] == "link":
            os.symlink(s[1], path)
        elif s[0] == "file":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_bytes(s[1])
            os.chmod(path, stat.S_IMODE(s[2]))


def apply_entry(tree, work, e):
    path, d = e["path"], e["disposition"]
    if d == "CLEAN-DELETE":
        tree.delete(path)
        return None
    if d == "CLEAN-MERGE":
        data = Path(e["merged"]).read_bytes()
        mode = e["head"][0] if e["base"][0] != e["head"][0] else e["local"][0]
    else:
        data, mode = read_blob(work, e["head"][1]), e["head"][0]
    if mode != "120000" and not parses(path, data):
        return "parse-failed"
    tree.put(path, data, mode)
    return None


def run_tool(cmd):
    """Run a repo tool if this instance has it; None when the file is absent."""
    if not os.path.exists(cmd[1] if cmd[0] == "node" else cmd[0]):
        return None
    p = run(cmd)
    return {"cmd": " ".join(cmd), "rc": p.returncode, "out": (p.stdout + p.stderr).decode(errors="replace")[-1500:]}


def regen_catalogs():
    results = [run_tool(c) for c in CATALOG_GENERATORS] + [run_tool(["node", "scripts/gen-agents-md.js"])]
    return [r for r in results if r and r["rc"] != 0]


def go_json(data):
    """eyebrow writes Go-style JSON: 2-space indent, <, > and & escaped."""
    out = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    return out.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def carry_glyphs(work, plan, applied):
    """A new skill's glyph lives in the hand-authored catalog/skill-icons.json, which
    is regenerated rather than synced; copy upstream's entry for each new skill."""
    new = sorted({skill_of(e["path"]) for e in applied
                  if e["disposition"] == "CLEAN-ADD" and e["path"].endswith("/SKILL.md") and skill_of(e["path"])})
    if not new or not plan.get("head_icons") or not os.path.isfile("catalog/skill-icons.json"):
        return []
    try:
        up_icons = json.loads(read_blob(work, plan["head_icons"][1])).get("icons", {})
        local = json.loads(Path("catalog/skill-icons.json").read_text())
    except (OSError, ValueError):
        return []
    added = [s for s in new if s in up_icons and s not in local.get("icons", {})]
    for s in added:
        local.setdefault("icons", {})[s] = up_icons[s]
    if added:
        Path("catalog/skill-icons.json").write_text(json.dumps(local, indent=2, ensure_ascii=False) + "\n")
    return added


def eyebrow_binary(work):
    forced = names.env("UPDATE_EYEBROW_BIN")
    if forced:
        return None if forced == "none" else forced
    found = shutil.which("eyebrow")
    if found:
        return found
    wf = Path(".github/workflows/ci-skill-integrity.yml")
    text = wf.read_text() if wf.exists() else ""
    # The step's `version:` input is the binary CI really runs; the `# vX` comment on
    # the uses: line can drift ahead of it after a Dependabot bump.
    m = re.search(r"alexverify/eyebrow/action@[^\n]*\n(?:[^\n]*\n){0,6}?\s*version:\s*(v\d+\.\d+\.\d+)", text)
    m = m or re.search(r"alexverify/eyebrow/action@[0-9a-f]+\s*#\s*(v\d+\.\d+\.\d+)", text)
    ver = m.group(1) if m else "v0.5.6"
    arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(platform.machine().lower())
    osname = platform.system().lower()
    if not arch or osname not in ("linux", "darwin"):
        return None
    tb = f"eyebrow_{ver[1:]}_{osname}_{arch}.tar.gz"
    d = work / "eb"
    d.mkdir(exist_ok=True)
    p = run(["gh", "release", "download", ver, "-R", "alexverify/eyebrow", "-p", tb, "-p", "checksums.txt", "-D", str(d), "--clobber"])
    if p.returncode != 0:
        return None
    sums = {}
    for line in (d / "checksums.txt").read_text().splitlines():
        parts = line.split()
        if len(parts) == 2:
            sums[parts[1].lstrip("*")] = parts[0]
    if sums.get(tb) != hashlib.sha256((d / tb).read_bytes()).hexdigest():
        return None
    with tarfile.open(d / tb) as t:
        member = next((m for m in t.getmembers() if m.isfile() and os.path.basename(m.name) == "eyebrow"), None)
        if member is None:
            return None
        src = t.extractfile(member)
        (d / "eyebrow").write_bytes(src.read())
    os.chmod(d / "eyebrow", 0o755)
    return str(d / "eyebrow")


def eyebrow_scan(work):
    eb = eyebrow_binary(work)
    if not eb:
        return False, "eyebrow binary unavailable"
    # A local file hasher: no secrets, no network, so give it a scrubbed env.
    env = {"PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", "")}
    # eyebrow (v0.5.6) finds skills/ only next to a root aeon.yml. After the
    # rename the config is diel-cloud.yml, so put an empty marker there for the
    # scan alone (same step as ci-skill-integrity.yml) and remove it after.
    marker = Path(names.CONFIG_LEGACY)
    made = not marker.exists()
    if made:
        marker.write_text("")
    try:
        p = run([eb, "scan", "--path", ".", "--lockfile", "eyebrowlock.json"], env=env)
    finally:
        if made:
            marker.unlink(missing_ok=True)
    if p.returncode != 0:
        return False, (p.stdout + p.stderr).decode(errors="replace")[-500:]
    return True, "scanned"


def lock_entry(lock, slug):
    want = f"skills/{slug}/SKILL.md"
    return [a for a in lock.get("artifacts", []) if a.get("discoveredFrom") == want]


def eyebrow_failsafe(work, plan, tree, entries):
    """Without a fresh scan, never ship a skill against a stale lock entry: carry
    upstream's entry when the skill matches HEAD exactly, else hold the skill."""
    try:
        local_lock = json.loads(Path("eyebrowlock.json").read_text())
    except (OSError, ValueError):
        local_lock = {"artifacts": []}
    up_lock = json.loads(read_blob(work, plan["head_lock"][1])) if plan.get("head_lock") else {"artifacts": []}
    base_lock = json.loads(read_blob(work, plan["base_lock"][1])) if plan.get("base_lock") else {"artifacts": []}
    slugs = {}
    for e in entries:
        if e["disposition"] in ("CLEAN-ADD", "CLEAN-UPDATE", "CLEAN-MERGE") and e["path"].endswith("/SKILL.md"):
            slug = skill_of(e["path"])
            if slug and e["path"] == f"skills/{slug}/SKILL.md":
                slugs[slug] = e
    carried, held = [], []
    for slug, e in sorted(slugs.items()):
        mine = lock_entry(local_lock, slug)
        new = e["disposition"] == "CLEAN-ADD" or not mine
        findings = any(a.get("findings") for a in mine)
        caps = [a.get("capabilities") for a in lock_entry(base_lock, slug)] != [a.get("capabilities") for a in lock_entry(up_lock, slug)]
        if not (new or findings or caps):
            continue
        up_tree = {p: v for p, v in plan["head_tree"].items() if p.startswith(f"skills/{slug}/")}
        local_paths = set()
        for root, _dirs, files in os.walk(f"skills/{slug}"):
            local_paths.update(os.path.join(root, f) for f in files)
        identical = set(up_tree) == local_paths and all(same(local_entry(p), tuple(v)) for p, v in up_tree.items())
        theirs = lock_entry(up_lock, slug)
        if identical and len(theirs) == 1:
            want = f"skills/{slug}/SKILL.md"
            arts = local_lock.setdefault("artifacts", [])
            if mine:
                local_lock["artifacts"] = [theirs[0] if a.get("discoveredFrom") == want else a for a in arts]
            else:
                arts.extend(theirs)
            carried.append(slug)
            continue
        for x in entries:
            if skill_of(x["path"]) == slug and x["disposition"] in CLEAN:
                tree.revert(x["path"])
                x["disposition"], x["reason"] = "CONFLICT", "needs-eyebrowlock-scan"
        held.append(slug)
    if carried:
        Path("eyebrowlock.json").write_text(go_json(local_lock))
    return carried, held


def cmd_apply(_args):
    work = work_dir()
    try:
        plan = json.loads((work / "plan.json").read_text())
    except (OSError, ValueError):
        die(f"no plan at {work}/plan.json: run `plan` first")
    branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.decode().strip()
    if not names.is_update_branch(branch):
        die(f"on branch {branch!r}: check out the diel-cloud-update/sync-* (or legacy aeon-update/sync-*) branch first (S7)")
    entries = plan["entries"]
    for e in entries:
        for k in ("base", "head", "local"):
            if e.get(k):
                e[k] = tuple(e[k])
    tree = Tree(work)
    for e in entries:
        if e["disposition"] not in CLEAN:
            continue
        if not same(local_entry(e["path"]), e["local"]):
            e["disposition"], e["reason"] = "CONFLICT", "changed-since-plan"
            continue
        err = apply_entry(tree, work, e)
        if err:
            e["disposition"], e["reason"] = "CONFLICT", err

    notes = {}
    unit = [e for e in entries if e["path"] in PACK_UNIT]
    if any(e["disposition"] in CLEAN for e in unit):
        r = run_tool(["node", "scripts/validate-skill-packs.mjs"])
        if r and r["rc"] != 0:
            for e in unit:
                if e["disposition"] in CLEAN:
                    tree.revert(e["path"])
                    e["disposition"], e["reason"] = "CONFLICT", "skill-packs-parity"
            notes["skill_packs_validator"] = r["out"]

    # Lock first (it only reads skills/), then glyphs + catalogs from the final tree,
    # so a held skill never leaves a glyph or catalog row behind.
    if any(e["path"].startswith("skills/") for e in entries if e["disposition"] in CLEAN):
        ok, why = eyebrow_scan(work)
        notes["eyebrow"] = why
        if not ok:
            notes["eyebrow_carried"], notes["eyebrow_held"] = eyebrow_failsafe(work, plan, tree, entries)
    applied = [e for e in entries if e["disposition"] in CLEAN]
    if any(e["path"].startswith("skills/") for e in applied):
        notes["glyphs_carried"] = carry_glyphs(work, plan, applied)
        notes["catalog_errors"] = regen_catalogs()

    head_tree = {p: tuple(v) for p, v in plan["head_tree"].items()}
    prior = load_state().get("pending_conflicts") or []
    pending = compute_pending(entries, prior, head_tree, enabled_skills(), keep_local_globs())

    vc = run_tool(["node", "scripts/validate-config.js", config_file()])
    if vc and vc["rc"] != 0:
        notes["validate_config"] = vc["out"]

    if not applied:
        status = ST + "MANUAL_ONLY"
    else:
        status = ST + "APPLIED"
        state = load_state()
        count = lambda d: sum(1 for e in applied if e["disposition"] == d)
        state.update({
            "baseline_sha": plan["head"],
            "upstream": plan["upstream"],
            "last_run": today(),
            "last_pr": None,
            "applied": {"added": count("CLEAN-ADD"), "updated": count("CLEAN-UPDATE"),
                        "merged": count("CLEAN-MERGE"), "deleted": count("CLEAN-DELETE")},
            "pending_conflicts": pending,
        })
        write_state(state)
    result = summary(plan, entries, pending, work, {"status": status, **{k: v for k, v in notes.items() if v}})
    (work / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=1))


# --- migrate (M, fork_migration M5) -------------------------------------------

LEGACY_WORKFLOW = ".github/workflows/aeon.yml"
NEW_WORKFLOW = ".github/workflows/diel-cloud.yml"
PARKED_WORKFLOW = ".github/workflows/aeon.yml.edited"
SHIM_MARKER = "# diel-cloud: legacy dispatch shim"
CLAUDE_OLD, CLAUDE_NEW = names.OPERATOR_SKILL_DIRS
MIGRATE_BRANCH = "diel-cloud-update/migrate"
CONFIG_OVERRIDES = ("DIELCLOUD_CONFIG", "AEON_YML_PATH", "AEON_YML")
# Kept by name on purpose (keep list): onchain fee names and a community pack's secret.
KEPT_ENV = ("AEON_FEE_", "AEON_X402_")
# Text the rename changed in the runner workflow. Both sides of the carry merge get
# it, so the 3-way merge sees only the operator's edits, not the rename itself.
WORKFLOW_NAME_MAP = (
    ("Aeon · Skill Runner", "Diel Cloud · Skill Runner"),
    (LEGACY_WORKFLOW, NEW_WORKFLOW),
    ("aeon-update", "diel-cloud-update"),
    ("aeon-doctor", "diel-cloud-doctor"),
    ("weekly-aeoncard", "weekly-card"),
)
# Config sections whose keys or values name skills.
SKILL_SECTIONS = ("skills", "reactive", "chains")


def _split_comment(line):
    """(code, comment) with the comment starting at the first # outside quotes
    that opens the line or follows whitespace (YAML's rule)."""
    q = None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            return line[:i], line[i:]
    return line, ""


def rename_config_keys(text, aliases):
    """Old skill keys -> new ones in skills:, reactive: and chains:, as a line
    edit that keeps every comment and the rest of the file byte for byte.
    Returns (new_text, renamed [old], skipped [old]): an old key whose new key is
    already under skills: is left alone (both-skill-keys)."""
    lines = text.splitlines(True)
    present = set()
    section = None
    for ln in lines:
        code, _ = _split_comment(ln)
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:", code)
        if m:
            section = m.group(1)
            continue
        if section == "skills":
            k = re.match(r"^  ([A-Za-z0-9_-]+)\s*:", code)
            if k:
                present.add(k.group(1))
    skipped = sorted(o for o, n in aliases.items() if o in present and n in present)
    live = {o: n for o, n in aliases.items() if o not in skipped}
    if not live:
        return text, [], skipped
    names_re = "|".join(re.escape(o) for o in sorted(live, key=len, reverse=True))
    edge = r"(?![A-Za-z0-9_-])"
    key_re = re.compile(rf"^(  )({names_re}){edge}(\s*:)")
    value_re = re.compile(rf"(\b(?:skill|on)\s*:\s*[\"']?)({names_re}){edge}")
    list_re = re.compile(r"(\b(?:parallel|consume)\s*:\s*\[)([^\]]*)(\])")
    item_re = re.compile(rf"(^|,)(\s*[\"']?)({names_re}){edge}")
    block_item_re = re.compile(rf"^(\s+-\s+[\"']?)({names_re}){edge}([\"']?\s*)$")
    renamed = set()

    def sub(rx, s, g):
        def f(m):
            renamed.add(m.group(g))
            return m.group(0)[:m.start(g) - m.start(0)] + live[m.group(g)] + m.group(0)[m.end(g) - m.start(0):]
        return rx.sub(f, s)

    out, section = [], None
    for ln in lines:
        code, comment = _split_comment(ln.rstrip("\r\n"))
        eol = ln[len(ln.rstrip("\r\n")):]
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:", code)
        if m:
            section = m.group(1)
        elif section in SKILL_SECTIONS and code.strip():
            if section in ("skills", "reactive"):
                code = sub(key_re, code, 2)
            if section in ("reactive", "chains"):
                code = sub(value_re, code, 2)
                code = list_re.sub(lambda lm: lm.group(1) + sub(item_re, lm.group(2), 3) + lm.group(3), code)
                code = sub(block_item_re, code, 2)
        out.append(code + comment + eol)
    return "".join(out), sorted(renamed), skipped


def _tracked(path):
    return run(["git", "ls-files", "--error-unmatch", "--", path]).returncode == 0


def _repo_names():
    """AEON_* secret and variable names on this repo (advisory). None when unreadable."""
    forced = names.env("UPDATE_REPO_NAMES")
    if forced is not None:
        found = [] if forced == "none" else [s.strip() for s in forced.split(",") if s.strip()]
    else:
        found = []
        for kind in ("secret", "variable"):
            p = run(["gh", kind, "list", "--json", "name", "-q", ".[].name"])
            if p.returncode != 0:
                return None
            found += p.stdout.decode().split()
    return sorted({n for n in found if n.startswith("AEON_") and not n.startswith(KEPT_ENV)})


def _map_names(data):
    t = data.decode(errors="replace")
    for old, new in WORKFLOW_NAME_MAP:
        t = t.replace(old, new)
    return t.encode()


def _carry_workflow(up, head, head_tree, work):
    """Step 6: carry an edited non-shim aeon.yml runner into diel-cloud.yml.
    Returns (files {path: bytes|None}, moves [(src, dst)], manual or None)."""
    local = Path(LEGACY_WORKFLOW).read_bytes()
    if not os.path.isfile(NEW_WORKFLOW):
        return {}, [], {"item": LEGACY_WORKFLOW, "reason": "no-new-workflow",
                        "detail": f"{NEW_WORKFLOW} is missing: run a sync first"}
    try:
        hist = up.blob_history([LEGACY_WORKFLOW], head).get(LEGACY_WORKFLOW, set())
        versions = []
        for sha in sorted(hist):
            data = up.blob(sha)
            if SHIM_MARKER.encode() not in data:
                versions.append(data)
    except RuntimeError as e:
        return {}, [], {"item": LEGACY_WORKFLOW, "reason": "upstream-unreadable", "detail": str(e)[-200:]}
    if not versions:
        return {}, [], {"item": LEGACY_WORKFLOW, "reason": "no-upstream-base",
                        "detail": "no older upstream runner to merge the edits against"}
    # The upstream version the operator started from is the one closest to their copy.
    text = local.decode(errors="replace")
    base = max(versions, key=lambda v: difflib.SequenceMatcher(None, v.decode(errors="replace"), text).ratio())
    shim = None
    if LEGACY_WORKFLOW in head_tree:
        shim = up.blob(head_tree[LEGACY_WORKFLOW][1])
        if SHIM_MARKER.encode() not in shim:
            shim = None
    d = work / "migrate"
    d.mkdir(parents=True, exist_ok=True)
    (d / "base").write_bytes(_map_names(base))
    (d / "edited").write_bytes(_map_names(local))
    (d / "current").write_bytes(Path(NEW_WORKFLOW).read_bytes())
    p = run(["git", "merge-file", "-p", "--diff3", "-L", NEW_WORKFLOW, "-L", "upstream base", "-L", LEGACY_WORKFLOW,
             str(d / "current"), str(d / "base"), str(d / "edited")])
    if p.returncode != 0 or not parses(NEW_WORKFLOW, p.stdout):
        (d / "workflow-conflict.diff").write_bytes(p.stdout)
        return {}, [], {"item": LEGACY_WORKFLOW, "reason": "workflow-edits-overlap",
                        "detail": f"your edits overlap upstream changes; {LEGACY_WORKFLOW} keeps running issue events "
                                  f"until you move them by hand (merge output: {d / 'workflow-conflict.diff'})"}
    files = {}
    if p.stdout != Path(NEW_WORKFLOW).read_bytes():
        files[NEW_WORKFLOW] = p.stdout
    moves = [(LEGACY_WORKFLOW, PARKED_WORKFLOW)]
    if shim is not None:
        files[LEGACY_WORKFLOW] = shim
    return files, moves, None


def cmd_migrate(args):
    work = work_dir()
    work.mkdir(parents=True, exist_ok=True)
    up = upstream_backend(args.upstream)
    if not args.dry_run:
        branch = run(["git", "rev-parse", "--abbrev-ref", "HEAD"]).stdout.decode().strip()
        if not branch.startswith(MIGRATE_BRANCH):
            die(f"on branch {branch!r}: check out {MIGRATE_BRANCH}-names first, or pass --dry-run")
    try:
        head_tree = up.tree(args.head)
    except RuntimeError as e:
        die(str(e))
    aliases = names.load_aliases(".")
    moved, manual, conflicts = [], [], []
    files, moves, removes = {}, [], []
    override = next((k for k in CONFIG_OVERRIDES if os.environ.get(k)), None)
    legacy_cfg, new_cfg = names.CONFIG_LEGACY, names.CONFIG_NEW

    # (1) config
    cfg = config_file()
    if override:
        if os.path.isfile(legacy_cfg):
            manual.append({"item": legacy_cfg, "reason": "config-override",
                           "detail": f"{override} is set, so the config stays where it points; rename it by hand"})
    elif os.path.isfile(legacy_cfg):
        if os.path.isfile(new_cfg):
            mine = local_entry(new_cfg)[1]
            try:
                known = up.blob_history([new_cfg], args.head).get(new_cfg, set())
            except RuntimeError:
                known = set()
            if new_cfg in head_tree:
                known.add(head_tree[new_cfg][1])
            if mine not in known:
                conflicts.append({"path": new_cfg, "reason": "both-configs",
                                  "detail": f"{legacy_cfg} (in use) and an edited {new_cfg} both exist: keep one, "
                                            f"delete the other, and the next run migrates the rest"})
            else:
                removes.append(new_cfg)
        moves.append((legacy_cfg, new_cfg))
        moved.append({"what": "config", "from": legacy_cfg, "to": new_cfg})
        cfg = new_cfg
    if conflicts:
        print(json.dumps({"status": ST + "MIGRATE_CONFLICT", "conflicts": conflicts,
                          "note": "nothing was written"}, indent=1))
        return

    # (2) skill keys (in the file that is the config once this lands)
    src = legacy_cfg if (moves and moves[0] == (legacy_cfg, new_cfg)) else cfg
    in_repo = os.path.isfile(src) and not os.path.relpath(os.path.abspath(src)).startswith("..")
    if in_repo:
        text = Path(src).read_text()
        new_text, renamed, skipped = rename_config_keys(text, aliases)
        for k in skipped:
            manual.append({"item": f"{cfg}: {k}", "reason": "both-skill-keys",
                           "detail": f"{k} and {aliases[k]} are both configured; keep one"})
        if renamed and not parses(cfg, new_text.encode()):
            manual.append({"item": cfg, "reason": "skill-keys-unparsed",
                           "detail": "renaming the old skill keys would not parse as YAML; the alias map keeps them working"})
        elif renamed:
            files[cfg] = new_text.encode()
            moved += [{"what": "skill-key", "from": k, "to": aliases[k]} for k in renamed]

    # (3) state file
    old_state, new_state = names.UPDATE_STATE_LEGACY, names.UPDATE_STATE_NEW
    if os.path.isfile(old_state):
        if os.path.isfile(new_state):
            removes.append(old_state)
        else:
            moves.append((old_state, new_state))
        moved.append({"what": "state", "from": old_state, "to": new_state})

    # (4) database (only a tracked one; an ignored local file stays, legacy-wins reads it)
    if os.path.isfile(names.DB_LEGACY) and _tracked(names.DB_LEGACY) and not os.path.exists(names.DB_NEW):
        moves.append((names.DB_LEGACY, names.DB_NEW))
        moved.append({"what": "database", "from": names.DB_LEGACY, "to": names.DB_NEW})

    # (5) operator skill for Claude Code
    want = {p: v for p, v in head_tree.items() if p.startswith(CLAUDE_NEW) and v[0] != "160000"}
    if want:
        added = []
        for p, (mode, sha) in sorted(want.items()):
            if local_entry(p) is None:
                try:
                    files[p] = up.blob(sha)
                except RuntimeError as e:
                    manual.append({"item": p, "reason": "upstream-unreadable", "detail": str(e)[-200:]})
                    continue
                if mode == "100755":
                    files[p] = (files[p], mode)
                added.append(p)
        if added:
            moved.append({"what": "claude-skill-backfill", "from": None, "to": CLAUDE_NEW, "files": added})
        old = [p for p in run(["git", "ls-files", "-z", "--", CLAUDE_OLD]).stdout.decode().split("\0") if p]
        gone = [p for p in old if p not in head_tree]
        try:
            hist = up.blob_history(gone, args.head) if gone else {}
        except RuntimeError:
            hist = {}
        drop = []
        for p in gone:
            if local_entry(p)[1] in hist.get(p, ()):
                drop.append(p)
            else:
                manual.append({"item": p, "reason": "claude-skill-edited",
                               "detail": f"edited copy kept; its upstream home is now {CLAUDE_NEW}"})
        if drop:
            removes += drop
            moved.append({"what": "claude-skill-removed", "from": CLAUDE_OLD, "to": None, "files": drop})

    # (6) an edited, non-shim runner workflow
    scope = "not-needed"
    if os.path.isfile(LEGACY_WORKFLOW) and SHIM_MARKER.encode() not in Path(LEGACY_WORKFLOW).read_bytes():
        scope = "skipped" if args.skip_workflows else token_workflow_scope()
        if scope in ("skipped", "missing"):
            manual.append({"item": LEGACY_WORKFLOW, "reason": "needs-workflow-scope",
                           "detail": f"carrying your workflow edits into {NEW_WORKFLOW} needs a token with workflow "
                                     f"scope: {SCOPE_FIX}"})
        else:
            wf_files, wf_moves, wf_manual = _carry_workflow(up, args.head, head_tree, work)
            if wf_manual:
                manual.append(wf_manual)
            else:
                moves += wf_moves
                files.update(wf_files)
                moved.append({"what": "workflow", "from": LEGACY_WORKFLOW, "to": NEW_WORKFLOW,
                              "parked": PARKED_WORKFLOW, "shim": LEGACY_WORKFLOW in wf_files})

    # (7) advisory only: the workflows read both names, nothing breaks
    advisory = _repo_names()
    out = {"upstream": args.upstream, "head": args.head, "moved": moved, "manual": manual,
           "advisory_names": advisory, "workflow_scope": scope}
    if advisory is None:
        out["advisory_note"] = "could not list repo secrets and variables (token scope); nothing depends on it"
    if not (moves or files or removes):
        out["status"] = ST + ("MIGRATE_MANUAL_ONLY" if manual else "MIGRATE_NOT_NEEDED")
        print(json.dumps(out, indent=1))
        return
    if args.dry_run:
        out["status"] = ST + "MIGRATE_PLANNED"
        print(json.dumps(out, indent=1))
        return

    for p in removes:
        if _tracked(p):
            run(["git", "rm", "-q", "-f", "--", p], check=True)
        elif os.path.lexists(p):
            os.remove(p)
    for a, b in moves:
        if _tracked(a):
            run(["git", "mv", "-f", "--", a, b], check=True)
        else:
            Path(b).parent.mkdir(parents=True, exist_ok=True)
            os.replace(a, b)
    for p, data in files.items():
        mode = None
        if isinstance(data, tuple):
            data, mode = data
        Path(p).parent.mkdir(parents=True, exist_ok=True)
        Path(p).write_bytes(data)
        if mode == "100755":
            os.chmod(p, os.stat(p).st_mode | 0o111)
    touched = [b for _a, b in moves] + list(files)
    run(["git", "add", "-f", "--", *touched], check=True)
    vc = run_tool(["node", "scripts/validate-config.js", config_file()])
    if vc and vc["rc"] != 0:
        out["validate_config"] = vc["out"]
    out["status"] = ST + "MIGRATED"
    (work / "migrate.json").write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=1))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--upstream", required=True)
    p.add_argument("--baseline", required=True)
    p.add_argument("--head", required=True)
    sub.add_parser("apply")
    m = sub.add_parser("migrate")
    m.add_argument("--upstream", required=True)
    m.add_argument("--head", required=True)
    m.add_argument("--dry-run", action="store_true")
    m.add_argument("--skip-workflows", action="store_true")
    args = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", getattr(args, "upstream", "a/b")):
        die("--upstream must be owner/name")
    for k in ("baseline", "head"):
        if hasattr(args, k) and not re.fullmatch(r"[0-9a-fA-F]{7,40}", getattr(args, k)):
            die(f"--{k} must be a commit sha")
    top = run(["git", "rev-parse", "--show-toplevel"]).stdout.decode().strip()
    if not top:
        die("not inside a git repo")
    os.chdir(top)
    {"plan": cmd_plan, "apply": cmd_apply, "migrate": cmd_migrate}[args.cmd](args)


if __name__ == "__main__":
    main()
