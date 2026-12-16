---
name: seo-audit
description: Daily on-page and technical SEO audit of every page on a site - discovers URLs from the sitemap, scores each page, adds cross-page checks (duplicate titles, canonicals, sitemap gaps), optionally lists Search Console page-2 queries a page doesn't cover yet, diffs against yesterday, and sends the score line plus any regressions
metadata:
  title: SEO Audit
  mode: read-only
  category: dev
  var: ""
  tags:
    - monitoring
    - web
  requires:
    - PAGESPEED_API_KEY?
    - GSC_SERVICE_ACCOUNT_JSON?
  capabilities:
    - external_api
    - read_only
    - sends_notifications
---

Today is ${today}.

> **${var}** — the target **sites**, comma-separated (an origin, not a page:
> `https://www.example.com`). Each site is audited whole and independently. A
> bare host gets `https://` prepended. A path in `${var}` (`…/docs`) still works
> — its origin is what gets crawled.
>
> **Empty `${var}` → there is nothing to audit.** This skill has no built-in
> default site (it ships general-purpose). Log `SEO_NO_TARGET`, send **no**
> notification, and exit clean — a daily "set a target" ping would just get
> muted. Set the target once in the dashboard (the skill's `var`) and it runs
> from the next tick.

## What this does

Discovers every page a site publishes, audits all of them, compares the result
against the previous run, and reports. The heavy lifting (discovery, fetching,
parsing, checking) happens in `scripts/seo-audit.mjs`, which returns
machine-readable findings so you reason over facts instead of eyeballing HTML.

Discovery is sitemap-first: `robots.txt` → `sitemap.xml` (following sitemap
indexes), honouring the robots `*` `Disallow` rules, falling back to a one-hop
crawl of the homepage's internal links when a site has no sitemap. That is the
same list Google works from, so auditing it is auditing what actually ranks.

Auditing the whole site — not three sample templates — is what makes the
cross-page checks possible: duplicate titles, duplicate meta descriptions,
canonicals pointing away from their own page, and pages linked but missing from
the sitemap. None of those are visible from inside a single page, and all of
them are ways a site quietly loses search traffic.

This is on-page and technical SEO only — no keyword research, rank tracking, or
backlink analysis. If a finding would need those, say so rather than guessing.
The one exception is opt-in and uses no guessing: with Search Console connected,
the audit lists queries Google *already* ranks a page for on page 2 that the
page's own copy doesn't answer (see "Page-2 opportunities" below).

## Capability notes (read before editing this skill)

This skill is `mode: read-only`, and that is load-bearing:

- The auditor is **Node, not Python**, because `Bash(node:*)` is in the read-only
  capability base while `Bash(python3:*)` is write-tier only
  (`scripts/skill_mode.sh`). Porting it back to Python would force `mode: write`.
- It is **dependency-free stdlib Node**, matching every other helper in
  `scripts/`. There is no install step. If you find yourself wanting a package,
  you are about to break the thing that makes this skill cheap and safe.
- **You have no Write or Edit tool, and no shell redirection.** This tier also
  refuses `>`, `>>` and `tee` into a file, so every file this skill produces is
  written by `node -e` with `fs.writeFileSync` (Steps 5 and 6), and the notify
  body goes to `./notify -f -` on a quoted heredoc (Step 7). The workflow's
  read-only guard reverts writes to code/config paths but **preserves `memory/`
  and `output/`**, which is exactly where this skill writes.
- **Shell shape.** Each Bash call is one allowed command (pipes are fine). The
  run refuses a call that sets a variable (`PREV=$(ls ...)`, `export STAMP=$(date ...)`,
  `FIXES_URL=...`), uses `if` / `for` / `while` or `$(( ))`, joins commands with
  `;`, `&&` or `||`, or redirects into a file, and each refusal costs a model
  turn. So get the stamp with a bare `date` call and write the printed value into
  later commands (the `<STAMP>`, `<ORIGIN>` style placeholders in the snippets);
  run the auditor once per site with the origin written in literally; let one
  `node -e` call fold the sites into the snapshot instead of a `for` loop.
- The guard also appends the `### seo-audit` run-log entry from your final
  output, so put the log detail there (step 8), never a second self-written entry.

`PAGESPEED_API_KEY` is optional. When set, the script folds in Core Web Vitals —
it reads the env var itself, so **never pass the key as a command-line argument**;
the workflow's permission analyzer blocks `$SECRET` expansions on the Bash line.
It prefers **real-user field data** (Chrome UX Report p75 — LCP, **INP** since it
replaced FID in 2024, and CLS — the metrics Google's page-experience signal
actually uses), preferring page-level then origin-level, and falls back to the lab
Lighthouse score only when a URL has too little traffic for field data (the
finding says which). In site mode it samples the entry page only (PageSpeed is
slow and quota-limited; per-page Lighthouse runs would dominate the runtime). When
unset, Core Web Vitals are simply absent. That is a degraded run, not a failed one
— don't mention the missing key in the notification.

`GSC_SERVICE_ACCOUNT_JSON` is optional too, and read the same way (env only,
never argv). It is a Google Cloud service-account key file with the Search
Console API enabled, and the service account's email added as a user (Restricted
is enough) on the site's Search Console property. The scope it requests is
`webmasters.readonly`, so it can read search data and never change the property.
When set, each site gains a `striking_distance` site finding. When unset, the
finding is absent; when the lookup fails (a property never shared with the
service account is the usual cause), it is an INFO finding naming the error.
Neither is a regression; mention a failure once in the log, not in the daily
notification.

