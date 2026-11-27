import { ExternalLink, Save } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { ALERTS, api, ENGLISH, query, STAGES, useApi, WORK } from './api'
import type { Application, Dataset, Filters, Gap, Profile } from './api'
import type { T } from './i18n'
import { ChartPanel, day, Empty, FilterBar, format, Load, number, Select } from './widgets'
import { factorName } from './vacancies'

const ALERT_LABELS = { match: 'singleMatch', digest: 'digest', salary: 'highSalary', error: 'pipelineError' } as const
const PERIODS = ['hour', 'day', 'week', 'month', 'year', 'unknown']
const COUNTRIES = ['RU', 'KG', 'KZ', 'US', 'GB', 'DE', 'CA', 'UA', 'UZ', 'GE', 'AM', 'PL', 'FR', 'NL', 'AU']
const list = (input: string) => input.split(',').map(s => s.trim()).filter(Boolean)

export function GapPage({ t, dark, roles, dataset }: { t: T; dark: boolean; roles: string[]; dataset: Dataset }) {
  const [filters, setFilters] = useState<Filters>({})
  const [refresh, retry] = useState(0)
  const state = useApi<Gap>('/skill-gap' + query({ ...filters, dataset }), refresh)
  return <>
    <FilterBar filters={filters} setFilters={setFilters} dataset={dataset} t={t} roles={roles} />
    <Load state={state} t={t} retry={() => retry(refresh + 1)}>{data => <>
      <div className="kpis">{([
        ['sample', data.sample], ['eligible', data.eligible], ['baseline', data.baseline], ['threshold', data.threshold + '%'],
      ] as const).map(([label, value]) => <section className="kpi panel" key={label}><span>{t(label)}</span>
        <strong>{typeof value === 'number' ? number(value) : value}</strong></section>)}</div>
      <ChartPanel name={t('missing')} points={data.skills.slice(0, 12)} t={t} dark={dark} />
    </>}</Load>
  </>
}

export function ProfilePage({ t, roles, alertsOnly = false }: { t: T; roles: string[]; alertsOnly?: boolean }) {
  const [refresh, retry] = useState(0)
  const state = useApi<Profile>('/profile', refresh)
  return <Load state={state} retry={() => retry(refresh + 1)} t={t}>{data =>
    <ProfileForm initial={data} t={t} roles={roles} alertsOnly={alertsOnly} />}</Load>
}

