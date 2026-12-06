<script setup>
import { computed, ref, watch } from 'vue'
import { FileDown, Route } from 'lucide-vue-next'
import { api, apiError, can, fetchAll, rows } from '../services/api'
import { formatDate, transportStatusLabel } from '../services/formatters'
import StatusBadge from './StatusBadge.vue'

const props = defineProps({ context: { type: Object, required: true }, day: { type: String, required: true } })
const emit = defineEmits(['focus-route'])
const tasks = ref([])
const loading = ref(false)
const busy = ref(false)
const error = ref('')
let requestId = 0
const title = computed(() => {
  if (props.context.trip) return `Transporte #${props.context.trip}`
  if (props.context.quote) return `Transporte da locação ${props.context.quote}`
  if (props.context.leg === 'RETURN') return 'Coletas em aberto'
  if (props.context.leg === 'DELIVERY') return 'Entregas em aberto'
  return 'Programação da semana'
})
const clock = new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit' })
const dayInBrasilia = new Intl.DateTimeFormat('sv-SE', { timeZone: 'America/Sao_Paulo' })
const canOperate = task => can('logistics.manage') && !task.route_plan
  && (task.status === 'IN_TRANSIT' || (task.status === 'PLANNED' && task.vehicle && task.driver && task.scheduled_at))

async function load() {
  const request = ++requestId
  const { trip, quote, leg, agenda } = props.context
  loading.value = true
  error.value = ''
  try {
    let result
    if (trip) {
      const { data } = await api.get(`/transport-tasks/${trip}/`)
      result = [data]
    } else if (agenda) {
      const end = new Date(`${props.day}T12:00:00Z`)
      end.setUTCDate(end.getUTCDate() + 6)
      const { data } = await api.get('/transport-tasks/agenda/', { params: { start: props.day, end: end.toISOString().slice(0, 10) } })
      result = rows(data)
    } else {
      const { data } = await fetchAll('/transport-tasks/', { params: quote ? { search: quote } : { leg } })
      result = rows(data).filter(task => quote ? task.quote_number === quote : ['PLANNED', 'IN_TRANSIT'].includes(task.status))
    }
    if (request === requestId) tasks.value = result
  } catch (exception) {
    if (request === requestId) error.value = apiError(exception)
  } finally {
    if (request === requestId) loading.value = false
  }
}

async function operate(task) {
  busy.value = true
  error.value = ''
  try {
    const action = task.status === 'IN_TRANSIT' ? 'complete' : 'start'
    await api.post(`/transport-tasks/${task.id}/${action}/`)
    await load()
  } catch (exception) {
    error.value = apiError(exception)
  } finally {
    busy.value = false
  }
}

async function download(task) {
  try {
    const { data } = await api.get(`/transport-tasks/${task.id}/loading-order/`, { responseType: 'blob' })
    const url = URL.createObjectURL(data)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `ordem-carregamento-${task.id}.pdf`
    document.body.appendChild(anchor)
    anchor.click()
    anchor.remove()
    URL.revokeObjectURL(url)
  } catch (exception) {
    error.value = apiError(exception)
  }
}

watch(() => [props.context, props.context.agenda && props.day], load, { immediate: true })
</script>

<template>
  <section class="panel transport-context">
    <header>
      <h2>{{ title }}</h2>
      <router-link :to="{ name: 'logistics', query: { date: day } }" class="text-link">Fechar consulta</router-link>
    </header>
    <p v-if="loading" class="context-note" role="status">Carregando transporte…</p>
    <p v-else-if="error" class="context-note error-message" role="alert">{{ error }}</p>
    <p v-else-if="!tasks.length" class="context-note">Nenhum transporte encontrado.</p>
    <ul v-if="!loading && tasks.length" class="context-tasks">
      <li v-for="task in tasks" :key="task.id">
        <div>
          <strong>{{ task.leg_label }} · {{ task.customer_name }}</strong>
          <small>{{ task.quote_number }} · {{ task.address }}</small>
          <small v-if="task.scheduled_at">{{ formatDate(task.scheduled_at) }} · {{ clock.format(new Date(task.scheduled_at)) }}</small>
        </div>
        <StatusBadge :value="task.status" :label="transportStatusLabel(task.status)" />
        <button v-if="task.route_plan" type="button" class="btn secondary" @click="emit('focus-route', task.route_plan, task.scheduled_at ? dayInBrasilia.format(new Date(task.scheduled_at)) : day)"><Route :size="16" /> Ver roteiro</button>
        <button v-else-if="canOperate(task)" type="button" class="btn primary" :disabled="busy" @click="operate(task)">{{ task.status === 'IN_TRANSIT' ? 'Concluir' : 'Iniciar' }}</button>
        <button v-if="task.route_plan || task.vehicle" type="button" class="icon-btn" aria-label="Baixar ordem de carregamento" title="Baixar ordem de carregamento" @click="download(task)"><FileDown :size="17" /></button>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.transport-context { margin-bottom: 16px; }
.transport-context h2 { margin: 0; font-size: 1rem; }
.context-note { margin: 12px 18px; }
.context-tasks { margin: 0; padding: 0; list-style: none; max-height: 320px; overflow: auto; }
.context-tasks li { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; padding: 10px 18px; border-top: 1px solid var(--line); }
.context-tasks li div { flex: 1 1 200px; overflow-wrap: anywhere; }
.context-tasks small { display: block; color: var(--muted); }
</style>
