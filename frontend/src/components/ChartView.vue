<template>
  <div class="chart-card" v-if="chart && chart.available">
    <div class="chart-head">
      <div class="chart-title">
        {{ chart.title || '查询结果图表' }}
        <span v-if="chart.pivot_by" class="chart-sub">按{{ chart.pivot_by }}分系列</span>
      </div>
      <div class="chart-actions">
        <el-radio-group v-model="localType" size="small" @change="relayout">
          <el-radio-button value="bar">柱状</el-radio-button>
          <el-radio-button value="line">折线</el-radio-button>
          <el-radio-button value="pie">饼图</el-radio-button>
          <el-radio-button v-if="chart.suggest_dual" value="dual">双轴</el-radio-button>
          <el-radio-button v-if="chart.scatter_points?.length" value="scatter">散点</el-radio-button>
          <el-radio-button v-if="chart.radar_ok" value="radar">雷达</el-radio-button>
        </el-radio-group>
        <!-- 多系列默认不标数值（会糊），给一个开关让用户自己决定 -->
        <el-button v-if="localType !== 'pie'" size="small"
                   :type="labelsOn ? 'primary' : 'default'" @click="toggleLabels">数值标签</el-button>
        <el-button size="small" @click="zoom = true">放大</el-button>
        <!-- 位图给汇报截图用，矢量给 PPT / 论文排版用：后者放大不糊，是这轮补的 -->
        <el-dropdown trigger="click" @command="download">
          <el-button size="small">导出<span class="caret">▾</span></el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="png">PNG 图片（2 倍图）</el-dropdown-item>
              <el-dropdown-item command="svg">SVG 矢量图（放大不失真）</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>
    <div ref="smallEl" class="chart-small" :style="{ height: smallHeight + 'px' }"></div>
    <div v-if="chart.note" class="chart-note">{{ chart.note }}</div>
    <div class="chart-tip">
      <span v-if="denseBarHint" class="tip-warn">
        {{ denseBarHint }}，<a class="tip-link" @click="toLine">切折线</a>看趋势更清楚 ·
      </span>
      <span v-if="pieHint" class="tip-warn">{{ pieHint }} · </span>
      <span v-if="labelHint" class="tip-warn">{{ labelHint }} · </span>
      <span v-if="scaleHint" class="tip-warn">{{ scaleHint }} · </span>
      {{ canDrill ? (localType === 'pie' ? '点击扇区可筛选下方表格 · ' : '点击柱子/折线点可筛选下方表格 · ') : '' }}悬停查看数值 · 点图例可隐藏系列 · 放大后可滚轮缩放
    </div>

    <!-- append-to-body 不能省：弹窗挂在 .content（position+z-index 1）里面时，
         遮罩会被困在这一层，侧边栏（z-index 10）和顶栏（2）反而压在弹窗上，
         放大后的图左边会被侧栏切掉一截 -->
    <el-dialog v-model="zoom" width="92%" top="4vh" :title="chart.title || '查询结果图表'"
               class="chart-dialog" append-to-body destroy-on-close>
      <div ref="bigEl" class="chart-big"></div>
      <template #footer>
        <el-button @click="download('png')">下载 PNG</el-button>
        <el-button @click="download('svg')">下载 SVG</el-button>
        <el-button type="primary" @click="zoom = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
// 之前用 window.$message，但 main.js 从没把它挂到 window 上，提示其实是空转：
// 导出失败、点「有用」之后用户什么也看不到。直接引 ElMessage 才不会静默失败。
import { ElMessage } from 'element-plus'
// 按需引入：只装本系统用得到的三种图与七个组件，
// 整包 echarts 是 1.1MB，按需后约 1/3（PNG 导出依赖 CanvasRenderer）
import * as echarts from 'echarts/core'
import { BarChart, LineChart, PieChart, ScatterChart, RadarChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, LegendComponent, DataZoomComponent,
         AxisPointerComponent, TitleComponent, GraphicComponent, RadarComponent } from 'echarts/components'
import { CanvasRenderer, SVGRenderer } from 'echarts/renderers'

echarts.use([BarChart, LineChart, PieChart, ScatterChart, RadarChart, GridComponent, TooltipComponent, LegendComponent,
             DataZoomComponent, AxisPointerComponent, TitleComponent, GraphicComponent, RadarComponent,
             CanvasRenderer, SVGRenderer])

const props = defineProps({
  chart: { type: Object, default: null },
  // 当前已下钻的维度（父组件持有），用来在图里回显选中态
  drill: { type: Object, default: null },
})
const emit = defineEmits(['drill'])
const smallEl = ref(null)
const bigEl = ref(null)
const zoom = ref(false)
const localType = ref(props.chart?.type || 'bar')
// 初值必须在这里算：watch 不带 immediate，等 watch 触发时首屏已经渲染完了
const labelsOn = ref(defaultLabelsOn(props.chart))
let smallChart = null
let bigChart = null
let themeObserver = null
// 屏幕上被点掉图例的系列（name → false）。导出照着它隐藏，
// 否则「所见」是 3 条线、「所得」是 4 条线，对着 PPT 念会念错。
let legendSel = {}
// 画布实际宽度，用来判断每根柱子还剩多少像素放标签
const chartWidth = ref(1000)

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

// 饼图 Top N：24 个月摊成一张饼，最小的扇区不到 1°，外圈还得绕一圈标签。
// 前 7 项单列、其余并成「其他 N 项」—— 总和不变、占比算得准，
// 读者也只需要看清谁占大头。项数不多（≤8）时保持原样，不做无意义的合并。
const PIE_TOP = 8
const MERGED_PREFIX = '其他 '
function pieItems(labels, s) {
  const all = (labels || [])
    .map((l, i) => ({ name: l, value: (s?.data || [])[i] }))
    .filter(d => typeof d.value === 'number')
    .sort((a, b) => b.value - a.value)
  if (all.length <= PIE_TOP) return { items: all, rest: 0 }
  const rest = all.slice(PIE_TOP - 1)
  return {
    items: [
      ...all.slice(0, PIE_TOP - 1),
      { name: `${MERGED_PREFIX}${rest.length} 项`,
        value: rest.reduce((a, b) => a + b.value, 0), merged: true },
    ],
    rest: rest.length,
  }
}

