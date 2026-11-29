---
title: Configuration & advanced reference
description: Runtime and configuration reference for Aeon — scheduling, chaining, reactive triggers, capability modes, MCP, LLM gateways, strategy and soul, and the security/access controls. Moved out of the README to keep it readable.
---

# Configuration & advanced reference

Everything here is optional. Aeon runs fine without any of it. The [README](../.github/README.md) covers setup; this is the deeper reference it links to.

## Skill chaining

Chain skills so outputs flow between them. Chains run as separate GitHub Actions workflow steps via `chain-runner.yml`:

```yaml
chains:
  digest-pipeline:
    schedule: "0 7 * * *"
    on_error: fail-fast       # or: continue
    steps:
      - { parallel: [token-movers, github-trending] }   # run concurrently
      - { skill: digest, consume: [token-movers, github-trending] }   # runs after; outputs injected
```

Each step runs as a separate workflow dispatch; outputs are saved to `output/.chains/{skill}.md` and injected into downstream steps that `consume:` them. `fail-fast` aborts on any failure, `continue` keeps going.

> **Note:** write every multi-key chain step in flow-brace form on one line - `- { skill: review, consume: [draft], when: "score > 3" }` - as in the examples here and in `aeon.yml`. The bare `- skill: review, consume: [...]` form is not valid YAML (the second `:` trips the parser, including the dashboard's), so keep it out of comments too, where it gets copied and uncommented.

### Conditional routing (`when:`)

A step can run only when a condition holds for the score of the skill it consumes. Aeon already scores every run 1-5 with Haiku (`memory/skill-health/<skill>.json`); `when:` turns that number into a branch:

```yaml
chains:
  editorial:
    schedule: "0 9 * * *"
    max_dispatches: 10           # optional; hard-caps total dispatches (default 10)
    steps:
      - { skill: draft }
      - { skill: review, consume: [draft] }
      - { skill: polish,  consume: [review], when: "score > 3" }    # good draft -> polish
      - { skill: rewrite, consume: [review], when: "score <= 3" }   # weak draft -> rewrite
```

- **Operators:** `== != < > <= >=`. Equality compares as strings; ordering (`< <= > >=`) requires an integer on both sides and fails loudly otherwise (no `"10" < "9"` surprises).
- **The score** is the consumed skill's latest quality score (the first skill in `consume:`, or the previous step's skill if the step has no `consume:`).
- **A `when:` whose key is missing does not fire** - the step is skipped, not failed. So every routing path must either produce a score or fall through to an unconditional step; a chain where every branch is skipped is a no-op, not an error.
- **Invalid expressions are rejected at config time** by `validate-config.js` (in CI), not at 3am.
- **`max_dispatches:`** caps the chain's total dispatches (default 10). A chain that trips it hard-fails with the step sequence - the budget replaces chassis's `pkill`, since Aeon runs on billed Actions minutes.

The expression evaluator is `scripts/chain_when.sh` (unit-tested in `scripts/tests/test_chain_when.sh`).

## Reactive triggers

Skills with `schedule: "reactive"` fire on conditions, not cron. The scheduler evaluates triggers after processing cron skills, reading each source skill's state from `memory/cron-state.json`:

```yaml
reactive:
  skill-repair:
    trigger:
      - { on: "*", when: "consecutive_failures >= 3" }
```

`on:` is a source skill name (or `*` for any skill); `when:` is one of three conditions, evaluated by `scripts/reactive_when.sh`:

| Condition | Fires when |
|-----------|-----------|
| `consecutive_failures >= N` | the source skill has failed N+ times in a row |
| `success_rate <op> X` | the source's success rate crosses `X` (a `0.0`-`1.0` float; `op` is `<` `<=` `>` `>=`); only after the source has run at least once |
| `last_status = <value>` | the source's last run ended `<value>` (e.g. `success`), for chaining |

**This is the per-skill failure edge.** Rather than waiting for the daily `heartbeat` audit to open a `health:` issue, a reactive trigger acts on the next scheduler tick after the source's state changes. A single-failure handler is one line:

```yaml
reactive:
  notify-operator:                 # any skill you want to run on failure
    trigger:
      - { on: digest, when: "consecutive_failures >= 1" }
```

The handler is dispatched with **the source skill's name as its `var`** (so `skill-repair` knows *which* skill tripped it), unless the handler declares a `var` of its own, which wins. The `heartbeat` -> `health:` issue path still runs in parallel and remains the catch-all for skills that fail silently.

**The source skill must be enabled.** A trigger's `on:` source is evaluated only while that skill is `enabled: true` (a disabled skill never runs, so its state never changes). Point a trigger at a skill you have turned off and it silently never fires. `on:` may be written quoted or bare (`on: "digest"` or `on: digest`).

**The handler must be enabled too.** A handler whose own `skills:` entry says `enabled: false` (the shipped default for `skill-repair`) is never dispatched, so uncommenting its `reactive:` block is not enough: also set `enabled: true` on its skill entry. A handler with no `skills:` entry at all is treated as enabled. A wildcard (`on: "*"`) handler never triggers on its own state, and it rotates across failing sources: a source it was dispatched for in the last 24h is passed over in favor of the next one, so one stuck skill cannot monopolize it.

**Loop safety.** A reactive dispatch is deduped per handler for 90 minutes, so a source that stays broken can't re-fire its handler every tick, and a handler that itself fails can't spin a tight loop. (Reactive runs on billed Actions minutes and a shared rate limit, so this bound matters -- there is no `pkill` off-switch here.)

## Scheduler frequency

