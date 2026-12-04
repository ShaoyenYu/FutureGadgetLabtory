<script setup>
defineProps({
  state: { type: Object, required: true }
})

function openDatePicker(event) {
  const input = event.currentTarget
  if (typeof input.showPicker !== 'function') return

  try {
    input.showPicker()
    event.preventDefault()
  } catch {
    // Leave the browser's native date input behavior available.
  }
}
</script>

<template>
  <div class="form">
    <label class="field date-field">
      <span>Start Date</span>
      <input v-model="state.startDate" type="date" class="date-input" @click="openDatePicker" />
    </label>
    <label class="field date-field">
      <span>End Date</span>
      <input v-model="state.endDate" type="date" class="date-input" @click="openDatePicker" />
    </label>
    <button class="primary" :disabled="state.loading" @click="state.calculate">
      {{ state.loading ? 'Loading...' : 'Calculate Portfolio' }}
    </button>
  </div>
</template>
