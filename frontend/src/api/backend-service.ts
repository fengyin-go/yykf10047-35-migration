import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function getEntry(key: string, id: number): Promise<EntryRow> {
  const response = await request(`/api/${key}/${id}`)
  if (!response.ok) throw new Error('记录详情读取失败')
  return await response.json()
}

// ===== S11 观测日期格式迁移与仪器校准复核清单 =====

export type MigrationReport = {
  ok: boolean
  batch_id: string
  dry_run?: boolean
  message?: string
  counts: {
    scanned: number
    migrated: number
    already_current: number
    unconvertible: number
  }
  items: Array<Record<string, unknown>>
}

export type ChecklistItem = EntryRow & {
  观测id: number
  登记编号: string
  原始输入: string
  规范观测时间: string
  业务日期: string | null
  日期来源: string
  业务时区: string
  观测时刻: string | null
  时刻精度: string
  未记录精确时刻: boolean
  日期口径: string
  口径说明: string
  校准日期: string
  下次校准: string
  仪器名称: string
  期限核对: string
  期限状态码: string
  可核对: boolean
  核对说明: string
  补证状态: string
  校准补证说明: string
  补证业务日期?: string | null
}

export type ReviewChecklist = {
  title: string
  business_timezone: string
  generated_at: string
  summary: Record<string, number>
  items: ChecklistItem[]
}

export async function runDateMigration(payload: {
  dry_run?: boolean
  force?: boolean
  business_timezone?: string
} = {}): Promise<MigrationReport> {
  const response = await request('/api/observation/date-migration/run', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function getDateMigrationStatus(): Promise<Record<string, unknown>> {
  const response = await request('/api/observation/date-migration/status')
  if (!response.ok) throw new Error('迁移状态读取失败')
  return await response.json()
}

export async function rollbackDateMigration(batchId: string): Promise<Record<string, unknown>> {
  const response = await request('/api/observation/date-migration/rollback', {
    method: 'POST',
    body: JSON.stringify({ batch_id: batchId }),
  })
  return await response.json()
}

export async function getReviewChecklist(): Promise<ReviewChecklist> {
  const response = await request('/api/instrument/review-checklist')
  if (!response.ok) throw new Error('校准复核清单读取失败')
  return await response.json()
}

export async function syncReviewChecklist(): Promise<{ snapshot_id: number; checklist: ReviewChecklist }> {
  const response = await request('/api/instrument/review-checklist/sync', { method: 'POST' })
  if (!response.ok) throw new Error('清单同步失败')
  return await response.json()
}

export async function supplementChecklistItem(payload: {
  observation_id: number
  evidence: string
  confirmed_business_date?: string | null
  reviewer?: string
}): Promise<ActionResult & { entry?: ChecklistItem | null }> {
  const response = await request('/api/instrument/review-checklist/supplement', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}
