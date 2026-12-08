<script setup>
import DateRangeFilter from './DateRangeFilter.vue'

defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="form">
    <DateRangeFilter :state="state" />
    <button class="primary" :disabled="state.loading" @click="state.calculate">
      {{ state.loading ? 'Loading...' : 'Calculate Portfolio' }}
    </button>
  </div>
</template>
