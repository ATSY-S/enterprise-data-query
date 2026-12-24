<template>
  <div>
    <el-tabs v-model="tab" class="page-tabs">
      <el-tab-pane label="模型与查询" name="llm" />
      <el-tab-pane label="安全与密码" name="security" />
      <el-tab-pane label="告警与保留" name="alert" />
      <el-tab-pane label="示例问题" name="examples" />
      <el-tab-pane label="API Key 与开放接口" name="apikey" />
    </el-tabs>

    <!-- 模型与查询 -->
    <div v-if="tab === 'llm'">
      <div class="card" v-loading="loading">
        <div class="card-title"><span class="bar"></span>大模型参数</div>
        <div class="code-tip">修改后立即生效（每次调用时读取），无需重启后端。模型名称留空则使用服务端环境变量配置的默认模型。</div>
        <div class="form-grid" style="margin-top:14px">
          <div class="form-item"><label>模型名称（留空 = 默认 DeepSeek）</label>
            <el-input v-model="s.llm.model" size="small" placeholder="deepseek-chat" /></div>
          <div class="form-item"><label>温度 temperature（0~1，越小越稳定）</label>
            <el-input-number v-model="s.llm.temperature" :min="0" :max="1" :step="0.1" size="small" style="width:100%" /></div>
          <div class="form-item"><label>SQL 纠错最大重试次数</label>
            <el-input-number v-model="s.llm.max_retries" :min="0" :max="5" size="small" style="width:100%" /></div>
            <div class="form-item"><label>提示词裁剪无关表结构（减少 Token）</label>
            <el-switch v-model="s.llm.prune_schema" active-text="开启" inactive-text="关闭" /></div>
          <div class="form-item"><label>默认分享有效期（小时）</label>
            <el-input-number v-model="s.share_default_hours" :min="1" :max="720" size="small" style="width:100%" /></div>
          <div class="form-item"><label>接口文档 /docs 访问权限</label>
            <el-select v-model="s.docs_access" size="small" style="width:100%">
              <el-option label="仅管理员" value="admin" />
              <el-option label="所有登录用户" value="all" />
            </el-select></div>
        </div>
        <div style="margin-top:16px">
          <el-button type="primary" :loading="busy" @click="save(['llm', 'share_default_hours', 'docs_access'])">保存模型与查询配置</el-button>
        </div>
      </div>
      <div class="card">
        <div class="card-title"><span class="bar"></span>查询缓存
          <el-button size="small" type="danger" plain style="margin-left:auto" :loading="clearing" @click="clearCache">清空缓存</el-button>
        </div>
        <div class="code-tip">相同问题（同权限范围）命中缓存直接返回，不重复调用大模型。缓存键包含角色/数据范围/可见表/脱敏字段，不会跨权限串结果。</div>
        <div class="kv-grid" style="margin-top:12px">
          <div class="kv-item"><div class="l">缓存状态</div><div class="v" style="font-size:15px">{{ cache.enabled ? '已启用' : '未启用' }}</div></div>
          <div class="kv-item"><div class="l">当前条目</div><div class="v">{{ cache.size ?? '—' }}</div></div>
          <div class="kv-item"><div class="l">命中 / 未命中</div><div class="v">{{ cache.hits ?? 0 }} / {{ cache.misses ?? 0 }}</div></div>
          <div class="kv-item"><div class="l">命中率</div><div class="v">{{ pct(cache.hit_rate) }}</div></div>
        </div>
      </div>
    </div>

    <!-- 安全与密码 -->
    <div v-if="tab === 'security'">
      <div class="card" v-loading="loading">
        <div class="card-title"><span class="bar"></span>密码策略</div>
        <div class="code-tip">密码策略对所有新建用户、改密、重置密码生效；初始密码/重置后的临时密码在首次登录时强制修改。</div>
        <div class="form-grid" style="margin-top:14px">
          <div class="form-item"><label>最小长度</label>
            <el-input-number v-model="s.password_policy.min_length" :min="6" :max="32" size="small" style="width:100%" /></div>
          <div class="form-item"><label>必须包含字母</label><el-switch v-model="s.password_policy.require_letter" /></div>
          <div class="form-item"><label>必须包含数字</label><el-switch v-model="s.password_policy.require_digit" /></div>
          <div class="form-item"><label>新用户 / 重置后首次登录强制改密</label><el-switch v-model="s.password_policy.force_change_default" /></div>
          <div class="form-item"><label>密码有效期（天，0 = 不过期）</label>
            <el-input-number v-model="s.password_policy.expire_days" :min="0" :max="3650" size="small" style="width:100%" /></div>
        </div>
        <div class="section-title">SQL 执行安全阈值</div>
        <div class="form-grid">
          <div class="form-item"><label>全表扫描最大行数（EXPLAIN QUERY PLAN 预估超过即拒绝）</label>
            <el-input-number v-model="s.security.max_scan_rows" :min="1000" :max="5000000" :step="10000" size="small" style="width:100%" /></div>
          <div class="form-item"><label>单次查询返回最大行数</label>
            <el-input-number v-model="s.security.max_result_rows" :min="100" :max="20000" :step="100" size="small" style="width:100%" /></div>
        </div>
        <div class="section-title">协议版本</div>
        <div class="form-grid">
          <div class="form-item"><label>当前用户协议版本号（协议页展示，登录审计记录同意时的版本）</label>
            <el-input v-model="s.agreement_version" size="small" maxlength="20" placeholder="v1.0" /></div>
        </div>
        <div style="margin-top:16px">
          <el-button type="primary" :loading="busy" @click="save(['password_policy', 'security', 'agreement_version'])">保存安全配置</el-button>
        </div>
      </div>
    </div>

    <!-- 告警与保留 -->
    <div v-if="tab === 'alert'">
      <div class="card" v-loading="loading">
        <div class="card-title"><span class="bar"></span>告警阈值与审计保留</div>
        <div class="code-tip">监控每次刷新概览时按阈值判断，命中后写入告警并给管理员发站内通知（30 分钟内同名告警不重复）。</div>
        <div class="form-grid" style="margin-top:14px">
          <div class="form-item"><label>启用告警</label><el-switch v-model="s.alert.enabled" /></div>
          <div class="form-item"><label>查询失败率告警阈值（0~1）</label>
            <el-input-number v-model="s.alert.error_rate" :min="0" :max="1" :step="0.05" size="small" style="width:100%" /></div>
          <div class="form-item"><label>慢查询阈值（毫秒）</label>
            <el-input-number v-model="s.alert.slow_query_ms" :min="200" :max="120000" :step="500" size="small" style="width:100%" /></div>
          <div class="form-item"><label>模型调用失败率偏高告警</label><el-switch v-model="s.alert.model_fail" /></div>
          <div class="form-item"><label>审计日志保留天数</label>
            <el-input-number v-model="s.audit_retention_days" :min="1" :max="3650" size="small" style="width:100%" /></div>
        </div>
        <div style="margin-top:16px">
          <el-button type="primary" :loading="busy" @click="save(['alert', 'audit_retention_days'])">保存告警与保留配置</el-button>
        </div>
      </div>
      <div class="card">
        <div class="card-title"><span class="bar"></span>自动备份策略</div>
        <div class="code-tip">后端按此策略定时做一致性快照（业务库 + 元数据库），并只保留最近 N 份自动备份；手动备份与恢复前快照不受清理影响。修改后无需重启即生效。</div>
        <div class="form-grid" style="margin-top:14px">
          <div class="form-item"><label>启用自动备份</label><el-switch v-model="s.backup.enabled" /></div>
          <div class="form-item"><label>备份间隔（小时，1~168）</label>
            <el-input-number v-model="s.backup.interval_hours" :min="1" :max="168" size="small" style="width:100%" /></div>
          <div class="form-item"><label>自动备份保留份数（1~100）</label>
            <el-input-number v-model="s.backup.keep_count" :min="1" :max="100" size="small" style="width:100%" /></div>
        </div>
        <div class="kv-grid" style="margin-top:14px" v-if="autoInfo">
          <div class="kv-item"><div class="l">最近一次自动备份</div><div class="v" style="font-size:14px">{{ fmt(autoInfo.last_at) }}</div></div>
          <div class="kv-item"><div class="l">下次预计备份</div><div class="v" style="font-size:14px">{{ autoInfo.next_at ? fmt(autoInfo.next_at) : '—' }}</div></div>
          <div class="kv-item"><div class="l">当前自动备份份数</div><div class="v" style="font-size:14px">{{ autoInfo.auto_count ?? 0 }}</div></div>
        </div>
        <div style="margin-top:16px">
          <el-button type="primary" :loading="busy" @click="save(['backup'])">保存自动备份策略</el-button>
        </div>
      </div>
    </div>

    <!-- 示例问题 -->
    <div v-if="tab === 'examples'">
      <div class="card" v-loading="loading">
        <div class="card-title"><span class="bar"></span>快捷示例问题
          <el-button size="small" type="primary" style="margin-left:auto" @click="examples.push({ category: '销售分析', question: '' })">新增示例</el-button>
        </div>
        <div class="code-tip">示例问题展示在智能查询页顶部，点击即可提问；也会进入全局搜索。</div>
        <el-table :data="examples" size="small" stripe style="margin-top:12px">
          <el-table-column label="分类" width="160">
            <template #default="{row}"><el-input v-model="row.category" size="small" placeholder="分类" /></template>
          </el-table-column>
          <el-table-column label="问题">
            <template #default="{row}"><el-input v-model="row.question" size="small" placeholder="输入示例问题" /></template>
          </el-table-column>
          <el-table-column label="操作" width="80">
            <template #default="{ $index }">
              <el-button link size="small" type="danger" @click="examples.splice($index, 1)">删除</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div style="margin-top:14px">
          <el-button type="primary" :loading="busy" @click="saveExamples">保存示例问题</el-button>
        </div>
      </div>
    </div>

    <!-- API Key -->
    <div v-if="tab === 'apikey'">
      <div class="card">
        <div class="card-title"><span class="bar"></span>开放 API（API Key）
          <el-button size="small" type="primary" style="margin-left:auto" @click="keyOpen = true">创建 API Key</el-button>
        </div>
        <div class="code-tip">开放接口：<code>POST /api/v1/query</code>，请求头 <code>X-API-Key: dq_xxx</code>，Body：<code>{ "question": "各品类销售额", "want_chart": true }</code>。
          Key 继承创建者的角色与数据权限，按 Key 独立限流；明文只显示一次。</div>
        <el-alert v-if="newKey" type="success" :closable="false" show-icon style="margin-top:12px"
                  :title="'新 API Key（仅显示一次，请立即保存）：' + newKey" />
        <el-table :data="keys" size="small" stripe style="margin-top:12px">
          <el-table-column prop="name" label="用途名称" min-width="140" />
          <el-table-column prop="prefix" label="前缀" width="120" />
          <el-table-column prop="username" label="归属用户" width="100" />
          <el-table-column label="权限范围" width="110"><template #default="{row}">{{ row.scopes?.join(',') }}</template></el-table-column>
          <el-table-column prop="rate_limit" label="限流(次/分)" width="100" />
          <el-table-column prop="created_at" label="创建时间" width="160"><template #default="{row}">{{ fmt(row.created_at) }}</template></el-table-column>
          <el-table-column prop="last_used_at" label="最近使用" width="160"><template #default="{row}">{{ fmt(row.last_used_at) }}</template></el-table-column>
          <el-table-column label="状态" width="80">
            <template #default="{row}"><el-tag size="small" :type="row.revoked ? 'info' : 'success'">{{ row.revoked ? '已撤销' : '有效' }}</el-tag></template>
          </el-table-column>
          <el-table-column label="操作" width="150">
            <template #default="{row}">
              <el-button link size="small" :disabled="row.revoked" @click="showLogs(row)">调用日志</el-button>
              <el-button link size="small" type="danger" :disabled="row.revoked" @click="revokeKey(row)">撤销</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="!keys.length" class="empty" style="padding:26px 0">还没有 API Key</div>
      </div>
      <div class="card" v-if="logs.length">
        <div class="card-title"><span class="bar"></span>调用日志
          <el-button size="small" text style="margin-left:auto" @click="logs = []">收起</el-button>
        </div>
        <el-table :data="logs" size="small" stripe max-height="360">
          <el-table-column prop="ts" label="时间" width="165"><template #default="{row}">{{ fmt(row.ts) }}</template></el-table-column>
          <el-table-column prop="name" label="Key" width="130" />
          <el-table-column prop="path" label="路径" width="150" />
          <el-table-column label="状态码" width="90">
            <template #default="{row}"><el-tag size="small" :type="row.status < 400 ? 'success' : 'danger'">{{ row.status }}</el-tag></template>
          </el-table-column>
          <el-table-column prop="elapsed" label="耗时(s)" width="90" />
          <el-table-column prop="ip" label="IP" width="130" />
        </el-table>
      </div>
    </div>

    <el-dialog v-model="keyOpen" title="创建 API Key" width="420px" append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="用途名称"><el-input v-model="keyForm.name" placeholder="如：报表同步、合作方接口" /></el-form-item>
        <el-form-item label="限流(次/分)"><el-input-number v-model="keyForm.rate_limit" :min="1" :max="6000" style="width:100%" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="keyOpen = false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="createKey">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, watch, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader } from '../auth'

