<template>
  <section class="retest-board" data-testid="retest-board">
    <header class="board-head">
      <div>
        <h3>加载工况对照板</h3>
        <p class="board-desc">
          同一荷载试验的区段、加载工况与各轮挠度/残余变形并列。同一试验一次只安排一个复测工况，
          未选中的工况不得进入原单。
        </p>
      </div>
      <div class="board-controls">
        <label>
          <span>荷载试验</span>
          <select v-model="testId" data-testid="board-test" @change="reload">
            <option v-for="test in tests" :key="test.id" :value="test.id">
              {{ test['试验编号'] }} · {{ test['对应桥梁'] }} · {{ test['试验类型'] }}
            </option>
          </select>
        </label>
        <label>
          <span>区段</span>
          <select v-model="span" data-testid="board-span" @change="reload">
            <option value="">全部区段</option>
            <option v-for="item in board?.spans ?? []" :key="item" :value="item">{{ item }}</option>
          </select>
        </label>
        <label>
          <span>提交人</span>
          <input v-model="submitter" data-testid="board-submitter" />
        </label>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>

    <div v-if="board?.test" class="test-facts">
      <span>{{ board.test['试验编号'] }}</span>
      <span>{{ board.test['对应桥梁'] }}</span>
      <span>{{ board.test['试验类型'] }}</span>
      <span>原试验记录：{{ board.test['最大挠度'] }} / {{ board.test['残余变形'] }}</span>
    </div>

    <div class="table-scroll">
      <table class="data-table">
        <thead>
          <tr>
            <th>区段</th><th>加载工况</th><th>版本</th><th>轮次</th>
            <th>加载位置</th><th>最大挠度</th><th>残余变形</th>
            <th>提出人</th><th>说明</th><th>选择</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="condition in board?.conditions ?? []"
            :key="condition.工况编号"
            :data-testid="`condition-row-${condition.工况编号}`"
            :data-selected="String(condition.是否选中)"
            :class="{ 'selected-row': condition.是否选中, 'superseded-row': condition.被替代 }"
          >
            <td>{{ condition.区段 }}</td>
            <td>{{ condition.加载工况 }}</td>
            <td>{{ condition.工况版本 }}</td>
            <td>{{ condition.轮次 }}</td>
            <td>{{ condition.加载位置 }}</td>
            <td>{{ condition.最大挠度 }}</td>
            <td>{{ condition.残余变形 }}</td>
            <td>{{ condition.提出人 }}</td>
            <td class="reason">
              <span v-if="condition.被替代" class="tag warn">已被 {{ condition.工况版本 }} 更正</span>
              <span v-if="condition.是否选中" class="tag ok">已选中 {{ condition.复测单 }}</span>
              <span v-else-if="condition.不可安排原因" class="reason-text">{{ condition.不可安排原因 }}</span>
              <span v-else-if="condition.是否更正版" class="tag">更正版</span>
              <span v-else class="reason-text">未选中</span>
            </td>
            <td>
              <button
                class="link"
                type="button"
                :data-testid="`select-${condition.工况编号}`"
                :disabled="condition.被替代"
                @click="pick(condition)"
              >
                {{ condition.是否选中 ? '已选' : '选中' }}
              </button>
            </td>
          </tr>
          <tr v-if="!(board?.conditions ?? []).length">
            <td colspan="10" class="empty-state">该区段暂无加载工况</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="board-foot">
      <p class="selection">
        当前选择：<strong v-if="picked">{{ picked.区段 }} · {{ picked.加载工况 }} {{ picked.工况版本 }}（{{ picked.工况编号 }}）</strong>
        <strong v-else>尚未选定工况</strong>
      </p>
      <div class="page-actions">
        <button
          class="btn primary"
          type="button"
          data-testid="issue-retest-order"
          :disabled="!picked || issuing"
          @click="issue"
        >
          {{ issuing ? '发单中…' : '把选定区段与工况交维修编制员' }}
        </button>
        <button
          class="btn"
          type="button"
          data-testid="retry-issue"
          :disabled="!lastSelection || issuing"
          @click="retry"
        >
          重试发单
        </button>
      </div>
    </div>

    <p v-if="message" class="board-message" data-testid="retest-message">{{ message }}</p>

    <div v-if="(board?.orders ?? []).length" class="order-strip">
      <h4>本试验已下发的复测单</h4>
      <ul>
        <li v-for="order in board?.orders ?? []" :key="order.id" :data-testid="`board-order-${order.单号}`">
          <span class="tag">{{ order.状态 }}</span>
          <strong>{{ order.单号 }}</strong>
          {{ order.区段 }}{{ order.加载工况 }} {{ order.工况版本 }}
          → {{ order.加载位置 }}
          <span v-if="order.已更正" class="tag warn">已被更正，加载须重领</span>
          <span v-if="order.接收人" class="muted">接手人：{{ order.接收人 }}</span>
        </li>
      </ul>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  createRetestOrder,
  fetchRetestBoard,
  type RetestBoard,
  type RetestCondition,
} from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ tests: EntryRow[] }>()

