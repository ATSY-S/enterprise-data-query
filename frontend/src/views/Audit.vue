<template>
  <div>
    <div class="card">
      <div class="card-title"><span class="bar"></span>操作审计
        <span class="muted" style="font-weight:400">共 {{ total }} 条 · 敏感操作统一留痕</span>
      </div>
      <div class="code-tip">记录登录、权限变更、口径修改、导入审批、数据导出、数据源切换、备份恢复等关键动作。
        可按操作人、动作类型、结果、时间范围与关键字检索，支持导出 CSV 归档与按保留天数归档清理。</div>

      <div class="toolbar">
        <el-input v-model="q.username" size="small" placeholder="操作人" clearable style="width:120px" @keydown.enter="search" />
        <el-select v-model="q.action" size="small" placeholder="全部动作" clearable filterable style="width:170px" @change="search">
          <el-option v-for="a in actions" :key="a.value" :label="a.label" :value="a.value" />
        </el-select>
        <el-select v-model="q.result" size="small" placeholder="全部结果" clearable style="width:112px" @change="search">
          <el-option label="成功" value="success" />
          <el-option label="失败" value="fail" />
          <el-option label="已驳回" value="rejected" />
        </el-select>
        <el-input v-model="q.keyword" size="small" placeholder="关键字（对象/详情/IP）" clearable style="width:190px" @keydown.enter="search" />
        <el-date-picker v-model="range" type="daterange" size="small" value-format="YYYY-MM-DD"
                        start-placeholder="开始日期" end-placeholder="结束日期" style="width:230px" @change="search" />
        <el-button size="small" type="primary" plain @click="search">查询</el-button>
        <el-button size="small" text @click="reset">重置</el-button>
        <div class="tb-right">
          <el-button size="small" :loading="loading" @click="load">刷新</el-button>
          <el-button size="small" :loading="exporting" @click="exportCsv">导出 CSV</el-button>
          <el-button size="small" type="warning" plain @click="purgeOpen = true">归档清理</el-button>
        </div>
      </div>

      <PageSkeleton v-if="initial" :rows="8" :cols="6" />
      <template v-else>
      <el-table v-loading="loading" :data="rows" size="small" stripe>
        <el-table-column prop="ts" label="时间" width="165">
          <template #default="{row}">{{ fmt(row.ts) }}</template>
        </el-table-column>
        <el-table-column prop="username" label="操作人" width="100" />
        <el-table-column prop="ip" label="IP" width="120" />
        <el-table-column label="动作" width="140">
          <template #default="{row}"><el-tag size="small" type="info">{{ row.action_label || row.action }}</el-tag></template>
        </el-table-column>
        <el-table-column prop="target" label="对象" width="160" show-overflow-tooltip />
        <el-table-column label="结果" width="86">
          <template #default="{row}">
            <el-tag size="small" :type="row.result === 'success' ? 'success' : row.result === 'rejected' ? 'warning' : 'danger'">
              {{ row.result === 'success' ? '成功' : row.result === 'rejected' ? '已驳回' : '失败' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="详情" min-width="240">
          <template #default="{row}">
            <span class="detail-text" :title="row.detail">{{ row.detail || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="request_id" label="请求ID" width="150">
          <template #default="{row}"><span class="muted">{{ row.request_id || '—' }}</span></template>
        </el-table-column>
      </el-table>
      <div v-if="!rows.length && !loading" class="empty">没有符合条件的审计记录</div>
      </template>
      <div v-if="total > 0" class="pager">
        <span class="pager-info">共 {{ total }} 条</span>
        <el-pagination :current-page="q.page" :page-size="q.pageSize" :page-sizes="[20, 50, 100]"
                       :total="total" layout="sizes, prev, pager, next, jumper" size="small" background
                       @current-change="p => { q.page = p; load() }"
                       @size-change="s => { q.pageSize = s; q.page = 1; load() }" />
      </div>
    </div>

    <el-dialog v-model="purgeOpen" title="归档清理审计日志" width="460px" append-to-body>
      <div class="code-tip" style="margin-bottom:12px">将删除早于指定天数的审计记录；删除前会先把这些记录导出为 CSV 归档到
        <code>output/audit_archive/</code>，归档文件保留可追溯。</div>
      <div class="flex-row">
        <span class="muted">保留最近</span>
        <el-input-number v-model="purgeDays" :min="1" :max="3650" size="small" />
        <span class="muted">天的记录</span>
      </div>
      <template #footer>
        <el-button @click="purgeOpen = false">取消</el-button>
        <el-button type="warning" :loading="purging" @click="doPurge">归档并清理</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const rows = ref([]), total = ref(0), actions = ref([]), loading = ref(false), exporting = ref(false)
const initial = ref(true)
const range = ref(null)
const q = reactive({ username: '', action: '', result: '', keyword: '', page: 1, pageSize: 20 })
const purgeOpen = ref(false), purgeDays = ref(90), purging = ref(false)

const fmt = v => v ? String(v).replace('T', ' ').slice(0, 19) : '—'

function params() {
  const p = { page: q.page, page_size: q.pageSize }
  if (q.username.trim()) p.username = q.username.trim()
  if (q.action) p.action = q.action
  if (q.result) p.result = q.result
  if (q.keyword.trim()) p.keyword = q.keyword.trim()
  if (range.value?.length === 2) { p.start = range.value[0]; p.end = range.value[1] }
  return p
}

async function load() {
  loading.value = true
  try {
    const r = await axios.get('/api/audit', { params: params(), headers: authHeader() })
    const d = r.data?.data ?? {}
    rows.value = d.items || []
    total.value = d.total || 0
    actions.value = d.actions || []
  } catch (e) { ElMessage.error('加载审计日志失败：' + (e.message || '')) }
  finally { loading.value = false; initial.value = false }
}
function search() { q.page = 1; load() }
function reset() { q.username = ''; q.action = ''; q.result = ''; q.keyword = ''; range.value = null; q.page = 1; load() }

async function exportCsv() {
  exporting.value = true
  try {
    const p = params(); delete p.page; delete p.page_size
    const r = await axios.get('/api/audit/export', { params: p, headers: authHeader(), responseType: 'blob' })
    const url = URL.createObjectURL(r.data)
    const a = document.createElement('a'); a.href = url
    a.download = 'audit_logs.csv'; a.click(); URL.revokeObjectURL(url)
    ElMessage.success('审计日志已导出')
  } catch (e) { ElMessage.error('导出失败：' + (e.message || '')) }
  finally { exporting.value = false }
}

async function doPurge() {
  try {
    await ElMessageBox.confirm(`确定归档并清理 ${purgeDays.value} 天前的审计日志？清理后库内不再保留这些记录（CSV 归档仍可查）。`, '归档清理', { type: 'warning' })
    purging.value = true
    const r = await axios.post('/api/audit/purge', { days: purgeDays.value }, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    ElMessage.success(d.message || `已归档 ${d.archived ?? 0} 条并清理`)
    purgeOpen.value = false; q.page = 1; load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '清理失败') }
  finally { purging.value = false }
}

onMounted(load)
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; margin: 12px 0 10px; }
.tb-right { margin-left: auto; display: flex; gap: 8px; }
.detail-text { display: inline-block; max-width: 100%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.pager { display: flex; align-items: center; justify-content: space-between; margin-top: 12px; }
.pager-info { font-size: 12px; color: var(--muted); }
</style>
