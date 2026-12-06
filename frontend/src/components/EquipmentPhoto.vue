<script setup>
import { ref } from 'vue'
import { PackageCheck } from 'lucide-vue-next'

defineProps({ source: String })
const failedSource = ref(null)
</script>

<template>
  <img v-if="source && failedSource !== source" class="quote-equipment-photo" :src="source" alt="" loading="lazy" @error="failedSource = source" />
  <span v-else class="quote-equipment-placeholder" aria-hidden="true"><PackageCheck :size="19" /></span>
</template>
