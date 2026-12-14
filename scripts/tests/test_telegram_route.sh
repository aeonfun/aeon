#!/usr/bin/env bash
# Unit tests for scripts/telegram-route.sh — the Telegram inbound router.
# No network: `gh` and `curl` are stubbed on PATH and record their args to logs.
# Runs in an isolated sandbox (symlinked skills/ + the config + docs/, private
# memory/) so the real repo is never mutated. Run: bash scripts/tests/test_telegram_route.sh
set -uo pipefail
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
ROUTER="$REPO/scripts/telegram-route.sh"
# shellcheck source=scripts/tests/lib/runner-paths.sh
. "$REPO/scripts/tests/lib/runner-paths.sh"
# Config and runner workflow under either name (diel-cloud.yml, legacy aeon.yml).
CFG="$(config_file "$REPO")"; CFGNAME="${CFG##*/}"
WFN="$(runner_workflow_name "$REPO")"

SANDBOX="$(mktemp -d)"
STUB_BIN="$SANDBOX/bin"
mkdir -p "$STUB_BIN" "$SANDBOX/work/memory"
ln -s "$REPO/skills"   "$SANDBOX/work/skills"
ln -s "$CFG"         "$SANDBOX/work/$CFGNAME"
mkdir -p "$SANDBOX/work/.github/workflows"; : > "$SANDBOX/work/.github/workflows/$WFN"
ln -s "$REPO/docs"     "$SANDBOX/work/docs"

GH_LOG="$SANDBOX/gh.log"
CURL_LOG="$SANDBOX/curl.log"
: > "$GH_LOG"; : > "$CURL_LOG"

# Stubs: record argv, succeed.
cat > "$STUB_BIN/gh"   <<EOF
#!/usr/bin/env bash
echo "\$*" >> "$GH_LOG"
EOF
cat > "$STUB_BIN/curl" <<EOF
#!/usr/bin/env bash
echo "\$*" >> "$CURL_LOG"
EOF
chmod +x "$STUB_BIN/gh" "$STUB_BIN/curl"

cd "$SANDBOX/work" || exit 1
export PATH="$STUB_BIN:$PATH"
export TELEGRAM_BOT_TOKEN="stub" TELEGRAM_CHAT_ID="123" GH_TOKEN="stub"

