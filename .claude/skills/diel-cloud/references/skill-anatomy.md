# How Diel Cloud skills are actually written

Surveyed across all 93 skills in `aeonfun/diel-cloud`. Frequencies are real counts - match the dominant convention unless there's a reason not to. Bodies run 14-1228 lines (~221 median); a skill is a prompt, not a config file, and reads as prose.

## Frontmatter

Near-universal - **all 93 skills** carry `name`, `description`, `category`, and `tags`; 82 also carry `title` (the other 11 fall back to the slug):

```yaml
name: my-skill       # the slug (matches the skills/<slug>/ directory)
description: One line - what it does and what it sends.
metadata:
  title: My Skill    # human-readable display name
  category: basics   # core | evolution | basics | dev | crypto | productivity
  tags: [content]
```

Then, in descending real-world use:

| Field | Used by | Meaning |
|---|---|---|
| `var:` | 81 | the operator-tunable knob (topic, filter, mode). Default value; `./diel-cloud skills set <name> --var` overrides at run time |
| `requires:` | 41 | API keys to inject. **This is an allowlist** - see the trap below |
| `mode:` | 38 | `read-only` (21) or `write` (17). **Absent = `write`** |
| `capabilities:` | 29 | declared blast radius, e.g. `external_api`, `sends_notifications`. Taxonomy locked by `ci-capabilities-parity` |
| `commits:` | 14 | `true` (10) / `false` (4) - whether the run may commit |
| `permissions:` | 11 | GitHub token scopes, e.g. `contents:write`, `pull-requests:write` |
| `mcp:` | 8 | MCP servers the skill needs - **catalog metadata only, gates nothing at run time** (`references/mcp.md`) |
| `depends_on:` | 4 | other skills, for chain ordering |

### Trap 1 - `requires:` injects only names that pass the filter

`scripts/skill_requires.sh` reads it with awk and injects only entries matching `^[A-Z][A-Z0-9_]{2,}$` (a trailing `?` marks "works better with"; bare means required). Both list forms parse - inline or block, top-level or nested under `metadata:` (the spec form):

```yaml
metadata:
  requires:
    - COINGECKO_API_KEY?
    - ALCHEMY_API_KEY?
```

This is **least-privilege secret injection**: the run exports only the keys listed here - a skill sees nothing else from the secret store. The trap is the *value*, not the list style - a lowercase, too-short, or otherwise malformed entry is silently dropped, so the skill declares a credential it never receives and fails at run time as if the key were never set.

### Trap 2 - a typo'd `mode:` silently grants write

`scripts/skill_mode.sh` maps an unknown value to `write` ("never silently over-restrict"). `mode: readonly` or `mode: read_only` does **not** get you `read-only` - it gets you full access. The exact string is `read-only`.

### Trap 3 - `schedule:` / `cron:` in frontmatter does nothing

Upstream skills no longer carry one, but forks and third-party skills may (`schedule: "0 14 * * *"`, `cron: "0 9,15 * * *"`). Nothing reads it. `.github/workflows/scheduler.yml` parses **`diel-cloud.yml` only** (`done < diel-cloud.yml`). Such a line is inert, stale documentation. Never set a schedule by editing `SKILL.md`, and don't trust one you find there - check `diel-cloud.yml`.

## Body structure

The dominant shape, by heading frequency:

| Heading | Skills | Purpose |
|---|---|---|
| `## Network note` | 53 | how to fetch: curl vs WebFetch vs `./secretcurl` vs `gh api` |
| `## Steps` | 52 | the numbered procedure - the core of the skill |
| `## Constraints` | 40 | judgment rules, what not to do |
| `## Log` | 22 | the exact `memory/logs/` shape to append |
| `## Environment Variables` | 19 | one line per key in `requires:`, saying what degrades without it |
| `## Exit taxonomy` | 13 | the named ways it can end (incl. silent exits) |
| `## Why this skill exists` | 10 | intent, so later edits don't erode it |

Open with the date/var line, close with notify + log:

