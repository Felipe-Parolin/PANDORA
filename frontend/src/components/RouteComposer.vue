<script setup>
import { computed, onMounted, ref, toRef, watch } from 'vue'
import { ArrowDown, ArrowDownToLine, ArrowUp, ArrowUpFromLine, MapPin, Package, RefreshCw, Route, Send, Truck } from 'lucide-vue-next'
import { api, apiError } from '../services/api'
import { formatDate, formatNumber, formatPlate } from '../services/formatters'

const props = defineProps({ vehicles: { type: Array, required: true }, today: { type: String, required: true }, day: { type: String, required: true } })
const emit = defineEmits(['published'])
const day = toRef(props, 'day')
const clock = new Intl.DateTimeFormat('en-GB', { timeZone: 'America/Sao_Paulo', hour: '2-digit', minute: '2-digit' })
const operations = [{ id: 'DELIVERY', label: 'Entregar' }, { id: 'RETURN', label: 'Coletar' }, { id: 'BOTH', label: 'Os dois' }]
const operation = ref('BOTH')
const vehicleId = ref('')
const driverId = ref('')
const departure = ref(defaultDeparture())
const stops = ref([])
const drivers = ref([])
const selection = ref([])
const maxStops = ref(8)
const loading = ref(false)
const sending = ref(false)
const queueError = ref('')
const driverError = ref('')
const sendError = ref('')
const summaryPanel = ref(null)
let queueRequest = 0

const availableVehicles = computed(() => props.vehicles.filter(vehicle => vehicle.status === 'AVAILABLE' && vehicle.capacity_kg > 0))
const vehicle = computed(() => availableVehicles.value.find(item => item.id === vehicleId.value))
const visibleStops = computed(() => stops.value.filter(stop => operation.value === 'BOTH' || stop.leg === operation.value))
const selectedStops = computed(() => {
  const byId = new Map(stops.value.map(stop => [stop.id, stop]))
  return selection.value.flatMap(entry => {
    const stop = byId.get(entry.id)
    if (!stop) return []
    const items = stop.items.filter(item => entry.item_ids.includes(item.id))
    return [{ ...stop, items, weight: items.reduce((sum, item) => sum + hundredths(item.weight_kg), 0) }]
  })
})
const selectedCount = computed(() => selectedStops.value.reduce((count, stop) => count + stop.items.length, 0))
const selectionLabel = computed(() => `${selectedCount.value} ${selectedCount.value === 1 ? 'equipamento' : 'equipamentos'}`)
const capacity = computed(() => hundredths(vehicle.value?.capacity_kg ?? 0))
const load = computed(() => {
  const initial = selectedStops.value.filter(stop => stop.leg === 'DELIVERY').reduce((weight, stop) => weight + stop.weight, 0)
  let current = initial
  let peak = initial
  for (const stop of selectedStops.value) {
    current += stop.leg === 'DELIVERY' ? -stop.weight : stop.weight
    peak = Math.max(peak, current)
  }
  return { initial, peak, final: current }
})
const overload = computed(() => Boolean(vehicle.value && load.value.peak > capacity.value))
const canSend = computed(() => vehicle.value && driverId.value && day.value && departure.value
  && selectedCount.value && !overload.value && !loading.value && !sending.value)
const hundredths = weight => Math.round(Number(weight) * 100)
const kg = value => `${formatNumber(value / 100)} kg`
const hasWeight = item => Number(item.weight_kg) > 0
const operationLabel = leg => leg === 'DELIVERY' ? 'Entrega' : 'Coleta'
const checked = (stop, item) => selection.value.find(entry => entry.id === stop.id)?.item_ids.includes(item.id) || false

function defaultDeparture() {
  if (day.value !== props.today) return '08:00'
  const [hours, minutes] = clock.format(new Date()).split(':').map(Number)
  const next = Math.min(1439, Math.max(480, Math.ceil((hours * 60 + minutes + 5) / 15) * 15))
  return `${String(Math.floor(next / 60)).padStart(2, '0')}:${String(next % 60).padStart(2, '0')}`
}

function toggleItem(stop, item) {
  if (!vehicle.value || !hasWeight(item) || !stop.address.trim()) return
  const entry = selection.value.find(current => current.id === stop.id)
  if (!entry) {
    if (selection.value.length < maxStops.value) selection.value.push({ id: stop.id, item_ids: [item.id] })
    return
  }
  if (entry.item_ids.includes(item.id)) {
    entry.item_ids = entry.item_ids.filter(id => id !== item.id)
    if (!entry.item_ids.length) selection.value = selection.value.filter(current => current.id !== stop.id)
  } else {
    entry.item_ids.push(item.id)
  }
}

