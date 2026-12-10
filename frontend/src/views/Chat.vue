<template>
  <div class="chat-wrap">
    <div class="quick">
      <el-button v-for="q in quickQuestions" :key="q" size="small" plain @click="send(q)">{{ q }}</el-button>
      <el-switch v-model="confirmMode" size="small" active-text="先确认 SQL" style="margin-left:auto" />
    </div>
    <div class="chat-box" ref="box">
      <div v-if="!messages.length" class="empty">
        <div style="font-size:32px;margin-bottom:8px">◈</div>
        向系统提问，例如「各品类的销售额是多少？」<br>
        系统会自动生成 SQL、查询数据库、给出图表与结果
      </div>
      <div v-for="(m,i) in messages" :key="i" class="msg" :class="m.role">
        <div class="avatar">{{ m.role==='user' ? 'U' : 'D' }}</div>
        <div class="body">
          <div>{{ m.content }}</div>
          <template v-if="m.role==='ai' && m.result">
            <div class="meta" v-if="!m.result.pending">
              <span>SQL {{ m.result.success ? '执行成功' : '执行失败' }}</span>
              <span v-if="m.result.elapsed != null">耗时 {{ m.result.elapsed }}s</span>
              <span>自动重试 {{ m.result.retries }} 次</span>
              <span>{{ m.result.row_count }} 行结果</span>
              <!-- SQL 是这系统的卖点，但一整块黑底代码夹在结论和图之间，
                   会把图推到屏幕外；默认折起来，想看的点一下 -->
              <el-button link size="small" class="sql-toggle" @click="m.sqlOpen = !m.sqlOpen">
                {{ m.sqlOpen ? '收起 SQL' : '查看 SQL' }}
              </el-button>
            </div>
            <div v-if="m.sqlOpen || m.result.pending" class="sql-wrap">
              <div class="sql-block">{{ m.result.sql }}</div>
              <el-button link size="small" class="sql-copy" @click="copySql(m.result.sql)">复制</el-button>
            </div>
            <div v-if="m.result.pending" style="margin-top:8px">
              <el-button type="primary" size="small" :loading="m.executing" @click="confirmExecute(m)">确认执行这条 SQL</el-button>
              <el-button size="small" @click="m.result = null">取消</el-button>
            </div>
            <!-- 单值结果（如“2025 年 1 月销售额是多少”）画不出图，用指标卡承接 -->
            <div v-if="!m.result.chart?.available && m.result.chart?.kpi" class="kpi-row">
              <div v-for="(v,k) in m.result.chart.kpi" :key="k" class="kpi-card">
                <div class="kpi-label">{{ k }}</div>
                <div class="kpi-value">
                  {{ kpiText(m.result, k, v) }}<span v-if="m.result.chart.kpi_unit" class="kpi-unit">{{ m.result.chart.kpi_unit }}</span>
                </div>
              </div>
            </div>
            <!-- 已用指标卡承接的单值结果不再重复展示表格；空结果也不留空表格 -->
            <!-- 结论先行：图在上面，明细行在下面。
                 之前表格摆在图前面，一张 96 行的表要滚两屏才看到图，
                 而图才是这一问的答案；下钻筛的又是下面那张表，顺序也顺了 -->
            <ChartView v-if="m.result.chart?.available" :chart="m.result.chart"
                       :drill="m.result.drill" @drill="p => onDrill(m, p)" />
            <!-- 不出图的时候要说清原因，否则用户以为系统坏了 -->
            <div v-else-if="m.result.chart && !m.result.chart.kpi" class="chart-skip">
              未出图：{{ m.result.chart.reason }}
            </div>
            <!-- 点图元下钻：只筛表格，不改数据；清掉条件即回到全部 -->
            <div v-if="m.result.drill" class="drill-bar" :ref="el => (drillEls[i] = el)">
              <span class="drill-chip">
                已筛选：<b>{{ drillText(m.result.drill) }}</b>
                <span class="drill-count">{{ rowTotal(m.result) }} 行</span>
              </span>
              <span v-if="!rowTotal(m.result)" class="drill-empty">图表里这一项在原始结果中没有对应行</span>
              <el-button link size="small" @click="clearDrill(m)">显示全部 {{ m.result.data.length }} 行</el-button>
            </div>
            <table v-if="m.result.data?.length && !m.result.emptyResult && !(!m.result.chart?.available && m.result.chart?.kpi)" class="data">
              <thead><tr><th v-for="c in m.result.columns" :key="c" :class="{ num: isNumCol(m.result,c) }"
                             @click="sortBy(m.result, c)">
                {{ m.result.column_labels?.[c] || c }}<span v-if="m.result.sortKey===c" class="sort-mark">{{ m.result.sortDir>0?'▲':'▼' }}</span>
              </th></tr></thead>
              <tbody><tr v-for="(row,ri) in pagedRows(m.result)" :key="ri">
                <td v-for="c in m.result.columns" :key="c" :class="{ num: isNumCol(m.result,c) }">
                  <span v-if="isBlank(row[c])" class="null">—</span>
                  <template v-else>{{ cellText(row[c], colKind(m.result,c), m.result.colDecimals?.[c]) }}</template>
                </td>
              </tr></tbody>
            </table>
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
            <el-button v-if="m.result.export_path" size="small" style="margin-top:8px" @click="download(m.result.export_path)">下载 Excel</el-button>
            <!-- 结果反馈：没用的那条（问题+SQL+一句话原因）会进负样本，用来补语义层和评测集 -->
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
      <el-input v-model="input" type="textarea" :rows="2" placeholder="请输入您想查询的数据问题..." @keydown.enter.ctrl="send()" />
      <el-button type="primary" :loading="loading" style="height:56px;width:100px" @click="send()">发送</el-button>
    </div>
  </div>
