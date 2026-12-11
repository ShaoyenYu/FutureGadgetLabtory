<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { getLedgerHoldingsInsights } from '../api/client'
import { getPresetRange } from '../utils/dateRange'
import {
  formatAmount,
  formatDrawdownDays,
  formatMetric,
  formatNav,
  formatReturnPercent,
  formatReturnPercentAbs,
  getReturnClass,
  getSharpeClass,
  toDateMs
} from '../utils/format'
import DateRangeFilter from './DateRangeFilter.vue'
import HoldingsAnalysis from './HoldingsAnalysis.vue'

const props = defineProps({
  theme: { type: String, default: 'light' }
})

// ---------- 状态 ----------
const initialRange = getPresetRange('1M')
const startDate = ref(initialRange.start)
const endDate = ref(initialRange.end)
const chartMode = ref('TR') // 'TR' | 'PR'
const chartScale = ref('normalized') // 'normalized' | 'market_value'
const showMethodology = ref(true)
const showTotalAmount = ref(true)
const onlyCurrentHoldings = ref(true)
const searchKeyword = ref('')
const sortKey = ref('amount')
const sortOrder = ref('desc')

const loading = ref(false)
const error = ref('')
const insightsData = ref(null)

// ---------- 图表 ----------
const chartEl = ref(null)
let chartInstance = null
let latestRequestId = 0

const activeMetrics = computed(() => {
  const portfolio = insightsData.value?.portfolio
  if (!portfolio) {
    return {
      return_ratio: null,
      sharpe: null,
      max_drawdown: null,
      max_drawdown_days: null,
      max_drawdown_start_date: null,
      max_drawdown_end_date: null
    }
  }
  return chartMode.value === 'PR' ? portfolio.metrics_dwjz : portfolio.metrics_ljjz
})

const dateBounds = computed(() => insightsData.value?.date_bounds || {})
const summary = computed(() => insightsData.value?.summary || {})
const portfolioSeries = computed(() => insightsData.value?.portfolio?.data || [])
const rawFunds = computed(() => insightsData.value?.funds || [])

const isAllRangeActive = computed(() => {
  const minD = dateBounds.value.min_date
  const maxD = dateBounds.value.latest_nav_date || dateBounds.value.max_date
  return Boolean(minD && maxD && startDate.value === minD && endDate.value === maxD)
})

const normalizeDateRange = () => {
  if (!startDate.value || !endDate.value) return
  const sMs = toDateMs(startDate.value)
  const eMs = toDateMs(endDate.value)
  if (sMs !== null && eMs !== null && sMs > eMs) {
    const tmp = startDate.value
    startDate.value = endDate.value
    endDate.value = tmp
  }
}

const fetchInsights = async () => {
  normalizeDateRange()
  const requestId = ++latestRequestId
  loading.value = true
  error.value = ''
  try {
    const params = {}
    if (startDate.value) params.start_date = startDate.value
    if (endDate.value) params.end_date = endDate.value
    const resp = await getLedgerHoldingsInsights(params)
    if (requestId !== latestRequestId) return
    insightsData.value = resp.data
    await nextTick()
    renderChart()
  } catch (err) {
    if (requestId !== latestRequestId) return
    error.value = err?.response?.data?.detail || err?.response?.data?.error || err?.message || '持仓洞察加载失败'
  } finally {
    if (requestId === latestRequestId) loading.value = false
  }
}

const applyAllRange = () => {
  const minD = dateBounds.value.min_date
  const maxD = dateBounds.value.latest_nav_date || dateBounds.value.max_date
  if (!minD && !maxD) return
  if (minD) startDate.value = minD
  if (maxD) endDate.value = maxD
  fetchInsights()
}

const dateFilterState = reactive({
  startDate,
  endDate,
  calculate: fetchInsights
})

// ---------- 图表渲染 ----------
const disposeChart = () => {
  if (chartInstance) {
    chartInstance.dispose()
    chartInstance = null
  }
}

