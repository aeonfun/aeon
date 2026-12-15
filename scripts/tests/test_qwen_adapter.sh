#!/usr/bin/env bash
# qwen adapter tests: a fake `qwen` records its argv, env and stdin, then prints
# the real `qwen -o json` shape (a JSON array whose last element is the
# {type:"result"} message, checked against @qwen-code/qwen-code 0.30.2).
set -euo pipefail

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/bin"
fail=0
pass() { echo "ok   - $1"; }
bad()  { echo "FAIL - $1"; fail=1; }

cat > "$TMP/bin/qwen" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$@" > "$QWEN_ARGS"
cat > "$QWEN_ARGS.stdin"
{ echo "OPENAI_API_KEY=$OPENAI_API_KEY"; echo "OPENAI_BASE_URL=$OPENAI_BASE_URL";
  echo "OPENAI_MODEL=$OPENAI_MODEL"; echo "HOME=$HOME"; } > "$QWEN_ARGS.env"
cat "$HOME/.qwen/settings.json" > "$QWEN_ARGS.settings"
case "${QWEN_FAKE:-ok}" in
  ok) printf '%s\n' '[{"type":"system","subtype":"session_start","session_id":"qwen-test"},{"type":"assistant","session_id":"qwen-test","message":{"role":"assistant","content":[{"type":"text","text":"ok"}]}},{"type":"result","subtype":"success","session_id":"qwen-test","is_error":false,"terminal_reason":"completed","result":"ok","usage":{"input_tokens":10,"output_tokens":5,"cache_read_input_tokens":2}}]' ;;
  denied) printf '%s\n' '[{"type":"system","subtype":"session_start","session_id":"e"},{"type":"result","subtype":"error_during_execution","session_id":"e","is_error":true,"terminal_reason":"api_error","usage":{"input_tokens":0,"output_tokens":0},"error":{"message":"[API Error: 403 Access to model denied.]"}}]'; exit 1 ;;
  raw) echo "not json" ;;
esac
SH
chmod +x "$TMP/bin/qwen"
printf 'inspect this workspace' > "$TMP/prompt"

run_adapter() {  # run_adapter NAME [ENV=VAL...] -> envelope on $TMP/NAME.out
  local name=$1; shift
  mkdir -p "$TMP/$name-tmp"
  env QWEN_ARGS="$TMP/$name.args" PATH="$TMP/bin:$PATH" RH_LIB="$ROOT/harness-adapter/lib" \
    RH_TMPDIR="$TMP/$name-tmp" RH_PROMPT_FILE="$TMP/prompt" RH_MODE=write \
    QWEN_API_KEY=sk-sp-test "$@" \
    bash "$ROOT/harness-adapter/adapters/qwen.sh" > "$TMP/$name.out" 2> "$TMP/$name.err"
}

# 1. defaults: Token Plan endpoint, qwen3.7-plus, OpenAI-compatible auth, JSON out
run_adapter default
a="$TMP/default.args"
grep -qx -- '--auth-type' "$a" && grep -qx -- 'openai' "$a" && pass "passes --auth-type openai" || bad "missing --auth-type openai"
grep -qx -- '-o' "$a" && grep -qx -- 'json' "$a" && pass "passes -o json" || bad "missing -o json"
grep -qx -- '--approval-mode' "$a" && grep -qx -- 'yolo' "$a" && pass "passes --approval-mode yolo" || bad "missing --approval-mode yolo"
grep -qx -- 'qwen3.7-plus' "$a" && pass "default model qwen3.7-plus" || bad "default model not passed"
grep -qx 'OPENAI_API_KEY=sk-sp-test' "$a.env" && pass "QWEN_API_KEY mapped to OPENAI_API_KEY" || bad "key not mapped"
grep -qx 'OPENAI_BASE_URL=https://token-plan.ap-southeast-1.maas.aliyuncs.com/compatible-mode/v1' "$a.env" \
  && pass "default base URL = Model Studio Token Plan (Singapore)" || bad "wrong default base URL ($(cat "$a.env"))"
grep -qx "HOME=$TMP/default-tmp/qwen-home" "$a.env" && pass "scratch HOME under RH_TMPDIR" || bad "HOME not scratch"
jq -e '.general.enableAutoUpdate == false' "$a.settings" >/dev/null && pass "auto-update off" || bad "auto-update not disabled"
[ "$(cat "$a.stdin")" = "inspect this workspace" ] && pass "prompt goes on stdin" || bad "prompt not on stdin"
o="$TMP/default.out"
[ "$(jq -r .result "$o")" = "ok" ] && pass "result from the result message" || bad "result: $(cat "$o")"
[ "$(jq -r .usage.input_tokens "$o")/$(jq -r .usage.output_tokens "$o")/$(jq -r .usage.cache_read_input_tokens "$o")" = "10/5/2" ] \
  && pass "token usage mapped" || bad "usage: $(cat "$o")"
[ "$(jq -r .session_id "$o")" = "qwen-test" ] && pass "session_id mapped" || bad "session_id missing"

# 2. overrides: QWEN_BASE_URL, --model, max turns, MCP config
printf '{"mcpServers":{}}' > "$TMP/mcp.json"
run_adapter over QWEN_BASE_URL=https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1 \
  RH_MODEL=qwen3.8-max RH_MAX_TURNS=7 RH_MCP_CONFIG="$TMP/mcp.json"
a="$TMP/over.args"
grep -qx 'OPENAI_BASE_URL=https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1' "$a.env" \
  && pass "QWEN_BASE_URL overrides the endpoint" || bad "QWEN_BASE_URL ignored"
grep -qx -- 'qwen3.8-max' "$a" && ! grep -qx -- 'qwen3.7-plus' "$a" && pass "model override forwarded" || bad "model override"
grep -qx -- '--max-session-turns' "$a" && grep -qx -- '7' "$a" && pass "max turns forwarded" || bad "max turns"
grep -qx -- '--mcp-config' "$a" && grep -qx -- "$TMP/mcp.json" "$a" && pass "MCP config forwarded" || bad "MCP config"
run_adapter dflt RH_MODEL=default
grep -qx -- 'qwen3.7-plus' "$TMP/dflt.args" && pass "model 'default' means qwen3.7-plus" || bad "model default"

# 3. compat rules are prepended with real newlines
run_adapter prefix RH_COMPAT_RULES='- rule one'
[ "$(cat "$TMP/prefix.args.stdin")" = "$(printf -- '- rule one\n\ninspect this workspace')" ] \
  && pass "compat rules newline-joined" || bad "prefix: $(cat "$TMP/prefix.args.stdin")"

# 4. failures: is_error result, no key, non-JSON output
if run_adapter denied QWEN_FAKE=denied; then bad "is_error result should fail"; else
  grep -q '403 Access to model denied' "$TMP/denied.err" && pass "is_error fails the run with the API error" || bad "error text lost"; fi
if run_adapter nokey QWEN_API_KEY=; then bad "missing QWEN_API_KEY should fail"; else pass "missing QWEN_API_KEY fails closed"; fi
if run_adapter raw QWEN_FAKE=raw; then bad "non-JSON output should fail"; else
  rc=0; run_adapter raw2 QWEN_FAKE=raw || rc=$?; [ "$rc" = 3 ] && pass "non-JSON output exits 3" || bad "non-JSON rc=$rc"; fi

[ "$fail" = 0 ] && echo 'qwen adapter tests passed' || { echo 'qwen adapter tests FAILED' >&2; exit 1; }