</template>

<script setup>
import { ref, nextTick, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import axios from 'axios'
import ChartView from '../components/ChartView.vue'
import { authHeader } from '../auth'
const messages = ref([])
const input = ref('')
const loading = ref(false)
const box = ref(null)
const confirmMode = ref(false)
const quickQuestions = ['各品类的销售额分别是多少？','核销率最高的3个活动是哪几个？','2025年月度销售额趋势，画折线图']

// 空结果有两种：0 行，以及聚合查询返回一行全 NULL（如“最近 30 天客单价”）。
// 后者行数是 1，只看 row_count 会误报“查询完成”。
function isEmptyResult(d) {
  if (!d?.success) return false
  const rows = d.data || []
  if (!d.row_count) return true
  return rows.length > 0 && rows.every(row => Object.values(row).every(v => v === null || v === ''))
}

async function send(preset) {
  const q = (preset || input.value).trim()
  if (!q || loading.value) return
  messages.value.push({ role:'user', content:q })
  input.value = ''
  loading.value = true
  try {
    if (confirmMode.value) {
      const r = await axios.post('/api/preview', { question:q }, { headers: authHeader() })
      const d = r.data?.data ?? r.data
      if (d.success === false) {
        messages.value.push({ role:'ai', content: d.message || '模型没有生成可执行的 SQL' })
      } else {
        messages.value.push({ role:'ai', content:'已生成 SQL，请确认后执行：', result:{ ...d, pending:true } })
      }
    } else {
      const r = await axios.post('/api/query', { question:q, want_chart:true }, { headers: authHeader() })
      const d = r.data?.data ?? r.data
      const empty = isEmptyResult(d)
      d.emptyResult = empty
      setColKinds(d)
      messages.value.push({ role:'ai', content: d.success
        ? (empty ? (d.message || '查询完成，没有匹配的数据。') : '已查询完成，结果如下：')
        : (d.advice || '查询失败：'+d.message), result:d })
    }
  } catch (e) {
    messages.value.push({ role:'ai', content:'请求失败：'+(e.message || '') })
  } finally {
    loading.value = false
    await nextTick()
    // 图搬到表格上面之后，一路滚到底会停在一张 96 行表格的末尾，正好错过图。
    // 有图就停在图上（图才是这一问的答案），没图才滚到最底。
    const cards = box.value?.querySelectorAll('.chart-card')
    const last = cards?.[cards.length - 1]
    if (last) last.scrollIntoView({ behavior: 'smooth', block: 'center' })
    else box.value?.scrollTo({ top: box.value.scrollHeight, behavior: 'smooth' })
  }
}

async function confirmExecute(msg) {
  msg.executing = true
  try {
    const r = await axios.post('/api/execute', { question:msg.result.question, sql:msg.result.sql, want_chart:true }, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    d.emptyResult = isEmptyResult(d)
    setColKinds(d)
    msg.result = d
    msg.content = d.success
      ? (d.emptyResult ? (d.message || '执行完成，没有匹配的数据。') : '已按确认的 SQL 执行完成：')
      : ('执行失败：' + (d.advice || d.message))
  } catch (e) {
    msg.content = '执行请求失败：' + e.message
  } finally {
    msg.executing = false
  }
}
// ---- 结果反馈（有用 / 没用）----
// 只有真正执行成功、且拿到 history_id 的结果才可评价：
// 反馈回写到 history 那一行，负样本才能被拿去补语义层、进评测集。
function canRate(d) {
  return !!d && !d.pending && d.success === true && !!d.history_id
}

// 注意 false 也是有效值（标记为没用），不能用 !d.feedback 判断
function isRated(d) {
  return d?.feedback === true || d?.feedback === false
}

async function rate(m, useful) {
  const d = m.result
  if (!d || d.fbSaving) return
  const note = useful ? '' : (m.fbNote || '').trim()
  d.fbSaving = true
  try {
    const r = await axios.post('/api/feedback',
      { history_id: d.history_id, useful, note }, { headers: authHeader() })
    const res = r.data?.data ?? r.data
    d.feedback = res.feedback
    d.feedback_note = res.feedback_note || ''
    m.fbOpen = false
    // 之前写的是 window.$message，但 main.js 从没挂过这个全局，
    // 点完「有用」页面毫无反应，用户会以为没记上
    ElMessage.success(useful ? '已记录，谢谢' : '已记录，这条会作为待改进样本')
  } catch (e) {
    ElMessage.error(e?.message || '反馈没提交成功，请稍后重试')
  } finally {
    d.fbSaving = false
  }
}

function fmt(v) {  // 指标卡用千分位：1064843.54 → 1,064,843.54
  if (typeof v === 'number' && Number.isFinite(v)) {
    return v.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
  }
  return v
}

// 千分位只加在「量」上，不加在「编号」和「刻度」上：
// order_id=12345 写成 12,345 就变成另一个编号，year=2025 写成 2,025 更是读错。
// 判断看列名（后端返回的英文列名稳定，不依赖中文别名）。
const NOT_A_QUANTITY = /(^id$|_id$|_no$|_code$|_sn$|year|month|day|date|time|phone|level)/i

// 比率列：核销率/增长率这类，库里按 0~1 存，直接显示 0.583 不好读。
// 只在「标签像比率 + 整列绝对值都 ≤ 1」时才转百分比；
// 模型若自己写了 *100（值会 > 1），条件不成立，原样显示 —— 不猜单位。
const PERCENT_HINT = /率|占比|比例|pct|percent|ratio/i

function isNumeric(v) {
  if (typeof v === 'number') return Number.isFinite(v)
  if (typeof v !== 'string') return false
  // 排除 007 这类带前导零的编号
  return /^-?(0|[1-9]\d*)(\.\d+)?$/.test(v.trim())
}

function isBlank(v) {
  return v === null || v === undefined || v === ''
}

// 给每一列定一种显示方式：number（千分位）/ percent（百分比）/ 不记录（原样显示）。
// 整列混了文字（如「未填写」）就整列原样，避免半列格式化成「13,054,219 / 暂无」。
// 顺带定这一列的小数位：同一列里 258 和 2,283.6 并排会显得没对齐，
// 有小数就整列都保留 2 位（金额口径一致），全整数就整列都不带小数点。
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
      // 0~1 → 乘 100 加 %；1~100 说明模型已经乘过 100，只补个 % 不再放大；
      // 再大就不是比率了（可能是金额），原样显示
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

function isNumCol(d, c) {
  return !!d?.colKinds?.[c]
}

function colKind(d, c) {
  return d?.colKinds?.[c] || null
}

function percentOf(v) {
  return (Math.round(Number(v) * 1000) / 10) + '%'
}

// 按列统一小数位：同一列里既有 258 又有 6,949.36 会看着像没对齐
function fmtFixed(v, dec) {
  const n = Number(v)
  if (!Number.isFinite(n)) return String(v)
  return n.toLocaleString('zh-CN', { minimumFractionDigits: dec, maximumFractionDigits: dec })
}

function cellText(v, kind, dec = null) {
  if (kind === 'percent') return percentOf(v)
  // 已经是百分数（24.21）的比率列，只补单位，不再乘 100
  if (kind === 'percent100') return fmtFixed(v, dec ?? 2) + '%'
  return kind ? fmtFixed(v, dec ?? 2) : String(v)
}

// ---- 图表下钻：点柱子/折线点/饼块，把表格筛到那一项 ----
// 图上显示的是中文标签，表格里是原始列名，所以后端额外返回 x_col / series_col，
// 用它精确匹配；匹配不上就诚实显示 0 行，不做模糊匹配（模糊匹配会筛出错行）。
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
  const rows = r?.data || []
  return r?.drill ? rows.filter(row => matchDrill(row, r.drill)) : rows
}

function rowTotal(r) {
  return r?.drill ? filteredRows(r).length : (r?.data?.length || 0)
}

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
  r.drill = same ? null : p          // 再点同一个图元 = 取消下钻
  r.page = 1
  if (!r.drill) return
  const i = messages.value.indexOf(m)
  nextTick(() => drillEls[i]?.scrollIntoView({ behavior: 'smooth', block: 'center' }))
}

