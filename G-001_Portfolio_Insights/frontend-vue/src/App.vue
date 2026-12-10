<script setup>
import { onMounted, reactive, ref, nextTick, watch } from 'vue'
import { getLedgerPositions, postPortfolio } from './api/client'
import AppHeader from './components/AppHeader.vue'
import ChartCard from './components/ChartCard.vue'
import DebugPanel from './components/DebugPanel.vue'
import FundSearch from './components/FundSearch.vue'
import FundLedgerTab from './components/FundLedgerTab.vue'
import HoldingsAnalysis from './components/HoldingsAnalysis.vue'
import HoldingsInsightsTab from './components/HoldingsInsightsTab.vue'
import PortfolioForm from './components/PortfolioForm.vue'
import PortfolioSummary from './components/PortfolioSummary.vue'
import PortfolioTable from './components/PortfolioTable.vue'
import WarningPanel from './components/WarningPanel.vue'
import { useColumnResize } from './composables/useColumnResize'
import { useFundNames } from './composables/useFundNames'
import { usePortfolioChart } from './composables/usePortfolioChart'
import { usePortfolioMetrics } from './composables/usePortfolioMetrics'
import { usePortfolioSort } from './composables/usePortfolioSort'
import { useTheme } from './composables/useTheme'
import { downloadCsv, parsePortfolioCsv, readTextFile, serializePortfolioCsv } from './utils/csv'
import { getPresetRange } from './utils/dateRange'
import { formatDate, toDateMs } from './utils/format'
import { getCodeKey, getValidCodes, isFundCode, toActiveItems, toStoredItems } from './utils/items'
import { readApiVersion, readFundNameCache, readFundNameUrlCache, readPortfolio, writeApiVersion, writePortfolio } from './utils/storage'

// ---------- 状态 ----------
const activeTab = ref(localStorage.getItem('g001_active_tab') || 'portfolio')
let portfolioInitialized = false

const portfolioItems = ref([{ code: '015202', shares: 100 }])
const startDate = ref('')
const endDate = ref('')
const loading = ref(false)
const error = ref('')
const debugInfo = ref(null)
const portfolioData = ref(null)
const warnings = ref([])
const chartMode = ref('LJJZ')
const chartScale = ref('normalized')
const showTotalAmount = ref(true)
const sortKey = ref('')
const sortOrder = ref('')
const apiVersion = ref(readApiVersion() === 'v1' ? 'v1' : 'v2')
const positionImportDate = ref(formatDate(new Date()))
const importingPosition = ref(false)
const suppressFundNameWatch = ref(false)
const lastCodeSnapshot = ref([])
lastCodeSnapshot.value = portfolioItems.value.map(getCodeKey)

const { columnStyle, loadColumnWidths, startResize } = useColumnResize()
const { theme, toggleTheme, initTheme } = useTheme(() => rerenderChart())
const { fundNameMap, fundNameUrlMap, fetchFundNames, pruneFundNames } = useFundNames({
  getCurrentCodes: () => getValidCodes(portfolioItems.value),
  onFetched: () => savePortfolio()
})
const { setChartEl, renderChart, rerenderChart, handleResize } = usePortfolioChart({ portfolioData, chartMode, chartScale, theme })
const {
  fundNavEntryMap,
  fundUnitValueMap,
  portfolioMetrics,
  portfolioSummary,
  getFundReturnRate,
  getFundSharpe,
  getFundDrawdown,
  getFundDrawdownDays,
  getFundAmount
} = usePortfolioMetrics({ portfolioData, portfolioItems, startDate, endDate, chartMode })
const { sortedPortfolioItems, toggleSort } = usePortfolioSort({
  portfolioItems,
  sortKey,
  sortOrder,
  fundNameMap,
  fundUnitValueMap,
  getFundReturnRate,
  getFundSharpe,
  getFundDrawdown,
  getFundDrawdownDays
})

// ---------- 日期 ----------
const initDates = () => {
  const { start, end } = getPresetRange('1M')
  startDate.value = start
  endDate.value = end
}

const normalizeDateRange = () => {
  if (!startDate.value || !endDate.value) return
  const startMs = toDateMs(startDate.value)
  const endMs = toDateMs(endDate.value)
  if (startMs === null || endMs === null) return
  if (startMs > endMs) {
    const temp = startDate.value
    startDate.value = endDate.value
    endDate.value = temp
  }
}

// ---------- 持久化 ----------
const loadSavedPortfolio = () => {
  try {
    const data = readPortfolio()
    if (data === undefined) return false
    if (Array.isArray(data.items) && data.items.length) {
      portfolioItems.value = toStoredItems(data.items)
    }
    if (data.sort_key) sortKey.value = data.sort_key
    if (data.sort_order) sortOrder.value = data.sort_order
    if (data.fund_name_cache && typeof data.fund_name_cache === 'object') {
      fundNameMap.value = data.fund_name_cache
    } else {
      const cachedNames = readFundNameCache()
      if (cachedNames !== undefined) {
        fundNameMap.value = cachedNames
      }
    }
    if (data.fund_name_url_cache && typeof data.fund_name_url_cache === 'object') {
      fundNameUrlMap.value = data.fund_name_url_cache
    } else {
      const cachedUrls = readFundNameUrlCache()
      if (cachedUrls !== undefined) {
        fundNameUrlMap.value = cachedUrls
      }
    }
    return true
  } catch {
    return false
  }
}

