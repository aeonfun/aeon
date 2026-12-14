---
layout: default
title: Community Skill Packs
---

# Community Skill Packs

A **skill pack** is a third-party collection of Diel Cloud skills that lives in its own GitHub repo. Packs let domain experts ship curated bundles (financial intelligence, on-chain analysis, devops, niche research workflows) without fighting Diel Cloud's core release cadence.

This page documents the **install protocol** — the `skills-pack.json` manifest format and the `bin/install-skill-pack` CLI that consumes it.

---

## Browse the registry

```bash
bin/install-skill-pack --list
```

Prints every pack declared in `catalog/skill-packs.json` — repo, skill count, trust badge, one-line description. Trusted-source packs are marked with `*` (security scan skipped, format check still runs). The script reads the local `catalog/skill-packs.json` when present and falls back to fetching the file from `https://raw.githubusercontent.com/aeonfun/diel-cloud/main/catalog/skill-packs.json` when it isn't.

## One-command install

```bash
bin/install-skill-pack clawhunter/clawhunter-skills
```

That single command:

1. Downloads the pack tarball from GitHub
2. Parses `skills-pack.json` from the pack root
3. Runs the security scanner against each declared `SKILL.md`
4. Prompts on any HIGH-severity findings (or fails closed when `--yes` / `--force` aren't passed in non-interactive contexts)
5. Copies skills into `skills/`
6. Records provenance in `skills.lock`
7. Adds catalog rows to `skills.json`
8. Inserts entries into `diel-cloud.yml` (disabled by default — operator must enable explicitly)

An install never replaces a skill that came from somewhere else. If `skills/<slug>` already exists, the installer goes ahead only when `skills.lock` records that skill as installed from the same repo (an update of your own install). A first-party skill, a skill from another pack, or a directory `skills.lock` knows nothing about is refused, and `--force` does not change that: it accepts a scan finding, it does not authorise deleting another skill. To replace one on purpose, remove the directory first. `bin/add-skill` follows the same rule.

The slug `security` is reserved, in any letter case. `skills/security` holds `trusted-sources.txt`, the list of sources that skip the security scan, so neither installer will create or replace that directory, whether or not it exists yet.

Run `bin/install-skill-pack --help` for the full flag list.

---

## skills-pack.json schema

The manifest lives at the pack root (or under `--path <subdir>` if the pack is nested):

```json
{
  "name": "Pack Name",
  "version": "1.0",
  "description": "One-line summary of what the pack offers",
  "author": "github-handle-or-name",
  "license": "MIT",
  "homepage": "https://example.com/pack-home",
  "skills": [
    {
      "slug": "skill-name",
      "path": "skills/skill-name",
      "description": "What this skill does",
      "category": "basics",
      "schedule": "0 12 * * *",
      "default_enabled": false,
      "secrets_required": ["VENICE_API_KEY"],
      "secrets_optional": ["VENICE_MODEL"],
      "capabilities": ["external_api", "writes_external_host"]
    }
  ]
}
```

### Field reference

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `name` | string | recommended | Human-readable pack name. Falls back to repo name. |
| `version` | string | recommended | Pack release version (semver-flavored is fine; not enforced). |
| `description` | string | recommended | One-line summary shown by `--list`. |
| `author` | string | recommended | Maintainer handle, surfaced in `skills.lock` and pack listings. |
| `license` | string | optional | SPDX identifier (e.g. `MIT`, `Apache-2.0`). |
| `homepage` | string | optional | Project page, docs, or Twitter handle. |
| `skills[]` | array | **required** | At least one entry. |
| `skills[].slug` | string | **required** | Diel Cloud skill slug. Must match `[A-Za-z0-9_-]+`. Used as the directory name under `skills/`. |
| `skills[].path` | string | optional | Path to the skill's **directory** inside the pack repo (relative). Defaults to `skills/<slug>`. May not contain `..`. A path ending in `/SKILL.md` is accepted and its parent directory used, but write the directory. |
| `skills[].description` | string | optional | Falls back to the SKILL.md frontmatter `description:`. |
| `skills[].category` | string | optional | One of `core`, `evolution`, `basics`, `dev`, `crypto`, `productivity` (the vocabulary `scripts/check-skill-categories.sh` enforces). Defaults to `other` (the catch-all) in `skills.json`. |
| `skills[].schedule` | string | optional | Cron string written into `diel-cloud.yml`. Default `0 12 * * *`. Must be 5 cron fields, `workflow_dispatch`, or `reactive`: the installer rewrites `hourly`/`daily`/`weekly`/`monthly`/`yearly` (and `@daily` style) to their standard cron and anything else to the default, with a warning, and `validate-pack.sh` flags both. |
| `skills[].default_enabled` | boolean | optional | If `true`, the skill is added to `diel-cloud.yml` with `enabled: true`. Default `false` (operator opts in explicitly). |
| `skills[].secrets_required` | string[] | optional | Env vars the skill **cannot run without** (e.g. API keys). `install-skill-pack` warns loudly when any are unset before the first scheduled run, but does **not** gate the install — an operator may install dry-run or wire the secret afterward. |
| `skills[].secrets_optional` | string[] | optional | Env vars that tune behaviour but aren't required (e.g. a model override). Surfaced at install for visibility; informational only. |
| `skills[].capabilities` | string[] | optional | Self-declared blast-radius hints. **Locked taxonomy** — one or more of `read_only`, `external_api`, `writes_external_host`, `onchain_writes`, `agent_messaging`, `sends_notifications`. Surfaced in `install-skill-pack` listings; unknown values are rejected with an error pointing at [docs/CAPABILITIES.md](CAPABILITIES.md). |

### What's enforced

- `slug` must look like a slug — no `/`, `..`, or whitespace. Invalid slugs abort the install before any file is written.
- `path` may not contain `..`. Pack maintainers can't reach outside their own repo tarball.
- The manifest must be valid JSON. Parse failures abort cleanly.

### Fallback when no manifest exists

If the pack repo has no `skills-pack.json`, `install-skill-pack` falls back to scanning `skills/*/SKILL.md` and installs each discovered skill with the defaults above (`schedule = "0 12 * * *"`, `default_enabled = false`, `category = "other"`). This means existing repos that follow the `skills/<name>/SKILL.md` convention work out of the box — adding a manifest is an optional upgrade that lets the pack maintainer name and version the bundle.

---

## Worked example

A minimal pack repo `acme/diel-cloud-research-pack` might look like:

```
.
├── README.md
├── skills-pack.json
└── skills/
    ├── arxiv-watcher/
    │   └── SKILL.md
    └── citation-graph/
        └── SKILL.md
```

With this manifest:

```json
{
  "name": "Acme Research Pack",
  "version": "0.2.0",
  "description": "arXiv watch + citation-graph traversal",
  "author": "acme-research",
  "license": "MIT",
  "skills": [
    {
      "slug": "arxiv-watcher",
      "description": "arXiv digest filtered by interest profile",
      "category": "basics",
      "schedule": "0 8 * * *"
    },
    {
      "slug": "citation-graph",
      "description": "Walks BFS over citations from a seed paper",
      "category": "basics",
      "schedule": "0 9 * * 1"
    }
  ]
}
```

An operator installs the pack with:

```bash
bin/install-skill-pack acme/diel-cloud-research-pack
```

The two skills land in `skills/arxiv-watcher` and `skills/citation-graph`, with rows added to `skills.json`, entries appended to `diel-cloud.yml` (disabled), and provenance recorded in `skills.lock`. The operator then sets `enabled: true` on whichever skills they want scheduled.

---

## Trust model

`install-skill-pack` runs the same security scanner as `bin/add-skill` (`scripts/skill-scan.sh`) on each skill's whole folder: `SKILL.md` and every text file it ships, such as `references/`, `templates/` and helper scripts, whatever the extension. Binary files are skipped; a folder over 500 text files or a file over 1 MiB fails the scan. Behavior:

- **Trusted source** (listed in `skills/security/trusted-sources.txt` as either `owner` or `owner/repo`) — the deep content scan is skipped. Format validation still applies.
- **Untrusted source, clean scan** — install proceeds.
- **Untrusted source, HIGH findings** — install pauses. Interactive runs prompt `y/N`. Non-interactive runs require `--yes` (accept anyway) or `--force` (skip the check entirely). Without either, the skill is blocked.

The operator is always the trust boundary. The install script does not auto-trust packs based on manifest claims.

---

## Pack maintainers: publishing checklist

1. Repo is public with a clear license file.
2. Each skill has a `SKILL.md` in `skills/<slug>/SKILL.md`.
3. Skills follow Diel Cloud's `SKILL.md` conventions (frontmatter `name:`, `description:`, etc.).
   Include a **`category:`** from Diel Cloud's vocabulary - `core`, `evolution`,
   `basics`, `dev`, `crypto`, `productivity`. Installed skills are grouped under
   the dashboard's **Installed** pack regardless, but the category is what the
   catalog records and what the operator sees; a missing or invented one shows
   up as `other`. The pack's own `skills[].category` is metadata for the
   installer - the `SKILL.md` frontmatter is what `skills.json` reads.
4. `skills-pack.json` declares every skill the pack intends to install. Skills present in `skills/` but missing from the manifest are not installed.
5. Optional but encouraged: a `README.md` that names each skill, explains scheduling assumptions, and lists any required environment variables.
6. Run `./scripts/validate-pack.sh /path/to/your-pack-dir` (from a Diel Cloud checkout) to pre-flight the pack locally — it runs the same structural invariants `install-skill-pack` enforces (valid `skills-pack.json`, clean slugs, no `..` in paths, present per-skill `SKILL.md`, locked-taxonomy capabilities) and exits non-zero on any blocking error. Add `--path <subdir>` if `skills-pack.json` is nested.
7. Open a PR against `aeonfun/diel-cloud` that does **two** things in one diff: adds a row to the [Listed packs](#listed-packs) table at the bottom of this file, AND adds a matching entry to `catalog/skill-packs.json` (the machine-readable registry - see schema below).

---

## skill-packs.json (community registry)

`catalog/skill-packs.json` is the machine-readable mirror of the [Listed packs](#listed-packs) table below. `bin/install-skill-pack --list` reads it; future tooling (dashboards, third-party indexers) can read it without scraping the README.

### Registry schema

```json
{
  "version": "1.0",
  "updated": "2026-05-23",
  "description": "Machine-readable registry of community skill packs ...",
  "packs": [
    {
      "repo": "owner/repo",
      "name": "Pack Name",
      "description": "One-line summary",
      "author": "github-handle-or-name",
      "license": "MIT",
      "homepage": "https://...",
      "category": "dev",
      "trust_level": "trusted|community",
      "skills": ["slug-1", "slug-2"],
      "secrets_required": ["VENICE_API_KEY"],
      "capabilities": ["external_api", "writes_external_host"]
    }
  ]
}
```

### Field reference

| Field | Type | Required | Notes |
|-------|------|----------|-------|
| `repo` | string | **required** | `owner/repo` — the GitHub repo holding the pack. |
| `name` | string | recommended | Human-readable display name. Falls back to repo name. |
| `description` | string | recommended | One-line summary shown by `--list`. |
| `author` | string | recommended | Maintainer handle or org. |
| `license` | string | optional | SPDX identifier. |
| `homepage` | string | optional | Project page or docs link. |
| `category` | string | optional | Free-form discovery tag for the pack (e.g. `dev`, `crypto`, `research`); not validated. Per-skill categories are what group skills into packs. |
| `trust_level` | string | optional | `trusted` (also requires the source in `skills/security/trusted-sources.txt`) or `community`. Default `community`. Listing here is a discovery hint — the actual scan-bypass behaviour is decided by the trusted-sources file. |
| `skills[]` | array | **required** | Slugs the pack ships. Mirror the pack's own `skills-pack.json`. |
| `secrets_required` | string[] | optional | Aggregated list of env vars the pack's skills declare as required. Drives the `bin/install-skill-pack --list --no-secrets` filter, which hides any pack with a non-empty `secrets_required`. Keep this in sync with the union of `skills[].secrets_required` in the pack's own `skills-pack.json`. |
| `capabilities` | string[] | optional | Aggregated blast-radius hints across the pack's skills. **Locked taxonomy** — see [docs/CAPABILITIES.md](CAPABILITIES.md) for the six allowed values and how to choose. List-only metadata: surfaces as `[caps: ...]` on `bin/install-skill-pack --list` and is taxonomy-validated at print time; not read by install (per-skill `skills[].capabilities` in the pack's own `skills-pack.json` is the source of truth at install time). Keep this in sync with the union of `skills[].capabilities`. |

### Why two files (Listed packs table + skill-packs.json)?

- The Listed packs table is for humans browsing GitHub.
- `skill-packs.json` is for tooling: `bin/install-skill-pack --list`, dashboard widgets, third-party crawlers, future package-resolver tooling.

Pack maintainers update both in the same PR so the two surfaces stay in lockstep.

### CI validates both (run it before you open the PR)

`ci-skill-packs` gates every PR that touches the registry or this file:

```bash
node scripts/validate-skill-packs.mjs
```

It fails the PR on registry shape (unparseable JSON, a `repo` that isn't
`owner/repo`, an empty or duplicated `skills[]`, a `trust_level` outside
`trusted|community`, a capability outside the [locked taxonomy](CAPABILITIES.md),
a `secrets_required` entry that isn't an env var name) and on table parity with
the [Listed packs](#listed-packs) table in this file (an entry with no table row
or a row with no entry, a skill count that disagrees with `skills[]`, a `--path`
flag that disagrees with the registry's `path`). A missing table fails the gate
too, rather than skipping the parity check.

Two things to know:

- **`trust_level: trusted` must be earned.** `--list` prints its trust badge from
  this registry, but the installer decides the real scan bypass from
  `skills/security/trusted-sources.txt`. A `trusted` entry that isn't in that
  file advertises "security scan skipped" without ever getting it, so the gate
  rejects it. Community packs use `trust_level: community`.
- **A subdirectory pack needs its `--path` in the table row.** If your registry
  entry sets `path`, the table row has to show the matching
  (`` `--path <dir>` ``) flag, otherwise the command a reader copies out of the
  table installs the wrong subtree.

Missing recommended fields (`name`, `description`, `author`) and unrecognised
fields warn rather than fail.

---

## Listed packs

Community skill packs live in their own repos and install as one bundle. The authoritative registry is [`catalog/skill-packs.json`](../catalog/skill-packs.json); the human-readable list:

| Pack | Skills | Description |
|------|--------|-------------|
| [clawhunter-skills](https://github.com/clawhunter/clawhunter-skills) | 2 | Aggregates and AI-triages crypto bounties across venues; paid research/create tools settle via x402. |
| [Charon for AEON](https://github.com/CharonAI-code/charon/tree/main/skills/aeon) (`--path skills/aeon`) | 2 | Repo-local policy enforcement for AEON runs, with natural-language policy management. |
| [AI2Human Create Task](https://github.com/richard7463/ai2human-aeon-skill-pack) | 1 | Route a blocked human step to AI2Human: dispatch human execution, then follow the proof, verify, settle loop before USDC payout. |
| [aeon-skill-pack-skim](https://github.com/JessieJanie/aeon-skill-pack-skim) | 1 | Pay-per-call clean web reads via Skim x402: any URL to markdown ~4x smaller than raw HTML, $0.002 USDC on Base, no API key. |
| [CultOS Aeon Skills](https://github.com/thesmithdao/cultos-aeon-skills) | 1 | Read-only exact-commit pull-request reviews for CultOS ACP jobs. |
| [aeon-skill-pack-farcaster](https://github.com/amritmirch/aeon-skill-pack-farcaster) | 1 | Publish to Farcaster via Neynar: drafted for review, posted behind a kill-switch, daily cap, dedup ledger, and a 1024-byte protocol check. |
| [aeon-skill-pack-spoolis](https://github.com/jsfranklin221/aeon-skill-pack-spoolis) | 1 | Verify delivered work against acceptance criteria: signed Outcome Receipt, per-unit earned value, chain verdict. Keyless sandbox. |
| [aeon-skill-pack-claim-audit](https://github.com/richard7463/aeon-skill-pack-claim-audit) | 1 | Check whether what your instance reported is true: re-verify every claim at its source, grade E0-E4. |
| [Messaging Pack](https://github.com/Svector-anu/aeon-messaging-pack) | 1 | Keep product copy plain and clear: weekly rewrites against a messaging playbook, adoption tracking, and one lesson a week from the best sites. Read-only. |
| [Epoch Pack](https://github.com/Svector-anu/epoch) | 4 | Your unattended software engineer inside your Diel Cloud: spec, build, review, prove and a merge-ready verdict, each pinned to one commit. Opens PRs; you merge. |
| [bon travail Pack](https://github.com/Svector-anu/bon-travail/tree/main/aeon) (`--path aeon`) | 2 | Agents find broken code and pay humans to fix it: sweep CI, verify fixes against the repo's own tests, pay in USDC on Arc, and investigate repeated failures. |
| [Sentinel Pack](https://github.com/sentinelhood/robinhood-sentinel) | 10 | Robinhood Chain (4663) and Pons beyond the token transfers `onchain-monitor` reports: address diffs, Aeon v4 hook usage, an on-chain check of every hook registry address, a drift check of this registry against each pack's own manifest, lookalike launches, one-shot token checks (including whether the deployer still holds its own launch buy), repeat deployers, graduations to a locked v4 pool, which v4 pool is the official one after graduation, and the busiest bonding curves. Keyless, read-only. |
| [Cohesivity](https://github.com/AragAgg/aeon-skill-pack-cohesivity) | 1 | Build a small web app and deploy it to a live URL on Cohesivity, a headless backend for AI agents. Free 72-hour tenant, no API keys or signups required to get started. |
| [Lazybrief](https://github.com/NurstarK/lazybrief) | 1 | Overnight do-it-later inbox: dump links, notes and todos all day; a local Gemma (via Ollama) sorts them into a five-line morning brief through `./notify`. No keys, nothing leaves the machine. Self-hosted runner or local run only. |
| [Vauban Pack](https://github.com/vaubandev/vauban/tree/main/aeon) (`--path aeon`) | 1 | Read-only view of a Vauban vault on Robinhood Chain: the sheet it enforces, caps left and the largest move they allow now, moves held at the gate, what changed since last run (including ownership offers and a new agent key), a dry-run ruling on one call, and a check of its own settings. Never signs. |
| [YUSA Pack](https://github.com/yusasecurity/yusa) | 1 | Scan installed skills for instructions hidden from you: Unicode TAG smuggling, zero-width, look-alike letters. |
| [Bowmark Pack](https://github.com/bowmark-ai/skill/tree/main/aeon) (`--path aeon`) | 1 | Scheduled reads of live websites through Bowmark: watch any page and get told what changed. |
| [PhantomOperator Aeon Skill Pack](https://github.com/normancomics/phantomoperator-aeon-pack) | 1 | Authorized privacy and public-exposure checks through PhantomOperator, with documented Base x402 spend limits. |
| [SpecStream Pack](https://github.com/specstream/search-web-skill/tree/main/aeon) (`--path aeon`) | 1 | Live web search through the SpecStream Search API: a short answer with the page it was read from, then ranked sources. Needs a paid SpecStream API key (new accounts start with $10 of credit). |
| [Orric, by Breakra](https://github.com/danbuildss/orric-aeon) | 3 | API-contract checks: watch OpenAPI specs, PR comments on spec changes in your own repos, and breaking changes shipped as patch/minor releases, with deterministic Breakra verdicts. |
| [WebRouter Pack](https://github.com/yogev-nimble/aeon-skill-pack-webrouter) | 1 | Keyless web search and page reads through WebRouter: a sourced digest from whichever free backend answers, with a WebSearch fallback. No API key. |
| [Enclaus Pack](https://github.com/enclaus/aeon-skills) | 2 | Exploit checks on live Robinhood Chain (4663) contracts: a free, keyless check by address with its limits, and a sealed proof-of-exploit task draft that runs on a pinned fork of the real state and that a human posts and funds. Read-only, never signs. |
