// 持仓 CSV 的序列化 / 解析 (纯函数), 以及两个很薄的 DOM 副作用封装
import { parseNumber } from './format'
import { getCodeKey, toStoredItems } from './items'

export const parseCsvLine = (line) => {
  const result = []
  let current = ''
  let inQuotes = false
  for (let i = 0; i < line.length; i += 1) {
    const char = line[i]
    if (char === '"') {
      if (inQuotes && line[i + 1] === '"') {
        current += '"'
        i += 1
      } else {
        inQuotes = !inQuotes
      }
    } else if (char === ',' && !inQuotes) {
      result.push(current)
      current = ''
    } else {
      current += char
    }
  }
  result.push(current)
  return result
}

export const serializePortfolioCsv = (items) => {
  const header = ['code', 'shares']
  const rows = toStoredItems(items).map((item) => [item.code, item.shares])
  return [header, ...rows]
    .map((row) => row.map((value) => `"${String(value).replace(/"/g, '""')}"`).join(','))
    .join('\n')
}

// 返回 items; 文件没有任何非空行时返回 null (调用方据此区分处理)
export const parsePortfolioCsv = (text) => {
  const content = text
    .replace(/\r\n/g, '\n')
    .replace(/\r/g, '\n')
  const lines = content.split('\n').filter((line) => line.trim() !== '')
  if (!lines.length) return null
  const first = parseCsvLine(lines[0])
  const firstHeader = String(first[0] || '').trim().toLowerCase()
  const secondHeader = String(first[1] || '').trim().toLowerCase()
  const isHeader = (firstHeader === 'code' || firstHeader === '基金代码')
    && (secondHeader === 'shares' || secondHeader === 'position' || secondHeader === '仓位' || secondHeader === '份额')
  const startIndex = first.length >= 2 && isHeader ? 1 : 0
  return lines.slice(startIndex).map((line) => {
    const [code, shares] = parseCsvLine(line)
    const parsedShares = parseNumber(shares)
    return {
      code: getCodeKey({ code }),
      shares: parsedShares ?? 0
    }
  }).filter((item) => item.code || item.shares)
}

export const downloadCsv = (content, filename) => {
  const blob = new Blob([content], { type: 'text/csv;charset=utf-8;' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  document.body.removeChild(link)
  URL.revokeObjectURL(url)
}

export const readTextFile = (file, onText) => {
  const reader = new FileReader()
  reader.onload = () => onText(String(reader.result || ''))
  reader.readAsText(file)
}
