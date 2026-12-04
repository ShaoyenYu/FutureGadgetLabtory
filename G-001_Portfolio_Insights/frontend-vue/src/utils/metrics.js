// 纯函数: 基金级与组合级指标计算
// 两级口径存在差异 (序列来源、std 为 0 时的夏普、回撤天数), 按原实现保留, 不做统一
import { toDateMs } from './format'

const DAY_MS = 24 * 60 * 60 * 1000

const isNumeric = (value) => value !== null && value !== undefined && !Number.isNaN(Number(value))

const diffDays = (startMs, endMs) => Math.max(0, Math.round((endMs - startMs) / DAY_MS))

const getDailyReturns = (values) => {
  const returns = []
  for (let i = 1; i < values.length; i += 1) {
    const prev = values[i - 1]
    const curr = values[i]
    if (!prev) continue
    returns.push(curr / prev - 1)
  }
  return returns
}

// returns 必须非空
const getMeanStd = (returns) => {
  const mean = returns.reduce((sum, val) => sum + val, 0) / returns.length
  const variance = returns.reduce((sum, val) => sum + (val - mean) ** 2, 0) / returns.length
  return { mean, std: Math.sqrt(variance) }
}

export const getLatestEntry = (entries, targetDate) => {
  if (!entries || !entries.length) return null
  const sorted = entries.slice().sort((a, b) => a.date.localeCompare(b.date))
  return sorted.findLast((entry) => !targetDate || entry.date <= targetDate) ?? null
}

// 区间内无数据时回退为全部数据
export const getEntriesInRange = (entries, start, end) => {
  const sorted = (entries || []).slice().sort((a, b) => a.date.localeCompare(b.date))
  if (!sorted.length) return []
  const filtered = sorted.filter((entry) => (!start || entry.date >= start) && (!end || entry.date <= end))
  return filtered.length ? filtered : sorted
}

// ---- 基金级: 基于 cumulative_value, 入参为区间内按日期排序的条目 ----

export const getFundReturn = (entries) => {
  const startEntry = entries[0]
  const endEntry = entries[entries.length - 1]
  if (!startEntry || !endEntry) return null
  if (startEntry.cumulative_value === null || endEntry.cumulative_value === null) return null
  const base = Number(startEntry.cumulative_value)
  const tail = Number(endEntry.cumulative_value)
  if (!Number.isFinite(base) || !Number.isFinite(tail) || base === 0) return null
  return tail / base - 1
}

export const getFundSharpeRatio = (entries) => {
  const values = entries
    .map((entry) => entry.cumulative_value)
    .filter(isNumeric)
    .map((value) => Number(value))
  if (values.length < 2) return null
  const returns = getDailyReturns(values)
  if (!returns.length) return null
  const { mean, std } = getMeanStd(returns)
  return std ? (mean / std) * Math.sqrt(252) : 0
}

// 返回 { value: 最大回撤, days: 峰值到最大回撤谷底的自然日数 }
export const getFundDrawdownDetail = (entries) => {
  const points = entries
    .map((entry) => ({
      value: entry.cumulative_value,
      dateMs: toDateMs(entry.date)
    }))
    .filter((entry) => entry.dateMs !== null && isNumeric(entry.value))
    .map((entry) => ({
      value: Number(entry.value),
      dateMs: entry.dateMs
    }))
  if (!points.length) return null
  let peak = points[0].value
  let peakDateMs = points[0].dateMs
  let maxDrawdown = 0
  let maxDrawdownDays = 0
  points.forEach((point) => {
    if (point.value > peak) {
      peak = point.value
      peakDateMs = point.dateMs
      return
    }
    const drawdown = peak ? (point.value - peak) / peak : 0
    if (drawdown < maxDrawdown) {
      maxDrawdown = drawdown
      maxDrawdownDays = diffDays(peakDateMs, point.dateMs)
    }
  })
  return { value: maxDrawdown, days: maxDrawdownDays }
}

// ---- 组合级: 基于归一化净值 ----

export const getPortfolioValueKey = (chartMode) =>
  chartMode === 'DWJZ' ? 'normalized_total_value' : 'normalized_value'

export const getPortfolioSeries = (data, chartMode) => {
  const key = getPortfolioValueKey(chartMode)
  return data
    .map((item) => item[key])
    .filter(isNumeric)
    .map((value) => Number(value))
}

// Raw NAV is per share. Leave a gap instead of averaging an incomplete basket.
export const getRawNavSeries = (dates, funds, chartMode) => {
  const navKey = chartMode === 'DWJZ' ? 'value' : 'cumulative_value'
  const holdings = funds.map(({ data, shares }) => ({
    shares,
    navByDate: new Map(data.map((entry) => [entry.date, entry[navKey]]))
  }))
  const totalShares = holdings.reduce((sum, holding) => sum + holding.shares, 0)
  return dates.map((date) => {
    if (!totalShares) return null
    if (holdings.length === 1) {
      const nav = holdings[0].navByDate.get(date)
      return Number.isFinite(nav) ? nav : null
    }
    let weightedNav = 0
    for (const { shares, navByDate } of holdings) {
      const nav = navByDate.get(date)
      if (!Number.isFinite(nav)) return null
      weightedNav += nav * shares
    }
    return weightedNav / totalShares
  })
}

export const getPortfolioMetrics = (values) => {
  if (values.length < 2) {
    return {
      returnRatio: null,
      sharpe: null,
      drawdown: null
    }
  }
  const base = values[0]
  const tail = values[values.length - 1]
  const returnRatio = base ? tail / base - 1 : null
  const returns = getDailyReturns(values)
  const { mean, std } = returns.length ? getMeanStd(returns) : { mean: null, std: null }
  const sharpe = std ? (mean / std) * Math.sqrt(252) : null
  let peak = values[0]
  let maxDrawdown = 0
  values.forEach((value) => {
    if (value > peak) peak = value
    const drawdown = peak ? (value - peak) / peak : 0
    if (drawdown < maxDrawdown) maxDrawdown = drawdown
  })
  return {
    returnRatio,
    sharpe,
    drawdown: maxDrawdown
  }
}

// 图表 markArea 用: 返回原数组中的起止索引; 无回撤时返回 null
export const getPortfolioDrawdownInfo = (data, chartMode) => {
  if (!data.length) return null
  const key = getPortfolioValueKey(chartMode)
  let peak = null
  let peakIndex = 0
  let maxDrawdown = 0
  let startIndex = 0
  let endIndex = 0
  const dateMsMap = data.map((item) => toDateMs(item.date))
  data.forEach((item, index) => {
    const rawValue = item[key]
    const value = isNumeric(rawValue) ? Number(rawValue) : null
    const ms = dateMsMap[index]
    if (value === null || ms === null) return
    if (peak === null) {
      peak = value
      peakIndex = index
      return
    }
    if (value > peak) {
      peak = value
      peakIndex = index
      return
    }
    const drawdown = peak ? (value - peak) / peak : 0
    if (drawdown < maxDrawdown) {
      maxDrawdown = drawdown
      startIndex = peakIndex
      endIndex = index
    }
  })
  if (peak === null || startIndex === endIndex) return null
  const startMs = dateMsMap[startIndex]
  const endMs = dateMsMap[endIndex]
  if (startMs === null || endMs === null) return null
  return {
    startIndex,
    endIndex,
    days: diffDays(startMs, endMs)
  }
}
