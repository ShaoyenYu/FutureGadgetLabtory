<script setup>
import { formatMetric, formatReturnPercent, formatReturnPercentAbs, getReturnClass } from '../utils/format'

defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="chart-card">
    <div class="chart-toolbar">
      <button
        class="chip"
        :class="{ active: state.chartMode === 'LJJZ' }"
        @click="state.chartMode = 'LJJZ'"
      >
        Cumulate
      </button>
      <button
        class="chip"
        :class="{ active: state.chartMode === 'DWJZ' }"
        @click="state.chartMode = 'DWJZ'"
      >
        Net
      </button>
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
