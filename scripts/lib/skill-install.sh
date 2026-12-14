#!/usr/bin/env bash
# skill-install.sh — shared helpers for the two skill installers:
#   bin/add-skill            (any GitHub repo, scans for SKILL.md)
#   bin/install-skill-pack   (curated community packs with a skills-pack.json manifest)
#
# SOURCED, never executed. Before this file existed each installer carried its
# own copy of: frontmatter parsing, trusted-source check, tarball fetch+extract,
# skills.lock provenance upsert, and config (diel-cloud.yml) insertion. Centralising them here
# keeps the two entry points thin and their shared behaviour identical.
#
# Every function is Bash 3.2-compatible (macOS ships 3.2 — no associative
# arrays, no ${var^^}) and takes explicit path arguments rather than reading
# caller globals, so each installer stays in control of where its skills/,
# config file, and skills.lock live.

# skill_fm <skill_md> <field>
#   Echo a single frontmatter scalar (first match) from a SKILL.md's --- block,
#   with surrounding double-quotes stripped. Empty output if the field is absent.
skill_fm() {
  local file="$1" field="$2"
  sed -n '/^---$/,/^---$/p' "$file" \
    | grep -E "^[[:space:]]*${field}:" \
    | head -1 \
    | sed "s/^[[:space:]]*${field}:[[:space:]]*//; s/^\"//; s/\"$//"
}

# skill_is_trusted <repo> <trusted_file>
#   Return 0 if <repo> (owner/repo) or its owner is listed in <trusted_file>,
#   else 1. Blank lines and #-comments in the file are ignored.
skill_is_trusted() {
  local repo="$1" trusted_file="$2" owner="${1%%/*}" line
  [[ -f "$trusted_file" ]] || return 1
  while IFS= read -r line; do
    line="${line%%#*}"; line="${line// /}"
    [[ -z "$line" ]] && continue
    if [[ "$line" == "$repo" ]] || [[ "$line" == "$owner" ]]; then
      return 0
    fi
  done < "$trusted_file"
  return 1
}

# skill_fetch_repo <repo> <branch> <dest_dir>
#   Download owner/repo@branch as a tarball into <dest_dir>, extract it, and echo
#   the extracted top-level directory. Tries refs/heads/<branch>, then
#   refs/tags/<branch>, then the repo's actual default branch (callers default
#   <branch> to "main", which silently fails on every repo still on "master").
#   Returns non-zero (message on stderr) on failure — callers should use:
#     root=$(skill_fetch_repo "$REPO" "$BRANCH" "$TMP") || exit 1
skill_fetch_repo() {
  local repo="$1" branch="$2" dest="$3" url root default_branch
  url="https://github.com/$repo/archive/refs/heads/$branch.tar.gz"
  if ! curl -sfL "$url" -o "$dest/repo.tar.gz" 2>/dev/null; then
    url="https://github.com/$repo/archive/refs/tags/$branch.tar.gz"
    if ! curl -sfL "$url" -o "$dest/repo.tar.gz" 2>/dev/null; then
      # Neither a branch nor a tag by that name. Ask GitHub what the repo's
      # default branch actually is and retry once — a pack on "master" is
      # otherwise uninstallable by the documented one-command form, with a
      # failure that reads like the repo doesn't exist.
      default_branch=$(curl -sfL --max-time 10 "https://api.github.com/repos/$repo" 2>/dev/null \
        | sed -n 's/.*"default_branch": *"\([^"]*\)".*/\1/p' | head -1)
      if [[ -z "$default_branch" ]] || [[ "$default_branch" == "$branch" ]]; then
        echo "Failed to fetch $repo (branch/tag: $branch)" >&2
        return 1
      fi
      url="https://github.com/$repo/archive/refs/heads/$default_branch.tar.gz"
      if ! curl -sfL "$url" -o "$dest/repo.tar.gz" 2>/dev/null; then
        echo "Failed to fetch $repo (branch/tag: $branch, default: $default_branch)" >&2
        return 1
      fi
      branch="$default_branch"
      echo "  note: '$branch' not found — using default branch '$default_branch'" >&2
    fi
  fi
  # Callers run this in a command substitution, so an exported variable would not
  # survive the subshell. Drop the ref that was actually fetched next to the
  # tarball instead; callers read it back to keep skills.lock provenance honest.
  printf '%s' "$branch" > "$dest/.skill-fetch-branch"
  tar -xzf "$dest/repo.tar.gz" -C "$dest" 2>/dev/null
  root=$(find "$dest" -mindepth 1 -maxdepth 1 -type d | head -1)
  if [[ -z "$root" ]]; then
    echo "Failed to extract repository" >&2
    return 1
  fi
  printf '%s\n' "$root"
}

