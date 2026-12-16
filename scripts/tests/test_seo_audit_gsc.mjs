// Tests for seo-audit's Search Console `striking_distance` finding.
// Run: node --test scripts/tests/test_seo_audit_gsc.mjs
import test from 'node:test'
import assert from 'node:assert/strict'
import { generateKeyPairSync, createVerify } from 'node:crypto'
import {
  queryTokens, pageOutline, coverage, strikingDistance, pickProperty,
  parseServiceAccount, gscQuery, INFO,
} from '../seo-audit.mjs'

const outline = (title, headings, text) => ({ title, headings, text })

test('queryTokens drops stopwords and folds plurals', () => {
  assert.deepEqual(queryTokens('How to run AI agents on GitHub Actions'),
    ['run', 'ai', 'agent', 'github', 'action'])
  assert.deepEqual(queryTokens('access'), ['access']) // -ss is not a plural
})

test('pageOutline reads title, h1-h3 and body text', () => {
  const o = pageOutline('<title>Docs</title><h1>Skills</h1><h4>tiny</h4><h2 class="x">Memory <b>layer</b></h2><p>Body copy</p>')
  assert.equal(o.title, 'Docs')
  assert.deepEqual(o.headings, ['Skills', 'Memory layer'])
  assert.match(o.text, /Body copy/)
})

test('coverage: covered / body_only / missing', () => {
  const o = outline('Agent pricing', ['Plans'], 'Agent pricing plans. Self-hosted runs are free.')
  assert.equal(coverage('agent pricing', o).status, 'covered')
  assert.equal(coverage('self-hosted agent', o).status, 'body_only')
  assert.deepEqual(coverage('agent refund policy', o),
    { status: 'missing', missing_terms: ['refund', 'policy'] })
})

test('strikingDistance filters range, skips covered, groups by page, flags cannibalization', () => {
  const rows = [
    // page 2, not covered -> kept
    { keys: ['agent refund policy', 'https://ex.com/pricing'], clicks: 1, impressions: 400, position: 12.34 },
    // page 2 but fully covered by a heading -> skipped
    { keys: ['agent pricing', 'https://ex.com/pricing'], clicks: 3, impressions: 900, position: 11 },
    // already top 7 -> skipped
    { keys: ['agent plans', 'https://ex.com/pricing'], clicks: 50, impressions: 900, position: 4 },
    // too deep -> skipped
    { keys: ['agent invoices', 'https://ex.com/pricing'], clicks: 0, impressions: 900, position: 27 },
    // too few impressions -> skipped
    { keys: ['agent tax', 'https://ex.com/pricing'], clicks: 0, impressions: 3, position: 12 },
    // two pages rank: best-ranked page is the target, the other is competing
    { keys: ['cron skills', 'https://ex.com/docs/'], clicks: 0, impressions: 120, position: 9 },
    { keys: ['cron skills', 'https://ex.com/blog/cron'], clicks: 0, impressions: 60, position: 18 },
    // page not audited
    { keys: ['old page query', 'https://ex.com/gone'], clicks: 0, impressions: 50, position: 15 },
    // other host on a Domain property -> ignored
    { keys: ['refund policy', 'https://blog.ex.com/x'], clicks: 0, impressions: 500, position: 12 },
  ]
  const outlines = new Map([
    ['https://ex.com/pricing', outline('Agent pricing', ['Plans'], 'Agent pricing plans.')],
    ['https://ex.com/docs', outline('Docs', ['Skills'], 'Skills run on a cron schedule.')],
    ['https://ex.com/blog/cron', outline('Cron', ['Cron'], 'cron')],
  ])
  const f = strikingDistance(rows, outlines, { host: 'ex.com', property: 'sc-domain:ex.com' })
  assert.equal(f.check, 'striking_distance')
  assert.equal(f.status, INFO)
  const urls = f.detail.pages.map((p) => p.url)
  assert.deepEqual(urls.sort(), ['https://ex.com/docs', 'https://ex.com/pricing'])
  const pricing = f.detail.pages.find((p) => p.url === 'https://ex.com/pricing')
  assert.deepEqual(pricing.queries.map((q) => q.query), ['agent refund policy'])
  assert.equal(pricing.queries[0].position, 12.3)
  assert.equal(pricing.queries[0].coverage, 'missing')
  const docs = f.detail.pages.find((p) => p.url === 'https://ex.com/docs')
  assert.equal(docs.queries[0].coverage, 'body_only')
  assert.deepEqual(docs.queries[0].competing_pages, ['https://ex.com/blog/cron'])
  assert.deepEqual(f.detail.cannibalized,
    [{ query: 'cron skills', target: 'https://ex.com/docs', competing: ['https://ex.com/blog/cron'] }])
  assert.equal(f.detail.not_audited, 1)
})