const savePortfolio = () => {
  writePortfolio({
    items: toStoredItems(portfolioItems.value),
    start_date: startDate.value,
    end_date: endDate.value,
    sort_key: sortKey.value,
    sort_order: sortOrder.value,
    fund_name_cache: fundNameMap.value,
    fund_name_url_cache: fundNameUrlMap.value
  })
}

// ---------- CSV 导入导出 ----------
const exportCsv = () => {
  const csvContent = serializePortfolioCsv(portfolioItems.value)
  const datePart = formatDate(new Date()).replace(/-/g, '')
  downloadCsv(csvContent, `portfolio_${datePart}.csv`)
}

const importCsv = (eventOrFile) => {
  const file = eventOrFile?.target?.files?.[0] || eventOrFile
  if (!file) return
  readTextFile(file, (text) => {
    const items = parsePortfolioCsv(text)
    if (!items) return
    if (items.length) {
      suppressFundNameWatch.value = true
      portfolioItems.value = items
      fetchFundNames()
      savePortfolio()
      setTimeout(() => {
        suppressFundNameWatch.value = false
      }, 0)
    }
    if (eventOrFile?.target) {
      eventOrFile.target.value = ''
    }
  })
}

// ---------- 数据请求与条目操作 ----------
let latestRequestId = 0

const fetchData = async () => {
  const items = toActiveItems(portfolioItems.value)
  if (!items.length) {
    error.value = 'Enter at least one fund and shares.'
    return
  }
  savePortfolio()
  const requestId = ++latestRequestId
  loading.value = true
  error.value = ''
  debugInfo.value = null
  portfolioData.value = null
  warnings.value = []
  try {
    const response = await postPortfolio({
      items,
      startDate: startDate.value,
      endDate: endDate.value,
      apiVersion: apiVersion.value
    })
    if (requestId !== latestRequestId) return
    const data = response.data?.portfolio?.data || []
    debugInfo.value = response.data?.debug_info || response.data?.meta || null
    warnings.value = response.data?.warnings || []
    if (!data.length) {
      error.value = 'No data found.'
      return
    }
    portfolioData.value = response.data
    await nextTick()
    renderChart(data)
  } catch (err) {
    if (requestId !== latestRequestId) return
    const details = err?.response?.data?.details || []
    if (details.length) {
      error.value = `${err?.response?.data?.error || 'Request failed'}: ${details.map((item) => `${item.code}: ${item.error}`).join(', ')}`
    } else {
      error.value = err?.response?.data?.error || err?.message || 'Request failed'
    }
  } finally {
    if (requestId === latestRequestId) loading.value = false
  }
}

const addItem = () => {
  portfolioItems.value.push({ code: '', shares: 0 })
}

const removeItem = (index) => {
  if (portfolioItems.value.length === 1) return
  portfolioItems.value.splice(index, 1)
}

const clearItems = () => {
  portfolioItems.value = [{ code: '', shares: 0 }]
  portfolioData.value = null
  warnings.value = []
  error.value = ''
  fetchFundNames()
}

const setApiVersion = (version) => {
  if (version !== 'v1' && version !== 'v2') return
  if (apiVersion.value === version) return
  apiVersion.value = version
  writeApiVersion(version)
  if (toActiveItems(portfolioItems.value).length) {
    fetchData()
  }
}

const importLedgerPositions = async () => {
  if (importingPosition.value || !positionImportDate.value) return
  importingPosition.value = true
  error.value = ''
  try {
    const response = await getLedgerPositions(positionImportDate.value)
    const items = response.data?.items || []
    if (!items.length) {
      const minDate = response.data?.min_date
      const maxDate = response.data?.max_date
      const rangeHint = minDate && maxDate ? `（账本记录范围：${minDate} ~ ${maxDate}）` : ''
      error.value = `${positionImportDate.value} 无有效持仓记录${rangeHint}`
      return
    }
    suppressFundNameWatch.value = true
    const nextNameMap = { ...fundNameMap.value }
    items.forEach((it) => {
      if (it.fund_name) nextNameMap[it.fund_id] = it.fund_name
    })
    fundNameMap.value = nextNameMap
    portfolioItems.value = items.map((it) => ({ code: it.fund_id, shares: it.shares }))
    savePortfolio()
    const missing = items.map((it) => it.fund_id).filter((code) => !fundNameMap.value[code])
    if (missing.length) {
      fetchFundNames(missing)
    }
    setTimeout(() => {
      suppressFundNameWatch.value = false
    }, 0)
    await fetchData()
  } catch (err) {
    error.value = err?.response?.data?.detail || err?.response?.data?.error || err?.message || '导入仓位失败'
  } finally {
    importingPosition.value = false
  }
}

// ---------- 生命周期与监听 ----------
const ensurePortfolioInitialized = () => {
  if (portfolioInitialized) return
  portfolioInitialized = true
  fetchData()
  fetchFundNames()
}

