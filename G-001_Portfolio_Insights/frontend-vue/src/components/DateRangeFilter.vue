<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { enhanceDateRange } from '../utils/dateRangePicker'
import { PRESETS, getPresetRange } from '../utils/dateRange'
import { formatDate } from '../utils/format'
import '../date-range.css'

const props = defineProps({
  state: { type: Object, required: true }
})

const fieldEl = ref(null)
const today = formatDate(new Date())

const activePreset = computed(() => PRESETS.find((preset) => {
  const { start, end } = getPresetRange(preset)
  return props.state.startDate === start && props.state.endDate === end
}))

// 等起止颠倒的纠正生效后再请求; 手动输入年份时的中间值 (如 0002) 不触发
const reload = async () => {
  await nextTick()
  const { startDate, endDate } = props.state
  if (startDate >= '2000-01-01' && endDate >= '2000-01-01') props.state.calculate()
}

const applyPreset = (preset) => {
  const { start, end } = getPresetRange(preset)
  props.state.startDate = start
  props.state.endDate = end
  reload()
}

onMounted(() => enhanceDateRange(fieldEl.value))
</script>

<template>
  <div class="time-filter">
    <div class="time-presets">
      <button
        v-for="preset in PRESETS"
        :key="preset"
        type="button"
        class="chip"
        :class="{ on: preset === activePreset }"
        :aria-pressed="preset === activePreset"
        @click="applyPreset(preset)"
      >{{ preset }}</button>
    </div>
    <div ref="fieldEl" class="date-range">
      <input v-model="state.startDate" type="date" :max="today" aria-label="Start Date" @change="reload" />
      <span class="range-sep">~</span>
      <input v-model="state.endDate" type="date" :max="today" aria-label="End Date" @change="reload" />
    </div>
  </div>
</template>
