<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import axios from 'axios'
import * as echarts from 'echarts'

const props = defineProps({
  portfolioItems: {
    type: Array,
    required: true
  },
  fundNameMap: {
    type: Object,
    default: () => ({})
  },
  fundUnitValueMap: {
    type: Object,
    default: () => ({})
  },
  showTotalAmount: {
    type: Boolean,
    default: true
  },
  theme: {
    type: String,
    default: 'light'
  }
})

const loading = ref(false)
const error = ref('')
const analysisData = ref(null)
const activeTab = ref('stocks')
const marketFilter = ref('ALL')
const searchQuery = ref('')
const expandedFunds = ref({})
const expandedStocks = ref({})

const marketChartEl = ref(null)
const sectorChartEl = ref(null)
let marketChart = null
let sectorChart = null

const MARKET_LABELS = {
  US: '美股 (US)',
  CN: '中国A股 (CN)',
  HK: '港股 (HK)',
  OTHER: '其他'
}

const MARKET_SHORT = {
  US: '美股',
  CN: 'A股',
  HK: '港股',
  OTHER: '其他'
}

const MARKET_COLORS = {
  US: '#409eff',
  CN: '#f56c6c',
  HK: '#e6a23c',
  OTHER: '#909399'
}

const formatPercent = (val, digits = 2) => {
  if (!Number.isFinite(Number(val))) return '-'
  return `${Number(val).toFixed(digits)}%`
}

const formatAmount = (val) => {
  if (!props.showTotalAmount) return '***'
  if (!Number.isFinite(Number(val))) return '-'
  return Number(val).toLocaleString('zh-CN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })
}

const analyzeHoldings = async () => {
  const items = props.portfolioItems
    .map((item) => {
      const code = String(item.code || '').trim()
      const shares = Number(item.shares)
      const nav = Number(props.fundUnitValueMap[code])
      return {
        code,
        shares,
        nav: Number.isFinite(nav) && nav > 0 ? nav : null,
        name: props.fundNameMap[code] || null
      }
    })
    .filter((item) => item.code && Number.isFinite(item.shares) && item.shares > 0)

  if (!items.length) {
    error.value = '请先在组合中输入至少一只有效基金及份额。'
    return
  }

  loading.value = true
  error.value = ''
  try {
    const resp = await axios.post('/api/portfolio/holdings', { items })
    analysisData.value = resp.data
    const firstFund = resp.data?.funds?.[0]?.code
    expandedFunds.value = firstFund ? { [firstFund]: true } : {}
    await nextTick()
    renderCharts()
  } catch (err) {
    error.value = err?.response?.data?.detail || err?.response?.data?.error || err?.message || '持仓穿透分析失败'
  } finally {
    loading.value = false
  }
}

const filteredStocks = computed(() => {
  const list = analysisData.value?.aggregated_stocks || []
  const q = searchQuery.value.trim().toLowerCase()
  return list.filter((stock) => {
    if (marketFilter.value !== 'ALL' && stock.market !== marketFilter.value) {
      return false
    }
    if (!q) return true
    return (
      String(stock.stock_code || '').toLowerCase().includes(q) ||
      String(stock.stock_name || '').toLowerCase().includes(q) ||
      String(stock.industry || '').toLowerCase().includes(q)
    )
  })
})

const toggleFund = (code) => {
  expandedFunds.value = {
    ...expandedFunds.value,
    [code]: !expandedFunds.value[code]
  }
}

const toggleStockFunds = (secid) => {
  expandedStocks.value = {
    ...expandedStocks.value,
    [secid]: !expandedStocks.value[secid]
  }
}

const getThemeColors = () => {
  const isDark = props.theme === 'dark'
  return {
    text: isDark ? '#e5eaf3' : '#1f2d3d',
    muted: isDark ? '#8792a4' : '#606266',
    border: isDark ? '#2c3440' : '#ebeef5',
    bg: isDark ? '#1b222c' : '#ffffff'
  }
}

const renderCharts = () => {
  if (!analysisData.value) return
  const style = analysisData.value.style_analysis
  if (!style) return
  const colors = getThemeColors()

  if (marketChartEl.value) {
    if (!marketChart) {
      marketChart = echarts.init(marketChartEl.value)
    }
    const me = style.market_exposure || {}
    const pieData = ['US', 'CN', 'HK', 'OTHER']
      .map((key) => ({
        name: MARKET_LABELS[key],
        value: Number(me[key]?.weight || 0),
        share: Number(me[key]?.share_of_penetrated || 0),
        count: Number(me[key]?.stock_count || 0),
        itemStyle: { color: MARKET_COLORS[key] }
      }))
      .filter((d) => d.value > 0)

    marketChart.setOption({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'item',
        formatter: (p) =>
          `${p.name}<br/>占总仓位: <b>${p.value.toFixed(2)}%</b><br/>占已穿透股票: <b>${p.data.share.toFixed(1)}%</b><br/>个股数: ${p.data.count}`
      },
      legend: {
        bottom: 0,
        textStyle: { color: colors.text, fontSize: 12 }
      },
      series: [
        {
          name: '市场分布',
          type: 'pie',
          radius: ['42%', '70%'],
          center: ['50%', '44%'],
          avoidLabelOverlap: true,
          label: {
            color: colors.text,
            formatter: '{b}\n{d}%',
            fontSize: 11
          },
          data: pieData
        }
      ]
    })
  }

  if (sectorChartEl.value) {
    if (!sectorChart) {
      sectorChart = echarts.init(sectorChartEl.value)
    }
    const sectors = (style.sector_exposure || []).slice(0, 10).reverse()
    sectorChart.setOption({
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        formatter: (params) => {
          const item = params[0]
          if (!item) return ''
          const raw = sectors[item.dataIndex]
          return `${raw.industry}<br/>占总仓位: <b>${raw.weight.toFixed(2)}%</b><br/>占已穿透股票: <b>${raw.share_of_penetrated.toFixed(1)}%</b><br/>个股数: ${raw.stock_count}`
        }
      },
      grid: { left: 96, right: 28, top: 12, bottom: 24 },
      xAxis: {
        type: 'value',
        axisLabel: { color: colors.muted, formatter: '{value}%' },
        splitLine: { lineStyle: { color: colors.border } }
      },
      yAxis: {
        type: 'category',
        data: sectors.map((s) => s.industry),
        axisLabel: { color: colors.text, fontSize: 12 }
      },
      series: [
        {
          type: 'bar',
          data: sectors.map((s) => s.weight),
          barMaxWidth: 18,
          itemStyle: {
            color: '#409eff',
            borderRadius: [0, 4, 4, 0]
          },
          label: {
            show: true,
            position: 'right',
            color: colors.muted,
            fontSize: 11,
            formatter: ({ value }) => `${Number(value).toFixed(2)}%`
          }
        }
      ]
    })
  }
}

