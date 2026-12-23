<template>
  <!-- 只读分享页：无需登录 -->
  <ShareView v-if="shareToken" :token="shareToken" />
  <Login v-else-if="!user" @logged="onLogged" />
  <div v-else-if="user.must_change_password" class="force-pwd">
    <div class="force-card">
      <h2>首次登录 / 密码已重置，请先修改密码</h2>
      <p class="hint">为保障账号安全，修改密码后才能继续使用系统。</p>
      <el-input v-model="pwd.old" type="password" show-password placeholder="原密码（初始密码）" style="margin-bottom:10px" />
      <el-input v-model="pwd.new1" type="password" show-password placeholder="新密码（至少 8 位，含字母和数字）" style="margin-bottom:10px" />
      <el-input v-model="pwd.new2" type="password" show-password placeholder="再次输入新密码" style="margin-bottom:12px" @keyup.enter="changePwd" />
      <div v-if="pwdErr" class="err">{{ pwdErr }}</div>
      <el-button type="primary" style="width:100%" :loading="pwdBusy" @click="changePwd">修改密码并进入系统</el-button>
      <el-button text style="width:100%;margin-top:6px" @click="doLogout">退出登录</el-button>
    </div>
  </div>
  <div v-else class="app" :class="{ 'sidebar-collapsed': collapsed }">
    <aside class="sidebar">
      <div class="logo">
        <div class="logo-icon">D</div>
        <div><div class="logo-text">DataQuery</div><div class="logo-sub">企业数据智能查询系统</div></div>
      </div>
      <div class="nav">
        <template v-for="g in menuGroups" :key="g.name">
          <div class="nav-group">{{ g.name }}</div>
          <div v-for="item in g.items" :key="item.key" class="nav-item"
               :class="{ active: current === item.key }" :title="item.label" @click="go(item.key)">
            <el-icon><component :is="item.icon" /></el-icon><span>{{ item.label }}</span>
            <span v-if="item.key === 'approvals' && pending > 0" class="nav-badge">{{ pending }}</span>
          </div>
        </template>
      </div>
      <div class="sidebar-foot">v1.0.0 · 本地演示环境<br>数据均为模拟生成</div>
    </aside>
    <main class="main">
      <div class="topbar">
        <div class="tb-left">
          <el-button text class="collapse-btn" @click="collapsed = !collapsed" title="收起/展开菜单">
            <el-icon><Fold v-if="!collapsed" /><Expand v-else /></el-icon>
          </el-button>
          <div><h1>{{ title }}</h1><div class="sub">{{ subtitle }}</div></div>
        </div>
        <div class="top-right">
          <el-tooltip content="全局搜索（Ctrl + K）" placement="bottom">
            <el-button circle size="small" @click="openSearch"><el-icon><Search /></el-icon></el-button>
          </el-tooltip>
          <el-tooltip :content="theme === 'dark' ? '切换浅色' : '切换深色'" placement="bottom">
            <el-button circle size="small" @click="toggleTheme">
              <el-icon><Sunny v-if="theme === 'dark'" /><Moon v-else /></el-icon>
            </el-button>
          </el-tooltip>
          <el-badge :value="unread > 0 ? unread : ''" :hidden="!unread" :max="99">
            <el-button circle size="small" @click="openNotif"><el-icon><Bell /></el-icon></el-button>
          </el-badge>
          <div class="badge"><span class="dot"></span>服务运行正常</div>
          <el-dropdown trigger="click" @command="onUserCmd">
            <div class="user-chip" style="cursor:pointer">
              <span class="avatar-sm">{{ (user.display_name || user.username).slice(0,1).toUpperCase() }}</span>
              <span>{{ user.display_name || user.username }}</span>
              <el-tag size="small" :type="user.role === 'admin' ? 'warning' : 'info'">{{ roleLabel }}</el-tag>
            </div>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="profile">我的账号</el-dropdown-item>
                <el-dropdown-item command="favorites">我的收藏 / 分享</el-dropdown-item>
                <el-dropdown-item command="agreement">用户协议与隐私</el-dropdown-item>
                <el-dropdown-item divided command="logout">退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </div>
      <div class="content">
        <component :is="currentComp" @go="go" />
      </div>
    </main>

    <!-- 全局搜索命令面板 -->
    <el-dialog v-model="searchOpen" title="全局搜索（Ctrl + K）" width="640px" top="9vh" append-to-body>
      <el-input v-model="searchQ" size="large" placeholder="搜指标口径 / 示例问题 / 历史查询 / 页面功能…" clearable
                @input="onSearchInput" />
      <div class="search-res" v-loading="searching">
        <template v-if="searchRes.pages?.length">
          <div class="s-group">页面与功能</div>
          <div v-for="p in searchRes.pages" :key="p.key" class="s-item" @click="pickPage(p.key)">
            <b>{{ p.title }}</b><span>{{ p.desc }}</span>
          </div>
        </template>
        <template v-if="searchRes.metrics?.length">
          <div class="s-group">指标 / 维度 / 术语</div>
          <div v-for="m in searchRes.metrics" :key="m.id" class="s-item" @click="pickPage('metrics')">
            <b>{{ m.name }}</b><span><el-tag size="small" type="info">{{ m.kind_label }}</el-tag> {{ m.desc }}</span>
          </div>
        </template>
        <template v-if="searchRes.examples?.length">
          <div class="s-group">示例问题</div>
          <div v-for="(ex,i) in searchRes.examples" :key="'ex'+i" class="s-item" @click="askQuestion(ex.question)">
            <b>{{ ex.question }}</b><span>{{ ex.category }}</span>
          </div>
        </template>
        <template v-if="searchRes.history?.length">
          <div class="s-group">查询历史</div>
          <div v-for="h in searchRes.history" :key="'h'+h.id" class="s-item" @click="askQuestion(h.question)">
            <b>{{ h.question }}</b><span>{{ h.ts?.replace('T',' ').slice(0,19) }} · {{ h.success ? '成功' : '失败' }}</span>
          </div>
        </template>
        <template v-if="searchRes.conversations?.length">
          <div class="s-group">会话</div>
          <div v-for="c in searchRes.conversations" :key="'c'+c.id" class="s-item" @click="openConversation(c.id)">
            <b>{{ c.title }}</b><span>会话 #{{ c.id }}</span>
          </div>
        </template>
        <div v-if="searchQ && !searching && !hasSearchRes" class="s-empty">没有匹配结果</div>
        <div v-if="!searchQ" class="s-empty">输入关键词，例如「销售额」「核销率」「审批」</div>
      </div>
    </el-dialog>

    <!-- 站内通知 -->
    <el-drawer v-model="notifOpen" title="消息中心" size="420px" append-to-body>
      <div class="notif-head">
        <span>未读 {{ unread }} 条</span>
        <el-button size="small" text @click="readAll">全部标为已读</el-button>
      </div>
      <div v-if="!notifs.length" class="empty" style="padding:40px 10px">暂无消息</div>
      <div v-for="n in notifs" :key="n.id" class="notif-item" :class="{ unread: !n.is_read }" @click="readOne(n)">
        <div class="n-title">
          <el-tag size="small" :type="n.kind === 'error' ? 'danger' : n.kind === 'warning' ? 'warning' : n.kind === 'success' ? 'success' : 'info'">
            {{ n.kind === 'error' ? '告警' : n.kind === 'warning' ? '提醒' : n.kind === 'success' ? '完成' : '通知' }}
          </el-tag>
          <b>{{ n.title }}</b>
          <span class="n-ts">{{ n.created_at?.replace('T', ' ').slice(5, 16) }}</span>
        </div>
        <div class="n-content">{{ n.content }}</div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, defineAsyncComponent, h, nextTick } from 'vue'