function ProfileForm({ initial, t, roles, alertsOnly }: { initial: Profile; t: T; roles: string[]; alertsOnly: boolean }) {
  const [profile, setProfile] = useState(initial)
  const [skillText, setSkillText] = useState(initial.skills.join(', '))
  const [countryText, setCountryText] = useState(initial.allowed_countries.join(', '))
  const [status, setStatus] = useState('')
  const [pending, setPending] = useState(false)
  const set = <K extends keyof Profile>(key: K, value: Profile[K]) => setProfile({ ...profile, [key]: value })
  const salary = profile.salary || { minimum: null, maximum: null, currency: 'RUB', period: 'month', gross: null }
  async function submit(event: FormEvent) {
    event.preventDefault()
    setPending(true)
    try {
      const result = await api<Profile>(alertsOnly ? '/profile/alerts' : '/profile', 'PUT', alertsOnly ? { alerts: profile.alerts } : {
        ...profile, salary: salary.minimum === null && salary.maximum === null ? null : salary,
        skills: list(skillText), allowed_countries: list(countryText.toUpperCase()),
      })
      setProfile(result)
      setSkillText(result.skills.join(', '))
      setStatus(t('saved'))
    } catch (e) { setStatus((e as Error).message) } finally { setPending(false) }
  }
  return <form onSubmit={submit} className="panel profile-form">
    {!alertsOnly && <>
      <div className="form-grid">
        <Select label={t('role')} blank={t('none')} value={profile.role} choices={Array.from(new Set([...roles, ...(profile.role ? [profile.role] : [])]))} onChange={v => set('role', v)} />
        <label className="field"><span>{t('skills')}</span><input value={skillText} onChange={e => setSkillText(e.target.value)} placeholder="SQL, Python, Power BI" /></label>
        <label className="field"><span>{t('experience')}</span><input type="number" min="0" max="60" value={profile.experience_years ?? ''} onChange={e => set('experience_years', e.target.value === '' ? null : Number(e.target.value))} /></label>
        <Select label={t('english')} blank={t('unknown')} value={profile.english || ''} choices={ENGLISH} onChange={v => set('english', v || null)} />
        <label className="field"><span>{t('residence')}</span><input list="countries" pattern="[A-Za-z]{2}" maxLength={2} value={profile.country ?? ''} onChange={e => set('country', e.target.value.toUpperCase() || null)} placeholder="KG" /></label>
        <datalist id="countries">{COUNTRIES.map(c => <option key={c} value={c} />)}</datalist>
        <label className="field"><span>{t('allowed')}</span><input value={countryText} onChange={e => setCountryText(e.target.value)} placeholder="KG, KZ" /></label>
        <Select label={t('workFormat')} blank={t('none')} value={profile.work_format || ''} choices={WORK.slice(0, 3).map(v => [v, format(v, t)])} onChange={v => set('work_format', v || null)} />
        <label className="field"><span>{t('threshold')}</span><input type="number" min="1" max="100" required value={profile.match_threshold} onChange={e => set('match_threshold', Number(e.target.value))} /></label>
      </div>
      <fieldset><legend>{t('desiredSalary')}</legend><div className="form-grid">
        {(['minimum', 'maximum'] as const).map(key => <label className="field" key={key}><span>{t(key)}</span>
          <input type="number" min="0" step=".01" value={salary[key] ?? ''} onChange={e => set('salary', { ...salary, [key]: e.target.value || null })} /></label>)}
        <label className="field"><span>{t('currency')}</span><input value={salary.currency} onChange={e => set('salary', { ...salary, currency: e.target.value.toUpperCase() })} maxLength={3} /></label>
        <Select label={t('period')} value={salary.period} choices={PERIODS.map(v => [v, format(v, t)])} onChange={v => set('salary', { ...salary, period: v })} />
        <Select label={t('basis')} blank={t('unknown')} value={salary.gross == null ? '' : salary.gross ? 'gross' : 'net'}
          choices={['gross', 'net'].map(v => [v, format(v, t)])} onChange={v => set('salary', { ...salary, gross: v ? v === 'gross' : null })} />
      </div></fieldset>
      <fieldset><legend>{t('weights')}</legend><div className="form-grid">
        {Object.entries(profile.weights).map(([name, weight]) => <label className="field" key={name}><span>{factorName(name, t)}</span>
          <input type="number" min="0" max="100" required value={weight} onChange={e => set('weights', { ...profile.weights, [name]: Number(e.target.value) })} /></label>)}
      </div></fieldset>
    </>}
    {alertsOnly && <fieldset><legend>{t('subscribed')}</legend>
      <div className="form-grid">{ALERTS.map(value => <label className="check" key={value}>
        <input type="checkbox" checked={profile.alerts.includes(value)} onChange={e => set('alerts',
          e.target.checked ? [...profile.alerts, value] : profile.alerts.filter(v => v !== value))} />
        {t(ALERT_LABELS[value as keyof typeof ALERT_LABELS])}
      </label>)}</div>
    </fieldset>}
    <div className="toolbar"><button className="button primary" disabled={pending}><Save size={16} />{t('save')}</button>{status && <span role="status">{status}</span>}</div>
  </form>
}

export function Applications({ t, dataset }: { t: T; dataset: Dataset }) {
  const [refresh, retry] = useState(0)
  const [page, setPage] = useState(0)
  const state = useApi<Application[]>('/applications' + query({ dataset, limit: 25, offset: page * 25 }), refresh)
  return <Load state={state} retry={() => retry(refresh + 1)} t={t}>{data => <>
    {!data.length ? <section className="panel"><Empty t={t} /></section> : <div className="application-grid">
      {data.map(item => <ApplicationForm key={item.vacancy_id} item={item} t={t} refresh={() => retry(v => v + 1)} />)}</div>}
    {(page > 0 || data.length === 25) && <div className="pager">
      <button className="button" disabled={page === 0} onClick={() => setPage(page - 1)}>{t('previous')}</button>
      <button className="button" disabled={data.length < 25} onClick={() => setPage(page + 1)}>{t('next')}</button>
    </div>}
  </>}</Load>
}

function ApplicationForm({ item, t, refresh }: { item: Application; t: T; refresh: () => void }) {
  const [stage, setStage] = useState(item.stage)
  const [notes, setNotes] = useState(item.notes)
  const [status, setStatus] = useState('')
  const write = async (method: string) => {
    try {
      await api('/applications/' + item.vacancy_id, method, method === 'PUT' ? { stage, notes } : undefined)
      setStatus(t('saved')); refresh()
    } catch (error) { setStatus((error as Error).message) }
  }
  return <form className="panel application" onSubmit={e => { e.preventDefault(); void write('PUT') }}>
    <h2>{item.title}</h2><div className="subtle">{item.employer} · {day(item.updated_at)}
      {!item.url.startsWith('https://example.invalid/') && <> · <a href={item.url} target="_blank" rel="noreferrer">{t('website')} <ExternalLink size={13} /></a></>}</div>
    <Select label={t('stage')} value={stage} choices={STAGES.map(v => [v, format(v, t)])} onChange={setStage} />
    <label className="field"><span>{t('notes')}</span><textarea rows={3} value={notes} maxLength={4000} onChange={e => setNotes(e.target.value)} /></label>
    <div className="toolbar"><button className="button primary">{t('save')}</button><button type="button" className="button" onClick={() => void write('DELETE')}>{t('remove')}</button>
      {status && <span role="status">{status}</span>}</div>
  </form>
}
