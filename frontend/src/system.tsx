import { Database, ExternalLink, KeyRound } from 'lucide-react'
import { useState } from 'react'
import { useApi } from './api'
import type { Ingestion, Notice, Settings } from './api'
import type { Language, T } from './i18n'
import { day, Empty, Load, number, Select, source } from './widgets'
import { ProfilePage } from './personal'

export function Health({ t }: { t: T }) {
  const [refresh, retry] = useState(0)
  const state = useApi<{ runs: Ingestion[]; database: string; clickhouse_configured: boolean }>('/data-health', refresh)
  return <Load state={state} retry={() => retry(refresh + 1)} t={t}>{data => <section className="panel listing">
    <header className="panel-head"><h2>{t('health')}</h2><span className="tag"><Database size={13} />{data.database}</span></header>
    {data.runs.length ? <div className="table-scroll"><table><thead><tr>
      {(['time', 'source', 'status', 'received', 'changed', 'rejected', 'errors'] as const).map(key => <th key={key}>{t(key)}</th>)}
    </tr></thead><tbody>{data.runs.map(run => <tr key={run.id}>
      <td>{new Date(run.started_at).toLocaleString(document.documentElement.lang)}</td><td>{source(run.source)}</td>
      <td><span className={'tag ' + (run.status === 'success' ? 'green' : 'amber')}>{run.status}</span></td>
      <td>{number(run.received)}</td><td>{number(run.changed)}</td><td>{number(run.rejected)}</td>
      <td>{run.errors.join(', ') || '—'}</td>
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
  </div>
}
