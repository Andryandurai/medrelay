// Copilot drawer state (zustand, not persisted). The right-side drawer is mounted once by <CopilotHost/>
// (components/copilot/CopilotLauncher.tsx, placed in AppShell) and renders <CopilotPanel/>.
// Open it from anywhere: useCopilot.getState().openWith() (empty panel) or openWith('Where can Facility A get
// Medicine X?') (the panel asks it on mount). `nonce` changes on every openWith(question), and the host uses it as
// the panel's React key, so asking a new question from the command palette re-mounts the panel with it.
// Shape: { open, initialQuestion?, nonce, openWith(q?), close(), toggle() }.
import { create } from 'zustand'

export type CopilotState = {
  open: boolean
  initialQuestion?: string
  nonce: number
  openWith: (question?: string) => void
  close: () => void
  toggle: () => void
}

export const useCopilot = create<CopilotState>()((set, get) => ({
  open: false,
  initialQuestion: undefined,
  nonce: 0,
  openWith: (question) => {
    const q = question?.trim().slice(0, 500)
    if (q) set((s) => ({ open: true, initialQuestion: q, nonce: s.nonce + 1 }))
    else set({ open: true })
  },
  close: () => set({ open: false, initialQuestion: undefined }),
  toggle: () => (get().open ? get().close() : get().openWith()),
}))

/** True when the keyboard focus is in a text field (the bare "/" shortcut must not steal typing). */
export function isTypingTarget(el: Element | null): boolean {
  if (!el) return false
  const h = el as HTMLElement
  if (h.isContentEditable) return true
  const tag = el.tagName
  if (tag === 'TEXTAREA' || tag === 'SELECT') return true
  if (tag === 'INPUT') {
    const type = (el as HTMLInputElement).type
    return !['button', 'checkbox', 'radio', 'range', 'submit', 'reset', 'file', 'color'].includes(type)
  }
  return el.getAttribute('role') === 'combobox' || el.getAttribute('role') === 'textbox'
}