import axios from 'axios'
import { ElMessage } from 'element-plus'
import { currentUser, setUser, setToken, authHeader } from './auth'
import Login from './views/Login.vue'
import Dashboard from './views/Dashboard.vue'
import ShareView from './components/ShareView.vue'

const lazy = loader => defineAsyncComponent({
  loader, delay: 180, timeout: 15000,
  loadingComponent: { render: () => h('div', { class: 'view-loading' }, '页面加载中…') },
  errorComponent: { render: () => h('div', { class: 'view-loading' }, '页面加载失败，请刷新重试') },
})

const VIEWS = {
  dashboard: Dashboard,
  chat: lazy(() => import('./views/Chat.vue')),
  favorites: lazy(() => import('./views/Favorites.vue')),
  import: lazy(() => import('./views/DataImport.vue')),
  requests: lazy(() => import('./views/ImportRequests.vue')),
  approvals: lazy(() => import('./views/Approvals.vue')),
  history: lazy(() => import('./views/History.vue')),
  metrics: lazy(() => import('./views/Metrics.vue')),
  datasources: lazy(() => import('./views/DataSources.vue')),
  eval: lazy(() => import('./views/Eval.vue')),
  users: lazy(() => import('./views/Users.vue')),
  audit: lazy(() => import('./views/Audit.vue')),
  monitor: lazy(() => import('./views/Monitor.vue')),
  settings: lazy(() => import('./views/Settings.vue')),
  profile: lazy(() => import('./views/Profile.vue')),
  about: lazy(() => import('./views/About.vue')),
  agreement: lazy(() => import('./views/Agreement.vue')),
}

