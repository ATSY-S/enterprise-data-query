<template>
  <div class="chat-layout">
    <!-- 会话侧栏 -->
    <aside class="conv-side">
      <div class="conv-head">
        <span>多轮会话</span>
        <el-button size="small" type="primary" plain @click="newConversation">＋ 新会话</el-button>
      </div>
      <div class="conv-tip">选中会话后追问可沿用上下文（如「那华东呢」「按月份再看」）。</div>
      <div class="conv-list">
        <div v-if="convsLoading" class="conv-skeleton">
          <el-skeleton animated>
            <template #template>
              <el-skeleton-item v-for="i in 5" :key="i" variant="text"
                                style="width:100%;height:22px;margin-bottom:12px;border-radius:6px" />
            </template>
          </el-skeleton>
        </div>
        <div v-else-if="!convs.length" class="conv-empty">暂无历史会话</div>
        <div v-for="c in convs" :key="c.id" class="conv-item" :class="{ active: activeConv === c.id }" @click="openConversation(c)">
          <div class="conv-title" :title="c.title">{{ c.title }}</div>
          <div class="conv-meta">
            <span>{{ fmtConv(c.updated_at) }}</span>
            <span class="conv-actions">
              <el-icon class="conv-act" title="重命名会话" @click.stop="renameConversation(c)"><Edit /></el-icon>
              <el-icon class="conv-del" title="删除会话" @click.stop="removeConversation(c)"><Delete /></el-icon>
            </span>
          </div>
        </div>
      </div>
      <div class="conv-foot" v-if="activeConv">
        <el-tag size="small" type="success">当前会话 #{{ activeConv }}</el-tag>
        <el-button link size="small" @click="newConversation">退出当前会话</el-button>
      </div>
    </aside>

    <div class="chat-wrap">
      <div class="quick">
        <template v-if="!messages.length">
          <template v-for="g in groupedExamples" :key="g.category">
            <span class="quick-cat">{{ g.category }}</span>
            <el-button v-for="q in g.items" :key="q" size="small" plain @click="send(q)">{{ q }}</el-button>
          </template>
        </template>
        <el-popover v-else v-model:visible="exOpen" placement="bottom-start" :width="380" trigger="click">
          <template #reference>
            <el-button size="small" plain>示例问题 ▾</el-button>
          </template>
          <div class="ex-pop">
            <template v-for="g in groupedExamples" :key="g.category">
              <div class="ex-cat">{{ g.category }}</div>
              <el-button v-for="q in g.items" :key="q" size="small" plain class="ex-btn"
                         @click="exOpen = false; send(q)">{{ q }}</el-button>
            </template>
          </div>
        </el-popover>
        <el-tooltip placement="bottom-end"
                    content="关闭：生成 SQL 后直接执行出结果。开启：只生成 SQL 先给你看，确认或修改后再执行（适合高价值分析或需要留痕的场景）。">
          <el-switch v-model="confirmMode" size="small" active-text="先看 SQL 再执行" style="margin-left:auto" />
        </el-tooltip>
      </div>
      <div class="chat-box" ref="box">
        <div v-if="!messages.length" class="empty">
          <div style="font-size:32px;margin-bottom:8px">◈</div>
          向系统提问，例如「各品类的销售额是多少？」<br>
          系统会自动生成 SQL、查询数据库、给出图表、自动洞察与结论<br>
          <span class="muted">支持多轮追问、口径溯源、结果内筛选、收藏、只读分享与 Word / PDF 报告导出</span>
        </div>
        <div v-for="(m,i) in messages" :key="i" class="msg" :class="m.role">
          <div class="avatar">{{ m.role==='user' ? 'U' : 'D' }}</div>
          <div class="body">
            <div>{{ m.content }}</div>

            <!-- 执行中：实时步骤 -->
            <div v-if="m.loading" class="step-loading">
              <span class="spin"></span>
              <span>{{ m.stepText || '正在理解问题…' }}</span>
              <span v-if="m.steps?.length" class="muted">已执行 {{ m.steps.length }} 步</span>
            </div>
            <div v-if="m.steps?.length && m.loading" class="step-chips">
              <el-tag v-for="(s,si) in m.steps" :key="si" size="small" :type="s.status==='fail'||s.status==='blocked' ? 'danger' : 'success'">
                {{ s.step }} · {{ fmtMs(s.elapsed_ms) }}
              </el-tag>
            </div>

            <!-- 还原的历史会话消息 -->
            <template v-if="m.restored">
              <div v-if="m.sql" class="sql-wrap" style="margin-top:8px">
                <el-button link size="small" @click="m.sqlOpen = !m.sqlOpen">{{ m.sqlOpen ? '收起 SQL' : '查看 SQL' }}</el-button>
                <div v-if="m.sqlOpen" class="sql-block">{{ m.sql }}</div>
              </div>
              <div v-if="m.role==='ai'" class="restored-tip">历史会话仅保留问答文本与 SQL，完整结果请到「查询历史」查看。</div>
            </template>

            <!-- 歧义澄清 -->
            <div v-if="m.clarify" class="clarify-box">
              <div class="clarify-title">请补充更明确的查询对象：</div>
              <div class="clarify-opts">
                <el-button v-for="opt in m.clarify.options" :key="opt" size="small" @click="send(opt)">{{ opt }}</el-button>
              </div>
            </div>

            <template v-if="m.role==='ai' && m.result">
              <div class="meta" v-if="!m.result.pending">
                <span>SQL {{ m.result.success ? '执行成功' : '执行失败' }}</span>
                <span v-if="m.result.elapsed != null">耗时 {{ m.result.elapsed }}s</span>
                <span>自动重试 {{ m.result.retries ?? 0 }} 次</span>
                <span>{{ m.result.row_count ?? 0 }} 行结果</span>
                <span v-if="m.result.context_used" class="ctx-badge">已结合上下文</span>
                <el-button link size="small" class="sql-toggle" @click="m.sqlOpen = !m.sqlOpen">
                  {{ m.sqlOpen ? '收起 SQL' : '查看 SQL' }}
                </el-button>
              </div>
              <!-- 口径溯源 -->
              <div v-if="traceNames(m.result).length" class="trace-line">
                <span class="muted">口径/术语命中：</span>
                <el-tag v-for="t in traceNames(m.result)" :key="t" size="small" type="info">{{ t }}</el-tag>
                <span v-if="m.result.masked_columns?.length" class="muted" style="margin-left:6px">已脱敏：{{ m.result.masked_columns.join('、') }}</span>
              </div>
              <div v-if="m.steps?.length && !m.loading" class="step-collapse">
                <el-button link size="small" @click="m.stepsOpen = !m.stepsOpen">
                  {{ m.stepsOpen ? '收起执行步骤' : '执行步骤（' + m.steps.length + ' 步）' }}
                </el-button>
                <div v-if="m.stepsOpen" class="step-list">
                  <div v-for="(s,si) in m.steps" :key="si" class="step-row">
                    <el-tag size="small" :type="s.status==='fail'||s.status==='blocked' ? 'danger' : 'success'">{{ si + 1 }}</el-tag>
                    <b>{{ s.step }}</b>
                    <span class="muted">{{ fmtMs(s.elapsed_ms) }}</span>
                    <span class="step-detail" :title="s.detail">{{ s.detail }}</span>
                  </div>
                </div>
              </div>
              <div v-if="m.sqlOpen || m.result.pending" class="sql-wrap">
                <template v-if="m.sqlEdit">
                  <el-input v-model="m.sqlDraft" type="textarea" :autosize="{ minRows: 4, maxRows: 12 }"
                            placeholder="修改 SQL 后执行（仅允许只读查询）" />
                  <div class="sql-edit-bar">
                    <el-button type="primary" size="small" :loading="m.executing" @click="executeEdited(m)">执行修改后的 SQL</el-button>
                    <el-button size="small" :disabled="m.executing" @click="m.sqlEdit = false">取消</el-button>
                    <span class="muted">仍会经过只读校验、表白名单与行级权限</span>
                  </div>
                </template>
                <template v-else>
                  <div class="sql-block">{{ m.result.sql }}</div>
                  <div class="sql-tools">
                    <el-button link size="small" @click="copySql(m.result.sql)">复制</el-button>
                    <el-button link size="small" @click="startSqlEdit(m)">编辑 SQL</el-button>
                  </div>
                </template>
              </div>
              <div v-if="m.result.pending" style="margin-top:8px">
                <el-button type="primary" size="small" :loading="m.executing" @click="confirmExecute(m)">确认执行这条 SQL</el-button>
                <el-button size="small" @click="m.result = null">取消</el-button>
              </div>

              <!-- 自动洞察 -->
              <div v-if="m.result.insights?.length" class="insight-box">
                <div class="insight-head">自动洞察</div>
                <div v-for="(it,ii) in m.result.insights" :key="ii" class="insight-line">
                  <el-tag size="small" type="info" class="insight-kind">{{ it.title }}</el-tag>
                  <span>{{ it.text }}</span>
                </div>
              </div>

              <!-- 单值指标卡 -->
              <div v-if="!m.result.chart?.available && m.result.chart?.kpi" class="kpi-row">
                <div v-for="(v,k) in m.result.chart.kpi" :key="k" class="kpi-card">
                  <div class="kpi-label">{{ k }}</div>
                  <div class="kpi-value">
                    {{ kpiText(m.result, k, v) }}<span v-if="m.result.chart.kpi_unit" class="kpi-unit">{{ m.result.chart.kpi_unit }}</span>
                  </div>
                </div>
              </div>
              <ChartView v-if="m.result.chart?.available" :chart="m.result.chart"
                         :drill="m.result.drill" @drill="p => onDrill(m, p)" />
              <div v-else-if="m.result.chart && !m.result.chart.kpi" class="chart-skip">
                未出图：{{ m.result.chart.reason }}
              </div>
              <div v-if="m.result.drill" class="drill-bar" :ref="el => (drillEls[i] = el)">
                <span class="drill-chip">
                  已筛选：<b>{{ drillText(m.result.drill) }}</b>
                  <span class="drill-count">{{ rowTotal(m.result) }} 行</span>
                </span>
                <span v-if="!rowTotal(m.result)" class="drill-empty">图表里这一项在原始结果中没有对应行</span>
                <el-button link size="small" @click="clearDrill(m)">显示全部 {{ m.result.data.length }} 行</el-button>
              </div>

              <!-- 结果工具栏：列显示 / 结果内筛选 -->
              <div v-if="showTable(m.result)" class="tbl-tool">
                <el-popover placement="bottom-start" :width="230" trigger="click">
                  <template #reference>
                    <el-button size="small">列显示（{{ visibleCols(m.result).length }}/{{ m.result.columns.length }}）</el-button>
                  </template>
                  <div class="col-pop">
                    <div v-for="c in m.result.columns" :key="c" class="col-item">
                      <el-checkbox :model-value="!(m.result.colHidden || {})[c]" @change="v => toggleCol(m.result, c, v)">
                        {{ m.result.column_labels?.[c] || c }}
                      </el-checkbox>
                    </div>
                    <el-button link size="small" @click="m.result.colHidden = {}">恢复全部列</el-button>
                  </div>
                </el-popover>
                <el-input v-model="m.result.rowKw" size="small" placeholder="在结果内筛选（任一词匹配）" clearable style="width:210px" />
                <el-button link size="small" @click="m.result.rowKw = ''; m.result.drill = null">清除筛选</el-button>
                <span class="muted">当前显示 {{ rowTotal(m.result) }} / {{ m.result.data.length }} 行</span>
              </div>

              <table v-if="showTable(m.result) && rowTotal(m.result) > 0" class="data">
                <thead><tr><th v-for="c in visibleCols(m.result)" :key="c" :class="{ num: isNumCol(m.result,c) }"
                               @click="sortBy(m.result, c)">
                  {{ m.result.column_labels?.[c] || c }}<span v-if="m.result.sortKey===c" class="sort-mark">{{ m.result.sortDir>0?'▲':'▼' }}</span>
                </th></tr></thead>
                <tbody><tr v-for="(row,ri) in pagedRows(m.result)" :key="ri">
                  <td v-for="c in visibleCols(m.result)" :key="c" :class="{ num: isNumCol(m.result,c) }">
                    <span v-if="isBlank(row[c])" class="null">—</span>
                    <template v-else>{{ cellText(row[c], colKind(m.result,c), m.result.colDecimals?.[c]) }}</template>
                  </td>
                </tr></tbody>
              </table>
              <div v-else-if="showTable(m.result) && !m.result.data.length && !m.result.emptyResult" class="chart-skip">
                没有返回明细行。
              </div>
              <div v-else-if="showTable(m.result) && !rowTotal(m.result)" class="chart-skip">
                当前筛选条件下没有匹配的行，点「清除筛选」查看全部。
              </div>
              <div v-if="rowTotal(m.result) > 20" class="pager">
                <span class="pager-info">共 {{ rowTotal(m.result) }} 行<template v-if="m.result.drill">（原 {{ m.result.row_count }} 行）</template></span>
                <el-pagination
                  :current-page="m.result.page || 1"
                  :page-size="m.result.pageSize || 20"
                  :page-sizes="PAGE_SIZES"
                  :total="rowTotal(m.result)"
                  layout="sizes, prev, pager, next, jumper"
                  size="small" background
                  @current-change="p => (m.result.page = p)"
                  @size-change="s => { m.result.pageSize = s; m.result.page = 1 }" />
              </div>
              <div v-if="m.result.truncated" class="truncate-tip">
                结果超过单次返回上限，已截断为前 {{ m.result.row_count }} 行（共 {{ m.result.total_rows }} 行）。请加时间或维度条件缩小范围。
              </div>

              <!-- 结果操作 -->
              <div v-if="!m.result.pending && m.result.success" class="res-actions">
                <el-button size="small" @click="download(m.result.export_path)" v-if="m.result.export_path">下载 Excel</el-button>
                <el-button size="small" :loading="m.result.reportBusy" @click="exportReport(m, 'docx')">生成 Word 报告</el-button>
                <el-button size="small" :loading="m.result.reportBusy" @click="exportReport(m, 'pdf')">生成 PDF 报告</el-button>
                <el-button size="small" @click="addFavorite(m)">收藏问题</el-button>
                <el-button size="small" type="primary" plain @click="shareResult(m)">生成只读分享</el-button>
                <el-button size="small" :loading="loading" title="跳过结果缓存，重新调用模型生成并执行" @click="send(m.question || m.result.question, { refresh: true })">重新生成</el-button>
              </div>

              <!-- 结果反馈 -->
              <div v-if="canRate(m.result)" class="fb">
                <template v-if="!isRated(m.result)">
                  <span class="fb-ask">这条结果有用吗？</span>
                  <el-button size="small" :loading="m.result.fbSaving" @click="rate(m, true)">有用</el-button>
                  <el-button size="small" @click="m.fbOpen = !m.fbOpen">没用</el-button>
                </template>
                <template v-else>
                  <span class="fb-done" :class="m.result.feedback ? 'good' : 'bad'">
                    {{ m.result.feedback ? '已标记：有用' : '已标记：没用' }}
                  </span>
                  <span v-if="m.result.feedback_note" class="fb-note">「{{ m.result.feedback_note }}」</span>
                  <el-button link size="small" @click="m.result.feedback = null">修改</el-button>
                </template>
                <div v-if="m.fbOpen" class="fb-box">
                  <el-input v-model="m.fbNote" size="small" maxlength="200" show-word-limit
                            placeholder="哪里不对？可不填。例如：口径不对 / 少了一个筛选条件 / 结果和实际不符"
                            @keydown.enter="rate(m, false)" />
                  <el-button size="small" type="primary" :loading="m.result.fbSaving" @click="rate(m, false)">提交</el-button>
                  <el-button size="small" @click="m.fbOpen = false">取消</el-button>
                </div>
              </div>
            </template>
          </div>
        </div>
      </div>
      <div class="input-bar">
        <el-input v-model="input" type="textarea" :rows="2" placeholder="请输入您想查询的数据问题...（Ctrl + Enter 发送）" @keydown.enter.ctrl="send()" />
        <el-button type="primary" :loading="loading" style="height:56px;width:100px" @click="send()">发送</el-button>
      </div>
    </div>

    <!-- 分享链接 -->
    <el-dialog v-model="shareOpen" title="只读分享链接已生成" width="520px" append-to-body>
      <div class="code-tip">分享的是当前结果的只读快照（已脱敏），无需登录即可查看；链接过期或被撤销后失效。</div>
      <div class="flex-row" style="margin-top:12px">
        <el-input :model-value="shareLink" size="small" readonly />
        <el-button size="small" type="primary" @click="copyShare">复制</el-button>
        <el-button size="small" @click="openShare">打开</el-button>
      </div>
      <div class="muted" style="margin-top:8px">有效期至 {{ shareExpire || '—' }}</div>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, nextTick, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import ChartView from '../components/ChartView.vue'
