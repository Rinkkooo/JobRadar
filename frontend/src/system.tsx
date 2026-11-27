import { Database, ExternalLink, KeyRound } from 'lucide-react'
import { useState } from 'react'
import { api, useApi } from './api'
import type { Ingestion, Notice, Settings, SourceStatus } from './api'
import type { Language, T } from './i18n'
import { day, Empty, Load, number, Select, source } from './widgets'
import { ProfilePage } from './personal'

function errorsFor(run?: Ingestion | null) {
  return run ? [...run.errors, ...Object.entries(run.rejections || {}).map(([reason, count]) =>
    reason + ' (' + number(count) + ')')].join(', ') || '—' : '—'
}

export function Health({ t }: { t: T }) {
  const [refresh, retry] = useState(0)
  const state = useApi<{ runs: Ingestion[]; sources: SourceStatus[]; database: string; clickhouse_configured: boolean }>('/data-health', refresh)
  return <Load state={state} retry={() => retry(refresh + 1)} t={t}>{data => <section className="panel listing">
    <header className="panel-head"><h2>{t('health')}</h2><span className="tag"><Database size={13} />{data.database}</span></header>
    <div className="table-scroll"><table><thead><tr>
      {(['source', 'enabled', 'status', 'lastSuccess', 'received', 'changed', 'rejected', 'errors'] as const).map(key => <th key={key}>{t(key)}</th>)}
    </tr></thead><tbody>{data.sources.map(item => <tr key={item.name}>
      <td>{source(item.name)}</td><td>{t(item.enabled ? 'enabled' : 'disabled')}</td>
      <td>{item.last_run?.status ?? '—'}{item.retry_at && Date.parse(item.retry_at) > Date.now() && <small>{t('retryAt')} {new Date(item.retry_at).toLocaleString(document.documentElement.lang)}</small>}</td>
      <td>{item.last_success ? new Date(item.last_success).toLocaleString(document.documentElement.lang) : '—'}</td>
      <td>{item.last_run ? number(item.last_run.received) : '—'}</td>
      <td>{item.last_run ? number(item.last_run.changed) : '—'}</td>
      <td>{item.last_run ? number(item.last_run.rejected) : '—'}</td>
      <td>{errorsFor(item.last_run)}</td>
    </tr>)}</tbody></table></div>
    <div className="panel-head"><h2>{t('runHistory')}</h2></div>
    {data.runs.length ? <div className="table-scroll"><table><thead><tr>
      {(['time', 'source', 'status', 'received', 'changed', 'rejected', 'errors'] as const).map(key => <th key={key}>{t(key)}</th>)}
    </tr></thead><tbody>{data.runs.map(run => <tr key={run.id}>
      <td>{new Date(run.started_at).toLocaleString(document.documentElement.lang)}</td><td>{source(run.source)}</td>
      <td><span className={'tag ' + (run.status === 'success' ? 'green' : 'amber')}>{run.status}</span></td>
      <td>{number(run.received)}</td><td>{number(run.changed)}</td><td>{number(run.rejected)}</td>
      <td>{errorsFor(run)}</td>
    </tr>)}</tbody></table></div> : <Empty t={t} />}
  </section>}</Load>
}

export function Notifications({ t, settings }: { t: T; settings?: Settings }) {
  const [refresh, retry] = useState(0)
  const state = useApi<Notice[]>('/notifications', refresh)
  return <>
    <div className="provenance"><strong>{t('telegram')}</strong><span className={'tag ' + (settings?.telegram_enabled ? 'green' : '')}>
      {settings?.telegram_enabled ? t('enabled') : t('disabled')}</span></div>
    <ProfilePage t={t} roles={[]} alertsOnly />
    <Load state={state} retry={() => retry(refresh + 1)} t={t}>{data => <section className="panel listing">
      <div className="panel-head"><h2>{t('notifications')}</h2></div>
      {data.length ? <div className="table-scroll"><table><thead><tr><th>{t('time')}</th><th>{t('status')}</th><th>{t('details')}</th></tr></thead>
        <tbody>{data.map(item => <tr key={item.id}><td>{day(item.created_at)}</td><td>{item.status}</td>
          <td><div className="notice">{item.message}</div></td></tr>)}</tbody></table></div> : <Empty t={t} />}
    </section>}</Load>
  </>
}

export function SettingsPage({ t, lang, setLang, dark, setDark, warehouse, setWarehouse, settings, refresh }: {
  t: T; lang: Language; setLang: (v: Language) => void; dark: boolean; setDark: (v: boolean) => void
  warehouse: string; setWarehouse: (v: string) => void; settings?: Settings; refresh: () => void
}) {
  const [token, setToken] = useState(sessionStorage.getItem('jr-token') || '')
  const [status, setStatus] = useState('')
  const [sourceMessage, setSourceMessage] = useState('')
  const [changing, setChanging] = useState(false)
  async function toggle(item: SourceStatus, enabled: boolean) {
    setChanging(true)
    setSourceMessage('')
    try {
      await api('/settings/sources/' + item.name, 'PUT', { enabled })
      refresh()
    } catch (error) {
      setSourceMessage((error as Error).message)
    } finally {
      setChanging(false)
    }
  }
  return <div className="grid equal">
    <section className="panel settings-panel"><h2>{t('appearance')}</h2>
      <Select label={t('language')} value={lang} choices={[[ 'en', 'English' ], [ 'ru', 'Русский' ]]} onChange={v => setLang(v as Language)} />
      <Select label={t('appearance')} value={dark ? 'dark' : 'light'} choices={[[ 'light', t('light') ], [ 'dark', t('dark') ]]} onChange={v => setDark(v === 'dark')} />
      <Select label={t('warehouse')} value={warehouse} choices={(settings?.analytics_engines || ['postgres']).map(v =>
        [v, v === 'postgres' ? 'PostgreSQL' : 'ClickHouse'])} onChange={setWarehouse} />
      <a className="button" href="/api/docs" target="_blank" rel="noreferrer">{t('docs')}<ExternalLink size={14} /></a>
    </section>
    <form className="panel settings-panel" onSubmit={e => {
      e.preventDefault()
      if (token) sessionStorage.setItem('jr-token', token.trim()); else sessionStorage.removeItem('jr-token')
      refresh(); setStatus(t('saved'))
    }}>
      <h2><KeyRound size={17} /> {t('apiToken')}</h2>
      <p className="subtle">{t('writeToken')} {t('savedInSession')}</p>
      <label className="field"><span>{t('apiToken')}</span><input type="password" value={token} onChange={e => setToken(e.target.value)} /></label>
      <div className="toolbar"><button className="button primary">{t('connect')}</button>{status && <span role="status">{status}</span>}</div>
    </form>
    <section className="panel settings-panel">
      <h2>{t('sourceControls')}</h2>
      {settings?.sources.map(item => <div className="toolbar" key={item.name}>
        <label className="check"><input type="checkbox" checked={item.enabled}
          disabled={changing || !item.available} onChange={event => void toggle(item, event.target.checked)} />
          {source(item.name)}</label>
        {!item.available && <small>{t('needsApproval')}</small>}
        {item.policy && <a href={item.policy} target="_blank" rel="noreferrer">{t('sourcePolicy')}</a>}
      </div>)}
      {sourceMessage && <p role="alert">{sourceMessage}</p>}
    </section>
  </div>
}