const shareToken = new URLSearchParams(window.location.search).get('share') || ''
const user = ref(currentUser())
const current = ref('dashboard')
const collapsed = ref(false)
const pending = ref(0)
const unread = ref(0)
const notifOpen = ref(false)
const notifs = ref([])
const theme = ref(localStorage.getItem('dq_theme') || 'light')
const pwd = ref({ old: '', new1: '', new2: '' }), pwdErr = ref(''), pwdBusy = ref(false)
const searchOpen = ref(false), searchQ = ref(''), searchRes = ref({}), searching = ref(false)
let searchTimer = null

const ALL_MENU = [
  { key: 'dashboard', label: '数据概览', icon: 'DataAnalysis', group: '工作台' },
  { key: 'chat', label: '智能查询', icon: 'ChatDotRound', group: '工作台', perm: 'query:ask' },
  { key: 'favorites', label: '我的收藏', icon: 'Star', group: '工作台', perm: 'favorite:manage' },
  { key: 'history', label: '查询历史', icon: 'Clock', group: '工作台' },
  { key: 'metrics', label: '指标口径', icon: 'Document', group: '数据治理', perm: 'metrics:view' },
  { key: 'import', label: '数据导入', icon: 'UploadFilled', group: '数据治理', perm: 'import:manage' },
  { key: 'approvals', label: '导入审批', icon: 'Checked', group: '数据治理', perm: 'import:approve' },
  { key: 'requests', label: '我的申请', icon: 'Tickets', group: '数据治理', perm: 'import:submit' },
  { key: 'datasources', label: '数据源管理', icon: 'Connection', group: '数据治理', perm: 'datasource:manage' },
  { key: 'eval', label: '评测平台', icon: 'Odometer', group: '数据治理', perm: 'eval:view' },
  { key: 'users', label: '用户与角色', icon: 'User', group: '系统管理', perm: 'user:manage' },
  { key: 'audit', label: '操作审计', icon: 'List', group: '系统管理', perm: 'audit:view' },
  { key: 'monitor', label: '系统监控', icon: 'Monitor', group: '系统管理', perm: 'monitor:view' },
  { key: 'settings', label: '系统设置', icon: 'Setting', group: '系统管理', perm: 'settings:manage' },
  { key: 'profile', label: '我的账号', icon: 'Avatar', group: '系统管理' },
  { key: 'about', label: '系统说明', icon: 'InfoFilled', group: '系统管理' },
  { key: 'agreement', label: '协议与隐私', icon: 'Postcard', group: '系统管理' },
]

const perms = computed(() => {
  const p = user.value?.permissions || []
  if (p.includes('*') || user.value?.role === 'admin') return null // null = 全部
  return p
})
function can(perm) {
  if (!perm) return true
  if (user.value?.role === 'admin') return true
  if (perms.value === null) return false
  return perms.value.includes(perm)
}
const menuGroups = computed(() => {
  const groups = []
  for (const item of ALL_MENU) {
    if (item.perm && !can(item.perm)) continue
    // 普通用户的「导入审批/我的申请」按权限显示；管理员拥有全部权限时简化
    if (item.key === 'requests' && user.value?.role === 'admin') continue
    let g = groups.find(x => x.name === item.group)
    if (!g) { g = { name: item.group, items: [] }; groups.push(g) }
    g.items.push(item)
  }
  return groups
})
const currentComp = computed(() => VIEWS[current.value] || VIEWS.about)
const roleLabel = computed(() => user.value?.role === 'admin' ? '管理员' : (user.value?.role_label || '用户'))

