<template>
  <section class="retest-todo" data-testid="retest-todo">
    <header class="todo-head">
      <div>
        <h3>维修待办 · 补测复测</h3>
        <p class="todo-desc">
          已接手的复测单仍会保留未领取范围。更正版只更正实际加载的归属：
          原接手人继续负责不加载的杆件定位，挠度与残余变形按更正后的加载条件重领。
        </p>
      </div>
      <label class="todo-filter">
        <span>桥梁</span>
        <select v-model="bridge" data-testid="todo-bridge" @change="reload">
          <option value="">全部桥梁</option>
          <option v-for="item in bridges" :key="item" :value="item">{{ item }}</option>
        </select>
      </label>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-if="message" class="todo-message" data-testid="todo-message">{{ message }}</p>

    <article
      v-for="order in todo?.orders ?? []"
      :key="order.id"
      class="order-card"
      :data-testid="`todo-order-${order.单号}`"
    >
      <div class="card-head">
        <div>
          <span class="tag">{{ order.状态 }}</span>
          <strong>{{ order.单号 }}</strong>
          <span class="muted">{{ order.对应试验 }} · {{ order.对应桥梁 }}</span>
        </div>
        <span class="muted" v-if="order.接收人">接手人：{{ order.接收人 }}</span>
      </div>

      <dl class="card-grid">
        <div><dt>补测范围</dt><dd>{{ order.区段 }} · {{ order.加载工况 }} {{ order.工况版本 }}</dd></div>
        <div><dt>加载位置</dt><dd>{{ order.加载位置 }}</dd></div>
        <div><dt>提出轮次</dt><dd>{{ order.提出轮次 }}</dd></div>
        <div><dt>依据</dt><dd>挠度 {{ order.最大挠度 }} / 残余变形 {{ order.残余变形 }}</dd></div>
        <div><dt>未领取范围</dt><dd>{{ order.未领取范围.join('、') || '无' }}</dd></div>
        <div v-if="order.关联方案"><dt>已纳入方案</dt><dd>{{ order.关联方案 }}</dd></div>
      </dl>

      <div v-if="order.已更正" class="handover" :data-testid="`handover-${order.单号}`">
        <p class="handover-title">更正版交接</p>
        <p>{{ order.交接说明 }}</p>
        <div class="handover-cols">
          <div>
            <span class="tag ok">仍由接手人负责</span>
            <ul>
              <li v-for="item in order.仍由接手人负责" :key="item">{{ item }}</li>
            </ul>
          </div>
          <div>
            <span class="tag warn">需按更正工况重领</span>
            <ul>
              <li v-for="item in order.需按更正工况重领" :key="item">{{ item }}</li>
            </ul>
            <p class="next-load">下一次加载归属：{{ order.下一次加载归属 }}</p>
          </div>
        </div>
        <p v-if="order.冲突提示" class="conflict" :data-testid="`conflict-${order.单号}`">
          {{ order.冲突提示 }}
        </p>
      </div>

      <div class="card-actions">
        <button
          v-for="action in order.可执行动作"
          :key="action"
          class="btn"
          type="button"
          :data-testid="`todo-action-${order.单号}-${action}`"
          @click="run(order, action)"
        >
          {{ action }}
        </button>
        <button
          v-if="!order.纳入范围"
          class="link"
          type="button"
          :data-testid="`include-${order.单号}`"
          @click="include(order)"
        >
          作为维修方案的补测范围
        </button>
      </div>
    </article>

    <p v-if="todo && !todo.orders.length" class="empty-state" data-testid="todo-empty">
      维修待办暂无未领取的补测范围
    </p>

    <details v-if="(todo?.claimed ?? []).length" class="claimed">
      <summary>已领取且无剩余范围（{{ todo?.claimed.length }}）</summary>
      <ul>
        <li v-for="order in todo?.claimed ?? []" :key="order.id">
          {{ order.单号 }} · {{ order.区段 }}{{ order.加载工况 }} {{ order.工况版本 }} · {{ order.状态 }}
        </li>
      </ul>
    </details>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  fetchRetestTodo,
  runRetestAction,
  type RetestOrder,
} from '@/api/backend-service'

const props = defineProps<{
  bridges?: string[]
  planNo?: string
}>()

const bridge = ref('')
const todo = ref<{
  orders: RetestOrder[]
  claimed: RetestOrder[]
  pending_count: number
  total: number
  message: string
} | null>(null)
const message = ref('')
const errorMessage = ref('')

async function reload() {
  errorMessage.value = ''
  try {
    const params: { bridge?: string; plan_no?: string } = {}
    if (bridge.value) params.bridge = bridge.value
    if (props.planNo) params.plan_no = props.planNo
    todo.value = await fetchRetestTodo(params)
    message.value = todo.value.message
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '维修待办读取失败'
  }
}

async function run(order: RetestOrder, action: string) {
  errorMessage.value = ''
  const payload: { receiver?: string; plan_no?: string } = {}
  if (!order.接收人 && action === '领取复测单') payload.receiver = '维修编制员'
  if (props.planNo) payload.plan_no = props.planNo
  try {
    const result = await runRetestAction(order.id, action, payload)
    message.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function include(order: RetestOrder) {
  const planNo = props.planNo || window.prompt('输入维修方案编号，例如 REPA-002') || ''
  if (!planNo) return
  try {
    const result = await runRetestAction(order.id, '纳入补测范围', { plan_no: planNo })
    message.value = result.message
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '纳入补测范围失败'
  }
}

onMounted(reload)
defineExpose({ reload })
</script>

<style scoped>
.retest-todo { margin: 22px 0; border: 1px solid var(--border); border-radius: 10px; background: #fff; padding: 16px; }
.todo-head { display: flex; justify-content: space-between; gap: 16px; flex-wrap: wrap; }
.todo-head h3 { margin: 0 0 4px; }
.todo-desc { color: var(--muted); font-size: 13px; margin: 0; max-width: 60em; }
.todo-filter { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.todo-filter select { font: inherit; border: 1px solid #9eafa4; border-radius: 6px; padding: 6px 8px; }
.todo-message { font-size: 13px; color: #1d5d33; background: #f0f7ec; border-radius: 6px; padding: 8px 10px; }
.order-card { border: 1px solid var(--border); border-radius: 8px; padding: 12px; margin-top: 12px; }
.card-head { display: flex; justify-content: space-between; gap: 10px; flex-wrap: wrap; font-size: 14px; }
.card-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 6px 14px; margin: 10px 0; }
.card-grid dt { font-size: 12px; color: var(--muted); }
.card-grid dd { margin: 2px 0 0; font-size: 13px; }
.handover { background: #fbf7ef; border: 1px dashed #d9b98a; border-radius: 8px; padding: 10px 12px; font-size: 13px; }
.handover-title { font-weight: 700; margin: 0 0 4px; }
.handover-cols { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }
.handover-cols ul { margin: 4px 0 0; padding-left: 18px; }
.next-load { margin: 6px 0 0; font-size: 12px; }
.conflict { margin: 8px 0 0; color: #8a4a08; font-size: 12px; }
.card-actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; align-items: center; }
.tag { display: inline-block; font-size: 11px; padding: 1px 6px; border-radius: 4px; background: #e7ece9; color: #345; margin-right: 4px; }
.tag.ok { background: #d6ecd2; color: #1d5d33; }
.tag.warn { background: #f8e2c6; color: #8a4a08; }
.muted { color: var(--muted); margin-left: 6px; }
.claimed { margin-top: 14px; font-size: 13px; color: var(--muted); }
.claimed ul { margin: 6px 0 0; padding-left: 18px; }
</style>