watch(activeTab, (val) => {
  localStorage.setItem('g001_active_tab', val)
  if (val === 'portfolio') {
    if (!portfolioInitialized) {
      ensurePortfolioInitialized()
    } else {
      nextTick(() => rerenderChart())
    }
  }
})

onMounted(() => {
  initDates()
  loadSavedPortfolio()
  loadColumnWidths()
  initTheme()
  if (activeTab.value === 'portfolio') {
    ensurePortfolioInitialized()
  }
  window.addEventListener('resize', handleResize)
})

watch([portfolioItems, startDate, endDate, sortKey, sortOrder], () => {
  savePortfolio()
}, { deep: true })

watch([startDate, endDate], () => {
  normalizeDateRange()
})

watch(portfolioItems, (nextItems) => {
  const nextCodeList = nextItems.map(getCodeKey)
  if (suppressFundNameWatch.value) {
    lastCodeSnapshot.value = nextCodeList
    return
  }
  const prevCodeList = lastCodeSnapshot.value || []
  const nextCodes = Array.from(new Set(getValidCodes(nextItems)))
  const prevCodes = Array.from(new Set(prevCodeList.filter(isFundCode)))
  const nextSet = new Set(nextCodes)
  const prevSet = new Set(prevCodes)
  const removed = prevCodes.filter((code) => !nextSet.has(code))
  if (removed.length) {
    pruneFundNames(nextSet)
    savePortfolio()
  }
  const newlyCompleted = nextCodeList
    .map((code, index) => {
      const prevCode = prevCodeList[index] || ''
      if (!isFundCode(code)) return null
      if (code === prevCode) return null
      return code
    })
    .filter(Boolean)
  if (newlyCompleted.length) {
    const missing = Array.from(new Set(newlyCompleted))
      .filter((code) => !fundNameMap.value[code])
    if (missing.length) {
      fetchFundNames(missing)
    }
  }
  lastCodeSnapshot.value = nextCodeList
}, { deep: true })

// ---------- 子组件视图状态 ----------
// 每个对象只创建一次: 子组件自行读取字段, 依赖记在子组件上, App 不因此重渲染
const headerState = reactive({ theme, toggleTheme })
const chartState = reactive({ chartMode, chartScale, metrics: portfolioMetrics, setChartEl })
const formState = reactive({ startDate, endDate, loading, calculate: fetchData, apiVersion, setApiVersion })
const summaryState = reactive({ summary: portfolioSummary, showTotalAmount })
const tableState = reactive({
  items: portfolioItems,
  entries: sortedPortfolioItems,
  showTotalAmount,
  sortKey,
  sortOrder,
  toggleSort,
  columnStyle,
  startResize,
  fundNameMap,
  fundNavEntryMap,
  getFundAmount,
  getFundReturnRate,
  getFundSharpe,
  getFundDrawdown,
  getFundDrawdownDays,
  addItem,
  removeItem,
  clearItems,
  exportCsv,
  importCsv,
  positionImportDate,
  importingPosition,
  importLedgerPositions
})
</script>

<template>
  <div class="page">
    <AppHeader :state="headerState" />
    <div class="nav-tabs">
      <button
        class="nav-tab-btn"
        :class="{ active: activeTab === 'portfolio' }"
        @click="activeTab = 'portfolio'"
      >
        组合回测
      </button>
      <button
        class="nav-tab-btn"
        :class="{ active: activeTab === 'holdings-insights' }"
        @click="activeTab = 'holdings-insights'"
      >
        持仓洞察
      </button>
      <button
        class="nav-tab-btn"
        :class="{ active: activeTab === 'ledger' }"
        @click="activeTab = 'ledger'"
      >
        交易流水与持仓
      </button>
    </div>

    <template v-if="activeTab === 'portfolio'">
      <FundSearch />
      <ChartCard :state="chartState" />
      <div class="panel">
        <PortfolioForm :state="formState" />
        <PortfolioSummary :state="summaryState" />
        <PortfolioTable :state="tableState" />
        <div v-if="error" class="error">{{ error }}</div>
      </div>
      <HoldingsAnalysis
        :portfolio-items="portfolioItems"
        :fund-name-map="fundNameMap"
        :fund-unit-value-map="fundUnitValueMap"
        :show-total-amount="showTotalAmount"
        :theme="theme"
      />
      <WarningPanel v-if="warnings.length" :warnings="warnings" />
      <DebugPanel v-if="debugInfo" :info="debugInfo" />
    </template>

    <HoldingsInsightsTab v-else-if="activeTab === 'holdings-insights'" :theme="theme" />
    <FundLedgerTab v-else :theme="theme" />
  </div>
</template>

<style scoped>
.nav-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 16px;
  border-bottom: 1px solid var(--border);
  padding-bottom: 10px;
}
.nav-tab-btn {
  background: var(--chip-bg);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 18px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
}
.nav-tab-btn:hover {
  border-color: var(--primary);
  color: var(--primary);
}
.nav-tab-btn.active {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
  font-weight: 600;
}
</style>
