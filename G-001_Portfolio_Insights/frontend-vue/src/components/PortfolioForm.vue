<script setup>
defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="form">
    <label class="field date-field">
      <span>Start Date</span>
      <div class="date-control">
        <span class="date-icon">📅</span>
        <input v-model="state.startDate" type="date" class="date-input" />
      </div>
    </label>
    <label class="field date-field">
      <span>End Date</span>
      <div class="date-control">
        <span class="date-icon">📅</span>
        <input v-model="state.endDate" type="date" class="date-input" />
      </div>
    </label>
    <button class="primary" :disabled="state.loading" @click="state.calculate">
      {{ state.loading ? 'Loading...' : 'Calculate Portfolio' }}
    </button>
  </div>
</template>
