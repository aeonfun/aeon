#!/usr/bin/env bash
# Verifies skill-scan.sh --sarif emits a valid SARIF 2.1.0 document:
#   - stdout is a single JSON object (logs go to stderr in --sarif mode)
#   - version 2.1.0, tool.driver.name "skill-scan"
#   - a malicious fixture yields an error-level result pointing at the right
#     repo-relative file and a >= 1 start line
#   - a benign fixture yields no error-level results
#   - --json and --sarif together are rejected
# Must pass under both LC_ALL=C and LC_ALL=C.UTF-8.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
SCANNER="$REPO_ROOT/scripts/skill-scan.sh"
FIXTURES="$SCRIPT_DIR/skill-scan-fixtures"

command -v jq >/dev/null 2>&1 || { echo "jq is required for this test" >&2; exit 1; }

pass=0 fail=0
ok()   { echo "  ok: $1"; pass=$((pass+1)); }
bad()  { echo "  FAIL: $1" >&2; fail=$((fail+1)); }

mal="$FIXTURES/malicious-exfil"
ben="$FIXTURES/benign-defensive"
[[ -d "$mal" ]] || { echo "missing fixture: $mal" >&2; exit 1; }
[[ -d "$ben" ]] || { echo "missing fixture: $ben" >&2; exit 1; }

# 1. malicious fixture: valid doc with an error-level result
out="$("$SCANNER" "$mal" --sarif 2>/dev/null || true)"
if echo "$out" | jq -e '.version=="2.1.0" and .runs[0].tool.driver.name=="skill-scan"' >/dev/null 2>&1; then
  ok "malicious: valid SARIF 2.1.0 header"
else
  bad "malicious: stdout is not a valid SARIF 2.1.0 document"
fi
if echo "$out" | jq -e '[.runs[0].results[].level]|any(.=="error")' >/dev/null 2>&1; then
  ok "malicious: has an error-level result"
else
  bad "malicious: expected at least one error-level result"
fi
if echo "$out" | jq -e '
  [.runs[0].results[]
   | select(.level=="error")
   | .locations[0].physicalLocation
   | (.artifactLocation.uri | test("malicious-exfil/SKILL.md$"))
     and (.artifactLocation.uri | startswith("/") | not)
     and (.region.startLine >= 1)] | any' >/dev/null 2>&1; then
  ok "malicious: error result has repo-relative uri + startLine >= 1"
else
  bad "malicious: error result location is wrong"
fi

# 2. benign fixture: no error-level results
out="$("$SCANNER" "$ben" --sarif 2>/dev/null || true)"
if echo "$out" | jq -e '.version=="2.1.0"' >/dev/null 2>&1; then
  ok "benign: valid SARIF 2.1.0 document"
else
  bad "benign: stdout is not a valid SARIF document"
fi
if echo "$out" | jq -e '[.runs[0].results[].level]|any(.=="error")|not' >/dev/null 2>&1; then
  ok "benign: no error-level results"
else
  bad "benign: unexpected error-level result"
fi

# 3. --json and --sarif are mutually exclusive (usage exit 2)
if "$SCANNER" --all --json --sarif >/dev/null 2>&1; then
  bad "--json --sarif together should be rejected"
else
  rc=$?
  [[ "$rc" -eq 2 ]] && ok "--json --sarif rejected with usage exit 2" || bad "--json --sarif rejected but exit was $rc (want 2)"
fi

echo ""
echo "sarif test: $pass passed, $fail failed"
[[ "$fail" -eq 0 ]]
