<script setup>
import { computed, onMounted, ref } from 'vue'
import { Camera, Download, Save, Trash2, Wrench } from 'lucide-vue-next'
import ModalDialog from './ModalDialog.vue'
import StatusBadge from './StatusBadge.vue'
import { api, apiError, can, rows, shortDate } from '../services/api'

const props = defineProps({
  order: { type: Object, required: true },
  refreshOrder: { type: Function, required: true },
})
const emit = defineEmits(['close', 'open-repair'])

const inspection = ref(null)
const previous = ref(null)
const media = ref([])
const files = ref([])
const loading = ref(true)
const error = ref('')
const detailError = ref('')
const busy = ref(false)
const savedMessage = ref('')
let saved = ''
const returning = computed(() => props.order.maintenance_type === 'POST_RENTAL')
const title = computed(() => returning.value ? 'Checklist de devolução' : 'Checklist pré-locação')
const payload = item => ({
  checklist: item.checklist, result: item.result, condition: item.condition,
  observations: item.observations, critical_impediment: item.critical_impediment,
})
const editable = computed(() => {
  const item = inspection.value
  if (!item) return false
  if (returning.value) {
    return (can('maintenance.manage') || can('maintenance.view') && can('rentals.inspect'))
      && ['ACTIVE', 'RETURNED'].includes(item.quote_status) && item.item_stage === 'RETURNED'
  }
  return can('maintenance.manage') && ['APPROVED', 'ACTIVE'].includes(item.quote_status) && item.item_stage === 'PENDING'
})
const checkedCount = computed(() => inspection.value?.checklist.filter(check => check.status !== 'PENDING').length ?? 0)

async function loadMedia() {
  const { data } = await api.get('/media/', { params: { rental_inspection: props.order.rental_inspection } })
  media.value = rows(data)
}

async function loadPrevious() {
  const { data } = await api.get('/rental-inspections/', { params: {
    quote: inspection.value.quote, equipment: inspection.value.equipment, type: 'PRE_RENTAL',
  } })
  previous.value = rows(data)[0]
}

async function load() {
  loading.value = true
  error.value = ''
  detailError.value = ''
  try {
    const { data } = await api.get(`/rental-inspections/${props.order.rental_inspection}/`)
    inspection.value = data
    saved = JSON.stringify(payload(data))
    const optional = await Promise.allSettled([
      returning.value ? loadPrevious() : null,
      can('media.view') ? loadMedia() : null,
    ])
    if (optional.some(item => item.status === 'rejected')) detailError.value = 'Não foi possível consultar o histórico ou as fotos.'
  } catch (exception) {
    error.value = apiError(exception)
  } finally {
    loading.value = false
  }
}

async function save() {
  if (!editable.value || busy.value) return
  busy.value = true
  error.value = ''
  savedMessage.value = ''
  try {
    const changes = payload(inspection.value)
    if (JSON.stringify(changes) !== saved) {
      const { data } = await api.patch(`/rental-inspections/${inspection.value.id}/`, changes)
      inspection.value = data
      saved = JSON.stringify(payload(data))
      await props.refreshOrder(props.order.id)
    }
    if (files.value.length) {
      for (const file of [...files.value]) {
        const body = new FormData()
        body.append('name', `${title.value} · ${inspection.value.internal_code}`)
        body.append('category', 'INSPECTION')
        body.append('rental_inspection', inspection.value.id)
        body.append('file', file)
        await api.post('/media/', body)
        files.value = files.value.filter(pending => pending !== file)
      }
      if (can('media.view')) await loadMedia()
    }
    savedMessage.value = 'Checklist salvo.'
  } catch (exception) {
    error.value = apiError(exception)
  } finally {
    busy.value = false
  }
}

async function removeMedia(item) {
  busy.value = true
  error.value = ''
  try {
    await api.delete(`/media/${item.id}/`)
    await loadMedia()
  } catch (exception) {
    error.value = apiError(exception)
  } finally {
    busy.value = false
  }
}

