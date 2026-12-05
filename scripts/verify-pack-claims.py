#!/usr/bin/env python3
"""
verify-pack-claims — does a skill's CODE match the capabilities it DECLARES?

docs/CAPABILITIES.md is explicit that `capabilities` is a *self-declared* hint
and "not a gate": install-skill-pack only checks each value is in the locked
taxonomy, and validate-pack.sh checks the same. Nothing checks whether the
declaration is TRUE — a skill can declare `read_only` and still ship a
`curl -X POST` to a third-party host, or declare `external_api` and sign a
transaction. This fills exactly that gap, as defense-in-depth alongside the two
existing text gates:

  - scripts/skill-scan.sh  → "does the TEXT contain a dangerous pattern?"
  - eyebrow (ci-skill-integrity) → "did a skill's content/egress DRIFT?"
  - this                   → "does the declared capability set match what the
                              code is observed to do?" (claim vs. code)

It is advisory, never a gate — matching the capability model. It derives an
*observed* capability set from conservative text triage (every finding carries
a file:line + label so a human can confirm) and compares it to the *declared*
set (manifest capabilities[] ∪ SKILL.md frontmatter). A skill "mismatches" only
when it is observed to do something RISKIER than it declared (an UNDECLARED
capability). Declaring more than is observed is the safe direction and is
reported separately as an over-declaration note, never a mismatch.

Offline and stdlib-only, mirroring the other scripts/*.py modules; the pure
functions are unit-tested in scripts/tests/test_verify_pack_claims.py.

Usage:
  python3 scripts/verify-pack-claims.py <pack-dir> [--path sub]
                                        [--json] [--evidence] [--strict]
                                        [--porcelain]

Exit: 0 normally (advisory); 1 with --strict when any skill mismatches;
      2 on a load error (missing path / unparseable manifest).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

# ── Taxonomy ──────────────────────────────────────────────────────────────────
# Locked to docs/CAPABILITIES.md, ordered from least to most blast radius.
# Read from bin/install-skill-pack's ALLOWED_CAPABILITIES array — the single
# source check-capabilities-parity.sh asserts against docs — so this module
# cannot silently drift from the installer. A literal fallback keeps the pure
# functions working offline / when the module is vendored away from bin/.
_FALLBACK_CAPABILITIES: tuple[str, ...] = (
    "read_only",
    "external_api",
    "writes_external_host",
    "onchain_writes",
    "agent_messaging",
    "sends_notifications",
)


def _load_allowed_capabilities() -> tuple[str, ...]:
    install = Path(__file__).resolve().parent.parent / "bin" / "install-skill-pack"
    try:
        lines = install.read_text(encoding="utf-8").splitlines()
    except OSError:
        return _FALLBACK_CAPABILITIES
    caps: list[str] = []
    in_array = False
    for line in lines:
        if re.match(r"^ALLOWED_CAPABILITIES=\(", line):
            in_array = True
            continue
        if in_array:
            if re.match(r"^\)", line):
                break
            tok = re.sub(r"#.*$", "", line).strip()
            if tok:
                caps.append(tok)
    return tuple(caps) if caps else _FALLBACK_CAPABILITIES


CAPABILITIES: tuple[str, ...] = _load_allowed_capabilities()

# A declared capability that covers (implies) another observed one. Declaring
# the broader risk satisfies the narrower observation — a skill that declares it
# writes to an external host has already owned that it makes outbound calls, so
# observing `external_api` is not an undeclared risk. Mirrors the "subset of
# external_api" notes in docs/CAPABILITIES.md.
#
# sends_notifications deliberately does NOT imply external_api: `./notify` pings
# the operator's own channel, so declaring it says nothing about whether the
# skill also makes paid third-party calls. Covering external_api from it would
# hide exactly those calls, which is the opposite of what this check is for.
IMPLIES: dict[str, frozenset[str]] = {
    "writes_external_host": frozenset({"external_api"}),
    "agent_messaging": frozenset({"external_api"}),
}


@dataclass(frozen=True)
class Rule:
    capability: str
    label: str
    pattern: re.Pattern[str]


def _rx(pattern: str) -> re.Pattern[str]:
    return re.compile(pattern, re.IGNORECASE)


# Ordering is from most to least specific so that, when de-duplicating per line,
# the strongest applicable finding is shown first.
RULES: tuple[Rule, ...] = (
    # ── agent_messaging ── posting / messaging that speaks for the operator on
    # a public or third-party channel (docs/CAPABILITIES.md: X / Farcaster /
    # Discord / Slack / Telegram). Hitting these host APIs directly is the main
    # case the taxonomy calls out; `./notify` (operator's own channel) stays
    # under sends_notifications below.
    Rule("agent_messaging", "post to X / Twitter",
         _rx(r"api\.(?:twitter|x)\.com/(?:2/tweets|1\.1/statuses/update)")),
    Rule("agent_messaging", "post to Farcaster",
         _rx(r"api\.(?:neynar\.com|warpcast\.com)/[^\s\"']*cast|\bpublishCast\b")),
    Rule("agent_messaging", "Telegram sendMessage",
         _rx(r"api\.telegram\.org/bot[^/\s]*/send\w+")),
    Rule("agent_messaging", "Discord webhook / message",
         _rx(r"discord(?:app)?\.com/api/(?:webhooks/|v\d+/channels/[^/\s]+/messages)")),
    Rule("agent_messaging", "Slack webhook / postMessage",
         _rx(r"hooks\.slack\.com/services/|slack\.com/api/chat\.postMessage")),
    Rule("agent_messaging", "A2A / agent-to-agent send",
         _rx(r"\ba2a\b|agent[-_]?to[-_]?agent|/agents?/[^/\s]+/messages?\b|agent[-_]?message\b")),
    # ── sends_notifications ── operator-alert path, lower blast radius.
    Rule("sends_notifications", "email send (SMTP / API)",
         _rx(r"\bsmtplib\b|\bsmtp\.send|sendgrid|mailgun\.net|resend\.com/emails|/v3/mail/send")),
    Rule("sends_notifications", "aeon notify helper",
         _rx(r"(?:^|[\s./])notify\b(?!\s*[=:])|\bsend[-_]?notification\b")),
    # ── onchain_writes ──
    Rule("onchain_writes", "viem/ethers write (sendTransaction / writeContract)",
         _rx(r"\b(sendTransaction|writeContract|sendRawTransaction|signTransaction|signTypedData|signMessage)\b")),
    Rule("onchain_writes", "wallet client / signer",
         _rx(r"createWalletClient|new\s+ethers\.Wallet|Wallet\.fromPrivateKey|account\s*=\s*privateKeyToAccount")),
    Rule("onchain_writes", "foundry cast send",
         _rx(r"\bcast\s+send\b")),
    Rule("onchain_writes", "private key reference",
         _rx(r"PRIVATE_KEY\b|privateKeyToAccount")),
    # ── writes_external_host ──
    Rule("writes_external_host", "HTTP write method (curl)",
         _rx(r"curl\b[^\n|]*(?:-X\s*(?:POST|PUT|PATCH|DELETE)|--request\s*(?:POST|PUT|PATCH|DELETE)|--data\b|--data-raw\b|-d\s|-F\s|--form\b|-T\s|--upload-file\b)")),
    Rule("writes_external_host", "requests write method (python)",
         _rx(r"requests\.(?:post|put|patch|delete)\s*\(")),
    Rule("writes_external_host", "fetch with write method",
         _rx(r"method\s*:\s*[\"'](?:POST|PUT|PATCH|DELETE)[\"']")),
    Rule("writes_external_host", "httpx/axios write method",
         _rx(r"\b(?:httpx|axios)\.(?:post|put|patch|delete)\s*\(")),
    # ── external_api (read) ──
    Rule("external_api", "curl / wget",
         _rx(r"\b(?:curl|wget)\b")),
    Rule("external_api", "requests/httpx get",
         _rx(r"\b(?:requests|httpx)\.(?:get|head|request)\s*\(|httpx\.(?:Client|AsyncClient)\b")),
    Rule("external_api", "fetch() call",
         _rx(r"\bfetch\s*\(\s*[\"'`]https?://(?!localhost|127\.0\.0\.1|0\.0\.0\.0)")),
    Rule("external_api", "urllib / http.client",
         _rx(r"urllib\.request\.urlopen|urlopen\s*\(|http\.client\.HTTP")),
    # NOTE: there is deliberately no "bare http(s) URL" rule. A URL on its own is
    # just a string (a docs link, an --img-link argument, an API base assigned to
    # a variable) and does not prove a network call is made. Real calls are caught
    # by the curl/wget, requests/httpx, fetch() and urllib rules above, so a
    # standalone URL would only add false positives (e.g. a URL passed to a local
    # renderer) without catching anything those rules miss.
)

_WRITE_CAP = "writes_external_host"

# Carve-outs that keep a write *method* from being counted as an external-host
# write. These mirror the localhost exclusion the read rules already have and
# the JSON-RPC read case the reviewer flagged (eth_call over `curl -X POST` is a
# read, not a state change). They look at the whole logical command (a curl can
# span several backslash-continued lines) so a body on the next line still
# counts.
_LOCALHOST_URL = _rx(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0)")
_EXTERNAL_URL = _rx(r"https?://(?!localhost|127\.0\.0\.1|0\.0\.0\.0)[a-z0-9.-]+\.[a-z]{2,}")
# A JSON-RPC body. Every standard method is a read EXCEPT the two that submit a
# signed transaction, so "has a jsonrpc body and is not eth_send*" is a more
# robust read test than enumerating read methods (covers eth_call, eth_getLogs,
# alchemy_*, trace_*, etc. without listing each).
_JSONRPC_BODY = _rx(r"[\"']jsonrpc[\"']\s*:\s*[\"']2\.0[\"']")
_JSONRPC_WRITE = _rx(r"[\"']method[\"']\s*:\s*[\"']eth_send(?:Raw)?Transaction\b")


def _write_is_benign(command: str) -> bool:
    """True when a write-method match is a local write or a read-only RPC call.

    - A JSON-RPC call sent with `curl -X POST` returns data without changing
      state unless it submits a transaction (eth_sendTransaction /
      eth_sendRawTransaction) — so a non-tx RPC body is not a write.
    - A write whose only URL is localhost/127.0.0.1 mirrors the read rules'
      localhost exclusion (e.g. driving a local devtools endpoint).
    """
    if _JSONRPC_BODY.search(command) and not _JSONRPC_WRITE.search(command):
        return True
    if _LOCALHOST_URL.search(command) and not _EXTERNAL_URL.search(command):
        return True
    return False


def _logical_command(lines: list[str], index: int, max_join: int = 10) -> str:
    """The line at `index` plus the lines that continue the same command.

    A shell command continues onto the next line when it ends with a backslash
    or when it has opened a single-quoted string that is still unclosed (an odd
    number of `'`), e.g. a `curl ... -d '{` whose JSON body spans lines. Joining
    these lets the carve-outs see the request body even when `-X POST` and the
    `-d` payload sit on different physical lines.
    """
    parts = [lines[index]]
    j = index
    while j < len(lines) - 1 and len(parts) < max_join:
        joined = "\n".join(parts)
        cont = parts[-1].rstrip().endswith("\\")
        open_quote = joined.count("'") % 2 == 1
        if not (cont or open_quote):
            break
        j += 1
        parts.append(lines[j])
    return "\n".join(parts)


def _scan_lines(text: str, is_markdown: bool) -> list[tuple[int, str, str, str]]:
    """Scan text, honoring rules and carve-outs.

    Returns (line_no, snippet, capability, label). For Markdown only fenced
    code blocks are scanned — prose that merely mentions "notify" or
    "PRIVATE_KEY" is documentation, not behavior, and was the bulk of the
    false positives on first-party skills.
    """
    lines = text.splitlines()
    out: list[tuple[int, str, str, str]] = []
    in_fence = False
    for i, raw in enumerate(lines):
        if is_markdown:
            stripped_fence = raw.lstrip()
            if stripped_fence.startswith("```") or stripped_fence.startswith("~~~"):
                in_fence = not in_fence
                continue
            if not in_fence:
                continue
        if not raw.strip():
            continue
        command: str | None = None
        for rule in RULES:
            if not rule.pattern.search(raw):
                continue
            if rule.capability == _WRITE_CAP:
                if command is None:
                    command = _logical_command(lines, i)
                if _write_is_benign(command):
                    continue
            out.append((i + 1, raw.strip()[:200], rule.capability, rule.label))
    return out


# ── Pack loading ────────────────────────────────────────────────────────────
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
    declared: set[str] = field(default_factory=set)
    files: list[Path] = field(default_factory=list)


@dataclass
class Pack:
    name: str
    root: Path
    skills: list[Skill]
    has_manifest: bool


class PackError(Exception):
    """A pack could not be loaded."""


def frontmatter_capabilities(text: str) -> set[str]:
    """Pull a `capabilities:` list out of SKILL.md YAML frontmatter.

    A deliberately tiny parser (no YAML dependency) handling the two common
    forms: inline `capabilities: [a, b]` and a block list on following lines.
    """
    if not text.startswith("---"):
        return set()
    end = text.find("\n---", 3)
    if end == -1:
        return set()
    fm = text[3:end]
    caps: set[str] = set()
    lines = fm.splitlines()
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.lower().startswith("capabilities:"):
            continue
        value = stripped.split(":", 1)[1].strip()
        if value.startswith("[") and value.endswith("]"):
            for tok in value[1:-1].split(","):
                tok = tok.strip().strip("'\"")
                if tok:
                    caps.add(tok)
        else:
            for follow in lines[i + 1:]:
                fs = follow.strip()
                if fs.startswith("- "):
                    caps.add(fs[2:].strip().strip("'\""))
                elif fs and not follow.startswith((" ", "\t")):
                    break
                elif not fs:
                    continue
                else:
                    break
        break
    return {c for c in caps if c in CAPABILITIES}


def _frontmatter_from_file(skill_md: Path) -> set[str]:
    try:
        return frontmatter_capabilities(skill_md.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return set()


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


def _load_skill(slug: str, directory: Path, declared: set[str]) -> Skill:
    skill_md = directory / "SKILL.md"
    all_declared = set(declared)
    if skill_md.is_file():
        all_declared |= _frontmatter_from_file(skill_md)
    return Skill(
        slug=slug,
        directory=directory,
        declared=all_declared,
        files=_collect_text_files(directory),
    )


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
            skill = _load_skill(base.name, base, set())
            return Pack(name=base.name, root=root, skills=[skill], has_manifest=False)
        return _load_fallback(root, base)

    for base in (root, root / "aeon"):
        if (base / "skills-pack.json").is_file():
            return _load_from_manifest(root, base, base / "skills-pack.json")

    if (root / "SKILL.md").is_file():
        skill = _load_skill(root.name, root, set())
        return Pack(name=root.name, root=root, skills=[skill], has_manifest=False)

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
        directory = (base / rel).resolve()
        declared = {c for c in (entry.get("capabilities") or []) if isinstance(c, str)}
        skills.append(_load_skill(slug, directory, declared))

    name = manifest.get("name") or root.name
    return Pack(name=name, root=root, skills=skills, has_manifest=True)


def _load_fallback(root: Path, base: Path) -> Pack:
    skills_dir = base / "skills"
    if not skills_dir.is_dir():
        raise PackError(f"no skills-pack.json and no skills/ directory under {base}")
    skills: list[Skill] = []
    for child in sorted(skills_dir.iterdir()):
        if child.is_dir() and (child / "SKILL.md").is_file():
            skills.append(_load_skill(child.name, child, set()))
    if not skills:
        raise PackError(f"no skills found under {skills_dir}")
    return Pack(name=root.name, root=root, skills=skills, has_manifest=False)


# ── Verification ──────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Evidence:
    capability: str
    label: str
    file: Path
    line_no: int
    line: str


@dataclass
class SkillResult:
    slug: str
    declared: set[str]
    observed: set[str]
    undeclared: set[str]
    over_declared: set[str]
    evidence: list[Evidence] = field(default_factory=list)

    @property
    def mismatch(self) -> bool:
        return bool(self.undeclared)


@dataclass
class PackResult:
    name: str
    skills: list[SkillResult]

    @property
    def mismatch_count(self) -> int:
        return sum(1 for s in self.skills if s.mismatch)

    @property
    def ok(self) -> bool:
        return self.mismatch_count == 0


def observe_text(text: str, *, is_markdown: bool = False) -> set[str]:
    """Capabilities observable in a blob of text (used by the unit tests).

    `is_markdown=True` restricts scanning to fenced code blocks, matching how
    `.md` files are scanned on disk.
    """
    return {cap for _, _, cap, _ in _scan_lines(text, is_markdown)}


def _scan_skill(skill: Skill) -> list[Evidence]:
    found: list[Evidence] = []
    for path in skill.files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        is_markdown = path.suffix.lower() == ".md"
        for line_no, snippet, cap, label in _scan_lines(text, is_markdown):
            found.append(Evidence(cap, label, path, line_no, snippet))
    return found


def covered(declared: set[str], capability: str) -> bool:
    """True when a declared capability covers (implies) the observed one."""
    if capability in declared:
        return True
    return any(capability in IMPLIES.get(d, frozenset()) for d in declared)


def _observed_implies(observed: set[str], declared_cap: str) -> bool:
    return any(declared_cap in IMPLIES.get(o, frozenset()) for o in observed)


def verify_skill(skill: Skill) -> SkillResult:
    evidence = _scan_skill(skill)
    observed = {e.capability for e in evidence}

    # read_only is the absence of any risk capability; it is not itself an
    # observable. A skill that declared it but is observed reaching out has an
    # undeclared risk, surfaced below.
    declared = {c for c in skill.declared if c != "read_only"}

    undeclared = {c for c in observed if not covered(declared, c)}
    over_declared = {c for c in declared
                     if c not in observed and not _observed_implies(observed, c)}

    return SkillResult(
        slug=skill.slug,
        declared=set(skill.declared),
        observed=observed,
        undeclared=undeclared,
        over_declared=over_declared,
        evidence=evidence,
    )


def verify_pack(pack: Pack) -> PackResult:
    return PackResult(name=pack.name, skills=[verify_skill(s) for s in pack.skills])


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
        "declared": sorted(s.declared),
        "observed": sorted(s.observed),
        "undeclared": sorted(s.undeclared),
        "over_declared": sorted(s.over_declared),
        "mismatch": s.mismatch,
        "evidence": [
            {"capability": e.capability, "label": e.label,
             "file": _rel(e.file, root), "line": e.line_no, "text": e.line}
            for e in s.evidence
        ],
    }


def _print_text(result: PackResult, root: Path, show_evidence: bool) -> None:
    c = _C(_supports_color())
    print(f"{c.bold}{result.name}{c.reset}  ({len(result.skills)} skills)")
    print()
    for s in sorted(result.skills, key=lambda r: (not r.mismatch, r.slug)):
        if s.mismatch:
            badge = f"{c.red}MISMATCH{c.reset}"
        elif s.over_declared:
            badge = f"{c.yellow}over-declared{c.reset}"
        else:
            badge = f"{c.green}ok{c.reset}"
        print(f"  {badge}  {c.bold}{s.slug}{c.reset}")
        declared = ", ".join(sorted(s.declared)) or "(none / read_only)"
        observed = ", ".join(sorted(s.observed)) or "(none)"
        print(f"      {c.dim}declared:{c.reset} {declared}")
        print(f"      {c.dim}observed:{c.reset} {observed}")
        if s.undeclared:
            print(f"      {c.red}undeclared:{c.reset} {', '.join(sorted(s.undeclared))}")
            seen: set[tuple[str, str]] = set()
            for e in s.evidence:
                if e.capability not in s.undeclared:
                    continue
                key = (e.capability, _rel(e.file, root))
                if not show_evidence and key in seen:
                    continue
                seen.add(key)
                print(f"        {c.dim}{e.capability}{c.reset} "
                      f"{_rel(e.file, root)}:{e.line_no}  {e.label}")
                if show_evidence:
                    print(f"          {c.dim}{e.line}{c.reset}")
        if s.over_declared:
            print(f"      {c.yellow}over-declared:{c.reset} "
                  f"{', '.join(sorted(s.over_declared))} "
                  f"{c.dim}(declared but not observed){c.reset}")
        print()
    mism = result.mismatch_count
    col = c.red if mism else c.green
    print(f"{col}{c.bold}{mism} mismatch(es){c.reset} across {len(result.skills)} skill(s).")


def _print_porcelain(result: PackResult, root: Path) -> None:
    """One TAB-separated line per mismatching skill, for validate-pack.sh.

    Format: slug \t comma-caps \t file:line (first evidence line for each
    undeclared capability). Stable, grep-friendly, no color.
    """
    for s in result.skills:
        if not s.mismatch:
            continue
        locs: list[str] = []
        seen: set[str] = set()
        for e in s.evidence:
            if e.capability in s.undeclared and e.capability not in seen:
                seen.add(e.capability)
                locs.append(f"{e.capability}@{_rel(e.file, root)}:{e.line_no}")
        print(f"{s.slug}\t{','.join(sorted(s.undeclared))}\t{' '.join(locs)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify-pack-claims",
        description="Verify a skill pack's declared capabilities against what "
                    "its code is observed to do (advisory; see docs/CAPABILITIES.md).",
    )
    parser.add_argument("target", help="pack directory, or a single skill directory")
    parser.add_argument("--path", dest="subpath", default=None,
                        help="subdirectory holding skills-pack.json (nested packs)")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    parser.add_argument("--porcelain", action="store_true",
                        help="one TAB-separated line per mismatch (for validate-pack.sh)")
    parser.add_argument("--evidence", action="store_true",
                        help="show the matched source line for every finding")
    parser.add_argument("--strict", action="store_true",
                        help="exit non-zero when any skill mismatches")
    args = parser.parse_args(argv)

    try:
        pack = load_pack(args.target, args.subpath)
    except PackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    result = verify_pack(pack)

    if args.json:
        print(json.dumps({
            "pack": result.name,
            "taxonomy": list(CAPABILITIES),
            "mismatch_count": result.mismatch_count,
            "skills": [_result_to_dict(s, pack.root) for s in result.skills],
        }, indent=2))
    elif args.porcelain:
        _print_porcelain(result, pack.root)
    else:
        _print_text(result, pack.root, args.evidence)

    if args.strict and not result.ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
