import { Activity, CalendarDays, CircleAlert, Database, Filter, LoaderCircle, Search } from 'lucide-react'
import type { ReactNode } from 'react'
import { SOURCES, WORK, title } from './api'
import type { Analytics, Dataset, Filters, Point } from './api'
import { Chart } from './chart'
import type { Key, T } from './i18n'

export function number(value: number) {
  return Intl.NumberFormat(document.documentElement.lang).format(value)
}

export function day(value: string) {
  return Intl.DateTimeFormat(document.documentElement.lang, { dateStyle: 'medium', timeZone: 'UTC' }).format(new Date(value))
}

export function source(value: string) {
  return { demo: 'Demo', local: 'Local', hh: 'HeadHunter', remotive: 'Remotive', arbeitnow: 'Arbeitnow' }[value] || value
}

export function format(value: string, t: T) {
  if (value === 'remote') return t('remoteOption')
  return ['hybrid', 'onsite', 'unknown', 'planned', 'applied', 'interview', 'offer', 'closed',
    'gross', 'net', 'hour', 'day', 'week', 'month', 'year'].includes(value) ? t(value as Key) : title(value)
}

export function Select({ label, value = '', choices, blank, onChange }: {
  label: string; value?: string; choices: (string | [string, string])[]; blank?: string; onChange: (value: string) => void
}) {
  return <label className="field"><span>{label}</span><select value={value} onChange={e => onChange(e.target.value)}>
    {blank !== undefined && <option value="">{blank}</option>}
    {choices.map(choice => {
      const [key, name] = typeof choice === 'string' ? [choice, choice] : choice
      return <option value={key} key={key}>{name}</option>
    })}
  </select></label>
}

export function FilterBar({ filters, setFilters, t, roles, dataset, search = false }: {
  filters: Filters; setFilters: (filters: Filters) => void; t: T; roles: string[]; dataset: Dataset; search?: boolean
}) {
  const set = (key: keyof Filters, value: string | boolean) => setFilters({ ...filters, [key]: value || undefined })
  return <div className="filter-bar panel">
    {search && <label className="field grow"><span>{t('search')}</span><div className="search-input"><Search size={16} />
      <input value={filters.q || ''} onChange={e => set('q', e.target.value)} placeholder={t('search')} maxLength={160} />
    </div></label>}
    <Select label={t('role')} value={filters.role} choices={roles} blank={t('all')} onChange={v => set('role', v)} />
    <Select label={t('country')} value={filters.country} choices={['RU', 'KG', 'KZ', 'US', 'GB', 'DE', ['INTL', t('international')]]} blank={t('all')} onChange={v => set('country', v)} />
    <Select label={t('source')} value={filters.source} choices={SOURCES.filter(s => (s === 'demo') === (dataset === 'demo')).map((s): [string, string] => [s, source(s)])} blank={t('all')} onChange={v => set('source', v)} />
    <Select label={t('workFormat')} value={filters.work_format} choices={WORK.map((v): [string, string] => [v, format(v, t)])} blank={t('all')} onChange={v => set('work_format', v)} />
    <details className="advanced">
      <summary className="button"><Filter size={14} /> {t('dateRange')}</summary>
      <div className="advanced-form panel">
        <label className="field"><span>{t('start')}</span><input type="date" max={filters.end} value={filters.start || ''} onChange={e => set('start', e.target.value)} /></label>
        <label className="field"><span>{t('end')}</span><input type="date" min={filters.start} value={filters.end || ''} onChange={e => set('end', e.target.value)} /></label>
        <label className="check"><input type="checkbox" checked={!!filters.salary_only} onChange={e => set('salary_only', e.target.checked)} />{t('paid')}</label>
      </div>
    </details>
    {Object.values(filters).some(Boolean) && <button className="button muted" onClick={() => setFilters({})}>{t('reset')}</button>}
  </div>
}

export function Load<TData>({ state, retry, t, children }: {
  state: { data?: TData; error?: string }; retry: () => void; t: T; children: (data: TData) => ReactNode
}) {
  if (state.error) return <div className="status panel" role="alert"><CircleAlert size={24} />
    <strong>{t('error')}</strong><span>{state.error}</span><button className="button" onClick={retry}>{t('retry')}</button></div>
  if (state.data === undefined) return <div className="status panel" role="status"><LoaderCircle size={22} className="spinner" />{t('loading')}</div>
  return children(state.data)
}

export function Empty({ t }: { t: T }) {
  return <div className="empty">{t('empty')}</div>
}

export function Provenance({ data, t }: { data: Analytics; t: T }) {
  return <div className="provenance">
    {data.synthetic && <span className="tag amber">{t('synthetic')}</span>}
    <span><Database size={14} /> {t('observed')} <strong>{data.sources.map(source).join(', ') || '—'}</strong></span>
    <span><CalendarDays size={14} /> <strong>{data.period.start ? day(data.period.start) : '—'} – {data.period.end ? day(data.period.end) : '—'}</strong></span>
    <span><Activity size={14} /> {t('sample')} <strong>{number(data.sample)}</strong></span>
    <span className="push">{t('observation')}</span>
  </div>
}

export function ChartPanel({ name, points, type, t, dark, note }: {
  name: string; points: Point[]; type?: 'bar' | 'line'; t: T; dark: boolean; note?: string
}) {
  return <section className="panel chart-panel"><div className="panel-head"><div><h2>{name}</h2>{note && <p>{note}</p>}</div></div>
    {points.length ? <Chart points={points} label={name} type={type} dark={dark} /> : <Empty t={t} />}
  </section>
}
