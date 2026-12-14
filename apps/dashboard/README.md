# Diel Cloud Dashboard

The local web UI for running Diel Cloud — enable skills, browse community packs, set schedules, manage secrets, pick the agent harness and per-skill model, and watch skill output in real time. It's the first screen you see after `./diel-cloud`, and the one that turns "edit `diel-cloud.yml` and `skills.json` by hand" into point-and-click.

> **Don't want to run it locally?** [The hosted Diel Cloud dashboard](https://www.aeon.fun/connect) is the multi-tenant version of this same UI: sign in with GitHub and it creates your instance, connects a model, and lets you pick skills from the browser, through a GitHub App instead of your `gh` login.

## What it is

A [Next.js](https://nextjs.org) app that runs on your machine and drives your Diel Cloud fork through the GitHub CLI. Its `/api/*` routes shell out to `gh` for everything that touches your repo — reading and writing secrets, dispatching workflow runs, and committing config changes — so there's no separate backend and no credential custody: the dashboard holds nothing your `gh` login doesn't already grant.

Every change you make in the UI maps to a file in the repo. Toggling a skill flips its `enabled` flag, editing a schedule rewrites its cron, pasting an API key sets a GitHub secret. **Push** commits those changes so Actions picks them up on the next run; **Run now** dispatches a workflow immediately without committing. It's the same `diel-cloud.yml` / `catalog/skills.json` / secrets the cron runner reads — the dashboard is just the editor.

## Quickstart

From the **repo root** (recommended — `./diel-cloud` runs the preflight checks the dashboard needs):

```bash
./diel-cloud
```

That checks the `gh` CLI is installed and authenticated, installs dependencies on first run, finds a free port starting at **5555**, and opens the dev server. Visit [http://localhost:5555](http://localhost:5555).

Or run this app directly:

```bash
cd apps/dashboard
npm install
npm run dev              # next dev on 127.0.0.1:3000 (./diel-cloud runs it on :5555)
npm run build            # next build (production)
npm run test             # node --test over lib/**/*.test.{ts,mjs}
```

### Requirements

- **Node.js 20+** and npm — Next.js 16 requires it.
- The **[GitHub CLI](https://cli.github.com/) (`gh`), authenticated** (`gh auth login`). The dashboard's API routes use it for secrets, workflow dispatch, and repo reads; `./diel-cloud` refuses to start without it. Set your fork as the default repo once with `gh repo set-default <owner>/<repo>`.
- No app-specific env vars are required — auth flows through `gh`. See [Configuration](#configuration) for the two optional variables.

## Views

The left sidebar switches between the workspaces; the **Team** roster below the nav lists every skill in your enabled packs.

| View | What it does |
|------|--------------|
| **HQ** | Mission-control overview — team size, how many skills are on duty vs. working, pack breakdown, and the most recent runs. Click a run to inspect its output. |
| **Packs** | Enable or disable whole [skill packs](../../docs/skill-packs.md). By default only the small **Core** pack is visible; switching a pack on reveals its skills across the UI. Community packs install one-click from here (a security-scanned, auto-merging PR). |
| **Strategy** | Edit `STRATEGY.md` — the north-star goal, priorities, audience, and constraints that ride along with every run. |
| **Soul** | Manage the optional `soul/` voice files (identity, writing style, examples) so notifications and articles sound like you. After a `strategy-builder` or `soul-builder` run succeeds, the Strategy and Soul editors pull and reload on their own. |
| **MCP** | Browse featured MCP servers and write `.mcp.json` for one-click install; shows which secret each server needs. |
| **Keys** | Add and manage credentials (Anthropic / gateway keys, per-skill API keys, notification channel tokens) as GitHub secrets. Skills flag inline when a required key is missing. |

On a phone (below 768px) the sidebar and the Feed / Runs / Analytics panel become slide-in drawers opened from a top bar, and Pull / Push move into the sidebar drawer.

Selecting a skill from the roster opens its detail panel: description, schedule, the API keys and MCP servers it needs, a `var` input, a **model picker** (its options track the active harness), and **Run now**. The schedule editor takes times in your local zone and saves the UTC cron, half-hour zones and day changes included; a malformed cron is refused with the reason instead of being saved as a schedule that never fires.

### Harness selector

The **top bar** carries a harness dropdown that sets which agent CLI runs your skills (Claude Code by default; see [Harnesses](../../docs/harnesses.md) for all of them). It writes `harness:` in `diel-cloud.yml` (global, with an optional per-skill override), and the skill detail panel's model picker swaps to the selected harness's model ids. The **Auth** button opens the **Connect** modal for the selected harness: step 1 shows the exact command to run on your computer (for example `claude setup-token`, or `codex login` plus a one-liner that copies the saved login), step 2 is one paste box that says what it detected ("Claude subscription token -> CLAUDE_CODE_OAUTH_TOKEN") before saving. Other ways: one-click OpenRouter for any harness that takes `OPENROUTER_API_KEY`, and, when the dashboard runs on your machine, **Do it for me** (runs the login here) and **Found on this machine** (existing CLI logins and model keys in the environment, by name only). After saving, the next run uses the credential; there is no separate test run. When a skill run fails or times out, **Why?** under it in HQ's Recent activity (or opening the run in the Runs panel) reads its log and says why in plain words (for example "The provider rejected the credential") with the next step, and a **Connect** button when the credential is the problem. HQ shows a **Setup** checklist (repo, Actions, model connected, notifications, first run) until everything is done, and Settings can link your Telegram chat with a `t.me` link instead of copying a chat id.

## Configuration

Credentials are managed in-app (**Keys** → Add Credential) and stored as GitHub repo secrets, not in a local file - so `.env` is optional. The variables the app itself reads:

| Variable | Required | Purpose |
|----------|----------|---------|
| `GITHUB_TOKEN` | optional | Falls back to the `gh` CLI's own auth when unset. A PAT with `repo` + `workflow` scope if you'd rather pass one explicitly. |
| `GITHUB_REPO` | optional | `owner/repo` of your fork. Falls back to the `gh` default repo. |
| `PORT` | optional | Dev-server port (default `5555`; `./diel-cloud` auto-increments if it's taken). |

See [`.env.example`](.env.example) for the GitHub values.

### Remote access

The `/api/*` routes drive `gh workflow run` and read/write repo secrets, so they're gated to **loopback callers** (`127.0.0.1`, `localhost`, `::1`) by default — a malicious web page can't DNS-rebind to reach `/api/secrets`. To open the dashboard to another machine or a tunnel (Tailscale, ngrok, reverse proxy):

| Variable | Effect |
|----------|--------|
| `DIELCLOUD_DASHBOARD_ALLOWED_HOSTS=box.local,box.tail-xxx.ts.net` | Extends the loopback allowlist by hostname (comma-separated, case- and port-insensitive). |
| `DIELCLOUD_DASHBOARD_ALLOW_ANY_HOST=1` | Disables Host-header checking entirely. Only for a trusted reverse proxy that terminates `Host` upstream — insecure otherwise. |

The old `AEON_DASHBOARD_ALLOWED_HOSTS` and `AEON_DASHBOARD_ALLOW_ANY_HOST` names still work.

The gate also rejects state-changing requests whose `Origin` isn't allowlisted. Code: [`proxy.ts`](proxy.ts) + [`lib/security/api-gate.ts`](lib/security/api-gate.ts).

## How it works

- **Frontend:** Next.js App Router (`app/`) with React client components in `components/`. State is the repo itself — the UI reads `catalog/skills.json`, `catalog/packs.json`, `diel-cloud.yml` (or `aeon.yml` on a fork that has not moved yet), and `STRATEGY.md`, and writes back through the API.
- **API:** route handlers under `app/api/*` are the only place the dashboard touches your repo. They shell out to `gh` (`lib/gh.ts`) for secrets, workflow dispatch, and content reads, and run behind the loopback gate (`proxy.ts`).
- **Skill output feed:** skill runs drop json-render specs into `outputs/`; the feed renders them as cards with a small built-in spec renderer (`components/SpecNode.tsx`). `./notify-jsonrender` (a post-run workflow step) produces those specs.
- **Deploy:** the repo auto-deploys `apps/dashboard/` to Vercel on push to `main` — no manual step. Run it locally with `./diel-cloud`; for a hosted, sign-in-with-GitHub version of the same UI, use [the hosted Diel Cloud dashboard](https://www.aeon.fun/connect).

## Sandbox / deployment note

This app is **not** part of the GitHub Actions cron path — that path runs skills on their schedule with no UI. The dashboard is the local control surface you use to configure which skills run, when, and with what credentials. Because its API routes execute `gh` against your repo, run it somewhere `gh` is installed and authenticated, and keep it on loopback unless you've deliberately opened it up (see [Remote access](#remote-access)).
