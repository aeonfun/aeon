#!/usr/bin/env bash
# qwen adapter - Qwen Code CLI (`qwen`, npm @qwen-code/qwen-code) behind the
# Claude Code contract, authenticated with a Qwen Token Plan key (QWEN_API_KEY).
#
# qwen quirks this adapter absorbs (checked against @qwen-code/qwen-code 0.30.2,
# its --help and its bundled docs: configuration/auth.md, features/headless.md):
#   * headless: no positional prompt + piped stdin runs one non-interactive turn;
#     `-o json` prints ONE JSON array of messages whose last element is
#     {type:"result", is_error, result, usage{input_tokens, output_tokens,
#     cache_read_input_tokens}, session_id}. No USD cost field.
#   * auth: Qwen Code speaks OpenAI-compatible env. `--auth-type openai` plus
#     OPENAI_API_KEY / OPENAI_BASE_URL / OPENAI_MODEL select it with env alone
#     (the provider-specific BAILIAN_/QWENCLOUD_TOKEN_PLAN_API_KEY names only take
#     effect with a settings.json provider entry). QWEN_API_KEY is mapped into
#     OPENAI_API_KEY here only, so it never collides with codex/fx's own key.
#   * Token Plan endpoint: region specific. Default is Alibaba Cloud Model Studio
#     Token Plan, Singapore (international); set QWEN_BASE_URL for another one:
#       https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1 (Beijing)
#       https://token-plan.maas.qwencloudapi.com/compatible-mode/v1        (QwenCloud intl)
#       https://token-plan.maas.qianwenaiapi.com/compatible-mode/v1        (QwenCloud China)
#   * default model qwen3.7-plus: the model Qwen Code's own Token Plan docs use,
#     and listed by the Singapore Token Plan /models endpoint. No qwen3-coder id
#     is served on the Token Plan endpoint today. -m / --model passes through.
#   * read-only: always --approval-mode yolo. Qwen's own `plan` mode also blocks
#     shell commands (curl) and $TMPDIR scratch writes, which read-only skills
#     need, so read-only relies on the dispatcher's wrapper OS sandbox (like kimi).
#   * state: a scratch HOME per run (like droid/cursor), so ~/.qwen settings,
#     sessions and memory never touch the user's own; auto-update and telemetry
#     are off for the run.
#   * no structured-output shim needed in theory (--json-schema exists), but the
#     shim is used like droid/kimi: prompt-with-schema + validate + one retry.
#   * MCP: --mcp-config takes our {mcpServers:...} file as is.
#
# rh-meta-start - capability manifest source of truth (bin/generate-harnesses-json)
# {
#   "id": "qwen",
#   "label": "Qwen Code",
#   "cli": { "install": "npm i -g --ignore-scripts @qwen-code/qwen-code@0.30.2", "bin": "qwen", "min_version": "0.30.2" },
#   "invoke": "qwen --auth-type openai -o json < prompt",
#   "round_trip": true,
#   "token_usage": "full",
#   "cost": false,
#   "read_only": "sandbox",
#   "structured_output": "shim",
#   "mcp": "native",
#   "max_turns": "native",
#   "claude_md": "native",
#   "default_model": "qwen3.7-plus",
#   "credentials": [
#     { "secret": "QWEN_API_KEY", "kind": "api_key", "auth_mode": "native-key", "label": "Qwen Token Plan API key", "prefix": "sk-sp-", "get_url": "https://modelstudio.console.alibabacloud.com/ap-southeast-1", "aeon_cmd": "./diel-cloud auth --harness qwen --key <key>" }
#   ],
#   "native_control_path": "run-harness"
# }
# rh-meta-end
set -uo pipefail
. "$RH_LIB/envelope.sh"
. "$RH_LIB/schema-retry.sh"

command -v qwen >/dev/null 2>&1 || { echo "Qwen Code CLI not found (npm i -g @qwen-code/qwen-code)" >&2; exit 1; }
[ -n "${QWEN_API_KEY:-}" ] || { echo "error: QWEN_API_KEY is not set (./diel-cloud auth --harness qwen --key <key>)" >&2; exit 1; }

QWEN_DEFAULT_BASE_URL="https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1"
QWEN_DEFAULT_MODEL="qwen3.7-plus"
MODEL="${RH_MODEL:-}"
{ [ -z "$MODEL" ] || [ "$MODEL" = "default" ]; } && MODEL="$QWEN_DEFAULT_MODEL"