## Workflow

1. **Resolve the targets.** Split `${var}` on commas and trim. No confirmation
   step — this runs unattended, so treat `${var}` as final. **If `${var}` is
   empty, there is no site to audit:** log `SEO_NO_TARGET` (Step 8), send no
   notification, and exit. Do not invent a default origin.

2. **Audit each site:**

   One call per site, the origin written in literally:

   ```bash
   node scripts/seo-audit.mjs --site <ORIGIN> --format json
   ```

   Useful flags: `--max N` (page cap, default 50) and `--concurrency N`
   (default 4 — politeness as much as speed). Add `--check-links` on the
   **first** site only; it probes up to 40 links and is the slow part. In site
   mode links are deduped across every page first, so a footer link is checked
   once for the whole site rather than once per page.

   A site where no page could be fetched returns `"ok": false` and exits 1.
   Record it and keep going — one dead site must not abort the others. Individual
   pages that fail are reported inside the run as the `pages_fetched` finding.

3. **Read the findings, don't re-derive them.** The report has two levels:
   - `pages[]` — one per URL, each with its own `score`, `summary`, and
     `findings` (same `check` / `status` / `message` / `detail` shape as before).
   - `site_findings[]` — the cross-page checks: `pages_fetched`,
     `duplicate_titles`, `duplicate_descriptions`, `canonical_targets`,
     `sitemap_coverage`, and `striking_distance` when Search Console is
     connected.

   The headline `score` is the **mean page score**, and `discovery` records how
   the URLs were found (`sitemap` or `crawl`), how many existed, how many were
   audited, and whether the `--max` cap truncated the run.

4. **Diff against the previous run.** Every run writes its own timestamped
   snapshot (step 5), so the baseline is the **newest snapshot that already
   exists** — i.e. the previous run's, since this run hasn't written its own yet.
   Filenames sort chronologically, so:

   ```bash
   ls -1 memory/seo-audit/ | grep '\.json$' | sort | tail -1
   ```

   It prints PREV, the baseline file name under `memory/seo-audit/` (nothing,
   or a no-such-directory error, on the very first run). Match pages **by URL**,
   per site, and compare:
   - **New fails** — a check that was `pass`/`warn` yesterday and is `fail` today.
   - **Site score movement** — any change of 3+ points, either direction.
   - **New / removed pages** — URLs in today's sitemap that weren't in
     yesterday's, and vice versa. A page vanishing from the sitemap is a real
     finding; so is a new page shipping with no meta description.
   - **New cross-page problems** — a title or description that became a
     duplicate, a canonical that started pointing elsewhere.
   - **Newly broken links** — URLs in `broken_links` that were not there before.
   - **Fixed** — a check that was `fail`/`warn` yesterday and is `pass` today.
     Report these too; a skill that only ever delivers bad news gets muted.

   Compare **like with like**: a page-level score change is only meaningful
   against the same URL, and the site score is only meaningful when
   `discovery.audited` is roughly the same on both sides. If the page count moved
   a lot, say so instead of attributing the score change to the site's quality.

   If there is no previous file (first run), skip the diff and say so once.

   **Three rules that stop the diff from lying.** Each is here because the diff
   already got it wrong once:

   - **Never claim a fix across an auditor version boundary.** Compare
     `auditor_version` in both files. If they differ, the two runs used
     different rulers: report the movement but label it
     `(auditor v1→v2 — may be the tool, not the site)` and do **not** put it
     under "Fixed". A previous run announced a site had "resolved" a broken
     link that was only ever a bug in this script.
   - **`response_time` never counts as fixed or regressed.** It is a single
     sample over a network and swings hundreds of ms run to run. `866ms → 147ms`
     is weather, not work. Still report it as a finding; just keep it out of the
     movement section unless it stays over threshold for 3+ consecutive runs.
   - **Attribute a fix only to something a human could have changed.** Markup,
     copy, links, headers. If you cannot name the edit that caused it, it is
     noise — leave it out.
   - **`striking_distance` never counts as fixed or regressed.** It is a rolling
     28-day window of someone else's data: queries enter and leave it daily
     without the site changing. Track it in FIXES.md (step 6), not in the diff.

