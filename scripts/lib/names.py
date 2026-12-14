"""names.py - one place that knows both the old (Aeon) and new (Diel Cloud) names.

Bridge release P1: the old names are still the ones in use. This module only
teaches readers the new names, so a fork that syncs this release already
understands a repo that has moved to them. Same rules as scripts/lib/names.sh
and apps/dashboard/lib/names.ts; keep the three in step (tests:
scripts/tests/test_names.py, test_names.sh, apps/dashboard/lib/names.test.ts).

Import (from a script under scripts/):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "lib"))
    import names

API
  Constants
    CONFIG_LEGACY = "aeon.yml"        CONFIG_NEW = "diel-cloud.yml"
    DB_LEGACY     = "aeon.db"         DB_NEW     = "diel-cloud.db"
    UPDATE_STATE_LEGACY = "memory/topics/aeon-update-state.json"
    UPDATE_STATE_NEW    = "memory/topics/diel-cloud-update-state.json"
    UPDATE_BRANCH_PREFIXES = ("aeon-update/", "diel-cloud-update/")
    UPDATE_SYNC_PREFIXES   = ("aeon-update/sync-", "diel-cloud-update/sync-")
    OPERATOR_SKILL_DIRS    = (".claude/skills/aeon/", ".claude/skills/diel-cloud/")
    ENV_PREFIXES = ("DIELCLOUD_", "AEON_")
    ALIASES_FILE = "scripts/lib/skill-aliases.json"

  env(suffix, default=None, environ=os.environ) -> str | None
      DIELCLOUD_<suffix>, else AEON_<suffix>, else default. Empty counts as unset.
  config_path(root=".", environ=os.environ) -> str
      DIELCLOUD_CONFIG, else legacy AEON_YML_PATH / AEON_YML (relative paths are
      taken from root); else root/aeon.yml when it exists (legacy wins while
      present); else root/diel-cloud.yml. Never checks that the new file exists.
  db_path(root=".", environ=os.environ) -> str
      DIELCLOUD_DB, else root/aeon.db when it exists, else root/diel-cloud.db.
  both_configs(root=".") -> bool
      True when aeon.yml and diel-cloud.yml both exist (doctor warns on it).
  config_warning(root=".") -> str | None
      The one-line warning for both_configs, else None.
  update_state_read_path(root=".") -> str
      The state file to read: the new path when it exists, else the legacy one
      when it exists, else the new path.
  is_update_branch(branch) / is_update_sync_branch(branch) -> bool
      True for either prefix.
  load_aliases(root=".") -> {old: new}
  skill_name(name, root=".") -> str
      Which skills/<dir> runs for a config key: an old key maps to its new
      name when skills/<new>/SKILL.md exists, else stays old; a new key whose
      dir is missing falls back to the old dir when that exists.
  legacy_skill_name(name, root=".") -> str
      The old name for a new name (identity for anything else).
"""
import json
import os

CONFIG_LEGACY = "aeon.yml"
CONFIG_NEW = "diel-cloud.yml"
DB_LEGACY = "aeon.db"
DB_NEW = "diel-cloud.db"
UPDATE_STATE_LEGACY = "memory/topics/aeon-update-state.json"
UPDATE_STATE_NEW = "memory/topics/diel-cloud-update-state.json"
UPDATE_BRANCH_PREFIXES = ("aeon-update/", "diel-cloud-update/")
UPDATE_SYNC_PREFIXES = ("aeon-update/sync-", "diel-cloud-update/sync-")
OPERATOR_SKILL_DIRS = (".claude/skills/aeon/", ".claude/skills/diel-cloud/")
ENV_PREFIXES = ("DIELCLOUD_", "AEON_")
ALIASES_FILE = "scripts/lib/skill-aliases.json"

# The alias map ships with this file; used when root has no copy (tests, a
# repo checked out without scripts/lib).
_HERE_ALIASES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skill-aliases.json")


def env(suffix, default=None, environ=None):
    environ = os.environ if environ is None else environ
    for prefix in ENV_PREFIXES:
        v = environ.get(prefix + suffix)
        if v:
            return v
    return default


def _from_root(root, p):
    return p if os.path.isabs(p) else os.path.join(root, p)


def config_path(root=".", environ=None):
    environ = os.environ if environ is None else environ
    for key in ("DIELCLOUD_CONFIG", "AEON_YML_PATH", "AEON_YML"):
        v = environ.get(key)
        if v:
            return _from_root(root, v)
    legacy = os.path.join(root, CONFIG_LEGACY)
    if os.path.isfile(legacy):
        return legacy
    return os.path.join(root, CONFIG_NEW)


def db_path(root=".", environ=None):
    environ = os.environ if environ is None else environ
    for key in ("DIELCLOUD_DB", "AEON_DB"):
        v = environ.get(key)
        if v:
            return _from_root(root, v)
    legacy = os.path.join(root, DB_LEGACY)
    if os.path.exists(legacy):
        return legacy
    return os.path.join(root, DB_NEW)


def both_configs(root="."):
    return os.path.isfile(os.path.join(root, CONFIG_LEGACY)) and os.path.isfile(os.path.join(root, CONFIG_NEW))


def config_warning(root="."):
    if not both_configs(root):
        return None
    return (f"both {CONFIG_LEGACY} and {CONFIG_NEW} exist: {CONFIG_LEGACY} is the one in use; "
            f"remove {CONFIG_NEW} or migrate to it")


def update_state_read_path(root="."):
    new = os.path.join(root, UPDATE_STATE_NEW)
    if os.path.isfile(new):
        return new
    legacy = os.path.join(root, UPDATE_STATE_LEGACY)
    if os.path.isfile(legacy):
        return legacy
    return new


def is_update_branch(branch):
    return bool(branch) and branch.startswith(UPDATE_BRANCH_PREFIXES)


def is_update_sync_branch(branch):
    return bool(branch) and branch.startswith(UPDATE_SYNC_PREFIXES)


def load_aliases(root="."):
    for path in (os.path.join(root, ALIASES_FILE), _HERE_ALIASES):
        try:
            with open(path, encoding="utf-8") as f:
                raw = json.load(f).get("aliases") or {}
        except (OSError, ValueError, AttributeError):
            continue
        return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, str)}
    return {}


def _has_skill(root, name):
    return os.path.isfile(os.path.join(root, "skills", name, "SKILL.md"))


def skill_name(name, root="."):
    aliases = load_aliases(root)
    new = aliases.get(name)
    if new:
        return new if _has_skill(root, new) else name
    for old, n in aliases.items():
        if n == name and not _has_skill(root, name) and _has_skill(root, old):
            return old
    return name


def legacy_skill_name(name, root="."):
    for old, n in load_aliases(root).items():
        if n == name:
            return old
    return name