function clearDrill(m) {
  m.result.drill = null
  m.result.page = 1
}

// 结果分页：后端最多返回 5000 行，全部留在浏览器里翻页，不再只给前 20 行
const PAGE_SIZES = [20, 50, 100]
const collator = new Intl.Collator('zh-Hans-CN', { numeric: true, sensitivity: 'base' })

// 点表头排序：第三次点击取消排序，回到数据库给出的原始顺序
function sortBy(r, col) {
  if (r.sortKey !== col) { r.sortKey = col; r.sortDir = -1 }      // 首次按降序（看大数最常用）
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
    if (isBlank(x)) return 1           // 空值始终排最后，不参与翻转
    if (isBlank(y)) return -1
    const both = (typeof x === 'number' || isNumeric(x)) && (typeof y === 'number' || isNumeric(y))
    // 编号类列按字符串比，数值列按数字比，避免 order_no 被当成数字截断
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

// 指标卡沿用同一套判断：单值的核销率也要显示 81.5%，不能表里一个样、卡片一个样
function kpiText(d, k, v) {
  const label = d?.column_labels?.[k] || k
  if (typeof v === 'number' && PERCENT_HINT.test(label) && Math.abs(v) <= 1) return percentOf(v)
  return fmt(v)
}

// 复制 SQL：答辩演示时经常要把 SQL 贴进讲解材料，比手动选中再 Ctrl+C 稳
async function copySql(sql) {
  try {
    await navigator.clipboard.writeText(sql)
    ElMessage.success('SQL 已复制')
  } catch {
    // 非 https（用 IP 访问）时浏览器不给剪贴板权限，只能提示手动复制
    ElMessage.warning('浏览器不允许直接写剪贴板，请手动选中复制')
  }
}

// 下载走 axios 带 Authorization 头：/api/file 已要求登录，
// 直接 window.open 拿不到 token，会被 401 拦住。
async function download(p) {
  try {
    const r = await axios.get('/api/file', {
      params: { path: p }, headers: authHeader(), responseType: 'blob',
    })
    const url = URL.createObjectURL(r.data)
    const a = document.createElement('a')
    a.href = url
    const cd = r.headers['content-disposition'] || ''
    const m = /filename\*?=(?:UTF-8'')?"?([^";]+)"?/i.exec(cd)
    a.download = m ? decodeURIComponent(m[1]) : (p.split(/[\\/]/).pop() || 'download')
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    window.$message?.error?.('下载失败，请确认登录状态后重试')
  }
}