import { authHeader } from '../auth'

const messages = ref([])
const input = ref('')
const loading = ref(false)
const box = ref(null)
const confirmMode = ref(false)
const exOpen = ref(false)
const defaultQuestions = ['各品类的销售额分别是多少？', '核销率最高的3个活动是哪几个？', '2025年月度销售额趋势，画折线图']
const examples = ref(defaultQuestions.map(q => ({ category: '示例', question: q })))
const groupedExamples = computed(() => {
  const map = {}
  for (const e of examples.value) {
    const c = e.category || '示例'
    ;(map[c] = map[c] || []).push(e.question)
  }
  return Object.entries(map).map(([category, items]) => ({ category, items }))
})

// ---- 会话 ----
const convs = ref([])
const convsLoading = ref(true)
const activeConv = ref(null)
const fmtConv = v => {
  if (!v) return ''
  const s = String(v).replace('T', ' ')
  return s.slice(5, 16)
}
async function loadConversations() {
  try {
    const r = await axios.get('/api/conversations', { headers: authHeader() })
    convs.value = r.data?.data ?? []
  } catch {}
  finally { convsLoading.value = false }
}
function newConversation() {
  activeConv.value = null
  messages.value = []
  input.value = ''
  nextTick(() => document.querySelector('.input-bar textarea')?.focus())
}
async function openConversation(c) {
  if (loading.value) { ElMessage.warning('当前查询执行中，请稍候'); return }
  try {
    const r = await axios.get(`/api/conversations/${c.id}`, { headers: authHeader() })
    const d = r.data?.data ?? {}
    activeConv.value = c.id
    messages.value = (d.messages || []).map(m => ({
      role: m.role === 'user' ? 'user' : 'ai',
      content: m.content,
      sql: m.sql || '',
      sqlOpen: false,
      restored: true,
    }))
    if (!messages.value.length) messages.value.push({ role: 'ai', content: '该会话还没有消息，直接输入问题继续追问吧。' })
    await nextTick()
    box.value?.scrollTo({ top: box.value.scrollHeight })
  } catch (e) { ElMessage.error(e.message || '打开会话失败') }
}
async function renameConversation(c) {
  try {
    const { value } = await ElMessageBox.prompt('输入新的会话名称（最多 60 字）', '重命名会话', {
      inputValue: c.title || '',
      inputValidator: v => (v && v.trim() ? true : '名称不能为空'),
    })
    const title = value.trim().slice(0, 60)
    await axios.put(`/api/conversations/${c.id}`, { title }, { headers: authHeader() })
    c.title = title
    ElMessage.success('会话已重命名')
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '重命名失败') }
}
async function removeConversation(c) {
  try {
    await ElMessageBox.confirm(`确定删除会话「${c.title}」及其消息记录？`, '删除会话', { type: 'warning' })
    await axios.delete(`/api/conversations/${c.id}`, { headers: authHeader() })
    if (activeConv.value === c.id) newConversation()
    loadConversations()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '删除失败') }
}

