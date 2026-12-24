<template>
  <div>
    <div class="card">
      <div class="card-title"><span class="bar"></span>最近查询
        <el-tag size="small" type="info" style="margin-left:4px">{{ canViewAll ? '全量留痕' : '我的查询' }}</el-tag>
      </div>
      <div class="code-tip">每条查询都留痕：问题、生成的 SQL、耗时、失败原因、用户反馈。管理员看全量，普通用户只看自己的。</div>

      <div class="hist-stats">
        <div class="hs"><div class="l">匹配记录</div><div class="v">{{ stats.total ?? '—' }}<small> 条</small></div></div>
        <div class="hs"><div class="l">成功 / 失败</div>
          <div class="v">{{ stats.success ?? '—' }} / <em :class="{bad: stats.fail}">{{ stats.fail ?? 0 }}</em></div></div>
        <div class="hs"><div class="l">有用 / 没用</div><div class="v">{{ stats.useful ?? 0 }} / <em>{{ stats.useless ?? 0 }}</em></div></div>
        <div class="hs"><div class="l">评价覆盖率</div><div class="v">{{ coverage }}</div></div>
      </div>

      <div class="toolbar">
        <el-input v-model="q.keyword" size="small" placeholder="搜问题 / SQL / 失败原因" clearable
                  style="width:230px" @keydown.enter="search" @clear="search" />
        <el-select v-model="q.status" size="small" style="width:118px" @change="search">
          <el-option label="全部状态" value="" />
          <el-option label="仅成功" value="success" />
          <el-option label="仅失败" value="fail" />
        </el-select>
        <el-select v-model="q.feedback" size="small" style="width:118px" @change="search">
          <el-option label="全部反馈" value="" />
          <el-option label="已评价" value="rated" />
          <el-option label="有用" value="useful" />
          <el-option label="没用" value="useless" />
          <el-option label="未评价" value="none" />
        </el-select>
        <el-button size="small" type="primary" plain @click="search">查询</el-button>
        <el-button size="small" text @click="reset">重置</el-button>
        <div class="tb-right">
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
          <el-button v-if="canExport" size="small" :loading="exporting" @click="exportCsv">导出 CSV</el-button>
        </div>
      </div>

      <PageSkeleton v-if="initial" :rows="6" :cols="6" />
      <template v-else>
      <el-table v-if="rows.length" v-loading="loading" :data="rows" size="small" stripe
                :row-class-name="rowClass" class="hist-table" @row-click="openDetail">
        <el-table-column prop="ts" label="时间" width="170">
          <template #default="{row}">{{ fmtTs(row.ts) }}</template>
        </el-table-column>
        <el-table-column prop="question" label="问题" min-width="230" show-overflow-tooltip />
        <el-table-column label="状态" width="86"><template #default="{row}">
          <el-tag :type="row.success ? 'success' : 'danger'" size="small">{{ row.success ? '成功' : '失败' }}</el-tag>
        </template></el-table-column>
        <el-table-column label="结果" width="96"><template #default="{row}">
          <span v-if="row.success">{{ row.rows }} 行</span>
          <!-- 有原因才做成可悬停的红字；「—」就老老实实是灰的，别给空值加红下划线 -->
          <span v-else-if="row.error" class="fail-reason" :title="row.error">失败原因</span>
          <span v-else class="null-tag">—</span>
        </template></el-table-column>
        <el-table-column label="耗时" width="82" align="right"><template #default="{row}">
          {{ row.elapsed == null ? '—' : row.elapsed + 's' }}
        </template></el-table-column>
        <el-table-column label="反馈" width="86"><template #default="{row}">
          <el-tag v-if="row.feedback === true" type="success" size="small">有用</el-tag>
          <el-tag v-else-if="row.feedback === false" type="danger" size="small">没用</el-tag>
          <span v-else class="null-tag">未评价</span>
        </template></el-table-column>
        <el-table-column v-if="canViewAll" prop="username" label="用户" width="92" />
        <el-table-column label="操作" width="96" align="right"><template #default="{row}">
          <el-button link size="small" @click.stop="askAgain(row)">再问一次</el-button>
        </template></el-table-column>
      </el-table>
      <div v-else class="empty">
        <template v-if="dirty">没有符合筛选条件的记录，换个关键词或清掉筛选再看看。</template>
        <template v-else>暂无查询记录，先去「智能查询」问一句吧。</template>
      </div>
      </template>

      <div v-if="total > 0" class="pager">
        <span class="pager-info">共 {{ total }} 条</span>
        <el-pagination :current-page="q.page" :page-size="q.pageSize" :page-sizes="[10, 20, 50, 100]"
                       :total="total" layout="sizes, prev, pager, next, jumper" size="small" background
                       @current-change="p => { q.page = p; load() }"
                       @size-change="s => { q.pageSize = s; q.page = 1; load() }" />
      </div>
    </div>

    <!-- 行内只放得下一句话；完整 SQL 和失败原因放抽屉，避免把 300 字的 SQL 硬塞进 tooltip -->
    <el-drawer v-model="detailOpen" title="查询详情" size="620px" append-to-body>
      <div v-if="detail" class="detail">
        <div class="d-row"><span class="d-l">问题</span><div class="d-v strong">{{ detail.question }}</div></div>
        <div class="d-row"><span class="d-l">状态</span>
          <div class="d-v">
            <el-tag :type="detail.success ? 'success' : 'danger'" size="small">{{ detail.success ? '执行成功' : '执行失败' }}</el-tag>
            <span class="d-meta">{{ fmtTs(detail.ts) }} · {{ detail.username }} · {{ detail.elapsed ?? '—' }}s · {{ detail.rows }} 行</span>
          </div>
        </div>
        <div v-if="!detail.success" class="d-row"><span class="d-l">失败原因</span>
          <div class="d-v"><div class="err-box">{{ detail.error || '这条记录写入时还没有记录失败原因的字段，只保留了 SQL。' }}</div></div>
        </div>
        <div class="d-row"><span class="d-l">生成的 SQL</span>
          <div class="d-v">
            <div class="sql-block">{{ detail.sql || '（没有生成 SQL）' }}</div>
            <el-button v-if="detail.sql" link size="small" style="margin-top:6px" @click="copy(detail.sql)">复制 SQL</el-button>
          </div>
        </div>
        <div class="d-row"><span class="d-l">反馈</span>
          <div class="d-v">
            <template v-if="detail.feedback === null"><span class="null-tag">未评价</span></template>
            <template v-else>
              <el-tag :type="detail.feedback ? 'success' : 'danger'" size="small">{{ detail.feedback ? '有用' : '没用' }}</el-tag>
              <span v-if="detail.feedback_note" class="d-note">「{{ detail.feedback_note }}」</span>
            </template>
          </div>
        </div>
        <div class="d-actions">
          <el-button type="primary" size="small" @click="askAgain(detail); detailOpen = false">用这个问题再问一次</el-button>
          <el-button size="small" @click="detailOpen = false">关闭</el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>
