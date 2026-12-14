import { readFile, writeFile, readdir, mkdir, rm } from 'fs/promises'
import { execFileSync } from 'child_process'
import { dirname, join, resolve, sep } from 'path'
import { REPO_ROOT } from './gh'
import { CONFIG_LEGACY, CONFIG_NEW, configFileName } from './names'

const GITHUB_API = 'https://api.github.com'

// Minimal shapes for the GitHub "Get repository content" REST responses.
interface GitHubContentFile {
  content: string
  sha: string
  encoding: string
}
interface GitHubContentEntry {
  name: string
  type: 'file' | 'dir' | 'symlink' | 'submodule'
  path: string
}

// Outcome of the local-mode git commit+push. `reason` is set only when the push
// failed (surfaced to the UI as `syncError`). Distinct from the wire-level
// SyncResult in lib/types.ts, which is the client-facing JSON response body.
export interface CommitResult {
  synced: boolean
  reason?: string
}

export function isLocal() {
  return !process.env.GITHUB_TOKEN || !process.env.GITHUB_REPO?.trim()
}

// Per-path in-process mutex. Five independent call sites (skills PATCH/DELETE,
// upload, gateway.syncGatewayProvider, gateway.syncHarness) each do their own
// unlocked getFileContent -> modify -> updateFile -> commitAndPush against
// the operator config (diel-cloud.yml, or aeon.yml on an older repo). Without
// serialization, two requests firing close together (e.g.
// clicking the harness picker right after the model picker) can interleave:
// both read the same starting content, and whichever writes last silently wins
// the whole file — including carrying forward a field the losing request never
// touched, into a commit whose message only mentions the field it meant to
// change. Wrap every such critical section in withFileLock(path, ...) so they
// queue instead of racing. Local-only (per-process); irrelevant in hosted mode,
// where the Contents API's sha check already rejects a stale write.
const fileLocks = new Map<string, Promise<unknown>>()

// Lock key for the operator config. Fixed (not the file name) because the
// name is only resolved inside the lock, via configFile().
export const CONFIG_LOCK = 'operator-config'

export function withFileLock<T>(path: string, fn: () => Promise<T>): Promise<T> {
  const prior = fileLocks.get(path) ?? Promise.resolve()
  const run = prior.then(fn, fn)
  fileLocks.set(
    path,
    run.catch(() => {}),
  )
  return run
}

// Is this git remote URL the shared Diel Cloud template (aeonfun/diel-cloud,
// its old name aeonfun/aeon, or the aaronjmars/aeon redirect) rather than an
// operator's instance?
export function isTemplateRemote(url: string): boolean {
  return /github\.com[:/]+(aeonfun\/(aeon|diel-cloud)|aaronjmars\/aeon)(\.git)?\/?$/i.test(url.trim())
}

type Git = (...args: string[]) => string

// Where a local push may go: `origin` by name, never to whatever the branch
// happens to track (a half-converted clone of the template can still track
// aeonfun/diel-cloud), and never to the template itself. Returns the reason to
// refuse, or null when origin is the operator's instance. Shared by
// commitAndPush and `diel-cloud sync` (lib/sync.ts).
export function originRefusal(git: Git): string | null {
  let origin = ''
  try {
    origin = git('remote', 'get-url', 'origin')
  } catch {
    /* no origin */
  }
  if (!origin) return 'no origin remote - run ./diel-cloud init'
  if (isTemplateRemote(origin))
    return `origin is the Diel Cloud template (${origin}), not your instance - run ./diel-cloud init`
  return null
}

// Push the current branch to origin explicitly. If that is rejected (most
// likely behind origin, e.g. an Actions bot commit), rebase onto origin's copy
// of the branch and retry once; a conflicting rebase is aborted and rethrown.
export function pushHeadToOrigin(git: Git): void {
  const branch = git('rev-parse', '--abbrev-ref', 'HEAD')
  try {
    git('push', 'origin', `HEAD:${branch}`)
  } catch {
    try {
      git('pull', '--rebase', '--autostash', 'origin', branch)
      git('push', 'origin', `HEAD:${branch}`)
    } catch (e) {
      try {
        git('rebase', '--abort')
      } catch {
        /* not mid-rebase */
      }
      throw e
    }
  }
}

