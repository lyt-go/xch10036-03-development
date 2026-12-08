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

export async function fetchCrossRefs(module: string, entryId: number): Promise<{
  entry: Record<string, unknown>
  refs: { outgoing: Array<{ module: string; id: number; ref_type: string; summary: string | null }>; incoming: Array<{ module: string; id: number; ref_type: string; summary: string | null }> }
  total_outgoing: number
  total_incoming: number
}> {
  const response = await request(`/api/cross/refs/${module}/${entryId}`)
  if (!response.ok) throw new Error('关联信息读取失败')
  return await response.json()
}

export async function fetchBridgeRelations(bridgeName: string): Promise<{
  bridge: Record<string, unknown>
  related: Record<string, Array<Record<string, unknown>>>
  total_links: number
}> {
  const response = await request(`/api/cross/bridge/${encodeURIComponent(bridgeName)}/relations`)
  if (!response.ok) throw new Error('桥梁关联信息读取失败')
  return await response.json()
}

export async function fetchSensorDataChain(sensorNo: string): Promise<{
  sensor: Record<string, unknown>
  data_links: Record<string, Array<Record<string, unknown>>>
  total_data_count: number
}> {
  const response = await request(`/api/cross/sensor/${encodeURIComponent(sensorNo)}/data`)
  if (!response.ok) throw new Error('传感器关联数据读取失败')
  return await response.json()
}

// ===== 荷载试验复测：对照板、复测单、维修待办 =====

export type RetestCondition = {
  id: number
  工况编号: string
  试验记录ID: number
  对应桥梁: string
  区段: string
  加载工况: string
  加载位置: string
  工况版本: string
  版本序号: number
  轮次: string
  最大挠度: string
  残余变形: string
  更正说明: string
  替代工况: string
  提出人: string
  记录日期: string
  是否当前: boolean
  被替代: boolean
  是否选中: boolean
  复测单: string | null
  复测单状态: string | null
  是否更正版: boolean
  可发单: boolean
  不可安排原因: string
}

export type RetestScope = {
  工况沿革: Array<Record<string, unknown>>
  本单提出轮次: string
  本单最大挠度: string
  本单残余变形: string
  同试验未选中工况: Array<Record<string, unknown>>
  说明: string
}

export type RetestOrder = {
  id: number
  单号: string
  状态: string
  对应试验: string
  试验记录ID: number
  对应桥梁: string
  区段: string
  加载工况: string
  加载位置: string
  工况编号: string
  工况版本: string
  提出轮次: string
  最大挠度: string
  残余变形: string
  提交人: string
  接收人: string
  领工时间: string
  定位验收时间: string
  定位结论: string
  加载安排: string
  重领单号: string
  原单号: string
  是否重领单: boolean
  重领检查: string[]
  关联方案: string
  纳入范围: boolean
  已更正: boolean
  可执行动作: string[]
  承接范围: string[]
  未领取范围: string[]
  仍由接手人负责: string[]
  需按更正工况重领: string[]
  下一次加载归属: string
  交接说明: string
  冲突提示: string
  原定位可先结: boolean
  更正后工况: RetestCondition | null
  提出依据: RetestScope
}

export type RetestBoard = {
  ok: boolean
  message: string
  test: Record<string, unknown> | null
  spans: string[]
  conditions: RetestCondition[]
  orders: RetestOrder[]
  selected_condition: RetestCondition | null
  selected_span: string | null
  unselected_conditions: string[]
  rule: string
}

export async function fetchRetestBoard(testId: number, span?: string, selected?: string): Promise<RetestBoard> {
  const query = new URLSearchParams({ test_id: String(testId) })
  if (span) query.set('span', span)
  if (selected) query.set('selected', selected)
  const response = await request(`/api/retest/board?${query}`)
  if (!response.ok) throw new Error('加载工况对照板读取失败')
  return await response.json()
}

export async function createRetestOrder(
  testId: number, conditionId: string, span: string, submitter = '试验员',
): Promise<{ ok: boolean; duplicate?: boolean; message: string; order: RetestOrder | null }> {
  const response = await request('/api/retest/orders', {
    method: 'POST',
    body: JSON.stringify({ test_id: testId, condition_id: conditionId, span, submitter }),
  })
  return await response.json()
}

export async function runRetestAction(
  orderId: number, action: string,
  payload: { receiver?: string; plan_no?: string; remark?: string } = {},
): Promise<{ ok: boolean; message: string; order: RetestOrder | null }> {
  const response = await request(`/api/retest/orders/${orderId}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, ...payload }),
  })
  return await response.json()
}

export async function fetchRetestTodo(params: { bridge?: string; plan_no?: string } = {}): Promise<{
  ok: boolean
  orders: RetestOrder[]
  claimed: RetestOrder[]
  pending_count: number
  total: number
  message: string
}> {
  const query = new URLSearchParams()
  if (params.bridge) query.set('bridge', params.bridge)
  if (params.plan_no) query.set('plan_no', params.plan_no)
  const response = await request(`/api/retest/todo?${query}`)
  if (!response.ok) throw new Error('维修待办读取失败')
  return await response.json()
}

export async function fetchRepairPanel(planRef: string): Promise<{
  ok: boolean
  plan: Record<string, unknown> | null
  orders: RetestOrder[]
  todo: { orders: RetestOrder[]; pending_count: number; message: string }
  message: string
}> {
  const response = await request(`/api/retest/plans/${encodeURIComponent(planRef)}/panel`)
  if (!response.ok) throw new Error('维修方案复测联动读取失败')
  return await response.json()
}