<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import axios from 'axios'
import { authHeader, currentUser } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const emit = defineEmits(['go'])
const canViewAll = computed(() => {
  const u = currentUser()
  return u?.role === 'admin' || (u?.permissions || []).some(p => p === '*' || p === 'history:view_all')
})
const canExport = computed(() => {
  const u = currentUser()
  return u?.role === 'admin' || (u?.permissions || []).includes('history:export')
})

const rows = ref([])
const total = ref(0)
const stats = ref({})
const loading = ref(false)
const initial = ref(true)
const exporting = ref(false)
const detailOpen = ref(false)
const detail = ref(null)
const q = reactive({ page: 1, pageSize: 20, keyword: '', status: '', feedback: '' })
// 「空页面」要说清是没数据还是筛掉了：两种情况给的下一步动作不一样
const dirty = computed(() => !!(q.keyword || q.status || q.feedback))
const coverage = computed(() => {
  const t = stats.value.total, r = stats.value.rated
  if (!t) return '—'
  return (Math.round((r || 0) / t * 1000) / 10) + '%'
})

function fmtTs(ts) {
  if (!ts) return '—'
  return ts.replace('T', ' ').slice(0, 19)
}
function rowClass({ row }) { return row.success ? '' : 'row-fail' }

async function load() {
  loading.value = true
  try {
    const params = { page: q.page, page_size: q.pageSize }
    if (q.keyword.trim()) params.keyword = q.keyword.trim()
    if (q.status) params.status = q.status
    if (q.feedback) params.feedback = q.feedback
    const r = await axios.get('/api/history', { params, headers: authHeader() })
    const d = r.data?.data ?? {}
    rows.value = d.items ?? []
    total.value = d.total ?? 0
    stats.value = d.stats ?? {}
  } catch (e) {
    ElMessage.error('加载查询历史失败：' + (e.message || ''))
  } finally {
    loading.value = false
    initial.value = false
  }
}
function search() { q.page = 1; load() }
function reset() {
  q.keyword = ''; q.status = ''; q.feedback = ''; q.page = 1
  load()
}
function openDetail(row) { detail.value = row; detailOpen.value = true }
function copy(text) {
  navigator.clipboard?.writeText(text).then(
    () => ElMessage.success('SQL 已复制'),
    () => ElMessage.warning('复制失败，请手动选中复制'))
}
// 复盘时最想要的动作是「照原样再跑一次」，而不是自己重新敲一遍问题
function askAgain(row) {
  if (!row?.question) return
  sessionStorage.setItem('dq_prefill', row.question)
  emit('go', 'chat')
}

