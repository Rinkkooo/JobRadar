import { Activity, Banknote, BriefcaseBusiness, Globe2, Layers3, Map, Sparkles, TrendingUp } from 'lucide-react'
import { useState } from 'react'
import { query, useApi } from './api'
import type { Analytics, Dataset, Filters } from './api'
import type { T } from './i18n'
import { ChartPanel, Empty, FilterBar, Load, Provenance, Select, day, format, number } from './widgets'

export function Market({ page, t, roles, warehouse, dark, dataset }: {
  page: 'overview' | 'market' | 'salary'; t: T; roles: string[]; warehouse: string; dark: boolean; dataset: Dataset
}) {
  const [filters, setFilters] = useState<Filters>({})
  const [refresh, retry] = useState(0)
  const state = useApi<Analytics>('/analytics' + query({ ...filters, warehouse, dataset }), refresh)
  return <>
    <FilterBar filters={filters} setFilters={setFilters} dataset={dataset} t={t} roles={roles} />
    <Load state={state} retry={() => retry(refresh + 1)} t={t}>{data => <>
      <Provenance data={data} t={t} />
      {page === 'overview' && <Overview data={data} dark={dark} t={t} />}
      {page === 'market' && <div className="grid equal">
        <ChartPanel name={t('byRole')} points={data.facets.role.slice(0, 8)} t={t} dark={dark} />
        <ChartPanel name={t('regions')} points={data.facets.region.slice(0, 10)} t={t} dark={dark} />
        <ChartPanel name={t('employers')} points={data.facets.employer.slice(0, 10)} t={t} dark={dark} />
        <ChartPanel name={t('experience')} points={data.facets.experience_years.map(p => ({ ...p, label: format(p.label, t) }))} t={t} dark={dark} />
        <ChartPanel name={t('topSkills')} points={data.facets.skills.slice(0, 10)} t={t} dark={dark} />
        <ChartPanel name={t('completeness')} points={Object.entries(data.coverage).map(([key, count]) => ({
          label: { currency: t('pay'), experience_years: t('experience'), country: t('country'), work_format: t('workFormat'), english: t('english') }[key] || key, count,
        }))} note={t('sample') + ' ' + number(data.active)} t={t} dark={dark} />
      </div>}
      {page === 'salary' && <SalaryView data={data} t={t} dark={dark} />}
      <div className="data-foot">{t('warehouse')} {warehouse === 'clickhouse' ? 'ClickHouse' : 'PostgreSQL'}
        {data.refreshed_at && ' · ' + t('refreshed') + ' ' + new Date(data.refreshed_at).toLocaleString(document.documentElement.lang)}</div>
    </>}</Load>
  </>
}

function Overview({ data, t, dark }: { data: Analytics; t: T; dark: boolean }) {
  const indicators = [
    { label: t('active'), value: number(data.active), note: t('sample') + ' ' + number(data.sample), icon: BriefcaseBusiness, color: 'violet' },
    { label: t('new'), value: number(data.new), note: day(data.new_period.start) + ' – ' + day(data.new_period.end), icon: TrendingUp, color: 'green' },
    { label: t('remote'), value: data.remote.share == null ? '—' : Math.round(data.remote.share * 100) + '%',
      note: number(data.remote.known) + ' ' + t('knownFormat'), icon: Globe2, color: 'blue' },
    { label: t('salaryCoverage'), value: data.active ? Math.round(data.coverage.currency / data.active * 100) + '%' : '—',
      note: number(data.coverage.currency) + ' / ' + number(data.active), icon: Banknote, color: 'amber' },
  ]
  return <>
    <div className="kpis">{indicators.map(({ label, value, note, icon: Icon, color }) =>
      <section key={label} className="panel kpi"><div className="kpi-top"><span className={'metric-icon ' + color}><Icon size={18} /></span><span>{label}</span></div>
        <strong>{value}</strong><small>{note}</small></section>)}</div>
    <div className="grid overview-grid">
      <ChartPanel name={t('published')} points={data.publications} type="line" t={t} dark={dark} />
      <section className="panel ranked-panel">
        <div className="panel-head"><h2>{t('topSkills')}</h2><Sparkles size={16} className="subtle" /></div>
        {data.facets.skills.length ? <ol>{data.facets.skills.slice(0, 6).map(point =>
          <li key={point.label}><div><strong>{point.label}</strong><span>{number(point.count)}</span></div>
            <div className="progress"><i style={{ width: Math.round(point.count / data.facets.skills[0].count * 100) + '%' }} /></div>
          </li>)}</ol> : <Empty t={t} />}
      </section>
    </div>
    <div className="grid lower-grid">
      <Summary name={t('byRole')} points={data.facets.role} Icon={Layers3} t={t} />
      <Summary name={t('regions')} points={data.facets.region} Icon={Map} t={t} />
      <Summary name={t('workFormat')} points={data.facets.work_format.map(p => ({ ...p, label: format(p.label, t) }))} Icon={Activity} t={t} />
    </div>
  </>
}

function Summary({ name, points, Icon, t }: { name: string; points: Analytics['publications']; Icon: typeof Map; t: T }) {
  return <section className="panel summary"><div className="panel-head"><h2>{name}</h2><Icon size={16} className="subtle" /></div>
    {points.length ? <dl>{points.slice(0, 5).map(point => <div key={point.label}><dt>{point.label}</dt><dd>{number(point.count)}</dd></div>)}</dl> : <Empty t={t} />}
  </section>
}

function SalaryView({ data, t, dark }: { data: Analytics; t: T; dark: boolean }) {
  const [selection, setSelection] = useState('')
  const cohorts = data.salary.filter(row => !row.role)
  const key = (row: Analytics['salary'][number]) => [row.currency, row.period, row.basis].join('/')
  const selected = cohorts.find(row => key(row) === selection) || cohorts[0]
  if (!selected) return <section className="panel"><Empty t={t} /></section>
  const rows = data.salary.filter(row => key(row) === key(selected))
  return <section className="panel salary-panel">
    <Select label={t('range')} value={key(selected)} choices={cohorts.map(row => [
      key(row), [row.currency, format(row.period, t), format(row.basis, t)].join(' · '),
    ])} onChange={setSelection} />
    <div className="table-scroll"><table><thead><tr>{(['role', 'sample', 'q1', 'median', 'q3'] as const).map(k => <th key={k}>{t(k)}</th>)}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.role || 'all'}><td>{row.role || t('allRoles')}</td><td>{number(row.count)}</td>
        <td>{number(row.q1)}</td><td><strong>{number(row.median)}</strong></td><td>{number(row.q3)}</td></tr>)}</tbody></table></div>
    <ChartPanel name={t('median') + ' · ' + selected.currency} points={rows.flatMap(row => row.role ? [{ label: row.role, count: row.median }] : [])} t={t} dark={dark} />
  </section>
}
