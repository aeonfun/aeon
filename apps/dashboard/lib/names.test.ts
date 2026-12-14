/**
 * Tests for apps/dashboard/lib/names.ts - the old/new name resolver for the
 * Diel Cloud rename (same rules as scripts/lib/names.sh and names.py).
 *
 * Run with:  node --import tsx --test apps/dashboard/lib/names.test.ts
 */
import { describe, it, beforeEach, afterEach } from "node:test";
import { strict as assert } from "node:assert";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  SKILL_ALIASES,
  bothConfigs,
  configFileName,
  configPath,
  configWarning,
  dbPath,
  envName,
  isUpdateBranch,
  isUpdateSyncBranch,
  legacySkillName,
  loadAliases,
  skillAlias,
  skillName,
  updateStateReadPath,
} from "./names";

const REPO = path.resolve(__dirname, "..", "..", "..");

let root = "";
const touch = (rel: string, body = "x\n") => {
  fs.mkdirSync(path.dirname(path.join(root, rel)), { recursive: true });
  fs.writeFileSync(path.join(root, rel), body);
};

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), "names-"));
});
afterEach(() => {
  fs.rmSync(root, { recursive: true, force: true });
});

describe("configPath", () => {
  it("env override wins, new name first, relative from root", () => {
    touch("aeon.yml");
    assert.equal(configPath(root, { DIELCLOUD_CONFIG: "x.yml", AEON_YML: "y.yml" }), path.join(root, "x.yml"));
    assert.equal(configPath(root, { AEON_YML_PATH: "/abs/z.yml" }), "/abs/z.yml");
    assert.equal(configPath(root, { AEON_YML: "y.yml" }), path.join(root, "y.yml"));
  });
  it("legacy aeon.yml wins while present, also next to diel-cloud.yml", () => {
    touch("aeon.yml");
    assert.equal(configPath(root, {}), path.join(root, "aeon.yml"));
    touch("diel-cloud.yml");
    assert.equal(configPath(root, {}), path.join(root, "aeon.yml"));
    assert.equal(configFileName(root), "aeon.yml");
    assert.ok(bothConfigs(root));
    assert.match(configWarning(root) ?? "", /both aeon\.yml and diel-cloud\.yml exist/);
  });
  it("diel-cloud.yml when alone (and when neither exists)", () => {
    assert.equal(configPath(root, {}), path.join(root, "diel-cloud.yml"));
    touch("diel-cloud.yml");
    assert.equal(configPath(root, {}), path.join(root, "diel-cloud.yml"));
    assert.equal(configWarning(root), null);
  });
});

describe("dbPath, state path, branches, env", () => {
  it("db legacy wins while present", () => {
    assert.equal(dbPath(root, {}), path.join(root, "diel-cloud.db"));
    touch("aeon.db");
    assert.equal(dbPath(root, {}), path.join(root, "aeon.db"));
    assert.equal(dbPath(root, { DIELCLOUD_DB: "d.db" }), path.join(root, "d.db"));
  });
  it("state is read new, then old", () => {
    const fresh = path.join(root, "memory/topics/diel-cloud-update-state.json");
    const legacy = path.join(root, "memory/topics/aeon-update-state.json");
    assert.equal(updateStateReadPath(root), fresh);
    touch("memory/topics/aeon-update-state.json", "{}");
    assert.equal(updateStateReadPath(root), legacy);
    touch("memory/topics/diel-cloud-update-state.json", "{}");
    assert.equal(updateStateReadPath(root), fresh);
  });
  it("both branch prefixes", () => {
    assert.ok(isUpdateBranch("aeon-update/sync-abc1234"));
    assert.ok(isUpdateBranch("diel-cloud-update/migrate-names"));
    assert.ok(isUpdateSyncBranch("diel-cloud-update/sync-abc1234"));
    assert.ok(!isUpdateSyncBranch("diel-cloud-update/migrate-names"));
    assert.ok(!isUpdateBranch("main"));
  });
  it("DIELCLOUD_ then AEON_, empty is unset", () => {
    assert.equal(envName("MODEL", { DIELCLOUD_MODEL: "a", AEON_MODEL: "b" }), "a");
    assert.equal(envName("MODEL", { DIELCLOUD_MODEL: "", AEON_MODEL: "b" }), "b");
    assert.equal(envName("MODEL", {}), undefined);
  });
});

describe("skill aliases", () => {
  it("built-in copy matches scripts/lib/skill-aliases.json", () => {
    const file = JSON.parse(fs.readFileSync(path.join(REPO, "scripts/lib/skill-aliases.json"), "utf8"));
    assert.deepEqual(file.aliases, { ...SKILL_ALIASES });
    assert.deepEqual(loadAliases(REPO), { ...SKILL_ALIASES });
  });
  it("old key runs the new skill when present, old dir otherwise", () => {
    touch("skills/aeon-update/SKILL.md");
    assert.equal(skillName("aeon-update", root), "aeon-update");
    touch("skills/diel-cloud-update/SKILL.md");
    assert.equal(skillName("aeon-update", root), "diel-cloud-update");
    assert.equal(skillName("weekly-aeoncard", root), "weekly-aeoncard");
    assert.equal(skillName("unrelated", root), "unrelated");
  });
  it("new key falls back to the old dir when the new one is missing", () => {
    touch("skills/aeon-doctor/SKILL.md");
    assert.equal(skillName("diel-cloud-doctor", root), "aeon-doctor");
    assert.equal(skillAlias("aeon-doctor"), "diel-cloud-doctor");
    assert.equal(legacySkillName("weekly-card"), "weekly-aeoncard");
  });
});