const handleResize = () => {
  if (marketChart) marketChart.resize()
  if (sectorChart) sectorChart.resize()
}

watch(
  () => props.theme,
  () => {
    if (analysisData.value) {
      nextTick(() => renderCharts())
    }
  }
)

onMounted(() => {
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (marketChart) {
    marketChart.dispose()
    marketChart = null
  }
  if (sectorChart) {
    sectorChart.dispose()
    sectorChart = null
  }
})
</script>

<template>
  <div class="panel holdings-panel">
    <div class="holdings-header">
      <div>
        <div class="holdings-title">持仓穿透与风格分析 (Holdings &amp; Style)</div>
        <div class="holdings-subtitle">
          基于天天基金最新季报前十大重仓股（自动穿透 ETF 联接基金至标的 ETF），统计中美港股暴露、行业分布与持仓风格。
        </div>
      </div>
      <button class="primary" :disabled="loading" @click="analyzeHoldings">
        {{ loading ? '穿透分析中...' : analysisData ? '重新穿透分析' : '穿透持仓分析' }}
      </button>
    </div>

    <div v-if="error" class="error">{{ error }}</div>

    <div v-if="!analysisData && !loading && !error" class="holdings-empty">
      点击右上角「穿透持仓分析」，即可查看每只基金的重仓股构成与整个组合的持仓风格。
    </div>

    <template v-if="analysisData">
      <div class="style-overview">
        <div class="style-tags">
          <span
            v-for="tag in analysisData.style_analysis.style_summary.tags"
            :key="tag"
            class="style-tag"
          >
            {{ tag }}
          </span>
        </div>
        <ul v-if="analysisData.style_analysis.style_summary.insights.length" class="style-insights">
          <li
            v-for="(line, idx) in analysisData.style_analysis.style_summary.insights"
            :key="idx"
          >
            {{ line }}
          </li>
        </ul>
      </div>

      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">重仓股穿透覆盖率</div>
          <div class="kpi-value">
            {{ formatPercent(analysisData.style_analysis.penetrated_stock_coverage_pct) }}
          </div>
          <div class="kpi-hint">各基金 Top10 重仓股加权合计</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">唯一重仓股数量</div>
          <div class="kpi-value">
            {{ analysisData.style_analysis.concentration.unique_stock_count }} 只
          </div>
          <div class="kpi-hint">
            跨基金重复重仓 {{ analysisData.style_analysis.concentration.overlap_stock_count }} 只
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">Top 10 个股集中度</div>
          <div class="kpi-value">
            {{ formatPercent(analysisData.style_analysis.concentration.top10_weight) }}
          </div>
          <div class="kpi-hint">
            最大单一重仓 {{ formatPercent(analysisData.style_analysis.concentration.top1_weight) }}
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">大类资产占比 (股/债/现)</div>
          <div class="kpi-value kpi-value-sm">
            {{ analysisData.style_analysis.asset_mix.stock_pct.toFixed(1) }}% /
            {{ analysisData.style_analysis.asset_mix.bond_pct.toFixed(1) }}% /
            {{ analysisData.style_analysis.asset_mix.cash_pct.toFixed(1) }}%
          </div>
          <div class="kpi-hint">按当前仓位加权平均</div>
        </div>
      </div>

      <div class="charts-grid">
        <div class="chart-box">
          <div class="chart-box-title">市场 / 地区分布</div>
          <div ref="marketChartEl" class="sub-chart"></div>
        </div>
        <div class="chart-box">
          <div class="chart-box-title">重仓行业分布 (Top 10)</div>
          <div ref="sectorChartEl" class="sub-chart"></div>
        </div>
      </div>

      <div class="holdings-tabs">
        <button
          class="chip"
          :class="{ active: activeTab === 'stocks' }"
          @click="activeTab = 'stocks'"
        >
          穿透个股汇总 ({{ analysisData.aggregated_stocks.length }})
        </button>
        <button
          class="chip"
          :class="{ active: activeTab === 'funds' }"
          @click="activeTab = 'funds'"
        >
          逐只基金股票构成 ({{ analysisData.funds.length }})
        </button>
      </div>

      <div v-if="activeTab === 'stocks'" class="stocks-section">
        <div class="filter-bar">
          <div class="filter-chips">
            <button
              v-for="m in ['ALL', 'US', 'CN', 'HK', 'OTHER']"
              :key="m"
              class="chip"
              :class="{ active: marketFilter === m }"
              @click="marketFilter = m"
            >
              {{ m === 'ALL' ? '全部市场' : MARKET_LABELS[m] }}
            </button>
          </div>
          <input
            v-model="searchQuery"
            class="search-input"
            placeholder="搜索代码 / 股票名 / 行业..."
          />
        </div>

        <div class="stock-table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>#</th>
                <th>代码</th>
                <th>股票名称</th>
                <th>市场</th>
                <th>行业板块</th>
                <th class="num">穿透占总仓位</th>
                <th class="num">穿透金额</th>
                <th>持有基金</th>
              </tr>
            </thead>
            <tbody>
              <template v-for="(stock, idx) in filteredStocks" :key="stock.secid">
                <tr>
                  <td>{{ idx + 1 }}</td>
                  <td class="mono">{{ stock.stock_code }}</td>
                  <td>{{ stock.stock_name }}</td>
                  <td>
                    <span class="market-badge" :class="`m-${stock.market.toLowerCase()}`">
                      {{ MARKET_SHORT[stock.market] || '其他' }}
                    </span>
                  </td>
                  <td>{{ stock.industry || '未分类' }}</td>
                  <td class="num strong">{{ formatPercent(stock.effective_weight) }}</td>
                  <td class="num">{{ formatAmount(stock.effective_amount) }}</td>
                  <td>
                    <button class="link-btn" @click="toggleStockFunds(stock.secid)">
                      {{ stock.fund_count }} 只基金 {{ expandedStocks[stock.secid] ? '▲' : '▼' }}
                    </button>
                  </td>
                </tr>
                <tr v-if="expandedStocks[stock.secid]" class="sub-row">
                  <td colspan="8">
                    <div class="fund-contrib-list">
                      <span
                        v-for="f in stock.funds"
                        :key="f.code"
                        class="fund-contrib-chip"
                      >
                        {{ f.code }} {{ f.name }}：基金仓位 {{ f.fund_weight }}% × 个股占比 {{ f.stock_ratio_in_fund }}% = <b>{{ f.contribution_weight.toFixed(2) }}%</b>
                      </span>
                    </div>
                  </td>
                </tr>
              </template>
              <tr v-if="!filteredStocks.length">
                <td colspan="8" class="empty-cell">无匹配的股票记录</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-else class="funds-section">
        <div v-for="fund in analysisData.funds" :key="fund.code" class="fund-card">
          <div class="fund-card-head" @click="toggleFund(fund.code)">
            <div class="fund-card-left">
              <span class="mono fund-code">{{ fund.code }}</span>
              <span class="fund-name">{{ fund.name }}</span>
              <span v-if="fund.penetrated_etf" class="etf-badge">
                穿透 ETF: {{ fund.penetrated_etf }}
              </span>
              <span v-if="fund.report_date" class="date-badge">{{ fund.report_date }}</span>
              <span v-if="!fund.holdings.length" class="empty-badge">无公开股票重仓</span>
            </div>
            <div class="fund-card-right">
              <span>仓位占比: <b>{{ formatPercent(fund.portfolio_weight) }}</b></span>
              <span>市值: <b>{{ formatAmount(fund.position_value) }}</b></span>
              <span class="expand-arrow">{{ expandedFunds[fund.code] ? '▲' : '▼' }}</span>
            </div>
          </div>

          <div v-if="expandedFunds[fund.code]" class="fund-card-body">
            <div v-if="fund.error" class="error">{{ fund.error }}</div>
            <div v-else-if="!fund.holdings.length" class="holdings-empty-sm">
              该基金最新报告期未披露股票持仓（可能为纯债/货币/商品基金）。
            </div>
            <template v-else>
              <div class="fund-meta-bar">
                <span>Top10 合计占基金净值: <b>{{ formatPercent(fund.top10_total_ratio) }}</b></span>
                <span v-if="fund.asset_allocation">
                  资产配置: 股票 {{ fund.asset_allocation.stock_pct }}% / 债券 {{ fund.asset_allocation.bond_pct }}% / 现金 {{ fund.asset_allocation.cash_pct }}%
                </span>
              </div>
              <table class="data-table compact">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>代码</th>
                    <th>股票名称</th>
                    <th>市场</th>
                    <th>行业</th>
                    <th class="num">占基金净值</th>
                    <th class="num">穿透占总仓位</th>
                    <th class="num">穿透金额</th>
                  </tr>
                </thead>
                <tbody>
                  <tr v-for="(h, idx) in fund.holdings" :key="`${fund.code}-${h.secid}`">
                    <td>{{ idx + 1 }}</td>
                    <td class="mono">{{ h.stock_code }}</td>
                    <td>{{ h.stock_name }}</td>
                    <td>
                      <span class="market-badge" :class="`m-${h.market.toLowerCase()}`">
                        {{ MARKET_SHORT[h.market] || '其他' }}
                      </span>
                    </td>
                    <td>{{ h.industry || '未分类' }}</td>
                    <td class="num">{{ formatPercent(h.ratio) }}</td>
                    <td class="num strong">{{ formatPercent(h.effective_portfolio_weight) }}</td>
                    <td class="num">{{ formatAmount(h.effective_amount) }}</td>
                  </tr>
                </tbody>
              </table>
            </template>
          </div>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.holdings-panel {
  margin-top: 16px;
}