// 后端给了 x_col 才谈得上“点柱子回表筛行”；没有就说明是旧数据，别让用户点了没反应
const canDrill = computed(() => !!props.chart?.x_col &&
  ['bar', 'line', 'pie'].includes(localType.value))

// 多系列折线开数值标签时要给末端标签腾纵向空间：
// 340px 高时 42.8万 与 35.4万 会挨在一起，被自动隐藏掉一个
// 饼图例外：环半径按画布高算，340px 时环只有 140px，外圈标签挤成一串，给到 380
const smallHeight = computed(() => {
  if (localType.value === 'pie') return 380
  if (localType.value === 'radar' || localType.value === 'scatter') return 360
  return labelPlan() === 'end' ? 420 : 340
})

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

// 默认只在“单系列”时标数值：单系列每根柱能分到足够宽，标上去是加分；
// 多系列默认关掉，用户点开关才显示，避免 4 条线 × 12 个月糊成一团。
// 折线例外——趋势图上一串数字会打断线的走向，12 个月以上默认不标。
function defaultLabelsOn(chart) {
  if ((chart?.series || []).length !== 1) return false
  const n = (chart?.labels || []).length
  if ((chart?.type || 'bar') === 'line') return n <= 8
  return n <= 40
}

// 标签放不下就别硬放。先算每个数据点平均能占多少像素：
// 一张 1000px 的图画 4 系列 × 24 个月 = 96 个点，每根柱只剩 10px，
// 10px 里塞「113万」只会互相压成一片灰，比不标更难看。
//   all  → 逐点标注
//   peak → 每个系列只标自己的最高点（散在不同月份，不会打架，还保留了量级）
//   end  → 多系列折线只标线尾
//   off  → 用户关掉了
function labelPlan() {
  if (!labelsOn.value) return 'off'
  const labels = props.chart?.labels || []
  const series = props.chart?.series || []
  // 单系列怎么标都只有一个数，密了让 echarts 自己藏掉放不下的
  if (series.length <= 1) return 'all'
  const pts = labels.length * series.length
  if (localType.value === 'line' && pts > 40) return 'end'
  const pxPerPoint = (chartWidth.value || 1000) / Math.max(pts, 1)
  return pts <= 40 && pxPerPoint >= 26 ? 'all' : 'peak'
}
const labelHint = computed(() => (labelPlan() === 'peak'
  ? '数据点较密，数值标签只标各系列最高点'
  : ''))
// 饼图一个扇区只能放一个值：多系列时只能画第 1 个系列，
// 4 个系列 × 24 个月 = 96 根柱子，一组只剩 4px 宽，形状几乎读不出来。
// 这不是错（数据本身就该按时段 × 品类看），但折线显然更清楚，所以直接给个切换入口。
const denseBarHint = computed(() => {
  if (localType.value !== 'bar') return ''
  const c = props.chart
  const pts = (c?.labels || []).length * (c?.series || []).length
  return pts > 60 ? `${(c?.series || []).length} 个系列 × ${(c?.labels || []).length} 个月，柱子较密` : ''
})

// 饼图一个扇区只能放一个值：多系列时只能画第 1 个系列，
// 不说明的话用户会以为 4 个品类的数据都在这张饼里。
// 扇区超过 10 个也一样要说一句 —— 24 个月挤成一张饼，谁也看不出占比。
const pieHint = computed(() => {
  if (localType.value !== 'pie') return ''
  const s = props.chart?.series || []
  const labels = props.chart?.labels || []
  const pie = pieItems(labels, s[0])
  const parts = []
  if (s.length > 1) {
    parts.push(`饼图只画第 1 个系列（${s[0].name}），另 ${s.length - 1} 个系列请用柱状 / 折线查看`)
  }
  if (pie.rest) {
    parts.push(`扇区 ${labels.length} 个，已合并为前 ${PIE_TOP - 1} 项 + ${MERGED_PREFIX}${pie.rest} 项`)
  }
  return parts.join('；')
})

// 同一张图里塞「销售额」和「核销率」时，单根 y 轴必然牺牲小量纲系列：
// 800 万和 0.6 摆在一起，核销率的柱子只剩贴着轴的一条线，用户会以为没查出来。
// 不改画法（自动加双轴要按系列配单位，多系列混单位反而更乱），改为直说。
const scaleHint = computed(() => {
  const s = props.chart?.series || []
  if (localType.value === 'pie' || localType.value === 'dual' || localType.value === 'scatter'
      || localType.value === 'radar' || s.length < 2) return ''
  const maxOf = ser => Math.max(0, ...(ser.data || []).map(v => {
    const n = Array.isArray(v) ? Number(v[1]) : Number(v)
    return Number.isFinite(n) ? Math.abs(n) : 0
  }))
  const ranked = s.map(ser => ({ name: ser.name, max: maxOf(ser) }))
    .filter(x => x.max > 0).sort((a, b) => b.max - a.max)
  if (ranked.length < 2) return ''
  const big = ranked[0]
  const dwarfed = ranked.slice(1).filter(x => big.max / x.max >= 50)
  if (!dwarfed.length) return ''
  return `「${dwarfed.map(d => d.name).join('」「')}」与「${big.name}」量级相差 ${Math.round(big.max / dwarfed[0].max)} 倍以上，`
    + '图上几乎看不出变化，建议单独问这一个指标，或直接看下方明细表'
})
// 浅色 / 深色两套图表配色：跟随 html[data-theme]，主题切换时重绘（导出始终用浅色，方便贴进文档）
const THEMES = {
  light: {
    axis: '#6b7280', axisSoft: '#9ca3af', split: '#eef2f7', line: '#d1d5db',
    tooltipBg: '#ffffff', tooltipBorder: '#d1d5db', tooltipText: '#1f2937',
    label: '#4b5563', strongLabel: '#334155', stroke: '#ffffff', title: '#1a4d73',
    legend: '#6b7280', radarSplit: '#e5e7eb', radarArea: ['#f8fbff', '#ffffff'],
    pieBorder: '#fff', labelLine: '#cbd5e1', mutedSolid: '#cbd5e1', selectBorder: '#1e3a8a',
    zoomBg: '#f6f8fb', zoomLine: '#dde5f0', zoomArea: '#f1f5fa', zoomSelLine: '#9db9ee',
    zoomFiller: 'rgba(37,99,235,.10)', zoomSelArea: 'rgba(37,99,235,.08)',
    zoomHandleBg: '#ffffff', zoomHandleBorder: '#bcd0ea',
  },
  dark: {
    axis: '#94a3b8', axisSoft: '#7f8ea8', split: 'rgba(148,163,184,0.16)', line: '#3b4a63',
    tooltipBg: '#1e293b', tooltipBorder: '#3b4a63', tooltipText: '#e2e8f0',
    label: '#cbd5e1', strongLabel: '#e2e8f0', stroke: '#0f172a', title: '#bfdbfe',
    legend: '#a8b6cc', radarSplit: 'rgba(148,163,184,0.25)', radarArea: ['rgba(37,99,235,0.10)', 'rgba(30,41,59,0.25)'],
    pieBorder: '#111a2e', labelLine: '#64748b', mutedSolid: '#64748b', selectBorder: '#93c5fd',
    zoomBg: '#16233d', zoomLine: '#334155', zoomArea: 'rgba(51,65,85,.45)', zoomSelLine: '#60a5fa',
    zoomFiller: 'rgba(96,165,250,.16)', zoomSelArea: 'rgba(96,165,250,.10)',
    zoomHandleBg: '#dbeafe', zoomHandleBorder: '#3b82f6',
  },
}
const pal = () => (document.documentElement.getAttribute('data-theme') === 'dark' ? THEMES.dark : THEMES.light)