5. **Write this run's state** *before* notifying, so the next diff has a baseline
   even if the notification step fails. **One new file per run**, named by a UTC
   timestamp — never overwrite a date-named file. This is what makes a manual
   re-run (or a second scheduled run) safe: it can't clobber or fail to update an
   earlier run's snapshot, and the diff in step 4 always picks up the newest one.
   Node writes it, not the Write tool or a shell redirection. Three separate
   calls. First the directory:

   ```bash
   mkdir -p memory/seo-audit
   ```

   Then the stamp:

   ```bash
   date -u +%Y-%m-%dT%H-%M-%SZ
   ```

   It prints STAMP (e.g. `2026-07-24T13-00-07Z`). Then one `node -e` runs the
   script over every trimmed origin in `${var}` (each written in literally after
   the stamp, in `${var}` order) and folds the per-site JSON into one snapshot,
   **capturing the script's own output, never retyping it:**

   ```bash
   node -e 'const fs=require("fs"),cp=require("child_process"); const [out,date,run,...origins]=process.argv.slice(1);
     const sites=origins.map(s=>{let o; try{o=cp.execFileSync("node",["scripts/seo-audit.mjs","--site",s],{encoding:"utf8",maxBuffer:1<<28})}catch(e){o=e.stdout} return JSON.parse(o)});
     fs.writeFileSync(out,JSON.stringify({date,run,sites},null,2)+"\n")' memory/seo-audit/<STAMP>.json "${today}" <STAMP> <ORIGIN_1> <ORIGIN_2>
   ```

   A site that exits 1 (`"ok": false`) still prints its JSON, so the `catch`
   keeps it in the snapshot, the same as the old redirect did.

   **Capture the script's own JSON; never retype it.** A hand-copied 20-page
   report is where transcription errors and invented numbers come from - and it
   is the file the next diff trusts.

   Snapshots accumulate one per run (older date-named files stay valid — they
   still sort before any timestamped one). This skill is `read-only` and has no
   `rm`, so it cannot prune them itself; if the directory ever grows unwieldy,
   clear out old snapshots out-of-band (a write-mode maintenance step or a manual
   sweep). The newest file is all the diff ever needs.

