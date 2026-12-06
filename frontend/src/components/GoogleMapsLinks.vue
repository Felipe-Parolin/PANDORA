<script setup>
import { computed } from 'vue'
import { ExternalLink } from 'lucide-vue-next'
import { googleMapsSegments } from '../services/googleMaps'

const props = defineProps({
  origin: Object,
  stops: { type: Array, required: true },
  loop: { type: Boolean, default: true },
})

const links = computed(() => googleMapsSegments(props.origin, props.stops, { loop: props.loop }))
</script>

<template>
  <div v-if="links.length" class="maps-links" aria-label="Navegação no Google Maps">
    <a v-for="(link, index) in links" :key="link.url" :href="link.url" target="_blank" rel="noopener noreferrer" class="btn secondary">
      <ExternalLink :size="15" /> {{ links.length === 1 ? 'Abrir no Google Maps' : `Google Maps · trecho ${index + 1} de ${links.length}` }}
    </a>
  </div>
</template>

<style scoped>
.maps-links { display: flex; flex-wrap: wrap; gap: 8px; }
</style>
