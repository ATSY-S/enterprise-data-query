<template>
  <div>
    <el-tabs v-model="tab" class="page-tabs">
      <el-tab-pane label="在线评测" name="run" />
      <el-tab-pane label="评测记录" name="runs" />
      <el-tab-pane label="Badcase 回流" name="bad" />
      <el-tab-pane label="用例管理" name="cases" />
      <el-tab-pane label="质量看板" name="board" />
    </el-tabs>

    <!-- 在线评测 -->
    <div v-if="tab === 'run'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>选择评测集并运行</div>
        <div class="code-tip">逐题走完整链路（语义层提示词 → 大模型生成 SQL → 执行 → 与期望值比对），结果落库并用于质量看板。
          全量题目会逐题调用大模型，耗时数分钟，建议先用「题目上限」试跑。</div>
        <PageSkeleton v-if="dsInitial" :kpi="6" :rows="0" />
        <div v-else class="ds-grid" style="margin-top:12px">
          <div v-for="d in datasets" :key="d.key" class="ds-card" :class="{ active: dataset === d.key }" @click="dataset = d.key">
            <div class="ds-name">{{ d.label }}</div>
            <div class="ds-count">{{ d.count }} 题</div>
            <div class="ds-cats">
              <span v-for="(n, c) in d.categories" :key="c">{{ c }} {{ n }}</span>
            </div>
          </div>
        </div>
        <div v-if="!dsInitial && dataset === 'manual' && datasets.length === 0" class="empty" style="padding:20px 0">暂无可用评测集，请稍后重试或检查后端服务</div>
        <div class="flex-row" style="margin-top:16px">
          <span class="muted">题目上限</span>
          <el-input-number v-model="limit" :min="1" :max="500" :step="10" size="small" />
          <span class="muted">（留空/0 表示全量）</span>
          <el-button v-if="canManage" type="primary" :loading="running" @click="runEval">开始评测</el-button>
          <span v-else class="muted">当前角色只有查看权限，不能发起评测或维护用例</span>
          <span v-if="running" class="muted">评测进行中，逐题调用模型，请耐心等待…</span>
        </div>
      </div>

      <div v-if="result" class="card">
        <div class="card-title"><span class="bar"></span>本次结果 · {{ result.dataset_label }}
          <el-tag size="small" :type="result.accuracy >= 0.8 ? 'success' : result.accuracy >= 0.6 ? 'warning' : 'danger'" style="margin-left:6px">
            准确率 {{ pct(result.accuracy) }}
          </el-tag>
        </div>
        <div class="kv-grid" style="margin-bottom:12px">
          <div class="kv-item"><div class="l">通过 / 总数</div><div class="v">{{ result.passed }}<small> / {{ result.total }}</small></div></div>
          <div class="kv-item"><div class="l">平均耗时</div><div class="v">{{ result.avg_elapsed }}<small>s</small></div></div>
          <div class="kv-item"><div class="l">自动重试次数</div><div class="v">{{ result.total_retries }}</div></div>
          <div class="kv-item"><div class="l">总用时</div><div class="v">{{ result.duration }}<small>s</small></div></div>
        </div>
        <div class="grid-2">
          <div>
            <div class="section-title">按分类</div>
            <el-table :data="result.by_category" size="small" stripe>
              <el-table-column prop="category" label="分类" />
              <el-table-column prop="passed" label="通过" width="70" />
              <el-table-column prop="total" label="总数" width="70" />
              <el-table-column label="通过率" width="90"><template #default="{row}">{{ pct(row.rate) }}</template></el-table-column>
            </el-table>
          </div>
          <div>
            <div class="section-title">失败类型分布</div>
            <el-table :data="failRows" size="small" stripe empty-text="全部通过">
              <el-table-column prop="type" label="失败类型" />
              <el-table-column prop="count" label="题数" width="80" />
            </el-table>
          </div>
        </div>
        <div class="section-title">错题明细（{{ failed.length }} 题）</div>
        <el-table :data="failed" size="small" stripe max-height="420" empty-text="没有错题">
          <el-table-column prop="question" label="问题" min-width="230" show-overflow-tooltip />
          <el-table-column prop="category" label="分类" width="110" />
          <el-table-column label="失败类型" width="120">
            <template #default="{row}"><el-tag size="small" type="danger">{{ failLabel(row.error_type) }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="expected" label="期望值" width="120" show-overflow-tooltip />
          <el-table-column prop="got" label="实际值" width="120" show-overflow-tooltip />
          <el-table-column prop="error" label="错误信息" min-width="180" show-overflow-tooltip />
          <el-table-column label="SQL" min-width="180">
            <template #default="{row}"><span class="mono">{{ row.sql || '—' }}</span></template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 评测记录 -->
    <div v-if="tab === 'runs'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>历史评测记录
          <el-button size="small" :loading="runsLoading" style="margin-left:auto" @click="loadRuns">刷新</el-button>
        </div>
        <PageSkeleton v-if="runsInitial" :rows="6" :cols="7" />
        <el-table v-else v-loading="runsLoading" :data="runs" size="small" stripe empty-text="暂无评测记录">
          <el-table-column prop="id" label="编号" width="70" />
          <el-table-column prop="ts" label="时间" width="160"><template #default="{row}">{{ fmt(row.ts) }}</template></el-table-column>
          <el-table-column prop="dataset_label" label="评测集" width="130" />
          <el-table-column prop="username" label="执行人" width="90" />
          <el-table-column label="通过/总数" width="100"><template #default="{row}">{{ row.passed }} / {{ row.total }}</template></el-table-column>
          <el-table-column label="准确率" width="100">
            <template #default="{row}"><el-tag size="small" :type="row.accuracy >= 0.8 ? 'success' : row.accuracy >= 0.6 ? 'warning' : 'danger'">{{ pct(row.accuracy) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="平均耗时" width="95"><template #default="{row}">{{ row.avg_elapsed }}s</template></el-table-column>
          <el-table-column prop="total_retries" label="重试" width="70" />
          <el-table-column label="操作" width="90">
            <template #default="{row}"><el-button link size="small" @click="openRun(row)">详情</el-button></template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- Badcase -->
    <div v-if="tab === 'bad'" v-loading="badLoading">
      <div class="card">
        <div class="card-title"><span class="bar"></span>来自负反馈的 Badcase
          <el-button size="small" :loading="badLoading" style="margin-left:auto" @click="loadBad">刷新</el-button>
        </div>
        <div class="code-tip">用户在查询页标记「没用」的问题会汇总到这里，可一键加入评测用例集，形成「线上反馈 → 评测集 → 回归验证」的闭环。</div>
        <PageSkeleton v-if="badInitial" :rows="5" :cols="5" />
        <el-table v-else :data="badcases" size="small" stripe style="margin-top:12px" empty-text="暂无待转化 Badcase">
          <el-table-column prop="question" label="问题" min-width="220" show-overflow-tooltip />
          <el-table-column prop="note" label="用户说明" min-width="150" show-overflow-tooltip />
          <el-table-column prop="username" label="反馈用户" width="95" />
          <el-table-column prop="ts" label="时间" width="160"><template #default="{row}">{{ fmt(row.ts) }}</template></el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{row}">
              <el-tag size="small" :type="row.in_eval_set ? 'success' : 'info'">{{ row.in_eval_set ? '已在用例集' : '待处理' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="canManage" label="操作" width="110">
            <template #default="{row}">
              <el-button link size="small" type="primary" :disabled="row.in_eval_set" @click="addFromBad(row)">加入用例集</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 用例管理 -->
    <div v-if="tab === 'cases'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>自定义评测用例
          <el-button v-if="canManage" size="small" type="primary" style="margin-left:auto" @click="caseOpen = true">新增用例</el-button>
          <el-button size="small" :loading="casesLoading" @click="loadCases">刷新</el-button>
        </div>
        <div class="code-tip">自定义用例作为「manual」评测集的一部分参与在线评测；期望值可填标量（数字或字符串）或留空（只要求返回非空结果）。</div>
        <PageSkeleton v-if="casesInitial" :rows="5" :cols="6" />
        <el-table v-else v-loading="casesLoading" :data="cases" size="small" stripe style="margin-top:12px" empty-text="暂无自定义用例">
          <el-table-column prop="id" label="编号" width="66" />
          <el-table-column prop="question" label="问题" min-width="220" show-overflow-tooltip />
          <el-table-column prop="expected_value" label="期望值" width="120" show-overflow-tooltip />
          <el-table-column prop="category" label="分类" width="110" />
          <el-table-column prop="source" label="来源" width="95" />
          <el-table-column prop="note" label="备注" min-width="140" show-overflow-tooltip />
          <el-table-column prop="created_at" label="创建时间" width="155"><template #default="{row}">{{ fmt(row.created_at) }}</template></el-table-column>
          <el-table-column v-if="canManage" label="操作" width="80">
            <template #default="{row}"><el-button link size="small" type="danger" @click="removeCase(row)">删除</el-button></template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 质量看板 -->
    <div v-if="tab === 'board'">
      <PageSkeleton v-if="boardInitial" :kpi="4" :rows="5" :cols="5" />
      <div v-else v-loading="boardLoading">
      <div class="kv-grid" style="margin-bottom:16px">
        <div class="kv-item"><div class="l">最近一次准确率</div><div class="v">{{ pct(board.latest?.accuracy) }}</div></div>
        <div class="kv-item"><div class="l">最近一次重试率</div>
          <div class="v">{{ board.latest ? pct(board.latest.total_retries / Math.max(1, board.latest.total)) : '—' }}</div></div>
        <div class="kv-item"><div class="l">最近一次平均耗时</div><div class="v">{{ board.latest?.avg_elapsed ?? '—' }}<small>s</small></div></div>
        <div class="kv-item"><div class="l">累计评测批次</div><div class="v">{{ board.runs?.length ?? 0 }}</div></div>
      </div>
      <div class="card">
        <div class="card-title"><span class="bar"></span>准确率趋势（按日）</div>
        <el-table v-if="board.trend?.length" :data="board.trend" size="small" stripe>
          <el-table-column prop="date" label="日期" width="120" />
          <el-table-column prop="runs" label="批次数" width="90" />
          <el-table-column label="平均准确率" width="200">
            <template #default="{row}">
              <div class="bar-line"><div class="bar-fill" :style="{ width: Math.round((row.accuracy || 0) * 100) + '%' }"></div></div>
              <span class="small">{{ pct(row.accuracy) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="重试率" width="100"><template #default="{row}">{{ pct(row.retry_rate) }}</template></el-table-column>
          <el-table-column label="平均耗时" width="100"><template #default="{row}">{{ row.avg_elapsed }}s</template></el-table-column>
          <el-table-column prop="total" label="总题数" width="90" />
        </el-table>
        <div v-else class="empty" style="padding:26px 0">还没有评测数据，先到「在线评测」跑一次</div>
      </div>
      </div>
    </div>

    <!-- 新增用例 -->
    <el-dialog v-model="caseOpen" title="新增评测用例" width="540px" append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="问题"><el-input v-model="caseForm.question" type="textarea" :rows="2" placeholder="自然语言问题" /></el-form-item>
        <el-form-item label="期望值"><el-input v-model="caseForm.expected_value" placeholder="标量结果；留空 = 只要求返回非空结果" /></el-form-item>
        <el-form-item label="参考 SQL"><el-input v-model="caseForm.expected_sql" type="textarea" :rows="2" placeholder="可选，参考 SQL" /></el-form-item>
        <el-form-item label="分类"><el-input v-model="caseForm.category" placeholder="如 销售分析 / 活动分析" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="caseForm.note" placeholder="可选" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="caseOpen = false">取消</el-button>
        <el-button type="primary" :loading="savingCase" @click="submitCase">保存</el-button>
      </template>
    </el-dialog>

    <!-- 运行详情抽屉 -->
    <el-drawer v-model="runOpen" :title="'评测详情 #' + (runDetail?.id || '')" size="760px" append-to-body>
      <div v-if="runDetail">
        <div class="flex-row" style="margin-bottom:10px">
          <el-tag type="info" size="small">{{ runDetail.dataset_label }}</el-tag>
          <el-tag :type="runDetail.accuracy >= 0.8 ? 'success' : runDetail.accuracy >= 0.6 ? 'warning' : 'danger'" size="small">{{ pct(runDetail.accuracy) }}</el-tag>
          <span class="muted">{{ runDetail.passed }} / {{ runDetail.total }} 通过 · {{ fmt(runDetail.ts) }} · {{ runDetail.username }}</span>
        </div>
        <el-table :data="runDetail.details?.results || []" size="small" stripe max-height="70vh">
          <el-table-column type="expand">
            <template #default="{row}">
              <div style="padding:6px 10px;font-size:12px">
                <div><b>期望：</b>{{ row.expected }} <b style="margin-left:12px">实际：</b>{{ row.got }}</div>
                <div v-if="row.error" style="color:#dc2626;margin-top:4px">错误：{{ row.error }}</div>
                <div class="sql-block" style="margin-top:6px">{{ row.sql || '（未生成 SQL）' }}</div>
              </div>
            </template>
          </el-table-column>
          <el-table-column label="结果" width="70">
            <template #default="{row}"><el-tag size="small" :type="row.passed ? 'success' : 'danger'">{{ row.passed ? '通过' : '失败' }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="question" label="问题" min-width="220" show-overflow-tooltip />
          <el-table-column prop="category" label="分类" width="110" />
          <el-table-column label="失败类型" width="110">
            <template #default="{row}"><span v-if="!row.passed">{{ failLabel(row.error_type) }}</span></template>
          </el-table-column>
          <el-table-column prop="retries" label="重试" width="60" />
          <el-table-column label="耗时" width="70"><template #default="{row}">{{ row.elapsed }}s</template></el-table-column>
        </el-table>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader, currentUser } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const tab = ref('run')
const dsInitial = ref(true), runsInitial = ref(true), badInitial = ref(true), casesInitial = ref(true), boardInitial = ref(true)
const canManage = computed(() => {
  const u = currentUser()
  return u?.role === 'admin' || (u?.permissions || []).some(p => p === '*' || p === 'eval:manage')
})
const datasets = ref([]), dataset = ref('manual'), limit = ref(20)
const running = ref(false), result = ref(null)
const runs = ref([]), runsLoading = ref(false), runOpen = ref(false), runDetail = ref(null)
const badcases = ref([]), badLoading = ref(false)
const cases = ref([]), casesLoading = ref(false), caseOpen = ref(false), savingCase = ref(false)
const caseForm = ref({ question: '', expected_value: '', expected_sql: '', category: 'badcase', note: '' })
const board = ref({}), boardLoading = ref(false)

const FAIL_LABELS = { wrong_result: '结果不符', execution: '执行失败', sql_error: 'SQL 错误', empty_result: '空结果',
  exception: '异常', llm: '模型生成失败', no_sql: '未生成 SQL', timeout: '超时' }
const pct = v => v == null ? '—' : (Math.round(Number(v) * 1000) / 10) + '%'
const fmt = v => v ? String(v).replace('T', ' ').slice(0, 19) : '—'
const failLabel = t => FAIL_LABELS[t] || t || '未知'
const failRows = computed(() => Object.entries(result.value?.fail_reasons || {}).map(([type, count]) => ({ type: failLabel(type), count })))
const failed = computed(() => (result.value?.results || []).filter(x => !x.passed))

async function loadDatasets() {
  try {
    const r = await axios.get('/api/eval/datasets', { headers: authHeader() })
    datasets.value = r.data?.data ?? []
  } catch (e) { ElMessage.error('加载评测集失败：' + (e.message || '')) }
  finally { dsInitial.value = false }
}
async function runEval() {
  if (!dataset.value) { ElMessage.warning('请选择评测集'); return }
  const ds = datasets.value.find(d => d.key === dataset.value)
  const n = limit.value ? Math.min(limit.value, ds?.count || limit.value) : (ds?.count || 0)
  try {
    await ElMessageBox.confirm(`将评测「${ds?.label || dataset.value}」${n} 题，逐题调用大模型，可能耗时数分钟且消耗 Token。确定开始？`, '开始评测', { type: 'warning' })
  } catch { return }
  running.value = true
  try {
    const r = await axios.post('/api/eval/run', { dataset: dataset.value, limit: limit.value || null }, { headers: authHeader() })
    result.value = r.data?.data ?? {}
    ElMessage.success(`评测完成：${result.value.passed}/${result.value.total} 通过`)
    if (tab.value === 'runs') loadRuns()
  } catch (e) { ElMessage.error('评测失败：' + (e.message || '')) }
  finally { running.value = false }
}

async function loadRuns() {
  runsLoading.value = true
  try { const r = await axios.get('/api/eval/runs', { headers: authHeader() }); runs.value = r.data?.data ?? [] } catch (e) { ElMessage.error(e.message) }
  finally { runsLoading.value = false; runsInitial.value = false }
}
async function openRun(row) {
  try {
    const r = await axios.get(`/api/eval/runs/${row.id}`, { headers: authHeader() })
    const d = r.data?.data ?? {}
    runDetail.value = { ...d, dataset_label: d.dataset_label || row.dataset_label }
    runOpen.value = true
  } catch (e) { ElMessage.error(e.message || '加载失败') }
}

async function loadBad() {
  badLoading.value = true
  try { const r = await axios.get('/api/eval/badcases', { headers: authHeader() }); badcases.value = r.data?.data ?? [] } catch (e) { ElMessage.error(e.message) }
  finally { badLoading.value = false; badInitial.value = false }
}
function addFromBad(row) {
  caseForm.value = { question: row.question, expected_value: '', expected_sql: row.expected_sql || row.sql || '',
    category: 'badcase', note: row.note || '' }
  caseOpen.value = true
}

async function loadCases() {
  casesLoading.value = true
  try { const r = await axios.get('/api/eval/cases', { headers: authHeader() }); cases.value = r.data?.data ?? [] } catch (e) { ElMessage.error(e.message) }
  finally { casesLoading.value = false; casesInitial.value = false }
}
async function submitCase() {
  if (!caseForm.value.question.trim()) { ElMessage.warning('请填写问题'); return }
  savingCase.value = true
  try {
    await axios.post('/api/eval/cases', caseForm.value, { headers: authHeader() })
    ElMessage.success('用例已保存')
    caseOpen.value = false
    caseForm.value = { question: '', expected_value: '', expected_sql: '', category: 'badcase', note: '' }
    loadCases(); loadBad()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { savingCase.value = false }
}
async function removeCase(row) {
  try {
    await ElMessageBox.confirm('确定删除这条评测用例？', '删除用例', { type: 'warning' })
    await axios.delete(`/api/eval/cases/${row.id}`, { headers: authHeader() })
    ElMessage.success('已删除'); loadCases()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '删除失败') }
}

async function loadBoard() {
  boardLoading.value = true
  try { const r = await axios.get('/api/eval/dashboard', { headers: authHeader() }); board.value = r.data?.data ?? {} } catch (e) { ElMessage.error(e.message) }
  finally { boardLoading.value = false; boardInitial.value = false }
}

watch(tab, t => {
  if (t === 'runs') loadRuns()
  if (t === 'bad') loadBad()
  if (t === 'cases') loadCases()
  if (t === 'board') loadBoard()
})
onMounted(loadDatasets)
</script>

<style scoped>
.ds-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 10px; }
.ds-card { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; cursor: pointer; background: var(--card); transition: .15s; }
.ds-card:hover { border-color: var(--brand); }
.ds-card.active { border-color: var(--brand); background: #eff6ff; box-shadow: 0 0 0 2px rgba(37,99,235,.12); }
html[data-theme="dark"] .ds-card.active { background: #12243f; }
.ds-name { font-size: 13px; font-weight: 600; }
.ds-count { font-size: 20px; font-weight: 600; color: var(--brand-dark); margin: 4px 0; }
.ds-cats { font-size: 11px; color: var(--muted); display: flex; flex-wrap: wrap; gap: 2px 8px; }
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
@media (max-width: 1000px) { .grid-2 { grid-template-columns: 1fr; } }
.mono { font-family: Consolas, Monaco, monospace; font-size: 11px; }
.bar-line { display: inline-block; width: 100px; height: 9px; background: #eef2f7; border-radius: 5px; vertical-align: middle; overflow: hidden; margin-right: 6px; }
.bar-fill { height: 100%; background: linear-gradient(90deg, #60a5fa, #2563eb); border-radius: 5px; }
</style>
