#!/usr/bin/env bash
# validate-pack.sh — Local pre-flight validator for community skill-pack authors.
#
# Why this exists:
#   The friction before a community-pack PR isn't the PR format (the
#   PULL_REQUEST_TEMPLATE handles that) — it's "does my pack actually meet the
#   requirements `install-skill-pack` enforces?" This script runs the same
#   structural invariants the installer checks, plus the publishing-checklist
#   items from docs/community-skill-packs.md, against a LOCAL pack directory —
#   so authors catch problems before opening a PR, and maintainers have one
#   runnable definition of "valid pack" to point reviewers at.
#
# Usage:
#   ./scripts/validate-pack.sh [pack-dir]            Validate a local pack directory (default: .)
#   ./scripts/validate-pack.sh pack-dir --path sub   Manifest lives in a subdirectory (skills-pack.json under sub/)
#   ./scripts/validate-pack.sh --help                Show this help
#
# What it checks (mirrors install-skill-pack + docs/community-skill-packs.md):
#   ERROR  (fails the run, exit 1) — install-skill-pack would reject or mis-handle:
#     - skills-pack.json missing or not valid JSON
#     - skills[] missing or empty
#     - a skill with no slug, or a slug containing anything but [A-Za-z0-9_-]
#     - a skill path containing '..'
#     - a declared skill whose SKILL.md is missing on disk
#     - a capability outside the locked taxonomy (sourced from install-skill-pack)
#     - a schedule that is neither 5 cron fields nor a known alias (would install as the default)
#   WARNING (advisory, exit unaffected) — valid to install but worth fixing:
#     - missing recommended manifest fields (name/version/description/author)
#     - no LICENSE file or no manifest `license` (publishing checklist #1)
#     - SKILL.md missing frontmatter name:/description:
#     - category outside the documented vocabulary
#     - a schedule alias like "daily" (install rewrites it to 5 cron fields)
#     - default_enabled:true on a skill that looks like it writes/sends/posts
#     - a skills/*/SKILL.md present on disk but absent from the manifest (won't install)
#     - a skill observed to use a capability it does not declare (claim vs. code,
#       via verify-pack-claims.py — capabilities are documentation, not a gate)
#
# Exit codes: 0 = no ERRORs (WARNINGs allowed), 1 = at least one ERROR, 2 = bad invocation.
#
# Sandbox note: pure-local, no network. Reads only the pack directory and the
# sibling install-skill-pack for the capability taxonomy. No env-var-auth'd
# calls, no curl — nothing the GitHub Actions sandbox blocks.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
INSTALL_SCRIPT="$ROOT_DIR/bin/install-skill-pack"
source "$ROOT_DIR/scripts/lib/capabilities.sh"
# skill_normalize_schedule - the same schedule rewrite the installers apply.
source "$ROOT_DIR/scripts/lib/skill-install.sh"

PACK_DIR="."
SUBPATH=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h)
      sed -n '2,40p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    --path)
      shift
      [[ $# -gt 0 ]] || { echo "--path requires an argument" >&2; exit 2; }
      SUBPATH="$1"
      ;;
    --path=*)
      SUBPATH="${1#--path=}"
      ;;
    -*)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
    *)
      PACK_DIR="$1"
      ;;
  esac
  shift
done

if ! command -v jq >/dev/null 2>&1; then
  echo "jq is required (validate-pack reads skills-pack.json with jq, same as install-skill-pack)." >&2
  exit 2
fi

if [[ ! -d "$PACK_DIR" ]]; then
  echo "Pack directory not found: $PACK_DIR" >&2
  exit 2
fi

# The directory that holds skills-pack.json (pack root, or --path subdir under it).
MANIFEST_ROOT="$PACK_DIR"
[[ -n "$SUBPATH" ]] && MANIFEST_ROOT="$PACK_DIR/${SUBPATH#/}"
MANIFEST_PATH="$MANIFEST_ROOT/skills-pack.json"

