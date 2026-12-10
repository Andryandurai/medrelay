// Guided demo: never auto-starts, walks steps with Back/Next, Esc ends it; command-palette matching.
import { act, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import { TOUR_STEP_COUNT, useTour } from '@/stores/tour'
import { matchScore } from '../layout/CommandPalette'
import { GuidedDemo } from './GuidedDemo'
import { TOUR_IDS, TOUR_STEPS } from './steps'

function renderTour() {
  return render(
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={['/']}>
        <div data-tour="kpis">kpis</div>
        <GuidedDemo />
      </MemoryRouter>
    </Providers>,
  )
}

describe('GuidedDemo', () => {
  beforeEach(() => {
    sessionStorage.clear()
    useTour.setState({ active: false, step: 0 })
    vi.spyOn(globalThis, 'fetch').mockImplementation(async () => new Response('[]', { status: 200 }))
  })
  afterEach(() => vi.restoreAllMocks())

  it('renders nothing until started', () => {
    const { container } = renderTour()
    expect(container.querySelector('[role="dialog"]')).toBeNull()
    expect(document.querySelector('[data-tour-active]')).toBeNull()
  })

  it('starts at step 1, moves with Next/Back and ends on Esc', async () => {
    renderTour()
    act(() => useTour.getState().start())
    expect(await screen.findByText('Guided demo · 1 of 12')).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Your example, live' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Back' })).toBeDisabled()
    // the fallback target (kpis) is highlighted once the context resolves
    await vi.waitFor(() =>
      expect(document.querySelector('[data-tour="kpis"]')?.hasAttribute('data-tour-active')).toBe(true),
    )
    fireEvent.click(screen.getByRole('button', { name: /Next/ }))
    expect(screen.getByText('Guided demo · 2 of 12')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Back' }))
    expect(screen.getByText('Guided demo · 1 of 12')).toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole('heading', { name: 'Your example, live' }), { key: 'Escape' })
    expect(useTour.getState().active).toBe(false)
    expect(document.querySelector('[data-tour-active]')).toBeNull()
  })

  it('persists to sessionStorage so a reload resumes', () => {
    act(() => {
      useTour.getState().start()
      useTour.getState().next()
    })
    expect(JSON.parse(sessionStorage.getItem('mr-tour') ?? '{}').state).toEqual({ active: true, step: 1 })
  })
})

describe('command palette matching', () => {
  it('finds Facility A × Medicine X from "a x"', () => {
    expect(matchScore('a x', 'Facility A × Medicine X', 'A X AX')).toBe(1)
    expect(matchScore('a x', 'Facility A × Medicine Y', 'A Y AY amlodipine')).toBeNull()
    expect(matchScore('comm', 'Command Centre')).toBe(0)
    expect(matchScore('centre', 'Command Centre')).toBe(1)
  })
})

describe('tour steps', () => {
  it('has one step per counted step, including alternatives and the copilot', () => {
    expect(TOUR_STEPS).toHaveLength(TOUR_STEP_COUNT)
    const targets = TOUR_STEPS.map((s) => s.target)
    expect(targets.indexOf(TOUR_IDS.studioAlternatives)).toBe(targets.indexOf('checks') + 1)
    expect(targets[targets.length - 1]).toBe(TOUR_IDS.copilotLauncher)
    // the analysis screens a judge should see: what-if right after Why, Models calibration before the copilot
    expect(targets.indexOf(TOUR_IDS.whatif)).toBe(targets.indexOf('why') + 1)
    expect(targets.indexOf(TOUR_IDS.modelsCalibration)).toBe(targets.length - 2)
    // the alternatives step falls back to the checks card when the table is not on the page
    expect(TOUR_STEPS.find((s) => s.target === TOUR_IDS.studioAlternatives)?.fallback).toBe('checks')
  })
})
