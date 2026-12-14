# Diel Cloud integration examples

Diel Cloud ships an [MCP server](../../apps/mcp-server/) so any Claude client can call its 93 skills. The scripts here are the shortest possible "first call works" demos - build the server, run `python <file>`, get a real Diel Cloud output back. Using ChatGPT or Cursor, or want nothing to install? The hosted server at [www.aeon.fun/connect/mcp](https://www.aeon.fun/connect/mcp) runs skills on your own GitHub Actions instead ([hosted or local?](../../apps/mcp-server/README.md#hosted-or-local)).

| File | Stack | Skill called | What it shows |
|------|-------|--------------|---------------|
| [`mcp/test_connection.py`](mcp/test_connection.py) | MCP (stdio) | `diel-cloud-heartbeat` (default) | List + invoke any `diel-cloud-*` tool |
| [`mcp/claude_desktop_config.json`](mcp/claude_desktop_config.json) | Claude Desktop | — | Drop-in config snippet |

## MCP — verify the round-trip

```bash
bin/add-mcp --build-only          # produce apps/mcp-server/dist/index.js
pip install mcp                 # official Anthropic MCP client
python docs/examples/mcp/test_connection.py
```

You should see the full list of `diel-cloud-*` tools followed by a real `diel-cloud-heartbeat` output. Once that works, hand `apps/mcp-server/dist/index.js` to Claude Code with `bin/add-mcp` (already done if you ran `bin/add-mcp` without `--build-only`) or to Claude Desktop using [`mcp/claude_desktop_config.json`](mcp/claude_desktop_config.json) — replace `/ABSOLUTE/PATH/TO/diel-cloud` with your actual repo path.

## Picking a different skill

`catalog/skills.json` is the source of truth — every entry is callable as `diel-cloud-<slug>` from MCP. Some good first calls:

- `diel-cloud-heartbeat` — reads local fleet health, no secrets required, safe to run anywhere
- `diel-cloud-token-movers` (`var=AEON`) — public CoinGecko data, no secrets required
- `diel-cloud-article` (`var="your topic"`) — long-running; expect several minutes
- `diel-cloud-fetch-tweets` (`var="your topic"`) — needs `XAI_API_KEY` in the Diel Cloud repo's environment

Skills that hit external APIs need the same secrets the Diel Cloud GitHub Actions runner uses. Export them in the environment that launches the MCP server (your shell, or the `env` block of the client's MCP config); the spawned skill inherits that environment. Nothing reads a `.env` file.

## What the server is doing under the hood

Every Diel Cloud skill is a markdown prompt at `skills/<slug>/SKILL.md`. The MCP server runs it through `harness-adapter/run-harness` (the configured harness, Claude Code by default) with the same prompt and capability mode the GitHub Actions runner uses — so a skill behaves identically whether it fires on a cron, from your terminal, or from a Claude client. No re-implementation, no drift.
