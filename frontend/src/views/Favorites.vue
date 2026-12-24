<template>
  <div>
    <el-tabs v-model="tab" class="page-tabs">
      <el-tab-pane :label="'我的收藏（' + favs.length + '）'" name="fav" />
      <el-tab-pane :label="'我的分享（' + shares.length + '）'" name="share" />
    </el-tabs>

    <div v-if="tab === 'fav'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>收藏的问题
          <el-button size="small" :loading="loading" style="margin-left:auto" @click="load">刷新</el-button>
        </div>
        <div class="code-tip">在「智能查询」的每条结果下方可以收藏问题。收藏按用户隔离，可一键再次提问。</div>
        <div class="flex-row" style="margin-top:12px">
          <el-input v-model="newQ" size="small" placeholder="直接添加一个问题到收藏" style="width:320px" @keydown.enter="add" />
          <el-input v-model="newNote" size="small" placeholder="备注（可选）" style="width:200px" />
          <el-button size="small" type="primary" :loading="saving" @click="add">添加收藏</el-button>
        </div>
        <PageSkeleton v-if="initial" :rows="4" :cols="4" />
        <el-table v-else v-loading="loading" :data="favs" size="small" stripe style="margin-top:12px" empty-text="还没有收藏，去智能查询页收藏一条试试">
          <el-table-column prop="question" label="问题" min-width="300" show-overflow-tooltip />
          <el-table-column prop="note" label="备注" min-width="160" show-overflow-tooltip />
          <el-table-column prop="created_at" label="收藏时间" width="165"><template #default="{row}">{{ fmt(row.created_at) }}</template></el-table-column>
          <el-table-column label="操作" width="160">
            <template #default="{row}">
              <el-button link size="small" type="primary" @click="ask(row)">再问一次</el-button>
              <el-button link size="small" type="danger" @click="removeFav(row)">取消收藏</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>

    <div v-else>
      <div class="card">
        <div class="card-title"><span class="bar"></span>只读分享链接
          <el-button size="small" :loading="loading" style="margin-left:auto" @click="load">刷新</el-button>
        </div>
        <div class="code-tip">在查询结果处点击「分享」生成只读快照链接（无需登录即可查看，过期或撤销后失效）。
          普通用户只能看到自己的分享，管理员可查看全部。</div>
        <PageSkeleton v-if="initial" :rows="4" :cols="5" />
        <el-table v-else v-loading="loading" :data="shares" size="small" stripe style="margin-top:12px" empty-text="还没有生成分享链接">
          <el-table-column prop="question" label="问题" min-width="220" show-overflow-tooltip />
          <el-table-column label="状态" width="90">
            <template #default="{row}">
              <el-tag size="small" :type="row.active ? 'success' : row.revoked ? 'info' : 'danger'">
                {{ row.active ? '有效' : row.revoked ? '已撤销' : '已过期' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="view_count" label="访问次数" width="90" />
          <el-table-column prop="username" label="创建人" width="95" />
          <el-table-column prop="created_at" label="创建时间" width="160"><template #default="{row}">{{ fmt(row.created_at) }}</template></el-table-column>
          <el-table-column prop="expires_at" label="过期时间" width="160"><template #default="{row}">{{ fmt(row.expires_at) }}</template></el-table-column>
          <el-table-column label="操作" width="190">
            <template #default="{row}">
              <el-button link size="small" :disabled="!row.active" @click="copyLink(row)">复制链接</el-button>
              <el-button link size="small" :disabled="!row.active" @click="openShare(row)">打开</el-button>
              <el-button link size="small" type="danger" :disabled="!row.active" @click="revokeShare(row)">撤销</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup>
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const emit = defineEmits(['go'])
const tab = ref('fav')
const initial = ref(true)
const favs = ref([]), shares = ref([])
const loading = ref(false), saving = ref(false)
const newQ = ref(''), newNote = ref('')
const fmt = v => v ? String(v).replace('T', ' ').slice(0, 16) : '—'

async function load() {
  loading.value = true
  try {
    const [f, s] = await Promise.all([
      axios.get('/api/favorites', { headers: authHeader() }),
      axios.get('/api/shares', { headers: authHeader() }),
    ])
    favs.value = f.data?.data ?? []
    shares.value = s.data?.data ?? []
  } catch (e) { ElMessage.error('加载失败：' + (e.message || '')) }
  finally { loading.value = false; initial.value = false }
}
async function add() {
  if (!newQ.value.trim()) { ElMessage.warning('请输入要收藏的问题'); return }
  saving.value = true
  try {
    await axios.post('/api/favorites', { question: newQ.value.trim(), note: newNote.value.trim() }, { headers: authHeader() })
    ElMessage.success('已收藏'); newQ.value = ''; newNote.value = ''; load()
  } catch (e) { ElMessage.error(e.message || '收藏失败') }
  finally { saving.value = false }
}
function ask(row) {
  sessionStorage.setItem('dq_prefill', row.question)
  sessionStorage.setItem('dq_autosend', '1')
  emit('go', 'chat')
}
async function removeFav(row) {
  try {
    await axios.delete(`/api/favorites/${row.id}`, { headers: authHeader() })
    ElMessage.success('已取消收藏'); load()
  } catch (e) { ElMessage.error(e.message || '操作失败') }
}
function shareLink(row) {
  return `${window.location.origin}/?share=${encodeURIComponent(row.token)}`
}
async function copyLink(row) {
  try { await navigator.clipboard.writeText(shareLink(row)); ElMessage.success('分享链接已复制') }
  catch { ElMessage.warning('浏览器不允许自动复制，请手动复制：' + shareLink(row)) }
}
function openShare(row) { window.open(shareLink(row), '_blank') }
async function revokeShare(row) {
  try {
    await ElMessageBox.confirm('撤销后该链接立即失效（已打开过的页面刷新也会失效），确定？', '撤销分享', { type: 'warning' })
    await axios.delete(`/api/shares/${encodeURIComponent(row.token)}`, { headers: authHeader() })
    ElMessage.success('分享链接已撤销'); load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
}
onMounted(load)
</script>