function moveStop(index, offset) {
  const destination = index + offset
  if (destination < 0 || destination >= selection.value.length) return
  const [stop] = selection.value.splice(index, 1)
  selection.value.splice(destination, 0, stop)
}

function changeOperation(value) {
  operation.value = value
  const visible = new Set(visibleStops.value.map(stop => stop.id))
  selection.value = selection.value.filter(stop => visible.has(stop.id))
}

async function loadQueue() {
  const request = ++queueRequest
  if (!day.value) {
    stops.value = []
    loading.value = false
    return
  }
  queueError.value = ''
  loading.value = true
  try {
    const { data } = await api.get('/route-plans/queue/', { params: { date: day.value } })
    if (request !== queueRequest) return
    stops.value = data.stops
    maxStops.value = data.max_stops
    const available = new Map(data.stops.map(stop => [stop.id, new Set(stop.items.filter(hasWeight).map(item => item.id))]))
    selection.value = selection.value.map(stop => ({
      id: stop.id,
      item_ids: stop.item_ids.filter(id => available.get(stop.id)?.has(id)),
    })).filter(stop => stop.item_ids.length)
  } catch (exception) {
    if (request === queueRequest) queueError.value = apiError(exception)
  } finally {
    if (request === queueRequest) loading.value = false
  }
}

async function loadDrivers() {
  driverError.value = ''
  try {
    const { data } = await api.get('/route-plans/drivers/')
    drivers.value = data.drivers
  } catch (exception) {
    driverError.value = apiError(exception)
  }
}

async function sendRoute() {
  if (!canSend.value) return
  sending.value = true
  sendError.value = ''
  try {
    const { data: draft } = await api.post('/route-plans/compose/', {
      date: day.value, start: departure.value, vehicle: vehicleId.value, driver: driverId.value,
      stops: selection.value,
    }, { silentNotification: true })
    const { data: published } = await api.post('/route-plans/', { proposal: draft.proposal }, { silentNotification: true })
    selection.value = []
    emit('published', published)
  } catch (exception) {
    sendError.value = apiError(exception)
  } finally {
    sending.value = false
  }
}

watch(day, () => {
  queueRequest += 1
  loading.value = false
  selection.value = []
  stops.value = []
  queueError.value = ''
  sendError.value = ''
  departure.value = defaultDeparture()
  if (vehicleId.value) loadQueue()
})
watch(vehicleId, value => {
  sendError.value = ''
  if (value && !stops.value.length && !loading.value) loadQueue()
})
onMounted(loadDrivers)
</script>