const renderChart = () => {
  const data = portfolioSeries.value
  if (!chartEl.value) return
  if (!data.length) {
    disposeChart()
    return
  }
  disposeChart()
  chartInstance = echarts.init(chartEl.value)

  const dates = data.map((d) => d.date)
  const isMv = chartScale.value === 'market_value'
  const isPr = chartMode.value === 'PR'
  const modeAbbr = isPr ? 'PR' : 'TR'
  const seriesName = isMv
    ? 'Portfolio MV (¥)'
    : `TWR Index (${modeAbbr}, Base = 1)`
  const values = isMv
    ? data.map((d) => d.total_value)
    : data.map((d) => (isPr ? d.normalized_total_value : d.normalized_value))

  const lastIndex = values.findLastIndex(Number.isFinite)
  const metrics = activeMetrics.value
  const hasMddArea =
    !isMv &&
    metrics?.max_drawdown_start_date &&
    metrics?.max_drawdown_end_date &&
    metrics.max_drawdown_start_date !== metrics.max_drawdown_end_date

  const isDark = props.theme === 'dark'
  const axisColor = isDark ? '#cfd7e6' : '#1f2d3d'
  const splitColor = isDark ? '#2f3744' : '#ebeef5'
  const drawdownShade = isDark ? 'rgba(255, 125, 125, 0.16)' : 'rgba(245, 108, 108, 0.18)'

  const formatPointValue = (val) => {
    if (isMv) return showTotalAmount.value ? `¥${formatAmount(val)}` : '***'
    return formatNav(val)
  }

  const option = {
    title: {
      text: seriesName,
      left: 'center',
      textStyle: { color: axisColor }
    },
    tooltip: {
      trigger: 'axis',
      formatter: (params) => {
        const idx = params?.[0]?.dataIndex
        if (idx === undefined || !data[idx]) return ''
        const pt = data[idx]
        const twrVal = isPr ? pt.normalized_total_value : pt.normalized_value
        const dailyRet = isPr ? pt.daily_return_dwjz : pt.daily_return_ljjz
        const dailyPct = Number.isFinite(dailyRet) ? `${(dailyRet * 100).toFixed(3)}%` : '-'
        const mvStr = showTotalAmount.value ? `¥${formatAmount(pt.total_value)}` : '***'
        return [
          `<strong>${pt.date}</strong>`,
          `TWR (${modeAbbr}): ${formatNav(twrVal)}`,
          `Daily Ret (${modeAbbr}): ${dailyPct}`,
          `MV: ${mvStr}`,
          `Holdings: ${pt.holding_count ?? '-'}`
        ].join('<br/>')
      }
    },
    xAxis: {
      type: 'category',
      data: dates,
      axisLabel: { color: axisColor },
      axisLine: { lineStyle: { color: axisColor } },
      axisTick: { lineStyle: { color: axisColor } }
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: {
        color: axisColor,
        formatter: (val) => {
          if (isMv && !showTotalAmount.value) return '***'
          return isMv ? `¥${Number(val).toLocaleString('en-US')}` : val
        }
      },
      axisLine: { lineStyle: { color: axisColor } },
      splitLine: { lineStyle: { color: splitColor } }
    },
    series: [
      {
        name: seriesName,
        data: values,
        type: 'line',
        smooth: true,
        areaStyle: {},
        markArea: hasMddArea
          ? {
              itemStyle: { color: drawdownShade },
              label: { show: true, color: axisColor },
              data: [
                [
                  { xAxis: metrics.max_drawdown_start_date },
                  {
                    xAxis: metrics.max_drawdown_end_date,
                    label: { formatter: `回撤 ${metrics.max_drawdown_days ?? 0}天` }
                  }
                ]
              ]
            }
          : undefined,
        markPoint:
          lastIndex >= 0
            ? {
                symbol: 'circle',
                symbolSize: 8,
                label: {
                  show: true,
                  color: axisColor,
                  formatter: (p) => formatPointValue(p.value)
                },
                data: [{ coord: [dates[lastIndex], values[lastIndex]], value: values[lastIndex] }]
              }
            : undefined
      }
    ],
    dataZoom: [{ type: 'inside', start: 0, end: 100 }, { start: 0, end: 100 }]
  }

  chartInstance.setOption(option, true)
  chartInstance.resize()
}

const handleResize = () => {
  if (chartInstance) chartInstance.resize()
}

watch([chartMode, chartScale, showTotalAmount, () => props.theme], () => {
  if (portfolioSeries.value.length) {
    nextTick(() => renderChart())
  }
})

