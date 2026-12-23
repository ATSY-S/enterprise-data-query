<template>
  <div>
    <div class="grid-2">
      <div class="card">
        <div class="card-title"><span class="bar"></span>个人资料</div>
        <el-form label-width="86px" size="small">
          <el-form-item label="用户名"><el-input :model-value="me.username" disabled /></el-form-item>
          <el-form-item label="角色"><el-input :model-value="roleLabel" disabled /></el-form-item>
          <el-form-item label="显示名称"><el-input v-model="displayName" maxlength="40" placeholder="显示名称" /></el-form-item>
        </el-form>
        <el-button type="primary" :loading="saving" @click="saveProfile">保存资料</el-button>
      </div>

      <div class="card">
        <div class="card-title"><span class="bar"></span>修改密码</div>
        <div class="code-tip">新密码至少 8 位，包含字母和数字；修改成功后除当前设备外的其他会话会被强制下线。</div>
        <el-form label-width="86px" size="small" style="margin-top:12px">
          <el-form-item label="原密码"><el-input v-model="pwd.old" type="password" show-password /></el-form-item>
          <el-form-item label="新密码"><el-input v-model="pwd.new1" type="password" show-password /></el-form-item>
          <el-form-item label="确认新密码"><el-input v-model="pwd.new2" type="password" show-password /></el-form-item>
        </el-form>
        <el-button type="primary" :loading="changing" @click="changePwd">修改密码</el-button>
      </div>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>在线会话
        <el-button size="small" type="warning" plain style="margin-left:auto" :loading="loggingOut" @click="logoutAll">退出其他所有设备</el-button>
        <el-button size="small" :loading="sessionsLoading" @click="loadSessions">刷新</el-button>
      </div>
      <div class="code-tip">每个登录设备对应一个会话（Token）。请定期检查，发现陌生设备立即下线。</div>
      <el-table v-loading="sessionsLoading" :data="sessions" size="small" stripe style="margin-top:12px" empty-text="暂无有效会话">
        <el-table-column label="设备" min-width="240">
          <template #default="{row}">{{ row.user_agent || '未知设备' }}</template>
        </el-table-column>
        <el-table-column prop="ip" label="IP" width="130" />
        <el-table-column prop="created_at" label="登录时间" width="160"><template #default="{row}">{{ fmt(row.created_at) }}</template></el-table-column>
        <el-table-column prop="last_active_at" label="最近活跃" width="160"><template #default="{row}">{{ fmt(row.last_active_at) }}</template></el-table-column>
        <el-table-column label="剩余有效期" width="110"><template #default="{row}">{{ row.remaining_minutes }} 分钟</template></el-table-column>
        <el-table-column label="操作" width="100">
          <template #default="{row}">
            <el-button v-if="row.token" link size="small" type="danger" @click="revoke(row)">下线该设备</el-button>
            <span v-else class="muted">当前无法操作</span>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader, currentUser, setUser } from '../auth'

const me = ref(currentUser() || {})
const displayName = ref(me.value.display_name || '')
const saving = ref(false), changing = ref(false), loggingOut = ref(false), sessionsLoading = ref(false)
const pwd = ref({ old: '', new1: '', new2: '' })
const sessions = ref([])
const roleLabel = computed(() => me.value.role_label || (me.value.role === 'admin' ? '系统管理员' : me.value.role))

const fmt = v => v ? String(v).replace('T', ' ').slice(0, 19) : '—'

async function refreshMe() {
  try {
    const r = await axios.get('/api/me', { headers: authHeader() })
    const d = r.data?.data ?? {}
    me.value = { ...me.value, ...d }
    displayName.value = d.display_name || ''
    setUser({ ...(currentUser() || {}), display_name: d.display_name || d.username,
      role: d.role, permissions: d.permissions || currentUser()?.permissions || [] })
  } catch {}
}
async function saveProfile() {
  if (!displayName.value.trim()) { ElMessage.warning('请填写显示名称'); return }
  saving.value = true
  try {
    await axios.put('/api/auth/profile', { display_name: displayName.value.trim() }, { headers: authHeader() })
    ElMessage.success('个人资料已更新'); await refreshMe()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { saving.value = false }
}
async function changePwd() {
  if (!pwd.value.old || !pwd.value.new1) { ElMessage.warning('请填写原密码和新密码'); return }
  if (pwd.value.new1 !== pwd.value.new2) { ElMessage.warning('两次输入的新密码不一致'); return }
  changing.value = true
  try {
    const r = await axios.post('/api/auth/change-password', { old_password: pwd.value.old, new_password: pwd.value.new1 }, { headers: authHeader() })
    ElMessage.success(r.data?.data?.message || '密码已修改')
    pwd.value = { old: '', new1: '', new2: '' }
    loadSessions()
  } catch (e) { ElMessage.error(e.message || '修改失败') }
  finally { changing.value = false }
}
async function loadSessions() {
  sessionsLoading.value = true
  try {
    const r = await axios.get('/api/auth/sessions', { headers: authHeader() })
    sessions.value = r.data?.data ?? []
  } catch (e) { ElMessage.error(e.message || '加载会话失败') }
  finally { sessionsLoading.value = false }
}
async function revoke(row) {
  try {
    await ElMessageBox.confirm('确定下线该设备的会话？', '下线设备', { type: 'warning' })
    await axios.delete(`/api/auth/sessions/${encodeURIComponent(row.token)}`, { headers: authHeader() })
    ElMessage.success('该设备会话已下线'); loadSessions()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
}
async function logoutAll() {
  try {
    await ElMessageBox.confirm('将退出除当前设备外的所有登录会话，确定继续？', '退出其他设备', { type: 'warning' })
    loggingOut.value = true
    const r = await axios.post('/api/auth/logout-all', {}, { headers: authHeader() })
    ElMessage.success(r.data?.data?.message || '已退出其他设备'); loadSessions()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
  finally { loggingOut.value = false }
}

onMounted(() => { refreshMe(); loadSessions() })
</script>

<style scoped>
.grid-2 { display: grid; grid-template-columns: 1fr 1fr; gap: 18px; }
@media (max-width: 1000px) { .grid-2 { grid-template-columns: 1fr; } }
</style>
