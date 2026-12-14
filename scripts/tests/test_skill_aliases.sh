#!/usr/bin/env bash
# test_skill_aliases.sh - an old skill key (aeon-update, aeon-doctor,
# weekly-aeoncard) runs the new skill when skills/<new>/SKILL.md exists, the old
# dir otherwise (scripts/lib/skill-aliases.json via names.sh and names.py).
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
py() {
  python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import names; print(names.skill_name(sys.argv[2], sys.argv[3]))' \
    "$ROOT_DIR/scripts/lib" "$1" "$2"
}

T="$(mktemp -d)"
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/scripts/lib"
cp "$ROOT_DIR/scripts/lib/skill-aliases.json" "$T/scripts/lib/"
add() { mkdir -p "$T/skills/$1" && echo "# $1" >"$T/skills/$1/SKILL.md"; }

for pair in aeon-update:diel-cloud-update aeon-doctor:diel-cloud-doctor weekly-aeoncard:weekly-card; do
  old="${pair%%:*}"
  new="${pair#*:}"
  add "$old"
  # only the old dir: the old key runs it
  eq "$old old dir (sh)" "$(dielcloud_skill_name "$old" "$T")" "$old"
  eq "$old old dir (py)" "$(py "$old" "$T")" "$old"
  # a new key before its dir landed falls back to the old dir
  eq "$new falls back (sh)" "$(dielcloud_skill_name "$new" "$T")" "$old"
  eq "$new falls back (py)" "$(py "$new" "$T")" "$old"
  # new dir present: the old key runs the new skill
  add "$new"
  eq "$old new dir (sh)" "$(dielcloud_skill_name "$old" "$T")" "$new"
  eq "$old new dir (py)" "$(py "$old" "$T")" "$new"
  eq "$new itself (sh)" "$(dielcloud_skill_name "$new" "$T")" "$new"
done
# a key with no alias is never touched
add plain
eq "plain (sh)" "$(dielcloud_skill_name plain "$T")" "plain"
eq "plain (py)" "$(py plain "$T")" "plain"
eq "missing (sh)" "$(dielcloud_skill_name nothing-here "$T")" "nothing-here"

# the alias map must sit outside catalog/ (old update scripts treat catalog/*.json
# as operator-owned and would never sync it)
case "$DIELCLOUD_ALIASES_FILE" in catalog/*) echo "FAIL alias map under catalog/" && fail=1 ;; *) pass=$((pass + 1)) ;; esac

if [ "$fail" -ne 0 ]; then
  echo "test_skill_aliases.sh: FAILED ($pass passed)"
  exit 1
fi
echo "test_skill_aliases.sh: $pass passed"
