<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'

const props = defineProps({
  chartData: { type: Object, default: null },
  overview: { type: Object, default: null },
  theme: { type: String, default: 'light' },
  rightAxisMode: { type: String, default: 'pnl' }, // 'pnl' | 'return'
  showCapital: { type: Boolean, default: true },
  height: { type: Number, default: 400 }
})

const chartEl = ref(null)
let chartInstance = null

const fmtMoney = (val) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '--'
  return `¥${Number(val).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

const fmtSignedMoney = (val) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '--'
  const num = Number(val)
  const prefix = num > 0 ? '+' : ''
  return `${prefix}${fmtMoney(num)}`
}

const fmtAxisMoney = (val) => {
  const num = Number(val || 0)
  const abs = Math.abs(num)
  if (abs >= 10000) return `¥${(num / 10000).toFixed(1)}万`
  return `¥${Math.round(num)}`
}

const endMarketValue = computed(() => {
  if (props.overview?.market_value !== undefined) return props.overview.market_value
  const arr = props.chartData?.market_value_series || []
  return arr.length ? arr[arr.length - 1] : null
})

const endPnl = computed(() => {
  if (props.overview?.total_pnl !== undefined) return props.overview.total_pnl
  const arr = props.chartData?.cum_pnl_series || []
  return arr.length ? arr[arr.length - 1] : null
})

const endReturnRate = computed(() => {
  if (props.overview?.return_rate !== undefined) return props.overview.return_rate
  const arr = props.chartData?.return_rate_series || []
  return arr.length ? arr[arr.length - 1] : null
})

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

  const {
    dates = [],
    market_value_series = [],
    capital_series = [],
    cum_pnl_series = [],
    return_rate_series = [],
    daily_flows = {}
  } = props.chartData

  const isReturnMode = props.rightAxisMode === 'return'
  const rightSeriesName = isReturnMode ? '区间累计收益率' : '区间累计盈亏'
  const rightSeriesData = isReturnMode ? return_rate_series : cum_pnl_series
  const rightColor = isReturnMode ? '#a855f7' : '#f59e0b'

  const series = [
    {
      name: '持仓市值',
      type: 'line',
      yAxisIndex: 0,
      data: market_value_series,
      smooth: false,
      showSymbol: false,
      lineStyle: {
        width: 2.2,
        color: isDark ? '#60a5fa' : '#2563eb'
      },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: isDark ? 'rgba(96, 165, 250, 0.18)' : 'rgba(37, 99, 235, 0.14)' },
          { offset: 1, color: isDark ? 'rgba(96, 165, 250, 0.01)' : 'rgba(37, 99, 235, 0.01)' }
        ])
      },
      z: 3
    }
  ]

  const legendData = ['持仓市值']

  if (props.showCapital) {
    series.push({
      name: '净投入基准',
      type: 'line',
      yAxisIndex: 0,
      data: capital_series,
      smooth: false,
      showSymbol: false,
      lineStyle: {
        width: 1.6,
        type: 'dashed',
        color: isDark ? 'rgba(148, 163, 184, 0.78)' : 'rgba(100, 116, 139, 0.72)'
      },
      z: 2
    })
    legendData.push('净投入基准')
  }

  series.push({
    name: rightSeriesName,
    type: 'line',
    yAxisIndex: 1,
    data: rightSeriesData,
    smooth: false,
    showSymbol: false,
    lineStyle: {
      width: 2,
      color: rightColor
    },
    markLine: {
      silent: true,
      symbol: 'none',
      lineStyle: {
        color: isDark ? 'rgba(255,255,255,0.22)' : 'rgba(0,0,0,0.2)',
        type: 'dotted'
      },
      label: { show: false },
      data: [{ yAxis: 0 }]
    },
    z: 4
  })
  legendData.push(rightSeriesName)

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
        const mvVal = market_value_series[idx]
        const capVal = capital_series[idx]
        const pnlVal = cum_pnl_series[idx]
        const retVal = return_rate_series[idx]
        const pnlColor = Number(pnlVal) >= 0 ? '#ef4444' : '#10b981'

        const lines = [`<div style="font-weight:600;margin-bottom:4px">${dateStr}</div>`]
        lines.push(`<div>持仓市值：<b>${fmtMoney(mvVal)}</b></div>`)
        if (props.showCapital) {
          lines.push(`<div>净投入基准：<b>${fmtMoney(capVal)}</b></div>`)
        }
        lines.push(
          `<div>区间累计盈亏：<b style="color:${pnlColor}">${fmtSignedMoney(pnlVal)}</b></div>`
        )
        lines.push(
          `<div>区间累计收益率：<b style="color:${pnlColor}">${Number(retVal) > 0 ? '+' : ''}${Number(retVal).toFixed(2)}%</b></div>`
        )

        const flow = daily_flows?.[dateStr]
        if (flow) {
          lines.push('<div style="margin-top:6px;padding-top:4px;border-top:1px solid rgba(128,128,128,0.2)">')
          if (flow.inflow_count > 0) {
            lines.push(`<div>当日投入 (${flow.inflow_count}笔)：<b>${fmtMoney(flow.inflow)}</b></div>`)
          }
          if (flow.outflow_count > 0) {
            lines.push(`<div>当日流出 (${flow.outflow_count}笔)：<b>${fmtMoney(flow.outflow)}</b></div>`)
          }
          if (flow.dividend_count > 0) {
            lines.push(`<div>当日分红 (${flow.dividend_count}次)：<b>${fmtMoney(flow.dividend)}</b></div>`)
          }
          lines.push('</div>')
        }
        return lines.join('')
      }
    },
    legend: {
      top: 0,
      textStyle: { color: textColor, fontSize: 12 },
      data: legendData
    },
    grid: {
      top: 42,
      left: 68,
      right: 68,
      bottom: 62
    },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: false,
      axisLabel: { color: mutedColor, fontSize: 11 },
      axisLine: { lineStyle: { color: gridLine } }
    },
    yAxis: [
      {
        type: 'value',
        scale: true,
        axisLabel: { color: mutedColor, fontSize: 11, formatter: fmtAxisMoney },
        splitLine: { lineStyle: { color: gridLine } }
      },
      {
        type: 'value',
        scale: true,
        position: 'right',
        axisLabel: {
          color: mutedColor,
          fontSize: 11,
          formatter: (v) => (isReturnMode ? `${Number(v).toFixed(1)}%` : fmtAxisMoney(v))
        },
        splitLine: { show: false }
      }
    ],
    dataZoom: [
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
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
})

watch(
  () => [props.chartData, props.theme, props.rightAxisMode, props.showCapital],
  async () => {
    await nextTick()
    renderChart()
  },
  { deep: true }
)
</script>

<template>
  <div class="portfolio-ledger-chart-wrap">
    <div v-if="chartData" class="chart-mini-meta">
      <span>覆盖基金 <b>{{ chartData.fund_count }}</b> 只</span>
      <span>期初市值 <b>{{ fmtMoney(chartData.start_market_value) }}</b></span>
      <span>期末市值 <b>{{ fmtMoney(endMarketValue) }}</b></span>
      <span :class="(endPnl || 0) >= 0 ? 'pos' : 'neg'">
        区间盈亏 <b>{{ fmtSignedMoney(endPnl) }}</b>
      </span>
      <span v-if="endReturnRate !== null && endReturnRate !== undefined" :class="Number(endReturnRate) >= 0 ? 'pos' : 'neg'">
        收益率 <b>{{ Number(endReturnRate) > 0 ? '+' : '' }}{{ Number(endReturnRate).toFixed(2) }}%</b>
      </span>
    </div>
    <div ref="chartEl" class="portfolio-ledger-chart-canvas" :style="{ height: `${height}px` }"></div>
  </div>
</template>

<style scoped>
.portfolio-ledger-chart-wrap {
  width: 100%;
}
.portfolio-ledger-chart-canvas {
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
.pos {
  color: var(--danger);
}
.neg {
  color: var(--success);
}
</style>