fail=0
pass() { echo "ok   - $1"; }
bad()  { echo "FAIL - $1"; fail=1; }
reset() { : > "$GH_LOG"; : > "$CURL_LOG"; rm -f memory/*.log memory/saved.md; }

run() { bash "$ROUTER" "$@" >/dev/null 2>&1; }

# 1. slash command dispatches the matching skill
reset
run command "/article quantum computing"
if grep -q "workflow run $WFN -f skill=article -f var=quantum computing" "$GH_LOG"; then
  pass "command /article -> skill=article var passthrough"
else bad "command /article -> skill=article var passthrough"; fi

# 2. underscore command inverts to hyphen skill name
reset
run command "/token_movers"
if grep -q "workflow run $WFN -f skill=token-movers" "$GH_LOG"; then
  pass "command /token_movers -> skill=token-movers"
else bad "command /token_movers -> skill=token-movers"; fi

# 3. unknown skill is rejected (no dispatch), user told
reset
run command "/definitely_not_a_skill_xyz"
if ! grep -q "workflow run" "$GH_LOG" && grep -qi "unknown command" "$CURL_LOG"; then
  pass "unknown command rejected, no dispatch"
else bad "unknown command rejected, no dispatch"; fi

# 4. /start with no payload greets, no dispatch
reset
run command "/start"
if ! grep -q "workflow run" "$GH_LOG" && grep -qiE "(aeon|diel cloud) is running" "$CURL_LOG"; then
  pass "/start greets without dispatch"
else bad "/start greets without dispatch"; fi

# 5. /start deep link dispatches skill with arg
reset
run command "/start token-movers__daily"
if grep -q "workflow run $WFN -f skill=token-movers -f var=daily" "$GH_LOG"; then
  pass "/start deep link -> skill + var"
else bad "/start deep link -> skill + var"; fi

# 6. callback run -> dispatch
reset
run callback "run:token-movers:daily"
if grep -q "workflow run $WFN -f skill=token-movers -f var=daily" "$GH_LOG"; then
  pass "callback run -> dispatch"
else bad "callback run -> dispatch"; fi

# 7. callback snooze -> future-dated line in snoozes.log, no dispatch
reset
run callback "snooze:token-movers:BTC:3600"
line=$(cat memory/snoozes.log 2>/dev/null)
until_epoch="${line##*:}"
now=$(date -u +%s)
if [[ "$line" == token-movers:BTC:* ]] && [[ "$until_epoch" =~ ^[0-9]+$ ]] && [ "$until_epoch" -gt "$now" ] && ! grep -q "workflow run" "$GH_LOG"; then
  pass "callback snooze -> future epoch, no dispatch"
else bad "callback snooze -> future epoch, no dispatch (got '$line')"; fi

# 8. callback mute -> mutes.log
reset
run callback "mute:token-movers:BTC"
if grep -qxF "token-movers:BTC" memory/mutes.log 2>/dev/null; then
  pass "callback mute -> mutes.log"
else bad "callback mute -> mutes.log"; fi

# 9. callback with non-allowlisted action is rejected
reset
run callback "evil:token-movers:BTC:1"
if ! grep -q "workflow run" "$GH_LOG" && [ ! -s memory/snoozes.log ] && [ ! -s memory/mutes.log ]; then
  pass "unknown callback action rejected"
else bad "unknown callback action rejected"; fi

# 10. snooze with non-numeric seconds is rejected
reset
run callback "snooze:token-movers:BTC:soon"
if [ ! -s memory/snoozes.log ]; then
  pass "non-numeric snooze rejected"
else bad "non-numeric snooze rejected"; fi

# 11. reply marker -> dispatch skill with intent:input
reset
run reply "[github-monitor::add-repo] Which repo should I watch?" "owner/repo"
if grep -q "workflow run $WFN -f skill=github-monitor -f var=add-repo:owner/repo" "$GH_LOG"; then
  pass "reply marker -> skill var=intent:input"
else bad "reply marker -> skill var=intent:input"; fi

# 12. reply without a marker does not dispatch (returns 2 to caller)
reset
run reply "just a normal message with no marker" "hello"
if ! grep -q "workflow run" "$GH_LOG"; then
  pass "reply without marker -> no dispatch"
else bad "reply without marker -> no dispatch"; fi

reset
run reply "[dev-loop::ship] Which owned repository should I work on?" "owner/repo"
if grep -q "workflow run chain-runner.yml -f chain=dev-loop -f target=external:owner/repo" "$GH_LOG" \
   && ! grep -q "workflow run $WFN" "$GH_LOG"; then
  pass "dev-loop reply marker -> chain dispatch"
else bad "dev-loop reply marker -> chain dispatch"; fi

reset
run reply "[dev-loop::ship] Which issue should I ship?" "https://github.com/owner/repo/issues/42"
if grep -q "workflow run chain-runner.yml -f chain=dev-loop -f target=external:owner/repo#42" "$GH_LOG"; then
  pass "dev-loop issue url -> normalized chain target"
else bad "dev-loop issue url -> normalized chain target"; fi

reset
run reply "[dev-loop::ship] Which owned repository should I work on?" "fix whatever looks broken"
if ! grep -q "workflow run" "$GH_LOG" && grep -qi "owned repository" "$CURL_LOG"; then
  pass "dev-loop free text -> rejected before dispatch"
else bad "dev-loop free text -> rejected before dispatch"; fi

reset
# a #0 / zero-padded issue ref must be rejected at the router edge, matching the
# workflow validator (dev-loop-pr.sh: #[1-9][0-9]*) so it can't waste an Actions run
run reply "[dev-loop::ship] Which issue should I ship?" "owner/repo#0"
if ! grep -q "workflow run" "$GH_LOG" && grep -qi "owned repository" "$CURL_LOG"; then
  pass "dev-loop invalid issue ref (#0) -> rejected before dispatch"
else bad "dev-loop invalid issue ref (#0) -> rejected before dispatch"; fi

# 13. path-traversal skill name is rejected
reset
run callback "run:../../etc:x"
if ! grep -q "workflow run" "$GH_LOG"; then
  pass "path-traversal skill name rejected"
else bad "path-traversal skill name rejected"; fi

# 14. callback schedule -> enable + weekly cron in the config, confirm, no dispatch.
# os.replace in schedule_skill swaps the symlinked config for a private sandbox
# copy, so the real repo config is never written through.
reset
run callback "schedule:token-movers:weekly"
tmline=$(grep -E '^  token-movers:' "$CFGNAME" 2>/dev/null)
if [[ "$tmline" == *'enabled: true'* ]] && [[ "$tmline" == *'schedule: "0 9 * * 1"'* ]] \
   && grep -qi "scheduled" "$CURL_LOG" && ! grep -q "workflow run" "$GH_LOG"; then
  pass "callback schedule -> weekly cron in the config, no dispatch"
else bad "callback schedule -> weekly cron in the config, no dispatch (got '$tmline')"; fi

# 15. schedule for an unknown skill is rejected (no config write, user told)
reset
before=$(grep -E '^  token-movers:' "$CFGNAME" 2>/dev/null)
run callback "schedule:definitely-not-a-skill-xyz:weekly"
after=$(grep -E '^  token-movers:' "$CFGNAME" 2>/dev/null)
if [ "$before" = "$after" ] && grep -qi "unknown skill" "$CURL_LOG"; then
  pass "schedule unknown skill rejected, no config write"
else bad "schedule unknown skill rejected, no config write"; fi

# 15b. Diel Cloud bridge: a renamed skill's new name schedules its config
# entry (old or new key) and dispatches (the runner maps it to the dir that exists).
reset
run callback "schedule:diel-cloud-doctor:weekly"
dline=$(grep -E '^  (aeon|diel-cloud)-doctor:' "$CFGNAME" 2>/dev/null)
if [[ "$dline" == *'enabled: true'* ]] && [[ "$dline" == *'schedule: "0 9 * * 1"'* ]]; then
  pass "schedule by the new name edits its config entry"
else bad "schedule by the new name edits its config entry (got '$dline')"; fi
reset
run command "/diel_cloud_doctor"
if grep -q "workflow run $WFN -f skill=diel-cloud-doctor" "$GH_LOG"; then
  pass "command by the new name of a renamed skill dispatches"
else bad "command by the new name of a renamed skill dispatches"; fi

# 16. callback details (poller mode) -> posts the saved output, no dispatch
reset
mkdir -p output/.chains
printf 'Top movers today: BTC up\n' > output/.chains/token-movers.md
run callback "details:token-movers"
if ! grep -q "workflow run" "$GH_LOG" && grep -q "Top movers today" "$CURL_LOG" && grep -q "Latest /token_movers output" "$CURL_LOG"; then
  pass "callback details -> saved output posted, no dispatch"
else bad "callback details -> saved output posted, no dispatch"; fi

# 17. callback details with no saved output -> told so, no dispatch
reset
run callback "details:pr-review"
if ! grep -q "workflow run" "$GH_LOG" && grep -q "No saved output for /pr_review" "$CURL_LOG"; then
  pass "callback details without output -> told, no dispatch"
else bad "callback details without output -> told, no dispatch"; fi

# 18. /panel in poller mode points at instant mode, no dispatch
reset
run command "/panel"
if ! grep -q "workflow run" "$GH_LOG" && grep -q "needs instant mode" "$CURL_LOG"; then
  pass "command /panel -> instant-mode hint, no dispatch"
else bad "command /panel -> instant-mode hint, no dispatch"; fi

rm -rf "$SANDBOX"
echo "---"
[ "$fail" = "0" ] && echo "ALL PASS" || echo "SOME FAILED"
exit "$fail"
