<template>
  <div>
    <!-- 经营核心指标：全部来自 /api/stats 实时统计，口径与语义层一致 -->
    <PageSkeleton v-if="loading" :kpi="4" :rows="0" />
    <div v-else class="stats kpi-row">
      <div class="stat">
        <div class="label">已完成销售额</div>
        <div class="value">{{ wan(stats.kpis?.sales) }}</div>
        <div class="hint">仅统计已完成订单 · {{ fmt(stats.kpis?.paid_orders) }} 笔</div>
      </div>
      <div class="stat">
        <div class="label">客单价</div>
        <div class="value">¥{{ yuan(stats.kpis?.avg_order) }}</div>
        <div class="hint">已完成订单实付金额 ÷ 订单数</div>
      </div>
      <div class="stat">
        <div class="label">优惠券核销率</div>
        <div class="value">{{ pct(stats.kpis?.coupon_rate) }}</div>
        <div class="hint">已核销 {{ fmt(stats.kpis?.coupon_used) }} / 发放 {{ fmt(stats.kpis?.coupon_total) }} 张</div>
      </div>
      <div class="stat">
        <div class="label">业务数据规模</div>
        <div class="value">{{ fmt(stats.customers) }} / {{ fmt(stats.products) }}</div>
        <div class="hint">客户 / 商品 · {{ fmt(stats.orders) }} 笔订单 · {{ yearRange }}</div>
      </div>
    </div>

    <!-- 管理员：待办 + 数据资产 -->
    <template v-if="isAdmin">
    <PageSkeleton v-if="loading" :rows="5" :cols="3" />
    <div v-else class="two-col">
      <div class="card">
        <div class="card-title"><span class="bar"></span>我的待办</div>
        <div class="todo-list">
          <button class="todo" :class="{ active: todo.pendingRequests > 0 }" @click="$emit('go', 'approvals')">
            <span class="todo-n">{{ todo.pendingRequests }}</span>
            <span class="todo-t">待审批的导入申请</span>
            <span class="todo-go">去处理 →</span>
          </button>
          <button class="todo" :class="{ warn: todo.alerts > 0 }" @click="$emit('go', 'monitor')">
            <span class="todo-n">{{ todo.alerts }}</span>
            <span class="todo-t">未处理的系统告警</span>
            <span class="todo-go">查看监控 →</span>
          </button>
          <button class="todo" @click="$emit('go', 'history')">
            <span class="todo-n">{{ pct(todo.usefulRate) }}</span>
            <span class="todo-t">用户反馈有用率（已评价 {{ todo.rated }} 条）</span>
            <span class="todo-go">看反馈 →</span>
          </button>
          <button class="todo" @click="$emit('go', 'metrics')">
            <span class="todo-n">{{ todo.semantic }}</span>
            <span class="todo-t">已发布的口径条目（指标 / 维度 / 术语）</span>
            <span class="todo-go">管理口径 →</span>
          </button>
        </div>
      </div>
      <div class="card">
        <div class="card-title"><span class="bar"></span>数据源（{{ tables.length }} 张业务表）</div>
        <div class="source-grid">
          <div v-for="t in tables" :key="t.name" class="source">
            <div class="sname">{{ tableNames[t.name] || t.name }}</div>
            <div class="snum">{{ t.rows.toLocaleString() }} <small>行</small></div>
            <div class="scol">{{ t.columns }} 个字段 · {{ t.name }}</div>
          </div>
          <div v-if="!tables.length" class="muted">暂无数据源</div>
        </div>
      </div>
    </div>
    </template>

    <!-- 普通用户：使用指引 -->
    <div class="card" v-if="!isAdmin && !loading">
      <div class="card-title"><span class="bar"></span>三步开始使用</div>
      <div class="step-grid">
        <button class="step" @click="$emit('go', 'chat')">
          <span class="step-no">1</span>
          <b>用中文直接提问</b>
          <span>比如「各品类的销售额分别是多少？」「核销率最高的 3 个活动是哪几个？」</span>
        </button>
        <button class="step" @click="$emit('go', 'history')">
          <span class="step-no">2</span>
          <b>核对 SQL 与口径</b>
          <span>每条结果都能展开看生成的 SQL、命中的指标口径和每一步耗时。</span>
        </button>
        <button class="step" @click="$emit('go', 'favorites')">
          <span class="step-no">3</span>
          <b>收藏与导出</b>
          <span>结果可导出 Excel、图表导出 PNG / SVG；常用问题可收藏或只读分享。</span>
        </button>
      </div>
      <div class="quick-row">
        <el-button type="primary" size="small" @click="$emit('go', 'chat')">进入智能查询</el-button>
        <el-button size="small" @click="$emit('go', 'requests')">申请导入新数据</el-button>
        <span class="muted">需要新数据时提交申请，管理员审批后即可使用</span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import axios from 'axios'
