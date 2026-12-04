<script setup>
import { formatMetric, formatReturnPercent, formatReturnPercentAbs, getReturnClass } from '../utils/format'

defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="chart-card">
    <div class="chart-toolbar">
      <div class="chart-controls" role="group" aria-label="NAV type">
        <button
          class="chip"
          :class="{ active: state.chartMode === 'LJJZ' }"
          :aria-pressed="state.chartMode === 'LJJZ'"
          @click="state.chartMode = 'LJJZ'"
        >
          Cumulative NAV
        </button>
        <button
          class="chip"
          :class="{ active: state.chartMode === 'DWJZ' }"
          :aria-pressed="state.chartMode === 'DWJZ'"
          @click="state.chartMode = 'DWJZ'"
        >
          Unit NAV
        </button>
      </div>
      <div class="chart-controls chart-scale-controls" role="group" aria-label="Chart scale">
        <button
          class="chip"
          :class="{ active: state.chartScale === 'normalized' }"
          :aria-pressed="state.chartScale === 'normalized'"
          @click="state.chartScale = 'normalized'"
        >
          Normalized
        </button>
        <button
          class="chip"
          :class="{ active: state.chartScale === 'raw' }"
          :aria-pressed="state.chartScale === 'raw'"
          @click="state.chartScale = 'raw'"
        >
          Raw NAV
        </button>
      </div>
      <div class="chart-metrics">
        <div>
          Return Ratio:
          <span :class="getReturnClass(state.metrics.returnRatio)">
            {{ formatReturnPercent(state.metrics.returnRatio) }}
          </span>
        </div>
        <div>
          Sharpe Ratio:
          <span :class="getReturnClass(state.metrics.sharpe)">
            {{ formatMetric(state.metrics.sharpe) }}
          </span>
        </div>
        <div>Max Drawdown: {{ formatReturnPercentAbs(state.metrics.drawdown) }}</div>
      </div>
    </div>
    <div :ref="state.setChartEl" class="chart"></div>
  </div>
</template>