6. **Update the remediation doc, `memory/seo-audit/FIXES.md`.** This is the
   durable half of the skill: the notification is a daily nudge that scrolls
   away, this is the standing work list someone can open and act on. Rewrite it
   in full each run, preserving history from the previous copy. Node writes it
   (no Write tool, no shell redirection), reading the new body from a quoted
   heredoc on stdin, as one call:

   ```bash
   node -e 'require("fs").writeFileSync("memory/seo-audit/FIXES.md", require("fs").readFileSync(0, "utf8"))' <<'FIXES'
   <the full FIXES.md markdown>
   FIXES
   ```

   Structure, highest-impact first (site names below are placeholders — use the
   real hosts from `${var}`):

   ```markdown
   ---
   title: "SEO Fixes"
   description: "Standing list of open SEO fixes, refreshed by seo-audit each run."
   ---

   # SEO fixes
   _Updated ${today} · auditor v<n> · example.com 94 (18 pages)_

   ## example.com - open

   ### 1. /docs - meta description is 512 chars (impact: high)
   - **Page:** https://www.example.com/docs → `<head>`
   - **Now:** `"How the product works: ..."` (512 chars)
   - **Target:** 120-160 chars
   - **Fix:**
     ```html
     <meta name="description" content="…the drafted replacement…">
     ```
   - **Why:** Google truncates around 160; the rest is wasted and the snippet
     reads as cut off.
   - **First seen:** 2026-07-21 · **Open for:** 3 runs

   ### 2. site-wide - 18 pages have an image with no alt text (impact: medium)
   - **Pages:** all 18 (`/`, `/docs`, `/blog/*`, …) - one shared component
   - **Fix:** …

   ## example.com - recently fixed
   - 2026-07-24 - /blog: alt text added to all 4 images (was open 3 runs)
   ```

   Rules that keep it useful rather than decorative:
   - **One section per site**, sites ordered by how much work is open.
   - **Group by cause, not by page.** With 18 pages audited, the same warning on
     every one of them is *one* fix in a shared layout component, not 18
     entries — write it once, list the affected pages, and say where the shared
     markup lives if you can tell. Per-page entries are for per-page copy
     (a specific title, a specific meta description).
   - **Draft the actual replacement text**, don't describe it. A title or meta
     description the operator can paste is worth ten "consider shortening".
     Write it in the site's voice and state its character count. For a
     grouped finding, draft the one-line component change instead.
   - **Carry `First seen` and `Open for` forward** from the previous copy. Aging
     is the signal — a finding open for 20 runs is either important or should be
     consciously dropped.
   - **Write clean UTF-8; never carry mojibake forward.** If the previous copy
     shows `Â·` where a `·` belongs, or `â`/`â€"` where a `—`/`→` belongs, that is
     corruption from an earlier run — **fix it, don't reproduce it.** When in
     doubt, use plain ASCII separators (` - `, ` | `) rather than a middot. The
     file is rewritten in full each run, so one clean rewrite ends the cycle.
   - **Move resolved items to `Recently fixed` with the date**, and keep the last
     ~10. Delete older ones; this is a work list, not an archive.
   - **Only genuine, actionable findings.** Same bar as the diff: if a human
     can't act on it, it doesn't belong here.
   - If everything is clear, say so in one line and keep the `Recently fixed`
     section. Don't invent work.
   - **Page-2 opportunities get their own section per site**, after the open
     fixes, built from `striking_distance` (see "Page-2 opportunities" below).
     Leave it out entirely when Search Console isn't connected.

7. **Notify — every day, even when nothing changed** (as long as a target was
   set). This skill is deliberately *not* silent-on-no-signal; the daily score
   line is the point. Keep the unchanged case to a few lines and expand only when
   something moved:

   ```
   SEO - example.com 94 (18 pages) · blog.example.com 92 (11 pages)

   Regressed
   · example.com /docs - meta description removed (was 148 chars, now absent)
     <meta name="description" content="How the product works: architecture,
     the self-healing loop, persistent memory.">  (118 chars)

   Weakest pages
   · example.com /pricing 84 · /contact 88 - both short on body copy

   Top open fix
   · example.com /docs title 63 chars → trim to ≤60:
     "Docs: Skills, Memory, Self-Healing, Chains"  (42 chars)

   11 other open fixes · full list in [FIXES.md](…)
   ```

   With Search Console connected, add one line for page-2 opportunities, and only
   when the list changed since the previous run (a new page or query entered it,
   or one moved into the top 7). Unchanged, it stays in FIXES.md:

   ```
   Page 2 · 6 queries across 3 pages not covered · top: example.com /pricing
   "agent refund policy" pos 12.3, 400 impr - add an H2
   ```

   With two sites and ~30 pages the score line is the headline, not a list of
   pages: one line per site, then only what moved. Name the site on every page
   reference (`example.com /docs`) — a bare `/docs` is ambiguous once more than
   one site is audited. Include the "weakest pages" line only when a page sits
   clearly below its site's average.

   Send it with `./notify -f -` (multi-line always goes through `-f`), the body
   on a quoted heredoc, as one call:

   ```bash
   ./notify -f - <<'NOTIFY'
   <the digest markdown>
   NOTIFY
   ```

   **Never write that body to a file under `memory/` or `output/`.** Those two are
   preserved by the read-only guard and committed by the post-run step, so a
   scratch notify body written there ships as junk on `main`, not a cosmetic
   slip. This skill has no `rm`, so it cannot clean up after itself; the heredoc
   above writes no file at all.

   The only files this skill is meant to persist are the Step 5 snapshot
   (`memory/seo-audit/<STAMP>.json`) and the Step 6 `memory/seo-audit/FIXES.md`.

   **Any file you point at must be a clickable link, never a bare path.**
   Telegram delivery runs `parse_mode=HTML` and `scripts/notify_format.py`
   converts `[text](url)` into `<a href="url">text</a>` — but a bare
   `memory/seo-audit/FIXES.md` passes through as dead plain text that nobody can
   open from their phone. Build the URL from the run's own environment so it
   stays correct in any fork:

   ```bash
   node -e 'console.log((process.env.GITHUB_SERVER_URL || "https://github.com") + "/" + process.env.GITHUB_REPOSITORY + "/blob/main/memory/seo-audit/FIXES.md")'
   ```

   It prints FIXES_URL; write the pointer as `[FIXES.md](<FIXES_URL>)`, the URL
   written in literally. Same rule for the audited
   pages — `[docs](https://www.example.com/docs)` rather than a naked path.

   Detail rules — the difference between a message that gets acted on and one
   that gets skimmed:
   - **Show the current value and the replacement**, both with character counts.
     Never write "consider shortening" when you can write the shorter string.
   - **One concrete fix in the message**, the highest-impact open item. The rest
     lives in `FIXES.md`; the notification points there with a count. A wall of
     five findings every morning gets muted.
   - **Name the page and the element**, not just the check
     (`docs → <head> meta description`, not `meta_description`).
   - **Say what the reader loses**, in plain terms — "Google cuts the snippet at
     ~160 chars" beats "suboptimal length".
   - `references/checklist.md` has the target and a copy-paste pattern for
     every check.

8. **Log it.** End your final output with the log record (the guard writes it to
   `memory/logs/${today}.md` under `### seo-audit`; don't append it yourself): the per-URL scores, what
   regressed, what was fixed, and any URL that failed to fetch. If `${var}` was
   empty, log a single `SEO_NO_TARGET` line and nothing else.

## Page-2 opportunities (`striking_distance`)

A query a page already ranks for at positions 8–20 is the cheapest traffic a
site can win: Google already considers the page relevant, and the page usually
just never answers that query in its own words. The auditor joins the last 28
days of Search Console data (query × page, final data, ending 3 days back
because Search Console lags) with the copy it already fetched, and keeps only
queries the page doesn't cover. You don't re-check coverage; you write the copy.

Each entry in `detail.pages[]` is one page with its `queries[]`, already sorted by
`opportunity` (impressions weighted toward the top of the range). Per query:

- `coverage: "missing"` — some query terms (`missing_terms`) appear nowhere on
  the page. The page doesn't answer the query: draft a short section that does.
- `coverage: "body_only"` — every term is in the body, but no title or h1–h3
  names it. Promote it: an H2 or an FAQ entry over the copy that's already there.
- `competing_pages` — other pages of the site rank for the same query. The
  auditor already picked the best-ranked page as the target. **Recommend adding
  the query to the target only**, and list the competing pages so the operator
  can consider linking them to the target (or consolidating); never suggest
  adding the query to a competing page, which would deepen the split.
  `detail.cannibalized[]` lists every such query, including ones the target page
  already covers.

Write it into FIXES.md as one section per site, one entry per **page** (group
the queries a single new section can answer together):

```markdown
## example.com - page-2 opportunities
_Search Console, 2026-11-16 to 2026-12-13 · positions 8-20_

### /pricing - 2 queries (opportunity: high)
- **Queries:** "agent refund policy" (pos 12.3, 400 impr, 1 click) ·
  "cancel agent subscription" (pos 15.0, 120 impr)
- **Add:** an H2 after the plan table, "Refunds and cancellation"
  > ## Refunds and cancellation
  > Cancel any plan from Settings > Billing; ... (the drafted copy)
- **Then:** request indexing for the page in Search Console (URL Inspection).
- **First seen:** 2026-12-01 · **Open for:** 16 runs
```

Rules:
- **Draft the actual section**: heading plus two to four sentences in the site's
  voice, written from what the page already says. Never state a fact about the
  product the page and the rest of the audited site don't support. If you can't
  answer the query truthfully from the site's own copy, write the heading and
  mark the body `TODO: needs owner input` instead of inventing it.
- **Say where it goes** (after which existing heading) and in what form (H2,
  paragraph under an existing H2, FAQ entry). Use FAQ only when the page already
  has an FAQ or the query is a question.
- **Skip queries that don't belong on the page**: navigational queries for
  another brand, or a topic the page isn't about. Ranking for it by accident is
  not an opportunity.
- **Request indexing is a human step.** The Indexing API is limited to job-posting
  and livestream pages, so the skill can't do it; the entry tells the operator to.
- **Carry `First seen` / `Open for` forward**, as for fixes. When a query leaves
  the list because the page reached the top 7, move it to `Recently fixed` as
  "moved to position N (was M)". When it leaves for any other reason (fewer
  impressions, out of the window), just drop it.
- Cap it at the 5 pages with the highest opportunity. The JSON keeps the rest.

## Prioritizing what to report

Order fixes by impact, not by the order they appear in the findings:

- **Fix first (fail):** a page that failed to fetch, a page set to **`noindex`**
  that should rank (the `indexable` check — a page in the sitemap that is also
  `noindex` is a self-contradiction and a silent, total loss of that page),
  missing title, missing meta description, no H1, no viewport, not HTTPS, broken
  links, failing Core Web Vitals.
- **Then (warn):** duplicate titles or descriptions, canonicals pointing
  elsewhere, sitemap URLs that noindex/redirect (`sitemap_health`), pages linked
  but missing from the sitemap, mixed (http) content on an https page, images
  missing width/height, incomplete Article schema, length tuning, multiple H1s,
  missing alt text, no canonical, thin content, incomplete Open Graph.
- **Nice to have (info):** legacy image formats (WebP/AVIF), structured-data
  opportunities, social cards.

A cross-page finding usually outranks a single page's warning: one duplicate
title costs two pages at once, and a canonical pointing away can remove a page
from search entirely. Likewise **weight by reach** — the same warning on 18 of
18 pages is a bigger deal than a worse warning on one blog post.

Cap the notification at the top 5 items. Everything else lives in the JSON and
the log — a daily message nobody finishes reading is a muted message.

## Interpreting the score

The score is a rough health signal (pass = full credit, warn = half, fail = none;
info is not scored), **impact-weighted** — a missing `<title>`, a `noindex`, or
no HTTPS costs far more than a missing `twitter:card` (weights live in `WEIGHTS`
in the auditor). It is not a Google ranking. Treat it as a before/after
yardstick, not a promise about SERP position. Never claim a change guarantees
higher rankings — outcomes depend on competition, content quality, and off-page
factors this skill doesn't measure.

## Limits

- One site per script run. The workflow above loops over `${var}`.
- **Discovery is only as good as the sitemap.** A page absent from `sitemap.xml`
  and unlinked from the pages that are in it will not be audited. The
  `sitemap_coverage` finding catches the linked-but-unlisted case; nothing
  catches a page that is both unlisted and unlinked.
- **`--max` truncates the tail.** The cap keeps the homepage and shallow pages
  and drops the deepest paths (usually dated posts). When
  `discovery.truncated` is true, say so — a score over 50 of 200 pages is not
  the site's score.
- `sitemap_coverage` is skipped entirely on a truncated or crawl-discovered run;
  it would otherwise report the skill's own cap as missing pages.
- Sees the initial HTML response, not JavaScript-rendered content — the scanner
  reads raw markup. For heavy SPAs, findings reflect the pre-hydration DOM and
  Google may render more; flag server-side rendering or prerendering if key
  content is missing from the raw HTML. Worth stating the first time a target
  looks SPA-shaped, then not repeating it daily.
- On-page and technical only. No keyword research, rank tracking, or backlinks.
  `striking_distance` reads queries Search Console already reports; it never
  suggests keywords the site doesn't rank for.
- `striking_distance` matches query **terms**, not meaning. A page that answers
  "cancel subscription" under "Ending your plan" reads as `missing`. Check the
  page's headings before drafting, and drop the entry if the page plainly covers
  it in other words. It also only sees pages the audit fetched: queries landing
  on pages past the `--max` cap are counted in `detail.not_audited`.
- Never edit the audited site. This skill reports; a human decides what ships.