// 空结果有两种：0 行，以及聚合查询返回一行全 NULL（如“最近 30 天客单价”）。
function isEmptyResult(d) {
  if (!d?.success) return false
  const rows = d.data || []
  if (!d.row_count) return true
  return rows.length > 0 && rows.every(row => Object.values(row).every(v => v === null || v === ''))
}
const fmtMs = ms => ms >= 1000 ? (Math.round(ms / 100) / 10) + 's' : Math.round(ms || 0) + 'ms'
function traceNames(d) {
  const t = d?.semantic_trace || {}
  const names = []
  for (const m of (t.metrics || [])) names.push('指标:' + m.name)
  for (const x of (t.dimensions || [])) names.push('维度:' + x.name)
  for (const x of (t.terms || [])) names.push(x.name)
  return names.slice(0, 8)
}

// SSE 流式：解析 event: start / step / result / error
async function streamQuery(payload, onStep) {
  const resp = await fetch('/api/query/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeader() },
    body: JSON.stringify(payload),
  })
  if (!resp.ok || !resp.body) {
    let msg = `请求失败（${resp.status}）`
    try { const j = await resp.json(); if (j?.message) msg = j.message } catch {}
    const err = new Error(msg); err.fromServer = resp.status < 500; throw err
  }
  const reader = resp.body.getReader()
  const dec = new TextDecoder()
  let buf = '', result = null, gotAny = false
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    let idx
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, idx); buf = buf.slice(idx + 2)
      let ev = 'message', data = ''
      for (const line of chunk.split('\n')) {
        if (line.startsWith('event:')) ev = line.slice(6).trim()
        else if (line.startsWith('data:')) data += line.slice(5).trim()
      }
      if (!data) continue
      let parsed
      try { parsed = JSON.parse(data) } catch { continue }
      gotAny = true
      if (ev === 'step') onStep?.(parsed)
      else if (ev === 'result') result = parsed
      else if (ev === 'error') { const e = new Error(parsed.message || '查询处理失败'); e.fromServer = true; throw e }
    }
  }
  if (!result) {
    const e = new Error('未收到查询结果')
    if (gotAny) e.fromServer = true
    throw e
  }
  return result
}

