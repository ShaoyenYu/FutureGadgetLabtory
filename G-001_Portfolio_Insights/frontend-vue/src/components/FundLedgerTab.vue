<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  getLedgerFundChart,
  getLedgerPortfolioChart,
  getLedgerSummary,
  getLedgerTransactions,
  postLedgerSync
} from '../api/client'
import { enhanceDateRange } from '../utils/dateRangePicker'
import { formatDate } from '../utils/format'
import FundTradeChart from './FundTradeChart.vue'
import PortfolioLedgerChart from './PortfolioLedgerChart.vue'
import '../date-range.css'

const props = defineProps({
  theme: { type: String, default: 'light' }
})

const CATEGORY_OPTIONS = [
  { key: 'dca', label: '定投' },
  { key: 'purchase', label: '申购' },
  { key: 'transfer_in', label: '转入' },
  { key: 'redeem', label: '赎回' },
  { key: 'transfer_out', label: '转出' },
  { key: 'dividend', label: '分红' },
  { key: 'other', label: '其他' }
]

const CATEGORY_LABELS = {
  dca: '定投',
  purchase: '申购',
  transfer_in: '转入',
  redeem: '赎回',
  transfer_out: '转出',
  dividend: '分红',
  other: '其他'
}

// ---------- 筛选与状态 ----------
const dateRangeRef = ref(null)
const todayStr = formatDate(new Date())
const startDate = ref('')
const endDate = ref('')
const selectedCategories = ref([]) // empty = all
const selectedFundFilter = ref('')
const includeFailed = ref(false)
const keyword = ref('')

const loading = ref(false)
const syncing = ref(false)
const error = ref('')
const syncMessage = ref('')

const summaryData = ref(null)
const txData = ref({ total: 0, page: 1, page_size: 50, items: [] })
const txPage = ref(1)
const txLoading = ref(false)

// ---------- 图表状态 ----------
const chartMode = ref('single') // 'single' | 'portfolio' | 'grid'
const selectedChartFundId = ref('')
const showSharesOverlay = ref(true)
const singleChartData = ref(null)
const singleChartLoading = ref(false)
const portfolioChartData = ref(null)
const portfolioChartLoading = ref(false)
const portfolioRightAxis = ref('pnl') // 'pnl' | 'return'
const showCapitalOverlay = ref(true)

const loadIntSetting = (key, fallback, min, max) => {
  try {
    const raw = localStorage.getItem(key)
    if (raw === null) return fallback
    const parsed = parseInt(raw, 10)
    if (!Number.isFinite(parsed)) return fallback
    return Math.min(max, Math.max(min, parsed))
  } catch {
    return fallback
  }
}

const gridPage = ref(1)
const gridColumns = ref(loadIntSetting('g001_ledger_grid_cols', 3, 1, 6))
const gridPageSize = ref(loadIntSetting('g001_ledger_grid_page_size', 20, 1, 100))
const gridCharts = ref({}) // fund_id -> chartData
const gridLoading = ref(false)

// ---------- 排序 ----------
const sortKey = ref('market_value')
const sortOrder = ref('desc')

const toggleSort = (key) => {
  if (sortKey.value === key) {
    sortOrder.value = sortOrder.value === 'desc' ? 'asc' : 'desc'
  } else {
    sortKey.value = key
    sortOrder.value = 'desc'
  }
}

const sortIndicator = (key) => {
  if (sortKey.value !== key) return ''
  return sortOrder.value === 'desc' ? ' ↓' : ' ↑'
}

