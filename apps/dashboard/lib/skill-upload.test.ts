/**
 * Tests for apps/dashboard/lib/skill-upload.ts - naming an uploaded skill.
 *
 * Run with:  node --import tsx --test apps/dashboard/lib/skill-upload.test.ts
 */
import { describe, it } from "node:test";
import { strict as assert } from "node:assert";

import { assertSkillDestPath, deriveSkillName, isOsJunk } from "./skill-upload";

const file = (path: string, content = "---\nname: Fleet Scorecard\n---\n") => ({ path, content });

describe("deriveSkillName", () => {
  it("slugifies the folder holding SKILL.md", () => {
    assert.deepEqual(deriveSkillName([file("My Skill/SKILL.md")]), { name: "my-skill", prefix: "My Skill/" });
  });

  it("slugifies the innermost folder of a deep path and keeps the real prefix", () => {
    assert.deepEqual(
      deriveSkillName([file("export/Skills/Daily_Brief/SKILL.md"), file("export/Skills/Daily_Brief/a.md")]),
      {
        name: "daily-brief",
        prefix: "export/Skills/Daily_Brief/",
      },
    );
  });

  it("strips a .skill suffix from a folder name", () => {
    assert.equal(deriveSkillName([file("Market Pulse.skill/SKILL.md")]).name, "market-pulse");
  });

  it("names a bare SKILL.md from its frontmatter", () => {
    assert.deepEqual(deriveSkillName([file("SKILL.md")]), { name: "fleet-scorecard", prefix: "" });
  });

  it("names a .skill file from its file name or folder", () => {
    assert.deepEqual(deriveSkillName([file("Hello World.skill")]), { name: "hello-world", prefix: "" });
    assert.deepEqual(deriveSkillName([file("Some Folder/x.skill")]), { name: "some-folder", prefix: "Some Folder/" });
  });

  it("gives no name to a folder that slugifies to nothing", () => {
    assert.equal(deriveSkillName([file("???/SKILL.md")]).name, "");
  });

  it("finds no name without a skill file", () => {
    assert.deepEqual(deriveSkillName([file("README.md")]), { name: "", prefix: "" });
  });
});

describe("assertSkillDestPath", () => {
  it("maps a relative upload path under skills/<name>/", () => {
    assert.equal(assertSkillDestPath("demo", "SKILL.md"), "skills/demo/SKILL.md");
    assert.equal(assertSkillDestPath("demo", "./refs/a b.md"), "skills/demo/refs/a b.md");
  });

  it("rejects traversal and absolute paths", () => {
    for (const p of ["../x.md", "a/../../x.md", "/etc/passwd", ""]) {
      assert.equal(assertSkillDestPath("demo", p), null, p);
    }
  });

  // createFile rejects these too; the route checks every file with this before
  // writing any, so one bad name can't leave a half-written skill folder.
  it("rejects backslashes and control characters", () => {
    for (const p of ["a\\b.md", "a\nb.md", "a\u0000b.md", "a\u001fb.md"]) {
      assert.equal(assertSkillDestPath("demo", p), null, JSON.stringify(p));
    }
  });
});

// The route skips these before the path check, so a folder carrying the macOS
// custom-icon file (`Icon\r`) still uploads.
describe("isOsJunk", () => {
  it("flags OS metadata files", () => {
    for (const p of [
      "Icon\r",
      "refs/Icon\r",
      ".DS_Store",
      "a/._SKILL.md",
      "__MACOSX/x/SKILL.md",
      "Thumbs.db",
      "desktop.ini",
    ]) {
      assert.equal(isOsJunk(p), true, JSON.stringify(p));
    }
  });

  it("keeps skill files", () => {
    for (const p of ["SKILL.md", "Icon.png", "refs/.env.example", "scripts/run.sh"]) {
      assert.equal(isOsJunk(p), false, p);
    }
  });
});
