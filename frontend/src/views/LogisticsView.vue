<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { CalendarDays, MapPin } from 'lucide-vue-next'
import DayPlanPanel from '../components/DayPlanPanel.vue'
import ModalDialog from '../components/ModalDialog.vue'
import RouteComposer from '../components/RouteComposer.vue'
import RoutePlannerPanel from '../components/RoutePlannerPanel.vue'
import TransportContext from '../components/TransportContext.vue'
import { apiError, can, fetchAll, rows } from '../services/api'

const route = useRoute()
const router = useRouter()
const dateInBrasilia = new Intl.DateTimeFormat('sv-SE', { timeZone: 'America/Sao_Paulo' })
const today = dateInBrasilia.format(new Date())
const day = ref(today)
const vehicles = ref([])
const mapOpen = ref(false)
const planner = ref(null)
const error = ref('')
const notice = ref('')
const manager = computed(() => can('logistics.manage'))
const canPlan = computed(() => manager.value && day.value >= today)
const activeRoute = computed(() => typeof route.query.route === 'string' ? route.query.route : undefined)
const operationDay = computed({
  get: () => day.value,
  set: date => {
    day.value = date
    const { route: selectedRoute, ...query } = route.query
    void router.replace({ name: 'logistics', query: { ...query, date } })
  },
})
const transportContext = computed(() => {
  const { trip, quote, leg, tab } = route.query
  if (typeof trip === 'string' && /^\d+$/.test(trip)) return { trip }
  if (typeof quote === 'string') return { quote }
  if (leg === 'RETURN' || leg === 'DELIVERY') return { leg }
  if (tab === 'agenda') return { agenda: true }
  return null
})

watch(() => route.query.date, date => {
  if (typeof date === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date))) day.value = date
}, { immediate: true })
watch(() => route.query.tab, tab => { if (tab === 'dayplan') mapOpen.value = true }, { immediate: true })

async function focusRoute(id, date = day.value) {
  await router.replace({ name: 'logistics', query: { date, route: String(id) } })
  await nextTick()
  planner.value?.scrollIntoView({ block: 'start' })
}

async function routePublished(published) {
  notice.value = `Roteiro ${published.reference} enviado para ${published.driver_name}.`
  await focusRoute(published.id, dateInBrasilia.format(new Date(published.starts_at)))
}

async function closeMap() {
  mapOpen.value = false
  if (route.query.tab === 'dayplan') {
    const { tab, ...query } = route.query
    await router.replace({ name: 'logistics', query })
  }
}

onMounted(async () => {
  if (route.query.tab === 'vehicles') {
    await router.replace({ name: 'vehicles' })
    return
  }
  if (!manager.value) return
  try {
    vehicles.value = rows((await fetchAll('/vehicles/')).data)
  } catch (exception) {
    error.value = apiError(exception)
  }
})
</script>

<template>
  <div class="page logistics-page">
    <header class="page-heading compact logistics-heading">
      <div>
        <span class="eyebrow">MOVIMENTAÇÃO DE EQUIPAMENTOS</span>
        <h1>Transporte</h1>
        <p>Planeje entregas e coletas apenas quando a locação precisar de veículo.</p>
      </div>
      <div class="logistics-heading-actions">
        <div class="form-field">
          <label for="logistics-date"><CalendarDays :size="15" /> Dia da operação</label>
          <AppDateTime id="logistics-date" v-model="operationDay" type="date" required />
        </div>
        <button type="button" class="btn secondary" @click="mapOpen = true"><MapPin :size="16" /> Mapa e PDF do dia</button>
      </div>
    </header>
    <GeneralError v-if="error" :message="error" @close="error = ''" />
    <SuccessNotice v-if="notice" :message="notice" @close="notice = ''" />

    <TransportContext v-if="transportContext" :context="transportContext" :day="day" @focus-route="focusRoute" />
    <RouteComposer v-if="canPlan" :day="day" :vehicles="vehicles" :today="today" @published="routePublished" />
    <div ref="planner" class="logistics-routes">
      <RoutePlannerPanel :day="day" :active-route="activeRoute" :can-plan="canPlan" />
    </div>

    <ModalDialog v-if="mapOpen" title="Mapa e PDF do dia" wide @close="closeMap">
      <DayPlanPanel v-model:day="operationDay" />
    </ModalDialog>
  </div>
</template>

<style scoped>
.logistics-heading { display: flex; align-items: end; justify-content: space-between; gap: 14px; flex-wrap: wrap; }
.logistics-heading-actions { display: flex; align-items: end; gap: 10px; flex-wrap: wrap; }
.logistics-heading-actions .form-field { min-width: 166px; }
.logistics-heading-actions label { display: flex; align-items: center; gap: 6px; }
.logistics-routes { scroll-margin-top: 76px; }
@media (max-width: 600px) {
  .logistics-heading-actions { display: grid; grid-template-columns: minmax(0, 1fr) auto; width: 100%; gap: 7px; }
  .logistics-heading-actions .form-field { min-width: 0; }
}
</style>
