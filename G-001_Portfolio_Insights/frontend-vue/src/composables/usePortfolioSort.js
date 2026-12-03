// 持仓表格排序: 取值、排序结果与表头点击切换
import { computed } from 'vue'
import { getCodeKey } from '../utils/items'

export const usePortfolioSort = ({
  portfolioItems,
  sortKey,
  sortOrder,
  fundNameMap,
  fundUnitValueMap,
  getFundReturnRate,
  getFundSharpe,
  getFundDrawdown,
  getFundDrawdownDays
}) => {
  const getSortValue = (item) => {
    const codeKey = getCodeKey(item)
    if (sortKey.value === 'code') return codeKey
    if (sortKey.value === 'name') return fundNameMap.value[codeKey] || ''
    if (sortKey.value === 'shares') return Number(item.shares) || 0
    if (sortKey.value === 'nav') return fundUnitValueMap.value[codeKey] ?? null
    if (sortKey.value === 'return') return getFundReturnRate(item)
    if (sortKey.value === 'sharpe') return getFundSharpe(item)
    if (sortKey.value === 'drawdown') return getFundDrawdown(item)
    if (sortKey.value === 'mddDuration') return getFundDrawdownDays(item)
    const unitValue = fundUnitValueMap.value[codeKey]
    if (!unitValue) return null
    return unitValue * (Number(item.shares) || 0)
  }

  // 元素为 { item, index }, index 是在原列表中的位置
  const sortedPortfolioItems = computed(() => {
    const items = portfolioItems.value.map((item, index) => ({
      item,
      index
    }))
    if (!sortKey.value || !sortOrder.value) {
      return items
    }
    return items.slice().sort((a, b) => {
      const aVal = getSortValue(a.item)
      const bVal = getSortValue(b.item)
      const isString = sortKey.value === 'code' || sortKey.value === 'name'
      if (aVal === undefined || aVal === null || aVal === '') return 1
      if (bVal === undefined || bVal === null || bVal === '') return -1
      let result = 0
      if (isString) {
        result = String(aVal).localeCompare(String(bVal), 'zh-Hans-CN', { numeric: true })
      } else {
        result = Number(aVal) - Number(bVal)
      }
      return sortOrder.value === 'asc' ? result : -result
    })
  })

  const toggleSort = (key) => {
    if (sortKey.value !== key) {
      sortKey.value = key
      sortOrder.value = 'asc'
      return
    }
    if (sortOrder.value === 'asc') {
      sortOrder.value = 'desc'
      return
    }
    if (sortOrder.value === 'desc') {
      sortKey.value = ''
      sortOrder.value = ''
      return
    }
    sortOrder.value = 'asc'
  }

  return { sortedPortfolioItems, toggleSort }
}
