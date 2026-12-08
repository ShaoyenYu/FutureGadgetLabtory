import { formatDate } from './format'

const PRESET_MONTHS = { '1M': 1, '3M': 3, '6M': 6, '1Y': 12, '3Y': 36 }

export const PRESETS = ['1M', '3M', '6M', 'YTD', '1Y', '3Y']

export const getPresetRange = (preset, today = new Date()) => {
  const year = today.getFullYear()
  const month = today.getMonth() - (PRESET_MONTHS[preset] || 0)
  // 目标月没有当日时取月末 (如 5/31 往前 3 个月 → 2/28)
  const lastDay = new Date(year, month + 1, 0).getDate()
  const start = preset === 'YTD'
    ? new Date(year, 0, 1)
    : new Date(year, month, Math.min(today.getDate(), lastDay))
  return { start: formatDate(start), end: formatDate(today) }
}
