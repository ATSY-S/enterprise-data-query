<template>
  <div>
    <PageSkeleton v-if="initial" :kpi="4" :rows="10" :cols="5" />
    <div v-else class="card">
      <div class="card-title"><span class="bar"></span>业务指标口径
        <el-tag size="small" :type="canManage ? 'success' : 'info'" style="margin-left:4px">{{ canManage ? '可管理' : '只读' }}</el-tag>
        <el-tag size="small" type="info" style="margin-left:4px">数据库持久化 · 版本化</el-tag>
        <el-button v-if="canManage" type="primary" size="small" style="margin-left:auto" @click="openEdit(null)">新增口径</el-button>
      </div>
      <div class="code-tip">这些定义来自后端的语义层（落库于 semantic_items），大模型生成 SQL 时会读取它们，
        所以「核销率」「客单价」这些词不会算错。支持在线增删改、别名、审批状态、版本快照与回滚；修改后即时生效。
        状态流转：草稿 draft → 待审核 pending → 已发布 published / 已停用 disabled，只有「已发布」会进入提示词。</div>

      <!-- 语义覆盖率：字段说明 + 口径引用 + 别名完整度 -->
      <div v-if="cov.summary" class="cov">
        <div class="cov-head">
          <span class="cov-title">语义覆盖率</span>
          <el-tag size="small" :type="cov.summary.columns_gap ? 'warning' : 'success'">
            {{ cov.summary.columns_gap ? `还有 ${cov.summary.columns_gap} 个字段未覆盖` : `${cov.summary.columns_total} 个字段全部覆盖` }}
          </el-tag>
          <span class="cov-sub">
            已发布 {{ cov.summary.metrics }} 指标 · {{ cov.summary.dimensions }} 维度 · {{ cov.summary.terms }} 术语；
            完整提示词 {{ cov.summary.prompt_chars }} 字符，典型问题裁剪后 {{ cov.summary.prompt_chars_pruned }} 字符
          </span>
          <el-button link size="small" style="margin-left:auto" @click="covOpen = !covOpen">
            {{ covOpen ? '收起字段明细' : '查看字段明细' }}
          </el-button>
        </div>
        <div class="cov-grid">
          <div class="cov-item">
            <div class="l">字段语义覆盖 <small>有说明或被口径引用</small></div>
            <div class="v">{{ cov.summary.columns_covered }} / {{ cov.summary.columns_total }} <small>{{ pct(cov.summary.cover_rate) }}</small></div>
            <el-progress :percentage="Math.round(cov.summary.cover_rate * 100)" :stroke-width="6" :show-text="false" />
          </div>
          <div class="cov-item">
            <div class="l">字段说明 <small>随表结构进入提示词</small></div>
            <div class="v">{{ cov.summary.columns_documented }} / {{ cov.summary.columns_total }} <small>{{ pct(cov.summary.document_rate) }}</small></div>
            <el-progress :percentage="Math.round(cov.summary.document_rate * 100)" :stroke-width="6" :show-text="false" color="#0f766e" />
          </div>
          <div class="cov-item">
            <div class="l">被业务口径直接引用 <small>表达式 / 筛选 / 说明点名</small></div>
            <div class="v">{{ cov.summary.columns_referenced }} / {{ cov.summary.columns_total }} <small>{{ pct(cov.summary.reference_rate) }}</small></div>
            <el-progress :percentage="Math.round(cov.summary.reference_rate * 100)" :stroke-width="6" :show-text="false" color="#b45309" />
          </div>
          <div class="cov-item">
            <div class="l">口径别名完整度 <small>含默认别名的条目</small></div>
            <div class="v">{{ cov.summary.items_aliased }} / {{ cov.summary.items_total }} <small>{{ pct(cov.summary.alias_rate) }}</small></div>
            <el-progress :percentage="Math.round(cov.summary.alias_rate * 100)" :stroke-width="6" :show-text="false" />
          </div>
        </div>
        <div v-if="cov.gaps?.length" class="cov-gaps">
          <el-tag v-for="g in cov.gaps" :key="g.table + '.' + g.column" size="small" type="warning" effect="plain">
            {{ g.label }}.{{ g.column }}
          </el-tag>
          <span class="muted">以上字段既没有字段说明、也没被任何已发布口径引用，模型只能按列名猜含义。</span>
        </div>
        <div v-if="covOpen" class="cov-detail">
          <el-table :data="cov.tables" size="small" stripe>
            <el-table-column label="业务表" width="150">
              <template #default="{row}">{{ row.label }} <span class="mono cov-tbl">{{ row.table }}</span></template>
            </el-table-column>
            <el-table-column label="覆盖" width="76">
              <template #default="{row}">{{ row.covered }} / {{ row.total }}</template>
            </el-table-column>
            <el-table-column label="字段说明与被引用（已发布口径）" min-width="420">
              <template #default="{row}">
                <div v-for="c in row.columns" :key="c.name" class="cov-col">
                  <span class="mono cov-col-name">{{ c.name }}</span>
                  <span class="cov-note">{{ c.note || '—（无字段说明）' }}</span>
                  <el-tag v-for="r in c.references" :key="r.kind + '-' + r.name" size="small" effect="plain"
                          :type="r.kind === 'metric' ? 'success' : (r.kind === 'dimension' ? 'primary' : 'info')">{{ r.name }}</el-tag>
                  <el-tag v-if="!c.covered" size="small" type="danger">缺口</el-tag>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="被引用" width="76">
              <template #default="{row}">{{ row.referenced }} 列</template>
            </el-table-column>
          </el-table>
        </div>
      </div>

      <div class="toolbar">
        <el-input v-model="kw" size="small" placeholder="搜指标 / 维度 / 术语 / 别名，如 核销率、地区" clearable style="width:260px" />
        <el-select v-model="statusFilter" size="small" style="width:130px">
          <el-option label="全部状态" value="" />
          <el-option label="已发布" value="published" />
          <el-option label="待审核" value="pending" />
          <el-option label="草稿" value="draft" />
          <el-option label="已停用" value="disabled" />
        </el-select>
        <span class="counts">
          命中 <b>{{ filtered.metrics.length }}</b> / {{ metrics.length }} 指标 ·
          <b>{{ filtered.dimensions.length }}</b> / {{ dimensions.length }} 维度 ·
          <b>{{ filtered.terms.length }}</b> / {{ terms.length }} 术语
        </span>
        <el-button size="small" :loading="loading" style="margin-left:auto" @click="load">刷新</el-button>
      </div>

      <!-- 口径溯源测试 -->
      <div class="trace-test">
        <span class="muted">命中溯源测试：</span>
        <el-input v-model="traceQ" size="small" placeholder="输入一个问题，看会命中哪些指标/维度/术语" style="width:320px"
                  @keydown.enter="runTrace" />
        <el-button size="small" :loading="traceLoading" @click="runTrace">查看命中</el-button>
        <template v-if="traceRes">
          <el-tag v-for="m in traceRes.metrics" :key="'m' + m.name" size="small" type="success">指标 {{ m.name }}</el-tag>
          <el-tag v-for="d in traceRes.dimensions" :key="'d' + d.name" size="small">维度 {{ d.name }}</el-tag>
          <el-tag v-for="t in traceRes.terms" :key="'t' + t.name" size="small" type="info">术语 {{ t.name }}</el-tag>
          <span v-if="!(traceRes.metrics?.length || traceRes.dimensions?.length || traceRes.terms?.length)" class="muted">未命中任何口径/维度/术语</span>
        </template>
      </div>

      <!-- 指标 -->
      <div v-loading="loading" class="sect">
        <div class="sect-title">指标 <small>{{ filtered.metrics.length }} 条</small></div>
        <el-table v-if="filtered.metrics.length" :data="filtered.metrics" size="small" stripe>
          <el-table-column label="指标" min-width="110">
            <template #default="{row}">
              <b>{{ row.name }}</b>
              <div v-if="row.aliases?.length" class="alias-line">别名：{{ row.aliases.join('、') }}</div>
            </template>
          </el-table-column>
          <el-table-column label="计算方式" min-width="240">
            <template #default="{row}">
              <code class="expr">{{ row.expr }}</code>
              <div v-if="row.filter" class="filter-line">筛选：{{ row.filter }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="desc" label="说明" min-width="200" show-overflow-tooltip />
          <el-table-column label="状态" width="86">
            <template #default="{row}"><el-tag size="small" :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="版本" width="62"><template #default="{row}">v{{ row.version ?? 1 }}</template></el-table-column>
          <el-table-column label="操作" :width="canManage ? 230 : 70" fixed="right">
            <template #default="{row}">
              <el-button link size="small" @click="openVersions(row)">版本</el-button>
              <template v-if="canManage">
                <el-button link size="small" @click="openEdit(row)">编辑</el-button>
                <el-dropdown trigger="click" @command="s => setStatus(row, s)">
                  <el-button link size="small" type="primary">状态 ▾</el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="draft" :disabled="row.status === 'draft'">存为草稿</el-dropdown-item>
                      <el-dropdown-item command="pending" :disabled="row.status === 'pending'">提交审核</el-dropdown-item>
                      <el-dropdown-item command="published" :disabled="row.status === 'published'">发布生效</el-dropdown-item>
                      <el-dropdown-item command="disabled" :disabled="row.status === 'disabled'">停用</el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
                <el-button link size="small" type="danger" @click="removeItem(row)">删除</el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
        <div v-else class="mini-empty">{{ kw ? '没有匹配的指标' : '语义层没有配置指标' }}</div>
      </div>

      <!-- 维度 -->
      <div v-loading="loading" class="sect">
        <div class="sect-title">维度 <small>{{ filtered.dimensions.length }} 条</small></div>
        <el-table v-if="filtered.dimensions.length" :data="filtered.dimensions" size="small" stripe>
          <el-table-column label="维度" min-width="120">
            <template #default="{row}">
              <b>{{ row.name }}</b>
              <div v-if="row.aliases?.length" class="alias-line">别名：{{ row.aliases.join('、') }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="desc" label="说明" min-width="300" show-overflow-tooltip />
          <el-table-column label="状态" width="86">
            <template #default="{row}"><el-tag size="small" :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="版本" width="62"><template #default="{row}">v{{ row.version ?? 1 }}</template></el-table-column>
          <el-table-column label="操作" :width="canManage ? 230 : 70" fixed="right">
            <template #default="{row}">
              <el-button link size="small" @click="openVersions(row)">版本</el-button>
              <template v-if="canManage">
                <el-button link size="small" @click="openEdit(row)">编辑</el-button>
                <el-dropdown trigger="click" @command="s => setStatus(row, s)">
                  <el-button link size="small" type="primary">状态 ▾</el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="draft" :disabled="row.status === 'draft'">存为草稿</el-dropdown-item>
                      <el-dropdown-item command="pending" :disabled="row.status === 'pending'">提交审核</el-dropdown-item>
                      <el-dropdown-item command="published" :disabled="row.status === 'published'">发布生效</el-dropdown-item>
                      <el-dropdown-item command="disabled" :disabled="row.status === 'disabled'">停用</el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
                <el-button link size="small" type="danger" @click="removeItem(row)">删除</el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
        <div v-else class="mini-empty">{{ kw ? '没有匹配的维度' : '语义层没有配置维度' }}</div>
      </div>

      <!-- 术语 -->
      <div v-loading="loading" class="sect">
        <div class="sect-title">术语 <small>{{ filtered.terms.length }} 条</small></div>
        <el-table v-if="filtered.terms.length" :data="filtered.terms" size="small" stripe>
          <el-table-column label="术语" min-width="120">
            <template #default="{row}">
              <b>{{ row.name }}</b>
              <div v-if="row.aliases?.length" class="alias-line">别名：{{ row.aliases.join('、') }}</div>
            </template>
          </el-table-column>
          <el-table-column prop="desc" label="含义" min-width="300" show-overflow-tooltip />
          <el-table-column label="状态" width="86">
            <template #default="{row}"><el-tag size="small" :type="statusType(row.status)">{{ statusText(row.status) }}</el-tag></template>
          </el-table-column>
          <el-table-column label="版本" width="62"><template #default="{row}">v{{ row.version ?? 1 }}</template></el-table-column>
          <el-table-column label="操作" :width="canManage ? 230 : 70" fixed="right">
            <template #default="{row}">
              <el-button link size="small" @click="openVersions(row)">版本</el-button>
              <template v-if="canManage">
                <el-button link size="small" @click="openEdit(row)">编辑</el-button>
                <el-dropdown trigger="click" @command="s => setStatus(row, s)">
                  <el-button link size="small" type="primary">状态 ▾</el-button>
                  <template #dropdown>
                    <el-dropdown-menu>
                      <el-dropdown-item command="draft" :disabled="row.status === 'draft'">存为草稿</el-dropdown-item>
                      <el-dropdown-item command="pending" :disabled="row.status === 'pending'">提交审核</el-dropdown-item>
                      <el-dropdown-item command="published" :disabled="row.status === 'published'">发布生效</el-dropdown-item>
                      <el-dropdown-item command="disabled" :disabled="row.status === 'disabled'">停用</el-dropdown-item>
                    </el-dropdown-menu>
                  </template>
                </el-dropdown>
                <el-button link size="small" type="danger" @click="removeItem(row)">删除</el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
        <div v-else class="mini-empty">{{ kw ? '没有匹配的术语' : '语义层没有配置术语' }}</div>
      </div>
    </div>

    <!-- 反馈统计 -->
    <div class="card">
      <div class="card-title"><span class="bar"></span>查询反馈与回流
        <el-tag size="small" type="info" style="margin-left:8px">{{ fb.scope === 'all' ? '全量' : '我的' }}</el-tag>
      </div>
      <div class="code-tip">每条结果都可以标「有用 / 没用」。标记为「没用」的那条连同问题、生成的 SQL、
        用户写的一句话原因一起留存，就是下一轮补语义层口径、加进评测集的输入。</div>
      <div class="fb-stats">
        <div class="fb-stat"><div class="l">已评价</div><div class="v">{{ fb.rated ?? '—' }}<small> / {{ fb.total_queries ?? '—' }} 次查询</small></div></div>
        <div class="fb-stat"><div class="l">有用率</div><div class="v">{{ pct(fb.useful_rate) }}</div></div>
        <div class="fb-stat"><div class="l">有用 / 没用</div><div class="v">{{ fb.useful ?? 0 }} / {{ fb.useless ?? 0 }}</div></div>
        <div class="fb-stat"><div class="l">评价覆盖率</div><div class="v">{{ pct(fb.coverage) }}</div></div>
      </div>
      <template v-if="fb.negative_samples?.length">
        <div class="sub-title">待改进样本（{{ fb.negative_samples.length }} 条，可在评测平台一键加入用例集）</div>
        <el-table :data="fb.negative_samples" size="small" stripe>
          <el-table-column prop="ts" label="时间" width="170" />
          <el-table-column prop="question" label="问题" min-width="200" show-overflow-tooltip />
          <el-table-column prop="sql" label="生成的 SQL" min-width="260" show-overflow-tooltip />
          <el-table-column prop="note" label="用户说明" min-width="160" show-overflow-tooltip />
        </el-table>
      </template>
      <div v-else class="code-tip" style="margin-top:12px">还没有「没用」的样本。去「智能查询」随便问一句，然后点一下「没用」试试。</div>
    </div>

    <!-- 新增 / 编辑口径 -->
    <el-dialog v-model="editOpen" :title="form.id ? '编辑口径：' + form.name : '新增口径'" width="600px" append-to-body>
      <el-form label-width="92px" size="small">
        <el-form-item label="类型">
          <el-radio-group v-model="form.kind" :disabled="!!form.id">
            <el-radio value="metric">指标</el-radio>
            <el-radio value="dimension">维度</el-radio>
            <el-radio value="term">术语</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="名称"><el-input v-model="form.name" maxlength="40" placeholder="如：毛利率" /></el-form-item>
        <template v-if="form.kind === 'metric'">
          <el-form-item label="计算表达式">
            <el-input v-model="form.expr" type="textarea" :rows="2" placeholder="如：SUM(oi.quantity * oi.unit_price) 或 聚合表达式" />
          </el-form-item>
          <el-form-item label="附加筛选">
            <el-input v-model="form.filter_sql" placeholder="可选，如：o.status = 'paid'" />
          </el-form-item>
        </template>
        <el-form-item label="说明 / 定义">
          <el-input v-model="form.desc" type="textarea" :rows="3" placeholder="口径含义与使用说明" />
        </el-form-item>
        <el-form-item label="别名">
          <el-input v-model="form.aliases" placeholder="多个别名用逗号分隔，如：营收, 收入" />
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="form.status" style="width:160px">
            <el-option label="已发布" value="published" />
            <el-option label="待审核" value="pending" />
            <el-option label="草稿" value="draft" />
            <el-option label="已停用" value="disabled" />
          </el-select>
        </el-form-item>
        <el-form-item label="变更说明">
          <el-input v-model="form.note" placeholder="可选，记录在版本历史中" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editOpen = false">取消</el-button>
        <el-button type="primary" :loading="busy" @click="saveItem">保存</el-button>
      </template>
    </el-dialog>

    <!-- 版本历史 -->
    <el-drawer v-model="verOpen" :title="'版本历史：' + (verItem?.name || '')" size="560px" append-to-body>
      <div class="code-tip" style="margin-bottom:10px">每次修改自动生成版本快照（记录修改人、时间、说明）；可回滚到任意历史版本（回滚本身也会生成新版本）。</div>
      <el-table v-if="versions.length" :data="versions" size="small" stripe>
        <el-table-column label="版本" width="70"><template #default="{row}">v{{ row.version }}</template></el-table-column>
        <el-table-column prop="changed_by" label="修改人" width="90" />
        <el-table-column prop="changed_at" label="时间" width="150"><template #default="{row}">{{ fmt(row.changed_at) }}</template></el-table-column>
        <el-table-column prop="change_note" label="说明" min-width="130" show-overflow-tooltip />
        <el-table-column label="操作" width="80">
          <template #default="{row}">
            <el-button v-if="canManage && row.version !== verItem?.version" link size="small" type="primary" @click="rollback(row)">回滚</el-button>
            <el-tag v-else-if="row.version === verItem?.version" size="small" type="success">当前</el-tag>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty" style="padding:30px 0">暂无版本记录</div>
    </el-drawer>
  </div>
</template>

<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import axios from 'axios'
import { authHeader } from '../auth'
import PageSkeleton from '../components/PageSkeleton.vue'

const metrics = ref([]), dimensions = ref([]), terms = ref([])
const initial = ref(true)
const canManage = ref(false)
const fb = ref({})
const cov = ref({ summary: null, tables: [], gaps: [] })
const covOpen = ref(false)
const loading = ref(false), busy = ref(false)
const kw = ref(''), statusFilter = ref('')
const traceQ = ref(''), traceRes = ref(null), traceLoading = ref(false)

const pct = v => v == null ? '—' : (Math.round(v * 1000) / 10) + '%'
const fmt = v => v ? String(v).replace('T', ' ').slice(0, 16) : '—'
const statusText = s => ({ published: '已发布', pending: '待审核', draft: '草稿', disabled: '已停用', active: '已发布' }[s] || s || '已发布')
const statusType = s => ({ published: 'success', pending: 'warning', draft: 'info', disabled: 'danger' }[s] || 'info')

function match(item, q, st) {
  if (st && (item.status || 'published') !== st) return false
  if (!q) return true
  return [item.name, item.expr, item.desc, item.filter_sql, item.filter, ...(item.aliases || [])].some(v => (v || '').toLowerCase().includes(q))
}
const filtered = computed(() => {
  const q = kw.value.trim().toLowerCase()
  const st = statusFilter.value
  return {
    metrics: metrics.value.filter(m => match(m, q, st)),
    dimensions: dimensions.value.filter(m => match(m, q, st)),
    terms: terms.value.filter(m => match(m, q, st)),
  }
})

async function load() {
  loading.value = true
  try {
    const r = await axios.get('/api/semantics', { params: { all: 1 }, headers: authHeader() })
    const d = r.data?.data ?? r.data
    metrics.value = (d.metrics || []).map(x => ({ ...x, _kind: 'metric' }))
    dimensions.value = (d.dimensions || []).map(x => ({ ...x, _kind: 'dimension' }))
    terms.value = (d.terms || []).map(x => ({ ...x, _kind: 'term' }))
    canManage.value = !!d.can_manage
  } catch (e) {
    ElMessage.error('加载语义层失败：' + (e.message || ''))
  } finally { loading.value = false }
  await loadCoverage()
  initial.value = false
}

async function loadCoverage() {
  try {
    const r = await axios.get('/api/semantics/coverage', { headers: authHeader() })
    cov.value = r.data?.data ?? { summary: null, tables: [], gaps: [] }
  } catch { /* 覆盖率是辅助信息，加载失败不影响口径维护 */ }
}

async function runTrace() {
  if (!traceQ.value.trim()) { ElMessage.warning('请输入测试问题'); return }
  traceLoading.value = true
  try {
    const r = await axios.get('/api/semantics/trace', { params: { question: traceQ.value.trim() }, headers: authHeader() })
    traceRes.value = r.data?.data ?? {}
  } catch (e) { ElMessage.error(e.message || '溯源失败') }
  finally { traceLoading.value = false }
}

// ---- 新增 / 编辑 ----
const editOpen = ref(false)
const form = ref({ id: null, kind: 'metric', name: '', expr: '', filter_sql: '', desc: '', aliases: '', status: 'published', note: '' })
function openEdit(item) {
  if (item) {
    form.value = { id: item.id, kind: item._kind || item.kind, name: item.name, expr: item.expr || '',
      filter_sql: item.filter || item.filter_sql || '', desc: item.desc || '',
      aliases: (item.aliases || []).join('，'), status: item.status || 'published', note: '' }
  } else {
    form.value = { id: null, kind: 'metric', name: '', expr: '', filter_sql: '', desc: '', aliases: '', status: 'published', note: '' }
  }
  editOpen.value = true
}
function decorate(list, kind) { return list.map(x => ({ ...x, _kind: kind })) }

async function saveItem() {
  const f = form.value
  if (!f.name.trim()) { ElMessage.warning('请填写名称'); return }
  if (f.kind === 'metric' && !f.expr.trim()) { ElMessage.warning('指标必须填写计算表达式'); return }
  if (f.kind !== 'metric' && !f.desc.trim()) { ElMessage.warning('维度 / 术语必须填写说明'); return }
  busy.value = true
  try {
    const payload = { kind: f.kind, name: f.name.trim(), expr: f.expr.trim(), filter_sql: f.filter_sql.trim(),
      desc: f.desc.trim(), aliases: f.aliases, status: f.status, note: f.note }
    if (f.id) await axios.put(`/api/semantics/${f.id}`, payload, { headers: authHeader() })
    else await axios.post('/api/semantics', payload, { headers: authHeader() })
    ElMessage.success(f.id ? '已保存并生成新版本' : '已新增')
    editOpen.value = false
    await load()
  } catch (e) { ElMessage.error(e.message || '保存失败') }
  finally { busy.value = false }
}

async function setStatus(item, status) {
  try {
    await axios.post(`/api/semantics/${item.id}/status`, { status, note: '状态变更为 ' + statusText(status) }, { headers: authHeader() })
    ElMessage.success('状态已更新为「' + statusText(status) + '」')
    load()
  } catch (e) { ElMessage.error(e.message || '状态更新失败') }
}

async function removeItem(item) {
  try {
    await ElMessageBox.confirm(`确定删除「${item.name}」？其全部版本历史也会一并删除。`, '删除口径', { type: 'warning' })
    await axios.delete(`/api/semantics/${item.id}`, { headers: authHeader() })
    ElMessage.success('已删除'); load()
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '删除失败') }
}

// ---- 版本 ----
const verOpen = ref(false), verItem = ref(null), versions = ref([])
async function openVersions(item) {
  verItem.value = item
  verOpen.value = true
  versions.value = []
  try {
    const r = await axios.get(`/api/semantics/${item.id}/versions`, { headers: authHeader() })
    versions.value = r.data?.data ?? []
  } catch (e) { ElMessage.error(e.message || '加载版本失败') }
}
async function rollback(row) {
  try {
    await ElMessageBox.confirm(`确定回滚「${verItem.value.name}」到版本 v${row.version}？`, '版本回滚', { type: 'warning' })
    await axios.post(`/api/semantics/${verItem.value.id}/rollback`, { version: row.version }, { headers: authHeader() })
    ElMessage.success('已回滚并生成新版本'); await load()
    const fresh = [...metrics.value, ...dimensions.value, ...terms.value].find(x => x.id === verItem.value.id) || verItem.value
    openVersions(fresh)
  } catch (e) { if (e !== 'cancel' && e !== 'close') ElMessage.error(e.message || '回滚失败') }
}

onMounted(async () => {
  load()
  try {
    const r = await axios.get('/api/feedback/stats', { headers: authHeader() })
    fb.value = r.data?.data ?? {}
  } catch {}
})
</script>

<style scoped>
.toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin: 14px 0 4px; }
.counts { font-size: 12px; color: var(--muted); }
.counts b { color: var(--brand-dark); font-weight: 600; }
.trace-test { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 10px; padding: 8px 10px;
  background: #f8fafc; border: 1px dashed var(--border); border-radius: 8px; font-size: 12px; }
.sect { margin-top: 14px; }
.sect-title { font-size: 13px; font-weight: 600; color: var(--text); margin-bottom: 8px; }
.sect-title small { font-weight: 400; color: #9ca3af; margin-left: 6px; }
.expr { font-family: Consolas, Monaco, monospace; font-size: 12px; color: #1d4ed8;
        background: #f1f5f9; padding: 1px 6px; border-radius: 4px; }
.filter-line, .alias-line { font-size: 11px; color: #9ca3af; margin-top: 2px; }
.mini-empty { font-size: 12px; color: #9ca3af; padding: 14px 2px; }
.cov { margin-top: 14px; padding: 14px 16px; border: 1px solid var(--border); border-radius: 10px; background: var(--bg); }
.cov-head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.cov-title { font-size: 13px; font-weight: 600; color: var(--text); }
.cov-sub { font-size: 12px; color: var(--muted); }
.cov-grid { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; margin-top: 12px; }
.cov-item { padding: 10px 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--card); }
.cov-item .l { font-size: 12px; color: var(--muted); }
.cov-item .l small { font-size: 11px; opacity: .8; }
.cov-item .v { font-size: 18px; font-weight: 600; color: var(--brand-dark); margin: 4px 0 6px; }
.cov-item .v small { font-size: 11px; font-weight: 400; color: var(--muted); }
.cov-gaps { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 10px; font-size: 12px; }
.cov-detail { margin-top: 12px; }
.cov-tbl { font-size: 11px; color: var(--muted); }
.cov-col { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; padding: 2px 0; line-height: 1.7; }
.cov-col-name { min-width: 96px; font-size: 11px; color: var(--brand-dark); }
.cov-note { font-size: 12px; color: var(--muted); margin-right: 4px; }
@media (max-width: 1100px) { .cov-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
.fb-stats { display: flex; gap: 12px; flex-wrap: wrap; margin: 12px 0 4px; }
.fb-stat { min-width: 150px; padding: 10px 14px; border: 1px solid var(--border); border-radius: 8px; background: #f8fbff; }
.fb-stat .l { font-size: 12px; color: var(--muted); }
.fb-stat .v { font-size: 20px; font-weight: 600; color: var(--brand-dark); margin-top: 4px; }
.fb-stat .v small { font-size: 11px; color: #9ca3af; font-weight: 400; }
.sub-title { font-size: 13px; color: var(--text); margin: 14px 0 8px; }
</style>
