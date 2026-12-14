# shellcheck shell=bash
# names.sh - one place that knows both the old (Aeon) and new (Diel Cloud) names.
#
# Bridge release P1: the old names are still the ones in use. These helpers only
# teach readers the new names, so a fork that syncs this release already
# understands a repo that has moved to them. Same rules as scripts/lib/names.py
# and apps/dashboard/lib/names.ts; keep the three in step (tests:
# scripts/tests/test_names.sh, test_names.py, apps/dashboard/lib/names.test.ts).
#
# Source it:   . "$ROOT/scripts/lib/names.sh"
# No set -e/-u side effects; every function prints its answer on stdout.
#
# API
#   Variables
#     DIELCLOUD_CONFIG_LEGACY=aeon.yml       DIELCLOUD_CONFIG_NEW=diel-cloud.yml
#     DIELCLOUD_DB_LEGACY=aeon.db            DIELCLOUD_DB_NEW=diel-cloud.db
#     DIELCLOUD_UPDATE_STATE_LEGACY=memory/topics/aeon-update-state.json
#     DIELCLOUD_UPDATE_STATE_NEW=memory/topics/diel-cloud-update-state.json
#     DIELCLOUD_ALIASES_FILE=scripts/lib/skill-aliases.json
#
#   dielcloud_env SUFFIX [DEFAULT]
#       $DIELCLOUD_<SUFFIX>, else $AEON_<SUFFIX>, else DEFAULT. Empty = unset.
#   dielcloud_config_path [ROOT]
#       $DIELCLOUD_CONFIG, else legacy $AEON_YML_PATH / $AEON_YML (relative
#       paths are taken from ROOT); else ROOT/aeon.yml when it exists (legacy
#       wins while present); else ROOT/diel-cloud.yml. ROOT defaults to ".".
#       When both config files exist it also prints one warning line on stderr
#       (silence with DIELCLOUD_NAMES_QUIET=1).
#   dielcloud_db_path [ROOT]
#       $DIELCLOUD_DB, else ROOT/aeon.db when it exists, else ROOT/diel-cloud.db.
#   dielcloud_both_configs [ROOT]       exit 0 when aeon.yml and diel-cloud.yml both exist.
#   dielcloud_update_state_path [ROOT]
#       State file to read: the new path when it exists, else the legacy one
#       when it exists, else the new path.
#   dielcloud_is_update_branch BRANCH       exit 0 for aeon-update/* or diel-cloud-update/*.
#   dielcloud_is_update_sync_branch BRANCH  same for the */sync-* branches.
#   dielcloud_skill_alias NAME [ROOT]
#       The new name for an old key from the alias map (identity otherwise).
#   dielcloud_skill_name NAME [ROOT]
#       Which skills/<dir> runs for a config key: an old key maps to its new
#       name when ROOT/skills/<new>/SKILL.md exists, else stays old; a new key
#       whose dir is missing falls back to the old dir when that exists.
#   dielcloud_legacy_skill_name NAME [ROOT]
#       The old name for a new skill name from the alias map (identity otherwise).

DIELCLOUD_CONFIG_LEGACY=aeon.yml
DIELCLOUD_CONFIG_NEW=diel-cloud.yml
DIELCLOUD_DB_LEGACY=aeon.db
DIELCLOUD_DB_NEW=diel-cloud.db
DIELCLOUD_UPDATE_STATE_LEGACY=memory/topics/aeon-update-state.json
DIELCLOUD_UPDATE_STATE_NEW=memory/topics/diel-cloud-update-state.json
DIELCLOUD_ALIASES_FILE=scripts/lib/skill-aliases.json
_DIELCLOUD_NAMES_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

