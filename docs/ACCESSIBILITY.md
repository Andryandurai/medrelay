# Accessibility

MedRelay aims at WCAG 2.2 level AA in English and Tamil, in light and dark mode, on desktop and phone widths. This
page lists what the interface does and the tests that pin it. All data in the app is simulated.

## Automated check

`e2e/tests/a11y.spec.ts` runs axe-core 4.14.1 (through `@axe-core/playwright`) in a real browser against the built
app and the real backend. It audits the login page and every navigation route, plus a facility page, a medicine
detail page and the 404 page, for the admin (16 pages) and for Pharmacist A (14 pages, including the no-access
page), in the light and dark themes and in English and Tamil: 124 page audits in 12 tests. Every audit must report
**zero violations** of the WCAG 2.0, 2.1 and 2.2 level A and AA rules (axe tags `wcag2a`, `wcag2aa`, `wcag21a`,
`wcag21aa`, `wcag22a`, `wcag22aa`); on 10 Dec 2026 all 124 do. ESLint runs `eslint-plugin-jsx-a11y` (recommended
rules) on every commit with zero warnings allowed.

## Colour and contrast

The colour tokens live in `frontend/src/index.css` (`--mr-*`, one set per theme). Contrast ratios below are computed
with the WCAG relative-luminance formula, worst case over the three page backgrounds (canvas, surface and
surface-2):

| Token | Used for | Light | Dark | AA needs |
|---|---|---|---|---|
| `--mr-ink` | body text | 16.3:1 | 12.8:1 | 4.5:1 |
| `--mr-muted` | secondary text | 6.9:1 | 7.2:1 | 4.5:1 |
| `--mr-subtle` | captions and hints | 4.75:1 | 5.5:1 | 4.5:1 |
| `--mr-critical-fg`, `--mr-high-fg`, `--mr-medium-fg`, `--mr-low-fg` | risk-level text | 7.1, 5.6, 5.5, 5.9:1 | 7.0, 8.0, 9.5, 9.2:1 | 4.5:1 |
| `--mr-field-border` | input and select borders | 3.2:1 | 3.4:1 | 3:1 (non-text) |
| `--mr-ring` | keyboard focus outline | 5.0:1 | 8.4:1 | 3:1 (non-text) |
| `--mr-ribbon-fg` on `--mr-ribbon-bg` | the "SIMULATED DATA" ribbon | 17.1:1 | 11.9:1 | 4.5:1 |
| `--mr-critical-on` on `--mr-critical` | text on a solid critical badge | 5.7:1 | 5.8:1 | 4.5:1 |

## Never colour alone

- Risk levels are shown as an icon plus a text label (`RiskChip`), never by colour alone; the icon is
  `aria-hidden`, so screen readers read the label once.
- In the "Why" panel, each driver that raises or lowers a risk has an icon and a screen-reader text ("raises",
  "lowers").

## Keyboard and focus

- A skip link jumps to the main content (`components/layout/AppShell.tsx`).
- Keyboard focus is shown by a 2 px outline in the ring colour with a 2 px offset (`:focus-visible` in
  `frontend/src/index.css`). The maps get an inset ring above their panes, because their rounded frame would clip an
  outline.
- Dialogs and drawers trap Tab among the controls that are actually rendered, return focus to their trigger on
  close, and close on Escape. A drawer whose content has no controls (the trace) makes its scrolling body a named,
  focusable region, and so do the wide detector tables on Models, so the keyboard can scroll them.
- Shortcuts: Ctrl + / opens the copilot and Ctrl + K the command palette; opening the copilot moves the focus to its
  question box.

## Names, landmarks and announcements

- Every page has one `h1` (visually hidden on the 404 and no-access pages) and its own document title
  ("Expiry · MedRelay · Simulated data").
- Landmarks: the login form is the page's `main`; the "SIMULATED DATA" ribbon is a named region; each map is a named
  region; repeated "Method notes" boxes and nested checklists have distinct names.
- The visible label is part of every accessible name (WCAG 2.5.3): the language buttons ("EN, English"), the account
  menu, the data-trust link, the Expiry "Transfer" badges and the Tamil trace and week labels.
- Tooltip text is linked to its trigger with `aria-describedby`, so it is read when the trigger takes focus.
- The "reason required" error is linked to its text box; unread alerts say "Unread"; formulas on "How it works" are
  read from the exact API text; charts that sit inside a hidden wrapper are not keyboard stops.
- Icon names, status texts and spinner labels go through i18n, so the Tamil interface reads Tamil.

## Motion

Under `prefers-reduced-motion: reduce`, every animation and transition is cut to 0.01 ms with no delay, smooth
scrolling is off, and looping effects (the map's critical pulse, pings, progress bars) show a static final frame.
The screen looks the same at rest; nothing moves.

## Targets, zoom and small screens

- Primary controls are at least 44 px high (`min-h-11` or `size-11`); dense desktop controls grow to 44 px on touch
  screens (`pointer-coarse:min-h-11`).
- Every screen is checked at 1366 px and at 390 px width without horizontal overflow.

## Charts

Charts carry a text summary for screen readers: the forecast, backtest and what-if charts are named `figure`
elements with a visually hidden `figcaption`, and the impact charts have a visually hidden summary of every value,
next to the KPI table on the same page. The drawn chart itself is hidden from assistive technology and is not a Tab
stop.

## Language

English and Tamil, switchable on every page. Tamil text uses the Noto Sans Tamil font, and `<html lang>` follows the
selected language so that screen readers switch voice (`frontend/src/i18n/index.ts`).

## Tests that pin these behaviours

| Test | Checks |
|---|---|
| `frontend/src/components/RiskChip.test.tsx` | every risk level renders its text label and an icon |
| `frontend/src/components/NetworkMap.test.tsx` | the map renders its final frame at once under reduced motion |
| `frontend/src/components/layout/AppShell.test.tsx` | the app shell renders the "SIMULATED DATA" ribbon and the role-aware navigation |
| `frontend/src/components/copilot/CopilotLauncher.test.tsx`, `CopilotPanel.test.tsx` | the keyboard shortcuts open the copilot and the focus lands in the question box |
| `e2e/tests/analytics-screens.spec.ts` | the analytics screens at 1366 px and 390 px (no overflow, no console errors), and in dark mode with Tamil and reduced motion (no raw translation keys, nothing animating) |
| `e2e/tests/pages.spec.ts` | every page renders for the admin and a pharmacist at 1366 px, an officer can reach Approve at 390 px, and dark mode with Tamil shows no raw translation keys |
| `e2e/tests/a11y.spec.ts` | axe-core: zero WCAG 2.0/2.1/2.2 A and AA violations on 124 page audits (login and every route; admin and pharmacist; light and dark; English and Tamil) |

## Known limits

- The Tamil wording should be reviewed by a native speaker.
- The maps are a visual overview. On the Command Centre, the risks and proposals they show are also listed as text
  in the top-risks table and the pending-proposals card.

The original interface specification, with the contrast measurements that led to the current tokens, is kept as a
historical record in [`archive/ui-polish-spec.md`](archive/ui-polish-spec.md).
