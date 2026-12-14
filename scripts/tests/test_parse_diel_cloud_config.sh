#!/usr/bin/env bash
# Tests for scripts/parse-diel-cloud-config.sh - the scheduler's config reader
# (and its legacy shim scripts/parse-aeon-config.sh).
# Run:  bash scripts/tests/test_parse_diel_cloud_config.sh
# Needs yq (mikefarah v4, preinstalled on GitHub's ubuntu runners) and jq.
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SCRIPT="$HERE/../parse-diel-cloud-config.sh"
SHIM="$HERE/../parse-aeon-config.sh"
FIX="$HERE/fixtures/diel-cloud-config"
# The shipped root config, through the same resolver the scheduler uses.
# shellcheck source=scripts/lib/names.sh
. "$HERE/../lib/names.sh"
ROOT_CFG="$(DIELCLOUD_NAMES_QUIET=1 dielcloud_config_path "$HERE/../..")"

if ! command -v yq >/dev/null 2>&1; then
  echo "SKIP - yq not installed"; exit 0
fi

pass=0; fail=0
# Records use the 0x1f unit separator; show them with | for readable asserts.
records() { bash "$SCRIPT" "$1" | tr '\037' '|'; }
has() {
  local desc="$1" out="$2" want="$3"
  if grep -qxF -- "$want" <<< "$out"; then pass=$((pass+1)); else fail=$((fail+1)); printf 'FAIL: %s (missing: %s)\n' "$desc" "$want"; fi
}
hasnt() {
  local desc="$1" out="$2" pat="$3"
  if grep -qE -- "$pat" <<< "$out"; then fail=$((fail+1)); printf 'FAIL: %s (unexpected match: %s)\n' "$desc" "$pat"; else pass=$((pass+1)); fi
}

OUT=$(records "$FIX/mixed.yml")

# --- skills: only entries under the top-level skills: key ---
has   "inline enabled skill"            "$OUT" "skill|digest|true|0 7 * * *|ai"
has   "inline disabled skill"           "$OUT" "skill|inline-off|false|0 8 * * *|"
has   "inline without enabled is OFF"   "$OUT" "skill|inline-no-enabled|false|0 9 * * *|"
has   "block without enabled is ON"     "$OUT" "skill|block-on|true|30 6 * * *|x y"
has   "block enabled: false"            "$OUT" "skill|block-off|false|0 10 * * *|"
has   "block unquoted schedule"         "$OUT" "skill|block-unquoted|true|0 11 * * 1|"
has   "reactive handler keeps its own enabled: false" "$OUT" "skill|skill-repair|false|reactive|"
hasnt "commented skill is not data"     "$OUT" "^skill\|commented\|"
# B7: keys under chains:/reactive:/channels:/gateway: are not skills.
hasnt "chain name is not a skill"       "$OUT" "^skill\|(morning|dev)\|"
hasnt "channel key is not a skill"      "$OUT" "^skill\|jsonrender\|"
hasnt "gateway key is not a skill"      "$OUT" "^skill\|provider\|"
[ "$(grep -c '^skill|' <<< "$OUT")" = "8" ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: expected exactly 8 skill records"; }

# --- chains: schedule + step skills; comments never leak (B6) ---
has   "chain with parallel + skill steps" "$OUT" "chain|morning|0 6 * * *|digest,block-on,notifier"
has   "workflow_dispatch chain"         "$OUT" "chain|dev|workflow_dispatch|feature"
hasnt "commented chain not registered"  "$OUT" "^chain\|routine\|"
hasnt "commented schedule did not leak" "$OUT" "^chain\|dev\|0 7"

# --- reactive: one record per trigger, flow or block form, quoted or bare on: ---
has   "wildcard trigger"                "$OUT" "reactive|skill-repair|*|consecutive_failures >= 3"
has   "block-form trigger, bare on:"    "$OUT" "reactive|notifier|digest|last_status = failed"
has   "second trigger in the list"      "$OUT" "reactive|notifier|block-on|success_rate < 0.5"
hasnt "commented reactive not registered" "$OUT" "^reactive\|autoresearch\|"

# --- the shipped root config (diel-cloud.yml) ---
ROOT=$(records "$ROOT_CFG")
# Shipped DEFAULT values only hold in canon: an instance's operator edits its own
# config (heartbeat var/schedule, chains, reactive triggers), so on an instance
# these would go red on every push with nothing broken. The structural checks
# below (no stray skill records, every entry parses) hold everywhere.
case "${GITHUB_REPOSITORY:-aeonfun/diel-cloud}" in aeonfun/diel-cloud | aeonfun/aeon) CANON=1 ;; *) CANON=0 ;; esac
if [ "$CANON" = 1 ]; then
  has   "root: heartbeat enabled"         "$ROOT" "skill|heartbeat|true|0 8 * * *|"
  has   "root: dev-loop chain is manual"  "$ROOT" "chain|dev-loop|workflow_dispatch|feature,pr-review"
  hasnt "root: no morning-digest chain (commented example)" "$ROOT" "^chain\|morning-digest\|"
  hasnt "root: no reactive triggers"      "$ROOT" "^reactive\|"