const tab = ref('llm')
const s = ref({ llm: {}, password_policy: {}, alert: {}, security: {}, backup: {} })
const examples = ref([])
const cache = ref({})
const autoInfo = ref(null)
const keys = ref([]), logs = ref([]), newKey = ref('')
const loading = ref(false), busy = ref(false), clearing = ref(false)
const keyOpen = ref(false), keyForm = ref({ name: '', rate_limit: 60 })

const pct = v => v == null ? '—' : (Math.round(Number(v) * 1000) / 10) + '%'
const fmt = v => v ? String(v).replace('T', ' ').slice(0, 16) : '—'

async function load() {
  loading.value = true
  try {
    const r = await axios.get('/api/settings', { headers: authHeader() })
    const d = r.data?.data ?? {}
    s.value = { llm: d.llm || {}, password_policy: d.password_policy || {}, alert: d.alert || {},
      security: d.security || { max_scan_rows: 500000, max_result_rows: 5000 },
      backup: d.backup || { enabled: true, interval_hours: 24, keep_count: 10 },
      share_default_hours: d.share_default_hours ?? 24, docs_access: d.docs_access || 'admin',
      audit_retention_days: d.audit_retention_days ?? 90,
      agreement_version: d.agreement_version || 'v1.0' }
    examples.value = (d.examples || []).map(x => ({ ...x }))
  } catch (e) { ElMessage.error('加载设置失败：' + (e.message || '')) }
  finally { loading.value = false }
}
async function loadCache() {
  try { const r = await axios.get('/api/cache', { headers: authHeader() }); cache.value = r.data?.data ?? {} } catch {}
}
async function loadKeys() {
  try { const r = await axios.get('/api/apikeys', { headers: authHeader() }); keys.value = r.data?.data ?? [] } catch {}
}
async function loadAutoBackup() {
  try { const r = await axios.get('/api/backups/auto', { headers: authHeader() }); autoInfo.value = r.data?.data ?? null } catch {}
}

