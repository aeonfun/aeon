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