<template>
  <form class="route-composer" @submit.prevent="sendRoute">
    <section class="panel composer-setup" aria-labelledby="composer-title">
      <div class="composer-intro">
        <span class="composer-icon"><Route :size="24" aria-hidden="true" /></span>
        <div>
          <h2 id="composer-title">Montar roteiro</h2>
          <p>Escolha o veículo e marque os equipamentos que vão na viagem.</p>
        </div>
      </div>
      <div class="composer-controls">
        <div class="form-field">
          <label for="composer-vehicle"><Truck :size="15" /> Veículo</label>
          <AppSelect id="composer-vehicle" v-model="vehicleId" searchable :disabled="sending" required>
            <option value="">Selecione o veículo</option>
            <option v-for="entry in availableVehicles" :key="entry.id" :value="entry.id">
              {{ formatPlate(entry.plate) }} · {{ entry.model }} · {{ formatNumber(entry.capacity_kg) }} kg
            </option>
          </AppSelect>
          <small v-if="!availableVehicles.length" class="composer-muted">É preciso ter um veículo ativo com capacidade cadastrada.</small>
        </div>
        <fieldset class="composer-operation" :disabled="sending">
          <legend>Operação</legend>
          <div class="composer-segment">
            <label v-for="option in operations" :key="option.id" :class="{ selected: operation === option.id }">
              <input type="radio" name="composer-operation" :value="option.id" :checked="operation === option.id" @change="changeOperation(option.id)" />
              {{ option.label }}
            </label>
          </div>
        </fieldset>
      </div>
    </section>

    <div class="composer-workspace">
      <section class="panel composer-queue" aria-labelledby="composer-queue-title">
        <header>
          <div><h2 id="composer-queue-title">Equipamentos do dia</h2><p>{{ formatDate(day, { weekday: 'long', day: 'numeric', month: 'long' }) }}</p></div>
          <button type="button" class="icon-btn" aria-label="Atualizar equipamentos do dia" title="Atualizar equipamentos do dia" :disabled="!vehicle || !day || loading || sending" @click="loadQueue"><RefreshCw :size="17" /></button>
        </header>
        <div v-if="!vehicle || !day || queueError || loading || !visibleStops.length" class="composer-empty">
          <Package :size="25" aria-hidden="true" />
          <p v-if="!vehicle">Selecione um veículo para ver os equipamentos disponíveis.</p>
          <p v-else-if="!day">Escolha a data da viagem.</p>
          <p v-else-if="queueError" class="error-message" role="alert">{{ queueError }}</p>
          <p v-else-if="loading" role="status">Carregando equipamentos…</p>
          <p v-else>Nenhum equipamento disponível para esta operação no dia escolhido.</p>
        </div>
        <div v-else class="composer-queue-list">
          <article v-for="stop in visibleStops" :key="stop.id" class="composer-stop" :class="{ 'has-selection': selection.some(entry => entry.id === stop.id) }">
            <header>
              <div>
                <span class="composer-leg" :class="{ pickup: stop.leg === 'RETURN' }">
                  <ArrowDownToLine v-if="stop.leg === 'DELIVERY'" :size="14" /><ArrowUpFromLine v-else :size="14" />
                  {{ operationLabel(stop.leg) }}
                </span>
                <h3>{{ stop.customer_name }}</h3>
                <p><MapPin :size="14" /> {{ stop.address || 'Endereço pendente' }}<template v-if="stop.complement"> · {{ stop.complement }}</template></p>
              </div>
              <div class="composer-stop-reference">
                <strong>{{ stop.quote_number }}</strong>
                <span>{{ stop.scheduled_at ? `Horário marcado ${clock.format(new Date(stop.scheduled_at))}` : 'Horário flexível' }}</span>
              </div>
            </header>
            <label v-for="item in stop.items" :key="item.id" class="composer-item" :class="{ checked: checked(stop, item) }">
              <input type="checkbox" :checked="checked(stop, item)" :disabled="sending || !hasWeight(item) || !stop.address.trim() || (selection.length >= maxStops && !selection.some(entry => entry.id === stop.id))" @change="toggleItem(stop, item)" />
              <span><strong>{{ item.name }}</strong><small>{{ item.code }}</small></span>
              <span class="composer-item-weight">{{ hasWeight(item) ? kg(hundredths(item.weight_kg)) : 'Peso pendente' }}</span>
            </label>
          </article>
        </div>
      </section>

      <aside ref="summaryPanel" class="panel composer-summary" aria-labelledby="composer-summary-title">
        <header><div><h2 id="composer-summary-title">Seu roteiro</h2><p>{{ selectionLabel }} · {{ selection.length }}/{{ maxStops }} paradas</p></div><Truck :size="21" aria-hidden="true" /></header>
        <div class="composer-summary-body">
          <div class="composer-load" :class="{ overload }">
            <div><span>Pico de carga</span><strong>{{ kg(load.peak) }}</strong></div>
            <span class="composer-muted">{{ vehicle ? `Limite de ${kg(capacity)}` : 'Selecione o veículo para ver o limite' }}</span>
            <progress v-if="vehicle" :value="Math.min(load.peak, capacity)" :max="capacity" aria-label="Capacidade de carga ocupada" />
            <div v-if="vehicle && selectedCount" class="composer-weight-details">
              <span>Saída <b>{{ kg(load.initial) }}</b></span>
              <span>Retorno <b>{{ kg(load.final) }}</b></span>
            </div>
            <p v-if="overload" role="alert">Carga excedida em {{ kg(load.peak - capacity) }}. Reordene as paradas ou retire equipamentos.</p>
          </div>

          <p v-if="!selectedCount" class="composer-muted composer-selection-empty">Marque os equipamentos para montar a sequência de paradas.</p>
          <ol v-else class="composer-order" aria-label="Sequência de paradas">
            <li v-for="(stop, index) in selectedStops" :key="stop.id">
              <div><strong>{{ stop.customer_name }}</strong><small>{{ operationLabel(stop.leg) }} · {{ kg(stop.weight) }}</small></div>
              <div class="composer-order-actions">
                <button type="button" class="icon-btn" :aria-label="`Subir parada de ${stop.customer_name}`" :disabled="index === 0 || sending" @click="moveStop(index, -1)"><ArrowUp :size="15" /></button>
                <button type="button" class="icon-btn" :aria-label="`Descer parada de ${stop.customer_name}`" :disabled="index === selectedStops.length - 1 || sending" @click="moveStop(index, 1)"><ArrowDown :size="15" /></button>
              </div>
            </li>
          </ol>

          <div class="composer-dispatch">
            <div class="form-field">
              <label for="composer-driver">Motorista</label>
              <AppSelect id="composer-driver" v-model="driverId" searchable :disabled="sending" required>
                <option value="">Selecione o motorista</option>
                <option v-for="driver in drivers" :key="driver.id" :value="driver.id">{{ driver.name }}</option>
              </AppSelect>
              <button v-if="driverError" type="button" class="text-link" @click="loadDrivers">Tentar carregar motoristas novamente</button>
            </div>
            <div class="form-field"><label for="composer-departure">Saída prevista</label><AppDateTime id="composer-departure" v-model="departure" type="time" :disabled="sending" required /></div>
          </div>
          <p v-if="sendError" class="error-message" role="alert">{{ sendError }}</p>
          <button class="btn primary composer-send" :disabled="!canSend"><Send :size="17" />{{ sending ? 'Enviando…' : 'Enviar ao motorista' }}</button>
        </div>
      </aside>
    </div>
    <div v-if="selectedCount" class="composer-mobile-load" :class="{ overload }">
      <span><strong>{{ kg(load.peak) }} / {{ kg(capacity) }}</strong><small>{{ overload ? 'Limite excedido' : selectionLabel }}</small></span>
      <button type="button" class="btn secondary" @click="summaryPanel?.scrollIntoView({ block: 'start' })">Ver roteiro</button>
    </div>
  </form>
