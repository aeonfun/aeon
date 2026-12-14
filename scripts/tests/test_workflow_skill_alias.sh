#!/usr/bin/env bash
# Diel Cloud rename bridge: the skill runner, scheduler and chain-runner read
# old and new names through scripts/lib/names.sh.
#   1. Runs the runner's real "Resolve skill alias" step (pulled out of
#      the runner workflow, .github/workflows/diel-cloud.yml (legacy aeon.yml
#      before the workflow rename), with yq) in temp repos and checks its outputs.
#   2. Checks that the readers use those outputs, not hard-coded names.
# Run: bash scripts/tests/test_workflow_skill_alias.sh   (needs yq v4)
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
WF="$ROOT/.github/workflows"

if ! command -v yq >/dev/null 2>&1 || ! grep -q mikefarah <<<"$(yq --version 2>&1)"; then
  echo "SKIP - yq (mikefarah v4) not installed"
  exit 0
fi

# shellcheck source=scripts/lib/names.sh
. "$ROOT/scripts/lib/names.sh"
# shellcheck source=scripts/tests/lib/runner-paths.sh
. "$ROOT/scripts/tests/lib/runner-paths.sh"
RUNNER="$(runner_workflow "$ROOT")"
RUNNER_NAME="${RUNNER##*/}"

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
yq '.jobs.run.steps[] | select(.id == "skilldir") | .run' "$RUNNER" >"$STEP"
if [ ! -s "$STEP" ]; then
  echo "FAIL: no step with id skilldir in $RUNNER_NAME"
  exit 1
fi

# new_repo DIR SKILL_DIR... : a repo with the resolver, skill_entry and skill dirs.
new_repo() {
  local d="$1"
  shift
  mkdir -p "$d/scripts/lib"
  cp "$ROOT/scripts/lib/names.sh" "$ROOT/scripts/lib/skill-aliases.json" "$d/scripts/lib/"
  cp "$ROOT/scripts/skill_entry.sh" "$d/scripts/"
  local s
  for s in "$@"; do
    mkdir -p "$d/skills/$s"
    echo "# $s" >"$d/skills/$s/SKILL.md"
  done
}

# run_step REPO KEY : prints the step's GITHUB_OUTPUT (key=value lines).
run_step() {
  local out="$TMP/out.$RANDOM"
  : >"$out"
  (cd "$1" && SKILL_KEY="$2" GITHUB_OUTPUT="$out" bash "$STEP" >"$TMP/log" 2>&1) || bad "step failed for $2: $(cat "$TMP/log")"
  cat "$out"
}
get() { sed -n "s/^$2=//p" <<<"$1"; }

# --- 1a. old key, renamed dir present, config uses the old key ---
R="$TMP/r1"
new_repo "$R" aeon-update diel-cloud-update weekly-aeoncard digest
printf 'model: x\nskills:\n  aeon-update: { enabled: true, schedule: "0 6 * * 1", model: "m1" }\n  weekly-card: { enabled: true }\n  digest: { enabled: true }\n' >"$R/$DIELCLOUD_CONFIG_LEGACY"
O=$(run_step "$R" aeon-update)
eq "old key runs the renamed dir" "$(get "$O" dir)" diel-cloud-update
eq "old key: config entry as written" "$(get "$O" config_key)" aeon-update
eq "old key: legacy name" "$(get "$O" legacy)" aeon-update
eq "config: legacy file while it exists" "$(get "$O" config)" "$DIELCLOUD_CONFIG_LEGACY"

# --- 1b. new key dispatched, config still has the old key ---
O=$(run_step "$R" diel-cloud-update)
eq "new key runs the new dir" "$(get "$O" dir)" diel-cloud-update
eq "new key finds the old config entry" "$(get "$O" config_key)" aeon-update
eq "new key: legacy name" "$(get "$O" legacy)" aeon-update

# --- 1c. old key, renamed dir missing; config has the new key ---
O=$(run_step "$R" weekly-aeoncard)
eq "old key stays old without the new dir" "$(get "$O" dir)" weekly-aeoncard
eq "old key finds the new config entry" "$(get "$O" config_key)" weekly-card
eq "legacy output drives the old-name step gates" "$(get "$O" legacy)" weekly-aeoncard

# --- 1d. a plain skill is untouched ---
O=$(run_step "$R" digest)
eq "plain skill dir" "$(get "$O" dir)" digest
eq "plain skill config key" "$(get "$O" config_key)" digest