/**
 * Local-mode auto-sync. After a dashboard edit writes a file to disk, stage
 * exactly those paths, commit, and push so the change lands on GitHub
 * immediately - otherwise scheduled runs (which read committed `main`) never see
 * it. Hosted mode already commits through the Contents API, so this is a no-op
 * there. Best-effort and never throws: the file is already saved locally, so a
 * failed push degrades to { synced: false } (surfaced to the UI) rather than
 * failing the request. Only the given paths are committed, so unrelated
 * working-tree changes are left untouched.
 */
export function commitAndPush(paths: string[], message: string): CommitResult {
  if (isLocal() === false) return { synced: true } // hosted mode: edit already committed via API
  const git = (...args: string[]) => execFileSync('git', args, { stdio: 'pipe', cwd: REPO_ROOT }).toString().trim()
  const errMsg = (e: unknown) => (e instanceof Error ? e.message : String(e)).slice(0, 200)
  try {
    // Push to `origin` by name, never to the template (the operator's edit
    // stays on disk, reported as not synced). See originRefusal.
    const refusal = originRefusal(git)
    if (refusal) return { synced: false, reason: refusal }
    git('add', '--', ...paths) // stages content changes AND deletions under these paths
    let staged = true
    try {
      git('diff', '--cached', '--quiet', '--', ...paths)
      staged = false
    } catch {
      staged = true
    }
    if (!staged) return { synced: true } // nothing changed in these paths
    git('commit', '-m', message, '--', ...paths)
    try {
      pushHeadToOrigin(git)
    } catch (e) {
      return { synced: false, reason: errMsg(e) }
    }
    return { synced: true }
  } catch (e) {
    return { synced: false, reason: errMsg(e) }
  }
}

// Every repo path the dashboard reads or writes is relative to the repo root:
// slash-separated segments, none empty, `.` or `..`, no backslash or control
// character, no leading slash. Checked before a path reaches the local
// filesystem (localRepoPath) or a GitHub API URL, so a crafted path
// can't escape the repo on disk or walk to another api.github.com endpoint
// with the operator's token. The pattern is linear: segments can't overlap.
const REPO_PATH_RE = /^[^/\\\x00-\x1f]+(?:\/[^/\\\x00-\x1f]+)*$/
export function isSafeRepoPath(path: string): boolean {
  if (typeof path !== 'string' || !REPO_PATH_RE.test(path)) return false
  return path.split('/').every(seg => seg !== '.' && seg !== '..')
}

// owner/name as GitHub allows them (owner: letters, digits, hyphen; repo:
// plus `.` and `_`), and never `.` or `..` as the repo name.
const REPO_SLUG_RE = /^[A-Za-z0-9-]+\/[A-Za-z0-9._-]+$/
export function isValidRepoSlug(repo: string): boolean {
  return typeof repo === 'string' && REPO_SLUG_RE.test(repo) && !/\/\.\.?$/.test(repo)
}

function invalidPath(path: string): Error {
  return new Error(`invalid path: ${path}`)
}

// The file on disk for a repo path already checked by isSafeRepoPath, resolved
// and confirmed to sit inside REPO_ROOT, so no path (even one that slipped the
// segment check) can read or write outside the checkout.
function localRepoPath(path: string): string {
  const root = resolve(REPO_ROOT)
  const full = resolve(root, path)
  if (!full.startsWith(root + sep)) throw invalidPath(path)
  return full
}

// The contents-endpoint URL for `path` in `repo`, always on the fixed
// api.github.com host. Each segment is percent-encoded, so a `?` or `#` in a
// file name stays part of the path. An empty path is the repo root.
function contentsUrl(repo: string, path: string): string {
  if (!isValidRepoSlug(repo)) throw new Error(`invalid repo: ${repo}`)
  const url = new URL(`/repos/${repo}/contents`, GITHUB_API)
  if (path) {
    if (!isSafeRepoPath(path)) throw invalidPath(path)
    url.pathname += `/${path.split('/').map(encodeURIComponent).join('/')}`
  }
  return url.toString()
}