.holdings-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 14px;
}

.holdings-title {
  font-size: 18px;
  font-weight: 600;
}

.holdings-subtitle {
  font-size: 12px;
  color: var(--muted);
  margin-top: 4px;
}

.holdings-empty {
  padding: 24px;
  text-align: center;
  color: var(--muted);
  background: var(--summary-bg);
  border-radius: 6px;
  font-size: 13px;
}

.holdings-empty-sm {
  padding: 12px;
  color: var(--muted);
  font-size: 13px;
}

.style-overview {
  background: var(--summary-bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px 14px;
  margin-bottom: 14px;
}

.style-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.style-tag {
  background: var(--summary-head);
  color: var(--primary);
  border: 1px solid var(--primary-muted);
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
}

.style-insights {
  margin: 10px 0 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.6;
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.kpi-card {
  background: var(--summary-bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
}

.kpi-label {
  font-size: 12px;
  color: var(--muted);
}

.kpi-value {
  font-size: 20px;
  font-weight: 700;
  margin: 4px 0;
}

.kpi-value-sm {
  font-size: 15px;
  padding-top: 4px;
}

.kpi-hint {
  font-size: 11px;
  color: var(--muted);
}

.charts-grid {
  display: grid;
  grid-template-columns: 1fr 1.3fr;
  gap: 14px;
  margin-bottom: 16px;
}

.chart-box {
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: var(--panel);
}

.chart-box-title {
  font-size: 13px;
  font-weight: 600;
  margin-bottom: 6px;
}

.sub-chart {
  width: 100%;
  height: 260px;
}

.holdings-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
}

.filter-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 10px;
}

.filter-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.search-input {
  border: 1px solid var(--border);
  background: var(--input-bg);
  color: var(--text);
  border-radius: 6px;
  padding: 6px 10px;
  font-size: 13px;
  min-width: 220px;
}

.stock-table-wrap {
  overflow-x: auto;
}

.data-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}

