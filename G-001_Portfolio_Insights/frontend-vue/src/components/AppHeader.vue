<script setup>
defineProps({
  state: { type: Object, required: true }
})
</script>

<template>
  <div class="header-bar">
    <div class="header-block">
      <div class="header">G-001 Portfolio Insiights</div>
      <div class="header-subtitle">未来ガジェット研究所</div>
    </div>
    <button class="theme-toggle" @click="state.toggleTheme">
      {{ state.theme === 'dark' ? 'Light Mode' : 'Dark Mode' }}
    </button>
  </div>
</template>
