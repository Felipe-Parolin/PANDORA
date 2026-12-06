import { createRouter, createWebHistory } from 'vue-router'
import { auth, canAny, refreshCurrentUser } from '../services/api'
import AppShell from '../components/AppShell.vue'
import { modules } from './navigation'
import { internalPath } from './redirect'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/login', name: 'login', component: () => import('../views/LoginView.vue'), meta: { public: true, title: 'Entrar' } },
    {
      path: '/',
      component: AppShell,
      children: [
        ...modules.map(({ path, name, label, permission, component }) => ({
          path, name, component, meta: { title: label, permission },
        })),
        { path: ':pathMatch(.*)*', name: 'not-found', component: () => import('../views/NotFoundView.vue'), meta: { title: 'Página não encontrada' } },
      ],
    },
  ],
})

router.beforeEach(async (to) => {
  try {
    if (!to.meta.public || !auth.checked) await refreshCurrentUser()
  } catch {
    if (!auth.user && !to.meta.public) return { name: 'login', query: { next: to.fullPath } }
  }

  if (to.meta.public) {
    if (auth.user && modules.some(item => canAny(item.permission))) return internalPath(to.query.next)
    return
  }

  if (!auth.user) return { name: 'login', query: { next: to.fullPath } }
  if (to.meta.permission && !canAny(to.meta.permission)) {
    const fallback = modules.find(item => canAny(item.permission))
    return fallback ? { name: fallback.name } : { name: 'login' }
  }
})

router.afterEach(to => {
  document.title = to.meta.title ? `${to.meta.title} · PANDORA` : 'PANDORA'
})

export default router