.data-table th,
.data-table td {
  padding: 8px 10px;
  border-bottom: 1px solid var(--border);
  text-align: left;
}

.data-table th {
  color: var(--muted);
  font-weight: 600;
  background: var(--summary-bg);
}

.data-table th.num,
.data-table td.num {
  text-align: right;
}

.data-table.compact th,
.data-table.compact td {
  padding: 6px 8px;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.strong {
  font-weight: 600;
}

.market-badge {
  display: inline-block;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 11px;
  font-weight: 600;
}

.m-us {
  background: rgba(64, 158, 255, 0.14);
  color: #409eff;
}

.m-cn {
  background: rgba(245, 108, 108, 0.14);
  color: #f56c6c;
}

.m-hk {
  background: rgba(230, 162, 60, 0.14);
  color: #e6a23c;
}

.m-other {
  background: rgba(144, 147, 153, 0.14);
  color: #909399;
}

.link-btn {
  background: transparent;
  border: none;
  color: var(--primary);
  cursor: pointer;
  padding: 0;
  font-size: 12px;
}

.sub-row td {
  background: var(--summary-bg);
}

.fund-contrib-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 4px 0;
}

.fund-contrib-chip {
  font-size: 12px;
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 3px 8px;
}

.empty-cell {
  text-align: center !important;
  color: var(--muted);
  padding: 18px !important;
}

.funds-section {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.fund-card {
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow: hidden;
}

.fund-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 10px 12px;
  background: var(--summary-bg);
  cursor: pointer;
  font-size: 13px;
}

.fund-card-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.fund-code {
  font-weight: 600;
}

.fund-name {
  font-weight: 600;
}

.etf-badge,
.date-badge,
.empty-badge {
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
}

.etf-badge {
  background: rgba(64, 158, 255, 0.15);
  color: var(--primary);
}

.date-badge {
  background: var(--panel);
  border: 1px solid var(--border);
  color: var(--muted);
}

.empty-badge {
  background: rgba(144, 147, 153, 0.15);
  color: var(--muted);
}

.fund-card-right {
  display: flex;
  align-items: center;
  gap: 12px;
  white-space: nowrap;
}

.expand-arrow {
  color: var(--muted);
  font-size: 11px;
}

.fund-card-body {
  padding: 10px 12px;
  border-top: 1px solid var(--border);
}

.fund-meta-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 8px;
}

@media (max-width: 900px) {
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .charts-grid {
    grid-template-columns: 1fr;
  }
  .fund-card-head {
    flex-direction: column;
    align-items: flex-start;
  }
}
</style>