// labelsLen 由调用方给：导出会按缩放区间截一段数据，
// 「线尾」是截断后的最后一个点，不能用全量长度算
function labelConf(ratio, color, peakIdx = -1, plan = 'all', labelsLen = 0) {
  const t = pal()
  color = color || t.label
  if (plan === 'off') return { show: false }
  const fmt = p => (ratio ? percent(p.value) : compact(p.value))
  // 多系列折线有 12 个月 × 4 条线，逐点标必然叠字（echarts 的 hideOverlap 只管
  // 同一系列内部）。这类图只标每条线最后一个点 —— 既看出每条线的量级，又不糊。
  if (plan === 'end') {
    const last = labelsLen - 1
    // 末端标签用系列色 + 加粗：错开之后仍能一眼认出这是哪条线
    // 两条线取值接近时末端标签会挨着，加白色描边（halo）保证压在一起也能读
    return { show: true, position: 'right', distance: 7, fontSize: 9, fontWeight: 600,
             align: 'left', verticalAlign: 'middle', color,
             textBorderColor: t.stroke, textBorderWidth: 2.5,
             formatter: p => (p.dataIndex === last ? fmt(p) : '') }
  }
  if (plan === 'peak') {
    return { show: true, position: 'top', distance: 5, fontSize: 9.5, fontWeight: 600,
             color: t.strongLabel, textBorderColor: t.stroke, textBorderWidth: 2.5,
             formatter: p => (p.dataIndex === peakIdx ? fmt(p) : '') }
  }
  return { show: true, position: 'top', distance: 4, fontSize: 10, color: t.label,
           formatter: fmt }
}