// ---------- 表格排序与过滤 ----------
const columns = [
  { label: 'Code', sortKey: 'code' },
  { label: 'Shares', sortKey: 'shares' },
  { label: 'Fund Name', sortKey: 'name' },
  { label: 'NAV', sortKey: 'nav' },
  { label: 'MV', sortKey: 'amount' },
  { label: 'TWR', sortKey: 'return_ratio' },
  { label: 'SR', sortKey: 'sharpe' },
  { label: 'MDD', sortKey: 'max_drawdown' },
  { label: 'MDD Days', sortKey: 'max_drawdown_days' }
]

const toggleSort = (key) => {
  if (sortKey.value === key) {
    if (sortOrder.value === 'desc') sortOrder.value = 'asc'
    else {
      sortKey.value = ''
      sortOrder.value = ''
    }
  } else {
    sortKey.value = key
    sortOrder.value = 'desc'
  }
}

const getFundMetrics = (fund) =>
  chartMode.value === 'PR' ? fund.metrics_dwjz || {} : fund.metrics_ljjz || {}

const getSortValue = (fund, key) => {
  if (key === 'code') return fund.code || ''
  if (key === 'name') return fund.name || ''
  if (key === 'shares') return fund.shares
  if (key === 'nav') return fund.nav
  if (key === 'amount') return fund.amount
  const m = getFundMetrics(fund)
  return m[key] ?? null
}

const filteredAndSortedFunds = computed(() => {
  const kw = searchKeyword.value.trim().toLowerCase()
  const filtered = rawFunds.value.filter((f) => {
    if (onlyCurrentHoldings.value && !f.is_current_holding) return false
    if (kw) {
      const codeMatch = (f.code || '').toLowerCase().includes(kw)
      const nameMatch = (f.name || '').toLowerCase().includes(kw)
      if (!codeMatch && !nameMatch) return false
    }
    return true
  })

  if (!sortKey.value) return filtered
  const dir = sortOrder.value === 'asc' ? 1 : -1
  return filtered.slice().sort((a, b) => {
    const va = getSortValue(a, sortKey.value)
    const vb = getSortValue(b, sortKey.value)
    if (va === null || va === undefined) return 1
    if (vb === null || vb === undefined) return -1
    if (typeof va === 'string' && typeof vb === 'string') {
      return va.localeCompare(vb, 'zh-CN') * dir
    }
    return (Number(va) - Number(vb)) * dir
  })
})

// ---------- 传递给 HoldingsAnalysis 的当前实际持仓 ----------
const currentHoldingItems = computed(() =>
  rawFunds.value
    .filter((f) => f.is_current_holding && f.shares > 0)
    .map((f) => ({ code: f.code, shares: f.shares }))
)

const holdingNameMap = computed(() =>
  Object.fromEntries(rawFunds.value.map((f) => [f.code, f.name]))
)

const holdingUnitValueMap = computed(() =>
  Object.fromEntries(
    rawFunds.value
      .filter((f) => f.nav !== null && f.nav !== undefined)
      .map((f) => [f.code, f.nav])
  )
)

const formatSignedMoney = (val) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '-'
  const num = Number(val)
  const prefix = num > 0 ? '+' : num < 0 ? '-' : ''
  return `${prefix}¥${formatAmount(Math.abs(num))}`
}

onMounted(() => {
  fetchInsights()
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  disposeChart()
})
</script>

