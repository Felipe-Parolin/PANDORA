<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { LogOut, Mail, Menu, Phone, ShieldCheck, UserRound, X } from 'lucide-vue-next'
import { apiError, auth, canAny, logout, refreshCurrentUser } from '../services/api'
import { formatPhone } from '../services/formatters'
import { navigation } from '../router/navigation'
import HeaderClock from './HeaderClock.vue'
import NotificationCenter from './NotificationCenter.vue'
import ModalDialog from './ModalDialog.vue'

const route = useRoute()
const mobileOpen = ref(false)
const profileOpen = ref(false)
const profileLoading = ref(false)
const profileError = ref('')
const menuButton = ref(null)
const closeButton = ref(null)
const main = ref(null)
const desktopQuery = window.matchMedia('(min-width: 821px)')
function closeMenuOnDesktop(event) {
  if (event.matches) mobileOpen.value = false
}
onMounted(() => desktopQuery.addEventListener('change', closeMenuOnDesktop))
onBeforeUnmount(() => desktopQuery.removeEventListener('change', closeMenuOnDesktop))

const user = computed(() => auth.user)
const role = computed(() => user.value?.access_group_name || user.value?.role_label)
const groups = computed(() => navigation
  .map(group => ({ ...group, items: group.items.filter(item => canAny(item.permission)) }))
  .filter(group => group.items.length))

async function openMenu() {
  mobileOpen.value = true
  await nextTick()
  closeButton.value?.focus()
}

async function closeMenu() {
  mobileOpen.value = false
  await nextTick()
  menuButton.value?.focus()
}

async function openProfile() {
  profileOpen.value = true
  profileLoading.value = true
  profileError.value = ''
  try {
    await refreshCurrentUser()
    if (!auth.user) location.assign('/login')
  } catch (error) {
    profileError.value = apiError(error)
  } finally {
    profileLoading.value = false
  }
}

async function signOut() {
  try {
    await logout()
  } catch (error) {
    profileError.value = apiError(error)
    profileOpen.value = true
  }
}

watch(() => route.name, async () => {
  mobileOpen.value = false
  profileOpen.value = false
  await nextTick()
  main.value?.focus({ preventScroll: true })
})
</script>

<template>
  <div class="app-shell">
    <div v-if="mobileOpen" class="sidebar-backdrop" aria-hidden="true" @click="closeMenu" />
    <aside id="primary-sidebar" class="sidebar" :class="{ open: mobileOpen }" @keydown.esc.stop="closeMenu">
      <div class="brand">
        <div class="brand-mark">P</div>
        <div><strong>PANDORA</strong><span>Locação & manutenção</span></div>
        <button ref="closeButton" type="button" class="icon-btn sidebar-close" aria-label="Fechar navegação" @click="closeMenu"><X :size="20" /></button>
      </div>
      <section v-for="group in groups" :key="group.label" class="nav-group">
        <div class="nav-caption">{{ group.label }}</div>
        <nav :aria-label="group.label">
          <router-link v-for="item in group.items" :key="item.name" :to="{ name: item.name }" :class="{ active: route.name === item.name }" @click="mobileOpen && closeMenu()">
            <component :is="item.icon" :size="19" /><span>{{ item.label }}</span>
          </router-link>
        </nav>
      </section>
      <div class="sidebar-footer"><strong class="sidebar-group-name">{{ role || 'PANDORA' }}</strong><button type="button" class="icon-btn sidebar-logout" aria-label="Sair do sistema" title="Sair do sistema" @click="signOut"><LogOut :size="19" /></button></div>
    </aside>
    <section class="workspace" :inert="mobileOpen">
      <a href="#main-content" class="skip-link">Ir para o conteúdo</a>
      <header class="topbar">
        <button ref="menuButton" type="button" class="icon-btn menu-btn" aria-label="Abrir navegação" :aria-expanded="mobileOpen" aria-controls="primary-sidebar" @click="openMenu"><Menu :size="22" /></button>
        <HeaderClock />
        <div class="top-actions">
          <NotificationCenter />
          <button type="button" class="top-avatar profile-trigger" aria-label="Abrir meu perfil" :title="user?.full_name" @click="openProfile">{{ user?.full_name?.charAt(0) || 'P' }}</button>
        </div>
      </header>
      <main id="main-content" ref="main" tabindex="-1"><router-view /></main>
    </section>
    <ModalDialog v-if="profileOpen" title="Meu perfil" @close="profileOpen = false">
      <div class="profile-summary"><div class="profile-avatar"><UserRound :size="30" /></div><div><span class="eyebrow">SESSÃO ATUAL</span><h3>{{ user?.full_name }}</h3><p>{{ role }}</p></div></div>
      <p v-if="profileLoading" role="status">Atualizando perfil...</p><GeneralError v-if="profileError" :message="profileError" @close="profileError = ''" />
      <dl class="profile-details"><div><dt><Mail :size="16" />E-mail</dt><dd>{{ user?.email }}</dd></div><div><dt><Phone :size="16" />Telefone</dt><dd>{{ user?.phone ? formatPhone(user.phone) : 'Não informado' }}</dd></div><div><dt><ShieldCheck :size="16" />Grupo de permissão</dt><dd>{{ role }}</dd></div><div><dt>Situação</dt><dd>{{ user?.is_active ? 'Ativo' : 'Inativo' }}</dd></div></dl>
      <div class="modal-actions"><button class="btn secondary" @click="signOut"><LogOut :size="16" />Sair da conta</button></div>
    </ModalDialog>
  </div>
</template>
