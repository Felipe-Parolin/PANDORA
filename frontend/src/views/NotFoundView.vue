<script setup>
import { modules } from '../router/navigation'
import { canAny } from '../services/api'

const home = modules.find(item => canAny(item.permission))
</script>

<template>
  <div class="page">
    <header class="page-heading">
      <div>
        <h1>Página não encontrada</h1>
        <p>Confira o endereço ou volte para a área de trabalho.</p>
      </div>
    </header>
    <router-link v-if="home" class="btn primary" :to="{ name: home.name }">Voltar para {{ home.label }}</router-link>
  </div>
</template>
