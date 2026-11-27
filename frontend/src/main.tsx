import { Activity, Banknote, Bell, BriefcaseBusiness, ChartNoAxesCombined, Globe, LayoutDashboard,
  Menu, Moon, Radar, Settings2, SlidersHorizontal, Sun, Target, UserRound, X } from 'lucide-react'
import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { ROLES, useApi } from './api'
import type { Dataset, Settings } from './api'
import { en, ru } from './i18n'
import type { Language, T } from './i18n'
import { Market } from './market'
import { Applications, GapPage, ProfilePage } from './personal'
import { Health, Notifications, SettingsPage } from './system'
import { Vacancies } from './vacancies'
import { Select } from './widgets'
import './style.css'

const routes = {
  overview: { icon: LayoutDashboard, intro: 'overviewIntro' },
  vacancies: { icon: BriefcaseBusiness, intro: 'vacancyIntro' },
  market: { icon: ChartNoAxesCombined, intro: 'marketIntro' },
  salary: { icon: Banknote, intro: 'salaryIntro' },
  gap: { icon: Target, intro: 'gapIntro' },
  profile: { icon: UserRound, intro: 'profileIntro' },
  applications: { icon: SlidersHorizontal, intro: 'appIntro' },
  notifications: { icon: Bell, intro: 'noticeIntro' },
  health: { icon: Activity, intro: 'healthIntro' },
  settings: { icon: Settings2, intro: 'settingsIntro' },
} as const
type Route = keyof typeof routes
const groups = [
  ['marketNav', ['overview', 'vacancies', 'market', 'salary']],
  ['personalNav', ['gap', 'profile', 'applications', 'notifications']],
  ['systemNav', ['health', 'settings']],
] as const

function getRoute(): Route {
  const hash = location.hash.slice(1)
  return Object.hasOwn(routes, hash) ? hash as Route : 'overview'
}

function App() {
  const [page, setPage] = useState<Route>(getRoute)
  const [lang, setLang] = useState<Language>(localStorage.getItem('jr-lang') === 'ru' ? 'ru' : 'en')
  const [dark, setDark] = useState(localStorage.getItem('jr-dark') === 'true')
  const [warehouse, setWarehouse] = useState(localStorage.getItem('jr-warehouse') === 'clickhouse' ? 'clickhouse' : 'postgres')
  const [preferredDataset, setPreferredDataset] = useState<Dataset | null>(() => {
    const saved = localStorage.getItem('jr-dataset')
    return saved === 'real' || saved === 'demo' ? saved : null
  })
  const [menu, setMenu] = useState(false)
  const [refresh, retry] = useState(0)
  const settings = useApi<Settings>('/settings', refresh)
  const roles = settings.data?.roles || ROLES
  const dataset = preferredDataset ?? settings.data?.dataset ?? 'demo'
  const t: T = key => (lang === 'ru' ? ru : en)[key]
  useEffect(() => {
    const hash = () => { setPage(getRoute()); setMenu(false) }
    window.addEventListener('hashchange', hash)
    return () => window.removeEventListener('hashchange', hash)
  }, [])
  useEffect(() => {
    document.documentElement.lang = lang
    document.documentElement.dataset.theme = dark ? 'dark' : 'light'
    localStorage.setItem('jr-lang', lang)
    localStorage.setItem('jr-dark', String(dark))
    localStorage.setItem('jr-warehouse', warehouse)
  }, [lang, dark, warehouse])
  const effectiveWarehouse = settings.data?.analytics_engines.includes(warehouse) ? warehouse : 'postgres'
  const group = groups.find(([, entries]) => (entries as readonly Route[]).includes(page))?.[0] || 'marketNav'
  return <div className="shell">
    {menu && <button className="mobile-backdrop" aria-label={t('closed')} onClick={() => setMenu(false)} />}
    <aside className={'sidebar ' + (menu ? 'open' : '')}>
      <a className="brand" href="#overview"><span className="brand-icon"><Radar size={23} strokeWidth={2.2} /></span><strong>JobRadar</strong></a>
      <nav>{groups.map(([label, items]) => <div className="nav-group" key={label}>
        <span className="nav-label">{t(label)}</span>
        {items.map(key => { const Icon = routes[key].icon; return <a className={page === key ? 'active' : ''} key={key} href={'#' + key}
          aria-current={page === key ? 'page' : undefined}><Icon size={17} strokeWidth={1.8} />{t(key)}</a> })}
      </div>)}</nav>
      <div className="sidebar-status"><i className={settings.data ? 'online' : ''} />{settings.data ? t('live') : t('offline')}</div>
    </aside>
    <main>
      <header className="topbar">
        <div className="crumbs"><button className="button icon-only mobile-menu" aria-label="Menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>{menu ? <X size={19} /> : <Menu size={19} />}</button>
          <span>{t(group)}</span><span>/</span><strong>{t(page)}</strong></div>
        <div className="top-actions">
          <Select label={t('dataset')} value={dataset} choices={[[ 'demo', t('demoData') ], [ 'real', t('realData') ]]}
            onChange={v => { setPreferredDataset(v as Dataset); localStorage.setItem('jr-dataset', v) }} />
          <button className="button" aria-label={t('languageToggle')} onClick={() => setLang(lang === 'en' ? 'ru' : 'en')}><Globe size={15} />{lang.toUpperCase()}</button>
          <button className="button icon-only" aria-label={t('themeToggle')} onClick={() => setDark(!dark)}>{dark ? <Sun size={17} /> : <Moon size={17} />}</button>
        </div>
      </header>
      <div className="content">
        <div className="page-title"><h1>{t(page)}</h1><p>{t(routes[page].intro)}</p></div>
        {settings.error?.includes('Authentication') && page !== 'settings' && <a href="#settings" className="token-banner">{t('apiToken')} · {t('settings')}</a>}
        {(['overview', 'market', 'salary'] as const).map(key => page === key &&
          <Market key={key + dataset} dataset={dataset} page={key} t={t} roles={roles} warehouse={effectiveWarehouse} dark={dark} />)}
        {page === 'vacancies' && <Vacancies key={dataset} dataset={dataset} t={t} roles={roles} />}
        {page === 'gap' && <GapPage key={dataset} dataset={dataset} t={t} roles={roles} dark={dark} />}
        {page === 'profile' && <ProfilePage t={t} roles={roles} />}
        {page === 'applications' && <Applications key={dataset} dataset={dataset} t={t} />}
        {page === 'notifications' && <Notifications t={t} settings={settings.data} />}
        {page === 'health' && <Health t={t} />}
        {page === 'settings' && <SettingsPage t={t} lang={lang} setLang={setLang} dark={dark} setDark={setDark}
          warehouse={effectiveWarehouse} setWarehouse={setWarehouse} settings={settings.data} refresh={() => retry(v => v + 1)} />}
      </div>
    </main>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