async function save(keysToSave) {
  const patch = {}
  for (const k of keysToSave) patch[k] = s.value[k]
  busy.value = true
  try {
    const r = await axios.put('/api/settings', patch, { headers: authHeader() })
    ElMessage.success(r.data?.data?.message || '已保存')
    load()
    loadAutoBackup()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { busy.value = false }
}
async function saveExamples() {
  const clean = examples.value.map(x => ({ category: (x.category || '').trim(), question: (x.question || '').trim() }))
    .filter(x => x.question)
  if (!clean.length) { ElMessage.warning('至少保留一条示例问题'); return }
  busy.value = true
  try {
    await axios.put('/api/settings', { examples: clean }, { headers: authHeader() })
    ElMessage.success('示例问题已保存'); load()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { busy.value = false }
}
async function clearCache() {
  try {
    await ElMessageBox.confirm('清空查询缓存后，相同问题会重新调用大模型生成 SQL。确定继续？', '清空缓存', { type: 'warning' })
    clearing.value = true
    await axios.post('/api/cache/clear', {}, { headers: authHeader() })
    ElMessage.success('缓存已清空'); loadCache()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
  finally { clearing.value = false }
}

async function createKey() {
  if (!keyForm.value.name.trim()) { ElMessage.warning('请填写用途名称'); return }
  busy.value = true
  try {
    const r = await axios.post('/api/apikeys', keyForm.value, { headers: authHeader() })
    const d = r.data?.data ?? r.data
    newKey.value = d.key || ''
    ElMessage.success(d.message || 'API Key 已创建')
    keyOpen.value = false; keyForm.value = { name: '', rate_limit: 60 }; loadKeys()
  } catch (e) { ElMessage.error(e.message || '创建失败') }
  finally { busy.value = false }
}
async function revokeKey(row) {
  try {
    await ElMessageBox.confirm(`确定撤销 API Key「${row.name}」？撤销后使用它的调用会立即失败。`, '撤销 API Key', { type: 'warning' })
    await axios.delete(`/api/apikeys/${row.id}`, { headers: authHeader() })
    ElMessage.success('已撤销'); loadKeys()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '操作失败') }
}
async function showLogs(row) {
  try {
    const r = await axios.get('/api/apikeys/logs', { params: { key_id: row.id }, headers: authHeader() })
    logs.value = r.data?.data ?? []
  } catch (e) { ElMessage.error(e.message || '加载日志失败') }
}

watch(tab, t => {
  if (t === 'llm') loadCache()
  if (t === 'alert') { load(); loadAutoBackup() }
  if (t === 'apikey') loadKeys()
})
onMounted(() => { load(); loadCache(); loadAutoBackup() })
</script>
