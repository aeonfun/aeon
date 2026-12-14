/**
 * names.ts - one place that knows both the old (Aeon) and new (Diel Cloud) names.
 *
 * Bridge release P1: the old names are still the ones in use. This module only
 * teaches readers the new names, so a dashboard, CLI or MCP server synced from
 * this release already understands a repo that has moved to them. Same rules as
 * scripts/lib/names.sh and scripts/lib/names.py; keep the three in step (tests:
 * apps/dashboard/lib/names.test.ts, scripts/tests/test_names.py, test_names.sh).
 *
 * API (every path function takes the repo root; env defaults to process.env)
 *   CONFIG_LEGACY "aeon.yml", CONFIG_NEW "diel-cloud.yml", DB_LEGACY "aeon.db",
 *   DB_NEW "diel-cloud.db", UPDATE_STATE_LEGACY / UPDATE_STATE_NEW,
 *   UPDATE_BRANCH_PREFIXES, UPDATE_SYNC_PREFIXES, ENV_PREFIXES,
 *   ALIASES_FILE "scripts/lib/skill-aliases.json", SKILL_ALIASES (built-in copy).
 *
 *   envName(suffix, env?)          DIELCLOUD_<suffix>, else AEON_<suffix>, else undefined.
 *   configPath(root, env?)         DIELCLOUD_CONFIG, else legacy AEON_YML_PATH /
 *                                  AEON_YML (relative = from root); else root/aeon.yml
 *                                  when it exists (legacy wins while present); else
 *                                  root/diel-cloud.yml.
 *   configFileName(root)           The repo-relative name configPath resolves to
 *                                  without an env override ("aeon.yml" or
 *                                  "diel-cloud.yml"), for GitHub API paths.
 *   dbPath(root, env?)             DIELCLOUD_DB, else root/aeon.db when it exists,
 *                                  else root/diel-cloud.db.
 *   bothConfigs(root)              true when aeon.yml and diel-cloud.yml both exist.
 *   configWarning(root)            one-line warning for bothConfigs, else null.
 *   updateStateReadPath(root)      new state file when it exists, else the legacy
 *                                  one when it exists, else the new path.
 *   isUpdateBranch(b) / isUpdateSyncBranch(b)  either prefix.
 *   loadAliases(root)              {old: new} from root's alias map, else SKILL_ALIASES.
 *   skillAlias(name, root?)        new name for an old key (identity otherwise).
 *   skillName(name, root)          which skills/<dir> runs for a config key: an old
 *                                  key maps to its new name when
 *                                  skills/<new>/SKILL.md exists, else stays old; a new
 *                                  key whose dir is missing falls back to the old dir.
 *   legacySkillName(name, root?)   old name for a new name (identity otherwise).
 */
import fs from "node:fs";
import path from "node:path";

export const CONFIG_LEGACY = "aeon.yml";
export const CONFIG_NEW = "diel-cloud.yml";
export const DB_LEGACY = "aeon.db";
export const DB_NEW = "diel-cloud.db";
export const UPDATE_STATE_LEGACY = "memory/topics/aeon-update-state.json";
export const UPDATE_STATE_NEW = "memory/topics/diel-cloud-update-state.json";
export const UPDATE_BRANCH_PREFIXES = ["aeon-update/", "diel-cloud-update/"] as const;
export const UPDATE_SYNC_PREFIXES = ["aeon-update/sync-", "diel-cloud-update/sync-"] as const;
export const ENV_PREFIXES = ["DIELCLOUD_", "AEON_"] as const;
export const ALIASES_FILE = "scripts/lib/skill-aliases.json";

/** Built-in copy of scripts/lib/skill-aliases.json (names.test.ts checks they match). */
export const SKILL_ALIASES: Readonly<Record<string, string>> = Object.freeze({
  "aeon-update": "diel-cloud-update",
  "aeon-doctor": "diel-cloud-doctor",
  "weekly-aeoncard": "weekly-card",
});

type Env = Record<string, string | undefined>;

export function envName(suffix: string, env: Env = process.env): string | undefined {
  for (const prefix of ENV_PREFIXES) {
    const v = env[prefix + suffix];
    if (v) return v;
  }
  return undefined;
}

function fromRoot(root: string, p: string): string {
  return path.isAbsolute(p) ? p : path.join(root, p);
}

function isFile(p: string): boolean {
  try {
    return fs.statSync(p).isFile();
  } catch {
    return false;
  }
}

export function configFileName(root: string): string {
  return isFile(path.join(root, CONFIG_LEGACY)) ? CONFIG_LEGACY : CONFIG_NEW;
}

export function configPath(root: string, env: Env = process.env): string {
  for (const key of ["DIELCLOUD_CONFIG", "AEON_YML_PATH", "AEON_YML"]) {
    const v = env[key];
    if (v) return fromRoot(root, v);
  }
  return path.join(root, configFileName(root));
}

export function dbPath(root: string, env: Env = process.env): string {
  for (const key of ["DIELCLOUD_DB", "AEON_DB"]) {
    const v = env[key];
    if (v) return fromRoot(root, v);
  }
  const legacy = path.join(root, DB_LEGACY);
  return fs.existsSync(legacy) ? legacy : path.join(root, DB_NEW);
}

export function bothConfigs(root: string): boolean {
  return isFile(path.join(root, CONFIG_LEGACY)) && isFile(path.join(root, CONFIG_NEW));
}

export function configWarning(root: string): string | null {
  if (!bothConfigs(root)) return null;
  return `both ${CONFIG_LEGACY} and ${CONFIG_NEW} exist: ${CONFIG_LEGACY} is the one in use; remove ${CONFIG_NEW} or migrate to it`;
}

export function updateStateReadPath(root: string): string {
  const fresh = path.join(root, UPDATE_STATE_NEW);
  if (isFile(fresh)) return fresh;
  const legacy = path.join(root, UPDATE_STATE_LEGACY);
  return isFile(legacy) ? legacy : fresh;
}

export function isUpdateBranch(branch: string): boolean {
  return UPDATE_BRANCH_PREFIXES.some((p) => branch.startsWith(p));
}

export function isUpdateSyncBranch(branch: string): boolean {
  return UPDATE_SYNC_PREFIXES.some((p) => branch.startsWith(p));
}

export function loadAliases(root?: string): Record<string, string> {
  if (root) {
    try {
      const raw = JSON.parse(fs.readFileSync(path.join(root, ALIASES_FILE), "utf8"))?.aliases;
      if (raw && typeof raw === "object") {
        const out: Record<string, string> = {};
        for (const [k, v] of Object.entries(raw)) if (typeof v === "string") out[k] = v;
        return out;
      }
    } catch {
      // fall through to the built-in copy
    }
  }
  return { ...SKILL_ALIASES };
}

export function skillAlias(name: string, root?: string): string {
  return loadAliases(root)[name] ?? name;
}

function hasSkill(root: string, name: string): boolean {
  return isFile(path.join(root, "skills", name, "SKILL.md"));
}

export function skillName(name: string, root: string): string {
  const aliases = loadAliases(root);
  const fresh = aliases[name];
  if (fresh) return hasSkill(root, fresh) ? fresh : name;
  for (const [old, n] of Object.entries(aliases)) {
    if (n === name && !hasSkill(root, name) && hasSkill(root, old)) return old;
  }
  return name;
}

export function legacySkillName(name: string, root?: string): string {
  for (const [old, n] of Object.entries(loadAliases(root))) if (n === name) return old;
  return name;
}
