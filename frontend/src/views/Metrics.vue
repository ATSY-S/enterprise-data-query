<template>
  <div>
    <div class="card">
      <div class="card-title"><span class="bar"></span>业务指标口径</div>
      <div class="code-tip">这些定义来自后端的语义层。大模型生成 SQL 时会读到它们，
        所以「核销率」「客单价」这些词不会算错。这是企业 BI 里"语义层"的简化实现。</div>

      <!-- 语义层条目不多，但用户往往是「我记得有个口径…」来找的，
           所以给一个搜索框比让人从头扫三张表更快 -->
      <div class="toolbar">
        <el-input v-model="kw" size="small" placeholder="搜指标 / 维度 / 术语，如 核销率、地区" clearable
                  style="width:280px" />
        <span class="counts">
          命中 <b>{{ filtered.metrics.length }}</b> / {{ metrics.length }} 指标 ·
          <b>{{ filtered.dimensions.length }}</b> / {{ dimensions.length }} 维度 ·
          <b>{{ filtered.terms.length }}</b> / {{ terms.length }} 术语
        </span>
        <el-button size="small" :loading="loading" @click="load">刷新</el-button>
      </div>

      <div v-loading="loading" class="sect">
        <div class="sect-title">指标 <small>{{ filtered.metrics.length }} 条</small></div>
        <el-table v-if="filtered.metrics.length" :data="filtered.metrics" size="small" stripe>
          <el-table-column prop="name" label="指标" width="120" />
          <el-table-column label="计算方式" min-width="300"><template #default="{row}">
            <code class="expr">{{ row.expr }}</code>
          </template></el-table-column>
          <el-table-column prop="desc" label="说明" min-width="320" />
        </el-table>
        <div v-else class="mini-empty">{{ kw ? '没有匹配的指标' : '语义层没有配置指标' }}</div>
      </div>

      <div v-loading="loading" class="sect">
        <div class="sect-title">维度 <small>{{ filtered.dimensions.length }} 条</small></div>
        <el-table v-if="filtered.dimensions.length" :data="filtered.dimensions" size="small" stripe>
          <el-table-column prop="name" label="维度" width="120" />
          <el-table-column prop="desc" label="说明" min-width="500" />
        </el-table>
        <div v-else class="mini-empty">{{ kw ? '没有匹配的维度' : '语义层没有配置维度' }}</div>
      </div>

      <div v-loading="loading" class="sect">
        <div class="sect-title">术语 <small>{{ filtered.terms.length }} 条</small></div>
        <el-table v-if="filtered.terms.length" :data="filtered.terms" size="small" stripe>
          <el-table-column prop="name" label="术语" width="140" />
          <el-table-column prop="desc" label="含义" min-width="500" />
        </el-table>
        <div v-else class="mini-empty">{{ kw ? '没有匹配的术语' : '语义层没有配置术语' }}</div>
      </div>
    </div>

    <div class="card">
      <div class="card-title"><span class="bar"></span>查询反馈与回流
        <el-tag size="small" type="info" style="margin-left:8px">{{ fb.scope === 'all' ? '全量' : '我的' }}</el-tag>
      </div>
      <div class="code-tip">每条结果都可以标「有用 / 没用」。标记为「没用」的那条连同问题、生成的 SQL、
        用户写的一句话原因一起留存，就是下一轮补语义层口径、加进评测集的输入 —— 反馈不是记个分数就完了。</div>
      <div class="fb-stats">
        <div class="fb-stat"><div class="l">已评价</div><div class="v">{{ fb.rated ?? '—' }}<small> / {{ fb.total_queries ?? '—' }} 次查询</small></div></div>
        <div class="fb-stat"><div class="l">有用率</div><div class="v">{{ pct(fb.useful_rate) }}</div></div>
        <div class="fb-stat"><div class="l">有用 / 没用</div><div class="v">{{ fb.useful ?? 0 }} / {{ fb.useless ?? 0 }}</div></div>
        <div class="fb-stat"><div class="l">评价覆盖率</div><div class="v">{{ pct(fb.coverage) }}</div></div>
      </div>
      <template v-if="fb.negative_samples?.length">
        <div class="sub-title">待改进样本（{{ fb.negative_samples.length }} 条，可直接加入评测集）</div>
        <el-table :data="fb.negative_samples" size="small" stripe>
          <el-table-column prop="ts" label="时间" width="170" />
          <el-table-column prop="question" label="问题" min-width="200" show-overflow-tooltip />
          <el-table-column prop="sql" label="生成的 SQL" min-width="260" show-overflow-tooltip />
          <el-table-column prop="note" label="用户说明" min-width="160" show-overflow-tooltip />
        </el-table>
      </template>
      <div v-else class="code-tip" style="margin-top:12px">还没有「没用」的样本。去「智能查询」随便问一句，然后故意点一下「没用」试试。</div>
    </div>
  </div>
</template>
<script setup>
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import axios from 'axios'
import { authHeader } from '../auth'
const metrics = ref([]), dimensions = ref([]), terms = ref([])
const fb = ref({})
const loading = ref(false)
const kw = ref('')
const pct = v => v == null ? '—' : (Math.round(v * 1000) / 10) + '%'

// 中文没有空格分词，includes 反而比正则更贴合「记得某个词」的检索习惯
function match(item, q) {
  if (!q) return true
  return [item.name, item.expr, item.desc].some(v => (v || '').toLowerCase().includes(q))
}
const filtered = computed(() => {
  const q = kw.value.trim().toLowerCase()
  return {
    metrics: metrics.value.filter(m => match(m, q)),
    dimensions: dimensions.value.filter(m => match(m, q)),
    terms: terms.value.filter(m => match(m, q)),
  }
})

async function load() {
  loading.value = true
  try {
    const r = await axios.get('/api/semantics', { headers: authHeader() })
    const d = r.data?.data ?? r.data
    metrics.value = d.metrics || []
    dimensions.value = d.dimensions || []
    terms.value = d.terms || []
  } catch (e) {
    ElMessage.error('加载语义层失败：' + (e.message || ''))
  } finally {
    loading.value = false
  }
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
.toolbar { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin: 14px 0 4px; }
.counts { font-size: 12px; color: var(--muted); }
.counts b { color: var(--brand-dark); font-weight: 600; }
.sect { margin-top: 14px; }
.sect-title { font-size: 13px; font-weight: 600; color: #374151; margin-bottom: 8px; }
.sect-title small { font-weight: 400; color: #9ca3af; margin-left: 6px; }
.expr { font-family: Consolas, Monaco, monospace; font-size: 12px; color: #1d4ed8;
        background: #f1f5f9; padding: 1px 6px; border-radius: 4px; }
.mini-empty { font-size: 12px; color: #9ca3af; padding: 14px 2px; }
.fb-stats { display: flex; gap: 12px; flex-wrap: wrap; margin: 12px 0 4px; }
.fb-stat { min-width: 150px; padding: 10px 14px; border: 1px solid var(--border); border-radius: 8px; background: #f8fbff; }
.fb-stat .l { font-size: 12px; color: var(--muted); }
.fb-stat .v { font-size: 20px; font-weight: 600; color: var(--brand-dark); margin-top: 4px; }
.fb-stat .v small { font-size: 11px; color: #9ca3af; font-weight: 400; }
.sub-title { font-size: 13px; color: #374151; margin: 14px 0 8px; }
</style>