```markdown
Today is ${today}. <the prompt - plain instructions, including judgment calls>

Report via `./notify` (use `./notify -f file.md` for anything multi-line).
Send nothing if there's nothing worth reporting.
Append what you did to `memory/logs/${today}.md` under a `### <skill-name>` heading.
```

### `${today}` and `${var}` are NOT template variables

There is no substitution step. The workflow never rewrites `SKILL.md` - it builds a prompt that says:

```
Today is 2026-07-21. Read and execute the skill defined in skills/<name>/SKILL.md
Use this variable (override the default in the skill file):
var=<value>
```

…and the model reads the file with its Read tool. So `${today}` works only because the date is in the surrounding prompt and the model resolves it in context. It's a **convention, not an engine** - inventing `${my_thing}` gets you a literal `${my_thing}` with nothing to bind it. (Other `${...}` tokens you'll see in skill bodies - `${total_runs}`, `${network}` - are placeholders inside *sample output blocks*, showing the model what to fill in. Same mechanism: prose, not templating.)

## Calling external scripts

**These do not exist in the repo.** The workflow copies them to the repo root before each run (`.github/workflows/diel-cloud.yml:904-913`), which is why `ls` shows no `notify` but 78 skills call `./notify`. Don't "fix" the missing file, and don't expect them locally.

| Call | Skills | Notes |
|---|---|---|
| `./notify "msg"` / `./notify -f body.md` | 78 | `-f` for anything multi-line; `-f -` reads the body from stdin, so a quoted heredoc into `./notify` works where the run cannot write a scratch file (read-only skills on claude). Structured form: `--title`, `--severity {info,success,warn,critical}`, `--link`. Falls back to `.pending-notify/` when the sandbox blocks outbound curl |
| `WebFetch` | 45 | preferred fallback for a flaky public GET |
| `./secretcurl` | 35 | authenticated curl - **the only safe way to use a key** |
| `gh api` | 34 | handles GitHub auth internally; prefer over raw curl for repo metadata |

### `./secretcurl` and the `{ENV_NAME}` placeholder

Claude Code's Bash permission analyzer **blocks any command containing a secret expansion** (`$YOUR_API_KEY`, `${YOUR_API_KEY}`) because it can't statically prove safety. `./secretcurl` takes curl's arguments and substitutes `{ENV_NAME}` tokens *inside* the script, so the secret never reaches the agent's command line:

```bash
jq -nc '{model:"grok-4.7", input:"<prompt>"}' | ./secretcurl -s -X POST https://api.x.ai/v1/responses \
  -H 'Authorization: Bearer {YOUR_API_KEY}' -H 'Content-Type: application/json' --data-binary @-
```

Every value on a `./secretcurl` line is written in literally: the run refuses a shell variable there (`-d "$PAYLOAD"`), a body built in a heredoc, and any redirect into a file. Pipe the body in with `--data-binary @-` and save the reply with `-o /tmp/<file>`. Keys are never tested from the shell either (`[ -n "$KEY" ]`, `printenv`): the run notes list them on a "Keys set for this run" line.

Braces, not `$`. A skill that writes `-H "Authorization: Bearer $YOUR_API_KEY"` will be blocked at run time, not at author time.

In a scheduled run `./secretcurl` only fills placeholders for secrets the skill lists in `requires:` (plus `GH_TOKEN` / `GITHUB_TOKEN`). A placeholder for any other set key is refused with a message that names it, never its value, so declare every key you put in braces. curl runs with a stripped environment, and `--variable`, `--expand-*`, `-K` / `--config` and option values that read a file under `/proc` are refused. (#1215, #1216)

There is **no network sandbox** - plain `curl` works for unauthenticated GETs.

## Memory

`memory/` is the durable state that survives between runs. Four conventions, in order of how often skills touch them:

### `memory/logs/${today}.md` - the run log (73 of 93 skills)

Every skill appends what it did, under **one** heading that is exactly its slug:

```markdown
### <skill-name>
- Phase: plan | send | all
- Mode: execute | dry-run
- <what happened, one line per fact>
```

The `### <skill-name>` shape is load-bearing - the health/heartbeat loop parses it. Use one heading per run and put discriminators on lines beneath it rather than inventing `### <skill-name> (plan)`.

This is also the **dedup substrate**. The standard rule, and the one to add to any new skill: *read the last 3 days of `memory/logs/` and skip anything already reported.* Without it a daily skill re-reports the same item until it's muted.

### `memory/MEMORY.md` - the durable index (138 references across 59 skills)

Long-lived facts, not run history. Skills read it for context; the `memory-flush` skill promotes important log lines into it and prunes stale ones, holds it under 8 KB with no line over 300 chars (it loads into every run), and ends each fact it adds with `[source: logs/YYYY-MM-DD#<skill>]`. Don't append per-run noise here - that's what `logs/` is for.

### Domain state files

Skills that track things across runs own a file: `memory/watched-repos.md`, `memory/products.md`, `memory/instances.json`, `memory/on-chain-watches`, `memory/pending-disclosures/`, `memory/issues/INDEX.md`. Read-modify-write the one your skill owns; don't invent a parallel store.

### Read-only for skills: `memory/cron-state.json`

Scheduler bookkeeping, written by `scripts/state_store.sh` (append-only via GitHub Issue comments, folded by `state_reduce.py`). **No skill updates it** - it's infrastructure. 10 health and reporting skills read it (`heartbeat`, `skill-health`, `skill-repair`, `operator-scorecard`, and others), and `spawn-instance` only seeds an empty `{}` in a new instance. Read it if you need run health; never write it.