async function send(preset, opts = {}) {
  const q = (preset || input.value).trim()
  if (!q || loading.value) return
  messages.value.push({ role: 'user', content: q })
  input.value = ''
  loading.value = true
  const holder = { role: 'ai', content: '', loading: true, steps: [], stepText: '正在理解问题…', question: q }
  messages.value.push(holder)
  const m = messages.value[messages.value.length - 1]
  scrollBottom()
  const payload = { question: q, want_chart: true, want_insights: true, clarify: true }
  if (activeConv.value) payload.conversation_id = activeConv.value
  if (opts.refresh) payload.refresh = true
  try {
    if (confirmMode.value) {
      const r = await axios.post('/api/preview', { question: q }, { headers: authHeader() })
      const d = r.data?.data ?? r.data
      m.loading = false
      if (d.success === false) {
        m.content = d.message || '模型没有生成可执行的 SQL'
      } else {
        m.content = '已生成 SQL，请确认后执行：'
        m.result = { ...d, pending: true }
        m.sqlOpen = true
      }
    } else {
      const onStep = step => {
        m.steps.push(step)
        if (step.detail) m.stepText = `${step.step}…`
      }
      let d
      try {
        d = await streamQuery(payload, onStep)
      } catch (streamErr) {
        if (streamErr.fromServer || m.steps.length) throw streamErr
        // 流式通道不可用时回退为普通请求
        const r = await axios.post('/api/query', payload, { headers: authHeader() })
        d = r.data?.data ?? r.data
      }
      finishResult(m, d)
    }
  } catch (e) {
    m.loading = false
    m.content = '请求失败：' + (e.message || '未知错误')
  } finally {
    loading.value = false
    await nextTick()
    scrollResultToChart()
  }
}