async function downloadMedia(item) {
  try {
    const { data } = await api.get(`/media/${item.id}/content/`, { params: { download: '1' }, responseType: 'blob' })
    const url = URL.createObjectURL(data)
    const link = document.createElement('a')
    link.href = url
    link.download = String(item.file || item.name || 'evidencia').split('/').pop()
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (exception) {
    error.value = apiError(exception)
  }
}

onMounted(load)
</script>

<template>
  <ModalDialog :title="`${title} · ${order.number}`" wide @close="!busy && emit('close')">
    <p v-if="loading" role="status">Carregando checklist…</p>
    <div v-else-if="!inspection" class="error-message" role="alert">
      {{ error }} <button type="button" class="btn secondary" @click="load">Tentar novamente</button>
    </div>
    <form v-else class="inspection-editor" @submit.prevent="save">
      <header class="inspection-editor-heading">
        <div>
          <h3>{{ inspection.internal_code }} · {{ inspection.equipment_name }}</h3>
          <small>{{ order.rental_quote_number }} · {{ checkedCount }} de {{ inspection.checklist.length }} itens conferidos</small>
        </div>
        <StatusBadge :value="inspection.result" :label="inspection.result_label" />
      </header>
      <details v-if="previous" class="inspection-reference">
        <summary>Condição na saída · {{ previous.condition_label }}</summary>
        <p>{{ previous.observations || 'Sem observações registradas.' }}</p>
      </details>
      <div class="checklist-editor">
        <article v-for="check in inspection.checklist" :key="check.id">
          <div>
            <strong>{{ check.label }}</strong>
            <input v-model="check.notes" :disabled="!editable || busy" :aria-label="`Observação de ${check.label}`" placeholder="Observação (opcional)" />
          </div>
          <AppSelect v-model="check.status" :disabled="!editable || busy" :aria-label="check.label">
            <option value="PENDING">Pendente</option>
            <option value="OK">Conforme</option>
            <option value="WARNING">Ressalva</option>
            <option value="FAIL">Falha</option>
            <option value="NA">Não se aplica</option>
          </AppSelect>
        </article>
      </div>

      <div class="form-grid inspection-summary-form">
        <div class="form-field">
          <label for="inspection-condition">Condição geral</label>
          <AppSelect id="inspection-condition" v-model="inspection.condition" :disabled="!editable || busy">
            <option value="GOOD">Bom</option><option value="REGULAR">Regular</option><option value="DAMAGED">Avariado</option><option value="CRITICAL">Crítico</option>
          </AppSelect>
        </div>
        <div class="form-field">
          <label for="inspection-result">Resultado</label>
          <AppSelect id="inspection-result" v-model="inspection.result" :disabled="!editable || busy">
            <option value="PENDING">Pendente</option><option value="APPROVED">Aprovado</option><option value="APPROVED_WITH_NOTES">Aprovado com ressalvas</option><option value="BLOCKED">Impedido</option>
          </AppSelect>
        </div>
        <label v-if="editable || inspection.critical_impediment" class="check-line span-2 critical-check">
          <input v-model="inspection.critical_impediment" type="checkbox" :disabled="!editable || busy" />
          Impedimento crítico · bloquear o equipamento
        </label>
      </div>

      <details class="inspection-reference" :open="Boolean(inspection.observations) || media.length > 0 || files.length > 0">
        <summary>Observações e evidências</summary>
        <div class="form-field"><label for="inspection-notes">Observações</label><textarea id="inspection-notes" v-model="inspection.observations" :disabled="!editable || busy" rows="2" /></div>
        <div v-if="can('media.view') || can('media.manage')" class="inspection-media">
          <label v-if="editable && can('media.manage')" class="btn secondary"><Camera :size="16" />Adicionar fotos ou PDF<input type="file" accept="image/*,.pdf" multiple hidden :disabled="busy" @change="files = Array.from($event.target.files)" /></label>
          <p v-if="files.length" class="pending-files">{{ files.length }} arquivo(s) prontos para envio.</p>
          <div v-if="media.length" class="inspection-media-list">
            <article v-for="item in media" :key="item.id">
              <span><strong>{{ item.name }}</strong><small>{{ shortDate(item.created_at?.slice(0, 10)) }} · {{ item.uploaded_by_name }}</small></span>
              <button type="button" class="icon-btn table-action" :aria-label="`Baixar ${item.name}`" @click="downloadMedia(item)"><Download :size="16" /></button>
              <button v-if="editable && can('media.manage')" type="button" class="icon-btn danger-icon" :aria-label="`Excluir ${item.name}`" :disabled="busy" @click="removeMedia(item)"><Trash2 :size="16" /></button>
            </article>
          </div>
        </div>
      </details>
      <p v-if="detailError" class="muted-text" role="status">{{ detailError }}</p>
      <p v-if="error" class="error-message" role="alert">{{ error }}</p>
      <p v-if="savedMessage" class="muted-text" role="status">{{ savedMessage }}</p>
      <div class="modal-actions">
        <button type="button" class="btn secondary" :disabled="busy" @click="emit('close')">Fechar</button>
        <button v-if="order.rental_repair" type="button" class="btn secondary" :disabled="busy" @click="emit('open-repair', order)"><Wrench :size="16" />Ver reparo na oficina</button>
        <span class="spacer" />
        <button v-if="editable" class="btn primary" :disabled="busy"><Save :size="16" />{{ busy ? 'Salvando…' : 'Salvar checklist' }}</button>
      </div>
    </form>
  </ModalDialog>
</template>

<style scoped>
.inspection-reference { margin: 0 0 14px; padding: 10px 12px; border: 1px solid var(--line); border-radius: 6px; }
.inspection-reference summary { cursor: pointer; font-weight: 650; }
.inspection-reference p, .inspection-reference .form-field { margin: 10px 0 0; }
.inspection-editor-heading small { color: var(--muted); }
</style>
