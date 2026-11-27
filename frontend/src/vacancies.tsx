import { ArrowUpRight, Bookmark, Briefcase, ChevronLeft, ChevronRight, Star, Target } from 'lucide-react'
import { useState } from 'react'
import { api, query, useApi } from './api'
import type { Dataset, Filters, Match, Page, Saved, Vacancy } from './api'
import type { Key, T } from './i18n'
import { day, Empty, FilterBar, format, Load, number, source } from './widgets'

export function Vacancies({ t, roles, dataset }: { t: T; roles: string[]; dataset: Dataset }) {
  const [filters, setFilters] = useState<Filters>({})
  const [page, setPage] = useState(0)
  const [favorite, setFavorite] = useState(false)
  const [refresh, retry] = useState(0)
  const [selected, setSelected] = useState<Vacancy>()
  const [name, setName] = useState('')
  const [message, setMessage] = useState('')
  const state = useApi<Page>('/vacancies' + query({ ...filters, dataset, favorite, offset: page * 25 }), refresh)
  const searches = useApi<Saved[]>('/saved-searches', refresh)
  const match = useApi<Match>(selected ? '/vacancies/' + selected.id + '/match' : '', refresh)
  const change = (value: Filters) => { setPage(0); setFilters(value) }
  const action = async (fn: () => Promise<unknown>, success = '') => {
    try { await fn(); setMessage(success); retry(v => v + 1) } catch (e) { setMessage((e as Error).message) }
  }
  return <>
    <FilterBar filters={filters} setFilters={change} dataset={dataset} roles={roles} t={t} search />
    <div className="toolbar">
      <button className={'button ' + (favorite ? 'selected' : '')} aria-pressed={favorite} onClick={() => { setFavorite(!favorite); setPage(0) }}>
        <Star size={15} /> {t('favorites')}
      </button>
      <details className="advanced"><summary className="button"><Bookmark size={15} />{t('savedSearches')}</summary>
        <div className="panel search-menu">
          <form onSubmit={e => { e.preventDefault(); void action(() => api('/saved-searches', 'PUT', { name, filters: { ...filters, dataset } }), t('saved')); setName('') }}>
            <input aria-label={t('searchName')} placeholder={t('searchName')} value={name} onChange={e => setName(e.target.value)} maxLength={100} required />
            <button className="button primary">{t('saveSearch')}</button>
          </form>
          {searches.data?.filter(item => (item.filters.dataset ?? (item.filters.source === 'demo' || !item.filters.source ? 'demo' : 'real')) === dataset).map(item => <div className="saved-row" key={item.id}>
            <button className="text-button" onClick={() => { const { dataset: _dataset, ...savedFilters } = item.filters; change(savedFilters) }}>{item.name}</button>
            <button className="button icon-only" aria-label={t('delete') + ' ' + item.name} onClick={() => void action(() => api('/saved-searches/' + item.id, 'DELETE'))}>×</button>
          </div>)}
        </div>
      </details>
      {message && <span role="status">{message}</span>}
    </div>
    <Load state={state} retry={() => retry(refresh + 1)} t={t}>{data => <section className="panel listing">
      <header className="panel-head"><h2>{t('vacancyCount')}</h2><span className="tag">{number(data.total)}</span></header>
      {data.items.length ? <>
        <div className="table-scroll"><table><thead><tr>
          <th>{t('posting')}</th><th>{t('workFormat')}</th><th>{t('pay')}</th><th>{t('publicationDate')}</th><th>{t('details')}</th>
        </tr></thead><tbody>{data.items.map(job => <tr key={job.id}>
          <td><div className="job-title">{job.synthetic ? job.title : <a href={job.url} target="_blank" rel="noreferrer">{job.title} <ArrowUpRight size={13} /></a>}</div>
            <div className="subtle job-meta">{job.employer} · {job.region || '—'} · {source(job.source)}</div>
            <div className="tag-list">{job.skills.slice(0, 4).map(skill => <span className="tag" key={skill}>{skill}</span>)}
              {job.synthetic && <span className="tag amber">{t('syntheticLink')}</span>}</div></td>
          <td>{format(job.work_format, t)}</td>
          <td>{job.currency ? <>
            <strong>{[job.minimum, job.maximum].filter(value => value != null).map(value => number(Number(value))).join(' – ')} {job.currency}</strong>
            <small>{format(job.period || 'unknown', t)} · {format(job.gross == null ? 'unknown' : job.gross ? 'gross' : 'net', t)}</small>
          </> : '—'}</td>
          <td>{day(job.published_at)}</td>
          <td><div className="row-actions">
            <button className={'button icon-only ' + (job.favorite ? 'selected' : '')} aria-pressed={job.favorite} title={job.favorite ? t('removeFavorite') : t('addFavorite')}
              aria-label={job.favorite ? t('removeFavorite') : t('addFavorite')}
              onClick={() => void action(() => api('/favorites/' + job.id, job.favorite ? 'DELETE' : 'PUT'))}><Star size={15} fill={job.favorite ? 'currentColor' : 'none'} /></button>
            <button className="button" onClick={() => setSelected(job)}><Target size={15} />{t('match')}</button>
            <button className="button" onClick={() => void action(() => api('/applications/' + job.id + '/plan', 'PUT'), t('saved'))}><Briefcase size={15} />{t('track')}</button>
          </div></td>
        </tr>)}</tbody></table></div>
        <div className="pager">
          <span>{number(page * 25 + 1)} – {number(page * 25 + data.items.length)} / {number(data.total)}</span>
          <button className="button" disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={15} />{t('previous')}</button>
          <button className="button" disabled={(page + 1) * 25 >= data.total} onClick={() => setPage(page + 1)}>{t('next')}<ChevronRight size={15} /></button>
        </div>
      </> : <Empty t={t} />}
    </section>}</Load>
    {selected && <div className="dialog-backdrop" onClick={() => setSelected(undefined)}>
      <section className="panel dialog" role="dialog" aria-modal="true" aria-label={t('match')} onClick={e => e.stopPropagation()}
        onKeyDown={e => { if (e.key === 'Escape') setSelected(undefined) }}>
        <div className="panel-head"><h2>{selected.title}</h2><button autoFocus className="button icon-only" aria-label={t('closed')} onClick={() => setSelected(undefined)}>×</button></div>
        <Load state={match} t={t} retry={() => retry(refresh + 1)}>{data => <>
          <div className="match-numbers"><div><strong>{data.score}%</strong><small>{t('score')}</small></div>
            <div><strong>{data.known_weight}%</strong><small>{t('knownWeight')}</small></div>
            <div><strong>{t(data.geography as Key)}</strong><small>{t('geography')}</small></div></div>
          <dl className="match-details">
            <dt>{t('matched')}</dt><dd>{data.matched.join(', ') || '—'}</dd>
            <dt>{t('missing')}</dt><dd>{data.missing.join(', ') || '—'}</dd>
            {Object.entries(data.factors).map(([key, val]) => <div key={key}>
              <dt>{factorName(key, t)}</dt><dd>{val == null ? t('unknown') : Math.round(val * 100) + '%'}</dd>
            </div>)}
          </dl>
        </>}</Load>
      </section>
    </div>}
  </>
}

export function factorName(key: string, t: T) {
  return t(({ work_format: 'workFormat', experience: 'experience' }[key] || key) as Key)
}
