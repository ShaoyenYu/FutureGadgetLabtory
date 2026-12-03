<script setup>
defineProps({
  warnings: { type: Array, required: true }
})
</script>

<template>
  <div class="panel warning">
    <div class="summary-title">Some Funds Failed</div>
    <div v-for="item in warnings" :key="item.code" class="warning-item">
      {{ item.code }}: {{ item.error }}
    </div>
  </div>
</template>