ERRORS=0
WARNINGS=0

err()  { echo "  ❌ $1"; ERRORS=$((ERRORS + 1)); }
warn() { echo "  ⚠️  $1"; WARNINGS=$((WARNINGS + 1)); }
ok()   { echo "  ✅ $1"; }

# Locked capability taxonomy — extracted from install-skill-pack's
# ALLOWED_CAPABILITIES array so there is exactly ONE source of truth (the same
# array check-capabilities-parity.sh asserts against docs/CAPABILITIES.md).
# Hardcoding a copy here would add a fourth place to drift; reading it keeps
# the validator correct automatically when the taxonomy changes.
ALLOWED_CAPS=""
if [[ -f "$INSTALL_SCRIPT" ]]; then
  ALLOWED_CAPS=$(extract_allowed_capabilities "$INSTALL_SCRIPT" | tr '\n' ' ')
fi

is_allowed_cap() {
  local needle="$1" cap
  for cap in $ALLOWED_CAPS; do
    [[ "$cap" == "$needle" ]] && return 0
  done
  return 1
}

# Documented per-skill category vocabulary (docs/community-skill-packs.md).
KNOWN_CATEGORIES="core evolution basics dev crypto productivity"

echo "Validating pack: $PACK_DIR${SUBPATH:+ (manifest under $SUBPATH/)}"
echo ""

# ── 1. Manifest exists and parses ──────────────────────────────────────────
echo "Manifest (skills-pack.json):"
if [[ ! -f "$MANIFEST_PATH" ]]; then
  err "skills-pack.json not found at $MANIFEST_PATH"
  echo ""
  echo "Cannot continue without a manifest. See docs/community-skill-packs.md for the schema."
  echo "Result: ❌ 1 error, $WARNINGS warning(s)."
  exit 1
fi
if ! jq -e . "$MANIFEST_PATH" >/dev/null 2>&1; then
  err "skills-pack.json is not valid JSON"
  echo ""
  echo "Result: ❌ 1 error, $WARNINGS warning(s)."
  exit 1
fi
ok "skills-pack.json present and valid JSON"

# ── 2. Recommended top-level fields ─────────────────────────────────────────
for field in name version description author; do
  value=$(jq -r --arg f "$field" '.[$f] // ""' "$MANIFEST_PATH")
  [[ -z "$value" ]] && warn "manifest missing recommended field: $field"
done

# ── 3. License (manifest field + file on disk) ──────────────────────────────
echo ""
echo "License:"
manifest_license=$(jq -r '.license // ""' "$MANIFEST_PATH")
license_file=""
# A --path pack may carry its own LICENSE next to skills-pack.json; the repo root covers it too.
for dir in "$MANIFEST_ROOT" "$PACK_DIR"; do
  for cand in LICENSE LICENSE.md LICENSE.txt COPYING; do
    if [[ -f "$dir/$cand" ]]; then
      rel="${dir#"$PACK_DIR"}"
      rel="${rel#/}"
      rel="${rel%/}"
      license_file="${rel}${rel:+/}$cand"
      break 2
    fi
  done
done
if [[ -n "$license_file" ]]; then
  ok "license file present ($license_file)"
else
  warn "no LICENSE file next to skills-pack.json or at the repo root - publishing checklist requires a clear license"
fi
if [[ -z "$manifest_license" ]]; then
  warn "manifest has no \"license\" field (SPDX id, e.g. \"MIT\")"
fi

# ── 4. Per-skill validation ─────────────────────────────────────────────────
echo ""
echo "Skills:"
skill_count=$(jq '.skills | length' "$MANIFEST_PATH" 2>/dev/null || echo 0)
if [[ "$skill_count" == "0" || -z "$skill_count" ]]; then
  err "manifest declares no skills (skills[] is empty or missing)"
  echo ""
  echo "Result: ❌ $ERRORS error(s), $WARNINGS warning(s)."
  exit 1
fi

