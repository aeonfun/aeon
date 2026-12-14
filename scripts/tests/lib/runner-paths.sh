# shellcheck shell=bash
# runner-paths.sh - test helpers that find the skill runner workflow and the
# operator config under either name during the Diel Cloud rename.
#
#   . "$ROOT/scripts/tests/lib/runner-paths.sh"
#   runner_workflow ROOT   .github/workflows/diel-cloud.yml when it exists, else
#                          the legacy .github/workflows/aeon.yml (absolute path)
#   runner_workflow_name ROOT   the file name only (what `gh workflow run` takes)
#   config_file ROOT       the config the name resolver picks (scripts/lib/names.sh)

runner_workflow() {
  local root="${1:-.}"
  if [ -f "$root/.github/workflows/diel-cloud.yml" ]; then
    printf '%s\n' "$root/.github/workflows/diel-cloud.yml"
  else
    printf '%s\n' "$root/.github/workflows/aeon.yml"
  fi
}

runner_workflow_name() {
  local wf
  wf=$(runner_workflow "${1:-.}")
  printf '%s\n' "${wf##*/}"
}

config_file() {
  local root="${1:-.}"
  # shellcheck source=scripts/lib/names.sh
  (. "$root/scripts/lib/names.sh" && DIELCLOUD_NAMES_QUIET=1 dielcloud_config_path "$root")
}

# openrouter_defaults ROOT -> sets OR_TITLE (the default app title) and
# OR_SESSION (the default session id prefix, e.g. "diel-cloud") from
# harness-adapter/lib/openrouter-attribution.sh with no fork overrides, so the
# attribution tests follow that file through the rename.
openrouter_defaults() {
  local root="${1:-.}" out
  out=$(env -u OPENROUTER_APP_TITLE -u OPENROUTER_SESSION_ID -u DIELCLOUD_SKILL -u AEON_SKILL \
    -u SKILL_NAME -u GITHUB_RUN_ID bash -c '. "$1/harness-adapter/lib/openrouter-attribution.sh" \
      && printf "%s\n%s\n" "$OR_ATTR_TITLE" "$OR_ATTR_SESSION_ID"' _ "$root")
  OR_TITLE=${out%%$'\n'*}
  OR_SESSION=${out#*$'\n'}
  OR_SESSION=${OR_SESSION%:local}
  export OR_TITLE OR_SESSION
}
