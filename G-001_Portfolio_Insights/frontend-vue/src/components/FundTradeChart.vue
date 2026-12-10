<script setup>
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({
  chartData: { type: Object, default: null },
  theme: { type: String, default: 'light' },
  compact: { type: Boolean, default: false },
  showShares: { type: Boolean, default: false },
  height: { type: Number, default: 380 },
  holdingSummary: { type: Object, default: null }
})

const chartEl = ref(null)
let chartInstance = null
let resizeObserver = null

const fmtMoney = (val) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '--'
  return `¥${Number(val).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

const fmtShortMoney = (val) => {
  const num = Number(val || 0)
  if (num >= 10000) return `${(num / 10000).toFixed(2)}万`
  return `${Math.round(num)}`
}

const buildScatterData = (items, catLabel) => (items || []).map((it) => ({
  value: [it.date, it.nav],
  meta: { ...it, catLabel }
}))

const renderChart = () => {
  if (!chartEl.value || !props.chartData) return
  if (!chartInstance) {
    chartInstance = echarts.init(chartEl.value)
  }

  const isDark = props.theme === 'dark'
  const textColor = isDark ? '#e5eaf3' : '#1f2d3d'
  const mutedColor = isDark ? '#8792a4' : '#6b7280'
  const gridLine = isDark ? 'rgba(255,255,255,0.08)' : 'rgba(0,0,0,0.06)'
  const tooltipBg = isDark ? '#1b222c' : '#ffffff'
  const tooltipBorder = isDark ? '#2c3440' : '#dcdfe6'

  const { dates = [], nav_series = [], cum_shares_series = [], events = {} } = props.chartData
  const dateEventMap = new Map()
  const addToMap = (list, label, color) => {
    for (const ev of list || []) {
      if (!dateEventMap.has(ev.date)) dateEventMap.set(ev.date, [])
      dateEventMap.get(ev.date).push({ ...ev, label, color })
    }
  }
  addToMap(events.dca, '定投', '#409eff')
  addToMap(events.purchase, '申购', '#f59e0b')
  addToMap(events.transfer_in, '转入', '#a855f7')
  addToMap(events.redeem, '赎回', '#ef4444')
  addToMap(events.transfer_out, '转出', '#f43f5e')
  addToMap(events.dividend, '分红', '#10b981')

  const showLabels = !props.compact || ((events.purchase?.length || 0) + (events.transfer_in?.length || 0) + (events.redeem?.length || 0) + (events.transfer_out?.length || 0) + (events.dividend?.length || 0) <= 12)

  const series = [
    {
      name: '单位净值',
      type: 'line',
      data: nav_series,
      smooth: false,
      showSymbol: false,
      lineStyle: {
        width: props.compact ? 1.8 : 2.2,
        color: isDark ? '#60a5fa' : '#2563eb'
      },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: isDark ? 'rgba(96, 165, 250, 0.18)' : 'rgba(37, 99, 235, 0.14)' },
          { offset: 1, color: isDark ? 'rgba(96, 165, 250, 0.01)' : 'rgba(37, 99, 235, 0.01)' }
        ])
      },
      z: 2
    }
  ]

  if (props.showShares && !props.compact) {
    series.push({
      name: '持仓份额',
      type: 'line',
      yAxisIndex: 1,
      data: cum_shares_series,
      smooth: false,
      showSymbol: false,
      lineStyle: {
        width: 1.4,
        type: 'dashed',
        color: isDark ? 'rgba(148, 163, 184, 0.65)' : 'rgba(100, 116, 139, 0.55)'
      },
      z: 1
    })
  }

  // 定投：基础层，小而克制的半透明圆点
  series.push({
    name: '定投',
    type: 'scatter',
    data: buildScatterData(events.dca, '定投'),
    symbol: 'circle',
    symbolSize: props.compact ? 5 : 7,
    itemStyle: {
      color: 'rgba(64, 158, 255, 0.55)',
      borderColor: isDark ? 'rgba(147, 197, 253, 0.7)' : 'rgba(37, 99, 235, 0.65)',
      borderWidth: 1
    },
    z: 4
  })

  // 申购：凸显（大号琥珀色正三角 + 白色描边）
  series.push({
    name: '申购',
    type: 'scatter',
    data: buildScatterData(events.purchase, '申购'),
    symbol: 'triangle',
    symbolSize: props.compact ? 12 : 16,
    itemStyle: {
      color: '#f59e0b',
      borderColor: '#ffffff',
      borderWidth: 2,
      shadowBlur: 6,
      shadowColor: 'rgba(245, 158, 11, 0.45)'
    },
    label: {
      show: showLabels,
      position: 'top',
      distance: 4,
      formatter: (p) => `申购 ¥${fmtShortMoney(p.data?.meta?.amount)}`,
      fontSize: 10,
      fontWeight: 600,
      color: isDark ? '#fbbf24' : '#b45309',
      backgroundColor: isDark ? 'rgba(27,34,44,0.85)' : 'rgba(255,255,255,0.88)',
      padding: [2, 4],
      borderRadius: 3
    },
    z: 8
  })

  // 转入：大号紫色正三角 + 白色描边
  series.push({
    name: '转入',
    type: 'scatter',
    data: buildScatterData(events.transfer_in, '转入'),
    symbol: 'triangle',
    symbolSize: props.compact ? 12 : 16,
    itemStyle: {
      color: '#a855f7',
      borderColor: '#ffffff',
      borderWidth: 2,
      shadowBlur: 6,
      shadowColor: 'rgba(168, 85, 247, 0.45)'
    },
    label: {
      show: showLabels,
      position: 'top',
      distance: 4,
      formatter: (p) => `转入 ¥${fmtShortMoney(p.data?.meta?.amount)}`,
      fontSize: 10,
      fontWeight: 600,
      color: isDark ? '#c084fc' : '#7e22ce',
      backgroundColor: isDark ? 'rgba(27,34,44,0.85)' : 'rgba(255,255,255,0.88)',
      padding: [2, 4],
      borderRadius: 3
    },
    z: 8
  })

  // 赎回：凸显（大号红色倒三角 + 白色描边）
  series.push({
    name: '赎回',
    type: 'scatter',
    data: buildScatterData(events.redeem, '赎回'),
    symbol: 'triangle',
    symbolRotate: 180,
    symbolSize: props.compact ? 13 : 17,
    itemStyle: {
      color: '#ef4444',
      borderColor: '#ffffff',
      borderWidth: 2,
      shadowBlur: 6,
      shadowColor: 'rgba(239, 68, 68, 0.5)'
    },
    label: {
      show: showLabels,
      position: 'bottom',
      distance: 5,
      formatter: (p) => `赎回 -¥${fmtShortMoney(p.data?.meta?.amount)}`,
      fontSize: 10,
      fontWeight: 600,
      color: isDark ? '#f87171' : '#b91c1c',
      backgroundColor: isDark ? 'rgba(27,34,44,0.85)' : 'rgba(255,255,255,0.88)',
      padding: [2, 4],
      borderRadius: 3
    },
    z: 9
  })

  // 转出：大号玫红倒三角 + 白色描边
  series.push({
    name: '转出',
    type: 'scatter',
    data: buildScatterData(events.transfer_out, '转出'),
    symbol: 'triangle',
    symbolRotate: 180,
    symbolSize: props.compact ? 12 : 16,
    itemStyle: {
      color: '#f43f5e',
      borderColor: '#ffffff',
      borderWidth: 2,
      shadowBlur: 6,
      shadowColor: 'rgba(244, 63, 94, 0.45)'
    },
    label: {
      show: showLabels,
      position: 'bottom',
      distance: 5,
      formatter: (p) => `转出 -¥${fmtShortMoney(p.data?.meta?.amount)}`,
      fontSize: 10,
      fontWeight: 600,
      color: isDark ? '#fb7185' : '#be123c',
      backgroundColor: isDark ? 'rgba(27,34,44,0.85)' : 'rgba(255,255,255,0.88)',
      padding: [2, 4],
      borderRadius: 3
    },
    z: 8
  })

  // 分红：凸显（大号翠绿菱形 + 白色描边）
  series.push({
    name: '分红',
    type: 'scatter',
    data: buildScatterData(events.dividend, '分红'),
    symbol: 'diamond',
    symbolSize: props.compact ? 12 : 15,
    itemStyle: {
      color: '#10b981',
      borderColor: '#ffffff',
      borderWidth: 2,
      shadowBlur: 6,
      shadowColor: 'rgba(16, 185, 129, 0.45)'
    },
    label: {
      show: showLabels,
      position: 'top',
      distance: 5,
      formatter: (p) => {
        const sh = Number(p.data?.meta?.shares || 0)
        return sh > 0 ? `分红 +${sh.toFixed(1)}份` : `分红 ¥${fmtShortMoney(p.data?.meta?.amount)}`
      },
      fontSize: 10,
      fontWeight: 600,
      color: isDark ? '#34d399' : '#047857',
      backgroundColor: isDark ? 'rgba(27,34,44,0.85)' : 'rgba(255,255,255,0.88)',
      padding: [2, 4],
      borderRadius: 3
    },
    z: 9
  })

  const yAxes = [
    {
      type: 'value',
      scale: true,
      axisLabel: { color: mutedColor, fontSize: 11, formatter: (v) => Number(v).toFixed(3) },
      splitLine: { lineStyle: { color: gridLine } }
    }
  ]
  if (props.showShares && !props.compact) {
    yAxes.push({
      type: 'value',
      scale: true,
      position: 'right',
      axisLabel: { color: mutedColor, fontSize: 11, formatter: (v) => `${Math.round(v)}份` },
      splitLine: { show: false }
    })
  }

  chartInstance.setOption({
    animationDuration: 250,
    tooltip: {
      trigger: 'axis',
      backgroundColor: tooltipBg,
      borderColor: tooltipBorder,
      textStyle: { color: textColor, fontSize: 12 },
      formatter: (params) => {
        if (!params || !params.length) return ''
        const dateStr = params[0].axisValue
        const idx = params[0].dataIndex
        const navVal = nav_series[idx]
        const sharesVal = cum_shares_series[idx]
        const lines = [`<div style="font-weight:600;margin-bottom:4px">${dateStr}</div>`]
        if (navVal !== null && navVal !== undefined) {
          lines.push(`<div>单位净值：<b>${Number(navVal).toFixed(4)}</b></div>`)
        }
        if (sharesVal !== undefined) {
          lines.push(`<div>当日持仓：<b>${Number(sharesVal).toFixed(2)} 份</b></div>`)
        }
        const dayEvents = dateEventMap.get(dateStr) || []
        if (dayEvents.length) {
          lines.push('<div style="margin-top:6px;padding-top:4px;border-top:1px solid rgba(128,128,128,0.2)">')
          for (const ev of dayEvents) {
            const countTag = ev.count > 1 ? ` ×${ev.count}` : ''
            const detail = ev.label === '分红' && ev.shares > 0
              ? `+${ev.shares.toFixed(2)}份 (约${fmtMoney(ev.amount)})`
              : `${fmtMoney(ev.amount)} / ${ev.shares.toFixed(2)}份`
            lines.push(
              `<div><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${ev.color};margin-right:6px"></span><b>${ev.label}${countTag}</b>：${detail}</div>`
            )
          }
          lines.push('</div>')
        }
        return lines.join('')
      }
    },
    legend: {
      top: 0,
      textStyle: { color: textColor, fontSize: 12 },
      data: props.showShares && !props.compact
        ? ['单位净值', '持仓份额', '定投', '申购', '转入', '赎回', '转出', '分红']
        : ['单位净值', '定投', '申购', '转入', '赎回', '转出', '分红']
    },
    grid: {
      top: props.compact ? 34 : 42,
      left: 54,
      right: props.showShares && !props.compact ? 62 : 20,
      bottom: props.compact ? 26 : 62
    },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisLabel: { color: mutedColor, fontSize: 11 },
      axisLine: { lineStyle: { color: gridLine } }
    },
    yAxis: yAxes,
    dataZoom: props.compact
      ? [{ type: 'inside' }]
      : [
          { type: 'inside' },
          {
            type: 'slider',
            height: 20,
            bottom: 8,
            textStyle: { color: mutedColor }
          }
        ],
    series
  }, true)
}