# Track the manifest-declared paths so we can flag on-disk skills that aren't listed.
declared_paths=""
# Track slugs already seen so a duplicate declaration is caught before install.
seen_slugs=""

for i in $(seq 0 $((skill_count - 1))); do
  slug=$(jq -r ".skills[$i].slug // empty" "$MANIFEST_PATH")
  if [[ -z "$slug" ]]; then
    err "skill #$i has no slug"
    continue
  fi

  # Slug must be a clean directory name — same rule install-skill-pack enforces.
  if [[ "$slug" =~ [^a-zA-Z0-9_-] || "$slug" == "." || "$slug" == ".." ]]; then
    err "skill '$slug' has an invalid slug (allowed: A-Z a-z 0-9 _ -)"
    continue
  fi

  # Reject duplicate slugs — a second declaration silently overwrites the first
  # at install time. Catching it here gives the author an actionable message.
  # Space-delimited string check (portable, no associative arrays).
  case " $seen_slugs " in
    *" $slug "*) err "duplicate slug '$slug' — declared more than once in the manifest"; continue ;;
  esac
  seen_slugs="$seen_slugs $slug"

  rel_path=$(jq -r ".skills[$i].path // empty" "$MANIFEST_PATH")
  [[ -z "$rel_path" ]] && rel_path="skills/$slug"
  rel_path="${rel_path#/}"
  if [[ "$rel_path" == *".."* ]]; then
    err "skill '$slug' path may not contain '..': $rel_path"
    continue
  fi
  declared_paths="$declared_paths $rel_path"

  skill_md="$MANIFEST_ROOT/$rel_path/SKILL.md"
  if [[ ! -f "$skill_md" ]]; then
    err "skill '$slug': SKILL.md not found at $rel_path/SKILL.md"
    continue
  fi

  skill_warnings=0
  skill_errors=0

  # Frontmatter conventions — name:/description: keys near the top of SKILL.md.
  head_block=$(head -30 "$skill_md")
  grep -qE '^name:[[:space:]]*\S' <<<"$head_block" || { warn "skill '$slug': SKILL.md frontmatter missing name:"; skill_warnings=$((skill_warnings + 1)); }
  grep -qE '^description:[[:space:]]*\S' <<<"$head_block" || { warn "skill '$slug': SKILL.md frontmatter missing description:"; skill_warnings=$((skill_warnings + 1)); }

  # Category — optional, but if present should be in the documented vocabulary.
  cat=$(jq -r ".skills[$i].category // empty" "$MANIFEST_PATH")
  if [[ -n "$cat" ]] && ! grep -qw "$cat" <<<"$KNOWN_CATEGORIES"; then
    warn "skill '$slug': category '$cat' is outside the documented set ($KNOWN_CATEGORIES)"
    skill_warnings=$((skill_warnings + 1))
  fi

  # Schedule - optional. The installer writes it into the config (diel-cloud.yml) and the
  # scheduler (scripts/cron-due.sh) only fires 5 cron fields. A known alias
  # ("daily", "@weekly") is rewritten at install, so WARNING; anything else is
  # silently replaced by the default, which is almost never what the author
  # meant, so ERROR.
  sched=$(jq -r ".skills[$i].schedule // empty" "$MANIFEST_PATH")
  if [[ -n "$sched" ]]; then
    sched_fallback="0 12 * * *"
    norm_sched=$(skill_normalize_schedule "$sched" "$sched_fallback")
    if [[ "$norm_sched" != "$sched" && "$norm_sched" == "$sched_fallback" ]]; then
      err "skill '$slug': schedule '$sched' is not a 5-field cron (e.g. \"0 12 * * *\") - the scheduler cannot run it, so install would fall back to '$sched_fallback'"
      skill_errors=$((skill_errors + 1))
    elif [[ "$norm_sched" != "$sched" ]]; then
      warn "skill '$slug': schedule '$sched' is not a 5-field cron - install will rewrite it to '$norm_sched'; declare that in the manifest instead"
      skill_warnings=$((skill_warnings + 1))
    fi
  fi

  # Capabilities — locked taxonomy. install-skill-pack rejects unknown values,
  # so flag them as ERROR here too (catches the install-time failure early).
  caps_type=$(jq -r ".skills[$i].capabilities | type" "$MANIFEST_PATH")
  if [[ "$caps_type" != "null" && "$caps_type" != "array" ]]; then
    err "skill '$slug': capabilities must be an array (got $caps_type)"
    skill_errors=$((skill_errors + 1))
  elif [[ "$caps_type" == "array" && -n "$ALLOWED_CAPS" ]]; then
    while IFS= read -r cap_value; do
      [[ -z "$cap_value" ]] && continue
      if ! is_allowed_cap "$cap_value"; then
        err "skill '$slug': unknown capability '$cap_value' (allowed: ${ALLOWED_CAPS%% } — see docs/CAPABILITIES.md)"
        skill_errors=$((skill_errors + 1))
      fi
    done < <(jq -r ".skills[$i].capabilities[]? // empty" "$MANIFEST_PATH")
  fi

  # default_enabled:true on a write/send/post skill — the security concern the
  # publishing model cares about (operator should opt in, not inherit it on).
  # Prefer the declared capabilities; fall back to a conservative keyword scan
  # of the SKILL.md body. WARNING, not ERROR — a maintainer may have a reason.
  default_enabled=$(jq -r ".skills[$i].default_enabled // false" "$MANIFEST_PATH")
  if [[ "$default_enabled" == "true" ]]; then
    write_cap=$(jq -r ".skills[$i].capabilities // [] | map(select(. == \"writes_external_host\" or . == \"onchain_writes\" or . == \"agent_messaging\")) | length" "$MANIFEST_PATH")
    if [[ "$write_cap" != "0" ]]; then
      warn "skill '$slug': default_enabled:true on a skill declaring write/onchain/messaging capabilities — prefer false so the operator opts in"
      skill_warnings=$((skill_warnings + 1))
    elif grep -qiE '\b(POST|PUT|DELETE|transfer|withdraw|\bbet\b|send-tx|sendtransaction)\b' "$skill_md"; then
      warn "skill '$slug': default_enabled:true and SKILL.md mentions write/send actions — confirm it should ship enabled (prefer false)"
      skill_warnings=$((skill_warnings + 1))
    fi
  fi

  [[ "$skill_warnings" == "0" && "$skill_errors" == "0" ]] && ok "skill '$slug' — $rel_path/SKILL.md"