const testId = ref<number>(props.tests[0]?.id ?? 1)
const span = ref('')
const submitter = ref('冯工')
const board = ref<RetestBoard | null>(null)
const picked = ref<RetestCondition | null>(null)
const lastSelection = ref<{ conditionId: string; span: string } | null>(null)
const message = ref('')
const errorMessage = ref('')
const issuing = ref(false)

const tests = computed(() => props.tests)

async function reload() {
  errorMessage.value = ''
  try {
    board.value = await fetchRetestBoard(Number(testId.value), span.value)
    if (!span.value && board.value?.selected_span) span.value = board.value.selected_span
    const existing = board.value?.selected_condition
    picked.value = existing
      ? (board.value?.conditions.find((item) => item.工况编号 === existing.工况编号) ?? existing)
      : null
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '对照板读取失败'
  }
}

function pick(condition: RetestCondition) {
  picked.value = condition
  message.value = ''
}

async function issue() {
  if (!picked.value) return
  issuing.value = true
  errorMessage.value = ''
  lastSelection.value = { conditionId: picked.value.工况编号, span: picked.value.区段 }
  try {
    const result = await createRetestOrder(
      Number(testId.value), picked.value.工况编号, picked.value.区段, submitter.value,
    )
    message.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '发单失败'
  } finally {
    issuing.value = false
  }
}

async function retry() {
  if (!lastSelection.value) return
  issuing.value = true
  try {
    const result = await createRetestOrder(
      Number(testId.value), lastSelection.value.conditionId,
      lastSelection.value.span, submitter.value,
    )
    message.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '发单失败'
  } finally {
    issuing.value = false
  }
}

watch(() => props.tests.length, () => {
  if (!props.tests.some((test) => test.id === testId.value) && props.tests.length) {
    testId.value = props.tests[0].id
  }
})

onMounted(reload)
</script>

<style scoped>
.retest-board { margin: 22px 0; border: 1px solid var(--border); border-radius: 10px; background: #fff; padding: 16px; }
.board-head { display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.board-head h3 { margin: 0 0 4px; }
.board-desc { color: var(--muted); font-size: 13px; margin: 0; max-width: 56em; }
.board-controls { display: flex; gap: 10px; flex-wrap: wrap; }
.board-controls label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.board-controls select, .board-controls input { font: inherit; border: 1px solid #9eafa4; border-radius: 6px; padding: 6px 8px; }
.test-facts { display: flex; gap: 14px; flex-wrap: wrap; font-size: 13px; color: var(--muted); margin: 12px 0; }
.selected-row { background: #eef4e6; }
.superseded-row { background: #fdf3e7; }
.reason { max-width: 22em; }
.reason-text { color: #8a5a16; font-size: 12px; }
.tag { display: inline-block; font-size: 11px; padding: 1px 6px; border-radius: 4px; background: #e7ece9; color: #345; margin-right: 4px; }
.tag.ok { background: #d6ecd2; color: #1d5d33; }
.tag.warn { background: #f8e2c6; color: #8a4a08; }
.board-foot { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 12px; }
.selection { font-size: 13px; margin: 0; }
.board-message { margin: 10px 0 0; font-size: 13px; color: #1d5d33; background: #f0f7ec; border-radius: 6px; padding: 8px 10px; }
.order-strip { margin-top: 14px; border-top: 1px dashed var(--border); padding-top: 10px; }
.order-strip h4 { margin: 0 0 6px; font-size: 14px; }
.order-strip ul { margin: 0; padding: 0; list-style: none; font-size: 13px; display: grid; gap: 6px; }
.muted { color: var(--muted); margin-left: 8px; }
</style>
