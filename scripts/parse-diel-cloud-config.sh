#!/usr/bin/env bash
# parse-diel-cloud-config.sh - the scheduler's view of the Diel Cloud config
# (diel-cloud.yml, or legacy aeon.yml while it exists), as flat records.
#
# Replaces the line-regex parsers that used to live inline in
# .github/workflows/scheduler.yml. Those were not section-aware (a 2-space key
# under chains:/reactive:/channels: registered as a "skill") and not
# comment-aware (a commented `#   schedule: "0 7 * * *"` under chains: leaked
# into the chain above it). This reads the config with a real YAML parser (yq,
# mikefarah v4, preinstalled on GitHub's ubuntu runners), so only entries that
# actually live under the top-level skills: / chains: / reactive: keys count,
# and comments are never data.
#
# Usage:
#   parse-diel-cloud-config.sh [--resolve-skills] [path/to/config]
#
# scripts/parse-aeon-config.sh stays as a permanent exec shim to this file: an
# old customized scheduler.yml calls it by that path.
#
# Default config: the name resolver in scripts/lib/names.sh (DIELCLOUD_CONFIG
# or legacy AEON_YML_PATH / AEON_YML; else ./aeon.yml while it exists; else the
# diel-cloud.yml), so an old caller that passes aeon.yml and a new
# one that passes nothing read the same file.
#
# Skill names are the config keys as written (cron state is keyed by them, and
# the runner maps an old key to its renamed skill itself). --resolve-skills
# instead prints, for skill records and chain steps, the skills/<dir> that runs
# for each key (old key -> renamed dir when it exists, see
# scripts/lib/skill-aliases.json); dirs are looked up next to the config file.
#
# Output: one record per line, fields separated by the ASCII unit separator
# (0x1f) so empty fields survive `IFS=$'\x1f' read -r` (a tab would collapse):
#   skill    <name> <enabled:true|false> <schedule> <var>
#   chain    <name> <schedule> <comma-joined step skills (skill + parallel)>
#   reactive <handler> <on> <when>                 (one line per trigger rule)
#
# Skill `enabled` keeps the old scheduler semantics: an explicit true/false
# wins; when omitted, an inline flow entry (`name: { schedule: ... }`) is OFF
# and a block entry (name: then indented fields) is ON.
#
# Exit 0 on success. Exit 2 (message on stderr) when yq is missing or the config
# is not valid YAML, so the scheduler fails loudly instead of dispatching from
# a half-parsed config.
#
# Tests: scripts/tests/test_parse_diel_cloud_config.sh
set -euo pipefail

HERE_PAC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=scripts/lib/names.sh
. "$HERE_PAC/lib/names.sh"

RESOLVE=0
if [ "${1:-}" = "--resolve-skills" ]; then
  RESOLVE=1
  shift
fi
if [ -n "${1:-}" ]; then
  CONFIG="$1"
else
  CONFIG="$(dielcloud_config_path .)"
  CONFIG="${CONFIG#./}"
fi

if [ ! -f "$CONFIG" ]; then
  echo "parse-diel-cloud-config: $CONFIG not found" >&2
  exit 2
fi
if ! command -v yq >/dev/null 2>&1 || ! yq --version 2>&1 | grep -q 'mikefarah'; then
  echo "parse-diel-cloud-config: yq (github.com/mikefarah/yq v4) is required" >&2
  exit 2
fi

# yq: YAML -> JSON (aliases expanded), plus the list of skill keys written as
# inline flow maps (style is lost in JSON, and it decides the enabled default).
if ! DOC=$(yq -o=json -I=0 'explode(.) | {
    "doc": .,
    "flow": [(.skills // {}) | to_entries | .[] | select((.value | style) == "flow") | .key]
  }' "$CONFIG" 2>&1); then
  echo "parse-diel-cloud-config: $CONFIG is not valid YAML: $DOC" >&2
  exit 2
fi

RECORDS=$(printf '%s' "$DOC" | jq -r '
  def maps: if type == "object" then to_entries[] | select(.value | type == "object") else empty end;
  def okname: test("^[a-zA-Z0-9_-]+$");
  def str: if . == null then "" else tostring | gsub("[\n\u001f]"; " ") end;
  .flow as $flow
  | .doc as $d
  | (
      ($d.skills | maps | select(.key | okname)
        | .key as $k
        | (.value.enabled | if . == null then "" else tostring end) as $e
        | (if $e == "true" then "true"
           elif $e == "false" then "false"
           elif ($flow | any(. == $k)) then "false"
           else "true" end) as $en
        | ["skill", $k, $en, (.value.schedule | str), (.value.var | str)]),
      ($d.chains | maps | select(.key | okname)
        | ["chain", .key, (.value.schedule | str),
           ([.value.steps // [] | if type == "array" then .[] else empty end
             | select(type == "object")
             | ((.parallel // [] | if type == "array" then .[] else . end), (.skill // empty))
             | str | select(okname)] | join(","))]),
      ($d.reactive | maps | select(.key | okname)
        | .key as $h
        | .value.trigger // []
        | if type == "array" then .[] else . end
        | select(type == "object" and .on != null and .when != null)
        | ["reactive", $h, (.on | str), (.when | str)])
    )
  | join("\u001f")')

if [ "$RESOLVE" != 1 ]; then
  [ -z "$RECORDS" ] || printf '%s\n' "$RECORDS"
  exit 0
fi

# --resolve-skills: map skill keys and chain steps to the dir that runs.
ROOT="$(dirname "$CONFIG")"
while IFS=$'\x1f' read -r KIND F1 F2 F3 F4; do
  case "$KIND" in
    skill)
      printf 'skill\x1f%s\x1f%s\x1f%s\x1f%s\n' "$(dielcloud_skill_name "$F1" "$ROOT")" "$F2" "$F3" "$F4"
      ;;
    chain)
      STEPS=""
      IFS=, read -r -a PARTS <<<"$F3"
      for P in ${PARTS[@]+"${PARTS[@]}"}; do
        STEPS="${STEPS:+$STEPS,}$(dielcloud_skill_name "$P" "$ROOT")"
      done
      printf 'chain\x1f%s\x1f%s\x1f%s\n' "$F1" "$F2" "$STEPS"
      ;;
    "") ;;
    *)
      printf '%s\x1f%s\x1f%s\x1f%s\n' "$KIND" "$F1" "$F2" "$F3"
      ;;
  esac
done <<<"$RECORDS"