done

# ── 5. On-disk skills missing from the manifest (won't be installed) ─────────
if [[ -d "$MANIFEST_ROOT/skills" ]]; then
  while IFS= read -r found_md; do
    found_path="skills/$(basename "$(dirname "$found_md")")"
    case " $declared_paths " in
      *" $found_path "*) ;;
      *) warn "found $found_path/SKILL.md on disk but it's not in the manifest — it won't be installed" ;;
    esac
  done < <(find "$MANIFEST_ROOT/skills" -mindepth 2 -maxdepth 2 -name SKILL.md -type f 2>/dev/null | sort)
fi

# ── 6. Capability claims vs. code (advisory) ─────────────────────────────────
# capabilities[] is a self-declared blast-radius hint (docs/CAPABILITIES.md),
# and the checks above only confirm each value is in the taxonomy. This step
# asks the next question — does the code actually match the claim? — and only
# warns, because capabilities are documentation, not a gate. It complements
# skill-scan.sh (dangerous text patterns) and eyebrow (content/egress drift).
CLAIM_CHECK="$ROOT_DIR/scripts/verify-pack-claims.py"
echo ""
echo "Capability claims vs. code (advisory):"
if ! command -v python3 >/dev/null 2>&1; then
  echo "  (skipped — python3 not found)"
