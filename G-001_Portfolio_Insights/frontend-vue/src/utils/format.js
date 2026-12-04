// 纯函数: 解析、格式化与数值着色

const isMissing = (value) => value === null || value === undefined || Number.isNaN(value)

export const formatDate = (date) => {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export const toDateMs = (value) => {
  if (!value) return null
  const ms = Date.parse(`${value}T00:00:00`)
  return Number.isNaN(ms) ? null : ms
}

export const parseNumber = (value) => {
  if (value === null || value === undefined) return null
  const cleaned = String(value).replace(/,/g, '').trim()
  if (!cleaned) return null
  const num = Number(cleaned)
  return Number.isFinite(num) ? num : null
}

export const formatAmount = (value) => {
  if (isMissing(value)) return '-'
  return Number(value).toLocaleString('en-US', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  })
}

export const formatReturnPercent = (value) => {
  if (isMissing(value)) return '-'
  return `${(Number(value) * 100).toFixed(3)}%`
}

export const formatReturnPercentAbs = (value) => {
  if (isMissing(value)) return '-'
  return `${(Math.abs(Number(value)) * 100).toFixed(3)}%`
}

export const formatDrawdownDays = (value) => {
  if (isMissing(value)) return '-'
  return String(Math.round(Number(value)))
}

export const formatMetric = (value) => {
  if (isMissing(value)) return '-'
  return Number(value).toFixed(3)
}

export const formatNav = (value) => {
  if (isMissing(value)) return '-'
  return Number(value).toFixed(4)
}

const getSignClass = (value, positiveClass, negativeClass) => {
  if (isMissing(value)) return ''
  if (value > 0) return positiveClass
  if (value < 0) return negativeClass
  return ''
}

export const getReturnClass = (value) => getSignClass(value, 'return-positive', 'return-negative')

export const getMetricClass = (value) => getSignClass(value, 'metric-positive', 'metric-negative')

// 注意: 配色方向与 getReturnClass / getMetricClass 相反 (保持原行为)
export const getSharpeClass = (value) => getSignClass(value, 'metric-negative', 'metric-positive')