// ---------- 格式化 ----------
const fmtMoney = (val) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '--'
  return `¥${Number(val).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

const fmtNum = (val, digits = 2) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '--'
  return Number(val).toLocaleString('zh-CN', { minimumFractionDigits: digits, maximumFractionDigits: digits })
}

const fmtSignedMoney = (val) => {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return '--'
  const num = Number(val)
  const prefix = num > 0 ? '+' : ''
  return `${prefix}${fmtMoney(num)}`
}

// ---------- 计算属性 ----------
const dateBounds = computed(() => summaryData.value?.date_bounds || {})
const overview = computed(() => summaryData.value?.overview || {})
const fundsOptions = computed(() => summaryData.value?.funds_options || [])
const rawHoldings = computed(() => summaryData.value?.holdings || [])

const sortedHoldings = computed(() => {
  const list = [...rawHoldings.value]
  const key = sortKey.value
  const dir = sortOrder.value === 'asc' ? 1 : -1
  list.sort((a, b) => {
    const va = a[key] ?? -Infinity
    const vb = b[key] ?? -Infinity
    if (typeof va === 'string' && typeof vb === 'string') {
      return va.localeCompare(vb) * dir
    }
    return (Number(va) - Number(vb)) * dir
  })
  return list
})

const selectedHoldingSummary = computed(() => {
  return rawHoldings.value.find((h) => h.fund_id === selectedChartFundId.value) || null
})

const totalGridPages = computed(() => Math.max(1, Math.ceil(sortedHoldings.value.length / gridPageSize.value)))

const pagedGridHoldings = computed(() => {
  const start = (gridPage.value - 1) * gridPageSize.value
  return sortedHoldings.value.slice(start, start + gridPageSize.value)
})

const totalTxPages = computed(() => Math.max(1, Math.ceil((txData.value?.total || 0) / (txData.value?.page_size || 50))))

// ---------- 数据加载 ----------
const buildSummaryParams = () => ({
  start_date: startDate.value || undefined,
  end_date: endDate.value || undefined,
  fund_ids: selectedFundFilter.value || undefined,
  categories: selectedCategories.value.length ? selectedCategories.value.join(',') : undefined,
  include_failed: includeFailed.value
})

const fetchSummary = async () => {
  loading.value = true
  error.value = ''
  try {
    const resp = await getLedgerSummary(buildSummaryParams())
    summaryData.value = resp.data
    if (!startDate.value && resp.data?.date_bounds?.effective_start) {
      startDate.value = resp.data.date_bounds.effective_start
    }
    if (!endDate.value && resp.data?.date_bounds?.effective_end) {
      endDate.value = resp.data.date_bounds.effective_end
    }
    const holdings = resp.data?.holdings || []
    if (holdings.length) {
      const exists = holdings.some((h) => h.fund_id === selectedChartFundId.value)
      if (!exists) {
        selectedChartFundId.value = holdings[0].fund_id
      }
    } else {
      selectedChartFundId.value = ''
      singleChartData.value = null
    }
  } catch (err) {
    error.value = err?.response?.data?.detail || err?.message || '加载账本汇总失败'
  } finally {
    loading.value = false
  }
}

const fetchTransactions = async () => {
  txLoading.value = true
  try {
    const resp = await getLedgerTransactions({
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined,
      fund_id: selectedFundFilter.value || undefined,
      categories: selectedCategories.value.length ? selectedCategories.value.join(',') : undefined,
      status: includeFailed.value ? 'all' : '成功',
      keyword: keyword.value.trim() || undefined,
      page: txPage.value,
      page_size: 50
    })
    txData.value = resp.data
  } catch (err) {
    error.value = err?.response?.data?.detail || err?.message || '加载交易明细失败'
  } finally {
    txLoading.value = false
  }
}

const fetchSingleChart = async () => {
  if (!selectedChartFundId.value) {
    singleChartData.value = null
    return
  }
  singleChartLoading.value = true
  try {
    const resp = await getLedgerFundChart(selectedChartFundId.value, {
      start_date: startDate.value || undefined,
      end_date: endDate.value || undefined
    })
    singleChartData.value = resp.data
  } catch {
    singleChartData.value = null
  } finally {
    singleChartLoading.value = false
  }
}

const fetchPortfolioChart = async () => {
  portfolioChartLoading.value = true
  try {
    const resp = await getLedgerPortfolioChart(buildSummaryParams())
    portfolioChartData.value = resp.data
  } catch {
    portfolioChartData.value = null
  } finally {
    portfolioChartLoading.value = false
  }
}

const fetchGridCharts = async () => {
  const targets = pagedGridHoldings.value
  if (!targets.length) {
    gridCharts.value = {}
    return
  }
  const missing = targets.filter((h) => !gridCharts.value[h.fund_id])
  if (!missing.length) return
  gridLoading.value = true
  try {
    const next = { ...gridCharts.value }
    const batchSize = 6
    for (let i = 0; i < missing.length; i += batchSize) {
      const batch = missing.slice(i, i + batchSize)
      const entries = await Promise.all(
        batch.map(async (h) => {
          try {
            const resp = await getLedgerFundChart(h.fund_id, {
              start_date: startDate.value || undefined,
              end_date: endDate.value || undefined
            })
            return [h.fund_id, resp.data]
          } catch {
            return [h.fund_id, null]
          }
        })
      )
      for (const [fid, data] of entries) {
        if (data) next[fid] = data
      }
    }
    gridCharts.value = next
  } finally {
    gridLoading.value = false
  }
}

const refreshAll = async () => {
  txPage.value = 1
  gridPage.value = 1
  gridCharts.value = {}
  await fetchSummary()
  const chartTask = chartMode.value === 'single'
    ? fetchSingleChart()
    : chartMode.value === 'portfolio'
      ? fetchPortfolioChart()
      : fetchGridCharts()
  await Promise.all([
    fetchTransactions(),
    chartTask
  ])
}

const triggerSync = async () => {
  syncing.value = true
  syncMessage.value = ''
  error.value = ''
  try {
    const resp = await postLedgerSync()
    const d = resp.data
    syncMessage.value = `已同步 ${d.transactions_upserted} 条交易记录、${d.matched_funds} 只基金、${d.nav_rows_synced} 条净值` +
      (d.unmatched_names?.length ? `（未匹配 ${d.unmatched_names.length} 只）` : '')
    await refreshAll()
  } catch (err) {
    error.value = err?.response?.data?.detail || err?.message || '同步失败'
  } finally {
    syncing.value = false
  }
}

// ---------- 交互 ----------
const toggleCategory = (key) => {
  const idx = selectedCategories.value.indexOf(key)
  if (idx >= 0) {
    selectedCategories.value.splice(idx, 1)
  } else {
    selectedCategories.value.push(key)
  }
  refreshAll()
}

const normalizeDateInput = (val) => {
  const s = String(val || '').trim().replace(/[/.]/g, '-')
  if (!s) return ''
  if (!/^\d{4}-\d{2}-\d{2}$/.test(s)) return null
  const dt = new Date(`${s}T00:00:00`)
  if (Number.isNaN(dt.getTime()) || formatDate(dt) !== s) return null
  return s
}

const onDateRangeChange = () => {
  const normStart = normalizeDateInput(startDate.value)
  const normEnd = normalizeDateInput(endDate.value)
  if (normStart === null || normEnd === null) return
  let s = normStart
  let e = normEnd
  if (s && e && s > e) {
    const tmp = s
    s = e
    e = tmp
  }
  startDate.value = s
  endDate.value = e
  refreshAll()
}

const clampInt = (val, fallback, min, max) => {
  const n = parseInt(val, 10)
  if (!Number.isFinite(n)) return fallback
  return Math.min(max, Math.max(min, n))
}

const onGridColumnsChange = (event) => {
  const next = clampInt(event.target.value, gridColumns.value, 1, 6)
  gridColumns.value = next
  event.target.value = String(next)
}

const onGridPageSizeChange = (event) => {
  const next = clampInt(event.target.value, gridPageSize.value, 1, 100)
  gridPageSize.value = next
  event.target.value = String(next)
}

const applyQuickRange = (preset) => {
  const maxEnd = dateBounds.value.latest_nav_date || dateBounds.value.max_date || formatDate(new Date())
  const minStart = dateBounds.value.min_date || '2026-01-01'
  const endDt = new Date(`${maxEnd}T00:00:00`)

  if (preset === 'ALL') {
    startDate.value = minStart
    endDate.value = maxEnd
  } else if (preset === '1M') {
    const s = new Date(endDt)
    s.setMonth(s.getMonth() - 1)
    startDate.value = formatDate(s)
    endDate.value = maxEnd
  } else if (preset === '3M') {
    const s = new Date(endDt)
    s.setMonth(s.getMonth() - 3)
    startDate.value = formatDate(s)
    endDate.value = maxEnd
  } else if (preset === '6M') {
    const s = new Date(endDt)
    s.setMonth(s.getMonth() - 6)
    startDate.value = formatDate(s)
    endDate.value = maxEnd
  } else if (preset === 'YTD') {
    startDate.value = `${endDt.getFullYear()}-01-01`
    endDate.value = maxEnd
  }
  refreshAll()
}

const handleKeydown = (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey) return
  const tag = e.target?.tagName
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || e.target?.isContentEditable) return
  if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return

  if (chartMode.value === 'grid' && totalGridPages.value > 1) {
    if (e.key === 'ArrowLeft' && gridPage.value > 1) {
      e.preventDefault()
      gridPage.value--
    } else if (e.key === 'ArrowRight' && gridPage.value < totalGridPages.value) {
      e.preventDefault()
      gridPage.value++
    }
  } else if (chartMode.value === 'single' && sortedHoldings.value.length > 1) {
    const idx = sortedHoldings.value.findIndex((h) => h.fund_id === selectedChartFundId.value)
    if (e.key === 'ArrowLeft' && idx > 0) {
      e.preventDefault()
      selectedChartFundId.value = sortedHoldings.value[idx - 1].fund_id
    } else if (e.key === 'ArrowRight' && idx >= 0 && idx < sortedHoldings.value.length - 1) {
      e.preventDefault()
      selectedChartFundId.value = sortedHoldings.value[idx + 1].fund_id
    }
  }
}

const selectFundFromRow = (fundId) => {
  selectedChartFundId.value = fundId
  chartMode.value = 'single'
}

watch(selectedChartFundId, () => {
  if (chartMode.value === 'single') fetchSingleChart()
})

watch(chartMode, (mode) => {
  if (mode === 'single') fetchSingleChart()
  else if (mode === 'portfolio') fetchPortfolioChart()
  else fetchGridCharts()
})

watch(gridPage, () => {
  if (chartMode.value === 'grid') fetchGridCharts()
})

watch(gridColumns, (val) => {
  const clamped = clampInt(val, 3, 1, 6)
  if (clamped !== val) {
    gridColumns.value = clamped
    return
  }
  try {
    localStorage.setItem('g001_ledger_grid_cols', String(clamped))
  } catch {}
})

watch(gridPageSize, (val) => {
  const clamped = clampInt(val, 20, 1, 100)
  if (clamped !== val) {
    gridPageSize.value = clamped
    return
  }
  try {
    localStorage.setItem('g001_ledger_grid_page_size', String(clamped))
  } catch {}
  gridPage.value = 1
  if (chartMode.value === 'grid') fetchGridCharts()
})

watch(txPage, () => {
  fetchTransactions()
})

onMounted(() => {
  if (dateRangeRef.value) enhanceDateRange(dateRangeRef.value)
  window.addEventListener('keydown', handleKeydown)
  refreshAll()
})

onBeforeUnmount(() => {
  window.removeEventListener('keydown', handleKeydown)
})
</script>

<template>
  <div class="ledger-tab">
    <!-- 筛选与同步栏 -->
    <div class="panel ledger-filter-panel">
      <div class="filter-row">
        <div class="filter-group">
          <span class="filter-label">时间范围</span>
          <div class="quick-range-btns">
            <button class="chip-btn" @click="applyQuickRange('ALL')">全部</button>
            <button class="chip-btn" @click="applyQuickRange('1M')">近1月</button>
            <button class="chip-btn" @click="applyQuickRange('3M')">近3月</button>
            <button class="chip-btn" @click="applyQuickRange('6M')">近6月</button>
            <button class="chip-btn" @click="applyQuickRange('YTD')">今年以来</button>
          </div>
          <div ref="dateRangeRef" class="date-range ledger-date-range">
            <input
              v-model="startDate"
              type="text"
              data-date-input
              class="ledger-date-input"
              placeholder="yyyy-MM-dd"
              maxlength="10"
              autocomplete="off"
              :max="todayStr"
              aria-label="开始日期"
              @change="onDateRangeChange"
              @keyup.enter="onDateRangeChange"
            />
            <span class="range-sep">至</span>
            <input
              v-model="endDate"
              type="text"
              data-date-input
              class="ledger-date-input"
              placeholder="yyyy-MM-dd"
              maxlength="10"
              autocomplete="off"
              :max="todayStr"
              aria-label="结束日期"
              @change="onDateRangeChange"
              @keyup.enter="onDateRangeChange"
            />
          </div>
        </div>

        <div class="filter-group">
          <span class="filter-label">基金筛选</span>
          <select v-model="selectedFundFilter" class="select-input" @change="refreshAll">
            <option value="">全部基金 ({{ fundsOptions.length }})</option>
            <option v-for="f in fundsOptions" :key="f.fund_id" :value="f.fund_id">
              {{ f.fund_id }} {{ f.fund_name }} ({{ f.tx_count }}笔)
            </option>
          </select>
        </div>

        <div class="filter-group actions-right">
          <label class="toggle-check">
            <input v-model="includeFailed" type="checkbox" @change="refreshAll" />
            <span>含失败记录</span>
          </label>
          <button class="primary-btn" :disabled="syncing" @click="triggerSync">
            {{ syncing ? '同步中...' : '同步最新数据' }}
          </button>
        </div>
      </div>

      <div class="filter-row secondary-row">
        <div class="filter-group">
          <span class="filter-label">交易类型</span>
          <button
            v-for="cat in CATEGORY_OPTIONS"
            :key="cat.key"
            class="cat-chip"
            :class="[`cat-${cat.key}`, { active: selectedCategories.includes(cat.key) }]"
            @click="toggleCategory(cat.key)"
          >
            {{ cat.label }}
          </button>
          <button
            v-if="selectedCategories.length"
            class="chip-btn"
            @click="selectedCategories = []; refreshAll()"
          >
            清除类型
          </button>
        </div>
        <div class="muted sync-meta-text">
          数据区间: {{ dateBounds.min_date || '--' }} ~ {{ dateBounds.max_date || '--' }}
          | 净值最新: {{ dateBounds.latest_nav_date || '--' }}
          | 总记录: {{ dateBounds.total_records || 0 }}
        </div>
      </div>

      <div v-if="syncMessage" class="banner success">{{ syncMessage }}</div>
      <div v-if="error" class="banner danger">{{ error }}</div>
    </div>

    <!-- KPI 汇总卡片 -->
    <div class="kpi-grid">
      <div class="kpi-card">
        <div class="kpi-label">期末持仓市值</div>
        <div class="kpi-value">{{ fmtMoney(overview.market_value) }}</div>
        <div class="kpi-sub">持仓基金 {{ overview.holding_fund_count || 0 }} / {{ overview.fund_count || 0 }} 只</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">区间总投入</div>
        <div class="kpi-value">{{ fmtMoney(overview.total_invested) }}</div>
        <div class="kpi-sub">
          定投 {{ fmtMoney(overview.dca_amount) }} ({{ overview.dca_count || 0 }}笔)
          · 申购 {{ fmtMoney(overview.purchase_amount) }} ({{ overview.purchase_count || 0 }}笔)
          <template v-if="overview.transfer_in_count > 0">
            · 转入 {{ fmtMoney(overview.transfer_in_amount) }} ({{ overview.transfer_in_count }}笔)
          </template>
        </div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">区间累计赎回</div>
        <div class="kpi-value">{{ fmtMoney((overview.redeem_amount || 0) + (overview.transfer_out_amount || 0)) }}</div>
        <div class="kpi-sub">
          共 {{ overview.redeem_count || 0 }} 笔
          <template v-if="overview.transfer_out_count > 0">
            · 转出 {{ fmtMoney(overview.transfer_out_amount) }} ({{ overview.transfer_out_count }}笔)
          </template>
          · 净投入 {{ fmtMoney(overview.net_invested) }}
        </div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">区间分红折算</div>
        <div class="kpi-value">{{ fmtMoney(overview.dividend_value) }}</div>
        <div class="kpi-sub">共 {{ overview.dividend_count || 0 }} 次分红 · 手续费 {{ fmtMoney(overview.total_fee) }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">区间投资盈亏</div>
        <div class="kpi-value" :class="(overview.total_pnl || 0) >= 0 ? 'pos' : 'neg'">
          {{ fmtSignedMoney(overview.total_pnl) }}
        </div>
        <div class="kpi-sub" :class="(overview.return_rate || 0) >= 0 ? 'pos' : 'neg'">
          收益率 {{ overview.return_rate !== null && overview.return_rate !== undefined ? `${overview.return_rate > 0 ? '+' : ''}${overview.return_rate}%` : '--' }}
          <span v-if="overview.start_market_value > 0" class="muted">
            · 期初市值 {{ fmtMoney(overview.start_market_value) }}
          </span>
        </div>
      </div>
    </div>

    <!-- 单基金 / 多基金交易标注折线图 -->
    <div class="panel">
      <div class="section-header">
        <div class="section-title-group">
          <span class="section-title">{{ chartMode === 'portfolio' ? '持仓基金整体走势与盈亏' : '交易记录' }}</span>
          <span v-if="chartMode !== 'portfolio'" class="muted legend-hint">
            <i class="dot dot-dca"></i>定投(基础)
            <i class="dot dot-purchase"></i>申购(凸显)
            <i class="dot dot-redeem"></i>赎回(凸显)
            <i class="dot dot-dividend"></i>分红(凸显)
          </span>
        </div>
        <div class="section-controls">
          <label v-if="chartMode === 'single'" class="toggle-check">
            <input v-model="showSharesOverlay" type="checkbox" />
            <span>叠加持仓份额</span>
          </label>
          <select v-if="chartMode === 'single'" v-model="selectedChartFundId" class="select-input">
            <option v-for="h in sortedHoldings" :key="h.fund_id" :value="h.fund_id">
              {{ h.fund_id }} {{ h.fund_name }}
            </option>
          </select>
          <template v-if="chartMode === 'portfolio'">
            <label class="toggle-check">
              <input v-model="showCapitalOverlay" type="checkbox" />
              <span>叠加净投入基准</span>
            </label>
            <div class="mode-switch">
              <button
                class="chip-btn"
                :class="{ active: portfolioRightAxis === 'pnl' }"
                @click="portfolioRightAxis = 'pnl'"
              >
                累计盈亏(¥)
              </button>
              <button
                class="chip-btn"
                :class="{ active: portfolioRightAxis === 'return' }"
                @click="portfolioRightAxis = 'return'"
              >
                累计收益率(%)
              </button>
            </div>
          </template>
          <template v-if="chartMode === 'grid'">
            <label class="grid-setting-label">
              <span>列数</span>
              <input
                :value="gridColumns"
                type="number"
                min="1"
                max="6"
                step="1"
                class="grid-setting-input"
                @change="onGridColumnsChange"
                @keyup.enter="$event.target.blur()"
              />
            </label>
            <label class="grid-setting-label">
              <span>每页</span>
              <input
                :value="gridPageSize"
                type="number"
                min="1"
                max="100"
                step="1"
                list="grid-page-size-presets"
                class="grid-setting-input"
                @change="onGridPageSizeChange"
                @keyup.enter="$event.target.blur()"
              />
              <datalist id="grid-page-size-presets">
                <option value="6" />
                <option value="9" />
                <option value="12" />
                <option value="20" />
                <option value="30" />
                <option value="50" />
              </datalist>
            </label>
          </template>
          <div class="mode-switch">
            <button
              class="chip-btn"
              :class="{ active: chartMode === 'single' }"
              @click="chartMode = 'single'"
            >
              单基金详图
            </button>
            <button
              class="chip-btn"
              :class="{ active: chartMode === 'portfolio' }"
              @click="chartMode = 'portfolio'"
            >
              整体持仓图
            </button>
            <button
              class="chip-btn"
              :class="{ active: chartMode === 'grid' }"
              @click="chartMode = 'grid'"
            >
              多基金网格
            </button>
          </div>
        </div>
      </div>

      <div v-if="chartMode === 'single'">
        <div v-if="singleChartLoading" class="empty-state">加载净值与交易图表...</div>
        <div v-else-if="!singleChartData" class="empty-state">暂无可展示的基金图表数据</div>
        <div v-else>
          <div class="single-chart-title">
            <b>{{ singleChartData.fund_id }} {{ singleChartData.fund_name }}</b>
            <span
              v-if="singleChartData.has_pre_period_position"
              class="warn-tag"
              title="存在采集窗口之前的历史底仓，已按最小份额缺口反推期初份额并按期初净值估值"
            >
              含历史底仓
            </span>
          </div>
          <FundTradeChart
            :chart-data="singleChartData"
            :holding-summary="selectedHoldingSummary"
            :theme="theme"
            :show-shares="showSharesOverlay"
            :height="400"
          />
        </div>
      </div>

      <div v-else-if="chartMode === 'portfolio'">
        <div v-if="portfolioChartLoading" class="empty-state">加载整体持仓与盈亏图表...</div>
        <div v-else-if="!portfolioChartData || !portfolioChartData.dates?.length" class="empty-state">暂无可展示的整体持仓图表数据</div>
        <div v-else>
          <div class="single-chart-title">
            <b>持仓基金整体走势</b>
            <span v-if="portfolioChartData.has_pre_period_position" class="warn-tag" title="部分基金存在采集窗口之前的历史底仓，已按最小份额缺口反推期初市值并计入基准">
              含历史底仓
            </span>
          </div>
          <PortfolioLedgerChart
            :chart-data="portfolioChartData"
            :overview="overview"
            :theme="theme"
            :right-axis-mode="portfolioRightAxis"
            :show-capital="showCapitalOverlay"
            :height="400"
          />
        </div>
      </div>

      <div v-else>
        <div v-if="gridLoading" class="empty-state">加载多基金图表网格...</div>
        <div v-else-if="!pagedGridHoldings.length" class="empty-state">暂无匹配基金</div>
        <div
          v-else
          class="chart-grid"
          :style="{ gridTemplateColumns: `repeat(${gridColumns}, minmax(0, 1fr))` }"
        >
          <div v-for="h in pagedGridHoldings" :key="h.fund_id" class="grid-chart-card">
            <div class="grid-card-head">
              <a href="javascript:void(0)" class="fund-link" @click="selectFundFromRow(h.fund_id)">
                {{ h.fund_id }} {{ h.fund_name }}
              </a>
              <span v-if="h.has_pre_period_position" class="warn-tag">含历史底仓</span>
            </div>
            <FundTradeChart
              v-if="gridCharts[h.fund_id]"
              :chart-data="gridCharts[h.fund_id]"
              :holding-summary="h"
              :theme="theme"
              :compact="true"
              :height="240"
            />
            <div v-else class="empty-state small">暂无净值数据</div>
          </div>
        </div>
        <div v-if="sortedHoldings.length > 0" class="pagination-bar">
          <button class="chip-btn" :disabled="gridPage <= 1" @click="gridPage--">上一页</button>
          <span class="muted">第 {{ gridPage }} / {{ totalGridPages }} 页 (共 {{ sortedHoldings.length }} 只基金 · ←/→ 翻页)</span>
          <button class="chip-btn" :disabled="gridPage >= totalGridPages" @click="gridPage++">下一页</button>
        </div>
      </div>
    </div>

    <!-- 持仓与盈亏明细表 -->
    <div class="panel">
      <div class="section-header">
        <span class="section-title">持仓与盈亏统计 ({{ sortedHoldings.length }} 只基金)</span>
        <span class="muted">点击任意基金行可在上方详图中查看其交易标注</span>
      </div>
      <div class="table-scroll">
        <table class="ledger-table">
          <thead>
            <tr>
              <th @click="toggleSort('fund_id')">代码{{ sortIndicator('fund_id') }}</th>
              <th @click="toggleSort('fund_name')">基金名称{{ sortIndicator('fund_name') }}</th>
              <th class="num" @click="toggleSort('holding_shares')">当前份额{{ sortIndicator('holding_shares') }}</th>
              <th class="num" @click="toggleSort('latest_nav')">参考净值{{ sortIndicator('latest_nav') }}</th>
              <th class="num" @click="toggleSort('market_value')">持仓市值{{ sortIndicator('market_value') }}</th>
              <th class="num" @click="toggleSort('dca_amount')">定投(额/笔){{ sortIndicator('dca_amount') }}</th>
              <th class="num" @click="toggleSort('purchase_amount')">申购(额/笔){{ sortIndicator('purchase_amount') }}</th>
              <th class="num" @click="toggleSort('redeem_amount')">赎回(额/笔){{ sortIndicator('redeem_amount') }}</th>
              <th class="num" @click="toggleSort('dividend_value')">分红(份/额){{ sortIndicator('dividend_value') }}</th>
              <th class="num" @click="toggleSort('net_invested')">净投入{{ sortIndicator('net_invested') }}</th>
              <th class="num" @click="toggleSort('total_pnl')">区间盈亏{{ sortIndicator('total_pnl') }}</th>
              <th class="num" @click="toggleSort('return_rate')">收益率{{ sortIndicator('return_rate') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="h in sortedHoldings"
              :key="h.fund_id"
              :class="{ selected: h.fund_id === selectedChartFundId }"
              @click="selectFundFromRow(h.fund_id)"
            >
              <td class="mono">{{ h.fund_id }}</td>
              <td>
                <div class="fund-name-cell">
                  <span>{{ h.fund_name }}</span>
                  <span
                    v-if="h.has_pre_period_position"
                    class="warn-tag"
                    :title="`已按最小份额缺口反推历史底仓 ${fmtNum(h.inferred_opening_shares)} 份，期初市值 ${fmtMoney(h.start_market_value)}`"
                  >
                    含历史底仓
                  </span>
                </div>
              </td>
              <td class="num">{{ fmtNum(h.holding_shares) }}</td>
              <td class="num">
                <div>{{ h.latest_nav !== null ? Number(h.latest_nav).toFixed(4) : '--' }}</div>
                <div class="sub-cell">{{ h.latest_nav_date || '' }}</div>
              </td>
              <td class="num"><b>{{ fmtMoney(h.market_value) }}</b></td>
              <td class="num">
                <div>{{ fmtMoney(h.dca_amount) }}</div>
                <div class="sub-cell">{{ h.dca_count }} 笔</div>
              </td>
              <td class="num">
                <div>{{ fmtMoney((h.purchase_amount || 0) + (h.transfer_in_amount || 0)) }}</div>
                <div class="sub-cell">
                  {{ h.purchase_count }} 笔
                  <template v-if="h.transfer_in_count > 0">
                    · 转入 {{ fmtMoney(h.transfer_in_amount) }} ({{ h.transfer_in_count }}笔)
                  </template>
                </div>
              </td>
              <td class="num">
                <div>{{ fmtMoney(h.redeem_amount) }}</div>
                <div class="sub-cell">{{ h.redeem_count }} 笔</div>
              </td>
              <td class="num">
                <div>{{ fmtNum(h.dividend_shares) }} 份</div>
                <div class="sub-cell">{{ fmtMoney(h.dividend_value) }} ({{ h.dividend_count }}次)</div>
              </td>
              <td class="num">{{ fmtMoney(h.net_invested) }}</td>
              <td class="num" :class="h.total_pnl >= 0 ? 'pos' : 'neg'">
                <b>{{ fmtSignedMoney(h.total_pnl) }}</b>
              </td>
              <td class="num" :class="(h.return_rate || 0) >= 0 ? 'pos' : 'neg'">
                {{ h.return_rate !== null ? `${h.return_rate > 0 ? '+' : ''}${h.return_rate}%` : '--' }}
              </td>
            </tr>
            <tr v-if="!sortedHoldings.length">
              <td colspan="12" class="empty-state">当前筛选条件下暂无持仓或交易记录</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <!-- 交易流水明细表 -->
    <div class="panel">
      <div class="section-header">
        <span class="section-title">交易流水明细 (共 {{ txData.total || 0 }} 条)</span>
        <div class="section-controls">
          <input
            v-model="keyword"
            type="text"
            class="search-input"
            placeholder="搜索基金名称 / 代码 / 合同号"
            @keyup.enter="txPage = 1; fetchTransactions()"
          />
          <button class="chip-btn" @click="txPage = 1; fetchTransactions()">搜索</button>
        </div>
      </div>

      <div class="table-scroll">
        <table class="ledger-table">
          <thead>
            <tr>
              <th>交易日期</th>
              <th>确认日期</th>
              <th>代码</th>
              <th>基金名称</th>
              <th>类型</th>
              <th>状态</th>
              <th class="num">净值</th>
              <th class="num">确认份额</th>
              <th class="num">手续费</th>
              <th class="num">金额</th>
              <th>合同号</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="tx in txData.items" :key="tx.record_uid">
              <td class="mono">{{ tx.trade_date || '--' }}</td>
              <td class="mono">{{ tx.confirm_date }}</td>
              <td class="mono">{{ tx.fund_id || '--' }}</td>
              <td>{{ tx.canonical_fund_name }}</td>
              <td>
                <span class="type-badge" :class="`type-${tx.trade_category}`">
                  {{ CATEGORY_LABELS[tx.trade_category] || tx.raw_trade_type }}
                </span>
              </td>
              <td>
                <span class="status-badge" :class="tx.status === '成功' ? 'ok' : 'fail'">
                  {{ tx.status }}
                </span>
              </td>
              <td class="num">{{ tx.nav !== null ? Number(tx.nav).toFixed(4) : '--' }}</td>
              <td class="num">{{ fmtNum(tx.shares) }}</td>
              <td class="num">{{ fmtMoney(tx.fee) }}</td>
              <td class="num"><b>{{ fmtMoney(tx.amount) }}</b></td>
              <td class="mono sub-cell">{{ tx.contract_no || '--' }}</td>
            </tr>
            <tr v-if="!txData.items?.length && !txLoading">
              <td colspan="11" class="empty-state">暂无匹配的交易记录</td>
            </tr>
          </tbody>
        </table>
      </div>

      <div v-if="totalTxPages > 1" class="pagination-bar">
        <button class="chip-btn" :disabled="txPage <= 1" @click="txPage--">上一页</button>
        <span class="muted">第 {{ txPage }} / {{ totalTxPages }} 页</span>
        <button class="chip-btn" :disabled="txPage >= totalTxPages" @click="txPage++">下一页</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.ledger-tab {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.ledger-filter-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.filter-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 14px;
}
.secondary-row {
  justify-content: space-between;
}
.filter-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.actions-right {
  margin-left: auto;
}
.filter-label {
  font-size: 13px;
  font-weight: 600;
  color: var(--muted);
}
.quick-range-btns {
  display: flex;
  gap: 4px;
}
.date-input,
.select-input,
.search-input {
  background: var(--input-bg);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 13px;
}
.ledger-date-range {
  display: inline-flex;
  align-items: center;
  flex-wrap: nowrap;
  height: 30px;
  background: var(--input-bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 0 4px;
}
.ledger-date-range:focus-within {
  border-color: var(--primary);
}
.ledger-date-input {
  background: transparent;
  color: var(--text);
  border: 0;
  border-radius: 4px;
  width: 96px;
  height: 24px;
  padding: 0 6px;
  font-size: 13px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-variant-numeric: tabular-nums;
  text-align: center;
  cursor: pointer;
}
.ledger-date-input:focus {
  outline: none;
}
.ledger-date-input.drp-active {
  background: color-mix(in srgb, var(--primary) 18%, transparent);
}
.ledger-date-range .range-sep {
  color: var(--muted);
  font-size: 12px;
  padding: 0 2px;
}
.grid-setting-label {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: var(--muted);
}
.grid-setting-input {
  background: var(--input-bg);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 4px 6px;
  width: 58px;
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}
.select-input {
  max-width: 280px;
}
.search-input {
  width: 220px;
}
.chip-btn {
  background: var(--chip-bg);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 5px 10px;
  font-size: 12px;
  cursor: pointer;
}
.chip-btn:hover:not(:disabled) {
  border-color: var(--primary);
  color: var(--primary);
}
.chip-btn.active {
  background: var(--primary);
  border-color: var(--primary);
  color: #fff;
}
.chip-btn:disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.primary-btn {
  background: var(--primary);
  color: #fff;
  border: none;
  border-radius: 6px;
  padding: 6px 14px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
}
.primary-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.cat-chip {
  border: 1px solid var(--border);
  background: var(--chip-bg);
  color: var(--text);
  border-radius: 999px;
  padding: 4px 12px;
  font-size: 12px;
  cursor: pointer;
}
.cat-chip.active.cat-dca { background: rgba(64, 158, 255, 0.16); border-color: #409eff; color: #409eff; font-weight: 600; }
.cat-chip.active.cat-purchase { background: rgba(245, 158, 11, 0.18); border-color: #f59e0b; color: #d97706; font-weight: 600; }
.cat-chip.active.cat-transfer_in { background: rgba(168, 85, 247, 0.18); border-color: #a855f7; color: #9333ea; font-weight: 600; }
.cat-chip.active.cat-redeem { background: rgba(239, 68, 68, 0.18); border-color: #ef4444; color: #dc2626; font-weight: 600; }
.cat-chip.active.cat-transfer_out { background: rgba(244, 63, 94, 0.18); border-color: #f43f5e; color: #e11d48; font-weight: 600; }
.cat-chip.active.cat-dividend { background: rgba(16, 185, 129, 0.18); border-color: #10b981; color: #059669; font-weight: 600; }
.cat-chip.active.cat-other { background: rgba(148, 163, 184, 0.2); border-color: #94a3b8; font-weight: 600; }

.toggle-check {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  cursor: pointer;
}
.sync-meta-text {
  font-size: 12px;
}
.banner {
  padding: 8px 12px;
  border-radius: 6px;
  font-size: 13px;
}
.banner.success {
  background: rgba(16, 185, 129, 0.12);
  color: #10b981;
  border: 1px solid rgba(16, 185, 129, 0.35);
}
.banner.danger {
  background: rgba(239, 68, 68, 0.12);
  color: var(--danger);
  border: 1px solid rgba(239, 68, 68, 0.35);
}

.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
}
.kpi-card {
  background: var(--panel);
  border-radius: 8px;
  padding: 14px 16px;
  box-shadow: var(--shadow);
  border: 1px solid var(--border);
}
.kpi-label {
  font-size: 12px;
  color: var(--muted);
  margin-bottom: 6px;
}
.kpi-value {
  font-size: 22px;
  font-weight: 700;
  margin-bottom: 4px;
}
.kpi-sub {
  font-size: 12px;
  color: var(--muted);
}

.section-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}
.section-title-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
}
.section-title {
  font-size: 16px;
  font-weight: 600;
}
.section-controls {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.mode-switch {
  display: flex;
  gap: 4px;
}
.legend-hint {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  margin-right: 3px;
}
.dot-dca { background: rgba(64, 158, 255, 0.6); }
.dot-purchase { background: #f59e0b; border-radius: 2px; }
.dot-redeem { background: #ef4444; border-radius: 2px; }
.dot-dividend { background: #10b981; transform: rotate(45deg); border-radius: 1px; }

.single-chart-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 15px;
}
.chart-grid {
  display: grid;
  gap: 14px;
}
.grid-chart-card {
  min-width: 0;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 12px;
  background: var(--summary-bg);
}
.grid-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
}
.fund-link {
  color: var(--primary);
  font-weight: 600;
  font-size: 14px;
  text-decoration: none;
}
.fund-link:hover {
  text-decoration: underline;
}

.table-scroll {
  overflow-x: auto;
}
.ledger-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
.ledger-table th,
.ledger-table td {
  padding: 9px 10px;
  border-bottom: 1px solid var(--border);
  text-align: left;
  white-space: nowrap;
}
.ledger-table th {
  font-weight: 600;
  color: var(--muted);
  cursor: pointer;
  user-select: none;
}
.ledger-table tbody tr {
  cursor: pointer;
}
.ledger-table tbody tr:hover {
  background: var(--summary-bg);
}
.ledger-table tbody tr.selected {
  background: var(--summary-head);
}
.ledger-table th.num,
.ledger-table td.num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}
.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
.sub-cell {
  font-size: 11px;
  color: var(--muted);
}
.fund-name-cell {
  display: flex;
  align-items: center;
  gap: 6px;
}
.warn-tag {
  font-size: 11px;
  padding: 1px 6px;
  border-radius: 4px;
  background: rgba(245, 158, 11, 0.16);
  color: #d97706;
  border: 1px solid rgba(245, 158, 11, 0.35);
}
.type-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 600;
}
.type-dca { background: rgba(64, 158, 255, 0.14); color: #409eff; }
.type-purchase { background: rgba(245, 158, 11, 0.16); color: #d97706; }
.type-transfer_in { background: rgba(168, 85, 247, 0.16); color: #9333ea; }
.type-redeem { background: rgba(239, 68, 68, 0.16); color: #dc2626; }
.type-transfer_out { background: rgba(244, 63, 94, 0.16); color: #e11d48; }
.type-dividend { background: rgba(16, 185, 129, 0.16); color: #059669; }
.type-other { background: rgba(148, 163, 184, 0.2); color: var(--muted); }

.status-badge {
  font-size: 11px;
  padding: 2px 6px;
  border-radius: 4px;
}
.status-badge.ok { background: rgba(16, 185, 129, 0.14); color: #10b981; }
.status-badge.fail { background: rgba(239, 68, 68, 0.14); color: #ef4444; }

.pagination-bar {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-top: 12px;
}
.empty-state {
  text-align: center;
  padding: 28px 12px;
  color: var(--muted);
  font-size: 13px;
}
.empty-state.small {
  padding: 16px 8px;
}
.muted {
  color: var(--muted);
}
.pos {
  color: var(--danger);
}
.neg {
  color: var(--success);
}
</style>
