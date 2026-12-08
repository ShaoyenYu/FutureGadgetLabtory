<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { getFundSearch } from '../api/client'

const query = ref('')
const status = ref('idle')
const results = ref([])
const error = ref('')
let activeRequest

watch(query, () => {
  activeRequest?.abort()
  activeRequest = undefined
  status.value = 'idle'
  results.value = []
  error.value = ''
}, { flush: 'sync' })
onBeforeUnmount(() => activeRequest?.abort())

async function search() {
  const keyword = query.value.trim()
  if (!keyword || activeRequest) return

  const request = new AbortController()
  activeRequest = request
  status.value = 'loading'
  results.value = []
  error.value = ''
  try {
    const { data } = await getFundSearch(keyword, request.signal)
    if (request.signal.aborted) return
    results.value = data.results
    status.value = results.value.length ? 'success' : 'empty'
  } catch (err) {
    if (request.signal.aborted) return
    const detail = err.response?.data?.detail
    error.value = typeof detail === 'string' ? detail : '搜索失败，请重试。'
    status.value = 'error'
  } finally {
    if (activeRequest === request) activeRequest = undefined
  }
}
</script>

<template>
  <section class="panel fund-search" aria-labelledby="fund-search-title">
    <h2 id="fund-search-title">基金搜索</h2>
    <form class="search-form" role="search" aria-labelledby="fund-search-title" @submit.prevent="search">
      <label for="fund-search-query">基金代码或名称</label>
      <input
        id="fund-search-query"
        v-model="query"
        type="search"
        maxlength="64"
        placeholder="例如：1610、沪深300"
        autocomplete="off"
      >
      <button class="primary" type="submit" :disabled="!query.trim() || status === 'loading'">搜索</button>
    </form>
    <div class="search-status" role="status">
      <span v-if="status === 'loading'">正在搜索…</span>
      <span v-else-if="status === 'empty'">未找到匹配基金，试试更短的关键词。</span>
      <span v-else-if="status === 'error'" class="search-error">{{ error }}</span>
      <span v-else-if="status === 'success'">显示 {{ results.length }} 条东方财富搜索结果</span>
    </div>
    <ul v-if="results.length" class="search-results" aria-label="基金搜索结果">
      <li v-for="fund in results" :key="fund.code">
        <code>{{ fund.code }}</code>
        <a
          class="fund-detail-link"
          :href="`https://fund.eastmoney.com/${encodeURIComponent(fund.code)}.html`"
          :aria-label="`${fund.name}（${fund.code}）：在新标签页打开东方财富基金详情`"
          target="_blank"
          rel="noopener noreferrer"
        >{{ fund.name }} <span aria-hidden="true">↗</span></a>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.fund-search {
  margin-bottom: 16px;
}

h2 {
  font-size: 16px;
  margin: 0 0 12px;
}

.search-form {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.search-form input {
  flex: 1 1 12rem;
  min-width: 0;
  max-width: 22rem;
  padding: 8px 10px;
  color: var(--text);
  background: var(--input-bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  font: inherit;
}

.search-status:not(:empty) {
  margin-top: 10px;
  font-size: 14px;
}

.search-error {
  color: var(--danger);
}

.search-results {
  max-height: 15rem;
  overflow: auto;
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
}

.search-results li {
  display: flex;
  align-items: baseline;
  gap: 12px;
  padding: 8px 0;
  border-top: 1px solid var(--border);
  overflow-wrap: anywhere;
}

.fund-detail-link {
  color: var(--text);
  text-underline-offset: 3px;
}

.fund-detail-link:hover,
.fund-detail-link:focus-visible {
  color: var(--primary);
}
</style>