<template>
  <div class="holdings-insights">
    <div class="methodology-card">
      <div class="methodology-head">
        <div class="methodology-title-row">
          <span class="methodology-title">Methodology &amp; Glossary</span>
          <span class="methodology-active-pill">
            Active: {{ chartMode }} · {{ chartScale === 'normalized' ? 'TWR' : 'MV' }}
          </span>
        </div>
        <button
          type="button"
          class="methodology-toggle"
          @click="showMethodology = !showMethodology"
        >
          {{ showMethodology ? '收起公式 ▲' : '展开公式 ▼' }}
        </button>
      </div>

      <div v-show="showMethodology" class="methodology-body">
        <div class="glossary-grid">
          <div class="glossary-item" :class="{ 'is-active': chartMode === 'TR' }">
            <span class="abbr-badge">TR</span>
            <div class="glossary-text">
              <strong>Total Return</strong>（含分红总回报，按累计净值增量还原分红，推荐）
            </div>
          </div>
          <div class="glossary-item" :class="{ 'is-active': chartMode === 'PR' }">
            <span class="abbr-badge">PR</span>
            <div class="glossary-text">
              <strong>Price Return</strong>（价格回报，仅按单位净值涨跌计算，不含分红）
            </div>
          </div>
          <div class="glossary-item" :class="{ 'is-active': chartScale === 'normalized' }">
            <span class="abbr-badge">TWR</span>
            <div class="glossary-text">
              <strong>Time-Weighted Return</strong>（时间加权收益率，Base = 1.0，剔除申赎资金流干扰）
            </div>
          </div>
          <div class="glossary-item" :class="{ 'is-active': chartScale === 'market_value' }">
            <span class="abbr-badge">MV</span>
            <div class="glossary-text">
              <strong>Market Value</strong>（每日实际持仓总市值，含资金进出）
            </div>
          </div>
          <div class="glossary-item">
            <span class="abbr-badge">NAV</span>
            <div class="glossary-text">
              <strong>Net Asset Value</strong>（基金单位净值）
            </div>
          </div>
          <div class="glossary-item">
            <span class="abbr-badge">SR</span>
            <div class="glossary-text">
              <strong>Sharpe Ratio</strong>（年化夏普比率）
            </div>
          </div>
          <div class="glossary-item">
            <span class="abbr-badge">MDD</span>
            <div class="glossary-text">
              <strong>Max Drawdown</strong>（最大回撤）
            </div>
          </div>
        </div>

        <div class="formula-grid">
          <div class="formula-item" :class="{ 'is-active': chartMode === 'TR' }">
            <div class="formula-label">TR 日收益率（分子用累计净值增量还原当日分红，分母为昨日单位净值，等价于复权总回报）</div>
            <div class="formula-math">
              <math>
                <msub><mi>r</mi><mi>t</mi></msub>
                <mo>=</mo>
                <mfrac>
                  <mrow>
                    <munder><mo>∑</mo><mi>k</mi></munder>
                    <msub><mtext>Shares</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi><mo>−</mo><mn>1</mn></mrow></msub>
                    <mo>·</mo>
                    <mo>Δ</mo>
                    <msub><mtext>CumNAV</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi></mrow></msub>
                  </mrow>
                  <mrow>
                    <munder><mo>∑</mo><mi>k</mi></munder>
                    <msub><mtext>Shares</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi><mo>−</mo><mn>1</mn></mrow></msub>
                    <mo>·</mo>
                    <msub><mtext>NAV</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi><mo>−</mo><mn>1</mn></mrow></msub>
                  </mrow>
                </mfrac>
              </math>
            </div>
          </div>
          <div class="formula-item" :class="{ 'is-active': chartMode === 'PR' }">
            <div class="formula-label">PR 日收益率（仅计单位净值价格变动）</div>
            <div class="formula-math">
              <math>
                <msub><mi>r</mi><mi>t</mi></msub>
                <mo>=</mo>
                <mfrac>
                  <mrow>
                    <munder><mo>∑</mo><mi>k</mi></munder>
                    <msub><mtext>Shares</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi><mo>−</mo><mn>1</mn></mrow></msub>
                    <mo>·</mo>
                    <mo>Δ</mo>
                    <msub><mtext>NAV</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi></mrow></msub>
                  </mrow>
                  <mrow>
                    <munder><mo>∑</mo><mi>k</mi></munder>
                    <msub><mtext>Shares</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi><mo>−</mo><mn>1</mn></mrow></msub>
                    <mo>·</mo>
                    <msub><mtext>NAV</mtext><mrow><mi>k</mi><mo>,</mo><mi>t</mi><mo>−</mo><mn>1</mn></mrow></msub>
                  </mrow>
                </mfrac>
              </math>
            </div>
          </div>
          <div class="formula-item">
            <div class="formula-label">TWR 净值曲线（空仓日 r<sub>t</sub> = 0）</div>
            <div class="formula-math">
              <math>
                <msub><mtext>TWR</mtext><mn>0</mn></msub>
                <mo>=</mo>
                <mn>1.0</mn>
                <mo>,</mo>
                <mspace width="1em" />
                <msub><mtext>TWR</mtext><mi>t</mi></msub>
                <mo>=</mo>
                <msub><mtext>TWR</mtext><mrow><mi>t</mi><mo>−</mo><mn>1</mn></mrow></msub>
                <mo>×</mo>
                <mrow>
                  <mo>(</mo>
                  <mn>1</mn>
                  <mo>+</mo>
                  <msub><mi>r</mi><mi>t</mi></msub>
                  <mo>)</mo>
                </mrow>
              </math>
            </div>
          </div>
          <div class="formula-item">
            <div class="formula-label">绩效指标</div>
            <div class="formula-math formula-math-group">
              <math>
                <mtext>Return</mtext>
                <mo>=</mo>
                <mfrac>
                  <msub><mtext>TWR</mtext><mtext>end</mtext></msub>
                  <msub><mtext>TWR</mtext><mn>0</mn></msub>
                </mfrac>
                <mo>−</mo>
                <mn>1</mn>
              </math>
              <math>
                <mtext>SR</mtext>
                <mo>=</mo>
                <mfrac>
                  <mrow><mtext>mean</mtext><mo>(</mo><msub><mi>r</mi><mi>t</mi></msub><mo>)</mo></mrow>
                  <mrow><mtext>std</mtext><mo>(</mo><msub><mi>r</mi><mi>t</mi></msub><mo>)</mo></mrow>
                </mfrac>
                <mo>×</mo>
                <msqrt><mn>252</mn></msqrt>
              </math>
              <math>
                <mtext>MDD</mtext>
                <mo>=</mo>
                <munder><mo>min</mo><mi>t</mi></munder>
                <mrow>
                  <mo>(</mo>
                  <mfrac>
                    <mrow>
                      <msub><mtext>TWR</mtext><mi>t</mi></msub>
                      <mo>−</mo>
                      <msub><mtext>Peak</mtext><mi>t</mi></msub>
                    </mrow>
                    <msub><mtext>Peak</mtext><mi>t</mi></msub>
                  </mfrac>
                  <mo>)</mo>
                </mrow>
              </math>
            </div>
          </div>
        </div>
      </div>
    </div>

    <div class="chart-card">
      <div class="chart-toolbar">
        <div class="chart-controls" role="group" aria-label="Return basis">
          <button
            class="chip"
            :class="{ active: chartMode === 'TR' }"
            :aria-pressed="chartMode === 'TR'"
            title="Total Return (含分红总回报)"
            @click="chartMode = 'TR'"
          >
            TR
          </button>
          <button
            class="chip"
            :class="{ active: chartMode === 'PR' }"
            :aria-pressed="chartMode === 'PR'"
            title="Price Return (不含分红价格回报)"
            @click="chartMode = 'PR'"
          >
            PR
          </button>
        </div>

        <div class="chart-controls chart-scale-controls" role="group" aria-label="Chart scale">
          <button
            class="chip"
            :class="{ active: chartScale === 'normalized' }"
            :aria-pressed="chartScale === 'normalized'"
            title="Time-Weighted Return Index (Base = 1)"
            @click="chartScale = 'normalized'"
          >
            TWR
          </button>
          <button
            class="chip"
            :class="{ active: chartScale === 'market_value' }"
            :aria-pressed="chartScale === 'market_value'"
            title="Actual Market Value (¥)"
            @click="chartScale = 'market_value'"
          >
            MV
          </button>
        </div>

        <div class="chart-metrics">
          <div>
            TWR ({{ chartMode }}):
            <span :class="getReturnClass(activeMetrics.return_ratio)">
              {{ formatReturnPercent(activeMetrics.return_ratio) }}
            </span>
          </div>
          <div title="Sharpe Ratio (Annualized)">
            SR:
            <span :class="getReturnClass(activeMetrics.sharpe)">
              {{ formatMetric(activeMetrics.sharpe) }}
            </span>
          </div>
          <div title="Max Drawdown">MDD: {{ formatReturnPercentAbs(activeMetrics.max_drawdown) }}</div>
          <div v-if="activeMetrics.max_drawdown_days !== null" title="Max Drawdown Duration">
            MDD Days: {{ formatDrawdownDays(activeMetrics.max_drawdown_days) }}天
          </div>
        </div>
      </div>

      <div v-if="portfolioSeries.length" ref="chartEl" class="chart"></div>
      <div v-else class="insights-empty-chart">
        <template v-if="loading">正在基于交易流水计算动态持仓指标...</template>
        <template v-else>
          当前日期区间暂无持仓记录。请尝试点击下方「ALL」查看全区间，或先在「交易流水与持仓」Tab 同步流水。
        </template>
      </div>
    </div>

    <div class="panel">
      <div class="form">
        <div class="insights-date-row">
          <DateRangeFilter :state="dateFilterState" />
          <button
            v-if="dateBounds.min_date"
            type="button"
            class="chip"
            :class="{ on: isAllRangeActive }"
            @click="applyAllRange"
          >
            ALL
          </button>
        </div>
        <div class="insights-actions">
          <span class="twr-badge" title="按每日实际持仓市值加权计算时间加权收益率 (TWR)，消除申购/赎回资金流干扰">
            Dynamic TWR
          </span>
          <span v-if="dateBounds.last_synced_at" class="sync-hint">
            同步于 {{ dateBounds.last_synced_at.slice(0, 16).replace('T', ' ') }}
          </span>
          <button class="primary" :disabled="loading" @click="fetchInsights">
            {{ loading ? 'Loading...' : 'Recalculate' }}
          </button>
        </div>
      </div>

      <div class="portfolio-summary insights-summary">
        <div>
          当前持仓: {{ summary.current_holding_count ?? 0 }} 只
          <span v-if="(summary.fund_count ?? 0) > (summary.current_holding_count ?? 0)" class="muted-text">
            (区间曾持有 {{ summary.fund_count }} 只)
          </span>
        </div>
        <div class="total-amount">
          <span>Total Amount: {{ showTotalAmount ? `¥${formatAmount(summary.total_amount)}` : '***' }}</span>
          <button class="amount-toggle" type="button" @click="showTotalAmount = !showTotalAmount">👀</button>
        </div>
        <div>
          Period PnL:
          <span :class="getReturnClass(summary.period_pnl)">
            {{ showTotalAmount ? formatSignedMoney(summary.period_pnl) : '***' }}
          </span>
        </div>
        <div class="insights-filters">
          <label class="checkbox-label">
            <input v-model="onlyCurrentHoldings" type="checkbox" />
            仅显示当前持仓
          </label>
          <input
            v-model="searchKeyword"
            class="insights-search"
            type="text"
            placeholder="搜索代码 / 基金名称"
          />
        </div>
      </div>

      <div v-if="error" class="error">{{ error }}</div>

      <div v-if="filteredAndSortedFunds.length" class="insights-table-wrap">
        <div class="insights-head">
          <div
            v-for="col in columns"
            :key="col.sortKey"
            class="sort-header"
            @click="toggleSort(col.sortKey)"
          >
            {{ col.label }}
            <span class="sort-icons">
              <span :class="{ active: sortKey === col.sortKey && sortOrder === 'asc' }">▲</span>
              <span :class="{ active: sortKey === col.sortKey && sortOrder === 'desc' }">▼</span>
            </span>
          </div>
        </div>

        <div v-for="fund in filteredAndSortedFunds" :key="fund.code" class="insights-row">
          <div class="portfolio-meta code-cell">{{ fund.code }}</div>
          <div class="portfolio-meta">
            {{ showTotalAmount ? formatAmount(fund.shares) : '***' }}
          </div>
          <div class="portfolio-meta">
            <a
              class="fund-link"
              :href="`https://fundf10.eastmoney.com/jjjz_${fund.code}.html`"
              target="_blank"
              rel="noreferrer"
            >
              {{ fund.name || '-' }}
            </a>
            <span v-if="!fund.is_current_holding" class="cleared-badge">已清仓</span>
          </div>
          <div class="portfolio-meta">
            {{ formatNav(fund.nav) }}
            <time v-if="fund.nav_date" class="nav-date" :datetime="fund.nav_date">{{ fund.nav_date }}</time>
          </div>
          <div class="portfolio-meta">
            <template v-if="showTotalAmount">
              ¥{{ formatAmount(fund.amount) }}
              <span v-if="fund.weight > 0" class="nav-date">{{ fund.weight.toFixed(2) }}%</span>
            </template>
            <template v-else>***</template>
          </div>
          <div class="portfolio-meta" :class="getReturnClass(getFundMetrics(fund).return_ratio)">
            {{ formatReturnPercent(getFundMetrics(fund).return_ratio) }}
          </div>
          <div class="portfolio-meta" :class="getSharpeClass(getFundMetrics(fund).sharpe)">
            {{ formatMetric(getFundMetrics(fund).sharpe) }}
          </div>
          <div class="portfolio-meta mdd-value">
            {{ formatReturnPercentAbs(getFundMetrics(fund).max_drawdown) }}
          </div>
          <div class="portfolio-meta mdd-days">
            {{ formatDrawdownDays(getFundMetrics(fund).max_drawdown_days) }}
          </div>
        </div>
      </div>

      <div v-else-if="!loading" class="insights-empty-table">
        没有符合筛选条件的基金持仓记录。
      </div>
    </div>

    <HoldingsAnalysis
      v-if="currentHoldingItems.length"
      :portfolio-items="currentHoldingItems"
      :fund-name-map="holdingNameMap"
      :fund-unit-value-map="holdingUnitValueMap"
      :show-total-amount="showTotalAmount"
      :theme="theme"
    />
  </div>
