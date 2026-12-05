<template>
  <section class="page" data-module="dispatch_order-slips">
    <header class="page-head">
      <div>
        <h2>调度出发凭条</h2>
        <p class="page-desc">重新打开凭条可以核对每笔申请的受理号、准派确认和出发签报状态。受理号只代表已受理，拿到准派确认后才形成出勤占用。</p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="reload-slips" type="button" @click="reload">重新打开凭条</button>
      </div>
    </header>

    <p v-if="errorMessage" class="error-text" role="alert">{{ errorMessage }}</p>
    <p v-else-if="state === 'loading'" role="status">正在读取调度出发凭条…</p>

    <div v-if="state === 'ready'">
      <h3 class="section-title">班组班次出勤份额池</h3>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr><th>班组</th><th>班次</th><th>当班可出勤</th><th>已占人数</th><th>可用人数</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in quotaPool" :key="`${row.班组}-${row.班次}`" :data-testid="`quota-${row.班组}-${row.班次}`">
            <td>{{ row.班组 }}</td>
            <td>{{ row.班次 }}</td>
            <td>{{ row.当班可出勤人数 }}</td>
            <td>{{ row.已占人数 }}</td>
            <td>{{ row.可用人数 }}</td>
          </tr>
        </tbody>
      </table></div>

      <h3 class="section-title">出发凭条</h3>
      <div class="table-scroll"><table class="data-table">
        <thead>
          <tr><th>指令</th><th>原火点</th><th>班组</th><th>班次</th><th>人数</th><th>受理号</th><th>准派确认</th><th>出发签报号</th><th>当前状态</th><th>可办动作</th></tr>
        </thead>
        <tbody>
          <tr v-for="slip in slips" :key="slip.id" :data-testid="`slip-${slip.id}`">
            <td>#{{ slip.id }}</td>
            <td>{{ slip.关联火情 }}</td>
            <td>{{ slip.班组 }}</td>
            <td>{{ slip.班次 }}</td>
            <td>{{ slip.调度人数 }}</td>
            <td :data-testid="`slip-receipt-${slip.id}`">{{ slip.受理号 }}</td>
            <td :data-testid="`slip-approval-${slip.id}`">{{ slip.准派确认 }}</td>
            <td>{{ slip.出发签报号 || '—' }}</td>
            <td>{{ slip.status }}</td>
            <td class="row-actions">
              <button
                v-for="action in slip.可办动作列表"
                :key="action"
                class="link"
                type="button"
                :data-testid="`slip-action-${slip.id}-${action}`"
                @click="runAction(slip, action)"
              >{{ action }}</button>
              <span v-if="!slip.可办动作列表.length">—</span>
            </td>
          </tr>
        </tbody>
      </table></div>

      <h3 class="section-title">回执查询</h3>
      <form class="filter-bar" @submit.prevent="searchReceipt">
        <label class="filter-item">
          <span>受理号 / 准派 / 出发 / 撤回回执</span>
          <input v-model="receiptNo" data-testid="receipt-input" placeholder="粘贴任意回执号查回原申请" />
        </label>
        <button class="btn" data-testid="receipt-search" type="submit">查回答复</button>
      </form>
      <p v-if="receipt" class="receipt-answer" data-testid="receipt-answer">
        <strong>{{ receipt.kind }}</strong> · {{ receipt.message }}
      </p>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import {
  loadDepartureSlips,
  loadQuotaPool,
  lookupReceipt,
  runAction as applyAction,
} from '@/api/backend-service'
import type { DispatchQuota, DispatchSlip, ReceiptResult } from '@/api/backend-service'

const state = ref<'loading' | 'ready' | 'error'>('loading')
const errorMessage = ref('')
const quotaPool = ref<DispatchQuota[]>([])
const slips = ref<DispatchSlip[]>([])
const receiptNo = ref('')
const receipt = ref<ReceiptResult | null>(null)

async function reload() {
  state.value = 'loading'
  errorMessage.value = ''
  try {
    const [pool, items] = await Promise.all([loadQuotaPool(), loadDepartureSlips()])
    quotaPool.value = pool
    slips.value = items
    state.value = 'ready'
  } catch (error) {
    state.value = 'error'
    errorMessage.value = error instanceof Error ? error.message : '出发凭条读取失败'
  }
}

async function runAction(slip: DispatchSlip, action: string) {
  errorMessage.value = ''
  try {
    const result = await applyAction('dispatch_order', Number(slip.id), action)
    if (!result.ok) throw new Error(result.message)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function searchReceipt() {
  errorMessage.value = ''
  receipt.value = null
  try {
    receipt.value = await lookupReceipt(receiptNo.value.trim())
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '回执查询失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.section-title {
  font-size: 15px;
  font-weight: 600;
  color: #1a1a2e;
  margin: 20px 0 10px;
}
.receipt-answer {
  background: #e6f7ff;
  border: 1px solid #91d5ff;
  border-radius: 6px;
  padding: 8px 12px;
  font-size: 13px;
}
</style>
