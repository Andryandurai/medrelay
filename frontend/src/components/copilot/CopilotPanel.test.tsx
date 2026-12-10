// Copilot panel: examples for the role, asking (text + cards + suggestions), "How I answered", card links that close
// the drawer, initialQuestion asked once per nonce, Tamil answers, close calls / ambiguity / clinical / scope notes,
// owner-scoped history, malformed answers and the IME guard. Responses are real API output (fixtures.ts).
import { StrictMode } from 'react'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { makeQueryClient, Providers } from '@/app/providers'
import type { User } from '@/api/types'
import { useAuth } from '@/stores/auth'
import { useCopilot } from '@/stores/copilot'
import { CopilotPanel } from './CopilotPanel'
import { answers, examples } from './fixtures'
import { normalizeAnswer, useCopilotHistory } from './history'

const officer: User = {
  id: 2,
  email: 'officer@medrelay.demo',
  name: 'Dr. Kavya Raman',
  title: 'District Drug Officer',
  role: 'OFFICER',
  facility_id: null,
  facility_name: null,
  facility_label: null,
  scope: 'NETWORK',
  permissions: ['proposal:approve'],
}
const pharmacistA: User = {
  ...officer,
  id: 3,
  email: 'pharmacist.a@medrelay.demo',
  name: 'Pharmacist A',
  title: 'Pharmacist',
  role: 'PHARMACIST',
  facility_id: 2,
  facility_name: 'Jasmine Hill District HQ Hospital',
  facility_label: 'A',
  scope: 'FACILITY',
}

type Asked = { question: string; lang: string }
let asked: Asked[] = []
let simDate = '2026-12-09'
let askReply: (body: Asked) => unknown = () => answers.availability // may return a Promise

/** The answer text is a <p>; the sr-only live region repeats it in a span/div. */
const P = { selector: 'p' }

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

function mockApi() {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    if (url.includes('/copilot/ask')) {
      const body = JSON.parse(String(init?.body)) as Asked
      asked.push(body)
      return json(await askReply(body))
    }
    if (url.includes('/copilot/examples')) {
      const role = useAuth.getState().user?.role
      if (role === 'PHARMACIST') return json(examples.pharmacistEn)
      return json(url.includes('lang=ta') ? examples.officerTa : examples.officerEn)
    }
    if (url.includes('/sim/state'))
      return json({
        current_sim_date: simDate,
        seed: 1,
        scenario0_loaded: true,
        active_scenarios: [],
        latest_run_id: null,
        demo_mode: true,
        llm_enabled: false,
        scenarios: [],
      })
    return json([])
  })
}

function Where() {
  const loc = useLocation()
  return <p data-testid="where">{loc.pathname + loc.search}</p>
}

function renderPanel(props: { initialQuestion?: string; onClose?: () => void } = {}, strict = false) {
  const onClose = props.onClose ?? vi.fn()
  const panel = (
    <Providers client={makeQueryClient()}>
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route
            path="*"
            element={
              <>
                <Where />
                <CopilotPanel initialQuestion={props.initialQuestion} onClose={onClose} />
              </>
            }
          />
        </Routes>
      </MemoryRouter>
    </Providers>
  )
  return { onClose, ...render(strict ? <StrictMode>{panel}</StrictMode> : panel) }
}