function getConfig() {
  const token = process.env.GITHUB_TOKEN
  // Trimmed: a pasted secret or .env value often ends in a newline.
  const repo = process.env.GITHUB_REPO?.trim()
  if (!token || !repo) throw new Error('github.ts: getConfig() requires GITHUB_TOKEN and GITHUB_REPO (non-local mode)')
  if (!isValidRepoSlug(repo)) throw new Error('github.ts: GITHUB_REPO must be owner/name')
  return { token, repo }
}

function authHeaders(token: string) {
  return {
    Authorization: `Bearer ${token}`,
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
  }
}

// Authenticated GET against the repo's "contents" endpoint. Uncached: the
// dashboard reads config it may have just written.
function contentsGet(path: string): Promise<Response> {
  if (!isSafeRepoPath(path)) throw invalidPath(path)
  const { token, repo } = getConfig()
  return fetch(contentsUrl(repo, path), {
    headers: authHeaders(token),
    cache: 'no-store',
  })
}

// Parse a GitHub "list contents" response into its entry array. A 404 and a
// non-array body (i.e. a single file, not a directory) both yield [] — an
// absent-or-not-a-directory path is not an error for callers that list.
async function parseContentsList(res: Response, path: string): Promise<GitHubContentEntry[]> {
  if (res.status === 404) return []
  if (!res.ok) throw new Error(`GitHub API ${res.status}: failed to list ${path}`)
  const body = await res.json()
  return Array.isArray(body) ? (body as GitHubContentEntry[]) : []
}

// --- Unified interface: local filesystem or GitHub API ---

export async function getFileContent(path: string): Promise<{ content: string; sha: string }> {
  if (!isSafeRepoPath(path)) throw invalidPath(path)
  if (isLocal()) {
    const content = await readFile(localRepoPath(path), 'utf-8')
    return { content, sha: '' }
  }
  const res = await contentsGet(path)
  if (!res.ok) throw new Error(`GitHub API ${res.status}: failed to read ${path}`)
  const data = (await res.json()) as GitHubContentFile
  return {
    content: Buffer.from(data.content, 'base64').toString('utf-8'),
    sha: data.sha,
  }
}

/**
 * The repo path of the operator config: aeon.yml while it exists (legacy wins,
 * same rule as names.ts configFileName), else diel-cloud.yml. Local mode checks
 * the checkout on disk; hosted mode asks the Contents API whether aeon.yml is
 * there. Every read-modify-write of the config goes through this, so a repo on
 * either name keeps working.
 */
export async function configFile(): Promise<string> {
  if (isLocal()) return configFileName(REPO_ROOT)
  const res = await contentsGet(CONFIG_LEGACY)
  if (res.ok) return CONFIG_LEGACY
  if (res.status === 404) return CONFIG_NEW
  throw new Error(`GitHub API ${res.status}: failed to read ${CONFIG_LEGACY}`)
}

/**
 * True only when a read failed because the file does not exist (local ENOENT or a
 * GitHub 404). A 401, 403, 5xx or network error is not "missing": callers that
 * would otherwise create the file or start from an empty one must rethrow it.
 */
export function isMissingFileError(e: unknown): boolean {
  if (!(e instanceof Error)) return false
  return (e as NodeJS.ErrnoException).code === 'ENOENT' || /^GitHub API 404:/.test(e.message)
}

export async function updateFile(path: string, content: string, sha: string, _message: string): Promise<void> {
  if (!isSafeRepoPath(path)) throw invalidPath(path)
  if (isLocal()) {
    await writeFile(localRepoPath(path), content, 'utf-8')
    return
  }
  const { token, repo } = getConfig()
  const res = await fetch(contentsUrl(repo, path), {
    method: 'PUT',
    headers: authHeaders(token),
    body: JSON.stringify({
      message: _message,
      content: Buffer.from(content).toString('base64'),
      sha,
    }),
    cache: 'no-store',
  })
  if (!res.ok) throw new Error(`GitHub API ${res.status}: failed to update ${path}`)
}

export async function createFile(path: string, content: string, message: string): Promise<void> {
  if (!isSafeRepoPath(path)) throw invalidPath(path)
  if (isLocal()) {
    const fullPath = localRepoPath(path)
    await mkdir(dirname(fullPath), { recursive: true })
    await writeFile(fullPath, content, 'utf-8')
    return
  }
  const { token, repo } = getConfig()
  try {
    const existing = await getFileContent(path)
    return updateFile(path, content, existing.sha, message)
  } catch {
    // File doesn't exist - create it
  }
  const res = await fetch(contentsUrl(repo, path), {
    method: 'PUT',
    headers: authHeaders(token),
    body: JSON.stringify({
      message,
      content: Buffer.from(content).toString('base64'),
    }),
    cache: 'no-store',
  })
  if (!res.ok) throw new Error(`GitHub API ${res.status}: failed to create ${path}`)
}