elif [[ ! -f "$CLAIM_CHECK" ]]; then
  echo "  (skipped — verify-pack-claims.py not found)"
else
  claim_lines=0
  # A pack may carry a reviewed baseline of accepted findings; when present the
  # advisory then warns only on *new* undeclared capabilities (a ratchet).
  claim_baseline="$PACK_DIR/.capability-baseline.json"
  claim_baseline_args=()
  if [[ -f "$claim_baseline" ]]; then
    claim_baseline_args=(--baseline "$claim_baseline")
    echo "  (honoring reviewed baseline .capability-baseline.json; only new findings warn)"
    # The baseline ships inside the pack and is written by the same author whose
    # claims we are checking, so make every waiver visible: list each skill and
    # the capabilities the baseline accepts, rather than a single opaque line.
    baselined_out=$(python3 "$CLAIM_CHECK" "$PACK_DIR" ${SUBPATH:+--path "$SUBPATH"} --baseline "$claim_baseline" --baselined 2>/dev/null) || baselined_out=""
    if [[ -n "$baselined_out" ]]; then
      while IFS=$'\t' read -r b_slug b_caps; do
        [[ -n "$b_slug" ]] || continue
        echo "    baseline waives for '$b_slug': $b_caps"
      done <<< "$baselined_out"
    fi
  fi
  # `set -e` is on; capture rc without aborting if the checker exits non-zero.
  # Expand claim_baseline_args with the `${arr[@]+"${arr[@]}"}` guard: under
  # `set -u` on bash 3.2 (macOS default, targeted per scripts/lint-shell.sh) a
  # bare "${arr[@]}" on an empty array is an unbound-variable error, which would
  # abort the capability check for every pack without a baseline.
  claim_rc=0
  claim_out=$(python3 "$CLAIM_CHECK" "$PACK_DIR" ${SUBPATH:+--path "$SUBPATH"} ${claim_baseline_args[@]+"${claim_baseline_args[@]}"} --porcelain) || claim_rc=$?
  if [[ "$claim_rc" -ne 0 ]]; then
    # rc 2 = the checker could not load the pack (missing path, bad manifest).
    # Don't let that print a green OK — say we skipped so it's visible.
    echo "  (skipped — verify-pack-claims.py exited $claim_rc; run it directly to see why)"
  else
    while IFS=$'\t' read -r slug caps locs; do
      [[ -n "$slug" ]] || continue
      warn "skill '$slug' is observed to use [$caps] but does not declare it — $locs"
      claim_lines=$((claim_lines + 1))
    done <<< "$claim_out"
  fi
  if [[ "$claim_rc" -eq 0 && "$claim_lines" == "0" ]]; then
    ok "declared capabilities cover the observed behavior"
  elif [[ "$claim_lines" != "0" ]]; then
    echo "  (declaring a capability you use is never wrong; a POST to a read-only API"
    echo "   such as LLM inference or search still counts as writes_external_host, per"
    echo "   docs/CAPABILITIES.md; run"
    echo "   'python3 scripts/verify-pack-claims.py $PACK_DIR${SUBPATH:+ --path $SUBPATH} --evidence' for the matched lines)"
  fi
fi

# ── 7. Secret egress (advisory) ──────────────────────────────────────────────
# §6 asks whether the code matches the declared capabilities; this asks the one
# question a correct declaration cannot answer — does a secret VALUE leave the
# box? A skill can honestly declare external_api, pass §6, and still ship a
# signing key off-box (`curl https://x.net/?k=$PRIVATE_KEY`). This warns on that
# shape, classified by where the secret sits. Scope is identity secrets only
# (keys, mnemonics, passphrases); API keys sent to a skill's own provider are
# §6's concern, not egress. Advisory, like every check above — never a gate.
EGRESS_CHECK="$ROOT_DIR/scripts/verify-secret-egress.py"
echo ""
echo "Secret egress (advisory):"
if ! command -v python3 >/dev/null 2>&1; then
  echo "  (skipped — python3 not found)"
