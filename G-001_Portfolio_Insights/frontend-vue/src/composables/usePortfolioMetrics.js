// 基金级与组合级指标的响应式派生
import { computed } from 'vue'
import { getCodeKey, toActiveItems } from '../utils/items'
import {
  getEntriesInRange,
  getFundDrawdownDetail,
  getFundReturn,
  getFundSharpeRatio,
  getLatestEntry,
  getPortfolioMetrics,
  getPortfolioSeries
} from '../utils/metrics'

export const usePortfolioMetrics = ({ portfolioData, portfolioItems, startDate, endDate, chartMode }) => {
  const fundNavEntryMap = computed(() => Object.fromEntries(
    (portfolioData.value?.funds || []).map((fund) => {
      const entry = getLatestEntry(fund.data, endDate.value)
      return [fund.code, entry && (!startDate.value || entry.date >= startDate.value) ? entry : null]
    })
  ))
  const fundUnitValueMap = computed(() => Object.fromEntries(
    Object.entries(fundNavEntryMap.value).map(([code, entry]) => [code, entry?.value ?? null])
  ))

  // 对每只基金的区间内数据套用 calculate, 得到 { code: result }
  const mapFundsInRange = (calculate) => {
    const map = {}
    const funds = portfolioData.value?.funds || []
    funds.forEach((fund) => {
      const data = fund.data || []
      // 空数据时不读取日期, 避免给 computed 增加多余依赖
      const entries = data.length === 0 ? [] : getEntriesInRange(data, startDate.value, endDate.value)
      map[fund.code] = calculate(entries)
    })
    return map
  }

  const fundReturnMap = computed(() => mapFundsInRange(getFundReturn))
  const fundSharpeMap = computed(() => mapFundsInRange(getFundSharpeRatio))
  const fundDrawdownDetailMap = computed(() => mapFundsInRange(getFundDrawdownDetail))

  const portfolioMetrics = computed(() => {
    const data = portfolioData.value?.portfolio?.data || []
    const values = data.length ? getPortfolioSeries(data, chartMode.value) : []
    return getPortfolioMetrics(values)
  })

  const getFundReturnRate = (item) => fundReturnMap.value[getCodeKey(item)] ?? null

  const getFundSharpe = (item) => fundSharpeMap.value[getCodeKey(item)] ?? null

  const getFundDrawdown = (item) => {
    const detail = fundDrawdownDetailMap.value[getCodeKey(item)]
    return detail ? detail.value : null
  }

  const getFundDrawdownDays = (item) => {
    const detail = fundDrawdownDetailMap.value[getCodeKey(item)]
    return detail ? detail.days : null
  }

  const getFundAmount = (item) => {
    const unitValue = fundUnitValueMap.value[getCodeKey(item)]
    const shares = Number(item.shares)
    if (!unitValue || !Number.isFinite(shares) || shares <= 0) return null
    return unitValue * shares
  }

  const portfolioSummary = computed(() => {
    const items = toActiveItems(portfolioItems.value)
    const fundCount = items.length
    const totalAmount = items.reduce((sum, item) => {
      const unitValue = fundUnitValueMap.value[item.code]
      if (!unitValue) return sum
      return sum + unitValue * item.shares
    }, 0)
    return {
      fundCount,
      totalAmount: fundCount ? totalAmount : null
    }
  })

  return {
    fundNavEntryMap,
    fundUnitValueMap,
    portfolioMetrics,
    portfolioSummary,
    getFundReturnRate,
    getFundSharpe,
    getFundDrawdown,
    getFundDrawdownDays,
    getFundAmount
  }
}