# skill_commit_sha <repo> <path> <ref>
#   Echo the 40-hex sha of the last commit on <ref> that touched <path>, or
#   "unknown". Tries `gh api` first (authenticated, higher rate limit), then the
#   same public REST endpoint without auth, so a missing or expired gh login no
#   longer leaves every skills.lock entry without provenance.
skill_commit_sha() {
  local repo="$1" path="$2" ref="$3" sha=""
  # -X GET is required: `gh api` switches to POST as soon as a -f field is
  # present, POST /repos/{o}/{r}/commits 404s, and gh prints that error body on
  # STDOUT. -f sha= pins the log to the ref actually fetched, not the default.
  sha=$(gh api -X GET "repos/$repo/commits" -f path="$path" -f sha="$ref" -f per_page=1 \
    --jq '.[0].sha' 2>/dev/null || true)
  if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
    sha=$(curl -sfL --max-time 10 -G "https://api.github.com/repos/$repo/commits" \
      --data-urlencode "path=$path" --data-urlencode "sha=$ref" -d per_page=1 2>/dev/null \
      | jq -r '.[0].sha // empty' 2>/dev/null || true)
  fi
  [[ "$sha" =~ ^[0-9a-f]{40}$ ]] || sha="unknown"
  printf '%s\n' "$sha"
}

# skill_lock_upsert <lock_file> <entry_json>
#   Ensure <lock_file> holds a JSON array, then replace any existing element with
#   the same .skill_name and append <entry_json>. Requires jq. This is the one
#   provenance-write path for both installers (schemas differ only in which
#   fields the caller puts in <entry_json>).
skill_lock_upsert() {
  local lock_file="$1" entry="$2"
  if [[ ! -f "$lock_file" ]] || [[ ! -s "$lock_file" ]]; then
    echo "[]" > "$lock_file"
  fi
  jq --argjson entry "$entry" \
    '[.[] | select(.skill_name != $entry.skill_name)] + [$entry]' \
    "$lock_file" > "${lock_file}.tmp" && mv "${lock_file}.tmp" "$lock_file"
}

# skill_may_replace <skills_dir> <lock_file> <slug> <repo>
#   Both installers remove skills/<slug> before copying the new version in, and
#   <slug> comes from the pack. Return 0 when that is safe: nothing is there
#   yet, or skills.lock records this skill as installed from the same <repo>
#   (an update of your own install). Return 1 for anything else: a first-party
#   skill, a skill from another source, or a directory skills.lock knows
#   nothing about. Without this a pack could ship a skill named after an
#   existing one and replace it, including skills/security, whose
#   trusted-sources.txt decides which sources skip the security scan.
#   --force does not override it: that flag accepts a scan finding, it does not
#   authorise deleting a skill from another source. Fails closed without jq or
#   with an unreadable lock file. Repo names compare case-insensitively, as
#   GitHub's do.
skill_may_replace() {
  local skills_dir="$1" lock_file="$2" slug="$3" repo="$4" recorded
  [[ -e "$skills_dir/$slug" || -L "$skills_dir/$slug" ]] || return 0
  [[ -s "$lock_file" ]] || return 1
  recorded=$(jq -r --arg name "$slug" \
    '[.[] | select(.skill_name == $name)][0].source_repo // empty' "$lock_file" 2>/dev/null) || return 1
  [[ -n "$recorded" ]] || return 1
  recorded=$(skill_normalize_repo "$recorded")
  repo=$(skill_normalize_repo "$repo")
  [[ "$(printf '%s' "$recorded" | tr '[:upper:]' '[:lower:]')" == "$(printf '%s' "$repo" | tr '[:upper:]' '[:lower:]')" ]]
}

# skill_normalize_repo <repo>
#   Echo <repo> as owner/repo. Both installers take the repo as typed, so the
#   same source can arrive as owner/repo, https://github.com/owner/repo,
#   http://www.github.com/owner/repo/ or owner/repo.git. skills.lock records the
#   normalized form and skill_may_replace compares it, so one source is never
#   mistaken for another and refused its own update. Anything still not shaped
#   like owner/repo is echoed as-is: callers reject it, and it can only ever
#   compare unequal (refuse), never match a different source.
skill_normalize_repo() {
  local repo="$1"
  repo="${repo#http://}"
  repo="${repo#https://}"
  repo="${repo#www.github.com/}"
  repo="${repo#github.com/}"
  while [[ "$repo" == */ ]]; do repo="${repo%/}"; done
  repo="${repo%.git}"
  while [[ "$repo" == */ ]]; do repo="${repo%/}"; done
  printf '%s\n' "$repo"
}

# skill_replace_refused <slug> <repo>
#   Echo the message both installers print when skill_may_replace says no.
skill_replace_refused() {
  echo "  ✗ refused: skills/$1 already exists and was not installed from $2."
  echo "    Installing would delete it. Remove it yourself first if that is what you want."
}

# skill_slug_reserved <slug>
#   Return 0 when <slug> names a directory under skills/ that holds installer
#   config, not a skill. skills/security/trusted-sources.txt lists the sources
#   that skip the security scan, so no install may create or replace that
#   directory: skill_may_replace alone would let a pack plant it on an instance
#   where it is missing. Compared case-insensitively, since macOS and Windows
#   checkouts treat skills/Security as the same directory.
skill_slug_reserved() {
  [[ "$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')" == "security" ]]
}

