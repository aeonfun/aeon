---
name: floo
description: Build, deploy and run production web apps on Floo through its remote MCP server (api.getfloo.com/mcp) - hosting, Postgres, auth, scheduled jobs and storage, managed through MCP. Empty var = fleet status report (apps, latest deploys, failing jobs). Writes (deploy, env, cron, database) happen only when the var explicitly instructs them. OAuth Connect via the dashboard MCP panel, or a Floo API key (FLOO_KEY) as a Bearer token.
metadata:
  title: Floo MCP
  mode: write
  category: dev
  var: ""
  tags:
    - floo
    - hosting
    - deploy
    - postgres
    - mcp
  mcp:
    - floo
  capabilities:
    - external_api
    - writes_external_host
    - sends_notifications
---

# Floo MCP

> **${var}** - empty = fleet status report: every app on the operator's Floo account, its latest deploy state, and any scheduled job that failed since the last run. `status:<app>` = one app in depth (deploys, env keys by name, cron jobs, database and storage usage). `logs:<app>` = recent production logs for one app. Anything else = a task instruction against the named app, e.g. `deploy my-app from the repo's main branch` or `add a nightly cron job to my-app that runs the cleanup task`. A task that does not name an app and cannot be matched to exactly one app is not run: log `FLOO_NO_APP` and say which app names are available.

Build, deploy and operate the operator's production web apps through Floo's remote MCP server (`https://api.getfloo.com/mcp`, Streamable HTTP, 40 tools): hosting and deploys, managed Postgres, sign-in for people and agents, scheduled jobs, file storage, secrets/env, and logs, all managed through MCP. Floo's own guide is the reference for what the platform does: https://getfloo.com/docs/guides/mcp. Floo offers a 7-day free trial.

## Detection & auth

The server is wired from the dashboard MCP panel: one-click **Connect** runs OAuth (authorization_code + PKCE S256, dynamic client registration) against `https://api.getfloo.com`. Floo advertises no refresh_token grant, so the access token captured at Connect (`MCP_FLOO_TOKEN`) is used until it expires, then the operator reconnects (see `docs/mcp-oauth.md`). Outside the dashboard flow, the same server also accepts the operator's Floo API key as `Authorization: Bearer $FLOO_KEY`. Its tools surface as `mcp__floo__*`; discover them from the server every run, tool descriptions are the source of truth, never assume a fixed list.

- **No `mcp__floo__*` tool callable** → the server isn't connected. Log `FLOO_NOT_CONNECTED`, notify once pointing the operator at dashboard → MCP → Connect Floo, and exit.
- **401 / invalid token** → the access token expired or was revoked, or the API key is wrong. Log `FLOO_SESSION_EXPIRED`, notify the operator to reconnect (or rotate the key), and exit.
- **App not found** → the name in `${var}` matches no app on the account. Log `FLOO_NO_APP`, list the app names the account does have in the notify, and exit. Never create a new app to satisfy a task that named an existing one.

## Aeon runs (scheduled or dispatched)

An Aeon run has no user to talk to:

- **Ask nothing.** No consent question, no follow-up prompt.
- **Reads are always in scope.** App lists, deploy status, logs, job history, usage: run them freely for the report forms of `${var}`.
- **Writes only on an explicit instruction in `${var}`.** A deploy, env/secret change, cron change, database migration or storage delete happens only when `${var}` says to do that thing to that app. A status or question form never writes, even if the answer suggests a fix: report the fix instead. One write task per run; sequence it as the run's **final** action, fail-closed, after the reads that confirm the target app and its current state.
- **Keep secrets out.** Never put an env value, API key or connection string in the notify, the log record, or a tool argument that does not need it. Env is reported by key name only.
- **Only the operator's own apps.** Stay inside the apps the connected account owns; never touch an app the account merely collaborates on unless `${var}` names it.

## Steps

### 1. Parse

Classify `${var}`: empty → fleet status report (step 2, report form). `status:<app>` or `logs:<app>` → single-app read (step 2). Anything else → a task: extract the app name and the action. No app name and no unique match → `FLOO_NO_APP`, notify, exit.

### 2. Read current state

Discover the server's tools, then read before anything else: the app list for a report, or the named app's current state (latest deploy, env key names, cron jobs) for a task. Budget: at most 12 tool calls per run. For a repeated status report, compare against the previous run at `output/.chains/floo.md` and lead with what changed (new deploys, new failures).

Trace every figure to a tool response; name the app and the tool it came from. Distinguish what Floo returned from your inference.

### 3. Execute the write (task form only)

If `${var}` instructs a write, perform exactly that write as the last tool call of the run, then read back the resulting state (deploy status, job schedule, key list) to confirm it landed. A write whose read-back does not confirm → `FLOO_ERROR` with the tool's own error text in the notify; never retry a deploy or migration blindly.

### 4. Notify

Deliver via `./notify -f <file>`: the report or the task outcome, the apps and tools used, the read-back confirmation for any write, and any limits hit (budget reached, app not found, a fix that was reported instead of applied). Exactly one `./notify` call per run - it overwrites `$AEON_PENDING_DIR/.pending-floo.md`, which becomes the chain artifact `output/.chains/floo.md`.

### 5. Result record

Put this record in your **final output**:

```
### floo
- App: <app or "-"> | Task: <${var}, truncated>
- Result: FLOO_OK | FLOO_NOT_CONNECTED | FLOO_SESSION_EXPIRED | FLOO_NO_APP | FLOO_ERROR
- Writes: <none, or the write performed + read-back state> | Calls: <N>/12
```

## Network note

All Floo access goes through the connected MCP server (`mcp__floo__*` tools); there is no direct API call from this skill and no token on any command line. If the MCP tools are absent, that is `FLOO_NOT_CONNECTED`, not a cue to fall back to `curl` against the Floo API.
