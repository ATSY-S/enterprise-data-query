<template>
  <div>
    <el-tabs v-model="tab" class="page-tabs">
      <el-tab-pane label="数据源" name="ds" />
      <el-tab-pane label="数据字典" name="dict" />
      <el-tab-pane label="备份与恢复" name="backup" />
    </el-tabs>

    <!-- 数据源 -->
    <div v-if="tab === 'ds'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>业务数据源
          <el-button size="small" type="primary" style="margin-left:auto" @click="openEdit(null)">新增数据源</el-button>
          <el-button size="small" @click="restoreDefault">恢复默认 SQLite</el-button>
        </div>
        <div class="code-tip">支持 SQLite 与 MySQL。切换前必须先「测试连接」通过，且仅允许只读（readonly）数据源上线；
          切换即时生效并持久化，重启后端自动恢复上次激活的数据源。默认数据源无需重复配置。</div>

        <div v-if="health" class="mini-card" style="margin-top:12px">
          <div class="flex-row">
            <el-tag :type="health.success ? 'success' : 'danger'" size="small">{{ health.success ? '运行正常' : '异常' }}</el-tag>
            <b>当前数据源：{{ health.db_label || '—' }}</b>
            <span class="muted" v-if="health.message">{{ health.message }}</span>
            <span v-if="health.latency_ms != null" class="muted" style="margin-left:auto">探活 {{ health.latency_ms }} ms</span>
          </div>
        </div>

        <PageSkeleton v-if="initial" :rows="4" :cols="5" />
        <el-table v-else :data="items" size="small" stripe style="margin-top:12px">
          <el-table-column prop="name" label="名称" min-width="140">
            <template #default="{row}">
              <b>{{ row.name }}</b>
              <el-tag v-if="row.is_default" size="small" type="info" style="margin-left:4px">默认</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="类型" width="90"><template #default="{row}">
            <el-tag size="small" :type="row.db_type === 'mysql' ? 'warning' : 'info'">{{ row.db_type === 'mysql' ? 'MySQL' : 'SQLite' }}</el-tag>
          </template></el-table-column>
          <el-table-column label="连接信息" min-width="230">
            <template #default="{row}">
              <span v-if="row.db_type === 'mysql'">{{ row.username }}@{{ row.host }}:{{ row.port }}/{{ row.database }}</span>
              <span v-else class="mono">{{ row.database }}</span>
            </template>
          </el-table-column>
          <el-table-column label="只读" width="70">
            <template #default="{row}"><el-tag size="small" :type="row.readonly ? 'success' : 'danger'">{{ row.readonly ? '是' : '否' }}</el-tag></template>
          </el-table-column>
          <el-table-column label="操作" width="230" fixed="right">
            <template #default="{row}">
              <el-button link size="small" :loading="testingId === row.id" @click="test(row)">测试</el-button>
              <el-button v-if="!row.is_default" link size="small" :loading="activatingId === row.id" type="primary" @click="activate(row)">切换启用</el-button>
              <el-button v-if="!row.is_default" link size="small" @click="openEdit(row)">编辑</el-button>
              <el-button v-if="!row.is_default" link size="small" type="danger" @click="remove(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>

        <div v-if="testResult" class="mini-card" style="margin-top:12px">
          <el-tag :type="testResult.success ? 'success' : 'danger'" size="small">{{ testResult.success ? '连接成功' : '连接失败' }}</el-tag>
          <span style="margin-left:8px">{{ testResult.message }}</span>
          <span v-if="testResult.latency_ms != null" class="muted" style="margin-left:8px">{{ testResult.latency_ms }} ms</span>
        </div>
      </div>
    </div>

    <!-- 数据字典 -->
    <div v-if="tab === 'dict'" v-loading="dictLoading">
      <div class="card">
        <div class="card-title"><span class="bar"></span>数据字典
          <el-input v-model="dictKw" size="small" placeholder="搜表名 / 字段 / 说明" clearable style="width:220px;margin-left:auto" />
          <el-button size="small" :loading="dictLoading" @click="loadDict">刷新</el-button>
        </div>
        <div class="code-tip">字段类型、是否必填、中文说明、外键与示例值；也是导入质量校验、语义层与提示词裁剪的元数据来源。</div>
        <PageSkeleton v-if="dictInitial" :rows="8" :cols="5" />
        <template v-else>
        <div v-for="t in filteredDict" :key="t.table" class="dict-table">
          <div class="section-title">{{ t.label }} <code class="mono">{{ t.table }}</code>
            <span class="muted" style="font-weight:400"> · {{ t.rows }} 行 · {{ t.columns.length }} 字段</span></div>
          <el-table :data="t.columns" size="small" stripe>
            <el-table-column prop="name" label="字段" width="150">
              <template #default="{row}">
                <code class="mono">{{ row.name }}</code>
                <el-tag v-if="row.pk" size="small" type="warning" style="margin-left:4px">主键</el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="type" label="类型" width="100" />
            <el-table-column label="必填" width="70"><template #default="{row}">{{ row.required ? '是' : '' }}</template></el-table-column>
            <el-table-column prop="note" label="中文说明" min-width="150" />
            <el-table-column label="外键" width="140"><template #default="{row}"><span v-if="row.fk" class="mono">{{ row.fk }}</span></template></el-table-column>
            <el-table-column prop="sample" label="示例值" min-width="140" show-overflow-tooltip />
          </el-table>
        </div>
        <div v-if="!filteredDict.length && !dictLoading" class="empty">没有匹配的表或字段</div>
        </template>
      </div>
    </div>

    <!-- 备份 -->
    <div v-if="tab === 'backup'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>数据备份
          <el-button size="small" type="primary" style="margin-left:auto" :loading="backingUp" @click="createBackup">立即备份</el-button>
        </div>
        <div class="code-tip">备份会把业务库与元数据库（历史、口径、用户、审计等）一致性快照打包为 ZIP，存于 <code>output/backups/</code>。
          恢复前系统会自动再对当前数据做一次备份，可回退。标注「自动」的是后台按策略定时生成的备份（策略在「系统设置 → 告警与保留」调整）。</div>
        <PageSkeleton v-if="backupInitial" :rows="4" :cols="5" />
        <el-table v-else :data="backups" size="small" stripe style="margin-top:12px" empty-text="暂无备份">
          <el-table-column prop="filename" label="备份文件" min-width="200">
            <template #default="{row}">
              <el-tag v-if="row.auto" size="small" type="primary" effect="plain" style="margin-right:6px">自动</el-tag>
              <span class="mono">{{ row.filename }}</span>
            </template>
          </el-table-column>
          <el-table-column label="大小" width="100"><template #default="{row}">{{ row.size_kb }} KB</template></el-table-column>
          <el-table-column prop="created_by" label="创建人" width="100" />
          <el-table-column prop="created_at" label="创建时间" width="165"><template #default="{row}">{{ fmt(row.created_at) }}</template></el-table-column>
          <el-table-column prop="note" label="备注" min-width="140" show-overflow-tooltip />
          <el-table-column label="操作" width="170" fixed="right">
            <template #default="{row}">
              <el-button link size="small" @click="downloadBackup(row)">下载</el-button>
              <el-button link size="small" type="warning" :loading="restoring === row.filename" @click="restore(row)">恢复</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 数据源编辑 -->
    <el-dialog v-model="editOpen" :title="form.id ? '编辑数据源' : '新增数据源'" width="520px" append-to-body>
      <el-form label-width="100px" size="small">
        <el-form-item label="名称"><el-input v-model="form.name" placeholder="如：生产业务库（只读）" /></el-form-item>
        <el-form-item label="类型">
          <el-radio-group v-model="form.db_type">
            <el-radio value="sqlite">SQLite</el-radio>
            <el-radio value="mysql">MySQL</el-radio>
          </el-radio-group>
        </el-form-item>
        <template v-if="form.db_type === 'mysql'">
          <el-form-item label="主机"><el-input v-model="form.host" placeholder="127.0.0.1" /></el-form-item>
          <el-form-item label="端口"><el-input-number v-model="form.port" :min="1" :max="65535" style="width:100%" /></el-form-item>
          <el-form-item label="用户名"><el-input v-model="form.username" /></el-form-item>
          <el-form-item label="密码"><el-input v-model="form.password" type="password" show-password placeholder="编辑时留空表示不修改" /></el-form-item>
          <el-form-item label="数据库名"><el-input v-model="form.database" /></el-form-item>
        </template>
        <el-form-item v-else label="文件路径">
          <el-input v-model="form.database" placeholder="相对项目根目录的路径，或绝对路径，如 data/enterprise.db" />
        </el-form-item>
        <el-form-item label="只读">
          <el-switch v-model="form.readonly" />
          <span class="muted" style="margin-left:8px">生产环境必须保持只读</span>
        </el-form-item>
      </el-form>
      <div v-if="formMsg" class="mini-card" style="margin-bottom:8px">
        <el-tag :type="formTestOk ? 'success' : 'danger'" size="small">{{ formTestOk ? '测试通过' : '测试失败' }}</el-tag>
        <span style="margin-left:6px;font-size:12px">{{ formMsg }}</span>
      </div>
      <template #footer>
        <el-button @click="testForm" :loading="busy">测试连接</el-button>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="save">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, watch, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const tab = ref('ds')
