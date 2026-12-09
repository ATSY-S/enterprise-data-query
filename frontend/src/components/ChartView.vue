<template>
  <div class="chart-card" v-if="chart && chart.available">
    <div class="chart-head">
      <div class="chart-title">
        {{ chart.title || '查询结果图表' }}
        <span v-if="chart.pivot_by" class="chart-sub">按{{ chart.pivot_by }}分系列</span>
      </div>
      <div class="chart-actions">
        <el-radio-group v-model="localType" size="small" @change="render">
          <el-radio-button value="bar">柱状</el-radio-button>
          <el-radio-button value="line">折线</el-radio-button>
          <el-radio-button value="pie">饼图</el-radio-button>
        </el-radio-group>
        <el-button size="small" @click="zoom = true">放大</el-button>
        <el-button size="small" @click="download">下载 PNG</el-button>
      </div>
    </div>
    <div ref="smallEl" class="chart-small"></div>
    <div v-if="chart.note" class="chart-note">{{ chart.note }}</div>
    <div class="chart-tip">悬停查看数值 · 点击图例可隐藏系列 · 放大后可滚轮缩放</div>

    <el-dialog v-model="zoom" width="92%" top="4vh" :title="chart.title || '查询结果图表'"
               class="chart-dialog" destroy-on-close>
      <div ref="bigEl" class="chart-big"></div>
      <template #footer>
        <el-button @click="download">下载 PNG</el-button>
        <el-button type="primary" @click="zoom = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