// view 只在导出时传：导出要按屏幕上当前的缩放区间截一段数据；
// 图型、标签策略、配色都沿用屏幕上的状态，保证「所见即所得」。
function option(big = false, view = null) {
  const t = pal()
  const c = props.chart
  const type = localType.value
  const ratio = isRatio(c)
  const labels = view?.labels || c.labels || []
  const series = view?.series || c.series || []
  const hasZoom = type !== 'pie' && labels.length > 14
  const multi = series.length > 1
  const yName = c.y_name ? c.y_name + (c.unit ? `（${c.unit}）` : '') : ''
  const total = series.reduce((s, x) => s + (x.data || []).reduce((a, b) => a + (b || 0), 0), 0)
  const plan = labelPlan()
  // 多系列折线的数值标在线尾右侧，得给它留出位置，不然被裁掉
  const endLabel = plan === 'end'
  // peak 模式：先算出每个系列自己的最高点位置，只给那一个点开标签
  const peakIdx = series.map(s => {
    let idx = -1, best = -Infinity
    for (let i = 0; i < (s.data || []).length; i++) {
      const v = s.data[i]
      if (typeof v === 'number' && v > best) { best = v; idx = i }
    }
    return idx
  })

  const base = {
    color: PALETTE,
    animationDuration: 500,
    backgroundColor: 'transparent',
    tooltip: {
      trigger: type === 'pie' ? 'item' : 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: t.tooltipBg, borderColor: t.tooltipBorder, borderWidth: 1,
      textStyle: { color: t.tooltipText, fontSize: 12 },
      extraCssText: 'box-shadow:0 4px 12px rgba(0,0,0,.08);border-radius:6px;',
      valueFormatter: ratio ? percent : thousands,
    },
    // 单系列不画图例：底部那一行只有“销售额”三个字，纯占地方
    legend: multi ? { top: 2, right: 4, icon: 'roundRect', itemWidth: 10, itemHeight: 8,
                       textStyle: { color: t.axis, fontSize: 11 }, type: 'scroll' } : { show: false },
    grid: { left: 12, right: endLabel ? 84 : 20, top: multi ? 44 : 26,
            bottom: hasZoom ? 76 : 42, containLabel: true },
  }
  if (type === 'scatter' && (c.scatter_points || []).length) {
    return {
      ...base,
      legend: { show: false },
      tooltip: { ...base.tooltip, trigger: 'item',
                 formatter: p => `${p.data?.[2] || ''}<br/>${c.scatter_x_name || 'X'}：${thousands(p.data?.[0])}<br/>${c.scatter_y_name || 'Y'}：${thousands(p.data?.[1])}` },
      xAxis: { type: 'value', name: c.scatter_x_name || '', nameLocation: 'middle', nameGap: 26,
               axisLabel: { color: t.axis, fontSize: 11, formatter: v => compact(v) },
               splitLine: { lineStyle: { color: t.split } } },
      yAxis: { type: 'value', name: c.scatter_y_name || '', axisLabel: { color: t.axisSoft, fontSize: 11, formatter: v => compact(v) },
               splitLine: { lineStyle: { color: t.split } } },
      grid: { left: 16, right: 24, top: 36, bottom: 44, containLabel: true },
      series: [{ type: 'scatter', name: c.scatter_y_name || '数据点',
                 data: c.scatter_points, symbolSize: 11,
                 itemStyle: { color: '#2563eb', opacity: 0.75 } }],
    }
  }
  if (type === 'radar') {
    const maxOf = Math.max(1, ...series.flatMap(s => (s.data || []).map(v => Number(v) || 0)))
    const rendered = series.slice(0, 6)
    return {
      ...base,
      tooltip: { ...base.tooltip, trigger: 'item' },
      legend: { show: rendered.length > 1, top: 2, right: 4, icon: 'roundRect', itemWidth: 10, itemHeight: 8,
                textStyle: { color: t.axis, fontSize: 11 } },
      radar: {
        indicator: labels.map(l => ({ name: String(l), max: maxOf * 1.1 })),
        radius: '62%', center: ['50%', '54%'],
        axisName: { color: t.axis, fontSize: 11 },
        splitLine: { lineStyle: { color: t.radarSplit } },
        splitArea: { areaStyle: { color: t.radarArea } },
      },
      series: [{ type: 'radar', data: rendered.map((s, i) => ({
        name: s.name, value: (s.data || []).map(v => Number(v) || 0),
        itemStyle: { color: PALETTE[i % PALETTE.length] },
        areaStyle: { opacity: 0.12 }, lineStyle: { width: 2 },
      })) }],
    }
  }
  if (type === 'dual') {
    const names = series.map(s => s.name)
    return {
      ...base,
      legend: { top: 2, right: 4, icon: 'roundRect', itemWidth: 10, itemHeight: 8,
                textStyle: { color: t.axis, fontSize: 11 } },
      tooltip: { ...base.tooltip, valueFormatter: thousands },
      grid: { left: 12, right: 18, top: 44, bottom: hasZoom ? 76 : 42, containLabel: true },
      xAxis: {
        type: 'category', data: labels, name: c.x_name || '', nameLocation: 'middle',
        nameGap: hasZoom ? 46 : 30, nameTextStyle: { color: t.axisSoft, fontSize: 11 },
        axisLabel: { color: t.axis, fontSize: 11, interval: 'auto', hideOverlap: true },
        axisLine: { lineStyle: { color: t.line } }, axisTick: { show: false },
      },
      yAxis: [
        { type: 'value', name: names[0] || '', nameTextStyle: { color: t.axisSoft, fontSize: 11 },
          axisLabel: { color: t.axisSoft, fontSize: 11, formatter: v => compact(v) },
          splitLine: { lineStyle: { color: t.split } } },
        { type: 'value', name: names[1] || '', nameTextStyle: { color: t.axisSoft, fontSize: 11 },
          axisLabel: { color: t.axisSoft, fontSize: 11, formatter: v => compact(v) },
          splitLine: { show: false } },
      ],
      dataZoom: hasZoom ? [{ type: 'inside', start: 0, end: 100 }, { type: 'slider', height: 16, bottom: 6, showDetail: false }] : [],
      series: series.map((s, si) => ({
        name: s.name, type: si === 0 ? 'bar' : 'line', yAxisIndex: si === 0 ? 0 : 1,
        data: s.data, smooth: true, barMaxWidth: 48,
        itemStyle: { borderRadius: si === 0 ? [4, 4, 0, 0] : 0 },
        symbolSize: 6, lineStyle: { width: 2 },
      })),
    }
  }
  if (type === 'pie') {
    const name = series[0]?.name || '数值'
    // 饼图按占比降序排：扇区顺序跟着月份/编码走的话，大小没有规律，
    // 读者扫一眼看不出「谁占大头」
    const pie = pieItems(labels, series[0])
    const items = pie.items
    return {
      ...base,
      color: PALETTE,
      // 饼图不显示图例：外圈标签已经写了名称+百分比，再来一行图例是重复信息
      legend: { show: false },
      title: {
        text: compact(total), subtext: '合计' + (c.unit ? `（${c.unit}）` : ''),
        left: 'center', top: big ? '40%' : '38%',
        textStyle: { fontSize: big ? 20 : 16, fontWeight: 600, color: t.title },
        subtextStyle: { fontSize: 11, color: t.axisSoft },
      },
      tooltip: { ...base.tooltip, trigger: 'item', formatter: p =>
        `${p.name}<br/>${name}：${thousands(p.value)}${c.unit === '%' ? '%' : ''}（${p.percent.toFixed(1)}%）` },
      series: [{
        name, type: 'pie', radius: big ? ['46%', '72%'] : ['42%', '70%'],
        center: ['50%', '48%'], selectedMode: 'single',
        select: { itemStyle: { borderColor: t.selectBorder, borderWidth: 3 } },
        itemStyle: { borderColor: t.pieBorder, borderWidth: 2, borderRadius: 3 },
        // 合并项一律灰：它是「其余若干项之和」，不是同一维度的取值，
        // 给它一个彩色会让人以为图上多了个类别
        label: { formatter: p => `${p.name}  ${p.percent.toFixed(1)}%`,
                 fontSize: 11, color: t.label },
        labelLine: { length: 8, length2: 8, lineStyle: { color: t.labelLine } },
        data: items.map(d => (d.merged ? { ...d, itemStyle: { color: t.mutedSolid } } : d)),
      }],
    }
  }
  return {
    ...base,
    xAxis: {
      type: 'category', data: labels, name: c.x_name || '', nameLocation: 'middle',
      nameGap: hasZoom ? 46 : 30, nameTextStyle: { color: t.axisSoft, fontSize: 11 },
      axisLabel: { color: t.axis, fontSize: 11, interval: 'auto', hideOverlap: true },
      axisLine: { lineStyle: { color: t.line } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value', name: yName, nameTextStyle: { color: t.axisSoft, fontSize: 11 },
      // 折线/趋势图不钉死在 0 上：销售额 1200~1500 的波动不该被压成一条平线
      scale: type === 'line',
      axisLabel: { color: t.axisSoft, fontSize: 11, formatter: v => ratio ? Math.round(v * 1000) / 10 + '%' : compact(v) },
      splitLine: { lineStyle: { color: t.split } },
    },
    dataZoom: hasZoom ? [
      { type: 'inside', start: 0, end: 100 },
      // 悬浮滑块：细长、无边框、末端是两个小白手柄。
      // 默认的 14px 蓝把手 + 灰边框在浅色卡片里像贴了块胶布，压得住整张图的清爽。
      { type: 'slider', height: 16, bottom: 6, borderColor: 'transparent',
        backgroundColor: t.zoomBg, fillerColor: t.zoomFiller,
        handleSize: 12, showDetail: false, brushSelect: false,
        handleStyle: { color: t.zoomHandleBg, borderColor: t.zoomHandleBorder, borderWidth: 1,
                       shadowBlur: 3, shadowColor: 'rgba(37,99,235,.25)' },
        dataBackground: { lineStyle: { color: t.zoomLine }, areaStyle: { color: t.zoomArea } },
        selectedDataBackground: { lineStyle: { color: t.zoomSelLine },
                                  areaStyle: { color: t.zoomSelArea } },
        textStyle: { color: t.axisSoft, fontSize: 9 } },
    ] : [],
    series: series.map((s, si) => ({
      name: s.name, type, data: s.data, barCategoryGap: '35%',
      // 折线的数值标签是画在折点上的：关掉折点，标签跟着一起没（12 个月以上
      // 默认藏折点是为了线条干净，但线尾标签需要它，必须开回来）
      barMaxWidth: 96, smooth: type === 'line',
      showSymbol: plan === 'end' || labels.length < 20,
      symbolSize: plan === 'end' ? 4 : 6, lineStyle: { width: 2 },
      itemStyle: { borderRadius: type === 'bar' ? [4, 4, 0, 0] : 0 },
      // 面积填充只给单系列：4 条线各铺一层，下半张图就成调色盘了
      areaStyle: type === 'line' && !multi ? { opacity: 0.08 } : undefined,
      label: labelConf(ratio, PALETTE[si % PALETTE.length], peakIdx[si], plan, labels.length),
      // all 模式标签会打架，交给 echarts 隐藏压不下的那几个，而不是硬挤成一团黑点。
      // end / peak 模式每个系列只有一两个标签，藏掉就等于丢读数，所以放开；
      // 靠白色描边保证压在一起也能读
      labelLayout: { hideOverlap: plan === 'all' },
      // 下钻选中态：选中项描边加粗，其余照常显示（不用 highlight，
      // 那会把整张图的坐标轴和其余柱子一起压暗，像蒙了层灰）
      selectedMode: 'single',
      select: { itemStyle: { color: t.selectBorder, borderColor: t.selectBorder, borderWidth: 1 },
                lineStyle: { width: 3 } },
    })),
  }
}

// ---------- 导出 PNG：带标题、口径与数据来源 ----------
function stamp() {
  const d = new Date()
  const p = n => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`
}

// 屏幕上那张图的实例：放大弹窗开着时以弹窗为准（用户看的就是它）
function activeChart() { return zoom.value && bigChart ? bigChart : smallChart }

// 还原屏幕状态：图型、缩放区间、被点掉的系列。
// 缩放区间从实例里读百分比（inside / slider 两种缩放都会写进 dataZoom），
// 再换算成下标切数据 —— 这样折线「线尾标签」也落在截断后的最后一个点上。
function exportView() {
  const c = props.chart
  const labels = c.labels || []
  const n = labels.length
  let from = 0, to = n - 1
  const src = activeChart()
  if (src && n > 1) {
    try {
      const dz = (src.getOption().dataZoom || [])[0]
      if (dz) {
        const s = Number(dz.start ?? 0), e = Number(dz.end ?? 100)
        if (s > 0.5 || e < 99.5) {
          const f = Math.max(0, Math.floor(n * s / 100))
          const t = Math.min(n - 1, Math.ceil(n * e / 100) - 1)
          if (t - f >= 1) { from = f; to = t }
        }
      }
    } catch { /* 拿不到缩放状态就按全量导出，不至于导不出来 */ }
  }
  const sliced = from > 0 || to < n - 1
  const all = c.series || []
  const hidden = Object.keys(legendSel).filter(k => legendSel[k] === false)
  return {
    labels: sliced ? labels.slice(from, to + 1) : labels,
    series: all.map(s => (sliced ? { ...s, data: (s.data || []).slice(from, to + 1) } : s)),
    // 交给 legend.selected 而不是把系列删掉：删掉会让剩下的系列重新分配颜色，
    // 导出的线色跟屏幕对不上
    selected: hidden.length && hidden.length < all.length ? { ...legendSel } : null,
    range: sliced ? [labels[from], labels[to]] : null,
    hidden: hidden.length && hidden.length < all.length ? hidden : [],
  }
}

// 导出用的 option：在画布顶部留出标题区，底部加水印来源。
// 导出图会插进论文 / PPT，标题被裁掉半句比多占一行难看得多。
// 这里的做法：先用 canvas 量出真实宽度，19px 放不下就降字号（最低 15px），
// 15px 还放不下才折成两行，第二行末尾省略号。
const TITLE_FONT = '"Microsoft YaHei","PingFang SC","Hiragino Sans GB",sans-serif'
let _measureCtx = null
function measureText(text, fs, weight = 600) {
  if (!_measureCtx) _measureCtx = document.createElement('canvas').getContext('2d')
  _measureCtx.font = `${weight} ${fs}px ${TITLE_FONT}`
  return _measureCtx.measureText(text).width
}
function wrapTitle(text, maxW, fs, maxLines = 2) {
  const lines = []
  let cur = ''
  for (const ch of text) {
    if (cur && measureText(cur + ch, fs) > maxW) {
      lines.push(cur)
      cur = ch
      if (lines.length === maxLines - 1) break       // 最后一行剩下的全给出去，再截断
    } else {
      cur += ch
    }
  }
  if (lines.length < maxLines && cur) lines.push(cur)
  else if (cur) {
    // 第二行还放不下：逐字回退到能放下为止，补省略号
    let tail = cur
    while (tail.length > 1 && measureText(tail + '…', fs) > maxW) tail = tail.slice(0, -1)
    lines.push(tail + '…')
  }
  return lines
}

function exportOption(view, size = null) {
  const c = props.chart
  const o = option(false, view)
  const multi = (view?.series || c.series || []).length > 1
  const meta = []
  // 截了区间、藏了系列就必须在图头写清楚：看图的人手里只有这张 png，
  // 不写的话他没法判断这到底是全量还是其中一段
  if (view?.range) meta.push(`区间 ${view.range[0]} ~ ${view.range[1]}`)
  if (c.y_name) meta.push(c.y_name + (c.unit ? `（${c.unit}）` : ''))
  if (c.pivot_by) meta.push('按' + c.pivot_by + '分系列')
  if (view?.hidden?.length) meta.push('已隐藏 ' + view.hidden.join('、'))
  if (localType.value === 'pie') {
    if ((c.series || []).length > 1) meta.push(`饼图仅含「${c.series[0].name}」`)
    const pie = pieItems(view?.labels || c.labels || [],
                         (view?.series || c.series || [])[0])
    if (pie.rest) meta.push(`已合并为前 ${PIE_TOP - 1} 项 + ${MERGED_PREFIX}${pie.rest} 项`)
  }
  if (!view?.range && c.total) meta.push(`共 ${c.total} 行`)
  // 量级差距大的提示也要进图头：这张图被单独拷进 PPT 时，
  // 屏幕上那句「几乎看不出变化」就不在身边了
  if (scaleHint.value) meta.push('注意：量级差异大，小量纲系列在图上几乎不可见')

  o.animation = false
  o.series = (o.series || []).map(s => ({ ...s, animation: false }))
  if (view?.selected && o.legend && o.legend.show !== false) {
    o.legend = { ...o.legend, selected: { ...(o.legend.selected || {}), ...view.selected } }
  }
  const head = []
  const canvasW = size?.w || 1240
  const maxTitleW = canvasW - 60          // 左右各留 26 的边距，再留点富余
  const titleText = c.title || '查询结果图表'
  let titleFs = 19
  while (titleFs > 15 && measureText(titleText, titleFs) > maxTitleW) titleFs -= 1
  const titleLines = measureText(titleText, titleFs) > maxTitleW
    ? wrapTitle(titleText, maxTitleW, titleFs)
    : [titleText]

  let cursorY = 18
  for (const line of titleLines) {
    head.push({ type: 'text', left: 26, top: cursorY, silent: true, z: 100,
      style: { text: line, fontSize: titleFs, fontWeight: 600, fill: '#1a4d73' } })
    cursorY += Math.round(titleFs * 1.35)
  }
  const subTop = cursorY + 4
  head.push({ type: 'text', left: 26, top: subTop, silent: true, z: 100,
    style: { text: meta.join('　·　'), fontSize: 12, fill: '#9ca3af' } })
  head.push({ type: 'text', right: 28, bottom: 10, silent: true, z: 100,
    style: { text: `企业数据智能查询系统　·　${stamp()}`, fontSize: 11, fill: '#c9ced6' } })
  o.graphic = head
  // 标题折成两行后要把图往下让，否则第一行会被图例压住
  const headBottom = subTop + 16

  if (o.title) {   // 饼图：中心合计往下让，别跟图头撞
    o.title = { ...o.title, top: titleLines.length > 1 ? '58%' : '53%' }
    o.series[0] = { ...o.series[0], center: ['50%', titleLines.length > 1 ? '59%' : '55%'] }
    return o
  }
  o.grid = { ...(o.grid || {}), top: Math.max(multi ? 100 : 86, headBottom + (multi ? 12 : 0)), bottom: 54 }
  if (o.legend && o.legend.show !== false) {
    o.legend = { ...o.legend, top: Math.max(70, headBottom - 2) }
  }
  // 导出的图不带缩放条：它只服务于屏幕上的浏览，且区间已经落进数据里了
  o.dataZoom = []
  o.xAxis = { ...o.xAxis, nameGap: 26 }
  // 图头副标题已经写了「指标（单位）」，y 轴再挂一遍就成了两行一样的灰字
  o.yAxis = { ...o.yAxis, name: '' }
  // 柱子宽度按可用宽度和类别数反推：固定 120 在 1600 宽、20 个类别时会连成一片，
  // 在 700 宽、3 个类别时又细得像针
  const nCat = Math.max(1, (view?.labels || c.labels || []).length)
  const avail = Math.max(320, (size?.w || 1240) - 220)
  const barW = Math.min(120, Math.max(34, Math.round(avail / nCat * 0.55)))
  o.series = o.series.map(s => (s.type === 'bar'
    ? { ...s, barMaxWidth: barW, barCategoryGap: '30%' } : s))
  return o
}

// ---------- 导出：PNG（位图）/ SVG（矢量）----------
// 两种格式走同一个 exportOption(view)，只换渲染器，保证「导出的那张」
// 与屏幕上看到的图型、区间、隐藏系列完全一致。

// 画布尺寸跟着类别数走：3 个类别的图铺在 1240 宽上，柱子之间空得能跑马，
// 插进 PPT 还占掉一整页；20 多个类别硬塞进 1240，标签又糊成一团。
// 导出的图是要进文档的，尺寸该由内容决定，而不是固定一个「差不多」的值。
function exportSize(view) {
  const n = Math.max(1, (view?.labels || props.chart?.labels || []).length)
  if (localType.value === 'pie') {
    const w = n <= 8 ? 760 : 820        // 饼图要方一点，宽了只会多出两边白边
    return { w, h: Math.round(w * 0.82) }
  }
  const w = Math.min(1600, Math.max(700, Math.round(520 + n * 64)))
  // 类别少的时候图本身不需要那么高，留白比图还多
  const h = n <= 4 ? 560 : 700
  return { w, h }
}

// SVG 里不带字体信息时，插进 PPT / Word 会落到默认衬线体，中文还会变宋体。
// 显式指定一套「有中文黑体就优先用」的字体栈。
const SVG_FONT = "'Microsoft YaHei','PingFang SC','Hiragino Sans GB','Source Han Sans SC','Noto Sans CJK SC',sans-serif"

// 在离屏容器里按指定渲染器重绘一次，回调拿到实例后立刻销毁。
// 不复用屏幕上的实例：那张图被缩放条和尺寸改过，导出的应该是干净的定稿。
function renderExport(view, renderer, fn) {
  const { w, h } = exportSize(view)
  const host = document.createElement('div')
  host.style.cssText = `position:fixed;left:-99999px;top:0;width:${w}px;height:${h}px;`
  document.body.appendChild(host)
  let inst = null
  try {
    inst = echarts.init(host, null, { renderer, width: w, height: h })
    inst.setOption(exportOption(view, { w, h }), true)
    return fn(inst)
  } finally {
    inst?.dispose()
    host.remove()
  }
}

// SVG 渲染器只画图形，底色、字体得自己补：
// 白底靠一个 100% 的 <rect>（浏览器与 Office 都认），字体用带 !important 的
// 样式表盖掉 echarts 写在 text 上的 font 简写（普通内联样式会被它覆盖）。
function decorateSvg(raw) {
  const decl = '<?xml version="1.0" encoding="UTF-8"?>\n'
  const style = `<style type="text/css">text{font-family:${SVG_FONT} !important}</style>`
  const bg = `<rect width="100%" height="100%" fill="#ffffff"/>`
  const body = raw.replace(/font-family:sans-serif/g, `font-family:${SVG_FONT}`)
  const m = body.match(/<svg[^>]*>/)
  if (!m) return decl + body
  const end = m.index + m[0].length
  return decl + body.slice(0, end) + style + bg + body.slice(end)
}

function fileName(ext) {
  return `${(props.chart?.title || 'chart').replace(/[\\/:*?"<>|]/g, '_')}_${stamp()}.${ext}`
}

function saveBlob(blob, name) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = name
  a.click()
  // 立刻 revoke 会让 Safari 有时拿不到文件；给它留几秒
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}

// svg：矢量，插进 PPT / 论文放大到两倍也不糊（答辩投影仪、A4 排版都用得上）
function downloadSvg(view) {
  const svg = renderExport(view, 'svg', inst => decorateSvg(inst.renderToSVGString({ useViewBox: true })))
  if (!svg || !/<(path|rect|text|circle)/.test(svg)) throw new Error('empty svg')
  saveBlob(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }), fileName('svg'))
  ElMessage.success(view.range ? `已导出 ${view.range[0]} ~ ${view.range[1]} 的 SVG` : '已导出 SVG（矢量）')
}

function downloadPng(view) {
  const url = renderExport(view, 'canvas', inst =>
    inst.getDataURL({ type: 'png', pixelRatio: 2, backgroundColor: '#fff' }))
  const a = document.createElement('a')
  a.href = url
  a.download = fileName('png')
  a.click()
  ElMessage.success(view.range
    ? `已导出 ${view.range[0]} ~ ${view.range[1]} 的区间`
    : '已导出 PNG（2 倍图）')
}

function download(kind = 'png') {
  let view = null
  try {
    view = exportView()
    if (kind === 'svg') downloadSvg(view)
    else downloadPng(view)
  } catch (e) {
    ElMessage.error(kind === 'svg' ? '导出 SVG 失败，可先用 PNG' : '导出图片失败，请稍后重试')
  }
}

// ---------- 点图元下钻 ----------
function sameVal(a, b) {
  if (a === b) return true
  if (a === null || a === undefined || b === null || b === undefined) return false
  const sa = String(a).trim(), sb = String(b).trim()
  if (sa === sb) return true
  const na = Number(a), nb = Number(b)
  return sa !== '' && sb !== '' && Number.isFinite(na) && Number.isFinite(nb) && na === nb
}

// 图上点中的是「哪个 x、哪个系列」，父组件拿它去筛表格；
// 这里只负责把原始列名与原始取值传出去，不碰数据。
// labelOverride：饼图按占比降序排过，dataIndex 对不上原始列序，
// 只能直接传扇区名，否则下钻会筛到别的月份去。
function emitDrill(dataIndex, seriesIndex, labelOverride = null) {
  const c = props.chart
  if (!canDrill.value) return
  const label = labelOverride ?? (c.labels || [])[dataIndex]
  if (label === undefined || label === null) return
  const s = (c.series || [])[seriesIndex]
  emit('drill', {
    xCol: c.x_col,
    xName: c.x_name || c.x_col,
    xLabel: String(label),
    seriesCol: localType.value === 'pie' ? null : (c.series_col || null),
    seriesRaw: localType.value === 'pie' ? null
      : (c.series_col && s ? String(s.raw ?? s.name) : null),
    // 列名（如“品类”）不是系列名（如“电子产品”），筛选条上要说清是按哪一列筛的
    seriesName: localType.value === 'pie' ? '' : (c.pivot_by || c.series_col || s?.name || ''),
  })
}

// 饼图用 echarts 原生 click：扇区命中本身就准
// 饼图用 echarts 原生 click：扇区命中本身就准
function onChartClick(p) {
  if (localType.value !== 'pie') return
  // 合并出来的「其他 N 项」在原始结果里没有对应的单值，点它只会筛出 0 行，
  // 不如直接说清它是合并项
  if (String(p.name || '').startsWith(MERGED_PREFIX)) {
    ElMessage.info('「其他」是多项合并出来的扇区，请看柱状图或先筛选再切饼图')
    return
  }
  emitDrill(p.dataIndex, p.seriesIndex, p.name)
}

// 柱状/折线改成「点绘图区就近选中」：
// 折线只有 2px 宽、点是 6px 的小圆，让用户去戳像素点不合理；
// 点这一列的任何位置都算选中，多系列再按纵坐标找最近的那条线。
function onCanvasClick(ev, inst = smallChart, el = smallEl.value) {
  if (!canDrill.value || localType.value === 'pie') return
  const c = props.chart
  if (!inst || !el) return
  const rect = el.getBoundingClientRect()
  const x = ev.clientX - rect.left, y = ev.clientY - rect.top
  const n = (c.labels || []).length
  if (!n) return
  // 图例、标题、缩放条都在绘图区外，先挡掉，否则点图例也会筛表格
  let inside = true
  try { inside = inst.containPixel({ gridIndex: 0 }, [x, y]) } catch { /* 老版本不支持就先放行 */ }
  if (!inside) return
  let conv
  try { conv = inst.convertFromPixel({ gridIndex: 0 }, [x, y]) } catch { return }
  if (!conv || !conv.length) return
  const idx = Math.max(0, Math.min(n - 1, Math.round(conv[0])))
  let si = 0, best = Infinity
  ;(c.series || []).forEach((s, i) => {
    let p
    try { p = inst.convertToPixel({ gridIndex: 0 }, [idx, s.data?.[idx]]) } catch { return }
    if (!p) return
    const d = Math.abs(p[1] - y)
    if (d < best) { best = d; si = i }
  })
  emitDrill(idx, si)
}

// 已下钻的图元回显选中态（深色 + 描边），其余保持原样。
// 之前用 highlight/downplay，结果整张图的坐标轴和柱子被一起压暗，像蒙了层灰。
function applyHighlight(inst) {
  if (!inst) return
  inst.dispatchAction({ type: 'unselect', seriesIndex: 'all' })
  const c = props.chart, d = props.drill
  if (!d || !canDrill.value) return
  const di = (c.labels || []).findIndex(l => sameVal(l, d.xLabel))
  if (di < 0) return
  if (c.series_col && d.seriesRaw != null) {
    const si = (c.series || []).findIndex(s => sameVal(s.raw ?? s.name, d.seriesRaw))
    if (si >= 0) inst.dispatchAction({ type: 'select', seriesIndex: si, dataIndex: di })
    return
  }
  ;(c.series || []).forEach((_, si) => inst.dispatchAction({ type: 'select', seriesIndex: si, dataIndex: di }))
}

function toggleLabels() {
  labelsOn.value = !labelsOn.value
  relayout()
}

// 提示条里的「切折线」：柱子太密时的快捷出口，省得用户去右上角找图型按钮
function toLine() {
  localType.value = 'line'
  relayout()
}

// 画布高度是 style 绑定的，echarts 不会自己跟着变；
// 必须在 DOM 高度落定之后再 resize，否则图还是按旧高度画。
async function relayout() {
  await nextTick()
  smallChart?.resize()
  render()
}

function render() {
  if (!props.chart?.available) return
  if (smallChart) {
    smallChart.setOption(option(false), true)
    applyHighlight(smallChart)
  }
  if (zoom.value && bigChart) {
    bigChart.setOption(option(true), true)
    applyHighlight(bigChart)
  }
}

onMounted(async () => {
  await nextTick()
  if (smallEl.value) {
    chartWidth.value = smallEl.value.clientWidth || 1000
    smallChart = echarts.init(smallEl.value)
    smallChart.on('click', onChartClick)
    smallChart.on('legendselectchanged', p => { legendSel = p.selected || {} })
    smallEl.value.addEventListener('click', onCanvasClick)
  }
  render()
  window.addEventListener('resize', resize)
  // 深浅色切换时重绘图表，避免深色卡片里还挂着浅色坐标轴 / 白底提示框
  themeObserver = new MutationObserver(() => render())
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
})
function resize() {
  chartWidth.value = smallEl.value?.clientWidth || chartWidth.value
  smallChart?.resize(); bigChart?.resize()
}
onBeforeUnmount(() => {
  window.removeEventListener('resize', resize)
  themeObserver?.disconnect(); themeObserver = null
  smallEl.value?.removeEventListener('click', onCanvasClick)
  smallChart?.dispose(); bigChart?.dispose()
})
watch(() => props.chart, async () => {
  localType.value = props.chart?.type || 'bar'
  labelsOn.value = defaultLabelsOn(props.chart)
  legendSel = {}   // 换了一张图，上一张的图例隐藏状态不能带过来
  await nextTick()
  relayout()
})
watch(() => props.drill, () => { applyHighlight(smallChart); applyHighlight(bigChart) })
// 开关数值标签会让画布变高，echarts 不会自动跟随容器，得手动 resize 一次
watch(smallHeight, async () => { await nextTick(); smallChart?.resize() })
// 画布宽度变了，每根柱能分到的像素就变了，标签策略（逐点 / 只标最高）可能跟着切
watch(chartWidth, () => { nextTick().then(() => render()) })
watch(zoom, async v => {
  if (v) {
    await nextTick()
    if (bigEl.value) {
      bigChart?.dispose()
      bigChart = echarts.init(bigEl.value)
      bigChart.on('click', onChartClick)
      bigChart.on('legendselectchanged', p => { legendSel = p.selected || {} })
      bigEl.value.addEventListener('click', ev => onCanvasClick(ev, bigChart, bigEl.value))
      bigChart.setOption(option(true), true)
      applyHighlight(bigChart)
    }
  }
})
</script>

<style scoped>
.chart-card { margin-top: 12px; border: 1px solid #e5e7eb; border-radius: 10px; padding: 12px 14px; background: #fff; }
.chart-head { display: flex; align-items: center; justify-content: space-between; gap: 10px; flex-wrap: wrap; margin-bottom: 4px; }
/* 13px 的卡片标题在 BI 界面里偏小，和下方 11px 的轴标签拉不开层级 */
.chart-title { font-size: 14px; font-weight: 600; color: #1a4d73; }
/* 透视出来的图要说明“按什么分的系列”，否则读者不知道 4 条线是什么 */
.chart-sub { margin-left: 8px; font-size: 11px; font-weight: 400; color: #9ca3af; }
.chart-actions { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
/* 导出按钮带个小三角，暗示「点了会展开，不是直接下载」 */
.caret { margin-left: 4px; font-size: 10px; color: #9ca3af; }
.chart-small { width: 100%; height: 340px; transition: height .2s; }
.chart-big { width: 100%; height: 68vh; }
.chart-note { font-size: 11px; color: #b45309; background: #fffbeb; border: 1px solid #fde68a;
              border-radius: 6px; padding: 4px 8px; margin-top: 2px; }
/* 提示条里的「切折线」：看起来像链接，点一下真的会换图型 */
.tip-link { color: #2563eb; cursor: pointer; text-decoration: underline; text-underline-offset: 2px; }
.tip-link:hover { color: #1d4ed8; }
.chart-tip { font-size: 11px; color: #9ca3af; text-align: center; margin-top: 4px; }
/* 标签被降级时的说明：不能和普通提示一个灰度，否则用户以为是废话 */
.tip-warn { color: #b45309; }
/* 深色模式：卡片底色与标题跟随主题，导出仍是浅色底 */
:global(html[data-theme="dark"] .chart-card) { background: #111a2e; border-color: #243049; }
:global(html[data-theme="dark"] .chart-title) { color: #bfdbfe; }
:global(html[data-theme="dark"] .chart-sub),
:global(html[data-theme="dark"] .chart-tip),
:global(html[data-theme="dark"] .caret) { color: #8fa3bd; }
:global(html[data-theme="dark"] .chart-note) { background: #2a2312; border-color: #5c4a1a; color: #fbbf24; }
</style>
