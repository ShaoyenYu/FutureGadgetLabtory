<script setup>
import DateRangeFilter from './DateRangeFilter.vue'

defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="form">
    <DateRangeFilter :state="state" />
    <div class="form-actions">
      <div class="chart-controls" role="group" aria-label="NAV API version">
        <button
          type="button"
          class="chip"
          :class="{ active: state.apiVersion === 'v2' }"
          :aria-pressed="state.apiVersion === 'v2'"
          @click="state.setApiVersion('v2')"
        >
          V2 (PG)
        </button>
        <button
          type="button"
          class="chip"
          :class="{ active: state.apiVersion === 'v1' }"
          :aria-pressed="state.apiVersion === 'v1'"
          @click="state.setApiVersion('v1')"
        >
          V1 (Eastmoney)
        </button>
      </div>
      <button class="primary" :disabled="state.loading" @click="state.calculate">
        {{ state.loading ? 'Loading...' : 'Calculate Portfolio' }}
      </button>
    </div>
  </div>
</template>