const handleResize = () => {
  if (chartInstance) chartInstance.resize()
}

onMounted(async () => {
  await nextTick()
  renderChart()
  window.addEventListener('resize', handleResize)
  if (typeof ResizeObserver !== 'undefined' && chartEl.value) {
    resizeObserver = new ResizeObserver(() => handleResize())
    resizeObserver.observe(chartEl.value)
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (resizeObserver) {
    resizeObserver.disconnect()
    resizeObserver = null
  }
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
})

watch(() => [props.chartData, props.theme, props.showShares, props.compact], async () => {
  await nextTick()
  renderChart()
}, { deep: true })
</script>

<template>
  <div class="fund-trade-chart-wrap">
    <div v-if="holdingSummary" class="chart-mini-meta">
      <span>持仓 <b>{{ holdingSummary.holding_shares.toFixed(2) }}</b> 份</span>
      <span>市值 <b>{{ fmtMoney(holdingSummary.market_value) }}</b></span>
      <span :class="holdingSummary.total_pnl >= 0 ? 'pos' : 'neg'">
        盈亏 <b>{{ holdingSummary.total_pnl >= 0 ? '+' : '' }}{{ fmtMoney(holdingSummary.total_pnl) }}</b>
      </span>
      <span class="muted">
        定投 {{ holdingSummary.dca_count }} / 申购 {{ holdingSummary.purchase_count }} / 赎回 {{ holdingSummary.redeem_count }} / 分红 {{ holdingSummary.dividend_count }}
      </span>
    </div>
    <div ref="chartEl" class="fund-trade-chart-canvas" :style="{ height: `${height}px` }"></div>
  </div>
</template>

<style scoped>
.fund-trade-chart-wrap {
  width: 100%;
}
.fund-trade-chart-canvas {
  width: 100%;
}
.chart-mini-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  margin-bottom: 6px;
  color: var(--text);
}
.chart-mini-meta .muted {
  color: var(--muted);
}
.pos {
  color: var(--danger);
}
.neg {
  color: var(--success);
}
</style>
