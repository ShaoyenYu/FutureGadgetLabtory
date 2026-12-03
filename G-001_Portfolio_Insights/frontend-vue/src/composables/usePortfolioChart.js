// 组合净值图表: ECharts 实例生命周期与渲染
import { onBeforeUnmount, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { formatMetric } from '../utils/format'
import { getPortfolioDrawdownInfo, getPortfolioValueKey } from '../utils/metrics'

export const usePortfolioChart = ({ portfolioData, chartMode, theme }) => {
  const chartEl = ref(null)
  let chartInstance = null

  // 作为函数 ref 绑定到子组件内的图表容器; 子组件挂载时即赋值, 早于父组件 onMounted
  const setChartEl = (el) => {
    chartEl.value = el
  }

  const renderChart = (data) => {
    if (!chartEl.value) return
    if (chartInstance) {
      chartInstance.dispose()
      chartInstance = null
    }
    chartInstance = echarts.init(chartEl.value)
    const dates = data.map((item) => item.date)
    const valueKey = getPortfolioValueKey(chartMode.value)
    const values = data.map((item) => item[valueKey])
    const lastIndex = values.length - 1
    const lastValue = lastIndex >= 0 ? Number(values[lastIndex]) : null
    const lastDate = lastIndex >= 0 ? dates[lastIndex] : null
    const drawdownInfo = getPortfolioDrawdownInfo(data, chartMode.value)
    const title = 'Portfolio Asset Value (Normalized)'
    const isDark = theme.value === 'dark'
    const axisColor = isDark ? '#cfd7e6' : '#1f2d3d'
    const splitColor = isDark ? '#2f3744' : '#ebeef5'
    const drawdownShade = isDark ? 'rgba(255, 125, 125, 0.16)' : 'rgba(245, 108, 108, 0.18)'
    const option = {
      title: { text: title, left: 'center', textStyle: { color: axisColor } },
      tooltip: { trigger: 'axis' },
      xAxis: {
        type: 'category',
        data: dates,
        axisLabel: { color: axisColor },
        axisLine: { lineStyle: { color: axisColor } },
        axisTick: { lineStyle: { color: axisColor } }
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: { color: axisColor },
        axisLine: { lineStyle: { color: axisColor } },
        splitLine: { lineStyle: { color: splitColor } }
      },
      series: [
        {
          data: values,
          type: 'line',
          smooth: true,
          areaStyle: {},
          markArea: drawdownInfo ? {
            itemStyle: { color: drawdownShade },
            label: { show: true, color: axisColor },
            data: [[
              { xAxis: dates[drawdownInfo.startIndex] },
              { xAxis: dates[drawdownInfo.endIndex], label: { formatter: `回撤 ${drawdownInfo.days}天` } }
            ]]
          } : undefined,
          markPoint: lastDate !== null && Number.isFinite(lastValue) ? {
            symbol: 'circle',
            symbolSize: 8,
            label: { show: true, color: axisColor, formatter: (params) => formatMetric(params.value) },
            data: [{ coord: [lastDate, lastValue], value: lastValue }]
          } : undefined
        }
      ],
      dataZoom: [{ type: 'inside', start: 0, end: 100 }, { start: 0, end: 100 }]
    }
    chartInstance.setOption(option, true)
    chartInstance.resize()
  }

  const rerenderChart = () => {
    const data = portfolioData.value?.portfolio?.data || []
    if (data.length) {
      renderChart(data)
    }
  }

  const handleResize = () => {
    if (chartInstance) {
      chartInstance.resize()
    }
  }

  watch(chartMode, () => {
    rerenderChart()
  })

  // window 的 resize 监听由调用方在 onMounted 末尾添加, 这里负责移除
  onBeforeUnmount(() => {
    window.removeEventListener('resize', handleResize)
    if (chartInstance) {
      chartInstance.dispose()
      chartInstance = null
    }
  })

  return { setChartEl, renderChart, rerenderChart, handleResize }
}