test('strikingDistance with nothing to add says so', () => {
  const f = strikingDistance([], new Map())
  assert.match(f.message, /No uncovered page-2 queries/)
  assert.deepEqual(f.detail.pages, [])
})

test('pickProperty prefers the exact URL-prefix property, then the closest Domain property', () => {
  const sites = ['sc-domain:ex.com', 'https://www.ex.com/', 'sc-domain:docs.ex.com']
  assert.equal(pickProperty('https://www.ex.com', sites), 'https://www.ex.com/')
  assert.equal(pickProperty('https://docs.ex.com', sites), 'sc-domain:docs.ex.com')
  assert.equal(pickProperty('https://blog.ex.com', sites), 'sc-domain:ex.com')
  assert.equal(pickProperty('https://other.org', sites), null)
})

test('parseServiceAccount rejects unusable values', () => {
  assert.equal(parseServiceAccount(''), null)
  assert.equal(parseServiceAccount('not json'), null)
  assert.equal(parseServiceAccount('{"client_email":"a@b"}'), null)
  assert.ok(parseServiceAccount('{"client_email":"a@b","private_key":"k"}'))
})

test('gscQuery signs a read-only JWT and queries the last 28 days of final data', async () => {
  const { privateKey, publicKey } = generateKeyPairSync('rsa', { modulusLength: 2048 })
  const sa = {
    client_email: 'audit@proj.iam.gserviceaccount.com',
    private_key: privateKey.export({ type: 'pkcs8', format: 'pem' }),
  }
  const calls = []
  const fakeFetch = async (url, opts = {}) => {
    calls.push({ url, opts })
    const json = (body, status = 200) => ({ ok: status < 400, status, json: async () => body })
    if (url === 'https://oauth2.googleapis.com/token') {
      const assertion = new URLSearchParams(opts.body.toString()).get('assertion')
      const [h, c, sig] = assertion.split('.')
      const ok = createVerify('RSA-SHA256').update(`${h}.${c}`).verify(publicKey, sig, 'base64url')
      const claims = JSON.parse(Buffer.from(c, 'base64url').toString())
      assert.ok(ok, 'JWT signature verifies')
      assert.equal(claims.iss, sa.client_email)
      assert.equal(claims.scope, 'https://www.googleapis.com/auth/webmasters.readonly')
      return json({ access_token: 'tok' })
    }
    assert.equal(opts.headers.Authorization, 'Bearer tok')
    if (url === 'https://www.googleapis.com/webmasters/v3/sites') {
      return json({ siteEntry: [{ siteUrl: 'sc-domain:ex.com' }] })
    }
    if (url.endsWith('/searchAnalytics/query')) {
      assert.ok(url.includes(encodeURIComponent('sc-domain:ex.com')))
      return json({ rows: [{ keys: ['q', 'https://ex.com/'], impressions: 10, position: 12 }] })
    }
    return json({}, 404)
  }
  const now = new Date('2026-12-16T12:00:00Z')
  const r = await gscQuery('https://ex.com', sa, { fetchImpl: fakeFetch, now })
  assert.equal(r.property, 'sc-domain:ex.com')
  assert.deepEqual(r.window, { start: '2026-11-16', end: '2026-12-13' })
  assert.equal(r.rows.length, 1)
  const q = JSON.parse(calls.at(-1).opts.body)
  assert.deepEqual(q.dimensions, ['query', 'page'])
  assert.equal(q.dataState, 'final')
})

test('gscQuery explains a property that was never shared with the service account', async () => {
  const sa = parseServiceAccount(JSON.stringify({
    client_email: 'audit@proj.iam.gserviceaccount.com',
    private_key: generateKeyPairSync('rsa', { modulusLength: 2048 }).privateKey
      .export({ type: 'pkcs8', format: 'pem' }),
  }))
  const fakeFetch = async (url) => ({
    ok: true, status: 200,
    json: async () => (url.includes('token') ? { access_token: 't' } : { siteEntry: [] }),
  })
  await assert.rejects(gscQuery('https://ex.com', sa, { fetchImpl: fakeFetch }),
    /no Search Console property for https:\/\/ex\.com is shared with audit@/)
})