const TITLES = {
  dashboard: ['数据概览', '了解系统当前的数据规模与运行状态'],
  chat: ['智能查询', '中文提问，多轮追问、图表、自动洞察与报告导出'],
  favorites: ['我的收藏与分享', '收藏高频问题，管理只读分享链接'],
  import: ['数据导入', '质量校验、事务入库、按批次回滚'],
  requests: ['我的导入申请', '提交数据导入申请，跟踪审批进度'],
  approvals: ['导入审批', '审核普通用户提交的数据导入申请'],
  history: ['查询历史', '查询留痕，便于审计与复盘'],
  metrics: ['指标口径管理', '指标 / 维度 / 术语 / 别名 / 版本与审批'],
  datasources: ['数据源管理', '在线切换数据源、数据字典、健康探活与备份恢复'],
  eval: ['评测平台', '题集在线跑批、通过率、失败分类、Badcase 回流与质量看板'],
  users: ['用户与角色', '账号生命周期、角色权限点、数据范围与脱敏'],
  audit: ['操作审计', '登录、权限、口径、审批、导入、导出统一留痕'],
  monitor: ['系统监控', '请求量、成功率、P95、Token 成本、慢查询与告警'],
  settings: ['系统设置', '模型参数、密码策略、示例问题、告警阈值与 API Key'],
  profile: ['我的账号', '个人资料、修改密码与在线会话管理'],
  about: ['系统说明', '技术架构、功能矩阵与使用须知'],
  agreement: ['用户协议与隐私说明', '使用条款、数据来源与隐私保护说明'],
}
const title = computed(() => TITLES[current.value]?.[0] || '')
const subtitle = computed(() => TITLES[current.value]?.[1] || '')
const hasSearchRes = computed(() => Object.values(searchRes.value).some(v => v && v.length))

function go(key) { current.value = key; if (key === 'chat') nextTick(() => {}); else loadUnread() }
function onUserCmd(cmd) {
  if (cmd === 'logout') return doLogout()
  go(cmd)
}
async function refreshMe() {
  try {
    const r = await axios.get('/api/me', { headers: authHeader() })
    const d = r.data?.data ?? r.data
    user.value = { ...user.value, ...d }
    setUser({ username: d.username, role: d.role, display_name: d.display_name,
              permissions: d.permissions || [], must_change_password: !!d.must_change_password })
    if (d.must_change_password) return
    loadPending(); loadUnread()
  } catch {}
}
function onLogged(d) {
  setUser({ username: d.username, role: d.role, display_name: d.display_name || d.username,
            permissions: d.permissions || [], must_change_password: !!d.must_change_password })
  user.value = currentUser()
  if (!d.must_change_password) { loadPending(); loadUnread() }
}
async function changePwd() {
  pwdErr.value = ''
  if (!pwd.value.old || !pwd.value.new1) { pwdErr.value = '请填写原密码和新密码'; return }
  if (pwd.value.new1 !== pwd.value.new2) { pwdErr.value = '两次输入的新密码不一致'; return }
  pwdBusy.value = true
  try {
    const r = await axios.post('/api/auth/change-password',
      { old_password: pwd.value.old, new_password: pwd.value.new1 }, { headers: authHeader() })
    ElMessage.success(r.data?.data?.message || '密码已修改')
    pwd.value = { old: '', new1: '', new2: '' }
    await refreshMe()
  } catch (e) { pwdErr.value = e.message || '修改失败' }
  finally { pwdBusy.value = false }
}
async function loadPending() {
  if (!can('import:approve')) { pending.value = 0; return }
  try { const r = await axios.get('/api/requests/pending-count', { headers: authHeader() }); pending.value = r.data?.data?.count || 0 } catch {}
}
async function loadUnread() {
  try { const r = await axios.get('/api/notifications/unread-count', { headers: authHeader() }); unread.value = r.data?.data?.count || 0 } catch {}
}
async function openNotif() {
  notifOpen.value = true
  try {
    const r = await axios.get('/api/notifications', { headers: authHeader() })
    notifs.value = r.data?.data?.items || []
    unread.value = r.data?.data?.unread || 0
  } catch {}
}
async function readOne(n) {
  if (n.is_read) return
  try { await axios.post(`/api/notifications/${n.id}/read`, {}, { headers: authHeader() }); n.is_read = 1; loadUnread() } catch {}
}
async function readAll() {
  try { await axios.post('/api/notifications/read-all', {}, { headers: authHeader() }); notifs.value.forEach(n => n.is_read = 1); unread.value = 0 } catch {}
}
function toggleTheme() {
  theme.value = theme.value === 'dark' ? 'light' : 'dark'
  document.documentElement.setAttribute('data-theme', theme.value === 'dark' ? 'dark' : 'light')
  localStorage.setItem('dq_theme', theme.value)
}
function openSearch() {
  searchOpen.value = true; searchQ.value = ''
  setTimeout(() => document.querySelector('.el-dialog input')?.focus(), 60)
}
function onSearchInput() {
  clearTimeout(searchTimer)
  const q = searchQ.value.trim()
  if (!q) { searchRes.value = {}; return }
  searching.value = true
  searchTimer = setTimeout(async () => {
    try {
      const r = await axios.get('/api/search', { params: { q }, headers: authHeader() })
      searchRes.value = r.data?.data ?? {}
    } catch { searchRes.value = {} } finally { searching.value = false }
  }, 220)
}
function pickPage(key) { searchOpen.value = false; if (VIEWS[key]) go(key) }
function askQuestion(q) {
  searchOpen.value = false
  sessionStorage.setItem('dq_prefill', q)
  sessionStorage.setItem('dq_autosend', '1')
  go('chat')
}
function openConversation(id) {
  searchOpen.value = false
  sessionStorage.setItem('dq_conv', String(id))
  go('chat')
}
function onKey(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openSearch() }
}
onMounted(() => { if (user.value) refreshMe(); window.addEventListener('keydown', onKey) })
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
async function doLogout() {
  try { await axios.post('/api/logout', {}, { headers: authHeader() }) } catch {}
  setToken(''); setUser(null); user.value = null; current.value = 'dashboard'
}
</script>

