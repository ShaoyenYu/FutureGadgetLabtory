// 基金名称 / 详情链接缓存与批量拉取
import { ref } from 'vue'
import { postFundNameBatch } from '../api/client'

const pickCodes = (map, keep) => {
  const next = {}
  Object.keys(map).forEach((code) => {
    if (keep.has(code)) {
      next[code] = map[code]
    }
  })
  return next
}

// getCurrentCodes: 未显式传 codes 时要查询的代码; onFetched: 拉取成功后回调 (用于持久化)
export const useFundNames = ({ getCurrentCodes, onFetched }) => {
  const fundNameMap = ref({})
  const fundNameUrlMap = ref({})
  const fundNameErrors = ref({})

  const fetchFundNames = async (codes = null) => {
    const baseCodes = codes ? codes : getCurrentCodes()
    const uniqueCodes = Array.from(new Set(baseCodes))
    if (!uniqueCodes.length) {
      if (!codes) {
        fundNameMap.value = {}
        fundNameUrlMap.value = {}
        fundNameErrors.value = {}
      }
      return
    }
    const missingCodes = uniqueCodes.filter((code) => !fundNameMap.value[code])
    if (!missingCodes.length) {
      return
    }
    try {
      const response = await postFundNameBatch(missingCodes)
      fundNameMap.value = { ...fundNameMap.value, ...(response.data?.names || {}) }
      const debugInfo = response.data?.debug_info || {}
      const urlMap = { ...fundNameUrlMap.value }
      Object.keys(debugInfo).forEach((code) => {
        const url = debugInfo[code]?.url
        if (url) {
          urlMap[code] = url
        }
      })
      fundNameUrlMap.value = urlMap
      const errors = response.data?.errors || []
      fundNameErrors.value = errors.reduce((acc, item) => {
        acc[item.code] = item.error
        return acc
      }, {})
      onFetched()
    } catch {
      fundNameErrors.value = {}
    }
  }

  // 只保留 keep (Set) 中代码的缓存
  const pruneFundNames = (keep) => {
    const nextNameMap = pickCodes(fundNameMap.value, keep)
    const nextUrlMap = pickCodes(fundNameUrlMap.value, keep)
    const nextErrors = pickCodes(fundNameErrors.value, keep)
    fundNameMap.value = nextNameMap
    fundNameUrlMap.value = nextUrlMap
    fundNameErrors.value = nextErrors
  }

  return { fundNameMap, fundNameUrlMap, fetchFundNames, pruneFundNames }
}
