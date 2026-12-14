# Security Policy

This plugin is a self-contained copy of the Diel Cloud operator-console skill. It ships
Markdown instructions only (no scripts or executables), and drives your Diel Cloud instance
through the authenticated GitHub CLI (`gh`). It bundles no credentials and no
telemetry - secrets stay in your own GitHub instance.

From 0.2.0 the plugin also points at the Diel Cloud hosted MCP server,
`https://www.aeon.fun/connect/mcp`, which uses OAuth with GitHub sign-in. That server
reaches only the repos you allow. It can list the names of missing keys, but it never
reads or writes secret values.

## Reporting a vulnerability

Report security issues against the upstream repository rather than here:

- Full policy: https://github.com/aeonfun/diel-cloud/security/policy
- Private report: https://github.com/aeonfun/diel-cloud/security/advisories/new

Please do not open a public issue for a suspected vulnerability. We aim to
acknowledge reports within a few days.

## Scope notes

- The `skills/diel-cloud/references/*` files are documentation. Where they show tokens they
  use `${VAR}` placeholders and secret *names*, never real credentials.
- The skill's Feedback section lets the agent send one short problem report (title,
  details, small context object) when a command or step fails, through the Diel Cloud MCP
  `send_feedback` tool only; without that server nothing is sent. Nothing is sent
  automatically in the background, reports never carry secrets or private repo
  contents, and the user is asked first when a report would include their repo names
  or data.