/**
 * Write a file, updating it in place when it already exists and creating it
 * otherwise, then sync via commitAndPush. Returns commitAndPush's result
 * ({ synced, reason }) so routes can spread it - best-effort/local-mode-only,
 * never throws from the sync step.
 */
export async function saveFile(
  path: string,
  content: string,
  opts: { updateMsg: string; createMsg: string },
): Promise<CommitResult> {
  let sha: string | undefined
  try {
    sha = (await getFileContent(path)).sha
  } catch (e) {
    // Only a missing file means "create it"; any other read error would otherwise
    // surface as a confusing create failure and hide the real cause.
    if (!isMissingFileError(e)) throw e
  }
  if (sha) {
    await updateFile(path, content, sha, opts.updateMsg)
  } else {
    await createFile(path, content, opts.createMsg)
  }
  return commitAndPush([path], sha ? opts.updateMsg : opts.createMsg)
}

export async function getDirectory(path: string): Promise<Array<{ name: string; type: string; path: string }>> {
  if (!isSafeRepoPath(path)) throw invalidPath(path)
  if (isLocal()) {
    const fullPath = localRepoPath(path)
    try {
      const entries = await readdir(fullPath, { withFileTypes: true })
      return entries.map(e => ({
        name: e.name,
        type: e.isDirectory() ? 'dir' : 'file',
        path: join(path, e.name),
      }))
    } catch {
      return []
    }
  }
  return parseContentsList(await contentsGet(path), path)
}

// --- Remote repo helpers (for importing skills) ---

function remoteAuthHeaders(): Record<string, string> {
  return {
    Accept: 'application/vnd.github+json',
    ...(process.env.GITHUB_TOKEN ? { Authorization: `Bearer ${process.env.GITHUB_TOKEN}` } : {}),
  }
}

export async function getRemoteDirectory(
  remoteRepo: string,
  path: string,
): Promise<Array<{ name: string; type: string }>> {
  // Always uses GitHub API (remote repo). An empty path lists the repo root;
  // contentsUrl checks the repo slug and the path.
  const res = await fetch(contentsUrl(remoteRepo, path), { headers: remoteAuthHeaders(), cache: 'no-store' })
  return parseContentsList(res, path)
}

export async function getRemoteFileContent(remoteRepo: string, path: string): Promise<string | null> {
  // Non-empty: contentsUrl would read an empty path as the repo root.
  if (!isSafeRepoPath(path)) throw invalidPath(path)
  const res = await fetch(contentsUrl(remoteRepo, path), {
    headers: remoteAuthHeaders(),
    cache: 'no-store',
  })
  if (!res.ok) return null
  const data = (await res.json()) as GitHubContentFile
  return Buffer.from(data.content, 'base64').toString('utf-8')
}

export async function deleteDirectory(path: string, message: string): Promise<void> {
  if (!isSafeRepoPath(path)) throw invalidPath(path)
  if (isLocal()) {
    await rm(localRepoPath(path), { recursive: true, force: true })
    return
  }
  const { token, repo } = getConfig()
  // GitHub API requires deleting files one by one
  const files = await getDirectory(path)
  for (const file of files) {
    if (file.type === 'dir') {
      await deleteDirectory(`${path}/${file.name}`, message)
    } else {
      // file.name comes from the API listing: check the joined path too.
      const filePath = `${path}/${file.name}`
      if (!isSafeRepoPath(filePath)) throw invalidPath(filePath)
      const { sha } = await getFileContent(filePath)
      const res = await fetch(contentsUrl(repo, filePath), {
        method: 'DELETE',
        headers: authHeaders(token),
        body: JSON.stringify({ message, sha }),
        cache: 'no-store',
      })
      if (!res.ok) throw new Error(`GitHub API ${res.status}: failed to delete ${path}/${file.name}`)
    }
  }
}
