<template>
  <section class="tc-panel" data-testid="timecode-import-panel">
    <header class="tc-panel-head">
      <h3>外部时码文件导入</h3>
      <p class="page-desc">
        读取外部时码数据源与供应批次原点，按帧率换算节目时码；先预览校验，确认后才交给字幕对齐领取。
      </p>
    </header>

    <form class="tc-form" @submit.prevent="onPreview">
      <label class="create-field">
        <span>数据源标识</span>
        <input v-model="form.source_ref" data-testid="tc-source" placeholder="如 EXT-TC-FEED-A" required />
      </label>
      <label class="create-field">
        <span>供应方</span>
        <input v-model="form.supplier" data-testid="tc-supplier" placeholder="如 供应方甲" required />
      </label>
      <label class="create-field">
        <span>帧率（帧/秒）</span>
        <input v-model.number="form.fps" data-testid="tc-fps" type="number" min="1" required />
      </label>
      <label class="create-field">
        <span>节目原点（秒）</span>
        <input v-model.number="form.origin_seconds" data-testid="tc-origin" type="number" step="0.1" required />
      </label>
      <label class="create-field tc-csv-field">
        <span>外部时码 CSV（表头：分段编号,起始时码,结束时码,偏移毫秒）</span>
        <textarea
          v-model="form.raw_csv"
          data-testid="tc-csv"
          rows="6"
          placeholder="分段编号,起始时码,结束时码,偏移毫秒&#10;SPCH-1001,00:00:01:00,00:00:01:12,0"
          required
        ></textarea>
      </label>
      <div class="page-actions">
        <button class="btn primary" data-testid="tc-preview-btn" type="submit" :disabled="loading">
          {{ loading ? '换算中…' : '导入预览' }}
        </button>
        <button class="btn" data-testid="tc-confirm-btn" type="button" :disabled="!preview || confirming" @click="onConfirm">
          {{ confirming ? '确认中…' : '确认导入' }}
        </button>
      </div>
    </form>

    <div v-if="message" class="tc-message" :class="messageKind" data-testid="tc-message">
      {{ message }}
    </div>

    <div v-if="preview" class="tc-preview" data-testid="tc-preview">
      <div class="stat-row">
        <article class="stat-card">
          <span class="stat-label">总条数</span>
          <strong class="stat-value">{{ preview.总条数 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">换算有效</span>
          <strong class="stat-value">{{ preview.有效条数 }}</strong>
        </article>
        <article class="stat-card">
          <span class="stat-label">超界/重复</span>
          <strong class="stat-value">{{ preview.无效条数 }}</strong>
        </article>
      </div>
      <table class="data-table">
        <thead>
          <tr>
            <th>分段编号</th>
            <th>供应商帧起</th>
            <th>供应商帧止</th>
            <th>偏移毫秒</th>
            <th>节目起始时码</th>
            <th>节目结束时码</th>
            <th>校验结论</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in preview.rows"
            :key="row.分段编号"
            :data-testid="`tc-row-${row.分段编号}`"
            :data-invalid="String(!row.是否有效)"
          >
            <td>{{ row.分段编号 }}</td>
            <td>{{ row.起始时码帧 }}</td>
            <td>{{ row.结束时码帧 }}</td>
            <td>{{ row.偏移毫秒 }}</td>
            <td>{{ row.节目起始时码 }}（{{ row.节目起始秒 }}s）</td>
            <td>{{ row.节目结束时码 }}（{{ row.节目结束秒 }}s）</td>
            <td>
              <span v-if="row.是否有效" class="tc-ok">可对齐</span>
              <span v-else class="tc-bad" data-testid="tc-overshoot-reason">{{ row.超界原因 }}</span>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="page-desc">
        提示：25fps 且原点为第 10 秒时，供应商第 25 帧换算为节目第 11 秒；
        越过片尾或负偏移出界的区间只显示原因，不会进入字幕对齐。
      </p>
    </div>

    <form class="tc-origin-form" @submit.prevent="onCorrectOrigin">
      <h4>供片方原点更正</h4>
      <div class="filter-bar">
        <label class="create-field">
          <span>供应方</span>
          <input v-model="originForm.supplier" data-testid="origin-supplier" required />
        </label>
        <label class="create-field">
          <span>数据源标识</span>
          <input v-model="originForm.source_ref" data-testid="origin-source" />
        </label>
        <label class="create-field">
          <span>新原点（秒）</span>
          <input v-model.number="originForm.new_origin_seconds" data-testid="origin-new" type="number" step="0.1" required />
        </label>
        <button class="btn" data-testid="origin-submit" type="submit" :disabled="correcting">
          {{ correcting ? '重算中…' : '更正原点并重算' }}
        </button>
      </div>
    </form>

    <div v-if="correction" class="tc-preview" data-testid="origin-result">
      <p>
        新批次 <strong>{{ correction.新批次编号 }}</strong>
        （替代 {{ correction.原批次编号 }}），首段
        <strong>{{ correction.首段编号 }}</strong>
        <span :class="correction.首段是否需要重审 ? 'tc-bad' : 'tc-ok'">
          {{ correction.首段是否需要重审 ? '需要重审' : '无需重审' }}
        </span>
      </p>
      <ul v-if="correction.需重审分段.length" class="tc-review-list">
        <li v-for="item in correction.需重审分段" :key="item.分段编号">
          需重审分段：{{ item.分段编号 }}（{{ item.节目起始时码 }} → {{ item.节目结束时码 }}）
        </li>
      </ul>
    </div>
  </section>
</template>

<script setup lang="ts">
import { reactive, ref } from 'vue'

import { confirmTimecode, correctOrigin, previewTimecode } from '@/api/timecode-import'
import type { OriginCorrection, TimecodePreview } from '@/data/types'

const emit = defineEmits<{ (event: 'confirmed'): void }>()

const form = reactive({
  source_ref: '',
  supplier: '',
  fps: 25,
  origin_seconds: 10,
  raw_csv: '',
})
const originForm = reactive({ supplier: '', source_ref: '', new_origin_seconds: 10.5 })

const preview = ref<TimecodePreview | null>(null)
const correction = ref<OriginCorrection | null>(null)
const loading = ref(false)
const confirming = ref(false)
const correcting = ref(false)
const message = ref('')
const messageKind = ref('tc-ok')

function notify(text: string, ok = true) {
  message.value = text
  messageKind.value = ok ? 'tc-ok' : 'tc-bad'
}

async function onPreview() {
  loading.value = true
  message.value = ''
  try {
    preview.value = await previewTimecode({ ...form })
    notify(`预览完成：有效 ${preview.value.有效条数} 条，无效 ${preview.value.无效条数} 条`)
  } catch (error) {
    preview.value = null
    notify(error instanceof Error ? error.message : '预览失败', false)
  } finally {
    loading.value = false
  }
}

async function onConfirm() {
  if (!preview.value) return
  confirming.value = true
  message.value = ''
  try {
    const result = await confirmTimecode({ ...form })
    notify(
      `已确认批次 ${result.批次编号 as string}：登记 ${String(result.登记条数)} 条，跳过 ${String(result.跳过条数)} 条`,
    )
    preview.value = null
    emit('confirmed')
  } catch (error) {
    notify(error instanceof Error ? error.message : '确认失败', false)
  } finally {
    confirming.value = false
  }
}

async function onCorrectOrigin() {
  correcting.value = true
  message.value = ''
  try {
    correction.value = await correctOrigin(
      originForm.supplier,
      originForm.source_ref,
      originForm.new_origin_seconds,
    )
    emit('confirmed')
  } catch (error) {
    notify(error instanceof Error ? error.message : '原点更正失败', false)
  } finally {
    correcting.value = false
  }
}
</script>
