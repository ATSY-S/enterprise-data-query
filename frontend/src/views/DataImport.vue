<template>
  <div>
    <div class="card">
      <div class="card-title"><span class="bar"></span>导入新数据（Excel / CSV）
        <el-button size="small" style="margin-left:auto" :disabled="!target" :loading="tplLoading" @click="downloadTemplate">下载导入模板（{{ target ? (tableLabel[target] || target) : '先选表' }}）</el-button>
      </div>
      <p class="intro">上传结构化表格，确认字段与质量校验结果后追加到业务表。导入完成即可用自然语言查询新数据；每次导入生成批次号，可按批次整批回滚。</p>
      <el-alert type="info" :closable="false" show-icon
        title="安全限制：只允许追加到已有业务表，不接受新建表结构或执行 SQL；仅管理员可导入；写入事务化，失败整批回滚。" style="margin-bottom:16px" />

      <div class="steps">
        <div :class="['step', step>=1&&'active']">① 选择文件</div>
        <div :class="['step', step>=2&&'active']">② 字段与质量校验</div>
        <div :class="['step', step>=3&&'active']">③ 确认入库</div>
      </div>

      <el-upload drag :auto-upload="false" :limit="1" accept=".csv,.xlsx,.xls"
                 :on-change="onFile" :on-exceed="()=>$message.warning('只能上传一个文件')">
        <div style="padding:24px">
          <div style="font-size:28px;color:#1a4d73">↑</div>
          <div>将 .csv / .xlsx 文件拖到此处，或点击选择</div>
          <div style="font-size:12px;color:#9ca3af;margin-top:6px">首次上传后自动解析，不会写入数据库</div>
        </div>
      </el-upload>

      <template v-if="parsed?.success">
        <div class="summary">
          <span>文件：<b>{{ fileName }}</b></span>
          <span>{{ parsed.rows }} 行 × {{ parsed.columns.length }} 列</span>
          <span>目标表：</span>
          <el-select v-model="target" size="small" placeholder="选择业务表" style="width:180px" @change="runValidate">
            <el-option v-for="t in allowedTables" :key="t" :label="tableLabel[t] || t" :value="t" />
          </el-select>
          <el-button size="small" type="primary" :loading="validating" :disabled="!target" @click="runValidate">重新校验</el-button>
        </div>
      </template>
      <div v-else-if="parsed" class="error">{{ parsed.message }}</div>
    </div>

    <!-- 质量校验结果 -->
    <div class="card" v-if="parsed?.success && target">
      <div class="card-title"><span class="bar"></span>质量校验报告
        <el-tag v-if="quality" size="small" :type="quality.invalid ? 'warning' : 'success'" style="margin-left:6px">
          {{ quality.invalid ? '存在问题行' : '全部通过' }}
        </el-tag>
      </div>
      <div v-if="validating" class="muted">正在校验…</div>
      <div v-else-if="quality" v-loading="validating">
        <div v-if="!quality.success" class="error">{{ quality.message || '校验失败' }}</div>
        <template v-else>
          <div class="kv-grid" style="margin-bottom:12px">
            <div class="kv-item"><div class="l">总行数</div><div class="v">{{ quality.report?.total ?? parsed.rows }}</div></div>
            <div class="kv-item"><div class="l">通过校验</div><div class="v" style="color:#047857">{{ quality.valid ?? 0 }}</div></div>
            <div class="kv-item"><div class="l">异常行</div><div class="v" :style="{ color: quality.invalid ? '#dc2626' : 'var(--brand-dark)' }">{{ quality.invalid ?? 0 }}</div></div>
            <div class="kv-item"><div class="l">问题项</div><div class="v">{{ quality.report?.error_count ?? 0 }}</div></div>
          </div>
          <div class="code-tip" style="margin-bottom:10px">{{ quality.report?.summary }}</div>

          <template v-if="quality.report?.errors?.length">
            <div class="section-title">问题明细（最多展示 200 条）</div>
            <el-table :data="quality.report.errors" size="small" stripe max-height="260">
              <el-table-column label="Excel 行号" width="100">
                <template #default="{row}">{{ row.row === 0 ? '整表' : '第 ' + row.row + ' 行' }}</template>
              </el-table-column>
              <el-table-column prop="column" label="字段" width="130" />
              <el-table-column prop="reason" label="原因" min-width="260" />
              <el-table-column label="级别" width="90">
                <template #default="{row}"><el-tag size="small" :type="row.level === 'file' ? 'danger' : 'warning'">{{ row.level === 'file' ? '文件级' : '行级' }}</el-tag></template>
              </el-table-column>
            </el-table>
          </template>

          <div class="section-title">文件预览（前 5 行）</div>
          <table class="preview">
            <thead><tr><th v-for="c in parsed.columns" :key="c">{{ c }}</th></tr></thead>
            <tbody><tr v-for="(row,i) in parsed.preview" :key="i"><td v-for="c in parsed.columns" :key="c">{{ row[c] }}</td></tr></tbody>
          </table>

          <div class="commit-bar">
            <template v-if="quality.invalid > 0">
              <el-checkbox v-model="skipInvalid">跳过 {{ quality.invalid }} 行异常数据，仅导入通过校验的 {{ quality.valid }} 行</el-checkbox>
            </template>
            <div class="flex-row" style="margin-top:8px">
              <el-button type="primary" :loading="busy"
                         :disabled="quality.invalid > 0 && !skipInvalid"
                         @click="commit">
                {{ quality.invalid > 0 ? '跳过异常行并导入 ' + quality.valid + ' 行' : '确认导入 ' + (quality.valid || parsed.rows) + ' 行到 ' + (tableLabel[target] || target) }}
              </el-button>
              <span v-if="quality.invalid > 0 && !skipInvalid" class="muted">存在异常行时，需勾选上方选项或修正文件后重新上传</span>
              <el-button @click="reset">清空重来</el-button>
            </div>
          </div>
          <div v-if="result" class="result" :class="result.success ? 'ok' : 'bad'">
            {{ result.message }}
            <template v-if="result.success && result.batch_id"> · 批次 #{{ result.batch_id }}，可在下方「导入批次」中回滚</template>
          </div>
        </template>
      </div>
    </div>

    <!-- 导入批次（可回滚） -->
    <div class="card" v-if="isAdmin">
      <div class="card-title"><span class="bar"></span>导入批次与回滚
        <el-button size="small" style="margin-left:auto" :loading="batchesLoading" @click="loadBatches">刷新</el-button>
      </div>
      <div class="code-tip">每次成功导入生成一个批次（记录插入的 id 区间）。回滚只删除该批次插入的行，不影响导入前后已有数据。</div>
      <PageSkeleton v-if="batchesInitial" :rows="4" :cols="6" />
      <el-table v-else v-loading="batchesLoading" :data="batches" size="small" stripe style="margin-top:10px" empty-text="暂无导入批次">
        <el-table-column label="批次" width="70"><template #default="{row}">#{{ row.id }}</template></el-table-column>
        <el-table-column label="时间" width="160"><template #default="{row}">{{ fmt(row.ts) }}</template></el-table-column>
        <el-table-column label="目标表" width="110"><template #default="{row}">{{ tableLabel[row.table_name] || row.table_name }}</template></el-table-column>
        <el-table-column prop="row_count" label="导入行数" width="90" />
        <el-table-column prop="username" label="操作人" width="95" />
        <el-table-column label="来源" width="95"><template #default="{row}">{{ row.source === 'request' ? '申请审批' : '直接上传' }}</template></el-table-column>
        <el-table-column label="状态" width="95">
          <template #default="{row}">
            <el-tag size="small" :type="row.status === 'active' ? 'success' : 'info'">{{ row.status === 'active' ? '已入库' : '已回滚' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="回滚信息" min-width="160">
          <template #default="{row}">
            <span v-if="row.status === 'active'" class="muted">—</span>
            <span v-else class="muted">{{ row.rolled_back_by }} · {{ fmt(row.rolled_back_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{row}">
            <el-button v-if="row.status === 'active'" link size="small" type="danger" :loading="rollingId === row.id" @click="rollback(row)">回滚批次</el-button>
          </template>
        </el-table-column>
      </el-table>

      <div class="section-title">近期导入记录</div>
      <div v-if="!logs.length" class="muted">暂无记录</div>
      <div v-for="(l,i) in logs" :key="i" class="log">{{ fmt(l.ts) }} · {{ tableLabel[l.table] || l.table }} · 尝试 {{ l.attempted }} 行，成功 {{ l.inserted }} 行 · {{ l.username }}<template v-if="l.batch_id"> · 批次 #{{ l.batch_id }}</template></div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader, currentUser } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const allowedTables = ['orders', 'order_items', 'customers', 'products', 'stores', 'activities', 'coupons']
const tableLabel = { orders: '订单表', order_items: '订单明细表', customers: '客户表', products: '商品表', stores: '门店表', activities: '活动表', coupons: '优惠券表' }
const isAdmin = currentUser()?.role === 'admin'
const step = ref(1), file = ref(null), fileName = ref(''), parsed = ref(null)
const target = ref(''), quality = ref(null)
const validating = ref(false), busy = ref(false), result = ref(null), tplLoading = ref(false)
const skipInvalid = ref(false)
const logs = ref([]), batches = ref([]), batchesLoading = ref(false), batchesInitial = ref(true), rollingId = ref(null)

const fmt = v => v ? String(v).replace('T', ' ').slice(0, 19) : '—'

function reset() {
  file.value = null; fileName.value = ''; parsed.value = null; quality.value = null
  result.value = null; skipInvalid.value = false; step.value = 1
}

async function onFile(f) {
  file.value = f.raw; fileName.value = f.name; step.value = 1; result.value = null
  parsed.value = null; quality.value = null
  const form = new FormData(); form.append('file', f.raw)
  try {
    const r = await axios.post('/api/import/preview', form, { headers: authHeader() })
    parsed.value = r.data?.data ?? r.data
    if (parsed.value?.success) {
      step.value = 2
      if (target.value) runValidate()
    }
  } catch (e) { parsed.value = { success: false, message: e.message || '解析失败' } }
}

async function runValidate() {
  if (!file.value || !target.value) return
  validating.value = true; quality.value = null; result.value = null; skipInvalid.value = false
  const form = new FormData(); form.append('file', file.value); form.append('table', target.value)
  try {
    const r = await axios.post('/api/import/validate', form, { headers: authHeader() })
    quality.value = r.data?.data ?? r.data
  } catch (e) { quality.value = { success: false, message: e.message || '校验失败' } }
  finally { validating.value = false }
}

async function commit() {
  if (!target.value) { ElMessage.warning('请选择目标表'); return }
  if (quality.value?.invalid > 0 && !skipInvalid.value) { ElMessage.warning('存在异常行，请勾选跳过异常行或修正文件'); return }
  try {
    const msg = quality.value?.invalid > 0
      ? `将跳过 ${quality.value.invalid} 行异常数据，仅导入 ${quality.value.valid} 行到「${tableLabel[target.value] || target.value}」。确定继续？`
      : `将把 ${quality.value?.valid || parsed.value?.rows} 行导入「${tableLabel[target.value] || target.value}」。确定继续？`
    await ElMessageBox.confirm(msg, '确认导入', { type: 'warning' })
  } catch { return }
  busy.value = true; result.value = null
  const form = new FormData(); form.append('file', file.value); form.append('table', target.value)
  form.append('skip_invalid', skipInvalid.value ? 'true' : 'false')
  try {
    const r = await axios.post('/api/import/commit', form, { headers: authHeader() })
    result.value = r.data?.data ?? r.data
    if (result.value.success) {
      step.value = 3
      ElMessage.success(result.value.message || '导入成功')
      loadBatches(); loadLogs()
    } else { ElMessage.error(result.value.message || '导入失败') }
  } catch (e) { result.value = { success: false, message: e.message || '导入失败' } }
  finally { busy.value = false }
}

async function downloadTemplate() {
  if (!target.value) { ElMessage.warning('请先选择目标表'); return }
  tplLoading.value = true
  try {
    const r = await axios.get('/api/import/template', { params: { table: target.value }, headers: authHeader(), responseType: 'blob' })
    const url = URL.createObjectURL(r.data)
    const a = document.createElement('a'); a.href = url; a.download = `import_template_${target.value}.csv`; a.click(); URL.revokeObjectURL(url)
  } catch (e) { ElMessage.error(e.message || '模板下载失败') }
  finally { tplLoading.value = false }
}

async function loadLogs() {
  if (!isAdmin) return
  try { const r = await axios.get('/api/import/history', { headers: authHeader() }); logs.value = r.data?.data ?? [] } catch {}
}
async function loadBatches() {
  if (!isAdmin) return
  batchesLoading.value = true
  try { const r = await axios.get('/api/import/batches', { headers: authHeader() }); batches.value = r.data?.data ?? [] } catch {}
  finally { batchesLoading.value = false; batchesInitial.value = false }
}
async function rollback(row) {
  try {
    await ElMessageBox.confirm(`确定回滚批次 #${row.id}？将删除该批导入到「${tableLabel[row.table_name] || row.table_name}」的 ${row.row_count} 行数据，且不影响其他批次。`, '回滚导入批次', { type: 'warning' })
    rollingId.value = row.id
    const r = await axios.post(`/api/import/batches/${row.id}/rollback`, {}, { headers: authHeader() })
    const d = r.data?.data ?? {}
    if (d.success) { ElMessage.success(d.message || '已回滚'); loadBatches(); loadLogs() }
    else ElMessage.error(d.message || '回滚失败')
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '回滚失败') }
  finally { rollingId.value = null }
}

onMounted(() => { loadLogs(); loadBatches() })
</script>

<style scoped>
.intro { font-size: 13px; color: #6b7280; line-height: 1.7; margin: 0 0 14px; }
.steps { display: flex; gap: 10px; margin-bottom: 16px; }
.step { padding: 6px 12px; border-radius: 6px; background: #f3f4f6; color: #9ca3af; font-size: 12px; }
.step.active { background: #e6f1fb; color: #1a4d73; }
.summary { display: flex; gap: 12px; align-items: center; margin-top: 14px; font-size: 13px; color: #374151; flex-wrap: wrap; }
.error { color: #dc2626; font-size: 12px; margin-top: 10px; }
.muted { color: #9ca3af; font-size: 12px; }
table.preview { width: 100%; border-collapse: collapse; font-size: 12px; overflow-x: auto; display: block; }
.preview th, .preview td { border: 1px solid #e5e7eb; padding: 6px 10px; text-align: left; white-space: nowrap; }
.preview th { background: #f8fafc; color: #374151; }
.commit-bar { margin-top: 16px; padding-top: 12px; border-top: 1px dashed #e5e7eb; }
.result { margin-top: 12px; padding: 10px; border-radius: 6px; font-size: 13px; }
.result.ok { background: #e1f5ee; color: #0f6e56; }
.result.bad { background: #fcebeb; color: #a32d2d; }
.log { font-size: 12px; color: #6b7280; padding: 6px 0; border-bottom: 1px dashed #f0f0f0; }
</style>
