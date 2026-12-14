# Diel Cloud CLI

Non-interactive, scriptable control of a Diel Cloud repo — the dashboard's features as
plain commands. Every command reuses `apps/dashboard/lib`, so the CLI and the
dashboard's `/api/*` routes return **identical data from one source of truth**.

```
apps/cli/diel-cloud <command> [subcommand] [--json]
```

## Why

The dashboard (`./diel-cloud`) is a local web console. The CLI is the same capabilities
without a browser or a running server — good for scripts, CI, `ssh`, and quick
checks. It shells out to the same `gh` + `git` the dashboard does.

## Install / run

No separate setup for the repo owner — the launcher self-installs a tiny runtime
(`tsx` + `yaml`, ~12MB) into `apps/cli/node_modules` on first run. It does **not**
require the full dashboard app to be installed.

The shortest way to run it is the **repo-root `./diel-cloud`**: bare `./diel-cloud` launches
the web dashboard, and `./diel-cloud <command> …` runs this CLI.

Setting up a new instance? `./diel-cloud init` does it end to end from a clone of
`aeonfun/diel-cloud`: creates your repo from the template, points this folder and `gh`
at it, enables Actions, stores `GH_GLOBAL`, connects a model (from the credential
manifest in `harness-adapter/harnesses.json`) and links Telegram. Every step checks
first, so it is safe to re-run; `./diel-cloud init --dry-run` shows what it would do.
No terminal? [The Diel Cloud dashboard](https://www.aeon.fun/connect) does the same setup in the
browser, and this CLI works on that repo too once you clone it.

```sh
./diel-cloud skills ls               # ← same as ./apps/cli/diel-cloud skills ls
./diel-cloud skills disable heartbeat --dry-run
./diel-cloud                         # (no args) launches the dashboard
```

Or put it on your `PATH` as `diel-cloud` to drop the `./`:

```sh
ln -s "$PWD/apps/cli/diel-cloud" /usr/local/bin/diel-cloud   # or: (cd apps/cli && npm link)
diel-cloud skills ls
```

The old names `./aeon` and `apps/cli/aeon` stay as one-line shims for now, so an
existing link or script keeps working.

The launcher pins the repo it manages via `DIELCLOUD_REPO_ROOT` (the legacy
`AEON_REPO_ROOT` still works), so `diel-cloud` works from any directory — and you
can set `DIELCLOUD_REPO_ROOT` yourself to target a *different*
Diel Cloud checkout. It uses your authenticated `gh` CLI for the commands that touch
GitHub (`runs`, `secrets`, `auth`, `skills run`, …).

## Commands

### Read

| Command | What it shows |
|---|---|
| `diel-cloud skills ls [--enabled] [--pack <k>]` · `diel-cloud skills <name>` | roster + per-skill detail |
| `diel-cloud runs ls [--limit <n>]` · `diel-cloud runs logs <id>` | recent runs + a run's Run-step/`## Summary` |
| `diel-cloud secrets ls [--set] [--unset]` | credential vault — names + set-state, **never values** |
| `diel-cloud config show` | model / harness / gateway / repo from `diel-cloud.yml` |
| `diel-cloud memory [logs\|topics\|issues\|search] …` | the agent's persistent memory |
| `diel-cloud packs ls` | first-party + community skill packs |
| `diel-cloud mcp ls` · `diel-cloud mcp catalog` | configured MCP servers + the featured catalog |
| `diel-cloud strategy show` · `diel-cloud soul show` | `STRATEGY.md` · `soul/SOUL.md` + `STYLE.md` |

### Write

These edit `diel-cloud.yml` / `.mcp.json` (commit + **push to `origin`**, so scheduled
runs pick the change up), call `gh` (secrets/auth), or dispatch a workflow.

| Command | Effect |
|---|---|
| `diel-cloud skills enable\|disable <name>` | toggle a skill in `diel-cloud.yml` |
| `diel-cloud skills schedule <name> "<cron>"` | set its schedule |
| `diel-cloud skills set <name> [--var\|--model\|--harness]` | set per-skill fields |
| `diel-cloud skills rm <name> --yes` | delete the skill dir + config entry |
| `diel-cloud skills run <name> [--var\|--model]` | dispatch a run (`gh workflow run diel-cloud.yml`) |
| `diel-cloud secrets set <NAME> --stdin` · `diel-cloud secrets rm <NAME>` | manage secrets via `gh` |
| `diel-cloud init [--name\|--private\|--dir\|--harness\|--yes]` | set up an instance end to end (interactive, idempotent) |
| `diel-cloud auth --harness claude-code \| --key <k> [--provider\|--base-url]` | set Claude auth (`--oauth` still works) |
| `diel-cloud auth --harness <h> [--key <k>]` | another harness's login or key (`grok` included); `--github` copies the gh token to `GH_GLOBAL` (needs `repo` + `workflow`) |
| `diel-cloud sync [--status]` | commit + push local changes |
| `diel-cloud config set model\|harness\|gateway <v>` | set top-level config |
| `diel-cloud strategy set --stdin\|--file` · `diel-cloud strategy build "<goal>"` | write / regenerate STRATEGY.md |
| `diel-cloud soul build [--handle\|--name\|--links]` | dispatch soul-builder |
| `diel-cloud packs install <owner/repo> [slugs…]` | install a community pack (auto-merging PR) |
| `diel-cloud mcp add <slug> \| <name> <url>` · `diel-cloud mcp rm <name>` | edit `.mcp.json` |
| `diel-cloud telegram register` | re-register the bot `/` command menu |

Add `--json` to any command for machine-readable output, `--dry-run` to any
**write** to preview it without touching anything, and `--help` per command.
Exit code is non-zero on error.

## How it reuses the dashboard

- Every command imports `apps/dashboard/lib` directly — `config.ts`, `gh.ts`,
  `github.ts`, `frontmatter.ts`, `memory.ts`, `gateway.ts`, `auth-provider.ts`,
  `mcp-catalog.ts`, `types.ts`.
- Route-embedded logic was lifted into shared lib so the dashboard routes **and**
  the CLI call the same functions (no duplication to drift):
  `skills.ts` (roster merge), `runs.ts` (run filter + log parsing),
  `secrets-catalog.ts` (credential catalog + set/delete side-effects),
  `run-skill.ts` (dispatch), `builders.ts` (strategy/soul briefs), `sync.ts`
  (git), `auth.ts` (auth flow), `packs.ts` (pack join). Ten routes now wrap these.
- `apps/dashboard/lib/gh.ts` honours the repo-root env (`DIELCLOUD_REPO_ROOT`, legacy
  `AEON_REPO_ROOT`; the launcher exports both) so the shared lib is
  location-independent (unset = the dashboard's original cwd-relative behaviour).

## Typecheck

```bash
(cd ../dashboard && npm ci)   # the CLI borrows the dashboard's typescript + @types
npm ci && npm run typecheck   # strict; compiles src/ plus the shared dashboard lib
```

Because `tsconfig.json` compiles `../dashboard/lib/**/*.ts` and points
`typeRoots` at that app, the CLI has no `typescript` dependency of its own and
cannot be typechecked without the dashboard's `node_modules`. CI does exactly
the two installs above — see `.github/workflows/ci-apps.yml`.
