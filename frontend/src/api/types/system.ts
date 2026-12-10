// System: health, engine runs, and the engine parameters (settings).

export type HealthOut = {
  status: 'ok'
  version: string
  sim_date: string
  demo_mode: boolean
  llm_enabled: boolean
  routers: string[]
  routers_failed: Record<string, string>
}

export type EngineStep = {
  name: string
  status: 'ok' | 'error' | 'skipped'
  ms: number
  summary: Record<string, unknown>
  error: string | null
}

export type EngineRun = {
  id: string
  sim_date: string
  trigger: string
  status: 'RUNNING' | 'OK' | 'PARTIAL' | 'FAILED'
  started_at: string
  finished_at: string | null
  duration_ms: number | null
  engine_version: string
  steps: EngineStep[]
}

export type SettingsOut = { params: Record<string, number>; defaults: Record<string, number> }
export type SettingsIn = Partial<Record<string, number>>