fi
hasnt "root: dev-loop is not a skill"   "$ROOT" "^skill\|dev-loop\|"
hasnt "root: jsonrender is not a skill" "$ROOT" "^skill\|jsonrender\|"
# Every shipped skill entry parses (the skills: block is one line per skill).
WANT=$(awk '/^skills:/{f=1;next} f&&/^[a-zA-Z]/{f=0} f&&/^  [a-z0-9-]+:/{n++} END{print n}' "$ROOT_CFG")
GOT=$(grep -c '^skill|' <<< "$ROOT")
[ "$WANT" = "$GOT" ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: root skills: want $WANT records, got $GOT"; }

# The commented morning-digest example must stay valid YAML once uncommented, or an
# operator enabling it would stop the whole scheduler (invalid YAML exits 2).
EX=$(mktemp)
{ echo "chains:"; awk '/^  # morning-digest:/{f=1} f&&/^  #/{sub(/^  # /,"  "); print; next} f{exit}' "$ROOT_CFG"; } > "$EX"
has   "root: uncommented morning-digest example parses" "$(records "$EX")" \
      "chain|morning-digest|0 7 * * *|token-movers,github-trending,digest"
rm -f "$EX"

# --- failure modes: loud, never a half-parsed config ---
BAD=$(mktemp)
printf 'skills:\n  a: { enabled: true, schedule: "0 8 * * *" }\nchains:\n  c:\n    steps:\n      - skill: x, consume: [y]\n' > "$BAD"
bash "$SCRIPT" "$BAD" >/dev/null 2>&1; rc=$?
[ "$rc" = "2" ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: invalid YAML should exit 2 (got $rc)"; }
bash "$SCRIPT" "$BAD.missing" >/dev/null 2>&1; rc=$?
[ "$rc" = "2" ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: missing file should exit 2 (got $rc)"; }
printf 'model: x\n' > "$BAD"
[ -z "$(bash "$SCRIPT" "$BAD")" ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: config without sections should emit nothing"; }
rm -f "$BAD"

# --- legacy shim: an old scheduler.yml calls parse-aeon-config.sh by path ---
[ "$(bash "$SHIM" "$FIX/mixed.yml" | tr '\037' '|')" = "$OUT" ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: shim output differs from parse-diel-cloud-config.sh"; }
bash "$SHIM" "$FIX/mixed.yml.missing" >/dev/null 2>&1; rc=$?
[ "$rc" = "2" ] && pass=$((pass+1)) || { fail=$((fail+1)); echo "FAIL: shim should pass through exit 2 (got $rc)"; }

# --- Diel Cloud bridge: old keys through the alias map, config name resolver ---
BR=$(mktemp -d)
mkdir -p "$BR/skills/aeon-update" "$BR/skills/diel-cloud-update" "$BR/skills/weekly-aeoncard" "$BR/skills/aeon-doctor"
for d in aeon-update diel-cloud-update weekly-aeoncard aeon-doctor; do echo "# $d" > "$BR/skills/$d/SKILL.md"; done
cat > "$BR/$DIELCLOUD_CONFIG_LEGACY" <<'YML'
skills:
  aeon-update: { enabled: true, schedule: "0 6 * * 1" }
  weekly-aeoncard: { enabled: true, schedule: "0 9 * * 5" }
  diel-cloud-doctor: { enabled: true, schedule: "0 5 * * *" }
chains:
  upkeep:
    schedule: "0 4 * * *"
    steps:
      - skill: aeon-update
      - parallel: [weekly-aeoncard, diel-cloud-doctor]
YML
OUT=$(records "$BR/$DIELCLOUD_CONFIG_LEGACY")
has   "bridge: old key kept as written (cron state key)" "$OUT" "skill|aeon-update|true|0 6 * * 1|"
has   "bridge: chain steps kept as written" "$OUT" "chain|upkeep|0 4 * * *|aeon-update,weekly-aeoncard,diel-cloud-doctor"
RES=$(bash "$SCRIPT" --resolve-skills "$BR/$DIELCLOUD_CONFIG_LEGACY" | tr '\037' '|')
has   "bridge: old key runs the renamed dir when it exists" "$RES" "skill|diel-cloud-update|true|0 6 * * 1|"
has   "bridge: old key stays old when the new dir is missing" "$RES" "skill|weekly-aeoncard|true|0 9 * * 5|"
has   "bridge: new key falls back to the old dir" "$RES" "skill|aeon-doctor|true|0 5 * * *|"
has   "bridge: chain steps resolved" "$RES" "chain|upkeep|0 4 * * *|diel-cloud-update,weekly-aeoncard,aeon-doctor"
# No argument: the resolver picks the config (legacy wins while present).
cp "$FIX/mixed.yml" "$BR/$DIELCLOUD_CONFIG_NEW"
DEF=$( (cd "$BR" && DIELCLOUD_NAMES_QUIET=1 bash "$SCRIPT") | tr '\037' '|')
has   "bridge: default reads the legacy config while it exists" "$DEF" "skill|aeon-update|true|0 6 * * 1|"
rm "$BR/$DIELCLOUD_CONFIG_LEGACY"
DEF=$( (cd "$BR" && bash "$SCRIPT") | tr '\037' '|')
has   "bridge: default reads the new config when alone" "$DEF" "skill|digest|true|0 7 * * *|ai"
DEF=$( (cd "$BR" && DIELCLOUD_CONFIG="$FIX/mixed.yml" bash "$SCRIPT") | tr '\037' '|')
has   "bridge: DIELCLOUD_CONFIG overrides" "$DEF" "skill|digest|true|0 7 * * *|ai"
rm -rf "$BR"

echo "---"
echo "PASS: $pass   FAIL: $fail"
[ "$fail" -eq 0 ]
