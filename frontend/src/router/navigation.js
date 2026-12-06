import {
  LayoutDashboard, UsersRound, Wrench, PackageOpen, ClipboardList,
  Truck, ChartNoAxesCombined, Sparkles,
} from 'lucide-vue-next'

export const navigation = [
  {
    label: 'VISÃO GERAL',
    items: [
      { path: '', name: 'dashboard', label: 'Painel de controle', icon: LayoutDashboard, permission: 'dashboard.view', component: () => import('../views/DashboardView.vue') },
    ],
  },
  {
    label: 'CADASTROS',
    items: [
      { path: 'pessoas', name: 'people', label: 'Clientes e usuários', icon: UsersRound, permission: ['customers.view', 'accounts.users.view', 'accounts.groups.manage'], component: () => import('../views/PeopleView.vue') },
      { path: 'equipamentos', name: 'equipment', label: 'Equipamentos', icon: PackageOpen, permission: 'assets.view', component: () => import('../views/EquipmentView.vue') },
      { path: 'veiculos', name: 'vehicles', label: 'Veículos', icon: Truck, permission: 'logistics.view', component: () => import('../views/VehiclesView.vue') },
    ],
  },
  {
    label: 'OPERAÇÃO',
    items: [
      { path: 'locacoes', name: 'rentals', label: 'Locações e reservas', icon: ClipboardList, permission: 'rentals.view', component: () => import('../views/RentalsView.vue') },
      { path: 'manutencao', name: 'maintenance', label: 'Manutenção', icon: Wrench, permission: 'maintenance.view', component: () => import('../views/MaintenanceView.vue') },
      { path: 'transporte', name: 'logistics', label: 'Logística e viagens', icon: Truck, permission: 'logistics.view', component: () => import('../views/LogisticsView.vue') },
    ],
  },
  {
    label: 'GESTÃO',
    items: [
      { path: 'comercial', name: 'commercial', label: 'Comercial', icon: ChartNoAxesCombined, permission: ['rentals.view', 'assets.view', 'customers.view', 'commercial.receivables.view'], component: () => import('../views/CommercialView.vue') },
      { path: 'assistente', name: 'assistant', label: 'Assistente de IA', icon: Sparkles, permission: 'ai.assist', component: () => import('../views/AssistantView.vue') },
    ],
  },
]

export const modules = navigation.flatMap(({ items }) => items)
