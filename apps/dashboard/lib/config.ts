import { parseDocument, isMap, isPair, isScalar } from 'yaml'
import { GATEWAY_PROVIDERS, HARNESSES } from './types'
import type { GatewayProvider, Harness } from './types'
import { legacySkillName } from './names'

export interface SkillConfig {
  enabled: boolean
  schedule: string
  var: string
  model: string
  harness: string
}

interface GatewayConfig {
  provider: GatewayProvider
}

export interface DielCloudConfig {
  skills: Record<string, SkillConfig>
  model: string
  harness: Harness
  gateway: GatewayConfig
  jsonrenderEnabled: boolean
}

/**
 * Parse the operator config (diel-cloud.yml, or aeon.yml on an older repo)
 * into a typed config object.
 */
export function parseConfig(raw: string): DielCloudConfig {
  const doc = parseDocument(raw)
  const skills: Record<string, SkillConfig> = {}

  const skillsNode = doc.get('skills')
  if (isMap(skillsNode)) {
    for (const item of skillsNode.items) {
      if (!isPair(item) || !isScalar(item.key)) continue
      const name = String(item.key.value)
      const val = item.value
      if (isMap(val)) {
        skills[name] = {
          enabled: getMapValue(val, 'enabled') === true,
          schedule: String(getMapValue(val, 'schedule') ?? ''),
          var: String(getMapValue(val, 'var') ?? ''),
          model: String(getMapValue(val, 'model') ?? ''),
          harness: String(getMapValue(val, 'harness') ?? ''),
        }
      }
    }
  }

  const model = String(doc.get('model') ?? 'claude-sonnet-5-5')
  const harnessRaw = String(doc.get('harness') ?? 'claude')
  const harness: Harness = HARNESSES.find(h => h === harnessRaw) ?? 'claude'

  let gateway: GatewayConfig = { provider: 'auto' }
  const gatewayNode = doc.get('gateway')
  if (isMap(gatewayNode)) {
    const provider = String(getMapValue(gatewayNode, 'provider') ?? 'auto')
    gateway = { provider: GATEWAY_PROVIDERS.find(p => p === provider) ?? 'auto' }
  }

  let jsonrenderEnabled = false
  const channels = doc.get('channels')
  if (isMap(channels)) {
    const jr = channels.get('jsonrender')
    if (isMap(jr)) {
      jsonrenderEnabled = getMapValue(jr, 'enabled') === true
    }
  }

  return { skills, model, harness, gateway, jsonrenderEnabled }
}

/**
 * The config key a skill lives under: its own name, or its old name when only
 * that key is in the config (a renamed skill such as diel-cloud-update still
 * listed as aeon-update:). Writes go to the existing key, so a toggle never
 * leaves both keys in the file.
 */
export function configKey(config: Pick<DielCloudConfig, 'skills'>, name: string): string {
  if (config.skills[name]) return name
  const old = legacySkillName(name)
  return old !== name && config.skills[old] ? old : name
}

/** A skill's config entry under its own or its old key (see configKey). */
export function skillConfig(config: Pick<DielCloudConfig, 'skills'>, name: string): SkillConfig | undefined {
  return config.skills[configKey(config, name)]
}

/**
 * Update a skill's config fields in the operator config. Preserves formatting and comments.
 */
export function updateSkillInConfig(raw: string, name: string, updates: Partial<SkillConfig>): string {
  const doc = parseDocument(raw)
  const skillsNode = doc.get('skills')
  if (!isMap(skillsNode)) return raw

  const skillNode = skillsNode.get(name)
  if (!isMap(skillNode)) return raw

  // String fields are written double-quoted, like addSkillToConfig's schedule:
  // the scheduler, chain-runner, resolve-harness.sh and the runner workflow's model read
  // all parse the config with bash/awk patterns that only match `key: "value"`, so
  // an unquoted value (what yaml emits for a NEW key) was silently ignored in CI.
  if (typeof updates.enabled === 'boolean') {
    skillNode.set('enabled', updates.enabled)
  }
  if (typeof updates.schedule === 'string' && updates.schedule) {
    setQuoted(doc, skillNode, 'schedule', updates.schedule)
  }
  if (typeof updates.var === 'string') {
    if (updates.var) {
      setQuoted(doc, skillNode, 'var', updates.var)
    } else {
      skillNode.delete('var')
    }
  }
  if (typeof updates.model === 'string') {
    if (updates.model) {
      setQuoted(doc, skillNode, 'model', updates.model)
    } else {
      skillNode.delete('model')
    }
  }
  if (typeof updates.harness === 'string') {
    // Pin any non-default harness (grok/codex/pi/vibe/kimi) per-skill; `claude`
    // (the top-level default) clears the override so the skill inherits it. This
    // lets one skill run on a different harness than the repo default.
    if (updates.harness && updates.harness !== 'claude') {
      setQuoted(doc, skillNode, 'harness', updates.harness)
    } else {
      skillNode.delete('harness')
    }
  }

  return serialize(doc)
}

/**
 * Update top-level model field.
 */
export function updateModelInConfig(raw: string, model: string): string {
  const doc = parseDocument(raw)
  doc.set('model', model)
  return serialize(doc)
}

/**
 * Update the top-level agent harness (claude | grok).
 */