// 按需引入：只装本系统用得到的三种图与七个组件，
// 整包 echarts 是 1.1MB，按需后约 1/3（PNG 导出依赖 CanvasRenderer）
import * as echarts from 'echarts/core'
import { BarChart, LineChart, PieChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent, DataZoomComponent,
         AxisPointerComponent, TitleComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([BarChart, LineChart, PieChart, GridComponent, TooltipComponent, LegendComponent,
             DataZoomComponent, AxisPointerComponent, TitleComponent, CanvasRenderer])

const props = defineProps({ chart: { type: Object, default: null } })
const smallEl = ref(null)
const bigEl = ref(null)
const zoom = ref(false)
const localType = ref(props.chart?.type || 'bar')
let smallChart = null
let bigChart = null

// 9 色分类板：色相间距拉开，系列到 8 个也不会撞色；
// 前两色（蓝、青）是本系统的品牌色，单系列柱状图落到蓝色上
const PALETTE = ['#2563eb', '#0d9488', '#f59e0b', '#7c3aed', '#e11d48',
                 '#16a34a', '#0891b2', '#db2777', '#64748b']

// 和结果表保持同一口径：y 轴名是比率（核销率/占比）且整组数值都在 ±1 内，
// 就按百分比显示。否则模型写了 *100 的图会被二次放大。
function isRatio(chart) {
  if (!/率|占比|比例/.test(chart?.y_name || '')) return false
  const vals = (chart?.series || []).flatMap(s => s.data || []).filter(v => typeof v === 'number')
  return vals.length > 0 && vals.every(v => Math.abs(v) <= 1)
}

const thousands = v => (typeof v === 'number' ? v.toLocaleString('zh-CN', { maximumFractionDigits: 2 }) : v)
const percent = v => (typeof v === 'number' ? Math.round(v * 1000) / 10 + '%' : v)
// 轴刻度和中心合计用压缩写法：13,054,219 → 1,305万
const compact = v => {
  if (typeof v !== 'number') return v
  const a = Math.abs(v)
  if (a >= 1e8) return (v / 1e8).toFixed(2).replace(/\.?0+$/, '') + '亿'
  if (a >= 1e4) return (v / 1e4).toFixed(a >= 1e6 ? 0 : 1).replace(/\.0$/, '') + '万'
  return thousands(v)
}

function option(big = false) {
  const c = props.chart
  const type = localType.value
  const ratio = isRatio(c)
  const hasZoom = type !== 'pie' && (c.labels || []).length > 14
  const multi = (c.series || []).length > 1
  const yName = c.y_name ? c.y_name + (c.unit ? `（${c.unit}）` : '') : ''
  const total = (c.series || []).reduce((s, x) => s + (x.data || []).reduce((a, b) => a + (b || 0), 0), 0)

  const base = {
    color: PALETTE,
    animationDuration: 500,
    backgroundColor: 'transparent',
    tooltip: {
      trigger: type === 'pie' ? 'item' : 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: '#ffffff', borderColor: '#d1d5db', borderWidth: 1,
      textStyle: { color: '#1f2937', fontSize: 12 },
      extraCssText: 'box-shadow:0 4px 12px rgba(0,0,0,.08);border-radius:6px;',
      valueFormatter: ratio ? percent : thousands,
    },
    // 单系列不画图例：底部那一行只有“销售额”三个字，纯占地方
    legend: multi ? { top: 2, right: 4, icon: 'roundRect', itemWidth: 10, itemHeight: 8,
                       textStyle: { color: '#6b7280', fontSize: 11 }, type: 'scroll' } : { show: false },
    grid: { left: 12, right: 20, top: multi ? 44 : 26, bottom: hasZoom ? 76 : 42, containLabel: true },
  }
  if (type === 'pie') {
    const name = c.series?.[0]?.name || '数值'
    return {
      ...base,
      color: PALETTE,
      // 饼图不显示图例：外圈标签已经写了名称+百分比，再来一行图例是重复信息
      legend: { show: false },
      title: {
        text: compact(total), subtext: '合计' + (c.unit ? `（${c.unit}）` : ''),
        left: 'center', top: big ? '40%' : '38%',
        textStyle: { fontSize: big ? 20 : 16, fontWeight: 600, color: '#1a4d73' },
        subtextStyle: { fontSize: 11, color: '#9ca3af' },
      },
      tooltip: { ...base.tooltip, trigger: 'item', formatter: p =>
        `${p.name}<br/>${name}：${thousands(p.value)}${c.unit === '%' ? '%' : ''}（${p.percent.toFixed(1)}%）` },
      series: [{
        name, type: 'pie', radius: big ? ['46%', '72%'] : ['42%', '70%'],
        center: ['50%', '48%'],
        itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 3 },
        label: { formatter: p => `${p.name}  ${p.percent.toFixed(1)}%`, fontSize: 11, color: '#374151' },
        labelLine: { length: 8, length2: 8, lineStyle: { color: '#cbd5e1' } },
        data: c.labels.map((l, i) => ({ name: l, value: c.series[0].data[i] })),
      }],
    }
  }
  return {
    ...base,
    xAxis: {
      type: 'category', data: c.labels, name: c.x_name || '', nameLocation: 'middle',
      nameGap: hasZoom ? 46 : 30, nameTextStyle: { color: '#9ca3af', fontSize: 11 },
      axisLabel: { color: '#6b7280', fontSize: 11, interval: 'auto', hideOverlap: true },
      axisLine: { lineStyle: { color: '#d1d5db' } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value', name: yName, nameTextStyle: { color: '#9ca3af', fontSize: 11 },
      // 折线/趋势图不钉死在 0 上：销售额 1200~1500 的波动不该被压成一条平线
      scale: type === 'line',
      axisLabel: { color: '#9ca3af', fontSize: 11, formatter: v => ratio ? Math.round(v * 1000) / 10 + '%' : compact(v) },
      splitLine: { lineStyle: { color: '#eef2f7' } },
    },
    dataZoom: hasZoom ? [
      { type: 'inside', start: 0, end: 100 },
      { type: 'slider', height: 14, bottom: 4, borderColor: '#e5e7eb',
        fillerColor: 'rgba(37,99,235,.12)', handleSize: 14,
        handleStyle: { color: '#2563eb' }, textStyle: { color: '#9ca3af', fontSize: 10 } },
    ] : [],
    series: c.series.map(s => ({
      name: s.name, type, data: s.data, barCategoryGap: '38%',
      barMaxWidth: 56, smooth: type === 'line', showSymbol: c.labels.length < 20,
      symbolSize: 6, lineStyle: { width: 2 },
      itemStyle: { borderRadius: type === 'bar' ? [4, 4, 0, 0] : 0 },
      areaStyle: type === 'line' ? { opacity: 0.08 } : undefined,
      // 柱子不多时直接把数值标在柱顶，不用悬停才能读数
      label: type === 'bar' && !multi && c.labels.length <= 8 ? {
        show: true, position: 'top', fontSize: 11, color: '#4b5563',
        formatter: p => ratio ? percent(p.value) : compact(p.value),
      } : { show: false },
    })),
  }
}

function render() {
  if (!props.chart?.available) return
  if (smallChart) smallChart.setOption(option(false), true)
  if (zoom.value && bigChart) bigChart.setOption(option(true), true)
}

function download() {
  const inst = zoom.value && bigChart ? bigChart : smallChart
  if (!inst) return
  const url = inst.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#ffffff' })
  const a = document.createElement('a')
  a.href = url
  a.download = (props.chart.title || 'chart').replace(/[\\/:*?"<>|]/g, '_') + '.png'
  a.click()
}

onMounted(async () => {
  await nextTick()
  if (smallEl.value) smallChart = echarts.init(smallEl.value)
  render()
  window.addEventListener('resize', resize)
})
function resize() { smallChart?.resize(); bigChart?.resize() }
onBeforeUnmount(() => {
  window.removeEventListener('resize', resize)
  smallChart?.dispose(); bigChart?.dispose()
})
watch(() => props.chart, async () => {
  localType.value = props.chart?.type || 'bar'
  await nextTick()
  render()
})
watch(zoom, async v => {
  if (v) {
    await nextTick()
    if (bigEl.value) {
      bigChart?.dispose()
      bigChart = echarts.init(bigEl.value)
      bigChart.setOption(option(true), true)
    }
  }
})
</script>

<style scoped>
.chart-card { margin-top: 12px; border: 1px solid #e5e7eb; border-radius: 10px; padding: 12px 14px; background: #fff; }
.chart-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 4px; }
.chart-title { font-size: 13px; font-weight: 600; color: #1a4d73; }
/* 透视出来的图要说明“按什么分的系列”，否则读者不知道 4 条线是什么 */
.chart-sub { margin-left: 8px; font-size: 11px; font-weight: 400; color: #9ca3af; }
.chart-actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.chart-small { width: 100%; height: 340px; }
.chart-big { width: 100%; height: 68vh; }
.chart-note { font-size: 11px; color: #b45309; background: #fffbeb; border: 1px solid #fde68a;
              border-radius: 6px; padding: 4px 8px; margin-top: 2px; }
.chart-tip { font-size: 11px; color: #9ca3af; text-align: center; margin-top: 4px; }
</style>