Edit `.github/workflows/scheduler.yml`:

```yaml
schedule:
  - cron: '11,41 * * * *'       # every 30 min at off-peak minutes (default)
  - cron: '7,22,37,52 * * * *'  # every 15 min at off-peak minutes
  - cron: '*/5 * * * *'         # every 5 min (GitHub drops many of these ticks)
  - cron: '7 * * * *'           # hourly (most conservative)
```

Claude only installs and runs when a skill actually matches - non-matching ticks cost ~10s.

GitHub often fires the scheduler only a few times a day, so a missed slot stays owed for up to 23 hours: any later tick inside that window dispatches it once (`CATCHUP_HOURS`, passed by `scheduler.yml` to `scripts/cron-due.sh`). The window stays under a day so a daily slot is never paid twice. (#1317)

## Circuit breaker (outage protection)

The scheduler trips a per-skill circuit breaker once a skill logs **3 consecutive failures** (`consecutive_failures` in `memory/cron-state.json`). While tripped it stops dispatching that skill every tick - so a dead upstream API or a revoked key can't burn a run every `*/5` for hours - and instead lets **one probe run through every 6 hours** (half-open), but never more often than the skill's own schedule: a probe also waits for the skill's next scheduled slot, so a weekly skill in an outage is probed weekly, not 4 times a day. A probe that succeeds resets the counter and the skill resumes its normal schedule automatically; a probe that fails re-arms the cooldown. It is auto-recovering, not a kill switch, so an outage self-heals with no operator action. `skill-health` already reports CRITICAL at the same threshold, so a tripped breaker is visible.

Tune with repo variables (both optional):

```
BREAKER_THRESHOLD      failures in a row before tripping (default 3; 0 disables)
BREAKER_COOLDOWN_MIN   minimum minutes between half-open probes while tripped (default 360)
```

Before the breaker trips, a failed run gets **quick retries** 30 minutes apart, until the skill has failed `BREAKER_THRESHOLD` times in a row (3 with the breaker off), so 2 retries for the slot that failed by default. After that the skill only runs on its own schedule. Skills with `schedule: "workflow_dispatch"` or `"reactive"` are never retried or probed by the scheduler.

The decision logic lives in `scripts/breaker.sh` (unit-tested in `scripts/tests/test_breaker.sh`); the scheduler calls it, no inline copy. To hard-disable a skill instead, set `enabled: false` in `aeon.yml`.

## Capability tiers (read-only skills)

A skill declares its write blast-radius in SKILL.md frontmatter:

```yaml
mode: read-only   # may read the repo, fetch the web, and ./notify — but cannot mutate the repo
mode: write       # full access (the default): adds Write / Edit / git / gh / python3
```

`read-only` strips the repo-mutation tools from Claude Code's `--allowedTools` (`Write`, `Edit`, `Bash(git:*)`, `Bash(gh:*)`, python) **and** the OS sandbox write-locks the workspace for the run (see [Capabilities → enforcement layers](CAPABILITIES.md)), so a research-and-notify skill **physically can't** commit, push, open a PR, or change code or config. The two state dirs are the exception: `memory/` and `output/` stay writable (via a shell redirection or `node`) so a read-only skill can keep its own state and artifacts (since #1042). Route the run's result through your **final message** (the run's captured output) and `./notify`. After the run the workflow persists your captured output to `output/.chains/`, **appends the `### <skill>` entry to `memory/logs/` on your behalf** (so read-only skills should not self-log, or the entry appears twice), and reverts any stray write outside `memory/` and `output/`. Use it for pure read-and-notify skills; `write` (the default, a strict superset) for anything that writes code. It's the runtime half of the install-time [`capabilities:`](../docs/CAPABILITIES.md) hint.

## Run guards

A skill run has push credentials, so the steps after it treat what it left behind as untrusted:

- **Code that later runs stays off main.** On the default branch, any change a run made under `scripts/`, `.github/` or `harness-adapter/` (left in the tree or committed) is restored to a freshly fetched `main` and reported with an `::error::`; the rest of the run's state is committed as usual. Skills that change those paths on a feature branch and open a PR (`aeon-update`, `skill-repair`, `self-improve`, `create-skill` and others) are unaffected. (#1214, #1216)
- **Push helpers come from the run's starting commit.** The commit steps run `git-push-retry.sh` and `audit.sh` from `$GITHUB_SHA`, never the working tree, with git hooks off. A `Lock git config` step right after `Run` drops `.git/config` keys that make git run a program (fsmonitor, filters, merge drivers, credential helpers, signing, includes, url rewrites) and then rebuilds the checkout's HTTP auth from fresh workflow secrets, so pushes keep working. (#1216, #1241)
- **Concurrent pushes retry ref races.** The push helper retries GitHub's inline `cannot lock ref ... is at ... but expected ...` rejection when another run moved the branch. Authentication failures, hook failures and unrelated remote rejections still stop immediately. (#1270)
- **`./secretcurl` fills only declared secrets.** A placeholder is substituted only when the skill lists that name in `requires:` (`GH_TOKEN` and `GITHUB_TOKEN` are always allowed); curl runs with a stripped environment and options that make it read env vars or `/proc` are refused. A refused call leaves an audit record with names only. (#1215, #1216)

These are backstops, not a hard boundary: a write-mode run still has `GH_GLOBAL` in its env.

## Dry-run gate for self-authored skills

`create-skill` and `self-improve` write skills that reach `main` through auto-merging PRs. Left alone, the only thing between a generated skill and production is a Haiku score computed *after* it has already run with real secrets against real repos. For the part of the system that writes its own code, that ordering is backwards.

Before either skill opens its PR, it dry-runs the candidate through `scripts/dry-run.sh`:

- **Synthetic secrets.** Every key the skill declares in `requires:` gets a fake but well-formed value (marked `DRYRUN`), never the real one. The model credentials are the only exceptions - `ANTHROPIC_API_KEY`, `ANTHROPIC_OAUTH_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN`, `OPENAI_API_KEY`, `CODEX_AUTH` - because the run needs a live model, and they are never written into the synthetic env (asserted, not eyeballed). The inherited channel/GitHub tokens are faked too, so a rogue push or notify can't reach a real repo or channel.
- **Structural pass criteria:** exit 0, non-empty output, no write outside the declared `mode`, no secret used outside `requires:`. Content is **not** re-scored here -- the Haiku scorer already does that, after the fact.
- **Gate on it.** `passed: false` blocks the PR (exit `CREATE_SKILL_DRYRUN_FAILED` / revert-and-stop); the verdict JSON goes in the PR body either way.

Turn it off per repo with the variable **`SKILL_DRYRUN=0`** (default on), so a fork hitting a false positive at 3am can bypass without editing workflows. The evaluator's primitives are unit-tested in `scripts/tests/test_dry_run.sh`, including the assertion that no real secret can reach the synthetic env.

## MCP servers in skill runs

Let skills **call** MCP servers (GitHub, a database, a paid API, your own) while they run in GitHub Actions. Opt-in and safe - with no `.mcp.json` at the repo root, runs are byte-identical to before.

This is about skills calling *other* MCP servers. To drive Aeon itself from ChatGPT, Claude or Cursor, use the hosted server at [www.aeon.fun/connect/mcp](https://www.aeon.fun/connect/mcp) or the local one ([hosted or local?](../apps/mcp-server/README.md#hosted-or-local)).

```bash
cp docs/examples/mcp/.mcp.json.example .mcp.json   # then edit, commit, push
```

The example ships two working servers — `github` (uses the runner's built-in `GITHUB_TOKEN`) and `sequential-thinking` (no-auth stdio). On the next run the runner loads `.mcp.json` and auto-allows every server's tools, so a skill can just say *"use the github MCP server to …"*. Reference a server's secret with `${VAR}` (never commit the value) and set it in the dashboard — the runner resolves it from the repo's secrets with zero workflow editing, and skips a server (with a warning) when its secret is missing rather than breaking the skill.

Or skip the file entirely: the dashboard's **MCP** tab writes `.mcp.json` for you, lists **Featured** servers ([Base](https://mcp.base.org), [Robinhood Trading](https://agent.robinhood.com), [glim.sh](https://glim.sh), [Executor](https://executor.sh), [Finance District](https://wallet-mcp.fd.xyz), [PostHog](https://posthog.com)) for one-click install, and tells you which secret each server needs. The featured servers are OAuth-gated: **Connect** opens your browser to authorize, then keeps the tokens fresh across headless runs - including saving rotated refresh tokens, which needs a secrets-write token (`GH_GLOBAL`, or the optional `GH_SECRETS_PAT`). Flow, PAT setup, and limits: [`docs/mcp-oauth.md`](mcp-oauth.md). Each featured server has a matching skill (`base-mcp`, `robinhood-mcp`, `glim-mcp`, `executor-mcp`, `finance-district-mcp`, and the scheduled `posthog-errors` digest) - dispatch it with a `var` to use the server from a run. Saving or connecting a server in the dashboard also splices any secret name its config references into the run workflows' allowlist automatically ([`apps/dashboard/lib/workflow-secrets.ts`](../apps/dashboard/lib/workflow-secrets.ts)), so a freshly connected server works on the very next headless run with no hand-editing of `aeon.yml`. (Editing the workflow file needs the `workflow` scope on the dashboard's GitHub token; without it the server still connects and the dashboard flags that the allowlist push did not land.)

## Cross-repo access

The built-in `GITHUB_TOKEN` is scoped to this repo only. For skills that reach other repos (`github-monitor`, `pr-review`, `feature`, `changelog` push-to, cross-repo reads) add **one classic** personal access token as the `GH_GLOBAL` secret: github.com/settings/tokens -> **Tokens (classic)** -> scopes **`repo`** + **`workflow`** -> add as `GH_GLOBAL`. Skills use it when available and fall back to `GITHUB_TOKEN` automatically, and it is auto-promoted to the run's `GITHUB_TOKEN`.

One classic PAT covers the whole instance - no separate read or secrets PAT is needed:

- **`repo`** - cross-repo and private-repo read/write, repository security advisories + private vulnerability reports (the disclosure/PVR skills), and writing Actions secrets back (the OAuth-MCP / Grok refresh path).
- **`workflow`** - required only for skills that push changes under `.github/workflows/` (`aeon-update`, `spawn-instance`, `auto-workflow`); without it those pushes 403.

Instances set up with [Aeon Connect](https://www.aeon.fun/connect) don't need it to get started: the dashboard reaches the repo through the Aeon Connect GitHub App and runs use `GITHUB_TOKEN`. Add `GH_GLOBAL` there (Settings) only when you turn on a cross-repo skill. From the terminal, the quickest way to set it: `./aeon init` (or `./aeon auth --github`) copies your `gh` login token into `GH_GLOBAL`, after checking it carries `repo` + `workflow` (`gh auth refresh -h github.com -s repo,workflow` adds them). A gh login token works like a classic PAT, but GitHub revokes it after a year without use, or when more than 10 tokens exist for the same user, app and scopes (each `gh auth login` mints one). That is fine to get started; for an instance that should run for months, create a **dedicated classic PAT** (`repo` + `workflow`) and set it with `./aeon secrets set GH_GLOBAL --stdin`.

**`GH_SECRETS_PAT` is optional.** The two paths that write rotated logins back as secrets (MCP OAuth refresh, grok's X login) try `GH_SECRETS_PAT` first and fall back to `GH_GLOBAL`. Set it only to keep that secrets-write power on a separate token (a fine-grained PAT with **Secrets: read/write** on this repo).

`read:org` and `admin:org` are **not** needed - listing an org's repos (e.g. fleet KPIs) works on `repo` scope plus org membership, and nothing administers an org. If your org enforces SAML SSO, authorize the token for the org from the token page. **Classic** (not fine-grained) is recommended: the repository-advisories / PVR API is unreliable with fine-grained PATs.

## Durable state without the churn

Per-skill execution state (`memory/cron-state.json` — status, success rate, quality) is committed as a file by default. The repo variable **`STATE_BACKEND`** switches this: `file` (default) · `issues` (each run appends an immutable event to a closed, append-only GitHub Issue `aeon:cron-state`, so concurrent runs never race — no rewrite, force-push, or rebase-retry; zero file churn) · `dual` (both, for migrating to `issues` without a cutover). Chains record to the same ledger.

## LLM Gateways

<p align="center">
  <img src="../docs/assets/providers.jpg" alt="11 ways to power Claude Code: Claude subscription, Anthropic API, OpenRouter, Bankr, UsePod, Venice, Surplus, Grok, GLM, Dextr, HivemindOS" width="640" />
</p>

Aeon can power Claude Code **eleven** ways. Two are **direct** to Anthropic; the other nine route through a **gateway**. Press **Connect a model** in the dashboard to add a credential; it's saved as the secret below (HivemindOS is not in the modal yet - set `HIVEMINDOS_CREDIT_TOKEN` as a repo secret directly). (Separately, the [Grok Build harness](harnesses.md) runs the `grok` CLI instead of Claude Code - that's a different axis from the gateways here.)

**Routing is automatic.** `aeon.yml` ships `gateway: { provider: auto }`, and each run resolves the live provider from *whichever secrets are set*, in priority order - so adding or removing a key changes routing with no re-config:

```
claude (CLAUDE_CODE_OAUTH_TOKEN) → anthropic (ANTHROPIC_API_KEY) →
openrouter → bankr → usepod → venice → surplus → grok → glm → dextr → hivemindos → direct (fallback)
```

It runs as a **cascade**: the highest-priority provider whose key is set goes first, and on **any** failure (no credits, rate limit, outage, dud response) the run automatically falls over to the next provider whose key is set - so a dead provider degrades gracefully instead of failing the run, and it only errors out if *every* provider fails. The log prints `Routing attempt via '<provider>'` per hop (and `ran via fallback provider …` when it recovers).

Override the order with the repo variable **`GATEWAY_ORDER`** (space-separated names), or pin a single provider (which disables failover) by setting `gateway.provider` to `direct`/`bankr`/`openrouter`/`usepod`/`venice`/`surplus`/`grok`/`glm`/`dextr`/`hivemindos` explicitly.

**Direct (`provider: direct`)** - the two Anthropic-native modes from [Authentication](#authentication) (Claude subscription via `CLAUDE_CODE_OAUTH_TOKEN`, Anthropic API via `ANTHROPIC_API_KEY`), no middleman. Point `ANTHROPIC_API_KEY` at any Anthropic-compatible endpoint with the `ANTHROPIC_BASE_URL` variable.

**Gateways** - route Claude through an alternative provider (cheaper Opus, crypto-settled, privacy-first…). Keys with a distinctive prefix are detected automatically; UsePod and Venice have no prefix, so pick them in the dropdown:

| Gateway | Secret | Notes |
|---------|--------|-------|
| <img src="https://icons.duckduckgo.com/ip3/bankr.bot.ico" width="16" valign="middle"> [Bankr](https://docs.bankr.bot/llm-gateway/overview) | `BANKR_LLM_KEY` | Discounted Opus access |
| <img src="https://icons.duckduckgo.com/ip3/openrouter.ai.ico" width="16" valign="middle"> [OpenRouter](https://openrouter.ai) | `OPENROUTER_API_KEY` | Anthropic-native passthrough; lowest-risk option |
| <img src="https://icons.duckduckgo.com/ip3/usepod.ai.ico" width="16" valign="middle"> [UsePod](https://usepod.ai) | `USEPOD_TOKEN` | Solana marketplace; token is embedded in the base URL, keep it secret |
| <img src="https://icons.duckduckgo.com/ip3/venice.ai.ico" width="16" valign="middle"> [Venice](https://venice.ai) | `VENICE_API_KEY` | Privacy-first; OpenAI-compatible, bridged via a per-run [claude-code-router](https://github.com/musistudio/claude-code-router) sidecar. Point it at any Venice-compatible endpoint with the `VENICE_BASE_URL` repo variable |
| <img src="https://icons.duckduckgo.com/ip3/surplusintelligence.ai.ico" width="16" valign="middle"> [Surplus](https://surplusintelligence.ai) | `SURPLUS_API_KEY` | Routed via The Bridge; settles in USDC on Base - fund the wallet + `approve()` once before use |
| <img src="https://icons.duckduckgo.com/ip3/x.ai.ico" width="16" valign="middle"> [Grok (xAI)](https://x.ai/api) | `XAI_API_KEY` | Anthropic-native passthrough to `api.x.ai`; the `xai-…` key is auto-detected. Set the model with the `GROK_MODEL` repo variable (default `grok-4.7`). Same key also powers the [grok harness](harnesses.md) |
| <img src="https://icons.duckduckgo.com/ip3/z.ai.ico" width="16" valign="middle"> [GLM (Z.AI)](https://z.ai) | `GLM_API_KEY` | Anthropic-native passthrough to `api.z.ai/api/anthropic`. No key prefix - pick GLM in the Connect modal. Alias `ZAI_API_KEY`. Set the model with `GLM_MODEL` (default `glm-5.3`, `glm-5.3-flash` for the haiku tier; per-tier `GLM_MODEL_OPUS` / `GLM_MODEL_SONNET` / `GLM_MODEL_HAIKU`). Pin reasoning depth with `GLM_REASONING_EFFORT` (`low` / `high` / `max`, default `high`). Pin with `gateway.provider: glm`. `harness: glm` is a dead name. |
| <img src="https://icons.duckduckgo.com/ip3/dextr.space.ico" width="16" valign="middle"> [Dextr](https://dextr.space) | `DEXTR_API_KEY` | Anthropic-compatible `/v1/messages` at `api.dextr.space`; the key needs the `serverless:invoke` scope. The `dxk_…` key is auto-detected. Tiers map to `glm-5.3-flash-uncensored` by default (an uncensored GLM 5.3 Flash build, served through the Malibu network); `DEXTR_MODEL_OPUS` / `_SONNET` / `_HAIKU` or `DEXTR_MODEL` pick another Dextr model. Billed per token from deposited Dextr credits, no subscription; free promo credits do not pay for this route, so deposit first. Text and tool blocks only (no images), at most 64 tools, 1 MiB request body, up to 65,536 output tokens per reply on the default model (8,192 on other Dextr models). Override the endpoint with `DEXTR_BASE_URL`. Waits on a 429/529 are capped at 2 min by default (`AEON_FAILOVER_MAX_WAIT_MS`, or `CLAUDE_CODE_RETRY_WATCHDOG_MAX_WAIT_MS` directly) so a busy Dextr fails over to the next provider |
| <img src="https://icons.duckduckgo.com/ip3/hivemindos.liamvisionary.com.ico" width="16" valign="middle"> [HivemindOS Models](https://hivemindos.liamvisionary.com) | `HIVEMINDOS_CREDIT_TOKEN` | Billed to a **credit balance** instead of a provider account of your own, so an engine can be handed to someone who holds no provider keys. OpenAI-compatible, bridged via the claude-code-router sidecar plus `scripts/ccr-hivemindos.js` (per-request `Idempotency-Key`, sent non-streamed; the router replays the JSON answer as SSE). Set the model with `HIVEMINDOS_MODEL` (default `inclusionai/ling-3.0-flash`; native `claude-*`/`grok-*` ids fall back to it), point at another deployment with `HIVEMINDOS_BASE_URL`, cap each call with `HIVEMINDOS_MAX_TOKENS` (default 4096, `0` disables; an empty variable means the default), and `HIVEMINDOS_REASONING=keep` on a model that honours reasoning-off. Pin with `gateway.provider: hivemindos`; under `auto` the token alone resolves, last in the cascade. Not in the dashboard Connect modal yet - set the secret directly. |

#### Adding a gateway

Wiring a new provider through the dashboard registry, resolver, and workflow `env:` is a contributor task — the step-by-step (native vs sidecar tiers, the five files, how to verify the loop) lives in [`CONTRIBUTING.md`](../.github/CONTRIBUTING.md#contributing-an-llm-gateway).

## Strategy

`STRATEGY.md` is Aeon's north-star - your overarching goal, top priorities, audience, and hard constraints. It's imported into `CLAUDE.md`, so it rides along in the context of **every** skill run: when a choice isn't otherwise determined, the strategy breaks the tie ("showcase real output over new features", "depth over breadth"). Keep it tight (it costs tokens every run) and specific (a vague strategy can't break a tie).

Set it three ways from the dashboard's **Strategy** tab:

- **Write it** - edit `STRATEGY.md` inline; Save commits and pushes automatically.
- **Templates** - start from a blank scaffold or one of five archetypes (Indie SaaS, Open-source maintainer, Researcher/Writer, Crypto/Agent, Creator) and fill in the bracketed bits.
- **Build it** - give the `strategy-builder` skill a one-line goal (and optionally a repo or links). It reads your brief plus the repo README and `memory/MEMORY.md`, then drafts a tight north-star / priorities / audience / constraints strategy and commits it. No API key needed; runs as a GitHub Action, so hit **Pull** when it finishes.

## Soul

By default Aeon has no personality. The **Soul** tab gives it one - `soul/SOUL.md` (identity, worldview, opinions) and `soul/STYLE.md` (voice, vocabulary) are read on every run, so notifications and content sound like you. Four ways to set it:

- **Write it** - edit SOUL.md / STYLE.md inline; Save commits and pushes.
- **Templates** - start from a blank scaffold or an archetype (Founder, Researcher, Creator).
- **Install a real soul** - one click pulls a complete example (Karpathy, Garry Tan, Steipete, Vivian Balakrishnan) from the [soul.md](https://github.com/aeonfun/soul.md) gallery into your `soul/`.
- **Build from your handle** - give the `soul-builder` skill any of an X handle, your full name (web search), or links (LinkedIn, site, blog, GitHub). It reads them and drafts SOUL.md + STYLE.md + voice examples in your style. Set `XAI_API_KEY` for the richest read of your actual X timeline - it falls back to web search without it.

Prefer files? Fork [soul.md](https://github.com/aeonfun/soul.md), fill in `SOUL.md` / `STYLE.md` / `examples/good-outputs.md` (10–20 calibration samples), and drop them under `soul/` - same result. The `## Voice` section of `CLAUDE.md` reads them automatically, so identity propagates to every skill.

**Quality check:** soul files work when they're specific enough to be wrong. *"I think most AI safety discourse is galaxy-brained cope"* is useful; *"I have nuanced views on AI safety"* is not.

## Fleet Watcher (authorization layer)

Optional inline ALLOW/BLOCK authorization in front of every skill run: each workflow asks a self-hosted **Fleet Watcher** control plane *"is this allowed?"* before Claude starts (BLOCK = the run exits non-zero and Claude never runs, with an audit ref recorded). It's already wired into `aeon.yml` as two opt-in steps that no-op unless `FLEET_ENDPOINT` + `FLEET_TOKEN` are set — and fail **closed** (skill doesn't run) if Fleet is unreachable when they are. Define your red lines (per-skill caps, counterparty allowlists, dangerous-string patterns) in its dashboard; the postflight always runs so blocked skills are still recorded.

## Remote dashboard access

The dashboard's `/api/*` routes drive `gh workflow run` and read/write repo secrets, so they're gated to loopback callers by default - no remote callers, no DNS-rebinding from a malicious page. To reach the dashboard from another machine or over a tunnel (Tailscale, ngrok, reverse proxy):

| Env var | Behaviour |
|---|---|
| `AEON_DASHBOARD_ALLOWED_HOSTS=aeon.local,box.tail-xxx.ts.net` | Extends the loopback allowlist by hostnames (comma-separated, case- and port-insensitive) |
| `AEON_DASHBOARD_ALLOW_ANY_HOST=1` | Disables Host-header checking entirely. Only for a trusted reverse proxy that terminates `Host` upstream - loudly insecure otherwise |

The gate also rejects state-changing requests whose `Origin` isn't allowlisted, so a malicious page can't drive `/api/secrets` via a no-cors POST. Code: [`apps/dashboard/proxy.ts`](../apps/dashboard/proxy.ts) + [`apps/dashboard/lib/security/api-gate.ts`](../apps/dashboard/lib/security/api-gate.ts).

## Two-repo strategy

This repo is a public template; your instance is your own repo next to it. Pick its visibility for what it holds:

- **Public** (free Actions minutes; memory, articles, and run logs are public). [Aeon Connect](https://www.aeon.fun/connect) makes it a real fork of `aeonfun/aeon` and turns Actions on for you. By hand, use the template, or fork and enable workflows in the fork's Actions tab (forks start with Actions off).
- **Private** (memory, articles, and logs stay private; runs use your own Actions minutes). GitHub does not allow a private fork of a public repo, so this is a copy: Aeon Connect generates it from the template, `./aeon init --private` does the same, or click **Use this template** and pick Private.

API keys stay private either way: they are encrypted repo secrets, never files.

To pull framework updates, run the `aeon-update` skill. It opens one PR at a time and works for forks and copies alike. The new `baseline_sha` stays on the PR branch until you merge it; closing an unmerged PR leaves the old baseline in place so the next run can offer those changes again. While a sync PR is open, another sync exits with `AEON_UPDATE_PR_OPEN` instead of making a duplicate. Logs and run output stay out of the sync commit.

The skill uses `scripts/aeon_update.py plan` for a read-only comparison and `apply` on its sync branch for file changes, validation and catalog regeneration. Failed checks leave the affected files as conflicts for review. A framework file that is a byte-for-byte copy of an older upstream version counts as stale, not customized: it takes the upstream copy, also when an earlier sync left it in `pending_conflicts`. Instance-rewritten docs and files you deleted on purpose can be kept out of every sync with an optional `keep_local` glob list in `memory/topics/aeon-update-state.json` (`*` crosses `/`, a trailing `/` is a directory prefix); matching paths are never written and never count as conflicts. See the [aeon-update skill](../skills/aeon-update/SKILL.md) for its arguments, report mode and reset options.

You can also merge by hand:

```bash
git remote add upstream https://github.com/aeonfun/aeon.git
git fetch upstream
git merge upstream/main --no-edit
```

The template ships a few starter files under `memory/` (e.g. `MEMORY.md`, `watched-repos.md`, `products.md`), `output/`, `soul/`, `STRATEGY.md`, and `aeon.yml`, so a merge can conflict where you edited one of those; keep your side (`git checkout --ours <path>`). Files you created that the template doesn't have (your logs, topics, articles) never conflict.

## Onchain evidence receipts

`onchain-monitor` records the last observed block hash and rechecks it on the next run. If the chain rewrites that block, it rewinds a safety window and replays observations before alerting, while deduplicating transactions. Completed watches write a receipt under `memory/evidence/` with block ranges, source status, event counters, sorted transaction hashes and a SHA-256 checksum; alerts include its path and digest.

Check a saved receipt from your instance repo without RPC or API access:

```bash
node scripts/verify-onchain-evidence.mjs memory/evidence/<file>.json
```

The verifier checks the checksum, schema, ranges, counters and hashes, and rejects secret-like fields and credential-bearing URLs. Exit code `0` means internally consistent, `1` means invalid, and `2` means the file argument was omitted. The digest is not a signature: it does not prove authorship, RPC honesty or chain finality. See [onchain-monitor, steps 6.1-6.2](../skills/onchain-monitor/SKILL.md#61-evidence-mode--make-every-alert-replayable).

## GitHub Actions cost

![Basically free - runs on your existing Claude subscription and a free GitHub account](../docs/assets/free-aeon.jpg)

| Scenario | Cost |
|----------|------|
| No skill matched (most ticks) | ~10s - checkout + bash + exit |
| Skill runs | 2–10 min depending on complexity |
| Heartbeat (nothing found) | ~2 min |
| **Public repo** | **Unlimited free minutes** |

Private repos: Free plan = 2,000 min/mo, Pro/Team = 3,000 + $0.008/min overage. To reduce usage: switch to `*/15` or hourly cron, disable unused skills, keep the repo public. Every run logs token usage to `memory/token-usage.csv` for a per-skill, per-model cost breakdown.

`memory-flush` skips itself before the model starts when no daily log changed since its last flush and that flush is under 7 days old (the `Idle gate (memory-flush, fetch-tweets)` step; cron state still records a success). Any doubt means it runs, so the worst case is one extra run. (#1217)

`fetch-tweets` gets the same free skip in account mode (`var: account:` for every handle in `memory/topics/tracked-accounts.yml`, or `account:<handle>` / `@handle`): `scripts/fetch_tweets_idle.py` asks twitterapi.io (`TWITTER_API_KEY`) for each handle's latest tweets and skips the model only when none is inside the skill's window (3 days for tracked accounts, 2 for one handle) or every such tweet is already in a `### fetch-tweets` account entry of the last 2 days of logs. Other sources always run. A missing key, an API error, an empty timeline or anything it cannot read means the skill runs as usual.

---

## Authentication

Aeon needs **at least one** way to reach a model. Add it with **Connect a model** in the dashboard (in [Aeon Connect](https://www.aeon.fun/connect) or the local `./aeon` dashboard), or from the terminal with `aeon auth`:

- **A Claude subscription** - one-click OAuth, or `claude setup-token` on the CLI (prints an `sk-ant-oat01-…` token, valid 1 year).
- **An API key** - Anthropic, Anthropic-compatible, or an [LLM gateway](#llm-gateways) key (Bankr, OpenRouter, Surplus, Venice, UsePod, Dextr). Paste it and the provider is auto-detected from its prefix.
- **A harness's own login** - each harness signs in its own way (Grok with your X account, Codex with ChatGPT, Kimi with Moonshot, and so on), in the modal or with `aeon auth --harness <name>`.

Set several and each run resolves the highest-priority one whose key is present, so you don't have to pick just one.

> **Claude subscription tokens on GitHub runners.** A `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token` normally works on a hosted GitHub Actions runner, but in some cases it can be rejected there: the run then exits almost instantly with **zero** model usage even though the token was saved correctly. After connecting, check the first run: its log ends with a `Token usage` line. If it shows zero usage, remove `CLAUDE_CODE_OAUTH_TOKEN` and use an **API key** (`ANTHROPIC_API_KEY`) or an [OpenRouter or other gateway](#llm-gateways) key instead.

## Models

The default model for all skills is set in `aeon.yml` (or from the dashboard header dropdown):

```yaml
model: claude-sonnet-5-5
```

Options: `claude-sonnet-5-5` (default), `claude-opus-5-5`, `claude-haiku-5-5` (the older `claude-sonnet-5`, `claude-opus-4-8` and `claude-haiku-4-5-20251001` are still accepted). Per-run overrides are available via workflow dispatch, and individual skills can override to optimize cost:

```yaml
skills:
  token-movers: { enabled: true, schedule: "30 12 * * *", model: "claude-haiku-5-5" }
```

> Model ids are for the **claude** harness; each other [harness](harnesses.md) carries its own list, which the dashboard picker swaps in when you select it.

## The `var` field

Every skill accepts a single `var` - a universal input each skill interprets its own way:

| Skill type | What `var` does | Example |
|-----------|----------------|---------|
| Research & content | Sets the topic | `var: "rust"` → digest about Rust |
| Dev & code | Narrows to a repo | `var: "owner/repo"` → only review that repo's PRs |
| Crypto | Focuses on a token/wallet | `var: "solana"` → only check SOL price |
| Productivity | Sets the focus area | `var: "shipping v2"` → priority brief emphasizes v2 |

Empty `var` = the skill's default behavior (scan everything, auto-pick topics). Set it from the dashboard or pass it when triggering manually.

## Notifications

Set the secret → channel activates. No code changes needed.

| Channel | Outbound | Inbound |
|---------|---------|---------|
| Telegram | `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` | Same |
| Discord | `DISCORD_WEBHOOK_URL` | `DISCORD_BOT_TOKEN` + `DISCORD_CHANNEL_ID` |
| Slack | `SLACK_WEBHOOK_URL` | `SLACK_BOT_TOKEN` + `SLACK_CHANNEL_ID` |
| Buzz | `BUZZ_PRIVATE_KEY` + `BUZZ_CHANNEL_ID` (+ `BUZZ_RELAY_URL`) | - |
| Email | `RESEND_API_KEY` + `NOTIFY_EMAIL_TO` | - |

**Set up each channel:**

- **Telegram** - create a bot with **[@BotFather](https://t.me/BotFather)**, then copy its token + your chat ID. Saving the token in the dashboard **auto-registers** the slash-command menu (`/skillname` dispatches instantly, no LLM); a **Re-register commands** button re-syncs it after you toggle skills. Every notification carries **Run again / Schedule weekly** buttons, deep links, and stateless follow-up questions. Outbound sends reply to that skill's previous Telegram message by default ([reply-to-previous](telegram-commands.md#6-reply-to-previous-outbound)); set repo variable `TELEGRAM_REPLY_TO_PREVIOUS=0` to turn that off. [Full guide →](telegram-commands.md)
- **Discord** - *outbound:* a channel webhook URL. *Inbound:* a bot token + channel ID. Turn on the bot's **Message Content** privileged intent (Developer Portal -> Bot), and give it **View Channel**, **Read Message History**, and **Add Reactions** in that channel. ([discord.com/developers](https://discord.com/developers/applications))
- **Slack** - *outbound:* an Incoming Webhook URL. *Inbound:* a bot token + channel ID, with the `channels:history` + `reactions:write` scopes. ([api.slack.com/apps](https://api.slack.com/apps))
- **Email** - [resend.com/api-keys](https://resend.com/api-keys) → Create API Key → set it as `RESEND_API_KEY`, and `NOTIFY_EMAIL_TO` to your inbox. Optional: `NOTIFY_EMAIL_FROM` (default `aeon@notifications.aeon.bot` - **must be a sender/domain verified in Resend**) and `NOTIFY_EMAIL_SUBJECT_PREFIX` (default `[Aeon]`). Same key as security disclosures, so one Resend key powers all outbound email.
- **Buzz** - [Buzz](https://buzz.xyz) is Block's open, self-hostable workspace where humans and agents are first-class members ([github.com/block/buzz](https://github.com/block/buzz)). *Outbound:* set `BUZZ_PRIVATE_KEY` (the agent's `nsec` keypair), `BUZZ_CHANNEL_ID` (target channel UUID from `buzz channels list`), and `BUZZ_RELAY_URL` (your relay; defaults to `http://localhost:3000`). Aeon posts Markdown as itself via the [`buzz` CLI](https://github.com/block/buzz/tree/main/crates/buzz-cli), which signs (NIP-98) and publishes each message over the relay. The workflow stages the CLI automatically whenever `BUZZ_PRIVATE_KEY` is set (`scripts/install-buzz-cli.sh`): by default it builds from source with `cargo` (slow; pin the ref with the `BUZZ_CLI_REF` repo variable), or set the `BUZZ_CLI_URL` repo variable to a prebuilt binary to skip the build. The channel skips silently while the CLI is missing. Inbound (agent-as-participant) is a later phase.

**Restrict who can command the agent (inbound):** Telegram is scoped to a single `TELEGRAM_CHAT_ID`. That's enough for a **1:1 DM** (there the chat ID *is* your user ID). For a **group/public chat**, also set `TELEGRAM_ALLOWED_USER_ID` to your numeric user ID (from [@userinfobot](https://t.me/userinfobot)) - otherwise any group member can command the bot, including by tapping a **Run again / Schedule weekly** button on a posted notification (Telegram delivers those taps even with group-privacy mode on). Left unset in a group, taps and messages **fail closed**. For Discord and Slack, set the optional repo variables `DISCORD_ALLOWED_AUTHOR_ID` / `SLACK_ALLOWED_USER_ID` (or same-named secrets) to the authorized sender's user ID - inbound messages from anyone else in the channel are then ignored. **Leaving those unset processes commands from any non-bot member of the channel**, so set them whenever the channel isn't private to you.

Want ~1s Telegram replies instead of up-to-5-min polling? See [Telegram instant mode](../apps/webhook/README.md).

**Test runs on other branches stay quiet.** Only runs on the default branch deliver notifications; a skill dispatched on a test branch (e.g. `verify/*`) queues its message and drops it. Set the repo variable `NOTIFY_ON_BRANCH=1` to deliver from every branch while you test a card.

## Audit log

Every run writes an append-only JSON-lines record of the privileged actions that reached outside it - notify sends, `secretcurl` calls, and git pushes - and uploads it as the `audit-log-<run_id>` artifact on the run (kept 30 days). It answers "what did this run actually do" without reading the whole Actions transcript. One line per action:

```json
{"ts":"2026-08-18T14:03:11Z","run_id":"1234567890","skill":"digest","action":"notify","target":"channels=telegram delivered=true","exit":0,"secrets_used":["TELEGRAM_BOT_TOKEN"]}
```

`secrets_used` lists env-var **names** only. Secret **values** never reach the file: `scripts/audit.sh` scrubs every credential-shaped env var - in its raw, base64, and url-encoded forms - out of each record before writing, failing toward over-redaction. The log is written outside the workspace (beside the notify queue) so a read-only-sandboxed skill can still append to it, and it is always produced - a run that performs no privileged action uploads an empty file, not a missing one. Nothing to configure; it is on by default.

## API keys per skill

Skills that call third-party APIs declare their credentials in a `requires:` frontmatter list, so the dashboard shows **which skill needs which key**:

```yaml
requires: [XAI_API_KEY, COINGECKO_API_KEY?]   # bare = required · `?` = works better with
```

The dashboard surfaces this as an **API keys** panel on each skill (set/unset status, inline "Set" button), a ⚠ flag when an enabled skill is missing a required key, and a **"used by"** index under each key in Keys → Access Keys. Skills can likewise declare MCP servers with an `mcp:` list (`mcp: [base]`) - same two tiers, shown as a per-skill **MCP servers** panel with install state. Convention details: [`examples/skill-templates/TEMPLATE.md`](examples/skill-templates/TEMPLATE.md#declaring-api-keys-requires).
