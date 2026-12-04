<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <template v-if="isObservation">
          <button
            class="btn"
            data-testid="run-date-migration"
            type="button"
            :disabled="migrating"
            @click="runMigration"
          >
            {{ migrating ? '迁移中…' : '日期格式迁移' }}
          </button>
        </template>
        <button
          v-if="isObservation || meta.key === 'instrument'"
          class="btn"
          data-testid="review-checklist"
          type="button"
          @click="openChecklist"
        >
          仪器校准复核清单
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">
            <span v-if="column === '观测时间' && row['未记录精确时刻'] === true" class="time-cell">
              {{ row[column] ?? '—' }}
              <span class="precision-tag" title="纯日期只解释为原业务日期，未记录精确时刻">仅日期</span>
            </span>
            <template v-else>{{ row[column] ?? '—' }}</template>
          </td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              class="link"
              type="button"
              :data-testid="`detail-${row.id}`"
              @click="openDetail(row)"
            >
              详情
            </button>
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <div v-if="migrationNotice" class="notice" data-testid="migration-result" role="status">
      <span>{{ migrationNotice }}</span>
      <button
        v-if="migrationBatchId"
        class="btn ghost small"
        data-testid="rollback-migration"
        type="button"
        :disabled="rollingBack"
        @click="rollbackLastMigration"
      >
        {{ rollingBack ? '回滚中…' : `回滚批次 ${migrationBatchId.slice(-6)}` }}
      </button>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input
            v-if="isObservation && field === '观测时间'"
            v-model="createValues[field]"
            :data-testid="`create-${field}`"
            required
            type="text"
            placeholder="纯日期 2026-06-30，或带时区 2026-06-30T20:30:00Z"
          />
          <input
            v-else
            v-model="createValues[field]"
            :data-testid="`create-${field}`"
            :required="meta.fields.slice(0, 3).includes(field)"
          />
          <small v-if="isObservation && field === '观测时间'" class="field-hint">
            切换期间旧登记页的纯日期仍可提交：只解释为原业务日期，不编造精确时刻；
            带时区时间保留原输入，并按业务时区（Asia/Shanghai）核对业务日期。
          </small>
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 记录详情：原输入、解释口径、业务日期与追查链 -->
    <div v-if="detailVisible" class="modal-backdrop" data-testid="detail-modal" @click.self="closeDetail">
      <div class="modal wide" role="dialog" aria-label="记录详情">
        <h3>
          {{ meta.entity }}详情 #{{ detailRow?.id }}
          <span v-if="detailRow?.['登记编号']" class="code-tag">{{ detailRow['登记编号'] }}</span>
        </h3>
        <p v-if="detailLoading" class="muted">正在读取详情…</p>
        <p v-else-if="detailError" class="error-text">{{ detailError }}</p>
        <template v-else-if="detailRow">
          <dl class="detail-grid">
            <template v-for="field in meta.fields" :key="field">
              <dt>{{ field }}</dt>
              <dd>{{ detailRow[field] ?? '—' }}</dd>
            </template>
            <dt>当前状态</dt>
            <dd>{{ detailRow.status }}</dd>
          </dl>

          <section v-if="hasDateProvenance" class="trace-block" data-testid="date-provenance">
            <h4>日期口径与实际业务日期</h4>
            <div class="badge-row">
              <span class="badge" :class="precisionBadgeClass">{{ String(detailRow['时刻精度'] || '未解释') }}</span>
              <span class="badge muted">业务日期：{{ String(detailRow['业务日期'] ?? '无法确定') }}</span>
              <span v-if="detailRow['观测时刻']" class="badge muted">
                业务时刻：{{ detailRow['业务日期'] }} {{ detailRow['观测时刻'] }}
              </span>
              <span
                v-if="detailRow['未记录精确时刻'] === true"
                class="badge warn"
                data-testid="no-precise-time"
              >未记录精确时刻</span>
              <span v-if="detailRow['日期状态'] === '待补证'" class="badge danger">待补证</span>
              <span v-if="detailRow['日期状态'] === '补证已确认'" class="badge ok">补证已确认</span>
            </div>
            <dl class="detail-grid">
              <dt>原始输入</dt>
              <dd class="raw-input">{{ String(detailRow['原始观测时间'] ?? detailRow['观测时间'] ?? '—') }}</dd>
              <dt>解释口径</dt>
              <dd>
                {{ String(detailRow['口径说明'] || '—') }}
                <br />
                <code>{{ String(detailRow['日期口径'] || '') }}</code>
                <span class="muted"> · 业务时区 {{ String(detailRow['业务时区'] || '—') }}</span>
              </dd>
              <dt>格式版本 / 批次</dt>
              <dd>
                {{ String(detailRow['日期格式版本'] || '未迁移') }}
                <template v-if="detailRow['日期迁移批次']"> / {{ String(detailRow['日期迁移批次']) }}</template>
                <template v-if="detailRow['实时口径解释'] === true"> / 尚未迁移，当前为实时口径解释</template>
              </dd>
            </dl>

            <ol v-if="traceChain.length" class="trace-chain" data-testid="trace-chain">
              <li v-for="step in traceChain" :key="step.步骤">
                <strong>{{ step.步骤 }}</strong>
                <div class="trace-content">{{ step.内容 }}</div>
                <small class="muted">{{ step.说明 }}</small>
              </li>
            </ol>

            <div v-if="calibration" class="calib-line" data-testid="detail-calibration">
              仪器校准复核：{{ calibration.仪器名称 }} ·
              <b :class="deadlineTextClass(calibration.期限状态码)">{{ calibration.期限核对 }}</b>
              （校准 {{ calibration.校准日期 || '—' }} / 下次 {{ calibration.下次校准 || '未登记' }}）
              <div class="muted">{{ calibration.核对说明 }}</div>
            </div>
          </section>
        </template>
        <div class="page-actions modal-actions">
          <button class="btn primary" data-testid="close-detail" type="button" @click="closeDetail">关闭</button>
        </div>
      </div>
    </div>

    <!-- 仪器校准复核清单：迁移结果同步用于核对期限与补证 -->
    <div v-if="checklistVisible" class="modal-backdrop" data-testid="checklist-modal" @click.self="closeChecklist">
      <div class="modal wide checklist-modal" role="dialog" aria-label="仪器校准复核清单">
        <h3>仪器校准复核清单</h3>
        <p class="muted checklist-meta">
          业务时区 {{ checklist?.business_timezone || 'Asia/Shanghai' }} · 生成于 {{ checklist?.generated_at || '—' }}
        </p>
        <div class="stat-row compact">
          <article v-for="chip in checklistChips" :key="chip.label" class="stat-card">
            <span class="stat-label">{{ chip.label }}</span>
            <strong class="stat-value">{{ chip.value }}</strong>
          </article>
        </div>
        <p v-if="checklistLoading" class="muted">正在生成清单…</p>
        <p v-else-if="checklistMessage && !checklist" class="error-text">{{ checklistMessage }}</p>
        <div class="table-scroll checklist-scroll">
          <table class="data-table checklist-table">
            <thead>
              <tr>
                <th>登记</th>
                <th>原始输入</th>
                <th>业务日期</th>
                <th>时刻精度</th>
                <th>仪器 / 校准期限</th>
                <th>期限核对</th>
                <th>补证</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in checklist?.items ?? []"
                :key="item.观测id"
                :data-testid="`checklist-row-${item.观测id}`"
                :data-status="item.期限状态码"
              >
                <td>{{ item.登记编号 }}<br /><small class="muted">#{{ item.观测id }}</small></td>
                <td class="raw-input">{{ item.原始输入 }}</td>
                <td>
                  {{ item.业务日期 ?? '—' }}
                  <br /><small class="muted">{{ item.日期来源 }}</small>
                  <br v-if="item.未记录精确时刻" />
                  <small v-if="item.未记录精确时刻" class="warn-text">未记精确时刻</small>
                </td>
                <td>{{ item.时刻精度 }}</td>
                <td>
                  {{ item.仪器名称 }}
                  <br /><small class="muted">校准 {{ item.校准日期 || '—' }} · 下次 {{ item.下次校准 || '—' }}</small>
                </td>
                <td>
                  <span class="badge" :class="deadlineBadgeClass(item.期限状态码)">{{ item.期限核对 }}</span>
                  <small class="muted checklist-note">{{ item.核对说明 }}</small>
                </td>
                <td class="supplement-cell">
                  <span :class="item.补证状态 === '已补证' ? 'ok-text' : 'warn-text'">{{ item.补证状态 }}</span>
                  <div v-if="item.补证状态 !== '已补证'" class="supplement-form">
                    <input
                      v-model="supplementDrafts[item.观测id]"
                      :data-testid="`supplement-evidence-${item.观测id}`"
                      placeholder="补证依据 / 原始凭证说明"
                    />
                    <input
                      v-model="supplementDates[item.观测id]"
                      :data-testid="`supplement-date-${item.观测id}`"
                      type="date"
                    />
                    <button
                      class="btn primary small"
                      :data-testid="`supplement-submit-${item.观测id}`"
                      type="button"
                      :disabled="supplementingId === item.观测id"
                      @click="submitSupplement(item)"
                    >补证</button>
                  </div>
                  <div v-else class="supplement-done">
                    <small>{{ item.校准补证说明 || '已补证' }}</small>
                    <br v-if="item.补证业务日期" />
                    <small v-if="item.补证业务日期" class="ok-text">确认业务日期 {{ item.补证业务日期 }}</small>
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p v-if="checklistMessage" class="notice-inline" data-testid="checklist-message">{{ checklistMessage }}</p>
        <div class="page-actions modal-actions">
          <button
            class="btn"
            data-testid="sync-checklist"
            type="button"
            :disabled="checklistLoading"
            @click="syncChecklist"
          >同步清单快照</button>
          <button class="btn primary" data-testid="close-checklist" type="button" @click="closeChecklist">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  getEntry,
  getReviewChecklist,
  listEntries,
  moduleMeta,
  rollbackDateMigration,
  runAction as applyAction,
  runDateMigration,
  supplementChecklistItem,
  syncReviewChecklist,
} from '@/api/backend-service'
import type { ChecklistItem, ReviewChecklist } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

