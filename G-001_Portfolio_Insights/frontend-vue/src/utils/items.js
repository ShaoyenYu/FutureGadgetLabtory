// 纯函数: 持仓条目 { code, shares } 的归一化

export const getCodeKey = (item) => String(item.code || '').trim()

export const isFundCode = (code) => /^\d{6}$/.test(code)

export const getValidCodes = (items) => items
  .map(getCodeKey)
  .filter(isFundCode)

// 用于持久化与 CSV 导出: 无效份额记为 0
export const toStoredItems = (items) => items.map((item) => ({
  code: getCodeKey(item),
  shares: Number(item.shares) || 0
}))

// 用于请求与汇总: 只保留有代码且份额为正的条目
export const toActiveItems = (items) => items
  .map((item) => ({
    code: getCodeKey(item),
    shares: Number(item.shares)
  }))
  .filter((item) => item.code && Number.isFinite(item.shares) && item.shares > 0)
