// Forecasts and model quality: metrics, backtests, and per-series evaluation.
import { useQuery } from '@tanstack/react-query'
import { api } from '../client'
import type { BacktestOut, ForecastOut, ModelsEvalFilters, ModelsEvalOut, ModelsOut } from '../types'
import { isId, queryDefaults, type QueryOpts } from './options'
import { qk } from './queryKeys'

export const useForecast = (
  facilityId: number | undefined,
  medicineId: number | undefined,
  historyDays = 120,
  opts?: QueryOpts,
) =>
  useQuery({
    queryKey: qk.forecast(facilityId ?? -1, medicineId ?? -1, historyDays),
    queryFn: () => api.get<ForecastOut>(`/forecasts/${facilityId}/${medicineId}`, { history_days: historyDays }),
    ...queryDefaults(opts, isId(facilityId) && isId(medicineId)),
  })

export const useModelMetrics = (opts?: QueryOpts) =>
  useQuery({ queryKey: qk.models(), queryFn: () => api.get<ModelsOut>('/models/metrics'), ...queryDefaults(opts) })

/** GET /models/backtest/{f}/{m}: 4 rolling-origin folds, candidate scoreboard, DM test vs naive. */
export const useModelBacktest = (facilityId: number | undefined, medicineId: number | undefined, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.modelBacktest(facilityId ?? -1, medicineId ?? -1),
    queryFn: () => api.get<BacktestOut>(`/models/backtest/${facilityId}/${medicineId}`),
    staleTime: 5 * 60_000,
    ...queryDefaults(opts, isId(facilityId) && isId(medicineId)),
  })

/** GET /models/eval: per-series quality (limit 1..1000, default 100). Pharmacists are pinned to their facility. */
export const useModelEval = (filters: ModelsEvalFilters = {}, opts?: QueryOpts) =>
  useQuery({
    queryKey: qk.modelEval(filters),
    queryFn: () => api.get<ModelsEvalOut>('/models/eval', filters),
    staleTime: 5 * 60_000,
    ...queryDefaults(opts),
  })
