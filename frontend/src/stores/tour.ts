// Guided demo (judge tour) state: zustand, persisted to sessionStorage under 'mr-tour' so a reload mid-tour
// resumes at the same step. It NEVER auto-starts: only start() (Help menu, Login judge panel, Impact's
// "Replay the guided demo", the command palette) turns it on.
// Shape: { active, step (0-based, 0..TOUR_STEP_COUNT-1), start(), stop(), next(), prev() }.
// The steps themselves (routes, targets, copy) live in components/tour/steps.ts; the runner is GuidedDemo.tsx.
import { create } from 'zustand'
import { createJSONStorage, persist } from 'zustand/middleware'

export const TOUR_STEP_COUNT = 12 // = TOUR_STEPS.length (components/tour/steps.ts)

export type TourState = {
  active: boolean
  step: number
  start: () => void
  stop: () => void
  next: () => void
  prev: () => void
}

export const useTour = create<TourState>()(
  persist(
    (set) => ({
      active: false,
      step: 0,
      start: () => set({ active: true, step: 0 }),
      stop: () => set({ active: false, step: 0 }),
      next: () => set((s) => ({ step: Math.min(s.step + 1, TOUR_STEP_COUNT - 1) })),
      prev: () => set((s) => ({ step: Math.max(s.step - 1, 0) })),
    }),
    {
      name: 'mr-tour',
      storage: createJSONStorage(() => sessionStorage),
      partialize: (s) => ({ active: s.active, step: s.step }),
    },
  ),
)