</template>

<style scoped>
.route-composer { display: grid; gap: 18px; margin-bottom: 16px; }
.composer-setup { padding: 21px 23px; }
.composer-intro { display: flex; align-items: center; gap: 14px; margin-bottom: 19px; }
.composer-intro h2, .composer-workspace h2, .composer-stop h3 { margin: 0; }
.composer-intro h2 { font-size: 1.45rem; }
.composer-intro p, .composer-workspace header p { margin: 3px 0 0; color: var(--muted); }
.composer-icon { display: grid; place-items: center; flex: 0 0 48px; height: 48px; border-radius: 10px; background: var(--amber-soft); color: var(--ink); }
.composer-controls { display: grid; grid-template-columns: minmax(200px, 1.3fr) minmax(225px, 1fr); gap: 14px; align-items: start; }
.composer-controls label:has(svg) { display: flex; align-items: center; gap: 6px; }
.composer-operation { min-width: 0; margin: 0; padding: 0; border: 0; }
.composer-operation legend { margin-bottom: 7px; padding: 0; color: var(--muted); font-size: .78rem; font-weight: 700; }
.composer-segment { display: grid; grid-template-columns: repeat(3, 1fr); gap: 3px; padding: 3px; border: 1px solid var(--line); border-radius: 8px; background: var(--surface-soft); }
.composer-segment label { position: relative; display: grid; place-items: center; min-height: 35px; padding: 3px 6px; border-radius: 5px; color: var(--muted); font-size: .83rem; font-weight: 700; cursor: pointer; }
.composer-segment label.selected { background: var(--amber); color: var(--ink); }
.composer-segment label:focus-within { outline: 2px solid var(--amber); outline-offset: 2px; }
.composer-segment input { position: absolute; width: 1px; height: 1px; opacity: 0; }
.composer-workspace { display: grid; grid-template-columns: minmax(0, 1fr) minmax(290px, .54fr); align-items: start; gap: 18px; }
.composer-workspace > .panel { min-width: 0; }
.composer-workspace > .panel > header { gap: 9px; }
.composer-workspace h2 { font-size: 1.05rem; }
.composer-workspace header p { font-size: .8rem; }
.composer-queue > header p { text-transform: capitalize; }
.composer-empty { display: grid; justify-items: center; align-content: center; gap: 7px; min-height: 195px; padding: 20px; color: var(--muted); text-align: center; }
.composer-empty p { margin: 0; }
.composer-queue-list, .composer-summary-body { display: grid; gap: 12px; padding: 15px; }
.composer-stop { min-width: 0; overflow: hidden; border: 1px solid var(--line); border-radius: 9px; }
.composer-stop.has-selection { border-color: var(--amber-line); }
.composer-stop > header { display: flex; justify-content: space-between; align-items: start; gap: 10px; padding: 12px 13px; background: var(--surface-soft); }
.composer-stop h3 { margin-top: 4px; overflow-wrap: anywhere; font-size: .94rem; }
.composer-stop header p { display: flex; align-items: start; gap: 5px; overflow-wrap: anywhere; }
.composer-stop header svg { flex: 0 0 auto; }
.composer-leg { display: inline-flex; align-items: center; gap: 4px; color: var(--burnt); font-size: .77rem; font-weight: 750; }
.composer-leg.pickup { color: #805400; }
.composer-stop-reference { display: grid; flex: 0 0 auto; gap: 4px; text-align: right; font-size: .76rem; color: var(--muted); }
.composer-item { display: grid; grid-template-columns: auto minmax(0, 1fr) auto; align-items: center; gap: 9px; padding: 10px 13px; border-top: 1px solid var(--line); cursor: pointer; }
.composer-item.checked { background: var(--amber-soft); }
.composer-item:has(input:disabled) { cursor: default; }
.composer-item input { width: 17px; height: 17px; margin: 0; accent-color: var(--amber); }
.composer-item strong, .composer-item small, .composer-order strong, .composer-order small { display: block; overflow-wrap: anywhere; }
.composer-item small, .composer-order small, .composer-muted { margin-top: 2px; color: var(--muted); font-size: .8rem; }
.composer-item-weight { color: var(--muted); font-size: .79rem; font-weight: 650; }
.composer-summary { position: sticky; top: 12px; }
.composer-summary > header > svg { color: var(--burnt); }
.composer-load { display: grid; gap: 5px; padding: 11px 13px; border: 1px solid var(--amber-line); border-radius: 8px; background: #fff9ed; }
.composer-load > div { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.composer-load > div > strong { font-size: 1.28rem; color: var(--ink); }
.composer-load progress { width: 100%; height: 9px; margin-block: 4px; accent-color: var(--amber); }
.composer-load.overload { border-color: #d7aca5; background: #fdf1ee; }
.composer-load.overload strong, .composer-load.overload p { color: #982d20; }
.composer-load.overload progress { accent-color: #bb3e2f; }
.composer-load p { margin: 2px 0 0; font-size: .82rem; }
.composer-weight-details { font-size: .8rem; color: var(--muted); }
.composer-weight-details b { color: var(--ink); }
.composer-selection-empty { margin: 0; }
.composer-order { margin: 0; padding-left: 22px; }
.composer-order li { padding: 5px 0 6px 2px; border-bottom: 1px solid var(--line); }
.composer-order li > div { display: inline-block; vertical-align: middle; width: calc(100% - 72px); }
.composer-order li > .composer-order-actions { display: inline-flex; justify-content: end; gap: 3px; width: 72px; }
.composer-order-actions .icon-btn { width: 30px; min-width: 30px; height: 32px; padding: 2px; }
.composer-dispatch { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 9px; }
.composer-send { width: 100%; justify-content: center; }
.composer-mobile-load { display: none; }
@media (max-width: 700px) {
  .composer-workspace { grid-template-columns: 1fr; }
  .composer-summary { position: static; scroll-margin-top: 78px; }
  .route-composer:has(.composer-mobile-load) { padding-bottom: 70px; }
  .composer-mobile-load { position: fixed; z-index: 15; bottom: max(8px, env(safe-area-inset-bottom)); left: 10px; right: 10px; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 8px 11px; border: 1px solid var(--amber-line); border-radius: 9px; background: #fff9ed; box-shadow: 0 6px 18px #1a1c2024; }
  .composer-mobile-load small { display: block; color: var(--muted); }
  .composer-mobile-load.overload { color: #982d20; border-color: #d7aca5; background: #fdf1ee; }
}
@media (max-width: 620px) { .composer-controls { grid-template-columns: 1fr; } }
@media (max-width: 420px) { .composer-setup { padding: 15px; } .composer-stop > header { flex-wrap: wrap; } .composer-stop-reference { text-align: left; } }
</style>