</template>

<style scoped>
.holdings-insights {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.methodology-card {
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 16px;
  box-shadow: var(--shadow);
}

.methodology-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.methodology-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.methodology-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text);
}

.methodology-active-pill {
  font-size: 12px;
  padding: 2px 10px;
  border-radius: 999px;
  background: var(--summary-head);
  color: var(--primary);
  font-weight: 600;
}

.methodology-toggle {
  border: 1px solid var(--border);
  background: var(--chip-bg);
  color: var(--muted);
  border-radius: 6px;
  padding: 4px 10px;
  font-size: 12px;
  cursor: pointer;
}

.methodology-toggle:hover {
  border-color: var(--primary);
  color: var(--primary);
}

.methodology-body {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.glossary-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 8px;
}

.glossary-item {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 6px 10px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--summary-bg);
  font-size: 12px;
  line-height: 1.45;
  color: var(--text);
}

.glossary-item.is-active {
  border-color: var(--primary);
  background: var(--summary-head);
}

.abbr-badge {
  flex-shrink: 0;
  display: inline-block;
  min-width: 36px;
  text-align: center;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--panel);
  border: 1px solid var(--border);
  color: var(--primary);
  font-weight: 700;
  font-size: 11px;
}

.glossary-text {
  color: var(--text);
}

