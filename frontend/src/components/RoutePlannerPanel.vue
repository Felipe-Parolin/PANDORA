<script setup>
import { computed, ref, toRef, watch } from 'vue'
import { Check, MapPin, RefreshCw, Sparkles, Truck } from 'lucide-vue-next'
import { api, apiError, auth, can } from '../services/api'
import { formatDate, formatNumber, transportStatusLabel } from '../services/formatters'
import ModalDialog from './ModalDialog.vue'
import GoogleMapsLinks from './GoogleMapsLinks.vue'
import RouteMap from './RouteMap.vue'
import StatusBadge from './StatusBadge.vue'

const clock = new Intl.DateTimeFormat('pt-BR', { timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit' })
const props = defineProps({ activeRoute: String, day: { type: String, required: true }, canPlan: Boolean })
const day = toRef(props, 'day')
const opening = ref('08:00')
const closing = ref('18:00')
const suggested = ref(null)
const routes = ref([])
const drivers = ref([])
const selectedDrivers = ref([])
const selected = ref(null)
const useAI = ref(true)
const loading = ref(false)
const busy = ref(false)
const error = ref('')
const message = ref('')
const cancelling = ref(false)
const planning = ref(false)
const planningError = ref('')
const driverLoading = ref(false)
let dateRequest = 0
let detailRequest = 0

const manager = computed(() => can('logistics.manage'))
const operationalStops = computed(() => selected.value?.stops.filter(stop => stop.status !== 'CANCELLED') || [])
const mappedRoutes = computed(() => selected.value ? [{
  key: selected.value.id, color: '#cf7500', label: selected.value.reference, loop: true,
  stops: operationalStops.value.map(stop => ({ ...stop, subtitle: stop.address })),
}] : [])
const firstOpenStop = computed(() => operationalStops.value.find(item => item.status !== 'COMPLETED'))
const time = value => clock.format(new Date(value))
const leg = value => value === 'DELIVERY' ? 'Entrega' : 'Coleta'
const canDrive = route => route.driver === auth.user?.id

async function load() {
  const request = ++dateRequest
  loading.value = true
  error.value = ''
  try {
    const { data } = await api.get('/route-plans/', { params: { date: day.value } })
    if (request === dateRequest) routes.value = data.routes
  } catch (exception) {
    if (request === dateRequest) error.value = apiError(exception)
  } finally {
    if (request === dateRequest) loading.value = false
  }
}

async function openPlanning() {
  planning.value = true
  planningError.value = ''
  if (drivers.value.length || driverLoading.value) return
  driverLoading.value = true
  try {
    const { data } = await api.get('/route-plans/drivers/')
    drivers.value = data.drivers
  } catch (exception) {
    planningError.value = apiError(exception)
  } finally {
    driverLoading.value = false
  }
}

async function generate() {
  if (busy.value) return
  busy.value = true
  planningError.value = ''
  message.value = ''
  try {
    const { data } = await api.post('/route-plans/suggest/', {
      date: day.value, start: opening.value, end: closing.value, drivers: selectedDrivers.value, use_ai: useAI.value,
    }, { silentNotification: true })
    suggested.value = data
    planning.value = false
  } catch (exception) {
    planningError.value = apiError(exception)
  } finally {
    busy.value = false
  }
}

function updateRoute(route) {
  selected.value = route
  const index = routes.value.findIndex(item => item.id === route.id)
  if (index >= 0) routes.value[index] = route
  else routes.value.push(route)
}

async function publish(route) {
  busy.value = true
  error.value = ''
  message.value = ''
  try {
    const { data } = await api.post('/route-plans/', { proposal: route.proposal }, { silentNotification: true })
    suggested.value.routes = suggested.value.routes.filter(item => item.proposal !== route.proposal)
    updateRoute(data)
    message.value = `Roteiro ${data.reference} disponível para ${data.driver_name} aceitar.`
    await openRoute(data)
  } catch (exception) {
    error.value = apiError(exception)
  } finally {
    busy.value = false
  }
}

async function openRoute(route) {
  const request = ++detailRequest
  if (route.stops) selected.value = route
  cancelling.value = false
  try {
    const { data } = await api.get(`/route-plans/${route.id}/`)
    if (request === detailRequest) updateRoute(data)
  } catch (exception) {
    if (request === detailRequest) error.value = apiError(exception)
  }
}

async function changeRoute(action) {
  busy.value = true
  error.value = ''
  message.value = ''
  const route = selected.value
  try {
    const { data } = await api.post(`/route-plans/${route.id}/${action}/`, {}, { silentNotification: true })
    if (action === 'cancel') {
      selected.value = null
      cancelling.value = false
      routes.value = routes.value.filter(item => item.id !== route.id)
      message.value = 'Roteiro cancelado. As paradas voltaram ao planejamento.'
    } else {
      updateRoute(data)
      message.value = 'Roteiro aceito. Você já pode abrir a navegação.'
    }
  } catch (exception) {
    error.value = apiError(exception)
  } finally {
    busy.value = false
  }
}

async function moveStop(stop, action) {
  busy.value = true
  error.value = ''
  try {
    const { data } = await api.post(`/transport-tasks/${stop.id}/${action}/`, {}, { silentNotification: true })
    const updated = selected.value.stops.map(item => item.id === stop.id ? { ...item, status: data.status } : item)
    updateRoute({ ...selected.value, stops: updated })
  } catch (exception) {
    error.value = apiError(exception)
  } finally {
    busy.value = false
  }
}

watch([day, () => props.activeRoute], ([date, activeRoute], [previousDate] = []) => {
  if (date !== previousDate) {
    detailRequest += 1
    selected.value = null
    suggested.value = null
    cancelling.value = false
    message.value = ''
    load()
  }
  if (activeRoute && /^\d+$/.test(activeRoute) && String(selected.value?.id) !== activeRoute) {
    openRoute({ id: Number(activeRoute) })
  }
}, { immediate: true })
</script>

<template>
  <section class="route-planner">
    <ModalDialog v-if="planning && canPlan" title="Sugerir roteiros" @close="!busy && (planning = false)">
      <form class="route-planner-controls" @submit.prevent="generate">
        <p class="route-plan-date">{{ formatDate(day, { weekday: 'long', day: 'numeric', month: 'long' }) }}</p>
        <div class="route-shift">
          <div class="form-field"><label for="route-start">Início da janela</label><input id="route-start" v-model="opening" type="time" required :disabled="busy" /></div>
          <div class="form-field"><label for="route-end">Fim da janela</label><input id="route-end" v-model="closing" type="time" required :disabled="busy" /></div>
        </div>
        <fieldset class="route-drivers" :disabled="busy || driverLoading">
          <legend>Motoristas disponíveis</legend>
          <label v-for="driver in drivers" :key="driver.id" class="check-line">
            <input v-model="selectedDrivers" type="checkbox" :value="driver.id" /> {{ driver.name }}
          </label>
          <p v-if="driverLoading" role="status">Carregando motoristas…</p>
          <p v-else-if="!drivers.length && !planningError" class="muted-text">Nenhum motorista ativo com acesso à Logística.</p>
        </fieldset>
        <label class="check-line route-ai"><input v-model="useAI" type="checkbox" :disabled="busy" /> Usar apoio da IA</label>
        <p v-if="planningError" class="error-message" role="alert">{{ planningError }}</p>
        <div class="modal-actions">
          <button type="button" class="btn secondary" :disabled="busy" @click="planning = false">Fechar</button>
          <span class="spacer" />
          <button class="btn primary" :disabled="busy || !selectedDrivers.length || !day"><Sparkles :size="16" /> {{ busy ? 'Montando roteiros…' : 'Sugerir roteiros' }}</button>
        </div>
      </form>
    </ModalDialog>
    <p v-if="error" class="error-message" role="alert">{{ error }}</p>
    <p v-if="message" class="success-strip" role="status">{{ message }}</p>

    <section v-if="suggested" class="panel">
      <header>
        <h2>Sugestões para {{ formatDate(day) }}</h2>
        <small>{{ suggested.ai_used ? 'Planejamento com apoio da IA' : 'Planejamento por capacidade e agenda' }}</small>
      </header>
      <div class="route-planner-body">
        <article v-for="route in suggested.routes" :key="route.proposal" class="route-suggestion">
          <div>
            <h3>{{ route.vehicle_label }} · {{ route.driver_name }}</h3>
            <p>{{ time(route.starts_at) }}–{{ time(route.ends_at) }} · {{ formatNumber(route.load_kg) }} / {{ formatNumber(route.capacity_kg) }} kg · {{ route.stops.length }} {{ route.stops.length === 1 ? 'parada' : 'paradas' }}</p>
            <ol><li v-for="stop in route.stops" :key="stop.id">{{ leg(stop.leg) }} · {{ stop.address }}</li></ol>
          </div>
          <button type="button" class="btn primary" :disabled="busy" @click="publish(route)">Enviar ao motorista</button>
        </article>
        <p v-if="!suggested.routes.length">Nenhum roteiro para os critérios selecionados. As entregas entram no planejamento após a liberação pré-locação.</p>
        <details v-if="suggested.unplanned.length">
          <summary>{{ suggested.unplanned.length }} parada(s) ainda a planejar</summary>
          <ul><li v-for="stop in suggested.unplanned" :key="stop.id"><router-link :to="{ name: 'logistics', query: { trip: stop.id } }">Viagem #{{ stop.id }}</router-link> · {{ stop.reason }}</li></ul>
        </details>
        <p v-if="suggested.limited" class="muted-text">A consulta trouxe as primeiras 120 paradas. Envie os roteiros e gere novamente para planejar as restantes.</p>
      </div>
    </section>

    <section class="panel">
      <header>
        <h2>{{ manager ? 'Roteiros do dia' : 'Meus roteiros' }}</h2>
        <div class="route-header-actions">
          <button v-if="canPlan" type="button" class="btn secondary" :disabled="busy" @click="openPlanning"><Sparkles :size="16" /> Sugerir roteiros</button>
          <button type="button" class="icon-btn" aria-label="Atualizar roteiros" title="Atualizar roteiros" :disabled="loading || busy" @click="load"><RefreshCw :size="17" /></button>
        </div>
      </header>
      <p v-if="loading" class="route-planner-body" role="status">Carregando roteiros…</p>
      <p v-else-if="!routes.length" class="route-planner-body muted-text">Nenhum roteiro para esta data.</p>
      <div v-else class="route-list">
        <button v-for="route in routes" :key="route.id" type="button" :aria-pressed="selected?.id === route.id" :disabled="busy" @click="openRoute(route)">
          <Truck :size="19" aria-hidden="true" />
          <span><strong>{{ route.reference }} · {{ route.vehicle_label }}</strong><small>{{ time(route.starts_at) }}–{{ time(route.ends_at) }} · {{ route.driver_name }} · {{ route.stops.length }} parada(s)</small></span>
          <span class="route-status">{{ route.accepted_at ? 'Aceito' : 'Aguardando aceite' }}</span>
        </button>
      </div>
    </section>

    <section v-if="selected" class="panel">
      <header>
        <div><h2>{{ selected.reference }} · {{ selected.vehicle_label }}</h2><small>{{ selected.driver_name }} · {{ time(selected.starts_at) }}–{{ time(selected.ends_at) }}</small></div>
        <button v-if="canDrive(selected) && !selected.accepted_at" type="button" class="btn primary" :disabled="busy" @click="changeRoute('accept')"><Check :size="16" /> Aceitar roteiro</button>
      </header>
      <div class="route-planner-body">
        <GoogleMapsLinks v-if="selected.accepted_at" :origin="selected.origin" :stops="operationalStops" />
        <RouteMap v-if="operationalStops.some(stop => Number.isFinite(stop.latitude))" :origin="selected.origin" :routes="mappedRoutes" height="320px" />
        <p v-if="operationalStops.some(stop => !Number.isFinite(stop.latitude))" class="muted-text">Paradas sem coordenadas aparecem pelo endereço na navegação.</p>
        <ol class="route-stops">
          <li v-for="stop in selected.stops" :key="stop.id">
            <div><strong>{{ stop.title }}</strong><small>{{ stop.address }}<template v-if="stop.complement"> · {{ stop.complement }}</template><template v-if="stop.scheduled_at"> · {{ time(stop.scheduled_at) }}</template></small></div>
            <StatusBadge :value="stop.status" :label="transportStatusLabel(stop.status)" />
            <template v-if="selected.accepted_at && (canDrive(selected) || manager) && stop.id === firstOpenStop?.id">
              <button v-if="stop.status === 'PLANNED'" type="button" class="btn secondary" :disabled="busy" @click="moveStop(stop, 'start')"><MapPin :size="16" /> Iniciar parada</button>
              <button v-else-if="stop.status === 'IN_TRANSIT'" type="button" class="btn primary" :disabled="busy" @click="moveStop(stop, 'complete')">Concluir parada</button>
            </template>
          </li>
        </ol>
        <div v-if="manager && selected.stops.every(stop => ['PLANNED', 'CANCELLED'].includes(stop.status))">
          <button v-if="!cancelling" type="button" class="btn secondary" :disabled="busy" @click="cancelling = true">Cancelar roteiro</button>
          <template v-else>
            <p>As paradas voltarão à fila de planejamento.</p>
            <button type="button" class="btn danger" :disabled="busy" @click="changeRoute('cancel')">Confirmar cancelamento</button>
            <button type="button" class="btn secondary" :disabled="busy" @click="cancelling = false">Voltar</button>
          </template>
        </div>
      </div>
    </section>
  </section>
</template>

<style scoped>
.route-planner { display: grid; gap: 16px; }
.route-planner .panel > header { flex-wrap: wrap; gap: 12px; }
.route-header-actions, .route-shift { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.route-planner-body { padding: 16px 20px; }
.route-plan-date { margin: 0; color: var(--muted); text-transform: capitalize; }
.route-planner-controls, .route-planner-body, .route-drivers { display: grid; gap: 12px; }
.route-drivers { grid-template-columns: repeat(auto-fit, minmax(min(100%, 190px), 1fr)); margin: 0; padding: 10px; border: 1px solid var(--line); border-radius: 7px; }
.route-drivers .check-line, .route-ai { margin: 0; }
.route-suggestion, .route-stops li, .route-list button { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.route-suggestion { border-bottom: 1px solid var(--line); padding-bottom: 12px; }
.route-suggestion h3, .route-suggestion p { margin: 0 0 4px; }
.route-suggestion ol, .route-stops { margin-block: 0; padding-left: 24px; }
.route-stops { display: grid; gap: 10px; list-style: decimal; }
.route-stops li { display: list-item; padding: 8px 0; border-bottom: 1px solid var(--line); }
.route-stops li > div { margin-bottom: 4px; }
.route-stops li > button { margin-left: 6px; }
.route-list button { border: 0; border-bottom: 1px solid var(--line); padding: 12px 20px; width: 100%; text-align: left; background: transparent; color: inherit; cursor: pointer; }
.route-list button > span:nth-child(2) { flex: 1; }
.route-list button[aria-pressed="true"] { background: var(--amber-soft); }
.route-list small, .route-stops small { display: block; color: var(--muted); }
.route-status { font-size: .8rem; color: var(--green); font-weight: 650; }
@media (max-width: 540px) {
  .route-header-actions { width: 100%; }
  .route-header-actions > * { flex: 1 1 auto; }
  .route-shift > .form-field { flex: 1; min-width: 105px; }
}
</style>
