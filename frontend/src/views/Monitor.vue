<template>
  <div>
    <PageSkeleton v-if="initial" :kpi="8" :rows="8" :cols="5" />
    <template v-else>
    <div class="flex-row" style="margin-bottom:12px">
      <span class="muted">统计窗口</span>
      <el-radio-group v-model="days" size="small" @change="load">
        <el-radio-button :value="1">近 1 天</el-radio-button>
        <el-radio-button :value="7">近 7 天</el-radio-button>
        <el-radio-button :value="30">近 30 天</el-radio-button>
        <el-radio-button :value="90">近 90 天</el-radio-button>
      </el-radio-group>
      <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      <span class="muted" style="margin-left:auto">生成时间：{{ fmt(data.generated_at) }}</span>
    </div>

    <div class="kv-grid" style="margin-bottom:16px">
      <div class="kv-item"><div class="l">请求总量</div><div class="v">{{ data.requests?.total ?? '—' }}</div></div>
      <div class="kv-item"><div class="l">成功率</div>
        <div class="v" :class="{ bad: (data.requests?.fail_rate || 0) > 0.3 }">{{ pct(data.requests?.success_rate) }}</div></div>
      <div class="kv-item"><div class="l">P50 / P95 耗时</div>
        <div class="v">{{ data.requests?.p50 ?? '—' }}<small>s</small> / {{ data.requests?.p95 ?? '—' }}<small>s</small></div></div>
      <div class="kv-item"><div class="l">平均耗时</div><div class="v">{{ data.requests?.avg_elapsed ?? '—' }}<small>s</small></div></div>
      <div class="kv-item"><div class="l">缓存命中率</div>
        <div class="v">{{ pct(data.cache?.hit_rate) }}</div><div class="muted">命中 {{ data.cache?.hits ?? 0 }} / 未命中 {{ data.cache?.misses ?? 0 }} · 容量 {{ data.cache?.size ?? 0 }}</div></div>
      <div class="kv-item"><div class="l">模型调用 / 失败</div>
        <div class="v">{{ data.llm_usage?.calls ?? 0 }}<small>次</small> / {{ data.llm_usage?.fail_calls ?? 0 }}</div></div>
      <div class="kv-item"><div class="l">Token 消耗</div>
        <div class="v">{{ fmtNum(data.llm_usage?.total_tokens) }}</div>
        <div class="muted">输入 {{ fmtNum(data.llm_usage?.prompt_tokens) }} · 输出 {{ fmtNum(data.llm_usage?.completion_tokens) }}</div></div>
      <div class="kv-item"><div class="l">预估模型费用</div>
        <div class="v">¥{{ Number(data.llm_usage?.cost || 0).toFixed(4) }}</div>
        <div class="muted">{{ data.llm_usage?.price_note || '' }}</div></div>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>按日趋势
        <el-tag v-if="data.requests?.fail_rate > 0.3" size="small" type="danger" style="margin-left:6px">失败率偏高</el-tag>
      </div>
      <div v-if="!data.trend?.length" class="empty" style="padding:28px 0">该时间窗口暂无查询记录</div>
      <el-table v-else :data="data.trend" size="small" stripe>
        <el-table-column prop="date" label="日期" width="120" />
        <el-table-column label="请求量" width="220">
          <template #default="{row}">
            <div class="bar-line"><div class="bar-fill" :style="{ width: barW(row.total) }"></div></div>
            <span class="small">{{ row.total }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="success" label="成功" width="80" />
        <el-table-column label="失败" width="80">
          <template #default="{row}"><span :class="{ bad: row.fail }">{{ row.fail }}</span></template>
        </el-table-column>
        <el-table-column label="失败率" width="100">
          <template #default="{row}"><span :class="{ bad: row.fail_rate > 0.3 }">{{ pct(row.fail_rate) }}</span></template>
        </el-table-column>
        <el-table-column label="平均耗时" width="100">
          <template #default="{row}">{{ row.avg_elapsed }}s</template>
        </el-table-column>
        <el-table-column label="P95" width="100">
          <template #default="{row}">{{ row.p95 }}s</template>
        </el-table-column>
      </el-table>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-title"><span class="bar"></span>Top 提问</div>
        <div v-if="!data.top_questions?.length" class="empty" style="padding:24px 0">暂无数据</div>
        <div v-for="(q, i) in data.top_questions" :key="i" class="rank-item">
          <span class="rank-no">{{ i + 1 }}</span>
          <span class="rank-text" :title="q.question">{{ q.question }}</span>
          <span class="rank-num">{{ q.count }} 次</span>
        </div>
      </div>
      <div class="card">
        <div class="card-title"><span class="bar"></span>按用户统计</div>
        <el-table v-if="data.per_user?.length" :data="data.per_user" size="small" stripe>
          <el-table-column prop="username" label="用户" />
          <el-table-column prop="total" label="请求" width="80" />
          <el-table-column prop="success" label="成功" width="80" />
          <el-table-column label="成功率" width="100">
            <template #default="{row}">{{ pct(row.total ? row.success / row.total : null) }}</template>
          </el-table-column>
        </el-table>
        <div v-else class="empty" style="padding:24px 0">暂无数据</div>
      </div>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>LLM 用量按日</div>
      <el-table v-if="data.llm_usage?.by_day?.length" :data="data.llm_usage.by_day" size="small" stripe>
        <el-table-column prop="date" label="日期" width="120" />
        <el-table-column prop="calls" label="调用次数" width="100" />
        <el-table-column prop="tokens" label="Token" width="120" />
        <el-table-column prop="fails" label="失败" width="80" />
        <el-table-column label="预估费用" width="120"><template #default="{row}">¥{{ Number(row.cost || 0).toFixed(4) }}</template></el-table-column>
      </el-table>
      <div v-else class="empty" style="padding:24px 0">暂无模型调用记录</div>
      <template v-if="data.llm_usage?.by_user?.length">
        <div class="section-title">按用户</div>
        <el-table :data="data.llm_usage.by_user" size="small" stripe>
          <el-table-column prop="username" label="用户" />
          <el-table-column prop="calls" label="调用次数" width="100" />
          <el-table-column prop="tokens" label="Token" width="120" />
          <el-table-column label="预估费用" width="120"><template #default="{row}">¥{{ Number(row.cost || 0).toFixed(4) }}</template></el-table-column>
        </el-table>
      </template>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>查询分阶段耗时（已埋点）
        <el-button size="small" :loading="loading" style="margin-left:auto" @click="load">刷新</el-button>
      </div>
      <el-table v-if="data.steps?.length" :data="data.steps" size="small" stripe>
        <el-table-column prop="step" label="阶段" min-width="220" />
        <el-table-column prop="count" label="次数" width="100" />
        <el-table-column label="平均耗时" width="120"><template #default="{row}">{{ row.avg_ms }} ms</template></el-table-column>
        <el-table-column label="最大耗时" width="120"><template #default="{row}">{{ row.max_ms }} ms</template></el-table-column>
      </el-table>
      <div v-else class="empty" style="padding:24px 0">暂无分阶段追踪数据</div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-title"><span class="bar"></span>慢查询 <span class="muted" style="font-weight:400">{{ slowQ.length }} 条</span></div>
        <el-table v-if="slowQ.length" :data="slowQ" size="small" stripe max-height="320">
          <el-table-column prop="ts" label="时间" width="150"><template #default="{row}">{{ fmt(row.ts) }}</template></el-table-column>
          <el-table-column prop="elapsed_ms" label="耗时(ms)" width="90" />
          <el-table-column prop="username" label="用户" width="90" />
          <el-table-column prop="sql" label="SQL" min-width="220" show-overflow-tooltip />
        </el-table>
        <div v-else class="empty" style="padding:24px 0">暂无慢查询</div>
      </div>
      <div class="card">
        <div class="card-title"><span class="bar"></span>告警
          <el-switch v-model="includeResolved" size="small" active-text="含已处理" style="margin-left:auto" @change="loadAlerts" />
        </div>
        <div v-if="!alerts.length" class="empty" style="padding:24px 0">暂无告警</div>
        <div v-for="a in alerts" :key="a.id" class="alert-item" :class="{ resolved: a.resolved }">
          <div class="flex-row">
            <el-tag size="small" :type="a.level === 'error' ? 'danger' : 'warning'">{{ a.level === 'error' ? '严重' : '提醒' }}</el-tag>
            <b>{{ a.title }}</b>
            <span class="muted" style="margin-left:auto">{{ fmt(a.ts) }}</span>
          </div>
          <div class="muted" style="margin-top:4px;line-height:1.7">{{ a.detail }}</div>
          <el-button v-if="!a.resolved" link size="small" type="primary" style="margin-top:4px" @click="resolve(a)">标记已处理</el-button>
          <el-tag v-else size="small" type="info" style="margin-top:4px">已处理</el-tag>
        </div>
      </div>
    </div>
    </template>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import axios from 'axios'
import { authHeader } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const days = ref(7)
const data = ref({})
const initial = ref(true)
const slowQ = ref([]), alerts = ref([])
const loading = ref(false), includeResolved = ref(false)

const pct = v => v == null ? '—' : (Math.round(Number(v) * 1000) / 10) + '%'
const fmtNum = n => n == null ? '—' : Number(n).toLocaleString()
const fmt = v => v ? String(v).replace('T', ' ').slice(0, 19) : '—'
const maxTotal = computed(() => Math.max(1, ...(data.value.trend || []).map(x => x.total || 0)))
const barW = n => Math.max(4, Math.round((n || 0) / maxTotal.value * 100)) + '%'

async function load() {
  loading.value = true
  try {
    const [ov, sl] = await Promise.all([
      axios.get('/api/monitor/overview', { params: { days: days.value }, headers: authHeader() }),
      axios.get('/api/slow-queries', { headers: authHeader() }).catch(() => ({ data: { data: [] } })),
    ])
    data.value = ov.data?.data ?? {}
    slowQ.value = sl.data?.data ?? []
    if (data.value.alerts) alerts.value = data.value.alerts
    loadAlerts()
  } catch (e) { ElMessage.error('加载监控数据失败：' + (e.message || '')) }
  finally { loading.value = false; initial.value = false }
}
async function loadAlerts() {
  try {
    const r = await axios.get('/api/monitor/alerts', { params: { include_resolved: includeResolved.value ? 1 : 0 }, headers: authHeader() })
    alerts.value = r.data?.data ?? []
  } catch {}
}
async function resolve(a) {
  try {
    await axios.post(`/api/monitor/alerts/${a.id}/resolve`, {}, { headers: authHeader() })
    ElMessage.success('已标记为已处理'); loadAlerts()
  } catch (e) { ElMessage.error(e.message || '操作失败') }
}
onMounted(load)
</script>

<style scoped>
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
@media (max-width: 1100px) { .grid-2 { grid-template-columns: 1fr; } }
.kv-item .v.bad, .bad { color: #dc2626; }
.kv-item .muted { margin-top: 2px; font-size: 11px; }
.bar-line { display: inline-block; width: 120px; height: 10px; background: #eef2f7; border-radius: 5px; vertical-align: middle; overflow: hidden; margin-right: 6px; }
.bar-fill { height: 100%; background: linear-gradient(90deg, #60a5fa, #2563eb); border-radius: 5px; }
.rank-item { display: flex; align-items: center; gap: 8px; padding: 6px 0; border-bottom: 1px dashed var(--border); font-size: 12px; }
.rank-no { width: 20px; height: 20px; border-radius: 50%; background: #e6f1fb; color: #1a4d73; display: inline-flex; align-items: center; justify-content: center; font-size: 11px; flex: none; }
.rank-text { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rank-num { color: var(--muted); flex: none; }
.alert-item { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; font-size: 12px; }
.alert-item.resolved { opacity: .65; }
</style>