// 历史页点「再问一次」把问题写到 sessionStorage 再跳过来：
// 复盘一条失败查询时，最省事的下一步就是原样重跑，而不是自己再敲一遍
onMounted(() => {
  const prefill = sessionStorage.getItem('dq_prefill')
  if (!prefill) return
  sessionStorage.removeItem('dq_prefill')
  input.value = prefill
  nextTick(() => document.querySelector('.input-bar textarea')?.focus())
})
</script>

<style scoped>
.kpi-row { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 10px; }
/* 单值结果是这一问的全部答案，卡片不能只有拇指盖那么宽：
   200~320 之间按内容自适应，数字用大字号撑住视觉重心 */
.kpi-card { min-width: 200px; max-width: 340px; padding: 16px 20px; border: 1px solid var(--border); border-radius: 10px; background: linear-gradient(180deg, #f8fbff, #fff); }
.kpi-label { font-size: 12px; color: var(--muted); }
.kpi-value { font-size: 30px; font-weight: 600; color: var(--brand-dark); margin-top: 6px; letter-spacing: .5px; font-variant-numeric: tabular-nums; }
/* 单位跟数字同一行、小一号、灰色：671,433 元 读起来是一个整体 */
.kpi-unit { margin-left: 5px; font-size: 14px; font-weight: 500; color: var(--muted); letter-spacing: 0; }
.truncate-tip { margin-top: 6px; padding: 6px 10px; font-size: 12px; color: #92400e; background: #fffbeb; border: 1px solid #fde68a; border-radius: 6px; }
/* 数字列右对齐 + 等宽数字：千分位逗号上下对齐，金额才能一眼比大小 */
table.data td.num, table.data th.num { text-align: right; font-variant-numeric: tabular-nums; }
.null { color: #9ca3af; }
/* 分页条：与表格同宽、靠右，左侧补一句总行数，避免翻页时忘了总共有多少 */
.pager { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 8px; flex-wrap: wrap; }
.pager-info { font-size: 11px; color: #9ca3af; }
/* 表头可点排序：默认是手型 + 悬停提示，排序中的列显示箭头 */
table.data th { cursor: pointer; user-select: none; }
table.data th:hover { color: var(--brand); }
.sort-mark { font-size: 9px; margin-left: 3px; color: var(--brand); }
/* 不出图时的说明：灰底小字，位置就在原本该放图的地方，不打断阅读 */
.chart-skip { margin-top: 10px; padding: 8px 10px; font-size: 11px; color: #6b7280;
              background: #f8fafc; border: 1px dashed var(--border); border-radius: 6px; }
/* 下钻筛选条：明确写出“筛了什么、剩几行”，并给出回到全部的出口 */
.drill-bar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
             margin: 8px 0 2px; padding: 6px 10px; font-size: 12px;
             background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; color: var(--brand-dark); }
.drill-chip b { font-weight: 600; }
.drill-count { margin-left: 8px; padding: 0 6px; font-size: 11px; color: #1d4ed8;
               background: #dbeafe; border-radius: 9px; }
.drill-empty { font-size: 11px; color: #b45309; }
/* 结果反馈条：放在结果末尾，看完表格/图表再判断，不打断读结果 */
.fb { margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--border); display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.fb-ask { font-size: 12px; color: var(--muted); }
.fb-done { font-size: 12px; padding: 1px 8px; border-radius: 10px; }
.fb-done.good { color: #15803d; background: #f0fdf4; border: 1px solid #bbf7d0; }
.fb-done.bad { color: #b91c1c; background: #fef2f2; border: 1px solid #fecaca; }
.fb-note { font-size: 12px; color: #6b7280; }
.fb-box { display: flex; align-items: center; gap: 8px; width: 100%; margin-top: 6px; }
</style>