export function updateHarnessInConfig(raw: string, harness: Harness): string {
  const doc = parseDocument(raw)
  doc.set('harness', harness)
  return serialize(doc)
}

/**
 * Update the LLM gateway provider. Creates the gateway block if absent.
 */
export function updateGatewayInConfig(raw: string, provider: GatewayProvider): string {
  const doc = parseDocument(raw)
  doc.setIn(['gateway', 'provider'], provider)
  return serialize(doc)
}

/**
 * Update jsonrender enabled flag.
 */
export function updateJsonrenderInConfig(raw: string, enabled: boolean): string {
  const doc = parseDocument(raw)
  const channels = doc.get('channels')
  if (isMap(channels)) {
    const jr = channels.get('jsonrender')
    if (isMap(jr)) {
      jr.set('enabled', enabled)
    }
  }
  return serialize(doc)
}

/**
 * Remove a skill entry from the config.
 */
export function removeSkillFromConfig(raw: string, name: string): string {
  const doc = parseDocument(raw)
  const skillsNode = doc.get('skills')
  if (isMap(skillsNode)) {
    skillsNode.delete(name)
  }
  return serialize(doc)
}

/**
 * Add a new skill entry to the config (before the fallback comment).
 */
export function addSkillToConfig(raw: string, name: string, config: Partial<SkillConfig> = {}): string {
  const doc = parseDocument(raw)
  const skillsNode = doc.get('skills')
  if (!isMap(skillsNode)) return raw

  if (skillsNode.has(name)) return raw

  // Build the new skill entry as a flow mapping to match existing style
  const entry = doc.createNode({
    enabled: config.enabled ?? false,
    schedule: config.schedule ?? '0 12 * * *',
  })
  if (isMap(entry)) {
    entry.flow = true
    // Force the cron to a double-quoted scalar. `0 12 * * *` is a perfectly
    // valid plain YAML string, but the scheduler parses the config with a bash
    // regex that REQUIRES the quotes:
    //   [[ "$INLINE" =~ schedule:\ *\"([^\"]+)\" ]]   (.github/workflows/scheduler.yml)
    // An unquoted cron leaves SKILL_SCHEDULE empty, and the empty-schedule
    // guard then skips the skill — so it silently never fires. Every
    // hand-written entry is quoted; generated ones must match.
    const sched = entry.get('schedule', true)
    if (isScalar(sched)) sched.type = 'QUOTE_DOUBLE'
  }

  // Find the fallback skill (heartbeat, last entry) and insert before it
  const items = skillsNode.items
  const fallbackIdx = items.findIndex(item => isPair(item) && isScalar(item.key) && item.key.value === 'heartbeat')

  if (fallbackIdx >= 0) {
    const pair = doc.createPair(name, entry)
    items.splice(fallbackIdx, 0, pair)
  } else {
    skillsNode.set(name, entry)
  }

  return serialize(doc)
}

/**
 * Create the skill's entry if it's missing, then apply `updates` to it.
 *
 * `updateSkillInConfig` deliberately no-ops on an unknown skill (it returns
 * `raw` unchanged), which is right for a blind edit but wrong for the
 * enable/schedule/set path: skills are enumerated from disk, so a freshly
 * created `skills/<name>/SKILL.md` has no config entry yet and every attempt
 * to turn it on silently did nothing — while the read path reported it as
 * merely "disabled", because a missing entry defaults to `enabled: false`.
 *
 * Callers must confirm the skill exists on disk first; this will happily
 * create an entry for a typo'd name.
 */
export function upsertSkillInConfig(raw: string, name: string, updates: Partial<SkillConfig>): string {
  // addSkillToConfig is a no-op when the entry already exists, so composing the
  // two is safe unconditionally. Seeding it with `updates` means a create lands
  // the right enabled/schedule immediately rather than writing the defaults and
  // overwriting them on the next line.
  return updateSkillInConfig(addSkillToConfig(raw, name, updates), name, updates)
}

// --- Helpers ---

// Set `key` to a double-quoted string scalar (see updateSkillInConfig). Passing a
// node, not a raw string, also replaces an existing plain scalar's style.
function setQuoted(
  doc: ReturnType<typeof parseDocument>,
  map: { set(key: unknown, value: unknown): void },
  key: string,
  value: string,
): void {
  const node = doc.createNode(value)
  if (isScalar(node)) node.type = 'QUOTE_DOUBLE'
  map.set(key, node)
}

// Serialize a parsed doc back to YAML with folding OFF. The yaml lib defaults to
// lineWidth: 80, so a save would reserialize the whole file and wrap long scalar
// values - a chain step written as a long one-liner gets folded across lines,
// and the scheduler/chain-runner's single-line bash parser then reads only the
// first line and runs the step with an empty brief. lineWidth: 0 keeps every
// value on one line.
function serialize(doc: ReturnType<typeof parseDocument>): string {
  return doc.toString({ lineWidth: 0 })
}

function getMapValue(map: unknown, key: string): unknown {
  if (!isMap(map)) return undefined
  for (const item of map.items) {
    if (isPair(item) && isScalar(item.key) && item.key.value === key) {
      return isScalar(item.value) ? item.value.value : item.value
    }
  }
  return undefined
}