const initial = ref(true), dictInitial = ref(true), backupInitial = ref(true)
const items = ref([]), health = ref(null)
const testResult = ref(null), testingId = ref(null), activatingId = ref(null)
const backups = ref([]), backingUp = ref(false), restoring = ref('')
const dict = ref([]), dictLoading = ref(false), dictKw = ref('')
const editOpen = ref(false), busy = ref(false), formMsg = ref(''), formTestOk = ref(false)
const form = ref({ id: null, name: '', db_type: 'sqlite', host: '', port: 3306, username: '', password: '', database: '', readonly: true })

const fmt = v => v ? String(v).replace('T', ' ').slice(0, 19) : '—'

const filteredDict = computed(() => {
  const q = dictKw.value.trim().toLowerCase()
  if (!q) return dict.value
  return dict.value.map(t => ({
    ...t,
    columns: t.columns.filter(c => [c.name, c.note, c.sample, c.type].some(v => (v || '').toLowerCase().includes(q))),
  })).filter(t => t.columns.length || t.table.toLowerCase().includes(q) || (t.label || '').toLowerCase().includes(q))
})

async function load() {
  try {
    const r = await axios.get('/api/datasources', { headers: authHeader() })
    const d = r.data?.data ?? {}
    items.value = d.items || []; health.value = d.health || null
  } catch (e) { ElMessage.error('加载数据源失败：' + (e.message || '')) }
  finally { initial.value = false }
}
async function test(row) {
  testingId.value = row.id; testResult.value = null
  try {
    const r = await axios.post(`/api/datasources/${row.id}/test`, {}, { headers: authHeader() })
    testResult.value = { ...(r.data?.data ?? {}), name: row.name }
  } catch (e) { testResult.value = { success: false, message: e.message || '测试失败' } }
  finally { testingId.value = null }
}
async function activate(row) {
  try {
    await ElMessageBox.confirm(`确定切换到数据源「${row.name}」？切换后所有查询都将访问该数据源（需先测试通过且为只读）。`, '切换数据源', { type: 'warning' })
    activatingId.value = row.id
    const r = await axios.post(`/api/datasources/${row.id}/activate`, {}, { headers: authHeader() })
    ElMessage.success(r.data?.data?.message || '已切换')
    load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '切换失败') }
  finally { activatingId.value = null }
}
async function restoreDefault() {
  try {
    await ElMessageBox.confirm('确定恢复使用默认 SQLite 业务库（data/enterprise.db）？', '恢复默认数据源', { type: 'warning' })
    const r = await axios.post('/api/datasources/restore-default', {}, { headers: authHeader() })
    ElMessage.success(r.data?.data?.message || '已恢复默认'); load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
}
function openEdit(row) {
  formMsg.value = ''; formTestOk.value = false
  form.value = row
    ? { id: row.id, name: row.name, db_type: row.db_type, host: row.host || '', port: row.port || 3306,
        username: row.username || '', password: '', database: row.database || '', readonly: !!row.readonly }
    : { id: null, name: '', db_type: 'sqlite', host: '', port: 3306, username: '', password: '', database: '', readonly: true }
  editOpen.value = true
}
function payloadOf() {
  const f = form.value
  const p = { name: f.name, db_type: f.db_type, database: f.database, readonly: !!f.readonly }
  if (f.db_type === 'mysql') Object.assign(p, { host: f.host, port: f.port, username: f.username })
  if (f.password) p.password = f.password
  return p
}
async function testForm() {
  busy.value = true; formMsg.value = ''
  try {
    const r = await axios.post('/api/datasources/test', payloadOf(), { headers: authHeader() })
    const d = r.data?.data ?? {}
    formTestOk.value = !!d.success; formMsg.value = d.message || (d.success ? '连接成功' : '连接失败')
  } catch (e) { formTestOk.value = false; formMsg.value = e.message || '测试失败' }
  finally { busy.value = false }
}
async function save() {
  if (!form.value.name.trim()) { ElMessage.warning('请填写名称'); return }
  busy.value = true
  try {
    if (form.value.id) await axios.put(`/api/datasources/${form.value.id}`, payloadOf(), { headers: authHeader() })
    else await axios.post('/api/datasources', payloadOf(), { headers: authHeader() })
    ElMessage.success('已保存'); editOpen.value = false; load()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { busy.value = false }
}
async function remove(row) {
  try {
    await ElMessageBox.confirm(`确定删除数据源「${row.name}」？`, '删除数据源', { type: 'warning' })
    await axios.delete(`/api/datasources/${row.id}`, { headers: authHeader() })
    ElMessage.success('已删除'); load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '删除失败') }
}

async function loadDict() {
  dictLoading.value = true
  try {
    const r = await axios.get('/api/dictionary', { headers: authHeader() })
    dict.value = r.data?.data?.tables ?? []
  } catch (e) { ElMessage.error('加载数据字典失败：' + (e.message || '')) }
  finally { dictLoading.value = false; dictInitial.value = false }
}
async function loadBackups() {
  try { const r = await axios.get('/api/backups', { headers: authHeader() }); backups.value = r.data?.data ?? [] } catch {}
  finally { backupInitial.value = false }
}
async function createBackup() {
  backingUp.value = true
  try {
    const r = await axios.post('/api/backups', { note: '手动备份' }, { headers: authHeader() })
    const d = r.data?.data ?? {}
    ElMessage.success(d.success ? `备份完成：${d.filename}` : (d.message || '备份失败'))
    loadBackups()
  } catch (e) { ElMessage.error(e.message || '备份失败') }
  finally { backingUp.value = false }
}
async function restore(row) {
  try {
    await ElMessageBox.confirm(`确定从「${row.filename}」恢复数据？当前数据会先自动备份，恢复后可能需要刷新页面重新登录。`, '恢复备份', { type: 'warning' })
    restoring.value = row.filename
    const r = await axios.post('/api/backups/restore', { filename: row.filename }, { headers: authHeader() })
    const d = r.data?.data ?? {}
    ElMessage.success(d.success ? `已恢复（恢复前自动备份：${d.auto_backup || '—'}）` : (d.message || '恢复失败'))
    loadBackups(); load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '恢复失败') }
  finally { restoring.value = '' }
}
async function downloadBackup(row) {
  try {
    const r = await axios.get(`/api/backups/${encodeURIComponent(row.filename)}/download`, { headers: authHeader(), responseType: 'blob' })
    const url = URL.createObjectURL(r.data)
    const a = document.createElement('a'); a.href = url; a.download = row.filename; a.click(); URL.revokeObjectURL(url)
  } catch (e) { ElMessage.error(e.message || '下载失败') }
}

watch(tab, t => {
  if (t === 'dict' && !dict.value.length) loadDict()
  if (t === 'backup') loadBackups()
})
onMounted(load)
</script>

<style scoped>
.mono { font-family: Consolas, Monaco, monospace; font-size: 12px; }
.dict-table { margin-bottom: 14px; }
</style>
