---
title: The Diel Cloud setup skill
description: The operator-facing agent skill that sets up, schedules, edits, and debugs your Diel Cloud instance from a chat — what it does, its modes, and how to install it in Claude Code or any agent tool that supports Agent Skills.
---

# The Diel Cloud setup skill

Diel Cloud ships an **[Agent Skill](https://code.claude.com/docs/en/skills)** (`SKILL.md`) that turns *"how do I set up / schedule / fix this?"* into a guided chat. It's the fastest way to drive your instance from a chat — you describe what you want in plain language and it runs the right `./diel-cloud` commands for you, with the silent-failure traps already baked in.

It's a portable skill, not tied to one product: [Claude Code](https://claude.com/claude-code) is the primary host (it auto-loads skills from `.claude/skills/`, so it's zero-install there), but the skill is just a `SKILL.md` in the open Agent Skills format — it works with **Claude Code, Codex, Hermes, or OpenClaw**, and any other agent tool that supports skills.

> **This is not a Diel Cloud skill.** The 93 skills under [`skills/`](../skills) run unattended on GitHub Actions. **This** one runs inside *your* agent session on *your* machine - it's the operator's assistant for configuring the instance, not something that runs on a schedule. It doesn't appear in `diel-cloud.yml`, the packs, or the catalog.

## What it does

You don't have to learn `diel-cloud.yml`, cron syntax, or the CLI flags. Mention Diel Cloud (or type `/diel-cloud`) and it picks the right mode:

| Mode | Ask it when you want to… |
|---|---|
| **Start** | Stand up a brand-new instance and get one real notification on your phone, fast (it sends you to [the hosted Diel Cloud dashboard](https://www.aeon.fun/connect) if you'd rather not use a terminal) |
| **Reschedule** | Change when a skill runs, its cadence, or what it focuses on ("move the digest to 7am", "weekdays only") |
| **Unblock** | Figure out why a skill "didn't run" — it walks the ordered checklist (disabled? invalid cron? Actions off? wrong repo?) |
| **Chat → skill** | Turn something you just did in the agent into a scheduled skill |
| **Edit a skill** | Change what an existing skill does — a source, a filter, tone, length |
| **What to turn on** | Pick skills for what you care about, browse packs, install community packs |
| **Strategy & voice** | Set `STRATEGY.md` (the north star) and `soul/` (the voice every run speaks in) |

It knows the things that silently break an instance — an unquoted per-skill `model:` override that is silently ignored, `gh` pointed at the wrong repo, a missing secret — and it verifies as it goes instead of guessing. (The config-side of that knowledge is also enforced continuously by the [`diel-cloud-doctor`](../skills/diel-cloud-doctor/SKILL.md) skill.)

## Install

You need **[`gh`](https://cli.github.com/) authenticated** (`gh auth login`) — the skill drives everything through the GitHub CLI, same as the dashboard.

### Option A — it's already in your repo (zero-install in Claude Code) · recommended

Every Diel Cloud instance ships this skill at [`.claude/skills/diel-cloud/`](../.claude/skills/diel-cloud). Claude Code auto-loads skills from a project's `.claude/skills/`, so there's nothing to install:

1. Open your Diel Cloud repo folder in Claude Code — the [VS Code](https://marketplace.visualstudio.com/items?itemName=anthropic.claude-code) or JetBrains extension, or the `claude` CLI in that directory.
2. Type **`/diel-cloud`** (or just mention Diel Cloud / `diel-cloud.yml` / "schedule a skill") and answer its questions.

### Option B - install as a Claude Code or Codex plugin (from any folder, one command)

The setup skill also ships as a [Claude Code plugin](https://code.claude.com/docs/en/plugins), so you can install it from a marketplace instead of copying files: versioned, and updatable with `/plugin update`.

```
/plugin marketplace add aeonfun/diel-cloud
/plugin install diel-cloud@diel-cloud
```

Then type `/diel-cloud` in any session and point it at your instance when it asks which repo. Update later with `/plugin update diel-cloud@diel-cloud`, or remove it with `/plugin uninstall diel-cloud@diel-cloud`. (The plugin lives in the [`plugin/`](../plugin) subdirectory of this repo, a self-contained copy of the setup skill, so installing it never pulls in the unattended `skills/` catalog.)

The same plugin installs on **Codex** too - it ships a Codex manifest and a repo-scoped marketplace catalog (`.agents/plugins/marketplace.json`):

```
codex plugin marketplace add aeonfun/diel-cloud
codex plugin add diel-cloud@diel-cloud
```

From version 0.2.0, the plugin also bundles the [hosted Diel Cloud MCP connection](https://www.aeon.fun/connect/mcp) and a `get-started` onboarding skill. Sign in with GitHub and choose your agent repo, then ask it to check setup, run a skill, follow a run or read its output. Onboarding names missing keys without reading their values and offers a first `heartbeat` run. Changes to skills, strategy, soul, packs or instance settings require confirmation. Switching reaches only other Diel Cloud repos you allowed when connecting. See the [plugin README](../plugin/README.md).

### Option C - install it globally by hand (use it from any folder)

Prefer to copy files instead of using the plugin? Drop the skill into your personal Claude Code skills directory so `/diel-cloud` works in every session:

```bash
cp -R .claude/skills/diel-cloud ~/.claude/skills/diel-cloud
```

Then open **any** directory in Claude Code and type `/diel-cloud`; point it at your instance when it asks which repo.

### Option D - another agent tool

The skill is a standard `SKILL.md` (plus a `references/` folder). Any agent that supports [Agent Skills](https://code.claude.com/docs/en/skills) — Claude Code, Codex, Hermes, OpenClaw, and others — can use it: drop `.claude/skills/diel-cloud/` into that tool's skills location. Everything it does is plain `gh` + `./diel-cloud` commands, so nothing about it is Claude-Code-specific beyond where the file is loaded from.

## How it relates to the dashboard & CLI

Five front doors, one engine - all of them work on the same repo, `diel-cloud.yml` and secrets (the hosted MCP server never reads or writes secret values):

- **Diel Cloud in your browser** ([www.aeon.fun/connect](https://www.aeon.fun/connect)) - the dashboard, hosted: sign in with GitHub, create your repo, connect a model, pick skills. Nothing to install; best for a first run. See [Quick start](../.github/README.md#quick-start).
- **Hosted MCP** ([www.aeon.fun/connect/mcp](https://www.aeon.fun/connect/mcp)) - drive an existing agent from ChatGPT, Claude, Claude Code or Cursor: add the URL as a connector, sign in with GitHub, then run skills, read output and memory, and edit strategy and soul from the chat. See [Hosted or local?](../apps/mcp-server/README.md#hosted-or-local).
- **Local dashboard** (`./diel-cloud` → `localhost:5555`) - the same click-driven UI, run from your clone.
- **CLI** (`./diel-cloud skills …`, `./diel-cloud secrets …`) — scriptable, `--json`-friendly. See [Command line](../apps/cli/README.md).
- **This skill** (`/diel-cloud` in your agent) — conversational; you say what you want, it runs the CLI and confirms the result.

Use whichever fits the moment — the skill is just the CLI with judgment on top.