import { authHeader, currentUser } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

defineEmits(['go'])

const isAdmin = currentUser()?.role === 'admin'
const loading = ref(true)
const stats = ref({})
const tables = ref([])
const todo = ref({ pendingRequests: 0, alerts: 0, usefulRate: null, rated: 0, semantic: '—' })

const fmt = n => n == null ? '—' : Number(n).toLocaleString('zh-CN')
const yuan = n => n == null ? '—' : Number(n).toLocaleString('zh-CN', { maximumFractionDigits: 0 })
const pct = v => v == null ? '—' : (Math.round(Number(v) * 1000) / 10) + '%'
const wan = n => n == null ? '—' : (Number(n) / 10000).toLocaleString('zh-CN', { maximumFractionDigits: 1 }) + ' 万'
const yearRange = computed(() => {
  if (!stats.value.date_start) return '—'
  return stats.value.date_start.slice(0, 4) + '–' + (stats.value.date_end || '').slice(0, 4)
})
const tableNames = {
  orders: '订单表', order_items: '订单明细表', customers: '客户表',
  products: '商品表', stores: '门店表', employees: '员工表',
  activities: '活动表', coupons: '优惠券表',
}

onMounted(async () => {
  try {
    try { const r = await axios.get('/api/stats', { headers: authHeader() }); stats.value = r.data?.data ?? {} } catch {}
    if (!isAdmin) return
    const h = { headers: authHeader() }
    const safe = p => p.catch(() => null)
    const [tbl, req, alert, fb, sem] = await Promise.all([
      safe(axios.get('/api/tables', h)),
      safe(axios.get('/api/requests/pending-count', h)),
      safe(axios.get('/api/monitor/alerts', h)),
      safe(axios.get('/api/feedback/stats', h)),
      safe(axios.get('/api/semantics', h)),
    ])
    tables.value = tbl?.data?.data ?? []
    todo.value.pendingRequests = req?.data?.data?.count ?? 0
    const alertRows = alert?.data?.data
    todo.value.alerts = Array.isArray(alertRows) ? alertRows.length : 0
    const fbData = fb?.data?.data ?? {}
    todo.value.usefulRate = fbData.useful_rate
    todo.value.rated = fbData.rated ?? 0
    const semData = sem?.data?.data ?? {}
    todo.value.semantic = (semData.metrics?.length || 0) + (semData.dimensions?.length || 0) + (semData.terms?.length || 0)
  } finally {
    loading.value = false
  }
})
</script>

<style scoped>
.two-col { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.25fr); gap: 18px; align-items: start; }
@media (max-width: 960px) { .two-col { grid-template-columns: 1fr; } }
.todo-list { display: flex; flex-direction: column; gap: 10px; }
.todo { display: flex; align-items: center; gap: 12px; width: 100%; text-align: left; cursor: pointer;
        border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; background: var(--soft, #f8fafc); color: var(--text); }
.todo:hover { border-color: var(--brand); }
.todo-n { min-width: 46px; text-align: center; font-size: 18px; font-weight: 600; color: var(--brand-dark); }
.todo.active .todo-n { color: #b45309; }
.todo.warn .todo-n { color: #b91c1c; }
.todo-t { flex: 1; font-size: 13px; }
.todo-go { font-size: 12px; color: var(--muted); white-space: nowrap; }
.source-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; }
.source { background: var(--soft, #f8fafc); border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; }
.sname { font-size: 12px; color: var(--muted); }
.snum { font-size: 18px; color: var(--brand-dark); font-weight: 500; margin: 4px 0; }
.snum small { font-size: 11px; color: var(--muted); }
.scol { font-size: 11px; color: var(--muted); }
.step-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }
@media (max-width: 900px) { .step-grid { grid-template-columns: 1fr; } }
.step { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; text-align: left; cursor: pointer;
        border: 1px solid var(--border); border-radius: 10px; padding: 14px; background: var(--soft, #f8fafc); color: var(--text); font-size: 12px; line-height: 1.7; }
.step:hover { border-color: var(--brand); }
.step b { font-size: 14px; }
.step-no { width: 22px; height: 22px; border-radius: 50%; background: var(--brand); color: #fff; font-size: 12px;
           display: inline-flex; align-items: center; justify-content: center; }
.quick-row { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-top: 14px; }
:global(html[data-theme="dark"] .todo),
:global(html[data-theme="dark"] .step),
:global(html[data-theme="dark"] .source) { background: #0f1a30; border-color: var(--border); }
:global(html[data-theme="dark"] .todo.active .todo-n) { color: #fbbf24; }
:global(html[data-theme="dark"] .todo.warn .todo-n) { color: #f87171; }
</style>