function finishResult(m, d) {
  m.loading = false
  if (d.clarify) {
    m.clarify = d.clarify
    m.content = d.message || '请补充更明确的查询对象。'
    m.steps = []
    return
  }
  if (d.conversation_id && d.conversation_id !== activeConv.value) {
    activeConv.value = d.conversation_id
    loadConversations()
  }
  d.emptyResult = isEmptyResult(d)
  d.colHidden = {}
  d.rowKw = ''
  d.page = 1
  setColKinds(d)
  m.steps = d.steps || m.steps || []
  m.question = d.question || m.question
  m.result = d
  m.content = d.success
    ? (d.emptyResult ? (d.message || '查询完成，没有匹配的数据。') : '已查询完成，结果如下：')
    : (d.advice || '查询失败：' + (d.message || ''))
}

function startSqlEdit(msg) {
  msg.sqlDraft = msg.result?.sql || ''
  msg.sqlEdit = true
}

async function executeEdited(msg) {
  const sql = (msg.sqlDraft || '').trim()
  if (!sql) { ElMessage.warning('SQL 不能为空'); return }
  msg.executing = true
  try {
    const r = await axios.post('/api/execute', {
      question: msg.question || msg.result?.question || '人工编辑 SQL',
      sql, want_chart: true,
    }, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    d.colHidden = {}; d.rowKw = ''; d.page = 1
    d.emptyResult = isEmptyResult(d)
    setColKinds(d)
    msg.sqlEdit = false
    msg.steps = []
    msg.result = d
    msg.question = d.question || msg.question
    msg.content = d.success
      ? (d.emptyResult ? (d.message || '执行完成，没有匹配的数据。') : '已按修改后的 SQL 执行完成：')
      : ('执行失败：' + (d.advice || d.message))
    if (activeConv.value) loadConversations()
  } catch (e) {
    ElMessage.error(e.message || '执行失败')
  } finally {
    msg.executing = false
  }
}

async function confirmExecute(msg) {
  msg.executing = true
  try {
    const r = await axios.post('/api/execute', { question: msg.result.question, sql: msg.result.sql, want_chart: true }, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    d.colHidden = {}; d.rowKw = ''; d.page = 1
    d.emptyResult = isEmptyResult(d)
    setColKinds(d)
    msg.result = d
    msg.content = d.success
      ? (d.emptyResult ? (d.message || '执行完成，没有匹配的数据。') : '已按确认的 SQL 执行完成：')
      : ('执行失败：' + (d.advice || d.message))
    if (activeConv.value) loadConversations()
  } catch (e) {
    msg.content = '执行请求失败：' + (e.message || '')
  } finally {
    msg.executing = false
  }
}

function scrollBottom() {
  nextTick(() => box.value?.scrollTo({ top: box.value.scrollHeight, behavior: 'smooth' }))
}
function scrollResultToChart() {
  const cards = box.value?.querySelectorAll('.chart-card')
  const last = cards?.[cards.length - 1]
  if (last) last.scrollIntoView({ behavior: 'smooth', block: 'center' })
  else box.value?.scrollTo({ top: box.value.scrollHeight, behavior: 'smooth' })
}

// ---- 反馈 ----
function canRate(d) { return !!d && !d.pending && d.success === true && !!d.history_id }
function isRated(d) { return d?.feedback === true || d?.feedback === false }
async function rate(m, useful) {
  const d = m.result
  if (!d || d.fbSaving) return
  const note = useful ? '' : (m.fbNote || '').trim()
  d.fbSaving = true
  try {
    const r = await axios.post('/api/feedback', { history_id: d.history_id, useful, note }, { headers: authHeader() })
    const res = r.data?.data ?? r.data
    d.feedback = res.feedback
    d.feedback_note = res.feedback_note || ''
    m.fbOpen = false
    ElMessage.success(useful ? '已记录，谢谢' : '已记录，这条会作为待改进样本')
  } catch (e) {
    ElMessage.error(e?.message || '反馈没提交成功，请稍后重试')
  } finally { d.fbSaving = false }
}

// ---- 结果操作：报告 / 收藏 / 分享 ----
async function exportReport(m, format) {
  const d = m.result
  if (!d || d.reportBusy) return
  d.reportBusy = true
  try {
    const r = await axios.post('/api/report', {
      question: d.question || m.content, sql: d.sql || '', columns: d.columns || [], data: d.data || [],
      format, insights: d.insights || [],
    }, { headers: authHeader() })
    const res = r.data?.data ?? r.data
    if (res.success) {
      ElMessage.success((format === 'pdf' ? 'PDF' : 'Word') + ' 报告已生成，开始下载')
      await download(res.path)
    } else { ElMessage.error(res.message || '报告生成失败') }
  } catch (e) { ElMessage.error(e.message || '报告生成失败') }
  finally { d.reportBusy = false }
}
async function addFavorite(m) {
  try {
    const q = m.result?.question || (messages.value[messages.value.indexOf(m) - 1]?.content) || ''
    if (!q) { ElMessage.warning('没有可收藏的问题'); return }
    await axios.post('/api/favorites', { question: q }, { headers: authHeader() })
    ElMessage.success('已收藏，可在「我的收藏」中查看')
  } catch (e) { ElMessage.error(e.message || '收藏失败') }
}
const shareOpen = ref(false), shareLink = ref(''), shareExpire = ref('')
async function shareResult(m) {
  const d = m.result
  try {
    const r = await axios.post('/api/share', {
      payload: { question: d.question, sql: d.sql, columns: d.columns, column_labels: d.column_labels, data: d.data,
        row_count: d.row_count, chart: d.chart, insights: d.insights || [], semantic_trace: d.semantic_trace || {},
        masked_columns: d.masked_columns || [] },
      history_id: d.history_id || null,
    }, { headers: authHeader() })
    const res = r.data?.data ?? r.data
    shareLink.value = `${window.location.origin}/?share=${res.token}`
    shareExpire.value = res.expires_at ? String(res.expires_at).replace('T', ' ').slice(0, 19) : ''
    shareOpen.value = true
  } catch (e) { ElMessage.error(e.message || '生成分享失败') }
}
async function copyShare() {
  try { await navigator.clipboard.writeText(shareLink.value); ElMessage.success('分享链接已复制') }
  catch { ElMessage.warning('浏览器不允许自动复制，请手动复制输入框中的链接') }
}
function openShare() { window.open(shareLink.value, '_blank') }

// ---- 数字格式化 ----
function fmt(v) {
  if (typeof v === 'number' && Number.isFinite(v)) return v.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
  return v
}
const NOT_A_QUANTITY = /(^id$|_id$|_no$|_code$|_sn$|year|month|day|date|time|phone|level)/i
const PERCENT_HINT = /率|占比|比例|pct|percent|ratio/i
function isNumeric(v) {
  if (typeof v === 'number') return Number.isFinite(v)
  if (typeof v !== 'string') return false
  return /^-?(0|[1-9]\d*)(\.\d+)?$/.test(v.trim())
}
function isBlank(v) { return v === null || v === undefined || v === '' }

function classifyColumns(d) {
  const rows = (d?.data || []).slice(0, 20)
  const kinds = {}, dec = {}
  for (const c of d?.columns || []) {
    if (NOT_A_QUANTITY.test(c)) continue
    const nums = rows.map(r => r[c]).filter(v => !isBlank(v))
    if (!nums.length || !nums.every(isNumeric)) continue
    const asNum = nums.map(Number)
    const d2 = asNum.some(v => !Number.isInteger(v)) ? 2 : 0
    const looksRatio = PERCENT_HINT.test(d.column_labels?.[c] || c)
    if (looksRatio) {
      if (asNum.every(v => Math.abs(v) <= 1)) kinds[c] = 'percent'
      else if (asNum.every(v => Math.abs(v) <= 100)) { kinds[c] = 'percent100'; dec[c] = d2 }
      continue
    }
    kinds[c] = 'number'
    dec[c] = d2
  }
  return { kinds, dec }
}
function setColKinds(d) {
  const meta = classifyColumns(d)
  d.colKinds = meta.kinds
  d.colDecimals = meta.dec
}
function isNumCol(d, c) { return !!d?.colKinds?.[c] }
function colKind(d, c) { return d?.colKinds?.[c] || null }
function percentOf(v) { return (Math.round(Number(v) * 1000) / 10) + '%' }
function fmtFixed(v, dec) {
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v)
  return n.toLocaleString('zh-CN', { minimumFractionDigits: dec, maximumFractionDigits: dec })
}
function cellText(v, kind, dec = null) {
  if (kind === 'percent') return percentOf(v)
  if (kind === 'percent100') return fmtFixed(v, dec ?? 2) + '%'
  return kind ? fmtFixed(v, dec ?? 2) : String(v)
}
function kpiText(d, k, v) {
  const label = d?.column_labels?.[k] || k
  if (typeof v === 'number' && PERCENT_HINT.test(label) && Math.abs(v) <= 1) return percentOf(v)
  return fmt(v)
}

// ---- 列显示 / 筛选 ----
function visibleCols(r) {
  return (r?.columns || []).filter(c => !(r.colHidden || {})[c])
}
function toggleCol(r, c, visible) {
  if (!r.colHidden) r.colHidden = {}
  r.colHidden[c] = !visible
  r.page = 1
}
function showTable(r) {
  return !!r && !r.emptyResult && !r.pending && !r.clarify && !(!r.chart?.available && r.chart?.kpi) && (r.columns?.length > 0)
}

// ---- 图表下钻 ----
const drillEls = {}
function sameVal(a, b) {
  if (a === b) return true
  if (isBlank(a) || isBlank(b)) return false
  const sa = String(a).trim(), sb = String(b).trim()
  if (sa === sb) return true
  const na = Number(a), nb = Number(b)
  return sa !== '' && sb !== '' && Number.isFinite(na) && Number.isFinite(nb) && na === nb
}
function matchDrill(row, d) {
  if (!sameVal(row[d.xCol], d.xLabel)) return false
  if (d.seriesCol && d.seriesRaw != null && !sameVal(row[d.seriesCol], d.seriesRaw)) return false
  return true
}
function filteredRows(r) {
  let rows = r?.data || []
  if (r?.drill) rows = rows.filter(row => matchDrill(row, r.drill))
  const kw = (r?.rowKw || '').trim().toLowerCase()
  if (kw) {
    const cols = visibleCols(r)
    rows = rows.filter(row => cols.some(c => !isBlank(row[c]) && String(row[c]).toLowerCase().includes(kw)))
  }
  return rows
}
function rowTotal(r) { return filteredRows(r).length }
function drillText(d) {
  return d.seriesCol && d.seriesRaw != null
    ? `${d.xName} = ${d.xLabel}，${d.seriesName} = ${d.seriesRaw}`
    : `${d.xName} = ${d.xLabel}`
}
function onDrill(m, p) {
  const r = m.result
  if (!r) return
  const cur = r.drill
  const same = cur && cur.xCol === p.xCol && cur.xLabel === p.xLabel && cur.seriesRaw === p.seriesRaw
  r.drill = same ? null : p
  r.page = 1
  if (!r.drill) return
  const i = messages.value.indexOf(m)
  nextTick(() => drillEls[i]?.scrollIntoView({ behavior: 'smooth', block: 'center' }))
}
function clearDrill(m) {
  m.result.drill = null
  m.result.page = 1
}

// ---- 排序 / 分页 ----
const PAGE_SIZES = [20, 50, 100]
const collator = new Intl.Collator('zh-Hans-CN', { numeric: true, sensitivity: 'base' })
function sortBy(r, col) {
  if (r.sortKey !== col) { r.sortKey = col; r.sortDir = -1 }
  else if (r.sortDir === -1) { r.sortDir = 1 }
  else { r.sortKey = null; r.sortDir = 1 }
  r.page = 1
}
function sortedRows(r) {
  const rows = filteredRows(r)
  if (!r?.sortKey) return rows
  const key = r.sortKey
  const dir = r.sortDir || 1
  return [...rows].sort((a, b) => {
    const x = a[key], y = b[key]
    if (isBlank(x)) return 1
    if (isBlank(y)) return -1
    const both = (typeof x === 'number' || isNumeric(x)) && (typeof y === 'number' || isNumeric(y))
    if (both && !NOT_A_QUANTITY.test(key)) return (Number(x) - Number(y)) * dir
    return collator.compare(String(x), String(y)) * dir
  })
}
function pagedRows(r) {
  const rows = sortedRows(r)
  const size = r?.pageSize || 20
  const page = r?.page || 1
  return rows.slice((page - 1) * size, page * size)
}

async function copySql(sql) {
  try {
    await navigator.clipboard.writeText(sql)
    ElMessage.success('SQL 已复制')
  } catch {
    ElMessage.warning('浏览器不允许直接写剪贴板，请手动选中复制')
  }
}

async function download(p) {
  if (!p) return
  try {
    const r = await axios.get('/api/file', { params: { path: p }, headers: authHeader(), responseType: 'blob' })
    const url = URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    const cd = r.headers['content-disposition'] || ''
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd)
    a.download = m ? decodeURIComponent(m[1]) : (p.split(/[\\/]/).pop() || 'download')
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    ElMessage.error('下载失败，请确认登录状态后重试')
  }
}

