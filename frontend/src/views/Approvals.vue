<template>
  <div>
    <div class="card">
      <div class="card-title"><span class="bar"></span>待审批申请 <el-tag v-if="pending.length" type="danger" size="small">{{ pending.length }}</el-tag>
        <el-button size="small" style="margin-left:auto" :loading="loading" @click="load">刷新</el-button>
      </div>
      <PageSkeleton v-if="initial" :rows="3" :cols="3" />
      <template v-else>
      <div v-if="!pending.length" class="empty">暂无待审批申请。</div>
      <div v-for="r in pending" :key="r.id" class="req">
        <div class="req-head">
          <b>#{{ r.id }} · {{ r.filename }}</b>
          <span class="muted">{{ r.applicant }} 提交于 {{ r.ts }} → 追加到 {{ tableLabel[r.table] || r.table }}</span>
        </div>
        <div v-if="r.reason" class="reason">用途：{{ r.reason }}</div>
        <div class="req-actions">
          <el-button size="small" :loading="previewing === r.id" @click="preview(r.id)">预览与质量校验</el-button>
          <el-input v-model="notes[r.id]" size="small" placeholder="审批意见（可选）" style="width:200px" />
          <el-button type="success" size="small" @click="review(r.id, true)">批准</el-button>
          <el-button type="danger" size="small" @click="review(r.id, false)">驳回</el-button>
        </div>
        <div v-if="previewData[r.id]?.success" class="preview-box">
          <div class="preview-title">{{ previewData[r.id].filename }} · {{ previewData[r.id].rows }} 行 · {{ previewData[r.id].columns.length }} 列</div>
          <div class="preview-cols">字段：{{ previewData[r.id].columns.join('、') }}</div>
          <!-- 质量校验报告 -->
          <div v-if="previewData[r.id].report" class="quality">

            <el-tag size="small" :type="previewData[r.id].report.invalid ? 'warning' : 'success'">
              {{ previewData[r.id].report.invalid ? '存在异常行' : '质量校验通过' }}
            </el-tag>
            <span class="q-text">{{ previewData[r.id].report.summary }}</span>
          </div>
          <el-table v-if="previewData[r.id].report?.errors?.length" :data="previewData[r.id].report.errors" size="small" max-height="200" style="margin-bottom:8px">
            <el-table-column label="行号" width="86"><template #default="{row}">{{ row.row === 0 ? '整表' : row.row }}</template></el-table-column>
            <el-table-column prop="column" label="字段" width="120" />
            <el-table-column prop="reason" label="原因" min-width="220" />
          </el-table>
          <table class="pt">
            <thead><tr><th v-for="c in previewData[r.id].columns" :key="c">{{ c }}</th></tr></thead>
            <tbody><tr v-for="(row,i) in previewData[r.id].preview" :key="i"><td v-for="c in previewData[r.id].columns" :key="c">{{ row[c] }}</td></tr></tbody>
          </table>
        </div>
      </div>
      </template>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>已处理记录</div>
      <PageSkeleton v-if="initial" :rows="4" :cols="6" />
      <el-table v-else :data="processed" size="small" stripe empty-text="暂无已处理记录">
        <el-table-column prop="id" label="编号" width="70" />
        <el-table-column prop="applicant" label="申请人" width="100" />
        <el-table-column prop="filename" label="文件名" min-width="160" />
        <el-table-column label="状态" width="100"><template #default="{row}">
          <el-tag :type="statusType(row.status)" size="small">{{ statusText(row.status) }}</el-tag>
        </template></el-table-column>
        <el-table-column prop="imported_rows" label="导入行数" width="100" />
        <el-table-column prop="reviewer" label="审批人" width="100" />
        <el-table-column prop="review_ts" label="审批时间" width="165" />
        <el-table-column label="操作" min-width="250"><template #default="{row}">
          <template v-if="row.status === 'approved'">
            <el-button size="small" type="primary" :loading="importing===row.id" @click="doImport(row, !!skipMap[row.id])">执行导入</el-button>
            <el-button size="small" @click="preview(row.id)">查看校验</el-button>
            <el-checkbox v-if="previewData[row.id]?.report?.invalid > 0" v-model="skipMap[row.id]" size="small" style="margin-left:6px">跳过 {{ previewData[row.id].report.invalid }} 行异常</el-checkbox>
            <el-button v-if="previewData[row.id]?.report?.errors?.length" link size="small" type="primary" @click="importWithSkip(row)">按此导入</el-button>
          </template>
        </template></el-table-column>
      </el-table>
      <div v-if="importResult" class="import-result" :class="importResult.success ? 'ok' : 'bad'">{{ importResult.message }}</div>
    </div>

    <!-- 预览抽屉（已处理行查看） -->
    <el-drawer v-model="drawerOpen" title="申请文件预览与质量校验" size="620px" append-to-body>
      <div v-if="drawerData?.success">
        <div class="preview-title">{{ drawerData.filename }} · {{ drawerData.rows }} 行 · {{ drawerData.table }}</div>
        <div class="quality" style="margin:10px 0">
          <el-tag size="small" :type="drawerData.report?.invalid ? 'warning' : 'success'">{{ drawerData.report?.invalid ? '存在异常行' : '质量校验通过' }}</el-tag>
          <span class="q-text">{{ drawerData.report?.summary }}</span>
        </div>
        <el-table v-if="drawerData.report?.errors?.length" :data="drawerData.report.errors" size="small" max-height="240" style="margin-bottom:10px">
          <el-table-column label="行号" width="80"><template #default="{row}">{{ row.row === 0 ? '整表' : row.row }}</template></el-table-column>
          <el-table-column prop="column" label="字段" width="110" />
          <el-table-column prop="reason" label="原因" min-width="220" />
        </el-table>
        <table class="pt">
          <thead><tr><th v-for="c in drawerData.columns" :key="c">{{ c }}</th></tr></thead>
          <tbody><tr v-for="(row,i) in drawerData.preview" :key="i"><td v-for="c in drawerData.columns" :key="c">{{ row[c] }}</td></tr></tbody>
        </table>
      </div>
      <div v-else-if="drawerData" class="empty">{{ drawerData.message }}</div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import axios from 'axios'