dielcloud_env() {
  local new="DIELCLOUD_$1" old="AEON_$1"
  if [ -n "${!new:-}" ]; then
    printf '%s\n' "${!new}"
  elif [ -n "${!old:-}" ]; then
    printf '%s\n' "${!old}"
  elif [ $# -ge 2 ]; then
    printf '%s\n' "$2"
  fi
}

_dielcloud_from_root() {
  case "$2" in
    /*) printf '%s\n' "$2" ;;
    *) printf '%s/%s\n' "$1" "$2" ;;
  esac
}

dielcloud_both_configs() {
  local root="${1:-.}"
  [ -f "$root/$DIELCLOUD_CONFIG_LEGACY" ] && [ -f "$root/$DIELCLOUD_CONFIG_NEW" ]
}

dielcloud_config_path() {
  local root="${1:-.}" v
  for v in "${DIELCLOUD_CONFIG:-}" "${AEON_YML_PATH:-}" "${AEON_YML:-}"; do
    if [ -n "$v" ]; then
      _dielcloud_from_root "$root" "$v"
      return 0
    fi
  done
  if dielcloud_both_configs "$root" && [ "${DIELCLOUD_NAMES_QUIET:-}" != 1 ]; then
    echo "warning: both $DIELCLOUD_CONFIG_LEGACY and $DIELCLOUD_CONFIG_NEW exist: $DIELCLOUD_CONFIG_LEGACY is the one in use; remove $DIELCLOUD_CONFIG_NEW or migrate to it" >&2
  fi
  if [ -f "$root/$DIELCLOUD_CONFIG_LEGACY" ]; then
    printf '%s/%s\n' "$root" "$DIELCLOUD_CONFIG_LEGACY"
  else
    printf '%s/%s\n' "$root" "$DIELCLOUD_CONFIG_NEW"
  fi
}

dielcloud_db_path() {
  local root="${1:-.}" v
  for v in "${DIELCLOUD_DB:-}" "${AEON_DB:-}"; do
    if [ -n "$v" ]; then
      _dielcloud_from_root "$root" "$v"
      return 0
    fi
  done
  if [ -e "$root/$DIELCLOUD_DB_LEGACY" ]; then
    printf '%s/%s\n' "$root" "$DIELCLOUD_DB_LEGACY"
  else
    printf '%s/%s\n' "$root" "$DIELCLOUD_DB_NEW"
  fi
}

dielcloud_update_state_path() {
  local root="${1:-.}"
  if [ -f "$root/$DIELCLOUD_UPDATE_STATE_NEW" ]; then
    printf '%s/%s\n' "$root" "$DIELCLOUD_UPDATE_STATE_NEW"
  elif [ -f "$root/$DIELCLOUD_UPDATE_STATE_LEGACY" ]; then
    printf '%s/%s\n' "$root" "$DIELCLOUD_UPDATE_STATE_LEGACY"
  else
    printf '%s/%s\n' "$root" "$DIELCLOUD_UPDATE_STATE_NEW"
  fi
}

dielcloud_is_update_branch() {
  case "${1:-}" in
    aeon-update/* | diel-cloud-update/*) return 0 ;;
  esac
  return 1
}

dielcloud_is_update_sync_branch() {
  case "${1:-}" in
    aeon-update/sync-* | diel-cloud-update/sync-*) return 0 ;;
  esac
  return 1
}

# Print "old new" pairs from the alias map (ROOT copy first, else the one next
# to this file). Plain awk, no jq: one "old": "new" pair per line inside "aliases".
_dielcloud_alias_pairs() {
  local root="${1:-.}" file
  file="$root/$DIELCLOUD_ALIASES_FILE"
  [ -f "$file" ] || file="$_DIELCLOUD_NAMES_DIR/skill-aliases.json"
  [ -f "$file" ] || return 0
  awk '
    /"aliases"[[:space:]]*:/ { on=1; next }
    on && /}/ { on=0 }
    on && match($0, /"[^"]+"[[:space:]]*:[[:space:]]*"[^"]+"/) {
      pair = substr($0, RSTART, RLENGTH)
      gsub(/"/, "", pair)
      split(pair, kv, /[[:space:]]*:[[:space:]]*/)
      print kv[1], kv[2]
    }
  ' "$file"
}

dielcloud_skill_alias() {
  local name="$1" root="${2:-.}" old new
  while read -r old new; do
    if [ "$old" = "$name" ]; then
      printf '%s\n' "$new"
      return 0
    fi
  done < <(_dielcloud_alias_pairs "$root")
  printf '%s\n' "$name"
}

dielcloud_skill_name() {
  local name="$1" root="${2:-.}" old new
  while read -r old new; do
    if [ "$old" = "$name" ]; then
      if [ -f "$root/skills/$new/SKILL.md" ]; then
        printf '%s\n' "$new"
      else
        printf '%s\n' "$name"
      fi
      return 0
    fi
    if [ "$new" = "$name" ] && [ ! -f "$root/skills/$new/SKILL.md" ] && [ -f "$root/skills/$old/SKILL.md" ]; then
      printf '%s\n' "$old"
      return 0
    fi
  done < <(_dielcloud_alias_pairs "$root")
  printf '%s\n' "$name"
}

dielcloud_legacy_skill_name() {
  local name="$1" root="${2:-.}" old new
  while read -r old new; do
    if [ "$new" = "$name" ]; then
      printf '%s\n' "$old"
      return 0
    fi
  done < <(_dielcloud_alias_pairs "$root")
  printf '%s\n' "$name"
}
