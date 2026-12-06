import axios from 'axios'
import { reactive } from 'vue'
import { mutationMessage, showNotice } from './notices'

export const auth = reactive({ user: null, checked: false })
const SESSION_URL = '/auth/session/'
let csrfToken
let currentUserRequest

// Remove credentials stored by previous versions.
for (const key of ['pandora_token', 'pandora_refresh', 'pandora_user']) {
  localStorage.removeItem(key)
}

export const api = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api',
  timeout: 60000,
  withCredentials: true,
})

api.interceptors.request.use((config) => {
  if (csrfToken && !['get', 'head', 'options'].includes(config.method)) {
    config.headers['X-CSRFToken'] = csrfToken
  }
  return config
})

api.interceptors.response.use(
  (response) => {
    const message = mutationMessage(response.config.url, response.config.method)
    if (message && !response.config.silentNotification) showNotice(message)
    return response
  },
  (error) => {
    if (error.response?.status === 401 && error.config?.url !== SESSION_URL && auth.user) {
      auth.user = null
      location.assign(`/login?next=${encodeURIComponent(location.pathname + location.search + location.hash)}`)
    }
    return Promise.reject(error)
  },
)

function setSession({ user, csrfToken: token }) {
  auth.user = user
  auth.checked = true
  csrfToken = token
  return user
}

export function refreshCurrentUser() {
  currentUserRequest ??= api.get(SESSION_URL)
    .then(({ data }) => setSession(data))
    .finally(() => { currentUserRequest = null })
  return currentUserRequest
}

export async function login(email, password) {
  // Reload the CSRF token in case another tab has opened or ended a session.
  await refreshCurrentUser()
  const { data } = await api.post(SESSION_URL, { email, password }, { silentNotification: true })
  return setSession(data)
}

export async function logout() {
  await refreshCurrentUser()
  await api.delete(SESSION_URL, { silentNotification: true })
  auth.user = null
  location.assign('/login')
}

export const rows = (data) => data?.results || data || []
// Listas de cadastro e opções precisam considerar todas as páginas da API.
export async function fetchAll(url, config = {}) {
  const result = []
  let page = 1, more = true
  while (more) {
    const response = await api.get(url, { ...config, params: { ...config.params, page } })
    result.push(...rows(response.data))
    more = Boolean(response.data?.next)
    page += 1
  }
  return { data: { results: result, count: result.length, next: null } }
}
export const can = (permission) => Boolean(auth.user?.permissions?.includes('*') || auth.user?.permissions?.includes(permission))
export const canAny = (permissions) => (Array.isArray(permissions) ? permissions : [permissions]).some(can)
export const money = (value) => new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(Number(value || 0))
export const shortDate = (value) => value ? new Intl.DateTimeFormat('pt-BR').format(new Date(`${value}T12:00:00`)) : '—'
export const apiError = (error) => {
  const data = error.response?.data
  if (!data) return 'Não foi possível concluir a operação.'
  if (typeof data === 'string') return data.startsWith('<') ? 'O servidor não conseguiu processar a solicitação.' : data
  if (data.detail) return data.detail
  const first = Object.values(data)[0]
  return Array.isArray(first) ? first[0] : (typeof first === 'object' ? JSON.stringify(first) : first)
}
