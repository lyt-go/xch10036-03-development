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
          <th>关联</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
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
          <td>
            <button
              class="link"
              type="button"
              :data-testid="`cross-ref-${row.id}`"
              @click="toggleRefs(row)"
            >
              {{ expandedRow === row.id ? '收起' : '查看关联' }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 3" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table></div>

    <!-- 跨模块关联面板 -->
    <div v-if="expandedRow && crossRefs" class="cross-ref-panel" data-testid="cross-ref-panel">
      <h4>关联信息 - {{ crossRefs.entry?.status || '未知' }}</h4>
      <div v-if="crossRefs.total_outgoing === 0 && crossRefs.total_incoming === 0" class="cross-empty">
        暂无跨模块关联
      </div>
      <div v-if="crossRefs.total_outgoing > 0" class="cross-section">
        <h5>出向关联 ({{ crossRefs.total_outgoing }})</h5>
        <ul>
          <li v-for="ref in crossRefs.refs?.outgoing" :key="`out-${ref.module}-${ref.id}`" class="cross-item out">
            <span class="cross-type">{{ ref.ref_type }}</span>
            <span class="cross-module">{{ ref.module }}</span>
            <span class="cross-summary">{{ ref.summary || `#${ref.id}` }}</span>
          </li>
        </ul>
      </div>
      <div v-if="crossRefs.total_incoming > 0" class="cross-section">
        <h5>入向关联 ({{ crossRefs.total_incoming }})</h5>
        <ul>
          <li v-for="ref in crossRefs.refs?.incoming" :key="`in-${ref.module}-${ref.id}`" class="cross-item in">
            <span class="cross-type">{{ ref.ref_type }}</span>
            <span class="cross-module">{{ ref.module }}</span>
            <span class="cross-summary">{{ ref.summary || `#${ref.id}` }}</span>
          </li>
        </ul>
      </div>
    </div>

    <RetestBoard v-if="meta.key === 'load_test'" :tests="rows" />
    <RetestTodo
      v-if="meta.key === 'repair_plan'"
      ref="todoRef"
      :bridges="repairBridges"
    />

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" :required="meta.fields.slice(0, 3).includes(field)" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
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
  listEntries,
  moduleMeta,
  runAction as applyAction,
  fetchCrossRefs,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'
import RetestBoard from '@/components/RetestBoard.vue'
import RetestTodo from '@/components/RetestTodo.vue'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const todoRef = ref<InstanceType<typeof RetestTodo> | null>(null)
const repairBridges = ref<string[]>([])

const expandedRow = ref<number | null>(null)
const crossRefs = ref<{
  entry: Record<string, unknown>
  refs: { outgoing: Array<{ module: string; id: number; ref_type: string; summary: string | null }>; incoming: Array<{ module: string; id: number; ref_type: string; summary: string | null }> }
  total_outgoing: number
  total_incoming: number
} | null>(null)

async function toggleRefs(row: EntryRow) {
  if (expandedRow.value === row.id) {
    expandedRow.value = null
    crossRefs.value = null
    return
  }
  expandedRow.value = Number(row.id)
  crossRefs.value = null
  try {
    crossRefs.value = await fetchCrossRefs(meta.key, Number(row.id))
  } catch (e) {
    errorMessage.value = e instanceof Error ? e.message : '关联信息加载失败'
  }
}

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
    if (meta.key === 'repair_plan') todoRef.value?.reload()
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
    if (meta.key === 'repair_plan') void loadRepairBridges()
  } catch (error) {
    if (current === requestNumber) errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

async function loadRepairBridges() {
  const bridges = await listEntries('bridge_register')
  repairBridges.value = bridges.items.map((row) => String(row['桥梁名称'] ?? '')).filter(Boolean)
}

onMounted(reload)
</script>

<style scoped>
.cross-ref-panel {
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  padding: 16px;
  margin: 16px 0;
}
.cross-ref-panel h4 {
  margin: 0 0 12px;
  font-size: 15px;
  color: #1e293b;
}
.cross-ref-panel h5 {
  margin: 8px 0 4px;
  font-size: 13px;
  color: #64748b;
}
.cross-empty {
  color: #94a3b8;
  font-size: 13px;
  padding: 8px 0;
}
.cross-section ul {
  list-style: none;
  padding: 0;
  margin: 0;
}
.cross-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 8px;
  font-size: 13px;
  border-radius: 4px;
}
.cross-item.out {
  background: #eff6ff;
  color: #1d4ed8;
}
.cross-item.in {
  background: #f0fdf4;
  color: #15803d;
}
.cross-type {
  font-size: 11px;
  padding: 1px 6px;
  background: rgba(0,0,0,0.06);
  border-radius: 3px;
  white-space: nowrap;
}
.cross-module {
  font-weight: 600;
  white-space: nowrap;
}
.cross-summary {
  color: #475569;
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>