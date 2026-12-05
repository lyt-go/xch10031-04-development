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

export type DispatchQuota = {
  班组: string
  班次: string
  当班可出勤人数: string
  已占人数: string
  可用人数: string
  值班日期?: string
}

export type DispatchSlip = EntryRow & {
  受理号: string
  准派确认: string
  准派回执?: string
  出发签报号: string
  份额状态: string
  可办动作: string
  可办动作列表: string[]
}

export type ReceiptResult = {
  receipt_no: string
  kind: string
  ok: boolean
  message: string
  entry: DispatchSlip
}

export async function loadQuotaPool(): Promise<DispatchQuota[]> {
  const response = await request('/api/dispatch_order/quota')
  if (!response.ok) throw new Error('出勤份额池读取失败')
  return (await response.json()).items as DispatchQuota[]
}

export async function loadDepartureSlips(): Promise<DispatchSlip[]> {
  const response = await request('/api/dispatch_order/slips')
  if (!response.ok) throw new Error('调度出发凭条读取失败')
  return (await response.json()).items as DispatchSlip[]
}

export async function lookupReceipt(receiptNo: string): Promise<ReceiptResult> {
  const response = await request(`/api/dispatch_order/receipts/${encodeURIComponent(receiptNo)}`)
  if (!response.ok) throw new Error(`回执 ${receiptNo} 不存在，无法查回原申请`)
  return (await response.json()) as ReceiptResult
}