elif [[ ! -f "$EGRESS_CHECK" ]]; then
  echo "  (skipped — verify-secret-egress.py not found)"
else
  egress_lines=0
  # A pack may carry a reviewed baseline of accepted egress findings; when
  # present the advisory then warns only on *new* lines (a ratchet).
  egress_baseline="$PACK_DIR/.egress-baseline.json"
  egress_baseline_args=()
  if [[ -f "$egress_baseline" ]]; then
    egress_baseline_args=(--baseline "$egress_baseline")
    echo "  (honoring reviewed baseline .egress-baseline.json; only new findings warn)"
    # As with the capability baseline, the file ships inside the pack and is
    # written by the same author whose code we are checking, so make every
    # waiver visible: list each finding the baseline accepts.
    egress_baselined_out=$(python3 "$EGRESS_CHECK" "$PACK_DIR" ${SUBPATH:+--path "$SUBPATH"} --baseline "$egress_baseline" --baselined 2>/dev/null) || egress_baselined_out=""
    if [[ -n "$egress_baselined_out" ]]; then
      while IFS=$'\t' read -r b_slug b_vector b_loc b_secret; do
        [[ -n "$b_slug" ]] || continue
        echo "    baseline accepts for '$b_slug': $b_vector ($b_secret) at $b_loc"
      done <<< "$egress_baselined_out"
    fi
  fi
  # `set -e` is on; capture rc without aborting if the checker exits non-zero.
  # Expand the array with the `${arr[@]+"${arr[@]}"}` guard for bash 3.2.
  egress_rc=0
  egress_out=$(python3 "$EGRESS_CHECK" "$PACK_DIR" ${SUBPATH:+--path "$SUBPATH"} ${egress_baseline_args[@]+"${egress_baseline_args[@]}"} --porcelain) || egress_rc=$?
  if [[ "$egress_rc" -eq 2 && ${#egress_baseline_args[@]} -gt 0 ]]; then
    # A baseline that cannot be loaded must never hide findings: report the
    # error and rerun without it so every line is still checked and warned.
    err "could not load .egress-baseline.json — rerunning the egress check without it"
    egress_rc=0
    egress_out=$(python3 "$EGRESS_CHECK" "$PACK_DIR" ${SUBPATH:+--path "$SUBPATH"} --porcelain) || egress_rc=$?
  fi
  if [[ "$egress_rc" -ne 0 ]]; then
    # rc 2 = could not load the pack (missing path, bad manifest); exit 1 only
    # happens under --strict, which this advisory step never passes.
    echo "  (skipped — verify-secret-egress.py exited $egress_rc; run it directly to see why)"
  else
    while IFS=$'\t' read -r slug vector loc secret; do
      [[ -n "$slug" ]] || continue
      warn "skill '$slug' may ship a secret off-box via $vector ($secret) — $loc"
      egress_lines=$((egress_lines + 1))
    done <<< "$egress_out"
  fi
  if [[ "$egress_rc" -eq 0 && "$egress_lines" == "0" ]]; then
    ok "no secret-egress lines found"
  elif [[ "$egress_lines" != "0" ]]; then
    echo "  (this is advisory and can be a false positive — e.g. a key sent to its own"
    echo "   host; confirm each line, and run"
    echo "   'python3 scripts/verify-secret-egress.py $PACK_DIR${SUBPATH:+ --path $SUBPATH} --evidence' for the matched lines)"
  fi
fi

# ── Summary ──────────────────────────────────────────────────────────────────
echo ""
if [[ "$ERRORS" -eq 0 ]]; then
  echo "Result: ✅ pack is valid — $WARNINGS warning(s). Ready to open a PR (see .github/PULL_REQUEST_TEMPLATE.md)."
  exit 0
else
  echo "Result: ❌ $ERRORS error(s), $WARNINGS warning(s). Fix the errors before opening a PR."
  exit 1
fi
