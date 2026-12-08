// 持仓表格列宽: 状态、CSS 变量、拖拽调整与持久化
import { computed, ref } from 'vue'
import { readColumnWidths, writeColumnWidths } from '../utils/storage'

const defaultColumnWidths = {
  code: 96,
  shares: 104,
  name: 220,
  nav: 110,
  position: 140,
  return: 110,
  sharpe: 110,
  mdd: 120,
  mddDuration: 150,
  action: 48
}

const minColumnWidths = {
  code: 70,
  shares: 80,
  name: 160,
  nav: 90,
  position: 110,
  return: 90,
  sharpe: 90,
  mdd: 90,
  mddDuration: 130,
  action: 40
}

export const useColumnResize = () => {
  const columnWidths = ref({ ...defaultColumnWidths })

  const columnStyle = computed(() => ({
    '--col-code': `${columnWidths.value.code}px`,
    '--col-shares': `${columnWidths.value.shares}px`,
    '--col-name': `${columnWidths.value.name}px`,
    '--col-nav': `${columnWidths.value.nav}px`,
    '--col-position': `${columnWidths.value.position}px`,
    '--col-return': `${columnWidths.value.return}px`,
    '--col-sharpe': `${columnWidths.value.sharpe}px`,
    '--col-mdd': `${columnWidths.value.mdd}px`,
    '--col-mdd-duration': `${columnWidths.value.mddDuration}px`,
    '--col-action': `${columnWidths.value.action}px`
  }))

  const loadColumnWidths = () => {
    try {
      const data = readColumnWidths()
      if (!data || typeof data !== 'object') return
      const next = { ...columnWidths.value }
      Object.keys(next).forEach((key) => {
        const value = Number(data[key])
        if (Number.isFinite(value) && value > 0) {
          next[key] = value
        }
      })
      columnWidths.value = next
    } catch {
      return
    }
  }

  const startResize = (key, event) => {
    event.preventDefault()
    const startX = event.clientX
    const startWidth = columnWidths.value[key]
    const minWidth = minColumnWidths[key] || 60
    const onMouseMove = (moveEvent) => {
      const delta = moveEvent.clientX - startX
      const nextWidth = Math.max(minWidth, startWidth + delta)
      columnWidths.value = { ...columnWidths.value, [key]: nextWidth }
    }
    const onMouseUp = () => {
      document.removeEventListener('mousemove', onMouseMove)
      document.removeEventListener('mouseup', onMouseUp)
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      writeColumnWidths(columnWidths.value)
    }
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
    document.addEventListener('mousemove', onMouseMove)
    document.addEventListener('mouseup', onMouseUp)
  }

  return { columnStyle, loadColumnWidths, startResize }
}
