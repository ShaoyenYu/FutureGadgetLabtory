<script setup>
import {
  formatAmount,
  formatDrawdownDays,
  formatMetric,
  formatNav,
  formatReturnPercent,
  formatReturnPercentAbs,
  getReturnClass,
  getSharpeClass
} from '../utils/format'
import { getCodeKey } from '../utils/items'

defineProps({
  state: { type: Object, required: true }
})

// resizeKey 对应 useColumnResize 的列宽 key, 与排序 key 不完全一致 (amount/position, drawdown/mdd)
const columns = [
  { label: 'Code', sortKey: 'code', resizeKey: 'code' },
  { label: 'Shares', sortKey: 'shares', resizeKey: 'shares' },
  { label: 'Fund Name', sortKey: 'name', resizeKey: 'name' },
  { label: 'NAV', sortKey: 'nav', resizeKey: 'nav' },
  { label: 'Position', sortKey: 'amount', resizeKey: 'position' },
  { label: 'Return', sortKey: 'return', resizeKey: 'return' },
  { label: 'Sharpe', sortKey: 'sharpe', resizeKey: 'sharpe' },
  { label: 'MDD', sortKey: 'drawdown', resizeKey: 'mdd' },
  { label: 'MDD Duration', sortKey: 'mddDuration', resizeKey: 'mddDuration' }
]
</script>

<template>
  <div class="portfolio" :style="state.columnStyle">
    <div class="portfolio-toolbar">
      <button class="sort-order" @click="state.clearItems">
        Clear All
      </button>
      <button class="sort-order" @click="state.exportCsv">
        Export CSV
      </button>
      <label class="sort-order import-label">
        Import CSV
        <input type="file" accept=".csv" @change="state.importCsv($event)" />
      </label>
      <div class="position-import-group">
        <input
          v-model="state.positionImportDate"
          type="date"
          class="position-date-input"
          aria-label="Position snapshot date"
        />
        <button
          type="button"
          class="sort-order"
          :disabled="state.importingPosition || !state.positionImportDate"
          @click="state.importLedgerPositions"
        >
          {{ state.importingPosition ? '导入中...' : '导入仓位' }}
        </button>
      </div>
    </div>
    <div class="portfolio-head">
      <div
        v-for="column in columns"
        :key="column.sortKey"
        class="sort-header header-cell"
        @click="state.toggleSort(column.sortKey)"
      >
        {{ ` ${column.label} ` }}<span class="sort-icons">
          <span :class="{ active: state.sortKey === column.sortKey && state.sortOrder === 'asc' }">▲</span>
          <span :class="{ active: state.sortKey === column.sortKey && state.sortOrder === 'desc' }">▼</span>
        </span>
        <span class="col-resizer" @mousedown="state.startResize(column.resizeKey, $event)"></span>
      </div>
      <div class="header-cell action-header">
        <span class="col-resizer" @mousedown="state.startResize('action', $event)"></span>
      </div>
    </div>
    <div v-for="entry in state.entries" :key="entry.index" class="portfolio-row">
      <input v-model="entry.item.code" placeholder="e.g. 015202" />
      <input
        v-if="state.showTotalAmount"
        v-model.number="entry.item.shares"
        type="number"
        min="0"
        step="1"
      />
      <div v-else class="portfolio-meta">
        ***
      </div>
      <div class="portfolio-meta">
        <a
          v-if="getCodeKey(entry.item)"
          class="fund-link"
          :href="`https://fundf10.eastmoney.com/jjjz_${getCodeKey(entry.item)}.html`"
          target="_blank"
          rel="noreferrer"
        >
          {{ state.fundNameMap[getCodeKey(entry.item)] || '-' }}
        </a>
        <span v-else>{{ state.fundNameMap[getCodeKey(entry.item)] || '-' }}</span>
      </div>
      <div class="portfolio-meta">
        {{ formatNav(state.fundNavEntryMap[getCodeKey(entry.item)]?.value) }}
        <time
          v-if="state.fundNavEntryMap[getCodeKey(entry.item)]"
          class="nav-date"
          :datetime="state.fundNavEntryMap[getCodeKey(entry.item)].date"
        >{{ state.fundNavEntryMap[getCodeKey(entry.item)].date }}</time>
      </div>
      <div class="portfolio-meta">
        {{ state.showTotalAmount ? formatAmount(state.getFundAmount(entry.item)) : '***' }}
      </div>
      <div class="portfolio-meta" :class="getReturnClass(state.getFundReturnRate(entry.item))">
        {{ formatReturnPercent(state.getFundReturnRate(entry.item)) }}
      </div>
      <div class="portfolio-meta" :class="getSharpeClass(state.getFundSharpe(entry.item))">
        {{ formatMetric(state.getFundSharpe(entry.item)) }}
      </div>
      <div class="portfolio-meta mdd-value">
        {{ formatReturnPercentAbs(state.getFundDrawdown(entry.item)) }}
      </div>
      <div class="portfolio-meta mdd-days">
        {{ formatDrawdownDays(state.getFundDrawdownDays(entry.item)) }}
      </div>
      <button class="ghost delete-button" :disabled="state.items.length === 1" @click="state.removeItem(entry.index)">
        ✕
      </button>
    </div>
    <button class="add" @click="state.addItem">Add Fund</button>
  </div>
</template>
