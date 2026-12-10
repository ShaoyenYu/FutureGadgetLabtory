// localStorage 的 key 与读写 (key 名与存储结构是对外契约, 不可改)

export const STORAGE_KEY = 'portfolio:last'
export const THEME_KEY = 'ui:theme'
export const FUND_NAME_CACHE_KEY = 'fund-name-cache'
export const FUND_NAME_URL_CACHE_KEY = 'fund-name-url-cache'
export const COLUMN_WIDTH_KEY = 'ui:column-widths'
export const API_VERSION_KEY = 'ui:api-version'

// 无记录时返回 undefined; JSON 非法时抛错, 由调用方处理
const readJson = (key) => {
  const raw = localStorage.getItem(key)
  return raw ? JSON.parse(raw) : undefined
}

const writeJson = (key, value) => {
  localStorage.setItem(key, JSON.stringify(value))
}

export const readPortfolio = () => readJson(STORAGE_KEY)
export const readFundNameCache = () => readJson(FUND_NAME_CACHE_KEY)
export const readFundNameUrlCache = () => readJson(FUND_NAME_URL_CACHE_KEY)

// 名称缓存同时写入组合记录和两个独立 key
export const writePortfolio = (payload) => {
  writeJson(STORAGE_KEY, payload)
  writeJson(FUND_NAME_CACHE_KEY, payload.fund_name_cache)
  writeJson(FUND_NAME_URL_CACHE_KEY, payload.fund_name_url_cache)
}

export const readColumnWidths = () => readJson(COLUMN_WIDTH_KEY)
export const writeColumnWidths = (widths) => writeJson(COLUMN_WIDTH_KEY, widths)

export const readTheme = () => localStorage.getItem(THEME_KEY)
export const writeTheme = (value) => localStorage.setItem(THEME_KEY, value)

export const readApiVersion = () => localStorage.getItem(API_VERSION_KEY)
export const writeApiVersion = (value) => localStorage.setItem(API_VERSION_KEY, value)
