<template>
  <div class="share-page">
    <div class="share-card">
      <div class="share-head">
        <div class="brand"><span class="dot-logo">D</span> DataQuery · 只读分享</div>
        <el-tag size="small" type="info">只读快照</el-tag>
      </div>
      <div v-if="error" class="share-err">
        <div style="font-size:34px;margin-bottom:8px">🔒</div>
        <div>{{ error }}</div>
        <el-button size="small" style="margin-top:14px" @click="goHome">返回系统首页</el-button>
      </div>
      <div v-else v-loading="loading">
        <template v-if="d">
          <h1 class="q">{{ d.question }}</h1>
          <div class="meta">
            分享人：{{ d.shared_by }} · 生成于 {{ fmt(d.created_at) }} · 有效期至 {{ fmt(expiresAt) }} · 浏览 {{ views }} 次
            <span v-if="d.masked_columns?.length" class="masked">已脱敏字段：{{ d.masked_columns.join('、') }}</span>
          </div>
          <div v-if="d.insights?.length" class="insight-box">
            <div class="box-title">自动洞察</div>
            <div v-for="(it,i) in d.insights" :key="i" class="ins-line"><b>{{ it.title }}：</b>{{ it.text }}</div>
          </div>
          <div v-if="d.chart?.available" class="chart-box">
            <ChartView :chart="d.chart" />
          </div>
          <div v-else-if="d.chart?.kpi" class="kpi-row">
            <div v-for="(v,k) in d.chart.kpi" :key="k" class="kpi-card">
              <div class="kpi-label">{{ k }}</div><div class="kpi-value">{{ v }}<span v-if="d.chart.kpi_unit" class="kpi-unit">{{ d.chart.kpi_unit }}</span></div>
            </div>
          </div>
          <div class="box-title" style="margin-top:16px">明细数据（{{ d.row_count }} 行）</div>
          <div class="table-wrap">
            <table class="s-table">
              <thead><tr><th v-for="c in d.columns" :key="c">{{ d.column_labels?.[c] || c }}</th></tr></thead>
              <tbody>
                <tr v-for="(row,i) in d.data.slice(0, 200)" :key="i">
                  <td v-for="c in d.columns" :key="c">{{ row[c] === null || row[c] === undefined ? '—' : row[c] }}</td>
                </tr>
              </tbody>
            </table>
            <div v-if="d.data.length > 200" class="more">仅展示前 200 行</div>
          </div>
          <div class="sql-box">
            <div class="box-title">SQL</div>
            <pre>{{ d.sql }}</pre>
          </div>
          <div class="foot">本页面为只读快照，数据为模拟生成，仅用于教学演示；链接过期或被分享人撤销后自动失效。</div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import axios from 'axios'
import ChartView from './ChartView.vue'
const props = defineProps({ token: { type: String, required: true } })
const d = ref(null), error = ref(''), loading = ref(true), expiresAt = ref(''), views = ref(0)
const fmt = s => s ? String(s).replace('T', ' ').slice(0, 19) : '—'
function goHome() { window.location.href = window.location.pathname }
onMounted(async () => {
  try {
    const r = await axios.get(`/api/share/${props.token}`)
    const res = r.data?.data ?? r.data
    d.value = res.data
    expiresAt.value = res.expires_at
    views.value = res.view_count
  } catch (e) {
    error.value = e?.message || '分享链接不存在、已过期或已被撤销'
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.share-page { min-height: 100vh; background: linear-gradient(135deg,#eef4fc,#f7fafd 45%,#eaf1fb); padding: 28px 16px; }
.share-card { max-width: 1080px; margin: 0 auto; background: #fff; border: 1px solid var(--border); border-radius: 14px; padding: 24px 28px; box-shadow: 0 10px 32px rgba(30,64,110,.08); }
.share-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 18px; }
.brand { display: flex; align-items: center; gap: 8px; font-weight: 600; color: #1a4d73; font-size: 14px; }
.dot-logo { width: 26px; height: 26px; border-radius: 7px; background: #1a4d73; color: #fff; display: inline-flex; align-items: center; justify-content: center; font-size: 13px; }
.q { font-size: 20px; margin: 0 0 8px; color: #111827; }
.meta { font-size: 12px; color: #9ca3af; margin-bottom: 14px; }
.masked { margin-left: 8px; color: #b45309; }
.box-title { font-size: 13px; font-weight: 600; color: #1f2937; margin-bottom: 8px; }
.insight-box { background: #f8fbff; border: 1px solid #dbeafe; border-radius: 8px; padding: 12px 14px; margin-bottom: 12px; }
.ins-line { font-size: 13px; line-height: 1.9; color: #374151; }
.kpi-row { display: flex; gap: 12px; flex-wrap: wrap; }
.kpi-card { min-width: 180px; padding: 14px 18px; border: 1px solid var(--border); border-radius: 10px; background: #f8fbff; }
.kpi-label { font-size: 12px; color: #6b7280; }
.kpi-value { font-size: 26px; font-weight: 600; color: #1a4d73; margin-top: 4px; }
.kpi-unit { font-size: 13px; color: #6b7280; margin-left: 4px; }
.table-wrap { overflow-x: auto; border: 1px solid var(--border); border-radius: 8px; }
.s-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.s-table th, .s-table td { border-bottom: 1px solid #eef2f7; padding: 7px 10px; text-align: left; white-space: nowrap; }
.s-table th { background: #f3f6fb; color: #374151; position: sticky; top: 0; }
.more { font-size: 11px; color: #9ca3af; padding: 6px 10px; }
.sql-box { margin-top: 14px; }
.sql-box pre { background: #0f172a; color: #a5f3fc; padding: 12px 14px; border-radius: 8px; font-size: 12px; overflow-x: auto; white-space: pre-wrap; word-break: break-word; }
.foot { margin-top: 18px; font-size: 11px; color: #9ca3af; border-top: 1px dashed var(--border); padding-top: 12px; }
.share-err { text-align: center; padding: 60px 10px; color: #6b7280; }
</style>