export OPENAI_API_KEY="$QWEN_API_KEY"
export OPENAI_BASE_URL="${QWEN_BASE_URL:-$QWEN_DEFAULT_BASE_URL}"
export OPENAI_MODEL="$MODEL"

QWEN_SCRATCH_HOME="$RH_TMPDIR/qwen-home"; mkdir -p "$QWEN_SCRATCH_HOME/.qwen"
export HOME="$QWEN_SCRATCH_HOME"; unset QWEN_HOME QWEN_RUNTIME_DIR
printf '%s\n' '{"general":{"enableAutoUpdate":false},"telemetry":{"enabled":false}}' > "$HOME/.qwen/settings.json"

ARGS=(--auth-type openai -o json --approval-mode yolo -m "$MODEL")
[ -n "${RH_MAX_TURNS:-}" ] && ARGS+=(--max-session-turns "$RH_MAX_TURNS")
if [ -n "${RH_MCP_CONFIG:-}" ] && [ -f "${RH_MCP_CONFIG:-}" ]; then ARGS+=(--mcp-config "$RH_MCP_CONFIG"); fi
[ -n "${RH_APPEND_SYSTEM_PROMPT:-}" ] && ARGS+=(--append-system-prompt "$RH_APPEND_SYSTEM_PROMPT")

BASE="$(cat "$RH_PROMPT_FILE")"
[ -n "${RH_COMPAT_RULES:-}" ] && BASE="${RH_COMPAT_RULES}

${BASE}"

run_once() {  # run_once PROMPT -> sets RESULT/SID/TIN/TOUT/TCR/IS_ERR; returns qwen's rc
  local out="$RH_TMPDIR/qwen-out.json" pf="$RH_TMPDIR/qwen-prompt.txt" rc
  printf '%s' "$1" > "$pf"
  qwen "${ARGS[@]}" < "$pf" > "$out" 2>"$RH_TMPDIR/qwen.err"; rc=$?
  RESULT=""; SID=""; TIN=0; TOUT=0; TCR=0; IS_ERR=""; ERRMSG=""
  if jq -e 'type == "array"' "$out" >/dev/null 2>&1; then
    local last='([.[] | select(.type == "result")] | last // {})'
    IS_ERR=$(jq -r "$last | .is_error // false" "$out")
    ERRMSG=$(jq -r "$last | .error.message // .result // \"\"" "$out")
    RESULT=$(jq -r "$last | .result // \"\" | if type == \"string\" then . else tojson end" "$out")
    SID=$(jq -r "$last | .session_id // \"\"" "$out")
    TIN=$(jq -r "$last | .usage.input_tokens // 0" "$out")
    TOUT=$(jq -r "$last | .usage.output_tokens // 0" "$out")
    TCR=$(jq -r "$last | .usage.cache_read_input_tokens // 0" "$out")
  fi
  return $rc
}

PROMPT="$BASE"
[ -n "${RH_JSON_SCHEMA:-}" ] && PROMPT="${PROMPT}$(schema_prompt_suffix "$RH_JSON_SCHEMA")"

run_once "$PROMPT"; rc=$?
if [ "$IS_ERR" = "true" ]; then
  # e.g. "[API Error: 403 Access to model denied ...]" when the plan does not
  # cover the model, or a missing/invalid key: fail the run, never a fake result.
  echo "error: qwen returned an error result: $(printf '%s' "$ERRMSG" | tr '\n' ' ')" >&2
  [ $rc -ne 0 ] && exit $rc
  exit 1
fi
if [ $rc -ne 0 ]; then
  echo "qwen exited $rc: $(tail -c 4000 "$RH_TMPDIR/qwen.err" | tr '\n' ' ')" >&2
  exit $rc
fi
if [ -z "$IS_ERR" ]; then
  echo "error: qwen returned non-JSON output; rejecting raw output" >&2
  wrap_raw_output < "$RH_TMPDIR/qwen-out.json"
  exit 3
fi

if [ -n "${RH_JSON_SCHEMA:-}" ]; then
  RESULT="$(schema_extract_json "$RESULT")"
  if ! schema_validate "$RH_JSON_SCHEMA" "$RESULT"; then
    echo "structured output failed validation - retrying once" >&2
    run_once "${PROMPT}$(schema_retry_suffix)" || true
    RESULT="$(schema_extract_json "$RESULT")"
    if ! schema_validate "$RH_JSON_SCHEMA" "$RESULT"; then
      echo "structured output still invalid after retry" >&2
      exit 3
    fi
  fi
fi

emit_envelope "$RESULT" "${TIN:-0}" "${TOUT:-0}" "${TCR:-0}" 0 "" "${SID:-}"