async function exportCsv() {
  exporting.value = true
  try {
    const params = {}
    if (q.keyword.trim()) params.keyword = q.keyword.trim()
    if (q.status) params.status = q.status
    if (q.feedback) params.feedback = q.feedback
    const r = await axios.get('/api/history/export', {
      params, headers: authHeader(), responseType: 'blob',
    })
    const url = URL.createObjectURL(new Blob([r.data], { type: 'text/csv;charset=utf-8' }))
    const a = document.createElement('a')
    a.href = url
    a.download = `查询历史_${new Date().toISOString().slice(0, 10)}.csv`
    a.click()
    URL.revokeObjectURL(url)
    ElMessage.success('已导出当前筛选结果')
  } catch (e) {
    ElMessage.error('导出失败：' + (e.message || ''))
  } finally {
    exporting.value = false
  }
}
onMounted(load)
</script>

<style scoped>
.hist-stats { display: flex; gap: 10px; flex-wrap: wrap; margin: 12px 0; }
.hs { min-width: 132px; padding: 9px 13px; border: 1px solid var(--border); border-radius: 8px; background: #f8fbff; }
.hs .l { font-size: 12px; color: var(--muted); }
.hs .v { font-size: 18px; font-weight: 600; color: var(--brand-dark); margin-top: 3px; }
.hs .v small { font-size: 11px; color: #9ca3af; font-weight: 400; }
.hs .v em { font-style: normal; }
.hs .v em.bad { color: #dc2626; }
.toolbar { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; }
.tb-right { margin-left: auto; display: flex; gap: 8px; }
.hist-table :deep(.row-fail) { background: #fef6f6; }
.hist-table :deep(.el-table__row) { cursor: pointer; }
.fail-reason { color: #dc2626; font-size: 12px; border-bottom: 1px dashed #dc2626; }
.null-tag { color: #9ca3af; font-size: 12px; }
.pager { display: flex; align-items: center; justify-content: flex-end; gap: 12px; margin-top: 12px; }
.pager-info { font-size: 12px; color: var(--muted); }
.detail { font-size: 13px; }
.d-row { display: flex; gap: 12px; padding: 10px 0; border-bottom: 1px dashed var(--border); }
.d-l { width: 74px; flex: none; color: var(--muted); font-size: 12px; padding-top: 2px; }
.d-v { flex: 1; min-width: 0; }
.d-v.strong { font-weight: 600; color: #111827; }
.d-meta { font-size: 12px; color: #9ca3af; margin-left: 8px; }
.err-box { background: #fef2f2; border: 1px solid #fecaca; color: #b91c1c; border-radius: 6px;
           padding: 10px 12px; font-size: 12px; line-height: 1.7; white-space: pre-wrap; word-break: break-word; }
.sql-block { background: #0f172a; color: #e2e8f0; border-radius: 6px; padding: 12px 14px;
             font-family: Consolas, Monaco, monospace; font-size: 12px; line-height: 1.8;
             white-space: pre-wrap; word-break: break-word; }
.d-note { color: var(--muted); margin-left: 6px; }
.d-actions { display: flex; gap: 8px; margin-top: 18px; }
</style>
