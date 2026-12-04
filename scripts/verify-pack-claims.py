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
CAPABILITIES: tuple[str, ...] = (
    "read_only",
    "external_api",
    "writes_external_host",
    "onchain_writes",
    "agent_messaging",
    "sends_notifications",
)

# A declared capability that covers (implies) another observed one. Declaring
# the broader risk satisfies the narrower observation — a skill that declares it
# writes to an external host has already owned that it makes outbound calls, so
# observing `external_api` is not an undeclared risk. Mirrors the "subset of
# external_api" notes in docs/CAPABILITIES.md.
IMPLIES: dict[str, frozenset[str]] = {
    "writes_external_host": frozenset({"external_api"}),
    "sends_notifications": frozenset({"external_api"}),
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
    # ── sends_notifications ──
    Rule("sends_notifications", "Telegram sendMessage",
         _rx(r"api\.telegram\.org/bot[^/\s]*/send\w+")),
    Rule("sends_notifications", "Discord webhook",
         _rx(r"discord(?:app)?\.com/api/webhooks/")),
    Rule("sends_notifications", "Slack webhook / postMessage",
         _rx(r"hooks\.slack\.com/services/|slack\.com/api/chat\.postMessage")),
    Rule("sends_notifications", "email send (SMTP / API)",
         _rx(r"\bsmtplib\b|\bsmtp\.send|sendgrid|mailgun\.net|resend\.com/emails|/v3/mail/send")),
    Rule("sends_notifications", "aeon notify helper",
         _rx(r"(?:^|[\s./])notify\b(?!\s*[=:])|\bsend[-_]?notification\b")),
    # ── agent_messaging ──
    Rule("agent_messaging", "A2A / agent-to-agent send",
         _rx(r"\ba2a\b|agent[-_]?to[-_]?agent|/agents?/[^/\s]+/messages?\b|agent[-_]?message\b")),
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
    Rule("external_api", "literal http(s) URL to a host",
         _rx(r"https?://(?!localhost|127\.0\.0\.1|0\.0\.0\.0|example\.(?:com|org))[a-z0-9.-]+\.[a-z]{2,}")),
)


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
        if ".." in Path(rel).parts:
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


def observe_text(text: str) -> set[str]:
    """Capabilities observable in a blob of text (used by the unit tests)."""
    return {rule.capability for line in text.splitlines() if line.strip()
            for rule in RULES if rule.pattern.search(line)}


def _scan_skill(skill: Skill) -> list[Evidence]:
    found: list[Evidence] = []
    for path in skill.files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line_no, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            for rule in RULES:
                if rule.pattern.search(line):
                    found.append(Evidence(rule.capability, rule.label, path,
                                          line_no, line.strip()[:200]))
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
