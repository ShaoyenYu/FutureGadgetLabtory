// 明暗主题: 初始化、切换、应用到 <html> 与持久化
import { ref, watch } from 'vue'
import { readTheme, writeTheme } from '../utils/storage'

const applyTheme = (value) => {
  document.documentElement.setAttribute('data-theme', value)
}

// onChange: 主题变化并应用、保存之后回调 (用于重绘图表)
export const useTheme = (onChange) => {
  const theme = ref('light')

  const toggleTheme = () => {
    theme.value = theme.value === 'dark' ? 'light' : 'dark'
  }

  // 优先用户保存值, 其次系统偏好; 在 onMounted 中调用
  const initTheme = () => {
    const savedTheme = readTheme()
    if (savedTheme === 'dark' || savedTheme === 'light') {
      theme.value = savedTheme
    } else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
      theme.value = 'dark'
    }
    applyTheme(theme.value)
  }

  watch(theme, (value) => {
    applyTheme(value)
    writeTheme(value)
    onChange()
  })

  return { theme, toggleTheme, initTheme }
}