<style>
.force-pwd { min-height: 100vh; display: flex; align-items: center; justify-content: center; background: linear-gradient(135deg,#eef4fc,#f7fafd 45%,#eaf1fb); }
.force-card { width: 420px; max-width: 92vw; background: #fff; border-radius: 14px; padding: 28px; border: 1px solid var(--border); box-shadow: 0 16px 48px rgba(30,64,110,.10); }
.force-card h2 { font-size: 17px; margin: 0 0 6px; color: #111827; }
.force-card .hint { font-size: 12px; color: #6b7280; margin: 0 0 16px; }
.force-card .err { color: #dc2626; font-size: 12px; margin-bottom: 8px; }
.tb-left { display: flex; align-items: center; gap: 8px; }
.collapse-btn { color: #6b7280; }
.sidebar-collapsed .sidebar { width: 72px; }
.sidebar-collapsed .logo-text, .sidebar-collapsed .logo-sub, .sidebar-collapsed .nav-group,
.sidebar-collapsed .nav-item span, .sidebar-collapsed .sidebar-foot { display: none; }
.sidebar-collapsed .nav-item { justify-content: center; padding: 12px 0; }
.sidebar-collapsed .main { margin-left: 72px; }
.search-res { margin-top: 12px; max-height: 56vh; overflow: auto; }
.s-group { font-size: 11px; color: #9ca3af; margin: 12px 0 4px; letter-spacing: .5px; }
.s-item { display: flex; gap: 10px; align-items: baseline; padding: 8px 10px; border-radius: 6px; cursor: pointer; font-size: 13px; }
.s-item:hover { background: #eff6ff; }
.s-item span { font-size: 12px; color: #6b7280; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.s-empty { text-align: center; color: #9ca3af; font-size: 12px; padding: 26px 0; }
.notif-head { display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: #6b7280; margin-bottom: 10px; }
.notif-item { border: 1px solid var(--border); border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; cursor: pointer; }
.notif-item.unread { background: #f8fbff; border-color: #bfdbfe; }
.n-title { display: flex; align-items: center; gap: 6px; font-size: 13px; }
.n-ts { margin-left: auto; font-size: 11px; color: #9ca3af; }
.n-content { font-size: 12px; color: #6b7280; margin-top: 6px; line-height: 1.7; }
</style>