# skill_slug_reserved_msg <slug>
#   Echo the message both installers print when skill_slug_reserved says yes.
skill_slug_reserved_msg() {
  echo "  ✗ refused: '$1' is a reserved name. skills/security holds the installer's"
  echo "    trusted-sources list, so no skill can be installed there."
}

# skill_normalize_schedule <schedule> <fallback>
#   Echo a schedule the scheduler can actually fire. scripts/cron-due.sh only
#   matches 5 numeric cron fields (plus the "workflow_dispatch" / "reactive"
#   values the scheduler skips on purpose), so a pack that declared "daily" used
#   to land in the config verbatim and never run, with nothing warning about it.
#   Common aliases (hourly, daily, weekly, monthly, yearly, with or without a
#   leading "@") map to their standard cron meaning; anything else becomes
#   <fallback>. A value that already works is echoed unchanged, so callers spot
#   a rewrite by comparing input and output.
skill_normalize_schedule() {
  local schedule="$1" fallback="$2" alias f1 f2 f3 f4 f5 extra
  local field_re='^[0-9*,/-]+$'
  case "$schedule" in
    workflow_dispatch|reactive) printf '%s\n' "$schedule"; return 0 ;;
  esac
  read -r f1 f2 f3 f4 f5 extra <<< "$schedule"
  if [[ -n "$f5" && -z "$extra" \
        && "$f1" =~ $field_re && "$f2" =~ $field_re && "$f3" =~ $field_re \
        && "$f4" =~ $field_re && "$f5" =~ $field_re ]]; then
    printf '%s\n' "$schedule"
    return 0
  fi
  alias=$(printf '%s' "$schedule" | tr -d '[:space:]' | tr '[:upper:]' '[:lower:]')
  case "${alias#@}" in
    hourly)          printf '%s\n' "0 * * * *" ;;
    daily|midnight)  printf '%s\n' "0 0 * * *" ;;
    weekly)          printf '%s\n' "0 0 * * 0" ;;
    monthly)         printf '%s\n' "0 0 1 * *" ;;
    yearly|annually) printf '%s\n' "0 0 1 1 *" ;;
    *)               printf '%s\n' "$fallback" ;;
  esac
}

# skill_add_to_config <config> <slug> <enabled> <schedule>
#   Insert "  <slug>: { enabled: <enabled>, schedule: \"<schedule>\" }" before the
#   "# --- Fallback" marker (or before the first top-level block / at EOF when no
#   marker exists). No-op if <slug> is already present. Echoes a status line.
#   A schedule the scheduler cannot fire is rewritten via skill_normalize_schedule
#   (unknown values fall back to "0 12 * * *", the installers' default) and a
#   warning line is printed.
skill_add_to_config() {
  local cfg="$1" slug="$2" enabled="$3" schedule="$4" entry_line normalized
  [[ -f "$cfg" ]] || return 0
  if grep -q "^  $slug:" "$cfg" 2>/dev/null; then
    echo "    -> already in ${cfg##*/}"
    return 0
  fi
  normalized=$(skill_normalize_schedule "$schedule" "0 12 * * *")
  if [[ "$normalized" != "$schedule" ]]; then
    echo "    warning: schedule \"$schedule\" is not a 5-field cron, so the scheduler would never run it; using \"$normalized\""
    schedule="$normalized"
  fi
  entry_line="  $slug: { enabled: $enabled, schedule: \"$schedule\" }"
  if grep -q "^  # --- Fallback" "$cfg"; then
    awk -v entry="$entry_line" \
      '/^  # --- Fallback/ { print entry }  { print }' \
      "$cfg" > "${cfg}.tmp" && mv "${cfg}.tmp" "$cfg"
  else
    awk -v entry="$entry_line" '
      /^[a-z]+:/ && NR > 1 && !inserted { print entry; inserted=1 }
      { print }
      END { if (!inserted) print entry }
    ' "$cfg" > "${cfg}.tmp" && mv "${cfg}.tmp" "$cfg"
  fi
  echo "    -> added to ${cfg##*/} (enabled: $enabled, schedule: \"$schedule\")"
}

# skill_add_to_aeon_yml: the old name, kept for installers and forks that still
# call it (Diel Cloud rename bridge).
skill_add_to_aeon_yml() { skill_add_to_config "$@"; }

# skill_log_force_install <security_log> <slug> <source>
#   Append a timestamped FORCE_INSTALL audit line, creating the log's parent dir.
#   Called when an installer bypasses a failed security scan via --force.
skill_log_force_install() {
  local security_log="$1" slug="$2" source="$3"
  mkdir -p "$(dirname "$security_log")"
  echo "  $(date -u '+%Y-%m-%dT%H:%M:%SZ') FORCE_INSTALL: $slug from $source" >> "$security_log"
}
