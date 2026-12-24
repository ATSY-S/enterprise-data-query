<template>
  <div>
    <el-tabs v-model="tab" class="page-tabs">
      <el-tab-pane label="用户管理" name="users" />
      <el-tab-pane label="角色与权限" name="roles" />
    </el-tabs>

    <!-- 用户管理 -->
    <div v-if="tab === 'users'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>账号列表
          <span class="muted" style="font-weight:400">共 {{ users.length }} 个账号</span>
          <el-button type="primary" size="small" style="margin-left:auto" @click="openCreate">新建用户</el-button>
        </div>
        <div class="toolbar">
          <el-input v-model="kw" size="small" placeholder="搜用户名 / 姓名" clearable style="width:220px" />
          <el-select v-model="roleFilter" size="small" placeholder="全部角色" clearable style="width:150px">
            <el-option v-for="r in roles" :key="r.name" :label="r.label" :value="r.name" />
          </el-select>
          <el-select v-model="statusFilter" size="small" placeholder="全部状态" clearable style="width:130px">
            <el-option label="正常" value="active" />
            <el-option label="已禁用" value="disabled" />
            <el-option label="已锁定" value="locked" />
          </el-select>
          <el-button size="small" :loading="loading" style="margin-left:auto" @click="load">刷新</el-button>
        </div>
        <PageSkeleton v-if="initial" :rows="6" :cols="6" />
        <el-table v-else v-loading="loading" :data="filtered" size="small" stripe>
          <el-table-column prop="username" label="用户名" width="110">
            <template #default="{row}"><b>{{ row.username }}</b></template>
          </el-table-column>
          <el-table-column prop="display_name" label="姓名" width="85" />
          <el-table-column label="角色" width="110">
            <template #default="{row}">
              <el-tag size="small" :type="row.role === 'admin' ? 'warning' : 'info'">{{ row.role_label || row.role }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{row}">
              <el-tag v-if="isLocked(row)" size="small" type="danger">已锁定</el-tag>
              <el-tag v-else-if="row.status === 'disabled'" size="small" type="info">已禁用</el-tag>
              <el-tag v-else size="small" type="success">正常</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="首次改密" width="85">
            <template #default="{row}">
              <el-tag v-if="row.must_change_password" size="small" type="warning">待改密</el-tag>
              <span v-else class="muted">—</span>
            </template>
          </el-table-column>
          <el-table-column prop="last_login_at" label="最近登录" width="145">
            <template #default="{row}">{{ fmt(row.last_login_at) }}</template>
          </el-table-column>
          <el-table-column prop="created_at" label="创建时间" width="145">
            <template #default="{row}">{{ fmt(row.created_at) }}</template>
          </el-table-column>
          <el-table-column label="操作" width="280" fixed="right">
            <template #default="{row}">
              <div class="op-btns">
                <el-button link size="small" @click="openEdit(row)">编辑</el-button>
                <el-button link size="small" @click="resetPwd(row)">重置密码</el-button>
                <el-button v-if="isLocked(row)" link size="small" type="warning" @click="unlock(row)">解锁</el-button>
                <el-button link size="small" @click="forceLogout(row)">强制下线</el-button>
                <el-button link size="small" :type="row.status === 'disabled' ? 'success' : 'danger'"
                           @click="toggleStatus(row)">{{ row.status === 'disabled' ? '启用' : '禁用' }}</el-button>
                <el-button link size="small" type="danger" @click="removeUser(row)">删除</el-button>
              </div>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="!filtered.length && !loading && !initial" class="empty">没有符合条件的账号</div>
      </div>
    </div>

    <!-- 角色与权限 -->
    <div v-else>
      <div class="card">
        <div class="card-title"><span class="bar"></span>角色列表
          <el-button type="primary" size="small" style="margin-left:auto" @click="openRole(null)">新建角色</el-button>
        </div>
        <div class="code-tip">权限点控制「能看到哪些页面、能做哪些操作」；数据范围（行级）与脱敏字段（列级）用于限制业务数据可见范围。
          内置管理员角色不可修改。</div>
        <PageSkeleton v-if="initial" :rows="4" :cols="5" />
        <el-table v-else :data="roles" size="small" stripe style="margin-top:12px">
          <el-table-column prop="name" label="角色标识" width="120" />
          <el-table-column prop="label" label="名称" width="130" />
          <el-table-column label="权限点" min-width="300">
            <template #default="{row}">
              <el-tag v-if="isAll(row)" size="small" type="warning">全部权限</el-tag>
              <template v-else>
                <el-tag v-for="p in row.permissions" :key="p" size="small" type="info" style="margin:2px 4px 2px 0">
                  {{ permLabel(p) }}
                </el-tag>
                <span v-if="!row.permissions?.length" class="muted">无</span>
              </template>
            </template>
          </el-table-column>
          <el-table-column label="数据范围" width="150">
            <template #default="{row}">
              <span v-if="!row.row_scope || !Object.keys(row.row_scope).length" class="muted">全量</span>
              <el-tag v-else size="small" type="info">{{ scopeText(row.row_scope) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="脱敏字段" width="120">
            <template #default="{row}">
              <span v-if="!row.mask_columns?.length" class="muted">无</span>
              <span v-else>{{ row.mask_columns.join('、') }}</span>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="130" fixed="right">
            <template #default="{row}">
              <el-button link size="small" :disabled="row.name === 'admin'" @click="openRole(row)">编辑</el-button>
              <el-button link size="small" type="danger" :disabled="row.builtin || row.name === 'admin'" @click="removeRole(row)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <!-- 新建用户 -->
    <el-dialog v-model="createOpen" title="新建用户" width="460px" append-to-body>
      <el-form label-width="86px" size="small">
        <el-form-item label="用户名"><el-input v-model="form.username" placeholder="字母/数字/下划线，3~30 位" /></el-form-item>
        <el-form-item label="姓名"><el-input v-model="form.display_name" placeholder="显示名称" /></el-form-item>
        <el-form-item label="角色">
          <el-select v-model="form.role" style="width:100%">
            <el-option v-for="r in roles" :key="r.name" :label="r.label + '（' + r.name + '）'" :value="r.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="初始密码">
          <el-input v-model="form.password" placeholder="留空自动生成随机临时密码" show-password />
        </el-form-item>
        <el-form-item label="首次改密">
          <el-switch v-model="form.must_change_password" />
          <span class="muted" style="margin-left:8px">开启后首次登录强制修改密码</span>
        </el-form-item>
      </el-form>
      <el-alert v-if="createdTemp" type="success" :closable="false" show-icon style="margin-bottom:8px"
                :title="'已创建 ' + createdTemp.username + '，初始密码：' + createdTemp.password + '（仅显示一次，请转交用户）'" />
      <template #footer>
        <el-button @click="createOpen = false">关闭</el-button>
        <el-button type="primary" :loading="busy" @click="createUser">创建</el-button>
      </template>
    </el-dialog>

    <!-- 编辑用户 -->
    <el-dialog v-model="editOpen" :title="'编辑用户：' + (editForm.username || '')" width="440px" append-to-body>
      <el-form label-width="86px" size="small">
        <el-form-item label="姓名"><el-input v-model="editForm.display_name" /></el-form-item>
        <el-form-item label="角色">
          <el-select v-model="editForm.role" style="width:100%" :disabled="editForm.username === 'admin'">
            <el-option v-for="r in roles" :key="r.name" :label="r.label + '（' + r.name + '）'" :value="r.name" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="editForm.status" style="width:100%">
            <el-option label="正常" value="active" />
            <el-option label="已禁用" value="disabled" />
          </el-select>
        </el-form-item>
        <el-form-item label="首次改密"><el-switch v-model="editForm.must_change_password" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="saveEdit">保存</el-button>
      </template>
    </el-dialog>

    <!-- 角色编辑 -->
    <el-dialog v-model="roleOpen" :title="roleForm.original ? '编辑角色：' + roleForm.name : '新建角色'" width="640px" append-to-body>
      <el-form label-width="92px" size="small">
        <el-form-item label="角色标识">
          <el-input v-model="roleForm.name" :disabled="!!roleForm.original" placeholder="字母开头，2~30 位字母/数字/下划线" />
        </el-form-item>
        <el-form-item label="角色名称"><el-input v-model="roleForm.label" placeholder="如：数据专员" /></el-form-item>
        <el-form-item label="权限点">
          <div class="perm-grid">
            <el-checkbox v-for="p in permList" :key="p.value" v-model="roleForm.permissions" :value="p.value" :label="p.value">
              {{ p.label }}
            </el-checkbox>
          </div>
        </el-form-item>
        <el-form-item label="可见数据表">
          <el-select v-model="roleForm.allowed_tables" multiple collapse-tags placeholder="不选 = 全部业务表" style="width:100%">
            <el-option v-for="t in allTables" :key="t" :label="tableLabel[t] || t" :value="t" />
          </el-select>
        </el-form-item>
        <el-form-item label="行级范围">
          <el-select v-model="roleForm.scopeRegion" clearable placeholder="不限地区（全量）" style="width:100%">
            <el-option v-for="r in regions" :key="r" :label="r + ' 大区'" :value="r" />
          </el-select>
          <span class="muted" style="display:block;margin-top:4px">仅对订单/门店/活动/优惠券等带 region 字段的表生效</span>
        </el-form-item>
        <el-form-item label="脱敏字段">
          <el-select v-model="roleForm.mask_columns" multiple allow-create filterable default-first-option
                     placeholder="输入列名回车，如 phone、name" style="width:100%">
            <el-option v-for="c in commonMaskCols" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="roleOpen = false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="saveRole">保存角色</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader, currentUser } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const tab = ref('users')
const users = ref([]), roles = ref([]), permList = ref([])
const loading = ref(false), initial = ref(true), busy = ref(false)
const kw = ref(''), roleFilter = ref(''), statusFilter = ref('')
const me = currentUser()?.username

const allTables = ['orders', 'order_items', 'customers', 'products', 'stores', 'activities', 'coupons', 'employees']
const tableLabel = { orders: '订单表', order_items: '订单明细表', customers: '客户表', products: '商品表', stores: '门店表', activities: '活动表', coupons: '优惠券表', employees: '员工表' }
const regions = ['华北', '华东', '华南', '华中', '西南', '西北', '东北', '海外']
const commonMaskCols = ['name', 'phone', 'id_card', 'email', 'address']
const permLabel = p => permList.value.find(x => x.value === p)?.label || p

const isLocked = u => !!(u.locked_until && new Date(u.locked_until).getTime() > Date.now())
const fmt = v => v ? String(v).replace('T', ' ').slice(0, 16) : '—'
const isAll = r => (r.permissions || []).includes('*')
const scopeText = s => Object.entries(s || {}).map(([k, v]) => `${k}=${Array.isArray(v) ? v.join('/') : v}`).join('，')

const filtered = computed(() => {
  const q = kw.value.trim().toLowerCase()
  return users.value.filter(u => {
    if (q && ![u.username, u.display_name].some(x => (x || '').toLowerCase().includes(q))) return false
    if (roleFilter.value && u.role !== roleFilter.value) return false
    if (statusFilter.value === 'locked' ? !isLocked(u) : statusFilter.value && (u.status || 'active') !== statusFilter.value) return false
    return true
  })
})

async function load() {
  loading.value = true
  try {
    const [u, r, p] = await Promise.all([
      axios.get('/api/users', { headers: authHeader() }),
      axios.get('/api/roles', { headers: authHeader() }),
      axios.get('/api/permissions', { headers: authHeader() }),
    ])
    users.value = u.data?.data ?? []
    roles.value = r.data?.data ?? []
    permList.value = p.data?.data ?? []
  } catch (e) { ElMessage.error('加载失败：' + e.message) }
  finally { loading.value = false; initial.value = false }
}

// ---- 新建 / 编辑 ----
const createOpen = ref(false), createdTemp = ref(null)
const form = ref({ username: '', display_name: '', role: 'user', password: '', must_change_password: true })
function openCreate() {
  createdTemp.value = null
  form.value = { username: '', display_name: '', role: 'user', password: '', must_change_password: true }
  createOpen.value = true
}
async function createUser() {
  if (!form.value.username.trim()) { ElMessage.warning('请填写用户名'); return }
  busy.value = true
  try {
    const r = await axios.post('/api/users', form.value, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    if (d.temp_password) {
      createdTemp.value = { username: d.user?.username || form.value.username, password: d.temp_password }
      form.value = { username: '', display_name: '', role: 'user', password: '', must_change_password: true }
      ElMessage.success('用户已创建')
    } else {
      ElMessage.success(d.message || '用户已创建'); createOpen.value = false
    }
    load()
  } catch (e) { ElMessage.error(e.message || '创建失败') }
  finally { busy.value = false }
}

const editOpen = ref(false)
const editForm = ref({})
function openEdit(u) {
  editForm.value = { username: u.username, display_name: u.display_name || '', role: u.role,
    status: u.status || 'active', must_change_password: !!u.must_change_password }
  editOpen.value = true
}
async function saveEdit() {
  busy.value = true
  try {
    const { username, ...patch } = editForm.value
    await axios.put(`/api/users/${encodeURIComponent(username)}`, patch, { headers: authHeader() })
    ElMessage.success('已保存'); editOpen.value = false; load()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { busy.value = false }
}

async function resetPwd(u) {
  try {
    const { value } = await ElMessageBox.prompt(`为用户 ${u.username} 设置新密码（留空则生成随机临时密码）`, '重置密码', {
      confirmButtonText: '重置', cancelButtonText: '取消', inputPlaceholder: '新密码（至少 8 位，含字母和数字）', inputValue: '',
    })
    const r = await axios.post(`/api/users/${encodeURIComponent(u.username)}/reset-password`, { new_password: value || null }, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    if (d.temp_password) {
      ElMessageBox.alert(`临时密码：${d.temp_password}（仅显示一次，请转交用户，首次登录需改密）`, '密码已重置', { confirmButtonText: '我已记录' })
    } else { ElMessage.success(d.message || '密码已重置') }
    load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
}
async function unlock(u) {
  try {
    await axios.post(`/api/users/${encodeURIComponent(u.username)}/unlock`, {}, { headers: authHeader() })
    ElMessage.success('已解锁'); load()
  } catch (e) { ElMessage.error(e.message || '操作失败') }
}
async function forceLogout(u) {
  try {
    const r = await axios.post(`/api/users/${encodeURIComponent(u.username)}/force-logout`, {}, { headers: authHeader() })
    ElMessage.success(r.data?.data?.message || '已强制下线'); load()
  } catch (e) { ElMessage.error(e.message || '操作失败') }
}
async function toggleStatus(u) {
  const next = u.status === 'disabled' ? 'active' : 'disabled'
  if (next === 'disabled' && u.username === me) { ElMessage.warning('不能禁用自己的账号'); return }
  try {
    await axios.put(`/api/users/${encodeURIComponent(u.username)}`, { status: next }, { headers: authHeader() })
    ElMessage.success(next === 'disabled' ? '已禁用（会话已下线）' : '已启用'); load()
  } catch (e) { ElMessage.error(e.message || '操作失败') }
}
async function removeUser(u) {
  if (u.username === me) { ElMessage.warning('不能删除自己的账号'); return }
  try {
    await ElMessageBox.confirm(`确定删除用户 ${u.username}？该操作不可恢复。`, '删除用户', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
    await axios.delete(`/api/users/${encodeURIComponent(u.username)}`, { headers: authHeader() })
    ElMessage.success('已删除'); load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '删除失败') }
}

// ---- 角色 ----
const roleOpen = ref(false)
const roleForm = ref({ original: '', name: '', label: '', permissions: [], allowed_tables: [], scopeRegion: '', mask_columns: [] })
function openRole(r) {
  if (r) {
    roleForm.value = { original: r.name, name: r.name, label: r.label || '', permissions: [...(r.permissions || [])].filter(p => p !== '*'),
      allowed_tables: [...(r.allowed_tables || [])], scopeRegion: r.row_scope?.region || '', mask_columns: [...(r.mask_columns || [])] }
  } else {
    roleForm.value = { original: '', name: '', label: '', permissions: ['query:ask', 'metrics:view'], allowed_tables: [], scopeRegion: '', mask_columns: [] }
  }
  roleOpen.value = true
}
async function saveRole() {
  const f = roleForm.value
  if (!f.name.trim()) { ElMessage.warning('请填写角色标识'); return }
  busy.value = true
  try {
    const payload = { label: f.label || f.name, permissions: f.permissions,
      allowed_tables: f.allowed_tables, mask_columns: f.mask_columns,
      row_scope: f.scopeRegion ? { region: f.scopeRegion } : {} }
    await axios.post(`/api/roles/${encodeURIComponent(f.name)}`, payload, { headers: authHeader() })
    ElMessage.success('角色已保存'); roleOpen.value = false; load()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { busy.value = false }
}
async function removeRole(r) {
  try {
    await ElMessageBox.confirm(`确定删除角色「${r.label || r.name}」？已有用户仍在使用时将无法删除。`, '删除角色', { type: 'warning' })
    await axios.delete(`/api/roles/${encodeURIComponent(r.name)}`, { headers: authHeader() })
    ElMessage.success('已删除'); load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '删除失败') }
}

onMounted(load)
</script>

<style scoped>
.toolbar { display: flex; gap: 8px; flex-wrap: wrap; margin-bottom: 10px; align-items: center; }
.perm-grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 4px 10px; max-height: 220px; overflow: auto;
  border: 1px solid var(--border); border-radius: 6px; padding: 8px 10px; width: 100%; }
</style>
