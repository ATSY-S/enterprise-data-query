<template>
  <el-skeleton animated class="page-skeleton" role="status" aria-label="加载中">
    <template #template>
      <div v-if="kpi > 0" class="sk-kpis">
        <div v-for="i in kpi" :key="'k' + i" class="sk-kpi">
          <el-skeleton-item variant="text" style="width: 42%" />
          <el-skeleton-item variant="h3" style="width: 68%; height: 22px; margin-top: 10px" />
          <el-skeleton-item variant="text" style="width: 86%; margin-top: 8px" />
        </div>
      </div>
      <div v-if="rows > 0" class="sk-table">
        <div class="sk-tr sk-th">
          <el-skeleton-item v-for="(w, i) in colWidths" :key="'h' + i" variant="text" :style="{ width: w }" />
        </div>
        <div v-for="r in rows" :key="'r' + r" class="sk-tr">
          <el-skeleton-item v-for="(w, i) in colWidths" :key="i" variant="text" :style="{ width: w }" />
        </div>
      </div>
    </template>
  </el-skeleton>
</template>

<script setup>
// 首屏加载占位：数据没回来之前先撑起页面骨架，避免「暂无数据」闪一下再变成表格
import { computed } from 'vue'

const props = defineProps({
  rows: { type: Number, default: 6 },
  kpi: { type: Number, default: 0 },
  cols: { type: Number, default: 5 },
})

const PATTERN = ['10%', '26%', '17%', '14%', '12%', '9%', '12%']
const colWidths = computed(() => Array.from({ length: props.cols }, (_, i) => PATTERN[i % PATTERN.length]))
</script>

<style scoped>
.page-skeleton { padding: 2px 0; }
.sk-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 16px; }
.sk-kpi { border: 1px solid var(--border); border-radius: 10px; padding: 14px 16px; background: var(--card); }
.sk-table { border: 1px solid var(--border); border-radius: 8px; overflow: hidden; }
.sk-tr { display: flex; gap: 18px; align-items: center; padding: 11px 14px; border-bottom: 1px solid var(--border); }
.sk-tr:last-child { border-bottom: none; }
.sk-th { background: rgba(148, 163, 184, .10); }
</style>