describe('CopilotPanel', () => {
  beforeEach(() => {
    asked = []
    simDate = '2026-12-09'
    askReply = () => answers.availability
    sessionStorage.clear()
    useAuth.setState({ token: 't', user: officer })
    useCopilot.setState({ open: true, initialQuestion: undefined, nonce: 0 })
    useCopilotHistory.setState({ owner: null, items: [], langChoice: null, lastNonce: null })
    mockApi()
  })
  afterEach(() => vi.restoreAllMocks())

  it('shows the scope note, the role examples, and answers an example with text, cards and suggestions', async () => {
    renderPanel()
    expect(screen.getByText(/limited to what your role \(District Drug Officer\) can see/)).toBeInTheDocument()
    expect(
      screen.getByText(/Clinical questions \(dosing, diagnosis, treatment, substitutes\) are refused/),
    ).toBeInTheDocument()
    const input = screen.getByRole('textbox', { name: 'Your question' })
    await waitFor(() => expect(input).toHaveFocus())

    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    await screen.findByText(/has critical risk for Amoxicillin 500 mg \(86% chance/, P)
    expect(asked).toEqual([{ question: 'Where can Facility A get Medicine X?', lang: 'en' }])
    expect(input).toHaveFocus()

    const cards = screen.getByRole('list', { name: 'Results' })
    expect(within(cards).getAllByRole('article')).toHaveLength(3)
    const risk = within(cards).getByRole('article', { name: 'Amoxicillin 500 mg · Jasmine Hill District HQ Hospital' })
    expect(within(risk).getByText('critical')).toBeInTheDocument()
    expect(within(risk).getByText('13 Dec 2026')).toBeInTheDocument()
    expect(within(risk).getByText('5 capsules')).toBeInTheDocument()
    expect(screen.getByText('Rules')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Show pending transfers for Amoxicillin 500 mg' })).toBeInTheDocument()
    expect(screen.getByRole('status')).toHaveTextContent(
      /MedRelay answered: Jasmine Hill District HQ Hospital has critical risk/,
    )
  })

  it('"How I answered" lists the method, question type, entities, every tool call and the numeric guard', async () => {
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    await screen.findByText(/has critical risk/, P)
    const summary = screen.getByText('How I answered')
    const details = summary.closest('details')!
    expect(details).not.toHaveAttribute('open')
    expect(details).toHaveTextContent('3 tools · 21.8 ms')
    fireEvent.click(summary)
    expect(details).toHaveAttribute('open')
    const how = within(details)
    expect(how.getByText('RULES')).toBeInTheDocument()
    expect(how.getByText('availability')).toBeInTheDocument()
    expect(how.getByText(/Where to get stock · confidence 1\.00/)).toBeInTheDocument()
    expect(how.getByText('Jasmine Hill District HQ Hospital')).toBeInTheDocument()
    expect(details).toHaveTextContent('matched “facility a” · score 1.05')
    expect(how.getByText('nearest_availability')).toBeInTheDocument()
    expect(how.getByText('{"medicine_id":3,"near_facility_id":2}')).toBeInTheDocument()
    expect(details).toHaveTextContent('1 result · 3.5 ms')
    expect(how.getByText('get_risk')).toBeInTheDocument()
    expect(how.getByText('list_proposals')).toBeInTheDocument()
    expect(how.getByText('Passed: all 7 numbers in the text appear in the tool results.')).toBeInTheDocument()
    expect(how.getByText('Not attempted (rules only).')).toBeInTheDocument()
    expect(details).toHaveTextContent('run R20261209-e2bca3')
  })

  it('a card link closes the drawer and navigates to the card route', async () => {
    const { onClose } = renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    const link = await screen.findByRole('link', {
      name: 'Open: Amoxicillin 500 mg · Jasmine Hill District HQ Hospital',
    })
    expect(link).toHaveAttribute('href', '/medicine/2/3')
    fireEvent.click(link)
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(screen.getByTestId('where')).toHaveTextContent('/medicine/2/3')
  })

  it('asks initialQuestion once per nonce (StrictMode, re-mount) and keeps the conversation across re-mounts', async () => {
    askReply = () => answers.clinical
    useCopilot.setState({ nonce: 5 })
    const first = renderPanel({ initialQuestion: 'Can I substitute amoxicillin with azithromycin?' }, true)
    await screen.findByText(/I can't help with clinical questions/, P)
    expect(asked).toHaveLength(1)
    expect(screen.getByText(/Refused before any data was read: no tools were called/)).toBeInTheDocument()
    expect(screen.getByText('Clinical (refused)')).toBeInTheDocument()
    first.unmount()

    renderPanel({ initialQuestion: 'Can I substitute amoxicillin with azithromycin?' }, true)
    expect(await screen.findByText(/I can't help with clinical questions/, P)).toBeInTheDocument()
    expect(asked).toHaveLength(1)
    expect(screen.getByText('Can I substitute amoxicillin with azithromycin?')).toBeInTheDocument()
  })

  it('answers in Tamil: the radio switches the examples and the request language', async () => {
    askReply = () => answers.availabilityTa
    renderPanel()
    const ta = screen.getByRole('radio', { name: 'தமிழ்' })
    expect(screen.getByRole('radio', { name: 'EN' })).toHaveAttribute('aria-checked', 'true')
    fireEvent.click(ta)
    expect(ta).toHaveAttribute('aria-checked', 'true')
    await screen.findByRole('button', { name: 'வசதி A க்கு மருந்து X எங்கே கிடைக்கும்?' })
    const input = screen.getByRole('textbox', { name: 'Your question' })
    expect(input).toHaveAttribute('lang', 'ta')
    fireEvent.change(input, { target: { value: 'வசதி A க்கு மருந்து X எங்கே கிடைக்கும்?' } })
    fireEvent.submit(input.closest('form')!)
    const text = await screen.findByText(/அருகிலுள்ள பகிரக்கூடிய இருப்பு/, P)
    expect(text).toHaveAttribute('lang', 'ta')
    expect(asked).toEqual([{ question: 'வசதி A க்கு மருந்து X எங்கே கிடைக்கும்?', lang: 'ta' }])
    expect(input).toHaveValue('')
    expect(screen.getAllByText('மிக அதிக').length).toBeGreaterThan(0)
    expect(useCopilotHistory.getState().langChoice).toBe('ta')
  })

  it('marks a close call ("Did you mean") and offers the choices for an ambiguous medicine', async () => {
    askReply = (b) => (b.question.includes('paracetamol') ? answers.ambiguous : answers.closeCall)
    renderPanel()
    const input = screen.getByRole('textbox', { name: 'Your question' })
    fireEvent.change(input, { target: { value: "What's our purchase budget situation?" } })
    fireEvent.submit(input.closest('form')!)
    await screen.findByText(/Close call: read as “Briefing” \(confidence 0.55\)/)
    expect(
      screen.getByRole('button', { name: 'Did you mean: What should we buy with the current budget?' }),
    ).toBeInTheDocument()

    fireEvent.change(input, { target: { value: 'Where can I get paracetamol?' } })
    fireEvent.submit(input.closest('form')!)
    await screen.findByText('Which one did you mean?')
    expect(screen.getByRole('button', { name: 'Where can I get Paracetamol 500 mg?' })).toBeInTheDocument()
    // Only the latest answer offers follow-ups.
    expect(screen.queryByRole('button', { name: /Did you mean/ })).toBeNull()
  })

  it('pharmacist: the note names the facility and a scope-denied tool shows a neutral "Denied" chip', async () => {
    useAuth.setState({ user: pharmacistA })
    askReply = () => answers.denied
    renderPanel()
    expect(
      screen.getByText(/limited to what your role can see: Jasmine Hill District HQ Hospital, plus shareable stock/),
    ).toBeInTheDocument()
    fireEvent.click(await screen.findByRole('button', { name: 'Which of my medicines are critical?' }))
    await screen.findByText(/You can view only your own facility/, P)
    expect(screen.getByText(/Part of this question was outside what your role can see/)).toBeInTheDocument()
    fireEvent.click(screen.getByText('How I answered'))
    expect(screen.getByText('Denied: outside your scope')).toBeInTheDocument()
  })

  it('history is owner-scoped: another identity never sees it, and clearing empties it', async () => {
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    await screen.findByText(/has critical risk/, P)
    expect(useCopilotHistory.getState().items).toHaveLength(1)
    act(() => useAuth.setState({ user: pharmacistA }))
    expect(screen.queryByText(/has critical risk/, P)).toBeNull()
    await waitFor(() => expect(useCopilotHistory.getState().items).toHaveLength(0))

    act(() => useAuth.setState({ user: officer }))
    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    await screen.findByText(/has critical risk/, P)
    fireEvent.click(screen.getByRole('button', { name: 'Clear conversation' }))
    expect(screen.queryByText(/has critical risk/, P)).toBeNull()
    expect(screen.getByRole('textbox', { name: 'Your question' })).toHaveFocus()
  })

  it('a real identity change (logout, demo quick-switch) wipes the stored conversation', async () => {
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    await screen.findByText(/has critical risk/, P)
    expect(JSON.parse(sessionStorage.getItem('mr-copilot') ?? '{}').state.items).toHaveLength(1)
    act(() => useAuth.getState().logout())
    expect(useCopilotHistory.getState().items).toHaveLength(0)
    expect(useCopilotHistory.getState().owner).not.toBe('2:officer@medrelay.demo')
  })

  it('a malformed answer shows an error with "Try again", which asks again in place', async () => {
    let n = 0
    askReply = () => (n++ === 0 ? [] : answers.availability)
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    await screen.findByText('The question could not be answered.', P)
    expect(screen.getByText('The answer had an unexpected format.')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    await screen.findByText(/has critical risk/, P)
    expect(asked).toHaveLength(2)
    expect(useCopilotHistory.getState().items).toHaveLength(1)
  })

  it('does not send while an IME composes or while a question is waiting', async () => {
    let release: (v: unknown) => void = () => {}
    // Hold the answer to check the waiting state.
    askReply = () => new Promise((resolve) => (release = resolve))
    renderPanel()
    const input = screen.getByRole('textbox', { name: 'Your question' })
    const send = screen.getByRole('button', { name: 'Ask' })
    expect(send).toBeDisabled()
    fireEvent.change(input, { target: { value: 'மருந்து' } })
    const composing = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true, isComposing: true })
    input.dispatchEvent(composing)
    expect(composing.defaultPrevented).toBe(true)
    expect(asked).toHaveLength(0)

    fireEvent.submit(input.closest('form')!)
    expect(await screen.findByText('Looking it up…', { selector: 'p' })).toBeInTheDocument()
    fireEvent.change(input, { target: { value: 'Show pending transfers' } })
    expect(send).toBeDisabled()
    act(() => release(answers.availability))
    await screen.findByText(/has critical risk/, P)
    expect(send).toBeEnabled()
  })
})

describe('CopilotPanel and the simulation clock', () => {
  beforeEach(() => {
    asked = []
    askReply = () => answers.availability
    sessionStorage.clear()
    useAuth.setState({ token: 't', user: officer })
    useCopilot.setState({ open: true, initialQuestion: undefined, nonce: 0 })
    useCopilotHistory.setState({ owner: null, items: [], langChoice: null, lastNonce: null })
    mockApi()
  })
  afterEach(() => vi.restoreAllMocks())

  it('labels an answer from an earlier sim date and offers to ask it again', async () => {
    simDate = '2026-12-16'
    renderPanel()
    fireEvent.click(await screen.findByRole('button', { name: 'Where can Facility A get Medicine X?' }))
    await screen.findByText(/has critical risk/, P)
    expect(
      await screen.findByText('Answered for sim date 9 Dec 2026; the simulation is now at 16 Dec 2026.'),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Ask again' }))
    await waitFor(() => expect(asked).toHaveLength(2))
    expect(asked[1]).toEqual({ question: 'Where can Facility A get Medicine X?', lang: 'en' })
  })
})

describe('normalizeAnswer', () => {
  it('rejects non-answers and fills missing lists', () => {
    expect(normalizeAnswer([])).toBeNull()
    expect(normalizeAnswer({ intent: 'help' })).toBeNull()
    const a = normalizeAnswer({ text: 'hi', cards: 'x', suggestions: ['a', '', 3] })!
    expect(a.cards).toEqual([])
    expect(a.suggestions).toEqual(['a'])
    expect(a.method).toBe('RULES')
    expect(a.guard).toEqual({ ok: true, numbers: [], unknown: [] })
  })
})
