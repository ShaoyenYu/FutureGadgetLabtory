<script setup>
defineProps({
  info: { type: null, required: true }
})
</script>

<template>
  <details class="debug">
    <summary>Debug Info</summary>
    <pre>{{ info }}</pre>
  </details>
</template>
