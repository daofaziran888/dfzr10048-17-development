<template>
  <section class="tc-panel" data-testid="align-claim-panel">
    <header class="tc-panel-head">
      <h3>从外部时码批次领取分段</h3>
      <p class="page-desc">
        仅展示已确认且节目区间有效的分段；越过片尾或负偏移出界的区间不会出现在这里。
      </p>
    </header>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="create-field">
        <span>供应方（留空取全部）</span>
        <input v-model="supplierFilter" data-testid="claim-supplier" placeholder="如 供应方甲" />
      </label>
      <button class="btn primary" data-testid="claim-reload" type="submit" :disabled="loading">
        {{ loading ? '领取中…' : '领取可用分段' }}
      </button>
    </form>

    <div v-if="message" class="tc-message" :class="messageKind" data-testid="claim-message">
      {{ message }}
    </div>

    <table class="data-table">
      <thead>
        <tr>
          <th>供应方</th>
          <th>分段编号</th>
          <th>采用批次</th>
          <th>节目起始</th>
          <th>节目结束</th>
          <th>对齐状态</th>
          <th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in items" :key="`${item.供应商}-${item.分段编号}`" :data-testid="`claim-row-${item.分段编号}`">
          <td>{{ item.供应商 }}</td>
          <td>{{ item.分段编号 }}</td>
          <td>{{ item.批次编号 }}</td>
          <td>{{ item.节目起始时码 }}（{{ item.节目起始秒 }}s）</td>
          <td>{{ item.节目结束时码 }}（{{ item.节目结束秒 }}s）</td>
          <td>{{ item.已对齐 ? '已对齐' : '待对齐' }}</td>
          <td>
            <button
              class="link"
              type="button"
              :data-testid="`align-request-${item.分段编号}`"
              :disabled="busyKey === `${item.供应商}-${item.分段编号}`"
              @click="onRequest(item)"
            >
              提交对齐请求
            </button>
          </td>
        </tr>
        <tr v-if="!items.length">
          <td colspan="7" class="empty-state">暂无可领取分段，请先在语音分段页确认外部时码导入</td>
        </tr>
      </tbody>
    </table>

    <div v-if="decision" class="tc-preview" data-testid="align-decision">
      <h4>本次对齐请求结论</h4>
      <dl class="dag-detail">
        <dt>采用批次</dt><dd>{{ decision.采用批次编号 }}</dd>
        <dt>分段编号</dt><dd>{{ decision.分段编号 }}</dd>
        <dt>节目区间</dt>
        <dd>{{ decision.节目起始毫秒 }}ms - {{ decision.节目结束毫秒 }}ms</dd>
        <dt>对齐条目</dt>
        <dd>{{ decision.对齐编号 }}（{{ decision.新建对齐条目 ? '新建' : '沿用既有对齐' }}）</dd>
        <dt>批次首段</dt><dd>{{ decision.首段编号 }}</dd>
        <dt>首段是否需要重审</dt>
        <dd :class="decision.首段是否需要重审 ? 'tc-bad' : 'tc-ok'">
          {{ decision.首段是否需要重审 ? '需要重审' : '无需重审' }}
        </dd>
      </dl>
    </div>
  </section>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'

import { claimSegments, requestAlignment } from '@/api/timecode-import'
import type { AlignmentDecision, ClaimableSegment } from '@/data/types'

const emit = defineEmits<{ (event: 'aligned'): void }>()

const items = ref<ClaimableSegment[]>([])
const supplierFilter = ref('')
const loading = ref(false)
const busyKey = ref('')
const message = ref('')
const messageKind = ref('tc-ok')
const decision = ref<AlignmentDecision | null>(null)

function notify(text: string, ok = true) {
  message.value = text
  messageKind.value = ok ? 'tc-ok' : 'tc-bad'
}

async function reload() {
  loading.value = true
  message.value = ''
  try {
    items.value = await claimSegments(supplierFilter.value.trim() || undefined)
  } catch (error) {
    notify(error instanceof Error ? error.message : '领取失败', false)
  } finally {
    loading.value = false
  }
}

async function onRequest(item: ClaimableSegment) {
  busyKey.value = `${item.供应商}-${item.分段编号}`
  message.value = ''
  try {
    decision.value = await requestAlignment(item.供应商, item.分段编号)
    notify(`对齐请求已提交，采用批次 ${decision.value.采用批次编号}`)
    emit('aligned')
    await reload()
  } catch (error) {
    notify(error instanceof Error ? error.message : '对齐请求被拒绝', false)
  } finally {
    busyKey.value = ''
  }
}

onMounted(reload)
</script>
