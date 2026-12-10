// Fetch wrapper for /api/v1: JSON in/out, Bearer token from the auth store, 401 -> logout,
// errors thrown as ApiError(status, detail), and a blob download helper for PDFs.
// The auth store registers itself through setAuthBridge() (avoids an import cycle).
// Multipart uploads (POST /uploads/{kind}) go through api.postForm(path, formData): no JSON content type, the
// browser sets the multipart boundary.

export const API_BASE = '/api/v1'

export class ApiError extends Error {
  readonly status: number
  readonly detail: string
  constructor(status: number, detail: string) {
    super(detail || `Request failed (${status})`)
    this.name = 'ApiError'
    this.status = status
    this.detail = detail
  }
}

export function isApiError(e: unknown): e is ApiError {
  return e instanceof ApiError
}

/** Human-readable message for any thrown value. */
export function errorMessage(e: unknown): string {
  if (e instanceof ApiError) return e.detail || `Request failed (${e.status})`
  if (e instanceof Error) return e.message
  return String(e)
}

type AuthBridge = { getToken: () => string | null; onUnauthorized: () => void }
let bridge: AuthBridge = { getToken: () => null, onUnauthorized: () => {} }
export function setAuthBridge(b: AuthBridge) {
  bridge = b
}

export type QueryValue = string | number | boolean | null | undefined | (string | number)[]
export type Query = Record<string, QueryValue>

export function buildUrl(path: string, query?: Query): string {
  const base = path.startsWith('/api/') ? path : `${API_BASE}${path.startsWith('/') ? path : `/${path}`}`
  if (!query) return base
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(query)) {
    if (v === undefined || v === null || v === '') continue
    sp.set(k, Array.isArray(v) ? v.join(',') : String(v))
  }
  const qs = sp.toString()
  return qs ? `${base}?${qs}` : base
}

function detailFrom(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const d = (body as { detail: unknown }).detail
    if (typeof d === 'string') return d
    // FastAPI 422: [{loc, msg, type}]
    if (Array.isArray(d)) {
      return d
        .map((x) => (x && typeof x === 'object' && 'msg' in x ? String((x as { msg: unknown }).msg) : String(x)))
        .join('; ')
    }
    if (d != null) return JSON.stringify(d)
  }
  return fallback
}

export type RequestOptions = {
  query?: Query
  body?: unknown
  /** multipart/form-data body (file uploads); takes precedence over `body`. */
  form?: FormData
  signal?: AbortSignal
  /** Send the Bearer token (default true). */
  auth?: boolean
}

async function send(method: string, path: string, opts: RequestOptions = {}, accept = 'application/json') {
  const headers: Record<string, string> = { Accept: accept }
  if (opts.body !== undefined && !opts.form) headers['Content-Type'] = 'application/json'
  const token = opts.auth === false ? null : bridge.getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let res: Response
  try {
    res = await fetch(buildUrl(path, opts.query), {
      method,
      headers,
      body: opts.form ?? (opts.body !== undefined ? JSON.stringify(opts.body) : undefined),
      signal: opts.signal,
    })
  } catch (e) {
    if (e instanceof DOMException && e.name === 'AbortError') throw e
    throw new ApiError(0, 'Cannot reach the MedRelay server. Check your connection and try again.')
  }
  if (!res.ok) {
    let body: unknown = null
    try {
      body = await res.json()
    } catch {
      body = null
    }
    const detail = detailFrom(body, res.statusText || `HTTP ${res.status}`)
    if (res.status === 401 && token) bridge.onUnauthorized()
    throw new ApiError(res.status, detail)
  }
  return res
}

export async function request<T>(method: string, path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await send(method, path, opts)
  if (res.status === 204) return undefined as T
  const text = await res.text()
  return (text ? JSON.parse(text) : undefined) as T
}

export const api = {
  get: <T>(path: string, query?: Query, signal?: AbortSignal) => request<T>('GET', path, { query, signal }),
  post: <T>(path: string, body?: unknown, query?: Query) => request<T>('POST', path, { body, query }),
  put: <T>(path: string, body?: unknown, query?: Query) => request<T>('PUT', path, { body, query }),
  patch: <T>(path: string, body?: unknown, query?: Query) => request<T>('PATCH', path, { body, query }),
  del: <T>(path: string, query?: Query) => request<T>('DELETE', path, { query }),
  /** POST multipart/form-data (e.g. a CSV under the field name "file"). */
  postForm: <T>(path: string, form: FormData, query?: Query) => request<T>('POST', path, { form, query }),
}

/** Fetch a file (e.g. a PDF) with auth and return it as a Blob. */
export async function fetchBlob(path: string, query?: Query): Promise<Blob> {
  const res = await send('GET', path, { query }, '*/*')
  return res.blob()
}

/** Download a file (PDF) with auth and save it via a temporary object URL. */
export async function downloadFile(path: string, filename: string, query?: Query): Promise<void> {
  const blob = await fetchBlob(path, query)
  const url = URL.createObjectURL(blob)
  try {
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    a.remove()
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 10_000)
  }
}

/** Open a PDF in a new tab (preview) with auth. */
export async function openFileInNewTab(path: string, query?: Query): Promise<void> {
  const blob = await fetchBlob(path, query)
  const url = URL.createObjectURL(blob)
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
