#!/usr/bin/env bash
# Diel Cloud rename bridge: the runner's "Legacy runner guard" step.
# .github/workflows/aeon.yml is normally the dispatch-only shim. When a fork kept
# an edited old runner there instead, diel-cloud.yml must
#   (a) skip issues events (the old runner handles the label: no double run);
#   (b) stay paused when that old runner was disabled by hand.
# Runs the real step (pulled out of diel-cloud.yml with yq) against a fake gh,
# then checks the steps after it honour its skip output.
# Run: bash scripts/tests/test_issues_guard.sh   (needs yq v4)
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WF="$ROOT/.github/workflows/diel-cloud.yml"

if ! command -v yq >/dev/null 2>&1 || ! grep -q mikefarah <<<"$(yq --version 2>&1)"; then
  echo "SKIP - yq (mikefarah v4) not installed"
  exit 0
fi

pass=0
fail=0
ok() { pass=$((pass + 1)); }
bad() {
  fail=$((fail + 1))
  printf 'FAIL: %s\n' "$1"
}
eq() { if [ "$2" = "$3" ]; then ok; else bad "$1 (want '$3', got '$2')"; fi; }

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

STEP="$TMP/step.sh"
yq '.jobs.run.steps[] | select(.id == "legacy") | .run' "$WF" >"$STEP"
if [ ! -s "$STEP" ]; then
  echo "FAIL: no step with id legacy in diel-cloud.yml"
  exit 1
fi

# Fake gh: the contents call prints $FAKE_BODY (fails when FAKE_BODY is the
# word missing); the workflow call prints $FAKE_STATE (fails when it is error).
mkdir -p "$TMP/bin"
cat >"$TMP/bin/gh" <<'GH'
#!/usr/bin/env bash
case "$*" in
  *contents/.github/workflows/aeon.yml*)
    [ "$FAKE_BODY" = missing ] && { echo "HTTP 404" >&2; exit 1; }
    printf '%s\n' "$FAKE_BODY" ;;
  *actions/workflows/aeon.yml*)
    [ "$FAKE_STATE" = error ] && { echo "HTTP 500" >&2; exit 1; }
    printf '%s\n' "$FAKE_STATE" ;;
  *) echo "unexpected gh call: $*" >&2; exit 2 ;;
esac
GH
chmod +x "$TMP/bin/gh"

SHIM="$(cat "$ROOT/.github/workflows/aeon.yml")"
EDITED=$'name: Aeon · Skill Runner\non:\n  issues:\n    types: [labeled]\n# an operator edit'

# run_guard EVENT BODY STATE : prints skip=<value or empty>.
run_guard() {
  local out="$TMP/out.$RANDOM"
  : >"$out"
  if ! PATH="$TMP/bin:$PATH" EVENT_NAME="$1" FAKE_BODY="$2" FAKE_STATE="$3" \
    GITHUB_OUTPUT="$out" GITHUB_REPOSITORY=o/r GITHUB_SHA=abc GH_TOKEN=x \
    bash "$STEP" >"$TMP/log" 2>&1; then
    bad "guard step failed ($1): $(cat "$TMP/log")"
  fi
  printf 'skip=%s' "$(sed -n 's/^skip=//p' "$out")"
}

eq "no aeon.yml, issues" "$(run_guard issues missing active)" "skip="
eq "no aeon.yml, dispatch" "$(run_guard workflow_dispatch missing active)" "skip="
eq "shim, issues" "$(run_guard issues "$SHIM" active)" "skip="
eq "shim, dispatch, shim disabled by hand" "$(run_guard workflow_dispatch "$SHIM" disabled_manually)" "skip="
eq "edited old runner, issues" "$(run_guard issues "$EDITED" active)" "skip=true"
eq "edited old runner, dispatch, active" "$(run_guard workflow_dispatch "$EDITED" active)" "skip="
eq "edited old runner, dispatch, disabled by hand" "$(run_guard workflow_dispatch "$EDITED" disabled_manually)" "skip=true"
eq "edited old runner, schedule-like call, disabled by hand" "$(run_guard workflow_call "$EDITED" disabled_manually)" "skip=true"
eq "edited old runner, dispatch, state API down" "$(run_guard workflow_dispatch "$EDITED" error)" "skip="
# The marker must be a whole line: a mention inside a comment does not count.
eq "marker only as part of a line" \
  "$(run_guard issues "$EDITED"$'\n# see # diel-cloud: legacy dispatch shim' active)" "skip=true"

# The shim carries the exact marker line the guard looks for.
MARKER=$(sed -n "s/^ *MARKER='\(.*\)'$/\1/p" "$STEP")
eq "guard marker" "$MARKER" "# diel-cloud: legacy dispatch shim"
if grep -qxF "$MARKER" "$ROOT/.github/workflows/aeon.yml"; then ok; else bad "aeon.yml shim lacks the marker line"; fi

# The guard runs before any work is decided, and its skip stops the run.
ORDER=$(yq '[.jobs.run.steps[] | .id // .name] | join(",")' "$WF")
case "$ORDER" in
  *legacy,work,*) ok ;;
  *) bad "legacy guard must come right before the work step (order: ${ORDER:0:120})" ;;
esac
WORK=$(yq '.jobs.run.steps[] | select(.id == "work") | .run' "$WF")
if grep -qF 'steps.legacy.outputs.skip' <<<"$WORK"; then ok; else bad "work step ignores the guard"; fi
# Steps that run on always() with a skill name must not record a stood-down
# run as a failure (cron state, health issue).
while IFS= read -r cond; do
  if grep -qF "steps.legacy.outputs.skip != 'true'" <<<"$cond"; then ok; else bad "always() step not gated on the guard: $cond"; fi
# (Steps also gated on steps.work.outputs.mode are already off when it skips.)
done < <(yq '.jobs.run.steps[] | select(.if != null) | .if | select(contains("always()") and contains("steps.skill.outputs.name") and (contains("steps.work.outputs.mode") | not))' "$WF")

echo "test_issues_guard: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