import { ElMessage, ElMessageBox } from 'element-plus'
import { authHeader } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const tableLabel = { orders: '订单表', order_items: '订单明细表', customers: '客户表', products: '商品表', stores: '门店表', activities: '活动表', coupons: '优惠券表' }
const rows = ref([]), notes = ref({}), previewData = ref({}), importing = ref(null)
const loading = ref(false), initial = ref(true), previewing = ref(null), skipMap = ref({}), importResult = ref(null)
const drawerOpen = ref(false), drawerData = ref(null)
const pending = computed(() => rows.value.filter(r => r.status === 'pending'))
const processed = computed(() => rows.value.filter(r => r.status !== 'pending'))
const statusText = s => ({ pending: '待审批', approved: '已批准', rejected: '已驳回', imported: '已导入' }[s] || s)
const statusType = s => ({ pending: 'warning', approved: 'success', rejected: 'danger', imported: 'primary' }[s] || 'info')

async function load() {
  loading.value = true
  try { const r = await axios.get('/api/requests', { headers: authHeader() }); rows.value = r.data?.data ?? [] } catch (e) { ElMessage.error(e.message || '加载失败') }
  finally { loading.value = false; initial.value = false }
}
async function preview(id) {
  previewing.value = id
  try {
    const r = await axios.get(`/api/requests/${id}/preview`, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    if (!d.success) ElMessage.error(d.message || '预览失败')
    else previewData.value = { ...previewData.value, [id]: d }
  } catch (e) { ElMessage.error('预览失败：' + e.message) }
  finally { previewing.value = null }
}
async function review(id, approve) {
  try {
    const r = await axios.post(`/api/requests/${id}/review`, { approve, note: notes.value[id] || '' }, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    ElMessage({ message: d.message || (approve ? '已批准' : '已驳回'), type: d.success ? 'success' : 'error' })
    if (d.success) { delete notes.value[id]; load() }
  } catch (e) { ElMessage.error('请求失败：' + e.message) }
}
async function doImport(row, skip = false) {
  const id = row.id
  if (!skip && previewData.value[id]?.report?.invalid > 0 && !skipMap.value[id]) {
    try {
      await ElMessageBox.confirm(`该文件有 ${previewData.value[id].report.invalid} 行异常数据。直接导入会被质量校验拒绝；请先点「查看校验」，勾选「跳过异常行」后按此导入，或驳回让申请人修正。`, '存在异常行', { type: 'warning', confirmButtonText: '知道了' })
    } catch {}
    return
  }
  importing.value = id
  try {
    const r = await axios.post(`/api/requests/${id}/import`, {}, { params: { skip_invalid: skip ? true : false }, headers: authHeader() })
    const d = r.data?.data ?? r.data
    importResult.value = d
    ElMessage({ message: d.success ? `导入成功：${d.message}` : (d.message || '导入失败'), type: d.success ? 'success' : 'error' })
    if (d.success) load()
  } catch (e) { importResult.value = { success: false, message: e.message }; ElMessage.error('导入失败：' + e.message) }
  finally { importing.value = null }
}
function importWithSkip(row) { doImport(row, true) }

onMounted(load)
</script>

<style scoped>
.req { border: 1px solid #e5e7eb; border-radius: 8px; padding: 12px 14px; margin-bottom: 10px; background: #fcfdff; }
.req-head { display: flex; gap: 12px; align-items: baseline; flex-wrap: wrap; font-size: 13px; color: #1f2937; }
.muted { font-size: 12px; color: #9ca3af; }
.reason { font-size: 12px; color: #6b7280; margin: 8px 0; }
.req-actions { display: flex; gap: 8px; margin-top: 10px; flex-wrap: wrap; }
.preview-box { margin-top: 12px; border: 1px solid #dbeafe; background: #f8fbff; border-radius: 6px; padding: 10px; }
.preview-title { font-size: 12px; color: #1a4d73; font-weight: 500; }
.preview-cols { font-size: 11px; color: #9ca3af; margin: 6px 0; }
.quality { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin: 6px 0; }
.q-text { font-size: 12px; color: #4b5563; }
.pt { width: 100%; border-collapse: collapse; font-size: 11px; overflow-x: auto; display: block; }
.pt th, .pt td { border: 1px solid #e5e7eb; padding: 4px 8px; text-align: left; white-space: nowrap; }
.pt th { background: #eef4fc; color: #374151; }
.import-result { margin-top: 10px; padding: 8px 10px; border-radius: 6px; font-size: 12px; }
.import-result.ok { background: #e1f5ee; color: #0f6e56; }
.import-result.bad { background: #fcebeb; color: #a32d2d; }
</style>