type TraceStep = { 步骤: string; 内容: string; 说明: string }

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const isObservation = computed(() => meta.key === 'observation')
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === (meta.statuses.includes('已确认') ? '已确认' : meta.statuses[meta.statuses.length - 1])).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    const result = await applyAction(meta.key, Number(row.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

let requestNumber = 0
async function reload() {
  const current = ++requestNumber
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    if (current !== requestNumber) return
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

// ---- 记录详情与追查链 ----
const detailVisible = ref(false)
const detailLoading = ref(false)
const detailError = ref('')
const detailRow = ref<EntryRow | null>(null)
const traceChain = computed<TraceStep[]>(
  () => (detailRow.value?.['追溯链'] as TraceStep[] | undefined) ?? [],
)
const calibration = computed<ChecklistItem | null>(
  () => (detailRow.value?.['校准复核'] as ChecklistItem | null | undefined) ?? null,
)
const hasDateProvenance = computed(
  () => !!detailRow.value && ('业务日期' in detailRow.value || '日期格式版本' in detailRow.value),
)
const precisionBadgeClass = computed(() => {
  const code = String(detailRow.value?.['时刻精度码'] ?? '')
  if (code === 'day') return 'badge-blue'
  if (code === 'datetime') return 'badge-green'
  return 'badge-danger'
})

async function openDetail(row: EntryRow) {
  detailVisible.value = true
  detailLoading.value = true
  detailError.value = ''
  detailRow.value = row
  try {
    detailRow.value = await getEntry(meta.key, Number(row.id))
  } catch (error) {
    detailError.value = error instanceof Error ? error.message : '详情读取失败'
  } finally {
    detailLoading.value = false
  }
}

function closeDetail() {
  detailVisible.value = false
}

function deadlineBadgeClass(code: string): string {
  const map: Record<string, string> = {
    ok: 'badge-green',
    due_soon: 'badge-warn',
    overdue: 'badge-danger',
    unparseable: 'badge-danger',
    unlinked: 'badge-muted',
    no_deadline: 'badge-muted',
  }
  return map[code] ?? 'badge-muted'
}

function deadlineTextClass(code: string): string {
  return deadlineBadgeClass(code)
}

// ---- 日期迁移 ----
const migrating = ref(false)
const rollingBack = ref(false)
const migrationNotice = ref('')
const migrationBatchId = ref('')

async function runMigration() {
  migrating.value = true
  migrationNotice.value = ''
  try {
    const report = await runDateMigration({})
    migrationBatchId.value = report.batch_id
    migrationNotice.value = report.message || `迁移完成：${JSON.stringify(report.counts)}`
    await reload()
    if (checklistVisible.value) await loadChecklist()
  } catch (error) {
    migrationNotice.value = error instanceof Error ? error.message : '日期迁移失败'
  } finally {
    migrating.value = false
  }
}

async function rollbackLastMigration() {
  if (!migrationBatchId.value) return
  rollingBack.value = true
  try {
    const result = (await rollbackDateMigration(migrationBatchId.value)) as { ok?: boolean; message?: string }
    migrationNotice.value = result.message || '回滚完成'
    migrationBatchId.value = ''
    await reload()
    if (checklistVisible.value) await loadChecklist()
  } catch (error) {
    migrationNotice.value = error instanceof Error ? error.message : '回滚失败'
  } finally {
    rollingBack.value = false
  }
}

// ---- 仪器校准复核清单 ----
const checklistVisible = ref(false)
const checklistLoading = ref(false)
const checklist = ref<ReviewChecklist | null>(null)
const checklistMessage = ref('')
const supplementDrafts = ref<Record<number, string>>({})
const supplementDates = ref<Record<number, string>>({})
const supplementingId = ref<number | null>(null)

const checklistChips = computed(() => {
  const summary = checklist.value?.summary ?? {}
  return [
    { label: '清单总数', value: summary.total ?? 0 },
    { label: '可核对日期', value: summary.verifiable ?? 0 },
    { label: '待补证', value: summary.pending_evidence ?? 0 },
    { label: '校准超期', value: summary.overdue ?? 0 },
    { label: '临近到期', value: summary.due_soon ?? 0 },
    { label: '已补证', value: summary.supplemented ?? 0 },
  ]
})

async function openChecklist() {
  checklistVisible.value = true
  await loadChecklist()
}

async function loadChecklist() {
  checklistLoading.value = true
  checklistMessage.value = ''
  try {
    checklist.value = await getReviewChecklist()
  } catch (error) {
    checklistMessage.value = error instanceof Error ? error.message : '校准复核清单读取失败'
  } finally {
    checklistLoading.value = false
  }
}

function closeChecklist() {
  checklistVisible.value = false
}

async function syncChecklist() {
  checklistLoading.value = true
  checklistMessage.value = ''
  try {
    const result = await syncReviewChecklist()
    checklist.value = result.checklist
    checklistMessage.value = `清单快照已同步（#${result.snapshot_id}）`
  } catch (error) {
    checklistMessage.value = error instanceof Error ? error.message : '清单同步失败'
  } finally {
    checklistLoading.value = false
  }
}

async function submitSupplement(item: ChecklistItem) {
  const evidence = (supplementDrafts.value[item.观测id] ?? '').trim()
  const confirmedDate = supplementDates.value[item.观测id] || null
  if (!evidence && !confirmedDate) {
    checklistMessage.value = '请填写补证依据，或选择经凭证确认的业务日期'
    return
  }
  supplementingId.value = item.观测id
  checklistMessage.value = ''
  try {
    const result = await supplementChecklistItem({
      observation_id: item.观测id,
      evidence,
      confirmed_business_date: confirmedDate,
      reviewer: '校准复核员',
    })
    if (!result.ok) throw new Error(result.message)
    supplementDrafts.value[item.观测id] = ''
    supplementDates.value[item.观测id] = ''
    checklistMessage.value = result.message || '补证已登记'
    await loadChecklist()
    await reload()
  } catch (error) {
    checklistMessage.value = error instanceof Error ? error.message : '补证失败'
  } finally {
    supplementingId.value = null
  }
}

onMounted(reload)
</script>

<style scoped>
.page-actions { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.small { min-height: 32px; padding: 4px 10px; font-size: 12px; }
.field-hint { display: block; margin-top: 4px; color: var(--muted); font-size: 12px; line-height: 1.5; }
.notice {
  display: flex; align-items: center; justify-content: space-between; gap: 12px;
  background: #eef6ff; border: 1px solid #b9d6f7; color: #174a7c;
  border-radius: 8px; padding: 10px 14px; margin: 12px 0; font-size: 13px;
}
.notice-inline { color: #174a7c; font-size: 13px; margin: 10px 0 0; }
.muted { color: var(--muted); font-size: 12px; }
.code-tag {
  margin-left: 8px; font-size: 12px; font-weight: 600; color: #163e32;
  background: #dce9cc; border-radius: 999px; padding: 2px 10px; vertical-align: middle;
}
.time-cell { display: inline-flex; align-items: center; gap: 6px; }
.precision-tag {
  font-size: 11px; color: #8a5a00; background: #fdf0d5; border: 1px solid #e6c879;
  border-radius: 999px; padding: 0 7px; white-space: nowrap;
}
.modal.wide { width: min(1040px, 100%); }
.modal-actions { margin-top: 16px; justify-content: flex-end; }
.detail-grid {
  display: grid; grid-template-columns: 130px 1fr; gap: 6px 14px;
  margin: 12px 0; font-size: 13px;
}
.detail-grid dt { color: var(--muted); }
.detail-grid dd { margin: 0; word-break: break-word; }
.raw-input { font-family: "IBM Plex Mono", ui-monospace, monospace; font-size: 12px; word-break: break-all; }
.trace-block {
  border: 1px solid var(--border); border-radius: 10px; padding: 14px;
  background: #fafcf9; margin-top: 8px;
}
.trace-block h4 { margin: 0 0 10px; font-size: 15px; color: #163e32; }
.badge-row { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
.badge {
  display: inline-block; border-radius: 999px; padding: 3px 10px; font-size: 12px;
  border: 1px solid transparent; white-space: nowrap;
}
.badge-blue { background: #e8f1fe; color: #174a7c; border-color: #b9d6f7; }
.badge-green { background: #e7f4e4; color: #235c20; border-color: #bfe0b8; }
.badge-ok { background: #e7f4e4; color: #235c20; border-color: #bfe0b8; }
.badge-warn { background: #fdf0d5; color: #8a5a00; border-color: #e6c879; }
.badge-danger { background: #fdecec; color: #b42318; border-color: #f3c2bd; }
.badge-muted { background: #eef1f4; color: #50665e; border-color: #d8dee6; }
.ok-text { color: #235c20; font-weight: 600; font-size: 12px; }
.warn-text { color: #8a5a00; font-weight: 600; font-size: 12px; }
.trace-chain { list-style: none; margin: 12px 0 0; padding: 0; counter-reset: step; }
.trace-chain li {
  position: relative; padding: 8px 10px 8px 12px; margin-bottom: 6px;
  border-left: 3px solid #708c70; background: #fff; border-radius: 0 8px 8px 0;
}
.trace-chain li strong { display: block; font-size: 12px; color: #344e40; }
.trace-content { font-size: 13px; margin: 2px 0; word-break: break-word; }
.calib-line {
  margin-top: 10px; padding: 10px 12px; border-radius: 8px;
  background: #eef6ff; border: 1px solid #b9d6f7; font-size: 13px; color: #174a7c;
}
.stat-row.compact { grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); margin-bottom: 10px; }
.stat-row.compact .stat-card { padding: 8px 10px; border-top-width: 2px; }
.stat-row.compact .stat-value { font-size: 18px; }
.checklist-meta { margin: 2px 0 10px; }
.checklist-scroll { max-height: 52vh; }
.checklist-table { min-width: 900px; }
.checklist-table th, .checklist-table td { vertical-align: top; }
.checklist-note { display: block; margin-top: 4px; line-height: 1.5; }
.supplement-cell { min-width: 210px; }
.supplement-form { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; }
.supplement-form input {
  font: inherit; font-size: 12px; border: 1px solid #9eafa4; border-radius: 6px; padding: 6px 8px; width: 100%;
}
.supplement-done { margin-top: 6px; line-height: 1.5; }
@media (max-width: 720px) {
  .detail-grid { grid-template-columns: 1fr; gap: 2px; }
  .detail-grid dt { margin-top: 8px; }
  .checklist-table { min-width: 760px; }
}
</style>