.formula-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

@media (max-width: 768px) {
  .formula-grid {
    grid-template-columns: 1fr;
  }
}

.formula-item {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid var(--border);
  border-radius: 6px;
  background: var(--summary-bg);
}

.formula-item.is-active {
  border-color: var(--primary);
  background: var(--summary-head);
}

.formula-label {
  font-size: 11px;
  color: var(--muted);
}

.formula-math {
  color: var(--text);
  font-size: 14px;
  padding: 4px 0;
  overflow-x: auto;
}

.formula-math math {
  font-family: 'Cambria Math', 'STIX Two Math', 'Latin Modern Math', Georgia, serif;
}

.formula-math-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 20px;
}

.insights-date-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.insights-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.twr-badge {
  font-size: 12px;
  padding: 4px 10px;
  border-radius: 999px;
  background: var(--summary-head);
  color: var(--primary);
  font-weight: 500;
}

.sync-hint,
.muted-text {
  font-size: 12px;
  color: var(--muted);
}

.insights-summary {
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
}

.insights-filters {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  margin-left: auto;
}

.checkbox-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  cursor: pointer;
  user-select: none;
}

.insights-search {
  border: 1px solid var(--border);
  background: var(--input-bg);
  color: var(--text);
  border-radius: 6px;
  padding: 6px 10px;
  font-size: 13px;
  min-width: 180px;
  outline: none;
}

