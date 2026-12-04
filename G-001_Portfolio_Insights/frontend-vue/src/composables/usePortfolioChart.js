// 组合净值图表: ECharts 实例生命周期与渲染
import { onBeforeUnmount, ref, watch } from 'vue'
import * as echarts from 'echarts'
import { formatNav } from '../utils/format'
import { getPortfolioDrawdownInfo, getPortfolioValueKey, getRawNavSeries } from '../utils/metrics'

export const usePortfolioChart = ({ portfolioData, chartMode, chartScale, theme }) => {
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
    const isRaw = chartScale.value === 'raw'
    const navName = chartMode.value === 'DWJZ' ? 'Unit NAV' : 'Cumulative NAV'
    const funds = portfolioData.value?.funds || []
    const hasMissingFunds = Boolean(portfolioData.value?.warnings?.length)
    const valueKey = getPortfolioValueKey(chartMode.value)
    const values = isRaw
      ? getRawNavSeries(dates, hasMissingFunds ? [] : funds, chartMode.value)
      : data.map((item) => item[valueKey])
    const lastIndex = values.findLastIndex(Number.isFinite)
    const drawdownInfo = lastIndex >= 0 ? getPortfolioDrawdownInfo(data, chartMode.value) : null
    const seriesName = isRaw
      ? `${navName}${funds.length > 1 ? ' (Share-weighted)' : ' (Raw)'}`
      : `${navName} (Normalized, base = 1)`
    const isDark = theme.value === 'dark'
    const axisColor = isDark ? '#cfd7e6' : '#1f2d3d'
    const splitColor = isDark ? '#2f3744' : '#ebeef5'
    const drawdownShade = isDark ? 'rgba(255, 125, 125, 0.16)' : 'rgba(245, 108, 108, 0.18)'
    const option = {
      title: {
        text: seriesName,
        subtext: isRaw && lastIndex < 0 ? 'No complete raw NAV data for this date range' : undefined,
        left: 'center',
        textStyle: { color: axisColor },
        subtextStyle: { color: axisColor }
      },
      tooltip: { trigger: 'axis', valueFormatter: formatNav },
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
          name: seriesName,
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
          markPoint: lastIndex >= 0 ? {
            symbol: 'circle',
            symbolSize: 8,
            label: { show: true, color: axisColor, formatter: (params) => formatNav(params.value) },
            data: [{ coord: [dates[lastIndex], values[lastIndex]], value: values[lastIndex] }]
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

  watch([chartMode, chartScale], rerenderChart)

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
