/**
 * Tests for the repo-path and owner/name checks in apps/dashboard/lib/github.ts
 * that keep a crafted path off the local disk outside the repo and off any
 * api.github.com endpoint other than the repo's contents API.
 *
 * Run with:  node --import tsx --test apps/dashboard/lib/github-paths.test.ts
 */
import { test, after } from "node:test";
import assert from "node:assert/strict";
import {
  configFile,
  createFile,
  getFileContent,
  getRemoteDirectory,
  getRemoteFileContent,
  isSafeRepoPath,
  isValidRepoSlug,
  updateFile,
} from "./github";

const saved = { token: process.env.GITHUB_TOKEN, repo: process.env.GITHUB_REPO, fetch: globalThis.fetch };
after(() => {
  if (saved.token === undefined) delete process.env.GITHUB_TOKEN;
  else process.env.GITHUB_TOKEN = saved.token;
  if (saved.repo === undefined) delete process.env.GITHUB_REPO;
  else process.env.GITHUB_REPO = saved.repo;
  globalThis.fetch = saved.fetch;
});

test("repo-relative paths the dashboard uses are accepted", () => {
  for (const p of [
    "aeon.yml",
    "skills/foo/SKILL.md",
    "soul/examples/good-outputs.md",
    ".mcp.json",
    "a/my file.py",
    "x/..y",
  ]) {
    assert.equal(isSafeRepoPath(p), true, p);
  }
});

test("traversal, absolute, empty and odd paths are rejected", () => {
  for (const p of [
    "",
    "/etc/passwd",
    "../x",
    "skills/../../user",
    "a/./b",
    "a//b",
    "a/",
    "a\\b",
    "..",
    ".",
    "a/b\n",
    "a\u0000b",
  ]) {
    assert.equal(isSafeRepoPath(p), false, JSON.stringify(p));
  }
});

test("the path check stays fast on long hostile input", () => {
  const start = Date.now();
  isSafeRepoPath("a/".repeat(50_000) + "\\");
  assert.ok(Date.now() - start < 200);
});

test("owner/name slugs are checked", () => {
  assert.equal(isValidRepoSlug("aeonfun/soul.md"), true);
  assert.equal(isValidRepoSlug("my-org/my_repo.x"), true);
  for (const r of ["aeonfun", "a/b/c", "a/..", "a/.", "../x", "evil.com/x", "a/b?x", "a@b/c"]) {
    assert.equal(isValidRepoSlug(r), false, r);
  }
});

test("hosted reads and writes only hit the repo contents API on api.github.com", async () => {
  process.env.GITHUB_TOKEN = "t";
  process.env.GITHUB_REPO = "owner/repo";
  const urls: string[] = [];
  globalThis.fetch = (async (url: string | URL) => {
    urls.push(String(url));
    return new Response(
      JSON.stringify({ content: Buffer.from("hi").toString("base64"), sha: "s", encoding: "base64" }),
      {
        status: 200,
      },
    );
  }) as typeof fetch;

  assert.equal((await getFileContent("skills/a b/SKILL.md")).content, "hi");
  await updateFile("aeon.yml", "x", "s", "m");
  assert.equal(await getRemoteFileContent("aeonfun/soul.md", "examples/x/SOUL.md"), "hi");
  assert.deepEqual(urls, [
    "https://api.github.com/repos/owner/repo/contents/skills/a%20b/SKILL.md",
    "https://api.github.com/repos/owner/repo/contents/aeon.yml",
    "https://api.github.com/repos/aeonfun/soul.md/contents/examples/x/SOUL.md",
  ]);

  await assert.rejects(getFileContent("../../user"), /invalid path/);
  await assert.rejects(updateFile("/abs", "x", "s", "m"), /invalid path/);
  await assert.rejects(getRemoteFileContent("evil.com/x", "a"), /invalid repo/);
  assert.equal(urls.length, 3);
});

test("a GITHUB_REPO with a trailing newline still works; bad remote args are still rejected", async () => {
  process.env.GITHUB_TOKEN = "t";
  process.env.GITHUB_REPO = "owner/repo\n";
  const urls: string[] = [];
  globalThis.fetch = (async (url: string | URL) => {
    urls.push(String(url));
    return new Response(
      JSON.stringify({ content: Buffer.from("hi").toString("base64"), sha: "s", encoding: "base64" }),
      {
        status: 200,
      },
    );
  }) as typeof fetch;

  assert.equal((await getFileContent("aeon.yml")).content, "hi");
  assert.deepEqual(urls, ["https://api.github.com/repos/owner/repo/contents/aeon.yml"]);

  await assert.rejects(getRemoteDirectory("evil.com/x", ""), /invalid repo/);
  await assert.rejects(getRemoteDirectory("aeonfun/soul.md", "../x"), /invalid path/);
  await assert.rejects(getRemoteFileContent("aeonfun/soul.md", ""), /invalid path/);
  await assert.rejects(createFile("skills/a\\b.md", "x", "m"), /invalid path/);
  assert.equal(urls.length, 1);
});

test("hosted configFile: aeon.yml while it exists, else diel-cloud.yml, other errors throw", async () => {
  process.env.GITHUB_TOKEN = "t";
  process.env.GITHUB_REPO = "owner/repo";
  let status = 200;
  const urls: string[] = [];
  globalThis.fetch = (async (url: string | URL) => {
    urls.push(String(url));
    return new Response("{}", { status });
  }) as typeof fetch;
  assert.equal(await configFile(), "aeon.yml");
  status = 404;
  assert.equal(await configFile(), "diel-cloud.yml");
  status = 500;
  await assert.rejects(configFile(), /GitHub API 500/);
  assert.deepEqual(new Set(urls), new Set(["https://api.github.com/repos/owner/repo/contents/aeon.yml"]));
});