onMounted(async () => {
  loadConversations()
  try {
    const r = await axios.get('/api/examples', { headers: authHeader() })
    const list = r.data?.data ?? []
    if (list.length) examples.value = list
  } catch {}
  // 从其他页面带过来的会话 / 问题
  const convId = sessionStorage.getItem('dq_conv')
  if (convId) {
    sessionStorage.removeItem('dq_conv')
    const c = convs.value.find(x => String(x.id) === String(convId))
    if (c) await openConversation(c)
    else {
      try {
        const r = await axios.get(`/api/conversations/${convId}`, { headers: authHeader() })
        const d = r.data?.data ?? {}
        activeConv.value = Number(convId)
        messages.value = (d.messages || []).map(m => ({ role: m.role === 'user' ? 'user' : 'ai', content: m.content, sql: m.sql || '', sqlOpen: false, restored: true }))
      } catch {}
    }
  }
  const prefill = sessionStorage.getItem('dq_prefill')
  if (prefill) {
    sessionStorage.removeItem('dq_prefill')
    const auto = sessionStorage.getItem('dq_autosend') === '1'
    sessionStorage.removeItem('dq_autosend')
    if (auto) { await nextTick(); send(prefill) }
    else { input.value = prefill; nextTick(() => document.querySelector('.input-bar textarea')?.focus()) }
  }
})
</script>

