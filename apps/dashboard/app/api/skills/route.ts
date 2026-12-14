import { NextResponse } from 'next/server'
import { errorResponse, syncResult } from '@/lib/http'
import { getFileContent, updateFile, commitAndPush, withFileLock, configFile, CONFIG_LOCK } from '@/lib/github'
import {
  upsertSkillInConfig,
  updateModelInConfig,
  updateHarnessInConfig,
  updateJsonrenderInConfig,
  removeSkillFromConfig,
  parseConfig,
  configKey,
} from '@/lib/config'
import { legacySkillName } from '@/lib/names'
import { HARNESSES } from '@/lib/types'
import type { Harness } from '@/lib/types'
import { deleteDirectory } from '@/lib/github'
import type { CommitResult } from '@/lib/github'
import { getSkills } from '@/lib/skills'
import { normalizeSchedule, scheduleError } from '@/lib/schedule'

export async function GET() {
  try {
    return NextResponse.json(await getSkills())
  } catch (error: unknown) {
    return errorResponse(error, 'Unknown error')
  }
}

export async function PATCH(request: Request) {
  try {
    const {
      name,
      enabled,
      schedule,
      var: skillVar,
      model,
      skillModel,
      harness,
      skillHarness,
      jsonrenderEnabled,
    } = (await request.json()) as {
      name?: string
      enabled?: boolean
      schedule?: string
      var?: string
      model?: string
      skillModel?: string
      harness?: string
      skillHarness?: string
      jsonrenderEnabled?: boolean
    }

    const sched = typeof schedule === 'string' ? normalizeSchedule(schedule) : undefined
    // A blank but non-empty schedule ("  ") is rejected, as before; only "" means unchanged.
    const schedProblem = typeof schedule === 'string' && schedule ? scheduleError(schedule) : null
    if (schedProblem) {
      return NextResponse.json(
        { error: `Invalid schedule (${schedProblem}): use a 5-field cron, "workflow_dispatch" or "reactive"` },
        { status: 400 },
      )
    }

    const sync = await withFileLock(CONFIG_LOCK, async () => {
      const file = await configFile()
      const { content, sha } = await getFileContent(file)
      let updated = content

      if (typeof jsonrenderEnabled === 'boolean') {
        updated = updateJsonrenderInConfig(updated, jsonrenderEnabled)
      }

      if (typeof model === 'string' && model) {
        updated = updateModelInConfig(updated, model)
      }

      // Top-level harness switch (claude | grok). Ignore unknown values.
      if (typeof harness === 'string' && HARNESSES.includes(harness as Harness)) {
        updated = updateHarnessInConfig(updated, harness as Harness)
      }

      if (
        name &&
        (typeof enabled === 'boolean' ||
          typeof schedule === 'string' ||
          typeof skillVar === 'string' ||
          typeof skillModel === 'string' ||
          typeof skillHarness === 'string')
      ) {
        // upsert, not update: the skill list is built from disk, so the UI can
        // toggle a skill that has no config entry yet (a freshly added
        // SKILL.md). A plain update would silently no-op on it.
        // A renamed skill still listed under its old key is written there.
        updated = upsertSkillInConfig(updated, configKey(parseConfig(updated), name), {
          ...(typeof enabled === 'boolean' ? { enabled } : {}),
          ...(sched ? { schedule: sched } : {}),
          ...(typeof skillVar === 'string' ? { var: skillVar } : {}),
          ...(typeof skillModel === 'string' ? { model: skillModel } : {}),
          ...(typeof skillHarness === 'string' ? { harness: skillHarness } : {}),
        })
      }

      if (updated === content) return { synced: true } as CommitResult
      const msg = model
        ? `chore: set model to ${model}`
        : harness
          ? `chore: set harness to ${harness}`
          : typeof jsonrenderEnabled === 'boolean'
            ? `chore: ${jsonrenderEnabled ? 'enable' : 'disable'} json-render channel`
            : `chore: update ${name} config`
      await updateFile(file, updated, sha, msg)
      return commitAndPush([file], msg)
    })

    return NextResponse.json(syncResult(sync))
  } catch (error: unknown) {
    return errorResponse(error, 'Unknown error')
  }
}

export async function DELETE(request: Request) {
  try {
    const { name } = (await request.json()) as { name?: string }
    if (!name || !/^[a-z][a-z0-9-]*$/.test(name)) {
      return NextResponse.json({ error: 'Invalid skill name' }, { status: 400 })
    }

    await deleteDirectory(`skills/${name}`, `chore: delete ${name} skill`)

    let configUpdated = true
    let configError: string | undefined
    // One commit for both the removed skill dir and the config cleanup. The
    // config read-modify-write is locked so it can't interleave with another
    // request's own unlocked read-modify-write of the same file (see withFileLock).
    const sync = await withFileLock(CONFIG_LOCK, async () => {
      let file = ''
      try {
        file = await configFile()
        const { content, sha } = await getFileContent(file)
        // Drop the old key of a renamed skill too, so no stale entry stays.
        const old = legacySkillName(name)
        let updated = removeSkillFromConfig(content, name)
        if (old !== name) updated = removeSkillFromConfig(updated, old)
        if (updated !== content) {
          await updateFile(file, updated, sha, `chore: remove ${name} from config`)
        }
      } catch (e: unknown) {
        // The config write is a real GitHub-API/file-IO boundary that can throw;
        // the skill dir is already deleted, so don't fail the request - but surface
        // it instead of swallowing it silently and reporting a clean removal.
        configUpdated = false
        configError = e instanceof Error ? e.message : 'Failed to update the config'
        console.error(`skills DELETE: failed to remove ${name} from the config:`, e)
      }
      return commitAndPush(file ? [file, `skills/${name}`] : [`skills/${name}`], `chore: remove ${name} skill`)
    })

    return NextResponse.json({ ...syncResult(sync), configUpdated, ...(configError ? { configError } : {}) })
  } catch (error: unknown) {
    return errorResponse(error, 'Unknown error')
  }
}
