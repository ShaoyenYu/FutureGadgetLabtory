<script setup>
import { formatMetric, formatReturnPercent, formatReturnPercentAbs, getReturnClass } from '../utils/format'

defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="chart-card">
    <div class="chart-toolbar">
      <div class="chart-controls" role="group" aria-label="Return basis">
        <button
          class="chip"
          :class="{ active: state.chartMode === 'LJJZ' }"
          :aria-pressed="state.chartMode === 'LJJZ'"
          title="Total Return (含分红总回报)"
          @click="state.chartMode = 'LJJZ'"
        >
          TR
        </button>
        <button
          class="chip"
          :class="{ active: state.chartMode === 'DWJZ' }"
          :aria-pressed="state.chartMode === 'DWJZ'"
          title="Price Return (不含分红价格回报)"
          @click="state.chartMode = 'DWJZ'"
        >
          PR
        </button>
      </div>
      <div class="chart-controls chart-scale-controls" role="group" aria-label="Chart scale">
        <button
          class="chip"
          :class="{ active: state.chartScale === 'normalized' }"
          :aria-pressed="state.chartScale === 'normalized'"
          title="Normalized Index (Base = 1)"
          @click="state.chartScale = 'normalized'"
        >
          Index
        </button>
        <button
          class="chip"
          :class="{ active: state.chartScale === 'raw' }"
          :aria-pressed="state.chartScale === 'raw'"
          title="Raw Net Asset Value"
          @click="state.chartScale = 'raw'"
        >
          NAV
        </button>
      </div>
      <div class="chart-metrics">
        <div title="Total/Price Return">
          Return:
          <span :class="getReturnClass(state.metrics.returnRatio)">
            {{ formatReturnPercent(state.metrics.returnRatio) }}
          </span>
        </div>
        <div title="Sharpe Ratio (Annualized)">
          SR:
          <span :class="getReturnClass(state.metrics.sharpe)">
            {{ formatMetric(state.metrics.sharpe) }}
          </span>
        </div>
        <div title="Max Drawdown">MDD: {{ formatReturnPercentAbs(state.metrics.drawdown) }}</div>
      </div>
    </div>
    <div :ref="state.setChartEl" class="chart"></div>
  </div>
</template>
