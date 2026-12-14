#!/usr/bin/env bash
# test_names.sh - scripts/lib/names.sh resolves old (Aeon) and new (Diel Cloud)
# names like names.py and apps/dashboard/lib/names.ts: env override, legacy
# aeon.yml wins while present, diel-cloud.yml when alone, a warning when both exist.
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
# shellcheck source=scripts/lib/names.sh
. "$ROOT_DIR/scripts/lib/names.sh"

fail=0
pass=0
eq() {
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1))
  else
    echo "FAIL $1: want [$3] got [$2]"
    fail=1
  fi
}

yes() {
  if "$@"; then pass=$((pass + 1)); else echo "FAIL want true: $*"; fail=1; fi
}
no() {
  if "$@"; then echo "FAIL want false: $*"; fail=1; else pass=$((pass + 1)); fi
}

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
unset DIELCLOUD_CONFIG AEON_YML AEON_YML_PATH DIELCLOUD_DB AEON_DB

# config: diel-cloud.yml when neither / alone
eq "config none" "$(dielcloud_config_path "$T")" "$T/diel-cloud.yml"
: >"$T/diel-cloud.yml"
eq "config new alone" "$(dielcloud_config_path "$T" 2>/dev/null)" "$T/diel-cloud.yml"
# legacy wins while present, and both present warns on stderr
: >"$T/aeon.yml"
eq "config legacy wins" "$(dielcloud_config_path "$T" 2>/dev/null)" "$T/aeon.yml"
warn="$(dielcloud_config_path "$T" 2>&1 >/dev/null)"
case "$warn" in *"both aeon.yml and diel-cloud.yml exist"*) pass=$((pass + 1)) ;; *) echo "FAIL both warn: [$warn]" && fail=1 ;; esac
eq "quiet" "$(DIELCLOUD_NAMES_QUIET=1 dielcloud_config_path "$T" 2>&1 >/dev/null)" ""
yes dielcloud_both_configs "$T"
rm "$T/diel-cloud.yml"
eq "legacy alone no warn" "$(dielcloud_config_path "$T" 2>&1 >/dev/null)" ""
# env override: new name first, relative from root
eq "env new" "$(DIELCLOUD_CONFIG=x.yml AEON_YML=y.yml dielcloud_config_path "$T")" "$T/x.yml"
eq "env legacy path" "$(AEON_YML_PATH=/abs/z.yml dielcloud_config_path "$T")" "/abs/z.yml"
eq "env legacy" "$(AEON_YML=y.yml dielcloud_config_path "$T")" "$T/y.yml"

# db
eq "db new" "$(dielcloud_db_path "$T")" "$T/diel-cloud.db"
: >"$T/aeon.db"
eq "db legacy" "$(dielcloud_db_path "$T")" "$T/aeon.db"

# state read new then old
mkdir -p "$T/memory/topics"
eq "state none" "$(dielcloud_update_state_path "$T")" "$T/memory/topics/diel-cloud-update-state.json"
echo '{}' >"$T/memory/topics/aeon-update-state.json"
eq "state legacy" "$(dielcloud_update_state_path "$T")" "$T/memory/topics/aeon-update-state.json"
echo '{}' >"$T/memory/topics/diel-cloud-update-state.json"
eq "state new" "$(dielcloud_update_state_path "$T")" "$T/memory/topics/diel-cloud-update-state.json"

# branches
for b in aeon-update/sync-abc1234 diel-cloud-update/sync-abc1234; do
  yes dielcloud_is_update_sync_branch "$b"
done
yes dielcloud_is_update_branch diel-cloud-update/migrate-names
no dielcloud_is_update_sync_branch diel-cloud-update/migrate-names
no dielcloud_is_update_branch main

# env helper
eq "env DIELCLOUD_ first" "$(DIELCLOUD_MODEL=a AEON_MODEL=b dielcloud_env MODEL)" "a"
eq "env AEON_ fallback" "$(DIELCLOUD_MODEL='' AEON_MODEL=b dielcloud_env MODEL)" "b"
eq "env default" "$(dielcloud_env NO_SUCH_THING def)" "def"

# the shell parser reads the same map as names.py
want="$(python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1]))["aliases"]; print("\n".join(f"{k} {v}" for k,v in d.items()))' "$ROOT_DIR/scripts/lib/skill-aliases.json")"
eq "alias pairs" "$(_dielcloud_alias_pairs "$ROOT_DIR")" "$want"
eq "alias" "$(dielcloud_skill_alias aeon-update)" "diel-cloud-update"
eq "alias identity" "$(dielcloud_skill_alias other)" "other"

if [ "$fail" -ne 0 ]; then
  echo "test_names.sh: FAILED ($pass passed)"
  exit 1
fi
echo "test_names.sh: $pass passed"