<style scoped>
.chat-layout { display: flex; gap: 14px; height: calc(100vh - 140px); min-height: 480px; }
.conv-side { width: 216px; flex: none; background: rgba(255,255,255,.96); border: 1px solid var(--border);
  border-radius: 12px; display: flex; flex-direction: column; overflow: hidden; }
:global(html[data-theme="dark"] .conv-side) { background: rgba(17,26,46,.96); }
.conv-head { display: flex; align-items: center; justify-content: space-between; padding: 12px 12px 6px; font-size: 13px; font-weight: 600; }
.conv-tip { font-size: 11px; color: var(--muted); padding: 0 12px 8px; line-height: 1.6; border-bottom: 1px dashed var(--border); }
.conv-list { flex: 1; overflow: auto; padding: 8px; }
.conv-empty { font-size: 12px; color: #9ca3af; text-align: center; padding: 24px 0; }
.conv-skeleton { padding: 10px 4px; }
.conv-item { padding: 8px 10px; border-radius: 8px; cursor: pointer; margin-bottom: 4px; border: 1px solid transparent; }
.conv-item:hover { background: #f1f6fd; }
.conv-item.active { background: #e6f1fb; border-color: #bfdbfe; }
:global(html[data-theme="dark"] .conv-item:hover) { background: #16233d; }
:global(html[data-theme="dark"] .conv-item.active) { background: #12243f; border-color: #1e3a5f; }
.conv-title { font-size: 12px; color: var(--text); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.conv-meta { display: flex; align-items: center; justify-content: space-between; font-size: 11px; color: #9ca3af; margin-top: 3px; }
.conv-del { cursor: pointer; opacity: .55; font-size: 13px; }
.conv-del:hover { opacity: 1; color: #dc2626; }
.conv-act { cursor: pointer; opacity: .55; font-size: 13px; margin-right: 6px; }
.conv-act:hover { opacity: 1; color: #2563eb; }
.sql-edit-bar { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-top: 6px; font-size: 11px; }
.sql-tools { display: flex; align-items: center; gap: 8px; margin-top: 2px; }
.conv-foot { border-top: 1px solid var(--border); padding: 8px 10px; display: flex; align-items: center; justify-content: space-between; }
.chat-wrap { flex: 1; min-width: 0; display: flex; flex-direction: column; height: auto; }
.chat-box { flex: 1; overflow: auto; padding: 8px 4px 20px; }
.quick-cat { font-size: 11px; color: #9ca3af; margin-right: -4px; }
.ex-pop { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.ex-cat { width: 100%; font-size: 11px; color: #9ca3af; margin-top: 4px; }
.ex-cat:first-child { margin-top: 0; }
.ex-btn { margin: 0 !important; }
.step-loading { display: flex; align-items: center; gap: 8px; margin-top: 8px; font-size: 12px; color: var(--muted); }
.spin { width: 12px; height: 12px; border: 2px solid #bfdbfe; border-top-color: #2563eb; border-radius: 50%; animation: sp 0.8s linear infinite; display: inline-block; }
@keyframes sp { to { transform: rotate(360deg); } }
.step-chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.restored-tip { font-size: 11px; color: #9ca3af; margin-top: 8px; }
.clarify-box { margin-top: 10px; padding: 10px 12px; background: #fffbeb; border: 1px solid #fde68a; border-radius: 8px; }
.clarify-title { font-size: 12px; color: #92400e; margin-bottom: 8px; }
.clarify-opts { display: flex; flex-wrap: wrap; gap: 8px; }
.ctx-badge { color: #1d4ed8; background: #eff6ff; border-radius: 8px; padding: 0 6px; }
.trace-line { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; margin-top: 6px; font-size: 11px; }
.step-collapse { margin-top: 4px; }
.step-list { margin-top: 4px; border: 1px dashed var(--border); border-radius: 6px; padding: 6px 8px; background: #f8fafc; }
:global(html[data-theme="dark"] .step-list) { background: #0f1a30; }
.step-row { display: flex; align-items: center; gap: 8px; font-size: 11px; padding: 3px 0; }
.step-detail { color: #9ca3af; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1; min-width: 0; }
.insight-box { margin-top: 10px; padding: 10px 12px; background: #f8fbff; border: 1px solid #dbeafe; border-radius: 8px; }
:global(html[data-theme="dark"] .insight-box) { background: #0f1a30; border-color: var(--border); }
.insight-head { font-size: 12px; font-weight: 600; color: var(--brand-dark); margin-bottom: 4px; }
.insight-line { display: flex; align-items: baseline; gap: 6px; font-size: 12px; line-height: 1.85; color: #374151; }
:global(html[data-theme="dark"] .insight-line) { color: #cbd5e1; }
.insight-kind { flex: none; }
.tbl-tool { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 10px 0 4px; }
.col-pop { max-height: 260px; overflow: auto; }
.col-item { padding: 1px 0; }
.res-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
.kpi-row { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 10px; }
.kpi-card { min-width: 200px; max-width: 340px; padding: 16px 20px; border: 1px solid var(--border); border-radius: 10px; background: linear-gradient(180deg, #f8fbff, #fff); }
:global(html[data-theme="dark"] .kpi-card) { background: #0f1a30; }
.kpi-label { font-size: 12px; color: var(--muted); }
.kpi-value { font-size: 30px; font-weight: 600; color: var(--brand-dark); margin-top: 6px; letter-spacing: .5px; font-variant-numeric: tabular-nums; }
.kpi-unit { margin-left: 5px; font-size: 14px; font-weight: 500; color: var(--muted); letter-spacing: 0; }
.truncate-tip { margin-top: 6px; padding: 6px 10px; font-size: 12px; color: #92400e; background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; }
table.data td.num, table.data th.num { text-align: right; font-variant-numeric: tabular-nums; }
.null { color: #9ca3af; }
.pager { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 8px; flex-wrap: wrap; }
.pager-info { font-size: 11px; color: #9ca3af; }
table.data th { cursor: pointer; user-select: none; }
table.data th:hover { color: var(--brand); }
.sort-mark { font-size: 9px; margin-left: 3px; color: var(--brand); }
.chart-skip { margin-top: 10px; padding: 8px 10px; font-size: 11px; color: #6b7280;
              background: #f8fafc; border: 1px dashed var(--border); border-radius: 6px; }
.drill-bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
             margin: 8px 0 2px; padding: 6px 10px; font-size: 12px;
             background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; color: var(--brand-dark); }
.drill-chip b { font-weight: 600; }
.drill-count { margin-left: 8px; padding: 0 6px; font-size: 11px; color: #1d4ed8;
               background: #dbeafe; border-radius: 9px; }
.drill-empty { font-size: 11px; color: #b45309; }
.fb { margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--border); display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.fb-ask { font-size: 12px; color: var(--muted); }
.fb-done { font-size: 12px; padding: 1px 8px; border-radius: 10px; }
.fb-done.good { color: #15803d; background: #f0fdf4; border: 1px solid #bbf7d0; }
.fb-done.bad { color: #b91c1c; background: #fef2f2; border: 1px solid #fecaca; }
.fb-note { font-size: 12px; color: #6b7280; }
.fb-box { display: flex; align-items: center; gap: 8px; width: 100%; margin-top: 6px; }
@media (max-width: 1080px) {
  .conv-side { display: none; }
}
</style>
