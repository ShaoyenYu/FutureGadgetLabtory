<script setup>
import { formatAmount } from '../utils/format'

defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="portfolio-summary">
    <div>Funds: {{ state.summary.fundCount }}</div>
    <div class="total-amount">
      <span>Total Amount: {{ state.showTotalAmount ? formatAmount(state.summary.totalAmount) : '***' }}</span>
      <button class="amount-toggle" type="button" @click="state.showTotalAmount = !state.showTotalAmount">👀</button>
    </div>
  </div>
</template>