.insights-search:focus {
  border-color: var(--primary);
}

.insights-empty-chart {
  height: 220px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--muted);
  font-size: 14px;
  text-align: center;
  padding: 16px;
}

.insights-table-wrap {
  margin-top: 14px;
  overflow-x: auto;
}

.insights-head,
.insights-row {
  display: grid;
  grid-template-columns: 88px 110px minmax(200px, 1.5fr) 110px 130px 105px 100px 110px 105px;
  gap: 12px;
  align-items: center;
  min-width: 1060px;
}

.insights-head {
  font-size: 13px;
  color: var(--muted);
  padding-bottom: 8px;
  border-bottom: 1px solid var(--border);
}

.insights-row {
  padding: 8px 0;
  border-bottom: 1px solid var(--border);
}

.insights-row:hover {
  background: rgba(127, 127, 127, 0.06);
}

.code-cell {
  font-variant-numeric: tabular-nums;
}

.cleared-badge {
  display: inline-block;
  margin-left: 6px;
  padding: 1px 6px;
  font-size: 11px;
  border-radius: 4px;
  background: rgba(144, 147, 153, 0.16);
  color: var(--muted);
  vertical-align: middle;
}

.insights-empty-table {
  margin-top: 16px;
  padding: 20px;
  text-align: center;
  color: var(--muted);
  font-size: 14px;
}
</style>