# --- 1e. new key, only the old dir exists ---
O=$(run_step "$R" diel-cloud-doctor)
eq "new key with no dir at all stays as is" "$(get "$O" dir)" diel-cloud-doctor
mkdir -p "$R/skills/aeon-doctor" && echo x >"$R/skills/aeon-doctor/SKILL.md"
O=$(run_step "$R" diel-cloud-doctor)
eq "new key falls back to the old dir" "$(get "$O" dir)" aeon-doctor

# --- 1f. config resolver: new file alone, both files (legacy wins + warning) ---
R2="$TMP/r2"
new_repo "$R2" digest
printf 'skills:\n  digest: { enabled: true }\n' >"$R2/$DIELCLOUD_CONFIG_NEW"
O=$(run_step "$R2" digest)
eq "config: new file when alone" "$(get "$O" config)" "$DIELCLOUD_CONFIG_NEW"
printf 'skills:\n  digest: { enabled: true }\n' >"$R2/$DIELCLOUD_CONFIG_LEGACY"
O=$(run_step "$R2" digest)
eq "config: legacy wins when both exist" "$(get "$O" config)" "$DIELCLOUD_CONFIG_LEGACY"
if grep -q '::warning::both' "$TMP/log"; then ok; else bad "both configs: no warning"; fi

# --- 1g. a broken alias map cannot inject a path ---
R3="$TMP/r3"
new_repo "$R3" aeon-update
printf '{ "aliases": {\n "aeon-update": "../../etc"\n} }\n' >"$R3/scripts/lib/skill-aliases.json"
mkdir -p "$R3/skills/../../etc" 2>/dev/null
echo x >"$R3/skills/../../etc/SKILL.md" 2>/dev/null
O=$(run_step "$R3" aeon-update)
eq "invalid alias falls back to the key" "$(get "$O" dir)" aeon-update

# --- 2. readers use the resolved names ---
A="$RUNNER"
if grep -qF 'skills/${{ steps.skill.outputs.name }}' "$A"; then bad "$RUNNER_NAME still reads skills/<dispatched name>"; else ok; fi
if grep -nE "(grep|awk|sed)[^#]* (aeon|diel-cloud)\.yml" "$A" "$WF/scheduler.yml" "$WF/chain-runner.yml" | grep -v '^\s*#' | grep -vE 'workflow( run|=)' | grep . >/dev/null; then
  bad "a workflow still reads the config by its literal name"
else ok; fi
n=$(grep -c 'skill_entry.sh "$SKILL_CONFIG_KEY" "$CONFIG_FILE"' "$A")
eq "per-skill config reads use the config key and file" "$n" 2
if grep -q "steps.skilldir.outputs.legacy == 'weekly-aeoncard'" "$A"; then ok; else bad "weekly card rasterizer gate is not alias aware"; fi
for f in "$RUNNER_NAME" chain-runner.yml; do
  if grep -qF "vars.DIELCLOUD_RUNNER || vars.AEON_RUNNER" "$WF/$f"; then ok; else bad "$f runs-on lacks the DIELCLOUD_RUNNER fallback"; fi
done
if grep -qE 'parse-(aeon|diel-cloud)-config\.sh "\$CONFIG_FILE"' "$WF/scheduler.yml"; then ok; else bad "scheduler does not pass the resolved config"; fi
if grep -q 'dielcloud_skill_name "$SKILL" .' "$WF/scheduler.yml"; then ok; else bad "scheduler depends_on is not alias aware"; fi
if grep -q "' \"\$CONFIG_FILE\")" "$WF/chain-runner.yml"; then ok; else bad "chain-runner does not read the resolved config"; fi
# The resolve step runs right after checkout, before any step that reads the skill dir.
order=$(yq '.jobs.run.steps[] | (.id // .name)' "$A")
ck=$(grep -n '^Checkout repo$' <<<"$order" | cut -d: -f1)
sd=$(grep -n '^skilldir$' <<<"$order" | cut -d: -f1)
if [ -n "$ck" ] && [ -n "$sd" ] && [ "$sd" -gt "$ck" ]; then ok; else bad "skilldir step is not after Checkout repo"; fi
first_use=$(yq '.jobs.run.steps[] | select((. | tostring) | test("steps.skilldir.outputs")) | (.id // .name)' "$A" | head -1)
fu=$(grep -n "^${first_use}\$" <<<"$order" | head -1 | cut -d: -f1)
if [ -n "$fu" ] && [ "$fu" -gt "$sd" ]; then ok; else bad "a step reads skilldir outputs before the step runs ($first_use)"; fi

echo "---"
echo "PASS: $pass   FAIL: $fail"
[ "$fail" -eq 0 ]
