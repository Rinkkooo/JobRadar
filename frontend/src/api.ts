import { useEffect, useState } from 'react'

export const SOURCES = ['demo', 'local', 'hh', 'remotive', 'arbeitnow']
export const WORK = ['remote', 'hybrid', 'onsite', 'unknown']
export const ROLES = ['Data Analyst', 'Data Engineer', 'BI Analyst', 'Analytics Engineer',
  'Data Automation Specialist', 'Python Developer', 'DevOps Engineer', 'ETL Developer']
export const ENGLISH = ['A1', 'A2', 'B1', 'B2', 'C1', 'C2']
export const ALERTS = ['match', 'digest', 'salary', 'error']
export const STAGES = ['planned', 'applied', 'interview', 'offer', 'closed']

export type Dataset = 'demo' | 'real'
export type Filters = {
  dataset?: Dataset
  q?: string; role?: string; country?: string; source?: string; work_format?: string
  start?: string; end?: string; salary_only?: boolean
}
export type Point = { label: string; count: number }
export type Salary = {
  minimum: string | null; maximum: string | null; currency: string; period: string; gross: boolean | null
}
export type Vacancy = Omit<Partial<Salary>, 'minimum' | 'maximum'> & {
  minimum?: number | string | null; maximum?: number | string | null
  id: number; title: string; employer: string; role: string; url: string; source: string
  region: string; country: string; work_format: string; skills: string[]
  synthetic: boolean; favorite: boolean; published_at: string; level: string
}
export type Analytics = {
  sample: number; active: number; new: number; sources: string[]; synthetic: boolean
  warehouse: string; refreshed_at: string | null; filters: Filters
  period: { start: string | null; end: string | null }
  new_period: { start: string; end: string }
  remote: { count: number; known: number; share: number | null }
  coverage: Record<string, number>; publications: Point[]; facets: Record<string, Point[]>
  salary: { currency: string; period: string; basis: string; role?: string; count: number; q1: number; median: number; q3: number }[]
}
export type Profile = {
  role: string; skills: string[]; experience_years: number | null; english: string | null
  salary: Salary | null; country: string | null; allowed_countries: string[]; work_format: string | null
  weights: Record<string, number>; match_threshold: number; alerts: string[]
}
export type Match = {
  score: number; known_weight: number; geography: string; matched: string[]; missing: string[]
  unknown: string[]; factors: Record<string, number | null>
}
export type Gap = { sample: number; eligible: number; baseline: number; threshold: number; skills: Point[] }
export type Page = { total: number; items: Vacancy[] }
export type Saved = { id: number; name: string; filters: Filters }
export type Application = { vacancy_id: number; title: string; employer: string; url: string; stage: string; notes: string; updated_at: string }
export type Ingestion = {
  id: number; status: string; source: string; received: number; changed: number; rejected: number
  started_at: string; finished_at: string | null; errors: string[]; rejections: Record<string, number>
}
export type Notice = { id: number; status: string; kind: string; message: string; created_at: string }
export type SourceStatus = { name: string; enabled: boolean; available: boolean; synthetic: boolean; cooldown_hours: number; policy: string | null; retry_at: string | null; last_success?: string | null; last_run?: Ingestion | null }
export type Settings = { dataset: Dataset; sources: SourceStatus[]; roles: string[]; analytics_engines: string[]; telegram_enabled: boolean }

export function query(values: Record<string, string | boolean | number | null | undefined>) {
  const search = new URLSearchParams()
  Object.entries(values).forEach(([key, value]) => { if (value != null && value !== '') search.set(key, String(value)) })
  return search.toString() ? '?' + search.toString() : ''
}

export async function api<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const token = sessionStorage.getItem('jr-token')
  const response = await fetch('/api' + path, {
    method, signal, headers: {
      ...(token ? { Authorization: 'Bearer ' + token } : {}),
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
    }, body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    const detail = Array.isArray(error.detail)
      ? error.detail.map((entry: { msg: string }) => entry.msg).join(', ') : error.detail
    throw new Error(detail || 'HTTP ' + response.status)
  }
  return (response.status === 204 ? undefined : await response.json()) as T
}

export function useApi<T>(path: string, refresh = 0): { data?: T; error?: string } {
  const [state, setState] = useState<{ path: string; data?: T; error?: string }>({ path: '' })
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    api<T>(path, 'GET', undefined, controller.signal)
      .then(data => setState({ path, data }))
      .catch(error => { if (!controller.signal.aborted) setState({ path, error: error.message }) })
    return () => controller.abort()
  }, [path, refresh])
  return state.path === path ? state : {}
}

export function title(value: string) {
  return value.replaceAll('_', ' ').replace(/^./, letter => letter.toUpperCase())
}
