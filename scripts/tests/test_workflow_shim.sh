#!/usr/bin/env bash
# Diel Cloud rename bridge: .github/workflows/aeon.yml is a dispatch-only shim
# that forwards to .github/workflows/diel-cloud.yml (kept so every caller that
# dispatches "aeon.yml" by name keeps working). Checks that the shim
#   - carries the marker line the runner's legacy guard looks for;
#   - has workflow_dispatch only (no issues trigger: no double label runs);
#   - takes every workflow_dispatch input of diel-cloud.yml and forwards each
#     one by name to a workflow_call input of the runner, with secrets: inherit;
#   - asks for the same permissions and uses the same run-name (chain-runner
#     finds its run by that title).
# Run: bash scripts/tests/test_workflow_shim.sh   (needs yq v4)
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
SHIM="$ROOT/.github/workflows/aeon.yml"
RUNNER="$ROOT/.github/workflows/diel-cloud.yml"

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

for f in "$SHIM" "$RUNNER"; do
  [ -f "$f" ] || {
    echo "FAIL: missing $f"
    exit 1
  }
done

# Marker: a whole line, first line of the file.
eq "marker line" "$(head -1 "$SHIM")" "# diel-cloud: legacy dispatch shim"

# Triggers: workflow_dispatch only.
eq "shim triggers" "$(yq '.on | keys | join(",")' "$SHIM")" "workflow_dispatch"
eq "runner still takes issues" "$(yq '.on | has("issues")' "$RUNNER")" "true"
eq "runner is callable" "$(yq '.on | has("workflow_call")' "$RUNNER")" "true"

# Inputs: the shim offers every dispatch input of the runner, nothing else.
want=$(yq '.on.workflow_dispatch.inputs | keys | sort | join(",")' "$RUNNER")
eq "shim inputs = runner dispatch inputs" "$(yq '.on.workflow_dispatch.inputs | keys | sort | join(",")' "$SHIM")" "$want"
eq "skill input required" "$(yq '.on.workflow_dispatch.inputs.skill.required' "$SHIM")" "true"
# String inputs: an old caller may send any model id, the runner validates it.
eq "shim inputs are strings" "$(yq '[.on.workflow_dispatch.inputs[] | .type] | unique | join(",")' "$SHIM")" "string"
# Every input the runner can be called with exists, so no forward is rejected.
call=$(yq '.on.workflow_call.inputs | keys | sort | join(",")' "$RUNNER")
eq "runner call inputs = dispatch inputs" "$call" "$want"

# One job that calls the runner and forwards each input under its own name.
eq "shim jobs" "$(yq '.jobs | keys | join(",")' "$SHIM")" "run"
eq "uses runner" "$(yq '.jobs.run.uses' "$SHIM")" "./.github/workflows/diel-cloud.yml"
eq "secrets inherit" "$(yq '.jobs.run.secrets' "$SHIM")" "inherit"
for k in $(yq '.on.workflow_dispatch.inputs | keys | .[]' "$SHIM"); do
  eq "forwards $k" "$(yq ".jobs.run.with.\"$k\"" "$SHIM")" "\${{ inputs.$k }}"
done
eq "forwards nothing else" "$(yq '.jobs.run.with | keys | sort | join(",")' "$SHIM")" "$want"
# Dispatch defaults the runner understands.
for k in model harness; do
  eq "$k default" "$(yq ".on.workflow_dispatch.inputs.$k.default" "$SHIM")" \
    "$(yq ".on.workflow_dispatch.inputs.$k.default" "$RUNNER")"
done

# Same permissions (a called workflow gets no more than its caller).
eq "permissions match" "$(yq -o=json -I=0 '.permissions' "$SHIM")" "$(yq -o=json -I=0 '.permissions' "$RUNNER")"
# Same run-name, so chain-runner's title lookup matches a run started either way.
eq "run-name matches" "$(yq '."run-name"' "$SHIM")" "$(yq '."run-name"' "$RUNNER")"
# No concurrency block: the runner's group serializes, the same group on both
# sides would deadlock.
eq "no shim concurrency" "$(yq 'has("concurrency")' "$SHIM")" "false"

# Dispatchers in this repo name the runner, and fall back to the shim name only
# when diel-cloud.yml is missing from the checkout.
for wf in scheduler.yml chain-runner.yml; do
  f="$ROOT/.github/workflows/$wf"
  if grep -qE 'gh workflow run aeon\.yml|--workflow=aeon\.yml' "$f"; then bad "$wf dispatches aeon.yml by name"; else ok; fi
  if grep -qF 'RUNNER_WF=diel-cloud.yml' "$f" && grep -qF '[ -f .github/workflows/diel-cloud.yml ] || RUNNER_WF=aeon.yml' "$f"; then ok; else bad "$wf lacks the RUNNER_WF pick"; fi
done

echo "test_workflow_shim: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
