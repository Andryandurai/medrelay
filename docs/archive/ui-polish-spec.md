> Historical record: the interface specification written before the UI polish of 9 Dec 2026. The current
> accessibility facts and tests are in [`docs/ACCESSIBILITY.md`](../ACCESSIBILITY.md).

# MedRelay UI polish spec

Merged from three read-only critiques (hero moments and motion; visual system; judge demo storytelling) on
9 Dec 2026. Duplicates are merged. Conflicts are resolved in favour of the plan: the calm control room
(plan 8.2), WCAG 2.2 AA, a full reduced-motion fallback, and every number computed by the backend. Anything
risky or bloated is in section 5. Claims were checked against the code and `docs/screenshots/01–08`
(1366x900, light mode).

**Checked before writing (these facts shape the spec)**

- **No arcs on the map in 02.** This is not a bug: 02 is shot right after a reset, when there are 0 approved
  transfers. The 3 moving transfers in 05 come from demo steps 4–5. So the hero map shows no arcs on first
  view. Fix: B1 adds the 3 most urgent *proposed* transfers as grey arcs.
- **Map:** the legend strip is under the map and below the fold (the map ends at about y 888). No A/B/C
  labels on markers.
- **Reduced motion:** `.mr-pulse` has no fill-mode. Under the global 0.01 ms rule the ring falls back to a
  3 px stroke hidden under the marker, so critical facilities are marked by colour only.
- **`<main class="animate-fade-in">`** plays once per shell mount. It is also the only thing that
  accidentally contains Leaflet's z-index 400–1000 panes.
- **Contrast:**
  - `--mr-subtle` `#64748b` is 4.47:1 on the canvas and 4.34:1 on surface-2 (fail).
  - The field border `#cbd5e1` is 1.48:1 on white (fails 1.4.11).
  - White text on the dark-mode critical `#f0526d` is 3.42:1 (fail).
- **Sidebar vs top bar:** the sidebar logo row is `h-14` (divider at 84 px); the top bar is `h-16`
  (border at 92 px).
- **Impact:**
  - Stock-out days are Reactive 635, Max–min 30, MedRelay 12.
  - Bars are `isAnimationActive={false}`.
  - The "simulated" label uses MEDIUM amber, a risk colour.
- **Studio:** at 1366x900 the Approve button is below the fold, under 7 checks.
- **Login:**
  - `max-w-7xl` leaves 43 px canvas gutters.
  - Card order is Admin, Officer, Pharmacist A, Pharmacist B, Warehouse, Auditor.
- **E2E:** the tests in `e2e/tests` depend on names and classes listed in 4.9. Keep them working.
- **Backend facts used in copy:**
  - Sim event types are STOCKOUT, RECEIPT, RECEIPT_SHORT, EXPIRY_WRITEOFF, TRANSFER_ERROR and INFO.
  - The proposal score is VED-weighted shortage covered, plus waste avoided (plus cold-chain evacuation),
    minus trip cost.

## 0. Rules for every implementer

- **Files:** edit only the files your package owns (section 3). If you need something from another package,
  code against section 4. If it is missing there, say so in your handoff; never edit the other package's
  file.
- **Strings:**
  - Only PKG-A edits `src/i18n/en.ts` and `ta.ts`.
  - B, C and D add keys in their own string files: `command/strings.ts`, `studio/i18n.ts`, `sim/i18n.ts`,
    `impact/i18n.ts`, `expiry/i18n.ts`, `admin/i18n.ts`, and the new `components/login/i18n.ts` (which uses
    `addStrings`).
  - To change an existing shared key, register it again with overwrite, or use a new key.
  - Every new key gets EN and TA. List new Tamil strings in your handoff so a Tamil speaker can review them.
- **Numbers:** every visible number is one of these: an API value, a difference or ratio of two API values,
  or a count of API rows. Never decorative or placeholder numbers.
- **Motion:** use only the tokens and utilities in section 2. Every animation needs a reduced-motion final
  frame. Motion never blocks a click.
- **Colour:** follow 2.4. Never use colour as the only cue.
- **Targets:** new primary controls are at least 44 px (`min-h-11`). Dense desktop controls add
  `pointer-coarse:min-h-11`.
- **Quality gate per package:** `npm run typecheck`, `npm test` and `npm run build` in `frontend/`. Update
  the Vitest tests for what you change. Do not break 4.9. Do not edit `e2e/**` or `docs/**`. The lead runs
  E2E and updates CHANGELOG, PROGRESS and DECISIONS from your handoff.
- **Order:** inside each package, items are ordered by impact. If time runs short, cut from the bottom.

## 1. Design intent

1. A calm control room that comes alive only where something is happening: risk pulses, transfers travel,
   and numbers move when the engines run.
2. The first 10 seconds tell the story without a presenter: A, B and C are on the map, critical Facility A
   glows, and the proposed B → A move is drawn.
3. Every demo beat has a payoff: Approve draws the arc, "+1 day" says what changed, and Impact states the
   result in one line.
4. One visual system: one metric scale and neutral chrome. Risk colour is only for risk; brand teal is for
   action and improvement.
5. Honest and inclusive by default: computed numbers only, "simulated" always visible, AA contrast, Tamil as
   a showcase, and the same final frame under reduced motion.

## 2. Global tokens and motion rules (PKG-A implements in `index.css`; everyone uses them)

### 2.1 Colour tokens

| Token | Light | Dark | Reason |
|---|---|---|---|
| `--mr-subtle` | `#5f6e82` (was `#64748b`) | `#8a9ab0` (unchanged) | 4.88:1 on canvas, 4.75:1 on surface-2 |
| `--mr-field-border` → `--color-field` (new) | `#7c8a9e` | `#66768f` | Input and select borders: 3.51:1 light, 3.77:1 dark (1.4.11) |
| `--mr-border` | unchanged | `#27344b` (was `#1f2a3d`) | Dark cards separate from the canvas |
| `--mr-brand-deep` → `--color-brand-deep` (new) | `#0f766e` | `#0b3b37` | Login panel; replaces hex literals |
| `--mr-critical-on` → `--color-critical-on` (new) | `#ffffff` | `#1a0308` | Text on solid critical (bell badge); 5.78:1 dark |
| `--mr-shadow-sm` (dark) | — | `0 1px 2px rgb(0 0 0 / .5), inset 0 1px 0 rgb(255 255 255 / .03)` | Card edge in dark mode |
| `.dark .leaflet-container` background | — | `var(--mr-surface-2)` (was `#1b2333`) | No literals |

**Basemap filter (keep the `.mr-map-tiles` class and the grayscale and invert functions, which E2E checks):**

- Light: `grayscale(1) contrast(.75) brightness(1.12)`.
- Dark: `grayscale(1) invert(1) hue-rotate(180deg) brightness(.7) contrast(.85)`.

### 2.2 Type scale additions (`@theme`)

| Utility | Size / line height | Weight / tracking | Used for |
|---|---|---|---|
| `text-metric-xl` | 2.25rem / 2.5rem | 600 / -0.02em | Impact headline values, Scenario Lab date |
| `text-metric` | 1.75rem / 2.25rem | 600 / -0.02em | KpiCard, SimDateCard, ChangeDigest hero |
| `text-metric-sm` | 1.25rem / 1.75rem | 600 / -0.01em | Medicine detail stat tiles, Scenario 0 cells, digest rows |

Define them with Tailwind v4 sub-properties (`--text-metric--line-height`, `--text-metric--font-weight`,
`--text-metric--letter-spacing`).

**Other fixed sizes:**

- KPI label: `text-[13px] leading-[1.125rem]`.
- Briefing lead: 15px / 24px.
- Login card name: 15px; card description: 13px / 20px.
- Map letters: 700 11px / 18px.

Body text stays 14px, and headings are unchanged. Numbers stay `tabular-nums` (the body default).

### 2.3 Radii and shadows (no new values)

| Element | Radius | Shadow |
|---|---|---|
| Cards, map, section panels | `rounded-xl` 12px | `shadow-card` |
| Dialogs, popovers, toasts, guided-demo panel, palette | `rounded-xl` 12px | `shadow-pop` |
| Controls, inner tiles | `rounded-lg` 8px | — |
| Segmented items | `rounded-md` 6px | — |
| Letter badges (A/B/C, X/Y/Z, VED, map letters) | `rounded` 4px | — |
| Chips, pills, dots | `rounded-full` | — |

Map letters and arc heads get a separation ring: `0 0 0 2px var(--mr-surface)`.

### 2.4 Colour intent

- **Risk colours** (critical, high, medium, low) are only for risk levels and pass/fail safety checks. Never
  use them for decoration, icon tiles or captions, and never for the "simulated" label.
- **One red per KPI row:** only the metric that *is* critical uses tone `critical`, and only when its value is
  above 0.
- **Brand teal** marks actions, selection, improvement and "new": approved and moving arcs, success, Impact
  gains.
- **Neutral** (`bg-surface-2 text-muted`) is the default for icon tiles and all other chrome.
- **Colour is never the only cue:** every coloured state also has an icon, arrow, shape or text.

### 2.5 Motion tokens and durations (these are the only allowed values)

**Easing:**

- `--mr-ease: cubic-bezier(.16,1,.3,1)` (exists) for enter and emphasis motion.
- New `--mr-ease-inout: cubic-bezier(.65,0,.35,1)` for the indeterminate bar.
- `linear` for loops: dash flow, shimmer.
- JS animations use a cubic ease-out, `1-(1-p)^3`.

| Use | Duration / timing | Notes |
|---|---|---|
| Hover, colour, opacity toggles | 150ms ease-out | existing |
| Element enter: fade / slide-up / pop | 200 / 220 / 250ms | existing `animate-*` |
| Page enter | 240ms `--mr-ease` | translateY 6px → 0 |
| Stagger step | 40–50ms per item | total ≤ 480ms |
| Count-up | KPI 800ms; Impact % 900ms; digest 600ms | starts after its entrance delay + 80ms |
| Map marker intro | 360ms. Delays: NONE/LOW 120, MEDIUM 240, HIGH 360, CRITICAL 520ms | once per session |
| Arc draw | 700ms (intro) / 800ms (newly approved) | stagger 120ms, max 4 steps |
| Ripple, ping | 900ms, 2 iterations | `mr-pulse` keyframes |
| Locate ring | 700ms | scale 1.8 → 1 |
| Change flash | 1200ms ease-out | inset 2px ring |
| Approval check | circle 380ms, tick 240ms starting at 300ms; text at 420ms; overlay held 2400ms | |
| Checklist cascade | 200ms per row + 45ms stagger | |
| Chart bars | 700ms ease-out, begin `300 + 90 × index` ms | Recharts |
| Date tick | 260ms | |
| Ambient loops | critical pulse 2s; dash 1.2s linear; indeterminate 1.2s; shimmer 1.4s linear | the only loops allowed |
| Login motif | line 1400ms starting at 200ms; nodes pop at 300 / 700 / 1100ms | once, never loops |
| Guided-demo highlight | 600ms | once per step |
| Palette open | 150ms, opacity + scale .98 → 1 | |

**Rules:**

- Nothing moves for more than 2 s except the four ambient loops.
- The map intro plays at most once per browser session.
- Nothing pans or flies the map: animated view changes cause the `_leaflet_pos` race noted in FitBounds.

### 2.6 Utilities PKG-A adds (the names are fixed; consumers use only these)

**`@theme` animations, with keyframes:**

- `--animate-page-in: mr-page-in 240ms cubic-bezier(.16,1,.3,1) both`. Keyframes: opacity 0 and
  translateY(6px) → 1 and none.
- `--animate-check-in: mr-check-in 200ms cubic-bezier(.16,1,.3,1) both`. Keyframes: opacity 0 and
  translateX(-6px) → none.
- `--animate-tick: mr-tick 260ms cubic-bezier(.16,1,.3,1) both`. Keyframes: opacity 0 and translateY(-35%)
  → none.
- `--animate-arrive: mr-arrive 1200ms ease-out both`. Keyframes: background-color `var(--mr-brand-soft)` →
  `var(--mr-surface)`.

**Classes:**

- **`.mr-stagger > *`:** `mr-fade-in 260ms var(--mr-ease) both`. Delays by child: 2nd 40ms, 3rd 80ms, 4th
  120ms, 5th 160ms, 6th and later (`:nth-child(n+6)`) 200ms.
- **`.mr-flash`:** `animation: mr-flash 1200ms ease-out`. Keyframes: `box-shadow: inset 0 0 0 2px
  var(--flash)` → transparent. Consumers set `--flash`.
- **`.mr-draw`:** for SVG strokes with `pathLength="1"`.
  `stroke-dasharray: 1; stroke-dashoffset: 1; animation: mr-draw var(--mr-draw-dur, 400ms) var(--mr-ease)
  var(--mr-draw-delay, 0ms) both`. Keyframes: `@keyframes mr-draw { to { stroke-dashoffset: 0 } }`.
- **`.mr-skeleton`:**
  - Background: `linear-gradient(90deg, var(--mr-surface-2) 0%, color-mix(in srgb, var(--mr-surface-2),
    var(--mr-surface) 60%) 50%, var(--mr-surface-2) 100%)`, with `background-size: 200% 100%`.
  - Animation: `mr-shimmer 1.4s linear infinite`; keyframes move `background-position` from `150% 0` to
    `-50% 0`.
  - Dark: the middle stop is `color-mix(in srgb, var(--mr-surface-2), white 5%)`.
- **`.mr-indeterminate`:** `width: 30%; height: 100%; background: var(--mr-brand); animation:
  mr-indeterminate 1.2s var(--mr-ease-inout) infinite`. Keyframes: translateX(-100%) → translateX(340%).
- **`[data-tour-active]`:** `outline: 2px solid var(--mr-brand); outline-offset: 4px; border-radius: 12px;
  animation: mr-tour-in 600ms var(--mr-ease) both`. Keyframes: from outline-offset 14px and outline-color
  transparent.
- **Map classes:** `.mr-map-letter`, `.mr-arc-chevron`, `.mr-arc-chevron--proposed`, `.mr-arc-head`,
  `.mr-land`, `.mr-ping--{LEVEL}`, `.mr-locate`, `.mr-marker--intro`, `.mr-in-{LEVEL}`, `.mr-dim`,
  `.mr-arc--dim`. Exact values are in A2 and A3.
- **View Transitions** (harmless if unused):
  - `::view-transition-group(*) { animation-duration: 320ms; animation-timing-function:
    cubic-bezier(.16,1,.3,1) }`
  - `::view-transition-old(root), ::view-transition-new(root) { animation-duration: 160ms }`

### 2.7 Reduced motion (keep the global rule and add this block)

```css
@media (prefers-reduced-motion: reduce) {
  .mr-pulse { animation: none; stroke-width: 7px; stroke-opacity: .35; } /* static critical halo */
  .mr-land, .mr-ping { animation: none; stroke-width: 4px; stroke-opacity: .6; }
  .mr-marker--intro, .mr-locate { animation: none; transform: none; opacity: 1; }
  .mr-arc--animated { animation: none; }
  .mr-indeterminate { animation: none; width: 100%; opacity: .4; }
  .mr-skeleton, .mr-stagger > *, [data-tour-active] { animation: none; }
  .mr-draw { animation: none; stroke-dashoffset: 0; }
  .mr-flash { animation: none; box-shadow: inset 0 0 0 2px var(--flash); } /* JS removes it after 1200ms */
}
```

**JS:**

- Every rAF or timer animation reads `prefersReducedMotion()` once at start and renders the final frame:
  DrawnArc, the intro phases, useCountUp and the Recharts flags.
- `scrollIntoView` uses `behavior: 'auto'` under reduced motion.

## 3. Work packages

Effort: S ≤ 45 min · M 1–2 h · L 3 h+. Impact is on a 1–5 scale.

---

### PKG-A — Shell, tokens and shared components

**Owns:**

- `frontend/src/index.css`, `src/main.tsx`
- `src/components/ui/**`, `src/components/layout/**`
- `src/components/*.tsx`, including NetworkMap, KpiCard, WhyPanel, ConstraintChecklist, EntityName,
  MedicineName, FacilityName, DataTable, SectionCard, PageHeader and RiskChip, plus their `*.test.*`
- `src/app/**`, `src/i18n/**`, `src/api/**`, `src/lib/**`
- `src/stores/**`: existing stores plus the new `tour.ts`
- New `src/components/tour/**`
- `package.json` (no package is planned)

**Ships first:** A1 within about 45 min. B, C and D code against the section 4 names from the start.

#### A1 · Tokens, utilities and reduced-motion parity — impact 5 · S

- **Why:** everything else uses these names. The missing critical halo under reduced motion is an AA and
  plan regression. Three AA contrast failures are measured.
- **Spec:**
  - Implement 2.1–2.7 in `index.css`.
  - `input.tsx` and `select.tsx`: change `border-line-strong` to `border-field` (focus styles unchanged).
  - `layout/AlertsBell.tsx` badge: change `text-white` to `text-critical-on`.
  - `main.tsx`: `import '@fontsource/noto-sans-tamil/700.css'` (the file exists in node_modules), so Tamil
    bold is real, not faux bold.
- **Files:** `index.css`, `components/ui/input.tsx`, `components/ui/select.tsx`, `components/layout/AlertsBell.tsx`, `main.tsx`.
- **Accept:**
  - In DevTools, Rendering → "prefers-reduced-motion: reduce": critical facilities show a soft static ring,
    and no element is left at opacity 0.
  - Subtle text on the canvas measures at least 4.5:1.
  - Inputs show a visible grey border.
  - The dark-mode bell badge uses dark text.
  - Tamil bold renders with true weight.

#### A2 · NetworkMap: a self-explaining hero — impact 5 · M

- **Why:** judges see coloured dots with no key and cannot find Facility A. Arc direction is lost in
  screenshots and under reduced motion. Leaflet's z-index is contained only by accident.
- **Spec (`NetworkMap.tsx`):**
  1. **Containment:** add `isolate` to the wrapper div.
  2. **Overlay slot:** new prop `children?: ReactNode`, rendered inside the wrapper after `<MapContainer>`.
     Consumers position it absolutely at `z-[1000]`.
  3. **Letter badges:** for each facility with `label`, render a non-interactive react-leaflet `<Marker>`:
     - `position={[lat, lon]} interactive={false} keyboard={false}`
     - `icon={divIcon({ className: 'mr-map-letter', html: escapeHtml(label), iconSize: [18, 18], iconAnchor: [-8, 9] })}`
     - It sits just right of the dot.
     - CSS: `.mr-map-letter { background: var(--mr-brand); color: var(--mr-brand-fg); border-radius: 4px;
       font: 700 11px/18px var(--font-sans); text-align: center; box-shadow: 0 0 0 2px var(--mr-surface) }`.
       This matches the facility LabelBadge used in tables.
     - **Never** give these elements the `mr-marker` class (E2E counts `path.mr-marker`).
  4. **Size hierarchy:** CRITICAL radius 10, others 8, WAREHOUSE 11. The pulse ring radius equals the marker
     radius.
  5. **Direction chevrons:**
     - Export `bezierPoint(from, to, t, bend = .22)` next to `bezierArc`, using the same maths.
     - Inside the map (a child component with `useMap()`), add for each arc a non-interactive Marker at
       `t = .55`.
     - Icon: `divIcon({ className: status === 'PROPOSED' ? 'mr-arc-chevron mr-arc-chevron--proposed' :
       'mr-arc-chevron', html: <svg width=12 height=12 viewBox="0 0 12 12" style="transform:rotate(${deg}deg)">
       <path d="M3 2 L9 6 L3 10" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"
       stroke-linejoin="round"/></svg>, iconSize: [12, 12], iconAnchor: [6, 6] })`.
     - `deg` is the atan2 (in degrees) of `map.project(bezierPoint(.6), 0) − map.project(bezierPoint(.5),
       0)`. This is zoom-invariant.
     - CSS: `.mr-arc-chevron { color: var(--mr-brand) } .mr-arc-chevron--proposed { color: var(--mr-subtle) }
       .mr-arc-chevron svg { display: block }`.
  6. **PROPOSED arcs:** weight 2, dash `4 6`, existing `.mr-arc--PROPOSED` colour, and **no**
     `mr-arc--animated`. Flowing dashes now mean "moving".
  7. **Screen-reader summary:** localise it via `t()` (new `map.*` keys) and include the labelled
     facilities, for example "Facility A: Jasmine Hill District HQ Hospital, critical", plus counts of
     moving and proposed arcs.
- **Files:** `components/NetworkMap.tsx`, `index.css`, `i18n/en.ts`, `i18n/ta.ts`.
- **Accept:**
  - On the Command Centre, A, B and C squares sit right of their dots.
  - The tiles are clearly quieter than the markers.
  - A grey chevron points B → A on the proposed arc.
  - `document.querySelectorAll('path.mr-marker').length` equals the facility count.
  - When scrolling, the map never paints over the sticky top bar or a drawer.

#### A3 · NetworkMap: motion that means something — impact 5 · M

- **Why:** the hero appears all at once, and approving swaps a grey arc for a teal one instantly and unseen.
  Demo step 4 promises "the arc animates on the map".
- **Spec (`NetworkMap.tsx`):**
  - **New props:** `intro?: boolean`, `arcsReady?: boolean` (default true), `memoryKey?: 'command' |
    'studio'`, `pings?: { id: number; level: Level }[]`, `focusId?: number | null`.
  - **`MapArc` gains** `caption?: string`.
  - **(a) Intro choreography.** It plays only when `intro && !prefersReducedMotion() &&
    !sessionStorage['mr-pulse-intro']`; otherwise the phase starts at `'live'`. Phases: `'markers' → 'arcs'
    → 'live'`.
    - `'markers'` (0–900ms): markers get the class `mr-marker--intro mr-in-${worst_level ?? 'NONE'}`.
      - `.mr-marker--intro { transform-box: fill-box; transform-origin: center; animation: mr-marker-in
        360ms var(--mr-ease) both }`.
      - Delays from 2.5, so CRITICAL lands last.
      - `@keyframes mr-marker-in { 0% { opacity: 0; transform: scale(.2) } 70% { opacity: 1; transform:
        scale(1.18) } 100% { opacity: 1; transform: scale(1) } }`.
    - `'arcs'` starts at max(900ms, the moment `arcsReady` turns true), capped at 1500ms. Each arc renders as
      `DrawnArc`, delayed `120ms × min(index, 4)`.
    - `'live'` starts at `arcsStart + 700 + 120 × (n − 1)`, capped at `arcsStart + 1100`. Only now render
      the `.mr-pulse` rings, so the pulse and the dash flow begin together. Then set
      `sessionStorage['mr-pulse-intro'] = '1'`. Total ≤ 2 s.
    - Apply the intro classes only while `phase !== 'live'`. Marker keys include the selected state, so they
      remount on click and must not replay.
  - **(b) `DrawnArc({ arc, delayMs, durationMs })`:**
    - `pts = bezierArc(...)`; a rAF loop with `eased = 1 − (1 − p)^3` and `n = 2 + round(eased ×
      (pts.length − 2))`.
    - While drawing, render `<Polyline positions={pts.slice(0, n)}>` with the arc's colour class and no dash,
      plus a head `<CircleMarker center={pts[n − 1]} radius={4} className="mr-arc-head" interactive={false}/>`.
    - CSS: `.mr-arc-head { fill: var(--mr-brand); fill-opacity: 1; stroke: var(--mr-surface); stroke-width:
      2 }`. A PROPOSED head uses `var(--mr-subtle)`.
    - When finished, render the normal arc.
  - **(c) Arc memory (approve → arc).**
    - Add a module-level `const arcMemory = new Map<string, Map<string | number, string>>()`, keyed by
      `memoryKey`. It survives route changes.
    - Once `arcsReady`, an arc draws in (800ms) when either:
      1. the remembered status was `PROPOSED` and the current status is APPROVED, DISPATCHED or IN_TRANSIT;
         or
      2. `memoryKey === 'command'`, the memory exists, the id is unseen, and the status is moving.
    - Then store the current statuses. The first settled load per key only records; the intro covers it.
    - After the draw, show a landing ripple at `arc.to`: a CircleMarker with radius 9, `className="mr-land"`
      (`fill: none; stroke: var(--mr-brand); stroke-width: 2; animation: mr-pulse 900ms var(--mr-ease) 2`),
      unmounted after 2000ms.
    - If the landed arc has a `caption`, show a chip in the wrapper:
      - Classes: `absolute top-3 left-1/2 -translate-x-1/2 z-[1000] inline-flex items-center gap-1.5
        rounded-full border border-brand/40 bg-surface/95 px-3 py-1.5 text-xs font-semibold text-brand-ink
        shadow-pop animate-slide-up`.
      - Content: lucide `Truck` (size-3.5) + caption; `role="status"`.
      - Hide it after 5000ms. If several arcs land together, show the first caption.
  - **(d) Pings:** render one CircleMarker per ping with radius 12, non-interactive, `className="mr-ping
    mr-ping--${level}"`. Style: `fill: none; stroke: var(--mr-{level}); stroke-width: 2; animation: mr-pulse
    900ms var(--mr-ease) 2`. The consumer clears them.
  - **(e) Focus:** when `focusId != null`:
    - Toggle classes through layer refs (`layer.getElement()?.classList.toggle(...)`), because react-leaflet
      applies `className` only at creation.
    - Every other marker gets `mr-dim` (`.mr-marker.mr-dim { fill-opacity: .3; stroke-opacity: .5 }`).
    - Arcs not touching the focus get `mr-arc--dim` (`stroke-opacity: .2`).
    - Add a locate ring: CircleMarker radius 16, `key={focusId}`, `className="mr-locate"` (`fill: none;
      stroke: var(--mr-brand); stroke-width: 2.5; transform-box: fill-box; transform-origin: center;
      animation: mr-locate 700ms var(--mr-ease) both`, from opacity 0 and scale(1.8) to 1 and 1).
    - Never pan or zoom.
  - **New test `NetworkMap.test.tsx`:**
    - With `matchMedia('(prefers-reduced-motion: reduce)')` mocked true: arcs render with their full
      positions, no `.mr-arc-head` exists, and the CRITICAL halo element is present.
    - With the session flag set: no intro classes.
- **Files:** `components/NetworkMap.tsx`, `components/NetworkMap.test.tsx` (new), `index.css`.
- **Accept:**
  - First visit after login: markers land by risk (critical last), the grey B → A arc draws, then the
    critical pulse starts, all within 2 s.
  - Reloading in the same tab plays no intro.
  - Approve B → A in the Studio, then open the Command Centre: the arc redraws in teal, a ripple appears at
    A, and the caption reads "New transfer: B → A · 16 capsules".
  - With reduced motion, the final frame is identical and nothing moves.

#### A4 · Guided demo (judge tour), in-house, no package — impact 5 · M–L

- **Why:** plan 8.4 promises a restartable 8-step tour. A judge without a presenter does not know where the
  story starts.
- **Spec:**
  - **Store `stores/tour.ts`:** zustand, persisted to sessionStorage under `mr-tour`, so a reload resumes.
    Shape: `{ active, step, start(), stop(), next(), prev() }`. It **never auto-starts**.
  - **Components:** `components/tour/steps.ts` and `components/tour/GuidedDemo.tsx`, mounted once in
    AppShell. Strings go under `tour.*` in `en.ts` and `ta.ts`.
  - **Context:** resolved on start with `queryClient.fetchQuery` and the existing `qk` keys:
    - A = `facilities.find(label === 'A')`; X = `medicines.find(label === 'X')`.
    - `pBA` = proposals with status `PROPOSED,APPROVED,DISPATCHED,IN_TRANSIT,RECEIVED`, filtered to medicine
      X, from B, to A.
    - If something is missing, that step opens its page without a target.
  - **Steps** (route · `data-tour` target · EN title / body; no numbers in the copy):

    | # | Route | Target | EN title | EN body |
    |---|---|---|---|---|
    | 1 | `/` | `scenario0` (fallback `kpis`) | Your example, live | This district starts from the challenge's own table: Facilities A, B, C and Medicines X, Y, Z. Every number is computed by the engines from simulated data. |
    | 2 | `/` | `network-pulse` | Network Pulse | Each dot is a facility in its worst risk colour; A, B and C are labelled. Rings pulse where a medicine will run out soon. Grey arcs are proposed transfers; teal arcs are moving. |
    | 3 | `/medicine/{A}/{X}` | `forecast` | Facility A × Medicine X | The band is the forecast range (P10–P90). The red line is the most likely stock-out day; the shaded gap is how long the shelf stays empty before the next delivery. |
    | 4 | same | `why` | Why, in plain language | Drivers first, then the reasoning. "Show facts" reveals the exact numbers the text was written from. Try "தமிழில் படிக்க". |
    | 5 | `/redistribution?proposal={pBA}&status=all` | `checks` | A safe transfer, checked | The optimiser proposes moving Facility B's surplus to Facility A. Every rule is re-checked live: donor safety stock, shelf life on arrival, cold chain, distance. |
    | 6 | same | `approve` | A person decides | Engines only propose. Approve it here: the arc on the map turns teal and the transfer note downloads. |
    | 7 | `/transfers` | `transfers-board` | The relay | Facility B dispatches and Facility A confirms receipt. Each card shows who acts next, and every step is written to the audit log. |
    | 8 | `/time-machine` | `clock` | Fast-forward | Press +7 days and read "What changed". Then switch on Fever outbreak and watch the engines react. |

    The last step's primary button is "See the impact": it navigates to `/impact` and calls `stop()`.
  - **Runner, on each step change:**
    1. `navigate(route)` if the location differs.
    2. Wait for `[data-tour="<id>"]` with a MutationObserver (4000ms timeout). On timeout, show the panel
       with no highlight.
    3. `el.scrollIntoView({ block: 'center', behavior: reduced ? 'auto' : 'smooth' })`.
    4. Set the attribute `data-tour-active` on the target and remove it from the previous one. Use an
       attribute, not a class, because React does not overwrite it.
    - There is no overlay and nothing blocks the page, so judges can press the real Approve button.
  - **Panel:**
    - Position: `fixed bottom-4 z-[45]` (above the top bar and sidebar, below dialogs at z-50 and toasts at
      z-60). Left offset: `left-4` on mobile, `lg:left-[5.5rem]` or `lg:left-[16rem]` from
      `useUi().sidebarCollapsed`. Width `w-[min(24rem,calc(100vw-2rem))]`.
    - Box: `rounded-xl border border-line-strong bg-surface p-4 shadow-pop animate-slide-up`.
    - Content:
      - An eyebrow: "Guided demo · {{n}} of 8", `text-xs font-semibold uppercase tracking-wider
        text-subtle`.
      - 8 progress dots, `size-1.5 rounded-full`: done `bg-brand`; current `bg-brand ring-2 ring-brand/30`;
        to-do `bg-line-strong`.
      - An `h2` title, `text-base font-semibold`, `tabIndex={-1}`, focused on every step.
      - The body: `text-sm leading-6 text-muted`.
      - Footer: ghost "Back" (disabled on step 1), primary "Next" (or "See the impact" on step 8), and a
        close X (`size-11`, `aria-label` "End guided demo").
    - A11y: `role="dialog" aria-modal="false" aria-labelledby`. Esc (with focus in the panel) ends the
      tour, and focus returns to the help button.
  - **Entry points:**
    - A TopBar help button (lucide `CircleHelp`, `size-11`, `aria-label` "Help") opens a Popover with "Take
      the guided demo (3 min)" and "Search and jump · Ctrl K".
    - The Login judge panel (D2), Impact's "Replay the guided demo" (D1) and a palette action (A9).
- **Files:** `stores/tour.ts`, `components/tour/*` (new), `components/layout/AppShell.tsx`, `components/layout/TopBar.tsx`, `index.css`, `i18n/en.ts`, `i18n/ta.ts`.
- **Accept:**
  - From Help, Next walks all 8 steps across 5 pages. Each target is centred with a teal outline.
  - Back works, Esc ends the tour, and a reload mid-tour resumes at the same step.
  - When inactive, nothing renders and no data-tour attribute is highlighted.
  - No console errors.
  - With reduced motion: no smooth scroll and no outline animation.

#### A5 · KpiCard v2: aligned, neutral, remembered, with change flash and delta — impact 4 · S

- **Why:** labels wrap unevenly, so values sit at different baselines. Icons use 4 tints. Every revisit
  recounts from 0. After "+1 day" nothing says which KPI moved.
- **Spec (`KpiCard.tsx`):**
  - **Layout:**
    - Card: `flex flex-col min-h-[8.75rem]`.
    - Label: `text-[13px] leading-[1.125rem] font-medium text-muted line-clamp-2 min-h-[2.25rem]`.
    - Icon tile: `size-8 rounded-lg`, icon `size-4.5`.
    - Value: `text-metric`.
    - Hint: `mt-auto pt-1 text-xs text-subtle line-clamp-2`.
    - With `to`: an `ArrowUpRight` (size-4, `text-subtle`) beside the label that turns `text-brand-ink` on
      group hover.
  - **Tone:** add `'neutral'` (`bg-surface-2 text-muted`) and make it the **default**.
  - **`useCountUp(target, durationMs = 800, delayMs = 0)`:** positional, so existing callers keep working.
  - **New props:**
    - `memoryKey?: string`: a module-level `Map<string, number>` named `lastShown`. The count starts from
      `lastShown.get(key) ?? 0`, and the map is written when the count finishes. So the first visit counts up
      from 0, and later visits render the final value without motion unless the API value changed.
    - `enterDelayMs?: number`: applies `animate-slide-up` with that `animationDelay`; the count-up delay is
      `enterDelayMs + 80`.
    - `trend?: 'risk' | 'neutral'`: enables the flash and the delta.
  - **Flash:** when the value changes after its first settled value, add `mr-flash` for 1200ms and set
    `--flash`:
    - Risk KPI rose: `var(--mr-critical)`.
    - Risk KPI fell: `var(--mr-low)`.
    - Neutral KPI: `var(--mr-brand)`.
  - **Delta:** export `useDelta(value)` and `Delta({ delta, trend, showText? })`, ported from
    `sim/RiskCounter.tsx` (D deletes its copy).
    - Rendered inline after the value, `ml-2 text-sm font-semibold`: ArrowUp or ArrowDown (size-3.5) +
      `|n|`.
    - Colours: risk up `text-critical-fg`; risk down `text-low-fg`; neutral `text-muted`.
    - Screen-reader text and the optional visible text use new keys:
      - `kpi.deltaUp`: 'up {{n}} since the last change' / 'கடைசி மாற்றத்திலிருந்து {{n}} உயர்வு'
      - `kpi.deltaDown`: 'down {{n}} since the last change' / 'கடைசி மாற்றத்திலிருந்து {{n}} குறைவு'
      - `kpi.sinceLast`: 'since last change' / 'கடைசி மாற்றத்திலிருந்து'
- **Files:** `components/KpiCard.tsx`, `i18n/en.ts`, `i18n/ta.ts`.
- **Accept:**
  - Values in a row share one baseline.
  - A revisit renders instantly.
  - After "+1 day", changed cards flash once and show ↑/↓ n. Every value still equals the API value.

#### A6 · WhyPanel: a fact grid and "Read in Tamil" — impact 4 · S

- **Why:** 7 of 9 driver chips are orange, including neutral facts. Colour is the only cue. The Tamil
  explanations, a differentiator, sit behind a one-letter toggle.
- **Spec (`WhyPanel.tsx`):**
  - **Drivers:** keep `<ul aria-label={t('why.drivers')}>` with one `<li>` per driver (E2E needs at least 3
    `li`) but lay them out as a grid.
    - `ul`: `grid grid-cols-2 gap-x-4 gap-y-3 rounded-lg border border-line p-3`.
    - `li`: label `text-xs leading-4 text-muted`, then value `mt-0.5 flex items-center gap-1 text-base
      font-semibold tabular-nums text-ink`.
    - Icon by tone: risk → `TrendingUp` (size-3.5, `text-high-fg`) + sr-only `why.raises`; good →
      `ShieldCheck` (size-3.5, `text-low-fg`) + sr-only `why.lowers`; neutral → no icon.
    - Sort order: risk, good, neutral (stable). With an odd count, the last `li` gets `col-span-2`.
    - Body paragraphs: `max-w-prose`.
  - **Method badge copy:**
    - `why.template`: 'TEMPLATE' → 'From facts' (TA 'தரவுகளிலிருந்து').
    - `why.llm`: 'LLM' → 'AI-phrased · numbers checked'.
    - Keep the `methodHint` tooltip and the badge style.
  - **Read in Tamil:**
    - A ghost button in the header: lucide `Languages`, `min-h-11 px-2 text-sm text-brand-ink`.
    - Label: 'தமிழில் படிக்க' when the UI is EN; the `why.readInEn` TA value 'ஆங்கிலத்தில் படிக்க' when the
      UI is TA. These labels must not contain the words "English" or "தமிழ்" (see 4.9).
    - It sets a local `langOverride` and calls `useExplanation(type, id, langOverride)`.
    - The text container gets `lang={override ?? ui}`, plus `leading-[1.7]` for `ta`. Show the existing
      skeleton while loading.
  - Action links and the facts toggle get `pointer-coarse:min-h-11`.
- **Strings:**
  - `why.raises`: 'raises risk' / 'அபாயத்தை உயர்த்துகிறது'
  - `why.lowers`: 'lowers risk' / 'அபாயத்தைக் குறைக்கிறது'
  - `why.readIn`: 'தமிழில் படிக்க' (in both languages)
  - `why.readInEn`: 'Read in English' / 'ஆங்கிலத்தில் படிக்க'
- **Files:** `components/WhyPanel.tsx`, `components/WhyPanel.test.ts`, `i18n/en.ts`, `i18n/ta.ts`.
- **Accept:**
  - A × X shows a two-column fact grid, with ↑ on risk facts.
  - "தமிழில் படிக்க" switches only this panel to Tamil.
  - The 'Drivers' list has at least 3 items.

#### A7 · ConstraintChecklist: verdict banner, quiet rows, cascade — impact 4 · S

- **Why:** "All checks passed" is a 13px line, while each of the 7 passed checks sits in a grey slab. The
  moment the engine verifies each check has no emphasis.
- **Spec (`ConstraintChecklist.tsx`; new optional props, and the defaults keep today's behaviour):**
  `verdict?: boolean`, `checking?: boolean`, `cascadeKey?: string`.
  - **`verdict`:** render a banner as the first element.
    - Pass: `flex items-center gap-3 rounded-lg bg-low-soft px-3 py-2.5 ring-1 ring-inset ring-low/30`;
      `ShieldCheck` (size-6, `text-low-fg`); title `text-sm font-semibold text-low-fg` = `checks.verdictPass
      {total}`; sub `text-xs text-muted` = `checks.verdictSub`.
    - Fail: `bg-critical-soft ring-critical/30`, `ShieldX` in `text-critical-fg`, `checks.verdictFail
      {failed, total}` and `checks.verdictFailSub`.
    - `checking`: `bg-surface-2`, `Spinner` 16, the existing checking text in `text-muted`. No colour flash.
    - The banner carries `aria-live="polite"`. When `verdict` is on, hide the small summary line.
    - Re-key the banner on the pass/fail state with `animate-fade-in`.
  - **Rows:**
    - Passed rows lose their fill: `ul.divide-y.divide-line`, `li` `py-2.5 px-1`.
    - Failed rows keep `bg-critical-soft rounded-lg px-2.5`, so a failure is the only filled row.
  - **Cascade:**
    - `<ul key={cascadeKey}>`. Each `li` gets `animate-check-in` with `animationDelay: i*45ms`; each icon
      gets `animate-pop` with delay `i*45 + 80ms`.
    - The banner fades in at `n*45 + 120ms`.
    - The same key does not replay (live quantity re-checks keep it).
  - Keep the `section` `aria-label` = title ("Constraint checks", E2E).
- **Strings (`checks.*`):**
  - `verdictPass`: 'All {{total}} checks passed' / 'அனைத்து {{total}} சோதனைகளும் வெற்றி'
  - `verdictFail`: '{{failed}} of {{total}} checks failed' / '{{total}} இல் {{failed}} சோதனைகள் தோல்வி'
  - `verdictSub`: 'Re-checked live against current stock' / 'தற்போதைய இருப்புடன் நேரடியாக மீண்டும் சரிபார்க்கப்பட்டது'
  - `verdictFailSub`: 'Change the quantity or reject the proposal' / 'அளவை மாற்றுங்கள் அல்லது முன்மொழிவை நிராகரியுங்கள்'
- **Files:** `components/ConstraintChecklist.tsx`, `components/RiskChip.test.tsx`, `i18n/en.ts`, `i18n/ta.ts`.
- **Accept:**
  - With `verdict`, the Studio shows "All 7 checks passed" in a banner.
  - Selecting another proposal cascades the rows in ≤ 450ms.
  - Editing the quantity shows the neutral "checking" banner without a replay.

#### A8 · Shell: page transitions, engines-running bar, aligned chrome, clear identity — impact 4 · S

- **Why:**
  - Page changes are abrupt.
  - '+1 day' runs the engines for about 5 s behind a button spinner.
  - There is an 8px border step between the sidebar and the top bar.
  - The top bar shows the raw enum 'ADMIN'.
  - The 'த' toggle is not recognisable.
- **Spec:**
  - **AppShell (needs A2's `isolate`):** remove `animate-fade-in` from `<main>` and wrap `<Outlet/>` in
    `<div key={loc.pathname} className="animate-page-in">`. Key on the pathname only, so `?proposal=`
    changes do not re-animate.
  - **Engines-running bar:**
    - In `api/hooks.ts`, add mutation keys: `useSimAdvance` `['sim','advance']`, `useSimScenario`
      `['sim','scenario']`, `useSimReset` `['sim','reset']`, `useRecompute` `['engine','recompute']`. Do not
      key `useRunImpact`.
    - In TopBar: `running = useIsMutating({ predicate: m => ['sim','engine'].includes(String(m.options.mutationKey?.[0])) }) > 0`.
    - Render it inside the sticky header: `<div role="progressbar" aria-label={t('topbar.enginesRunning')}
      className="absolute inset-x-0 -bottom-px h-0.5 overflow-hidden"><div className="mr-indeterminate"/></div>`.
      This is indeterminate, so it has no `aria-valuenow`.
    - String: EN 'Engines running' / TA 'இயந்திரங்கள் இயங்குகின்றன'.
  - **SimDateChip:**
    - Prefix the date with `<span className="text-[11px] font-semibold uppercase tracking-wider
      text-subtle">Sim</span>` (TA 'உருவக').
    - Wrap the date in `<span key={date} className="inline-block animate-tick">`.
    - `title`: 'Simulated date. Open the time machine'.
    - The '+1 day' button keeps its visible text **and** its accessible name exactly '+1 day' (E2E, and
      label-in-name). Only add `title="Advance the simulation by 1 day"`.
  - **Sidebar:**
    - Logo row `h-14` → `h-16`, so it lines up with the top-bar border at 92px.
    - Active NavLink: `relative before:absolute before:-left-2 before:inset-y-2 before:w-[3px]
      before:rounded-r-full before:bg-brand`.
    - Icons: active `text-brand`; inactive `text-subtle group-hover:text-ink`.
    - Groups: `mb-4`; group labels `pb-1.5`.
  - **TopBar user:**
    - The second line shows `user.title`, plus `' · ' + facility_label` when present, instead of
      `user.role`.
    - Add a `ChevronDown` (size-4, `text-subtle`) after the name.
    - The account button's name must still start with 'Account menu' (E2E).
  - **UserMenu:**
    - Heading: 'Switch demo role'.
    - Each row's accessible name must still **start** with the short label (Admin, Officer, Pharmacist A…;
      E2E quickSwitch).
    - Under the name, add the role verb from `demoRoleVerb(acc)` in `text-xs text-muted`.
    - After a switch (it still navigates to `/`): `toast.success('Now viewing as {{name}}', account.description)`
      (TA 'இப்போது {{name}} ஆகப் பார்க்கிறீர்கள்'), and the avatar gets `ring-2 ring-brand animate-pop` for
      1200ms.
  - **`stores/auth.ts`:** export `demoRoleVerb(acc)`:
    - ADMIN 'Start here'
    - OFFICER 'Approves transfers'
    - pharmacist whose email matches `/pharmacist[._-]?b/i` → 'Dispatches'
    - pharmacist matching `/pharmacist[._-]?a/i` → 'Receives'
    - WAREHOUSE 'Purchase orders'
    - AUDITOR 'Read-only · audit log'
    - Each verb has a TA translation.
  - **LanguageSwitch:**
    - In `i18n/index.ts` LANGS, the Tamil `short` becomes 'தமிழ்', with `min-w-14 text-[13px]`.
    - Buttons: `min-h-10 min-w-10`.
    - Keep the aria-labels 'English' and 'தமிழ்'.
  - **Help button:** A4's help button goes left of the language switch.
  - **`button.tsx`:** size `sm` gets `pointer-coarse:min-h-11`.
- **Files:** `components/layout/AppShell.tsx`, `TopBar.tsx`, `Sidebar.tsx`, `UserMenu.tsx`, `api/hooks.ts`, `stores/auth.ts`, `components/ui/button.tsx`, `i18n/index.ts`, `en.ts`, `ta.ts`.
- **Accept:**
  - Navigation fades content in over 240ms while the shell stays still.
  - '+7 days' shows a thin moving bar under the top bar until the engines finish.
  - The sidebar divider and top-bar border form one line.
  - The top bar reads "Dr. Kavya Raman / District Drug Officer".
  - E2E `quickSwitch` still works.

#### A9 · Ctrl+K command palette — impact 3 · M

- **Why:** plan 8.4 promises it. It is a fast way back to "Facility A × Medicine X".
- **Spec:**
  - **Mounting:** `components/layout/CommandPalette.tsx`, mounted in AppShell.
  - **Opening:**
    - Ctrl+K / Cmd+K (with `preventDefault`; ignored while another dialog is open).
    - A TopBar trigger: `min-h-11 w-56 rounded-lg border border-line bg-surface-2 px-3 text-sm text-muted`,
      with a `Search` icon, 'Jump to…' and `<kbd>Ctrl K</kbd>` (`rounded border border-line-strong px-1.5
      text-[11px] font-semibold`).
    - Below `md`, the trigger is an icon-only `size-11` button with an aria-label.
  - **Panel:**
    - Uses the existing Dialog (portal, focus trap, Esc), at top 12vh, width `min(640px, 92vw)`.
    - Input: `h-12 text-base`, placeholder 'Search pages, facilities, medicines or actions'.
    - List: `max-h-[60vh] overflow-auto`. Group headings: `text-[11px] uppercase tracking-wider text-subtle`.
  - **Sources** (cached hooks only, filtered by permission):
    - Pages, from `app/nav.ts`.
    - Scenario 0 pairs: each labelled facility × labelled medicine → `/medicine/f/m`, titled "Facility A ×
      Medicine X".
    - Facilities → `/facilities/{id}`, with the type and a `RiskChip` (sm).
    - Medicines → `/availability?medicine={id}`, subtitled 'Find stock'.
    - Actions: 'Take the guided demo', 'Open time machine', 'Switch language: தமிழ் / English', 'Dark mode /
      Light mode'. Mutations stay out of the palette.
  - **Matching:**
    - Lowercase and NFKD-normalise. Every query token must be a prefix of a word in the label plus keywords.
    - Keywords include the English label in Tamil UI, codes, and the A/B/C and X/Y/Z labels, so 'a x' finds
      Facility A × Medicine X.
    - Rank: exact prefix > word prefix > contains. At most 8 per group and 30 in total.
    - An empty query shows the last 5 picks (localStorage `mr-palette-recent`).
  - **A11y:**
    - The input has `role="combobox"` with `aria-expanded`, `aria-controls` and `aria-activedescendant`; the
      list is `role="listbox"`.
    - Options: `role="option"` with `aria-selected`, `min-h-11`; the active option is `bg-brand-soft
      text-brand-ink`.
    - Keys: ↑/↓ wrap, Home/End, Enter runs.
- **Files:** `components/layout/CommandPalette.tsx` (new), `AppShell.tsx`, `TopBar.tsx`, `i18n/en.ts`, `i18n/ta.ts`.
- **Accept:**
  - Ctrl+K anywhere, type "a x", Enter: Medicine detail A × X opens.
  - Esc closes it and returns focus.
  - It works in Tamil.

#### A10 · Toast: two actions and 44px targets — impact 3 · S

- **Spec (`toast.tsx`):**
  - Add `actions?: { label; onClick }[]` (max 2) and keep `action`.
  - Action buttons: `min-h-11 px-3 rounded-lg font-semibold text-brand-ink hover:bg-surface-2`.
  - Dismiss: `size-11`; the `aria-label` stays 'Dismiss' (E2E).
  - Pause auto-dismiss while the toast is hovered or has focus inside (WCAG 2.2.1).
- **Files:** `components/ui/toast.tsx`.
- **Accept:**
  - A toast with two actions shows both.
  - Hovering keeps it open.

#### A11 · Skeleton shimmer and map loading state — impact 2 · S

- **Spec:**
  - `Skeleton` uses `mr-skeleton rounded-md` instead of `animate-pulse bg-surface-2`.
  - New export `MapLoading({ height, label })` in `skeleton.tsx`: `<div role="status" className="mr-skeleton
    flex flex-col items-center justify-center gap-2" style={{height}}>` containing a `MapPinned` icon
    (`size-6 text-subtle`, aria-hidden) and `<span className="text-sm text-muted">{label}</span>`.
  - Never draw placeholder dots: their positions would be fake.
- **Files:** `components/ui/skeleton.tsx`.
- **Accept:**
  - Loading states shimmer instead of blinking.
  - They are flat under reduced motion.

#### A12 · DataTable: a working sticky header and a selected row — impact 3 · S

- **Spec (`DataTable.tsx`):**
  - `thead`: `bg-surface-2` (opaque) with `border-b border-line-strong`; `th`: `h-10 text-xs font-semibold
    text-muted`.
  - `align === 'right'` adds `tabular-nums` to the `td`.
  - With `stickyHeader`, the wrapper becomes `max-h-[min(70vh,42rem)] overflow-auto`, so the header sticks
    inside the table's own scroll box.
  - New `selectedKey?: string | number`: the matching row gets `bg-brand-soft/60
    shadow-[inset_3px_0_0_var(--mr-brand)]` and `aria-selected`.
  - New optional `onRowHover?(row | null)`.
  - Sort buttons: `pointer-coarse:min-h-11`.
  - No zebra stripes.
- **Files:** `components/DataTable.tsx`.
- **Accept:**
  - The Expiry header stays visible while the table scrolls.
  - The selected row has a teal left edge.

#### A13 · Names: no duplicate 'Medicine X ·', one VED badge, plural units — impact 3 · S

- **Spec:**
  - **MedicineName:** when `label` is set, the visible text is `display_name` without the `^Medicine
    {label}\s*·\s*` prefix.
    - Render the prefix as an **sr-only span** before the name, so `textContent` still contains the full
      display name (E2E filters on 'Medicine X').
    - Make the X badge `aria-hidden` so screen readers hear the name once.
    - New prop `full` (default false) shows the full name visibly (Medicine detail h1).
  - **`VedBadge({ ved, variant?: 'letter' | 'full' })`**, exported from `EntityName.tsx`:
    - Classes: `inline-flex h-5 items-center rounded px-1.5 text-[11px] font-semibold ring-1 ring-inset
      ring-line-strong text-muted`.
    - The letter gets a `title` and an `aria-label` from `t('common.ved.' + c)`; `full` shows 'V · Vital'.
    - Keys: V 'Vital' / 'இன்றியமையாதது'; E 'Essential' / 'அத்தியாவசியம்'; D 'Desirable' / 'விரும்பத்தக்கது'.
    - `MedicineName showMeta` uses it.
  - **`lib/format.ts`:** export `unitLabel(unit, n, lang = i18n.language)`.
    - In English, when `n !== 1`, add 's' to the count units tablet, capsule, ampoule, vial, sachet, bottle,
      tube, strip, pack and dose. Tamil is unchanged.
    - `formatQty` uses it.
- **Files:** `components/EntityName.tsx`, `components/MedicineName.tsx`, `lib/format.ts`, `i18n/en.ts`, `i18n/ta.ts`.
- **Accept:**
  - The Studio list shows "[X] Amoxicillin 500 mg" without truncation.
  - Quantities read "16 capsules".
  - VED looks the same everywhere.

---

### PKG-B — Command Centre, Medicine detail, Facility

**Owns:**

- `src/pages/CommandCentre.tsx`, `MedicineDetail.tsx`, `Facility.tsx`
- `src/components/command/**`, including `strings.ts` and its tests
- `src/components/forecast/**`, including `useChartColors.ts` and its tests

#### B1 · Network Pulse lands in 10 seconds — impact 5 · M

- **Why:**
  - The legend is below the fold.
  - At the baseline there are 0 moving transfers, so the hero shows no arcs.
  - The demo's B → A move is invisible until it has been approved.
- **Spec (`NetworkPulse.tsx`, `strings.ts`):**
  - **Legend in the header:** move it into the SectionCard `actions` slot as `role="list"` with `aria-label
    t('command.legend')` ('Map legend' / 'வரைபடக் குறிப்பு').
    - For each LEVEL: a `RiskChip` (size sm) + its count (`text-xs font-semibold tabular-nums`).
    - Then 'Moving' and 'Proposed' keys: an inline 24x8 SVG with a dashed line (2px, dasharray `4 4`,
      stroke `var(--mr-brand)` or `var(--mr-subtle)`) and a chevron, plus the count.
    - Delete the strip under the map and set `HEIGHT` 440 → 420, so the whole map is above the fold at
      1366x900.
  - **Proposed arcs:**
    - Call `useProposals` with **the same filter object as PendingProposals** (status `PROPOSED`), so the
      cache is shared.
    - Take the 3 most urgent: `levelRank(receiver_level)`, then `score` descending, with finite lat/lon.
    - Map them to `MapArc` with status `'PROPOSED'` and append them to the moving and recent arcs.
  - **Captions on every arc:** `t('command.newTransfer', { from: label ?? name, to: label ?? name, qty:
    formatNumber(qty), unit: unitLabel(unit, qty) })`.
    - EN: 'New transfer: {{from}} → {{to}} · {{qty}} {{unit}}'
    - TA: 'புதிய இடமாற்றம்: {{from}} → {{to}} · {{qty}} {{unit}}'
  - **NetworkMap props:** `intro`, `arcsReady={tq.isSuccess && pq.isSuccess}`, `memoryKey="command"`, and
    `tourId="network-pulse"` on the SectionCard (the existing `id="network-pulse"` stays).
  - **`command.mapDesc`:**
    - EN: 'Pulsing rings mark critical facilities. Grey arcs are proposed transfers; teal arcs are moving from donor to receiver.'
    - TA (needs Tamil review): 'துடிக்கும் வளையங்கள் மிக அபாய நிலையங்களைக் குறிக்கின்றன. சாம்பல் வளைவுகள் முன்மொழியப்பட்ட இடமாற்றங்கள்; பச்சை-நீல வளைவுகள் வழங்கும் நிலையத்திலிருந்து பெறும் நிலையத்துக்குச் செல்கின்றன.'
  - **Loading:** for both `fq.isLoading` and the Suspense fallback, use `<MapLoading height={420}
    label={t('command.mapLoading')}/>` ('Loading the network map…' / 'வலையமைப்பு வரைபடம் ஏற்றப்படுகிறது…').
- **Files:** `components/command/NetworkPulse.tsx`, `strings.ts`, `CommandWidgets.test.tsx`.
- **Accept:**
  - At 1366x900 after login, the whole map and its legend are visible without scrolling.
  - A, B and C are labelled.
  - Up to 3 grey arcs show, including B → A for Medicine X.
  - The intro plays once.

#### B2 · '+1 day' shows what changed on the map — impact 4 · M

- **Why:** each simulated day re-runs the engines for about 5 s, then the markers recolour silently. This is
  the core control-room moment.
- **Spec (`NetworkPulse.tsx`):**
  - **Diff:** keep `prevLevels = useRef<Map<number, Level | null>>()`. When `fq.dataUpdatedAt` changes and
    a previous map exists:
    - `changed` = facilities whose `levelRank` differs.
    - `worse` = those that are now more severe; `better` = the rest.
    - Then store the new levels.
  - **Pings:** pass `pings = changed.map(f => ({ id: f.id, level: f.worst_level ?? 'LOW' }))` and clear them
    after 2000ms.
  - **Change chip:** passed as NetworkMap `children`.
    - Classes: `absolute top-3 right-3 z-[1000] rounded-lg border border-line bg-surface/95 px-3 py-1.5
      text-xs shadow-pop`, `role="status"`.
    - Content: `formatShortDate(simDate)`, then [`ArrowUp` size-3.5 `text-critical-fg`]
      `command.higherRisk {count}` and [`ArrowDown` `text-low-fg`] `command.lowerRisk {count}`, each only
      when its count is above 0.
    - A close button (`size-11`, `aria-label t('common.close')`). Auto-hide after 6 s.
    - Show it only when `changed.length > 0`.
- **Strings:**
  - `higherRisk_one`: '{{count}} facility at higher risk' / '{{count}} நிலையத்தில் அபாயம் கூடியது'
  - `higherRisk_other`: '{{count}} facilities at higher risk' / '{{count}} நிலையங்களில் அபாயம் கூடியது'
  - `lowerRisk_one`: '{{count}} facility at lower risk' / '{{count}} நிலையத்தில் அபாயம் குறைந்தது'
  - `lowerRisk_other`: '{{count}} facilities at lower risk' / '{{count}} நிலையங்களில் அபாயம் குறைந்தது'
- **Files:** `components/command/NetworkPulse.tsx`, `strings.ts`.
- **Accept:**
  - Press '+1 day' on the Command Centre: the top-bar progress bar runs; afterwards, facilities whose level
    changed ping twice.
  - The chip's counts equal a manual diff of `GET /facilities` before and after.

#### B3 · KPI row: one system, staged and remembered — impact 4 · S

- **Spec (`KpiRow.tsx`):**
  - **Tones (2.4):**
    - Facilities at risk: neutral.
    - Critical medicines: `critical` when above 0, else neutral.
    - Value at expiry: neutral.
    - Pending approvals: `brand`.
  - **Each KpiCard:** `enterDelayMs={i*50}` and `memoryKey={'cc.' + key}`. `trend` is `'risk'` for
    facilities at risk and critical medicines, `'neutral'` for value and pending.
  - **SimDateCard:**
    - Icon tile neutral; value `text-metric`.
    - Date `<span key={date} className="inline-block animate-tick">`.
    - `animate-slide-up` with a 200ms delay.
    - The Time machine pill gets `pointer-coarse:min-h-11`.
  - The root gets `data-tour="kpis"`.
- **Files:** `components/command/KpiRow.tsx`.
- **Accept:**
  - At most one red icon in the row.
  - One baseline.
  - A revisit is instant.
  - Values match `GET /dashboard/summary`.

#### B4 · Scenario 0 card: the challenge's table, live — impact 5 · M

- **Why:** the challenge's own A/B/C × X/Y/Z table is the case judges will check (plan F5 and 5.4). Today it
  is never shown as a table.
- **Spec:**
  - **Placement:** new `components/command/Scenario0Card.tsx` in CommandCentre, **directly after the
    map/briefing row**, so the hero stays above the fold.
    - SectionCard with `id="scenario0"` and `tourId="scenario0"`.
    - Render only when `sim.scenario0_loaded`, `user.scope === 'NETWORK'`, and at least one labelled
      facility and one labelled medicine exist.
  - **Data (API only):**
    - `useFacilities` and `useMedicines` for the labels.
    - `useInventory({ facility_id })` for each labelled facility. D3 uses the same keys.
    - `useProposals({ status: 'PROPOSED,APPROVED,DISPATCHED,IN_TRANSIT,RECEIVED' })`, filtered to pairs where
      both facilities are labelled.
  - **Copy:**
    - Title: 'Scenario 0 · the challenge's example, live'.
    - Description: 'The problem statement's table (Facilities A, B, C × Medicines X, Y, Z), recomputed by
      the engines every simulated day.'
  - **Layout:** grid `xl:grid-cols-[minmax(0,3fr)_minmax(0,2fr)] gap-5`.
    - **Left: a semantic `<table>`** with an sr-only caption.
      - Column headers: the facility letter badge + its type. Row headers: the X/Y/Z badge + the generic
        name.
      - Each cell is a `<Link to="/medicine/{f}/{m}">` (`min-h-16 min-w-24 p-2 rounded-lg hover:bg-surface-2`,
        focus ring).
      - Line 1: `on_hand` in `text-metric-sm tabular-nums`, then `unitLabel` in `text-xs text-muted`.
      - Line 2: a `RiskChip` (sm) if CRITICAL or HIGH; otherwise `'{{d}} d cover'` (days_of_cover, rounded)
        in `text-xs text-subtle`.
      - Cells keep the surface background; colour appears only in the chips.
      - Cells use `animate-fade-in` with delay `i*30ms`.
    - **Right: 'Engine response'.** Each labelled proposal is a link to
      `/redistribution?proposal={id}&status=all`, showing 'B → A · [X] · 16 capsules' + StatusBadge.
      - Empty state: 'No transfers proposed between A, B and C yet.'
      - If any labelled proposal is not PROPOSED, add a muted line with a `RotateCcw` icon: 'This example has
        already been played forward.' (The reset stays in Scenario Lab.)
  - **PageHeader action** (NETWORK users only): a ghost link 'Scenario 0 ↓' that scrolls to `#scenario0`.
  - Every string in EN and TA.
- **Files:** `components/command/Scenario0Card.tsx` (new), `pages/CommandCentre.tsx`, `strings.ts`, `CommandCentrePage.test.tsx`.
- **Accept:**
  - The 3x3 values match `GET /inventory` for A, B and C.
  - A × X is CRITICAL at the baseline.
  - Clicking a cell opens the medicine detail.
  - B → A is listed.

#### B5 · The forecast tells the story — impact 5 · M

- **Why:** the gap between the stock-out on 13 Dec and the +60 delivery (about 7 days) is the reason to act
  now, but it is not marked.
  - About 115 days of demand history look like a barcode.
  - Dashed gridlines blur the meaning of the dashed reference lines.
- **Spec (`ForecastChart.tsx`, `useChartColors.ts`):**
  - **Gap band (stock panel):** a `<ReferenceArea>`, rendered **before** the Area so the band sits behind
    the line.
    - `x1 = stockoutDate`.
    - `x2` = the first `incoming[].date` after `stockoutDate`; else the last stock row date.
    - Style: `fill c.critical, fillOpacity .08`, no stroke, `ifOverflow 'extendDomain'`.
    - Label: `{ value: incoming ? t('forecast.gap', { count: diffDaysIso(stockoutDate, x2) }) :
      t('forecast.gapOpen'), position: 'insideTop', fill: c.criticalFg, fontSize: 11, fontWeight: 600 }`.
    - Add `criticalFg` (`--mr-critical-fg`) to `useChartColors`.
    - Append `forecast.chartGap` to the sr-only figcaption.
  - **Both panels:** `CartesianGrid` without `strokeDasharray`, a solid `c.line` hairline. Only Today and
    Stockout stay dashed.
  - **Demand panel:**
    - Add `range: '6w' | 'all'`, default `'6w'`. History rows with date ≥ `addDaysIso(today, −42)`;
      forecast rows unchanged.
    - Segmented control in the panel header: `role="group"`, `aria-pressed` buttons, `min-h-9
      pointer-coarse:min-h-11 px-2.5 rounded-md text-xs font-semibold`.
      - Active: `bg-surface-2 text-ink ring-1 ring-inset ring-line-strong`.
      - Inactive: `text-muted hover:text-ink`.
    - Non-stockout issued bars: `fillOpacity` .55 → .4.
- **Strings (`forecast.*`):**
  - `gap_one`: 'No stock for about {{count}} day' / 'சுமார் {{count}} நாள் இருப்பு இல்லை'
  - `gap_other`: 'No stock for about {{count}} days' / 'சுமார் {{count}} நாட்கள் இருப்பு இல்லை'
  - `gapOpen`: 'No stock until a transfer or order arrives' / 'இடமாற்றம் அல்லது ஆர்டர் வரும் வரை இருப்பு இல்லை'
  - `chartGap`: 'Between the likely stock-out and the next delivery there are about {{count}} days with no stock.' / 'சாத்தியமான இருப்புத் தீர்வுக்கும் அடுத்த விநியோகத்துக்கும் இடையே சுமார் {{count}} நாட்கள் இருப்பு இருக்காது.'
  - `window6w`: 'Last 6 weeks' / 'கடந்த 6 வாரங்கள்'
  - `windowAll`: 'All history' / 'முழு வரலாறு'
- **Files:** `components/forecast/ForecastChart.tsx`, `useChartColors.ts`, `components/command/strings.ts`, the forecast tests.
- **Accept:**
  - On A × X, a light red band runs from the stock-out to the next delivery, labelled "No stock for about N
    days" (N computed from API dates).
  - The demand panel opens on 6 weeks.
  - 'Stockout (P50)' still renders (E2E).

#### B6 · The AI briefing reads as a lead, links to the map, and speaks Tamil — impact 4 · S

- **Spec (`BriefingCard.tsx`):**
  - **Header and lead:**
    - The SectionCard description becomes the static `t('command.briefingDesc')`, so the method badge stays
      on the title row.
    - The body starts with a lead block: `<p className="mb-3 flex gap-2.5 rounded-lg bg-brand-soft/60 p-3
      text-[15px] leading-6 font-medium text-ink">` containing `Sparkles` (size-4.5, `mt-1 shrink-0
      text-brand-ink`) and `b.headline`.
  - **Items:**
    - The rank is a disc: `inline-flex size-6 shrink-0 items-center justify-center rounded-full bg-surface-2
      text-xs font-semibold tabular-nums text-muted`.
    - Title: `text-sm font-semibold line-clamp-2`. Body: `line-clamp-2 text-muted`.
    - Box: `rounded-lg border border-line p-3 hover:border-line-strong`.
    - The action link is `min-h-11`; its ArrowRight shifts 2px on hover (150ms).
  - **Read in Tamil:** the same toggle as A6, in the SectionCard actions, using `useBriefing(langOverride)`.
  - **Map focus:**
    - New `components/command/mapFocus.ts`: zustand, not persisted, `{ hoverFacilityId, setHover }`.
    - Each item's `li`: `onMouseEnter`/`onFocus` call `setHover(it.facility?.id ?? null)`;
      `onMouseLeave`/`onBlur` call `setHover(null)`.
    - NetworkPulse passes `focusId = hover ?? openId`.
  - **Loading:** a `Skeleton` (`h-16 rounded-lg`) for the lead, then 2 × `SkeletonText(3)`.
  - No new numbers. 'AI briefing' and the '(Facility A)' text stay (E2E).
- **Files:** `components/command/BriefingCard.tsx`, `mapFocus.ts` (new), `NetworkPulse.tsx`, `strings.ts`.
- **Accept:**
  - The headline is a 15px lead.
  - Hovering an item dims the other facilities and rings the named one.
  - "தமிழில் படிக்க" switches only the briefing.

#### B7 · Approving from the Command Centre lands on the map — impact 4 · S

- **Spec (`PendingProposals.tsx`):**
  - Keep the toast title 'Transfer approved' and the PDF download (E2E).
  - Add `actions: [{ label: t('command.showOnMap'), onClick: () => document.getElementById('network-pulse')?.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'center' }) }]`.
    Label: 'Show on map' / 'வரைபடத்தில் காட்டு'.
  - Approve button: `min-h-11`. Quantities use `unitLabel`.
- **Files:** `components/command/PendingProposals.tsx`, `strings.ts`.
- **Accept:** approve → "Show on map" → the map scrolls into view and the grey arc redraws teal with its
  caption.

#### B8 · NextStepCard for facility and read-only roles — impact 4 · M

- **Why:** after a role switch, a judge must understand the role in one second. Admin and officer are left
  out on purpose: they already have the KPI card and the approval queue, and adding the card would push
  their hero below the fold.
- **Spec:**
  - **Placement:** new `components/command/NextStepCard.tsx` under the PageHeader. Show it only when
    `user.scope === 'FACILITY'`, or the user has `audit:read` without `proposal:approve`.
  - **Layout:**
    - Card: `rounded-xl border border-line bg-surface p-4 shadow-card flex items-center gap-4`.
    - Icon tile: `size-10 rounded-lg bg-brand-soft text-brand-ink`.
    - Title: `text-base font-semibold`. Body: one sentence, `text-sm text-muted`.
    - A primary Button (`min-h-11`) on the right.
    - A dismiss X (`size-11`, aria-label 'Hide'), remembered in sessionStorage `mr-next:{email}`.
  - **The first matching rule wins** (all counts from the API, with `_one`/`_other` plurals):
    1. `useTransfers('DISPATCHED,IN_TRANSIT')` rows with `receive` → `PackageCheck`.
       - Title: '{{count}} transfer is on its way to you'.
       - Body: '{{medicine}} from {{from}} · ETA {{eta}}. Confirm receipt when it arrives.'
       - Button: 'Confirm receipt' → `/transfers`.
    2. `useTransfers('APPROVED')` rows with `dispatch` → `Truck`.
       - Title: '{{count}} approved transfer to dispatch'.
       - Body: '{{qty}} {{unit}} {{medicine}} to {{to}}.'
       - Button: 'Dispatch now' → `/transfers`.
    3. FACILITY scope and `useRisks({ facility_id, level: 'CRITICAL', limit: 1 })` → `Pill`.
       - Title: '{{medicine}} is critical at your facility'.
       - Body: 'About {{days}} days of cover left.'
       - Button: 'See why' → `/medicine/f/m`.
    4. Read-only → `ScrollText`.
       - Title: 'You are in read-only mode'.
       - Body: 'Every approval, dispatch and receipt is recorded in the audit log.'
       - Button: 'Open audit log' → `/audit`.
    5. Otherwise render nothing.
  - **Loading and motion:** a 72px skeleton only while the first relevant query loads; `animate-slide-up`
    once.
- **Files:** `components/command/NextStepCard.tsx` (new), `pages/CommandCentre.tsx`, `strings.ts`.
- **Accept:**
  - After approvals, Pharmacist B sees "N approved transfers to dispatch", with N equal to the API rows.
  - The Auditor sees the read-only card.
  - Admin sees nothing new.

#### B9 · Medicine detail and Facility: the same system — impact 3 · S

- **Spec:**
  - **MedicineDetail:**
    - StatTiles use `text-metric-sm`.
    - The h1 uses `<MedicineName full>` and keeps 'Medicine X' (E2E).
    - The forecast and Why SectionCards get `tourId="forecast"` and `tourId="why"`.
  - **CommandCentre:** the root becomes `space-y-5 mr-stagger`.
  - **TopRisksTable:** the VED column uses `VedBadge`; the rows keep the medicine name and facility name
    text (E2E).
  - **Facility page:** stat tiles use `text-metric-sm`; quantities use `unitLabel`.
- **Files:** `pages/MedicineDetail.tsx`, `pages/CommandCentre.tsx`, `pages/Facility.tsx`, `components/command/TopRisksTable.tsx`, the related tests.
- **Accept:**
  - Numbers on Medicine detail use the same scale as the KPI tiles.
  - The E2E step 3 assertions hold.

---

### PKG-C — Studio, Transfers, Availability, Procurement

**Owns:**

- `src/pages/Redistribution.tsx`, `Transfers.tsx`, `Availability.tsx`, `Procurement.tsx`
- `src/components/studio/**`, `transfers/**`, `procurement/**`, including tests

#### C1 · The approval moment — impact 5 · M

- **Why:**
  - At 1366x900 the Approve button is below the fold, during the key demo beat.
  - Success is a green icon plus one word.
  - The map arc swaps instantly.
- **Spec:**
  - **Checks card:**
    - Render `<ConstraintChecklist verdict checking={isRechecking} cascadeKey={String(p.id)}
      showSummary={false} …/>`.
    - The Studio's checks SectionCard gets `tourId="checks"`.
  - **Sticky action bar:**
    - Wrap Approve, Reject and Transfer note in `sticky bottom-0 z-10 -mx-4 -mb-4 mt-4 flex flex-wrap
      items-center gap-2 rounded-b-xl border-t border-line bg-surface/95 px-4 py-3 backdrop-blur-sm`.
    - Approve: `size="lg"`, `flex-1 sm:flex-none min-w-44`, `data-tour="approve"`. Its accessible name stays
      **exactly** 'Approve' (E2E).
    - Reject: `outline`. Transfer note: `ghost`.
  - **Success overlay:**
    - Keep the approve response (Proposal) in state.
    - Replace `CircleCheck` with an inline 64x64 SVG, aria-hidden:
      - A circle `cx=32 cy=32 r=28`, `fill none`, `stroke var(--mr-brand)`, `stroke-width 3`,
        `pathLength=1`, class `mr-draw`, style `--mr-draw-dur: 380ms`.
      - A tick `d="M20 33 l8 8 l16 -18"`, `pathLength=1`, class `mr-draw`, `stroke-linecap round`, style
        `--mr-draw-dur: 240ms; --mr-draw-delay: 300ms`.
      - Use brand, not LOW green: approving is an action, not a risk level.
    - Below the SVG, with `animate-fade-in` and a 420ms delay:
      - Line 1: `text-base font-semibold text-brand-ink` 'Approved'.
      - Line 2: `text-sm text-muted tabular-nums` '{{qty}} {{unit}} · {{from}} → {{to}}' (label ?? name).
      - Line 3: `text-sm` 'Next: {{from}} dispatches.'
    - Hold the overlay for 2400ms (was 1800).
  - **Toast and PDF:** keep the toast title 'Transfer approved' and the immediate PDF download (E2E waits
    for both).
  - **RouteMap:**
    - Pass `memoryKey="studio"` and no caption (the overlay already says it), so PROPOSED → APPROVED draws in
      together with the check.
    - Suspense fallback: `<MapLoading height={height} label={t('wf.studio.mapLoading')}/>`.
  - **Copy:** 'Engine (CP-SAT)' → 'Proposed by the optimiser (CP-SAT)'; a user's proposal → 'Requested by
    {{name}}'.
- **Files:** `components/studio/ProposalActions.tsx` (+ test), `pages/Redistribution.tsx`, `components/studio/RouteMap.tsx`, `studio/i18n.ts`.
- **Accept:**
  - On B → A, Approve is visible without scrolling.
  - Approving draws the check, shows "16 capsules · B → A" and "Next: B dispatches", and the arc turns teal
    with a draw-in.
  - The PDF still downloads.

#### C2 · RelayTrack: who acts next — impact 5 · M

- **Why:** the hand-off is the "relay" in MedRelay. After Approve, nothing says who acts next, so demo step 5
  cannot be found without a presenter.
- **Spec:** new `components/transfers/RelayTrack.tsx` with props `{ proposal, compact? }`.
  - **Track:** `<ol aria-label={t('wf.relay.aria')}>` with 4 nodes: Proposed → Approved → Dispatched →
    Received (labels reuse `wf.status.*`).
    - Nodes are 28px circles (16px when compact):
      - Done: `bg-brand text-brand-fg` with a `Check` icon.
      - Current: `bg-surface ring-2 ring-brand` with an 8px brand dot and `aria-current="step"`. Static: no
        loop.
      - To-do: `border border-line-strong`.
    - Connectors are 2px: done `bg-brand`; to-do `border-t-2 border-dashed border-line-strong`. When a node
      completes, the fill animates `background-size` 0 → 100% over 400ms `var(--mr-ease)` (instant under
      reduced motion).
    - Labels: `text-xs font-semibold`. Meta (`text-xs text-muted`, from the API):
      - Approved: `approved_by_name · formatDate(approved_sim_date)`.
      - Dispatched: `dispatched_sim_date`, or 'Waiting for {{from}}'.
      - Received: `received_sim_date`, or 'ETA {{eta}}'.
    - Compact: dots plus the current label only.
  - **Next-step strip** (not compact; status APPROVED, DISPATCHED or IN_TRANSIT):
    - Box: `rounded-lg bg-surface-2 px-3 py-2`, with an `ArrowRight` in `text-brand`.
    - APPROVED: 'Next: {{from}} dispatches the stock.'
    - DISPATCHED / IN_TRANSIT: 'Next: {{to}} confirms receipt (ETA {{eta}}).'
    - **Action:**
      - If `allowed_actions` includes `dispatch` or `receive`: a primary sm button 'Dispatch now' or 'Confirm
        receipt' (reuse the existing mutation or ReceiveDialog).
      - Else, if `useDemoAccounts()` has an account whose `facility_name` equals the from or to facility
        name: an outline sm button 'Continue as {{name}}'. It runs `await
        useAuth.getState().switchDemoAccount(email)`, then `navigate('/transfers')`, then shows the toast
        'Now viewing as {{name}}'.
  - **Placement:**
    - In ProposalActions under the status line, when status is not PROPOSED or REJECTED.
    - Compact, at the top of every TransferCard, replacing the separate status badge (the urgency RiskChip
      stays).
  - All `wf.relay.*` strings in EN and TA.
- **Files:** `components/transfers/RelayTrack.tsx` (new), `components/studio/ProposalActions.tsx`, `components/transfers/TransferCard.tsx`, `studio/i18n.ts`.
- **Accept:**
  - After approving B → A, the Studio shows Approved (done) → Dispatched (current) with "Next: Facility B
    dispatches", plus a 'Continue as Ravi K.' button that lands on Transfers as Pharmacist B.
  - The card on the board shows the same compact state.

#### C3 · Transfers board: one primary action, a visible lifecycle — impact 3 · M

- **Spec (`TransferCard.tsx`, `Transfers.tsx`):**
  - **Actions:**
    - Dispatch/Receive stays primary md (names unchanged, E2E).
    - 'Cancel transfer' becomes ghost `text-muted` and goes last (name unchanged, E2E).
    - PDF and Details move into a footer row (`mt-3 flex items-center gap-1 border-t border-line pt-2`) as
      ghost sm buttons with `FileDown` and `ExternalLink` icons.
  - **Meta:** `Package`, `Clock` and `CalendarClock` icons (size-3.5, `text-subtle`) with ' · ' separators,
    and `unitLabel` plurals.
  - **Keep** the article name '{from} → {to}…' and the column region names (/Dispatched/, /Received/) for
    E2E.
  - **Columns:**
    - Count: Badge neutral, `min-w-6 justify-center tabular-nums`.
    - Empty column: `rounded-lg border-2 border-dashed border-line p-6 text-center text-sm text-muted`, with
      per-column copy:
      - Received: 'Receipts confirmed by the receiving pharmacist appear here.' / 'பெறும் மருந்தாளர் உறுதிசெய்த பெறுதல்கள் இங்கே தோன்றும்.'
      - In transit: 'Dispatched transfers appear here until they are received.' / 'அனுப்பப்பட்ட இடமாற்றங்கள் பெறப்படும் வரை இங்கே தோன்றும்.'
      - Approved: 'Approve a proposal in the Redistribution Studio to start a transfer.' / 'இடமாற்றத்தைத் தொடங்க மறுபங்கீட்டு அரங்கத்தில் ஒரு முன்மொழிவை அனுமதியுங்கள்.'
  - **Arrival:** after a dispatch or receive succeeds, `justMoved = id` for 1200ms; that card gets
    `animate-arrive` instead of its default fade.
  - The board grid gets `data-tour="transfers-board"`.
  - **Stretch, only after C1, C2 and C4 are done — View Transitions glide:**
    - TransferCard style: `viewTransitionName: 'transfer-' + id`.
    - On success: `const apply = () => flushSync(() => qc.setQueryData(...))`.
    - Then `!reduced && 'startViewTransition' in document ? document.startViewTransition(apply) : apply()`.
      The CSS already exists (2.6).
- **Files:** `components/transfers/TransferCard.tsx`, `ReceiveDialog.tsx`, `pages/Transfers.tsx`, `studio/i18n.ts`.
- **Accept:**
  - Each card has one filled button.
  - After a dispatch, the card appears under 'Dispatched / In transit' with a brief teal wash.
  - Empty columns explain how cards arrive.

#### C4 · Proposal list and Studio copy — impact 3 · S

- **Spec (`ProposalList.tsx`):**
  - 'Score {{n}}' becomes 'Priority {{n}}', using `formatNumber(score, 0)`.
  - Wrap it in a Tooltip: 'Ranks proposals by shortage covered (weighted by medicine importance, VED), plus
    waste avoided, minus trip cost.' This matches `proposal_score` in the backend.
  - Quantities use `unitLabel`.
  - Items keep the medicine name and both facility names in their text (E2E). The A13 name dedupe applies
    automatically.
- **Files:** `components/studio/ProposalList.tsx`, `studio/i18n.ts`, `pages.test.tsx`.
- **Accept:** the list shows "[X] Amoxicillin 500 mg" and "Priority 4,266".

#### C5 · Availability and Procurement consistency — impact 2 · S

- **Spec:** adopt the shared pieces only:
  - `unitLabel` for quantities.
  - KpiCard tones (2.4): neutral by default; brand only for the call to action.
  - `DataTable selectedKey` where a row opens a panel.
  - `mr-stagger` on the page roots.
  - No new features.
- **Files:** `pages/Availability.tsx`, `pages/Procurement.tsx`, `components/procurement/*`.
- **Accept:** visual parity with the rest of the app, and the tests pass.

---

### PKG-D — Login, Expiry, Scenario Lab, Impact, Models, Audit, Settings

**Owns:**

- `src/pages/Login.tsx` (+ `Login.test.tsx`), `Expiry.tsx`, `ScenarioLab.tsx`, `Impact.tsx`, `Models.tsx`,
  `Audit.tsx`, `Settings.tsx`
- `src/components/expiry/**`, `sim/**`, `impact/**`, `models/**`, `admin/**`
- New `src/components/login/**`

#### D1 · Impact finale: the result at a glance, then the bars grow — impact 5 · M

- **Why:** demo step 8 ends on six static bar charts. Judges must read 635 → 12 off thin bars. The
  "simulated" caveat is amber, so it looks like a warning.
- **Spec:**
  - **New `components/impact/ImpactHeadline.tsx`**, above 'Policy comparison', shown only when data exists.
    - Section: `rounded-xl border border-line bg-surface p-5 shadow-card`, `data-tour="impact-headline"`.
    - `h2` (`text-xl font-semibold`): 'With MedRelay, over {{days}} simulated days' / 'MedRelay உடன்,
      {{days}} உருவக நாட்களில்'.
    - **Body:** `grid grid-cols-1 gap-y-5 sm:grid-cols-3 sm:divide-x sm:divide-line`; tiles `sm:px-5
      first:pl-0`.
    - **Tiles:** `stockout_days`, `unmet_units` and `value_wasted_inr`, each with `pct =
      changeVsReactive(policies, key)`.
      - Row 1: `ArrowDown` (size-6, `text-brand-ink`, aria-hidden) + `${Math.round(|pct| × 100)}%` in
        `text-metric-xl text-ink`. It counts up with `useCountUp(|pct| × 100, 900, 160 × i)`; the animated
        span is aria-hidden.
      - Row 2: `text-sm font-medium text-ink`:
        - 'fewer stock-out days' / 'குறைவான இருப்புத் தீர்வு நாட்கள்'
        - 'fewer unmet units' / 'குறைவான பூர்த்தியாகாத அலகுகள்'
        - 'less value wasted' / 'குறைவான வீணான மதிப்பு'
      - Row 3: `text-xs text-muted tabular-nums`, all three policies via `formatKpi`: '{{reactive}} reactive
        · {{maxmin}} max–min · {{mr}} MedRelay'. Showing the stronger baseline too keeps it honest.
      - An sr-only sentence: row 2 + row 3.
      - Tiles use `animate-slide-up` with delays 0, 80 and 160ms.
    - **Honesty rules:**
      - If `pct > 0`: `ArrowUp` in `text-muted` and the 'more …' strings ('more stock-out days' / 'அதிகமான
        இருப்புத் தீர்வு நாட்கள்', 'more unmet units' / 'அதிகமான பூர்த்தியாகாத அலகுகள்', 'more value wasted'
        / 'அதிகமான வீணான மதிப்பு').
      - If `pct` is null (reactive is 0): show only row 3.
    - **Footer:** `text-xs text-subtle` 'Compared with reactive ordering · same simulated demand, same seed
      ({{seed}})', then ghost buttons 'Back to Command Centre' and 'Replay the guided demo' (calls
      `useTour.getState().start()`).
  - **Simulation label:**
    - Restyle the page-level `SimulationLabel` as a neutral chip: `inline-flex items-center gap-1.5
      rounded-full border border-line-strong bg-surface-2 px-2.5 py-1 text-xs font-semibold text-muted` +
      `FlaskConical` (size-3.5).
    - **Keep it where it is**, visible while the run is pending. E2E expects 'Simulated outcome on simulated
      data' before the results arrive.
  - **`ImpactCharts`:**
    - Pass the index into KpiChart and set `<Bar isAnimationActive={!prefersReducedMotion()}
      animationBegin={300 + index*90} animationDuration={700} animationEasing="ease-out">`. Recharts hides
      the labels until each bar finishes.
    - Baseline cells: `fill="color-mix(in srgb, var(--mr-subtle) 38%, var(--mr-surface))"`. MedRelay:
      `var(--mr-brand)`.
    - `maxBarSize` 14, `barCategoryGap` 10.
    - Labels via LabelList: baselines in `var(--mr-muted)` weight 500; MedRelay in `var(--mr-brand-ink)`
      weight 700.
    - YAxis: short names from `t('impact.short.' + key)` ('Reactive' / 'எதிர்வினை', 'Max–min' /
      'அதிக–குறை', 'MedRelay'), width 96.
    - Group the charts under 'Outcomes' / 'விளைவுகள்' (better ≠ neutral) and 'Effort it took' / 'அதற்கான
      முயற்சி' (transfers, transport cost). Subheading: `mb-2 text-xs font-semibold uppercase tracking-wider
      text-subtle`.
    - Each outcome figcaption shows, right-aligned, `text-xs font-semibold text-brand-ink` '{{pct}} vs
      reactive' (`formatSignedPercent`).
  - **`Impact.tsx`:**
    - Keep the last successful result in state.
    - While re-running, render it at `opacity-50 transition-opacity duration-200` next to the spinner line.
      Skeletons appear only on the first run.
- **Files:** `components/impact/ImpactHeadline.tsx` (new), `ImpactCharts.tsx`, `i18n.ts`, `pages/Impact.tsx`, `Impact.test.tsx`.
- **Accept:**
  - After the run, three numbers count up ("98% fewer stock-out days", with "635 reactive · 30 max–min · 12
    MedRelay" beneath).
  - Then the bars grow chart by chart and the values land.
  - 'Run again' dims the old charts instead of flashing skeletons.
  - Reduced motion shows the final frame.

#### D2 · Login: a first impression that starts the story — impact 5 · M

- **Why:**
  - The teal panel floats with 43px gutters and has 300px of dead space.
  - Nothing says "start here".
  - The cards are not in story order.
- **Spec (`Login.tsx`, new `components/login/RelayMotif.tsx` and `components/login/i18n.ts`):**
  - **Layout:**
    - Remove `mx-auto max-w-7xl` from the grid (keep the 5fr / 7fr columns). Wrap the right section's
      content in `mx-auto w-full max-w-3xl`.
    - Brand panel: `bg-brand-deep` (replaces both hex literals; the logo tile uses `text-brand-deep`), with
      `background-image: radial-gradient(120% 70% at 0% 0%, rgb(255 255 255 / .08), transparent 60%)` and
      `lg:sticky lg:top-[var(--mr-ribbon-h)] lg:h-[calc(100dvh-var(--mr-ribbon-h))]`.
    - Remove the decorative ring. Keep the honesty line.
  - **Relay motif**, in the panel's empty upper area:
    - An aria-hidden SVG, `viewBox="0 0 360 180"`, `w-full max-w-sm text-white`.
    - 5 nodes (r=5, white, opacity .85) and 4 faint links (white, opacity .18, 1px).
    - One Bezier arc from donor to receiver (white, opacity .7, 2px), class `mr-draw` with `pathLength=1`,
      `--mr-draw-dur: 1400ms` and `--mr-draw-delay: 200ms`.
    - Nodes use `animate-pop` at 300, 700 and 1100ms; a receiver ring pops once at 1600ms.
    - It plays **once**. No numbers, no risk colours.
  - **Live strip** at the bottom of the panel, from `useHealth()` (public):
    - Container: `flex flex-wrap gap-x-4 gap-y-1 text-xs text-white/85`.
    - Items:
      - A static `size-2 rounded-full bg-white` dot + 'System online' / 'அமைப்பு இயங்குகிறது'.
      - 'Simulated date {{date}}' / 'உருவகத் தேதி {{date}}'.
      - 'Explanations: AI (LLM)' or 'Explanations: template' / 'விளக்கங்கள்: AI (LLM)' or 'விளக்கங்கள்:
        வார்ப்புரு'.
      - `v{{version}}` in `font-mono opacity-70`.
    - Render nothing while loading or on error.
  - **Judge panel**, above 'Try a demo account', only when an ADMIN demo account exists:
    - Box: `rounded-xl border border-brand/30 bg-brand-soft p-4 sm:p-5 flex gap-4`.
    - Icon tile: `size-10 rounded-lg bg-brand text-brand-fg` with `PlayCircle`.
    - Title (16px semibold): 'Judging MedRelay? Take the 3-minute guided demo.' / 'MedRelay-ஐ
      மதிப்பிடுகிறீர்களா? 3 நிமிட வழிகாட்டும் டெமோவைப் பாருங்கள்.'
    - Body (14px muted): 'Signs you in as the District Drug Officer and walks through the challenge's own
      example: risk → why → safe transfer → approval → delivery → impact.'
    - A primary Button (`md`, `min-h-11`): 'Start guided demo' / 'வழிகாட்டும் டெமோவைத் தொடங்கு', with an
      `ArrowRight`, then the muted text 'or pick a person below to explore freely'.
    - Action: the same sign-in the Admin card uses, then `useTour.getState().start()`, then
      `navigate('/', { replace: true })`. Set `aria-busy` while it runs.
    - **The button's accessible name must not contain any account name** (E2E clicks the first button
      matching the admin's name).
    - `animate-slide-up` once.
  - **Cards:**
    - Story order: ADMIN, OFFICER, the pharmacist matching `/pharmacist[._-]?b/i` (donor), the one matching
      `/pharmacist[._-]?a/i` (receiver), WAREHOUSE, AUDITOR.
    - After the role pill, a verb pill from `demoRoleVerb(acc)`: `rounded-full border border-brand/40 px-2
      text-[11px] font-semibold text-brand-ink`.
    - The Admin card gets `ring-2 ring-brand/70 border-brand` and a 'Start here' pill (`bg-brand
      text-brand-fg`).
    - Name `text-[15px] font-semibold`; description `text-[13px] leading-5 text-muted`; `hover:shadow-pop`.
    - Busy state: a 16px `Spinner`, and the description reads 'Signing in as {{name}}…' / '{{name}} ஆக
      உள்நுழைகிறது…'.
    - Card names still contain the account name and role ('Admin').
  - **Hint and form:**
    - The new demo hint ('One click signs you in. Each person sees and can do different things; switch any
      time from the menu at the top right.') goes in `components/login/i18n.ts`, via `addStrings` with
      overwrite or a new key.
    - Before the form, add a divider: 'Or sign in with email' / 'அல்லது மின்னஞ்சல் மூலம் உள்நுழையுங்கள்'.
      The form's h2 becomes sr-only.
- **Files:** `pages/Login.tsx`, `pages/Login.test.tsx`, `components/login/RelayMotif.tsx` and `components/login/i18n.ts` (new).
- **Accept:**
  - At 1366x900 the teal panel touches the left edge.
  - The motif draws once.
  - The strip shows the sim date from `/health`.
  - 'Start guided demo' lands on the Command Centre with the guide panel at step 1.
  - E2E login still passes.

#### D3 · Scenario Lab: the time machine tells a before/after story — impact 4 · M

- **Why:**
  - Demo steps 6–7 have to be inferred from small arrows.
  - "Playing: one day about every 2 seconds" is inaccurate (each day takes about 5 s).
  - Up to 12 events appear at once.
- **Spec:**
  - **New `components/sim/ChangeDigest.tsx`**, full width above Scenarios, with `aria-live="polite"`.
    - **Before** `doAdvance` or `toggleScenario`, snapshot from the query cache:
      - The dashboard KPIs: `facilities_at_risk`, `critical_medicines`, `expiry_value_30d_inr`,
        `pending_approvals`.
      - The `risk_level` of each labelled pair, from `useInventory({ facility_id })` for the 3 labelled
        facilities (the same keys as B4).
      - The count of OUTBREAK signals, if `useModelMetrics` is cached.
    - **After** the mutation: `await qc.refetchQueries` for those keys, then compute the after values.
    - **Headline** (`text-base font-semibold`):
      - Advance: '{{days}} simulated days: {{from}} → {{to}}'.
      - Scenario: '{{name}} switched on' or 'off', then 'Engines re-ran in {{s}} s.' (from
        `run.duration_ms`).
    - **Rows** (`grid sm:grid-cols-2`): 'label: before → after'.
      - The after value counts up with `useCountUp(after, 600)`.
      - A Delta: risk rows go red when up and green when down; 'Pending approvals' is neutral.
    - **Scenario 0 rows**, only for labelled pairs whose level changed: 'Facility A × Medicine X' with
      RiskChip(before) → RiskChip(after), each a link to `/medicine/f/m`.
    - It stays until the next action; a ghost 'Clear' button removes it.
    - A tip under '+7 days' (`text-xs text-muted`): "Tip: approve Scenario 0's transfers first, then press
      +7 days to see whether Facility A avoids its stock-out."
  - **Honest engine feedback:**
    - While `advance.isPending`: 'Simulating {{date}} and re-running the engines…' / '{{date}}
      உருவகப்படுத்தப்படுகிறது; இயந்திரங்கள் மீண்டும் இயங்குகின்றன…', with an `h-1 rounded` `mr-indeterminate`
      bar replacing the blinking dot.
    - For 4 s after success: 'Engines finished in {{s}} s' / 'இயந்திரங்கள் {{s}} இல் முடிந்தன' (1 decimal,
      from `run.duration_ms`).
    - `sim.playing` becomes 'Playing: one simulated day after another until you pause.' (TA new; needs
      Tamil review).
  - **Date:** `text-metric-xl`, with `<span key={date} className="inline-block animate-tick">` inside the
    stable `aria-live` `<p>`. The clock card gets `data-tour="clock"`.
  - **EventFeed:**
    - The newest entry's events use `animate-fade-in` with delay `j*40ms` (j < 12).
    - The type badge shows `t('sim.eventType.' + type, { defaultValue: sentence case })`:
      - STOCKOUT 'Stock-out' / 'இருப்புத் தீர்வு'
      - RECEIPT 'Receipt' / 'பெறுதல்'
      - RECEIPT_SHORT 'Short receipt' / 'குறைவான பெறுதல்'
      - EXPIRY_WRITEOFF 'Expired stock written off' / 'காலாவதி இருப்பு நீக்கம்'
      - TRANSFER_ERROR 'Transfer error' / 'இடமாற்றப் பிழை'
      - INFO 'Info' / 'தகவல்'
  - **RiskCounter:**
    - Use the same icons and tones as KpiRow: `Building2` neutral for facilities at risk; `Pill` critical
      when above 0 for critical medicines.
    - Import `useDelta` and `Delta` from KpiCard and delete the local copies.
    - `Delta showText` displays '↑ 10 since last change'.
  - **ScenarioLab:**
    - The '+7 days' button changes from `secondary` to `outline`.
    - The grid gets `lg:items-start`.
    - Reset copy:
      - `sim.reset`: 'Reset to Scenario 0 (judge example)'.
      - `sim.resetBody`: "Restores the challenge's example table and clears every approval, dispatch and
        scenario since. Everyone using this demo will see the reset."
  - **Keep for E2E:** the buttons '+7 days' and '+1 day', the switch /Fever outbreak/, and visible dates such
    as '16 Dec 2026'.
- **Files:** `components/sim/ChangeDigest.tsx` (new), `EventFeed.tsx`, `RiskCounter.tsx`, `sim/i18n.ts`, `ScenarioLab.test.tsx`, `pages/ScenarioLab.tsx`.
- **Accept:**
  - '+7 days' shows the top-bar bar and the honest status line.
  - Afterwards the digest reads '7 simulated days: 9 Dec → 16 Dec 2026', with KPI rows equal to the API.
  - 'Facility A × Medicine X: CRITICAL → …' appears if that pair changed.

#### D4 · Expiry Radar opens on the answer — impact 3 · S

- **Spec (`Expiry.tsx`):**
  - **KPI cards:** neutral tones. The first card's label becomes `expiry.valueAtRisk`, with hint
    `expiry.horizonHint { days: 30 }`.
  - **Default selection:** on first data with no `?item`, call `setParam('item', sorted[0].id, { replace:
    true })`, so Why opens on the highest-value batch.
  - **Table:**
    - `DataTable selectedKey` = item.
    - Lot cell: `whitespace-nowrap font-mono text-xs`.
    - Facility cell: `max-w-56 truncate` with a `title`.
  - **Empty Why:** `EmptyState compact` with the `ScanSearch` icon and `expiry.selectRow`.
  - The root gets `mr-stagger`.
- **Files:** `pages/Expiry.tsx`, `components/expiry/*` (+ tests).
- **Accept:**
  - `/expiry` opens with the highest-value batch selected and its Why visible.
  - Rows are a single line.

#### D5 · Models, Audit, Settings consistency — impact 2 · S

- **Spec:**
  - The admin `vedLabel` uses the `common.ved.*` keys (A13). This removes the second Tamil word for "Vital"
    (உயிர்காக்கும்).
  - KpiCard and DataTable changes arrive automatically.
  - Keep 'OUTBREAK' visible on Models (E2E).
  - No new features.
- **Files:** `components/admin/*`, `components/models/*`, `pages/Models.tsx`, `Audit.tsx`, `Settings.tsx`.
- **Accept:** VED labels are identical on Medicine detail, Studio and Settings.

## 4. Cross-package contract (PKG-A provides; B, C and D code against it now)

### 4.1 CSS (names fixed, defined in 2.6 and 2.7)

**Utilities and classes:**

- `animate-page-in`, `animate-check-in`, `animate-tick`, `animate-arrive`
- Existing: `animate-fade-in`, `animate-slide-up`, `animate-pop`
- `mr-stagger`
- `mr-flash`, with `--flash`
- `mr-draw`, with `--mr-draw-dur` and `--mr-draw-delay`; needs `pathLength="1"`
- `mr-skeleton`, `mr-indeterminate`, `[data-tour-active]`
- `text-metric-xl`, `text-metric`, `text-metric-sm`
- `border-field`, `bg-brand-deep` / `text-brand-deep`, `text-critical-on`

### 4.2 NetworkMap (`@/components/NetworkMap`, default export, lazy-loaded)

```ts
type MapArc = { id: string | number; from: {lat:number;lon:number}; to: {lat:number;lon:number};
                status: string; caption?: string }
<NetworkMap
  facilities: MapFacility[]            // unchanged
  arcs?: MapArc[]                      // PROPOSED = grey static with chevron; APPROVED/DISPATCHED/IN_TRANSIT = teal flowing
  selectedId?, onSelect?, height?, className?, ariaLabel?   // unchanged
  intro?: boolean                      // once-per-session choreography (Command Centre only)
  arcsReady?: boolean                  // default true; gate for intro arcs and arc memory
  memoryKey?: 'command' | 'studio'     // enables approve → draw-in, ripple and caption
  pings?: { id: number; level: Level }[]   // one-shot rings; the consumer clears them
  focusId?: number | null              // dims the others, locate ring, no pan
  children?: ReactNode                 // overlay inside the wrapper (use absolute + z-[1000])
/>
export { bezierArc, bezierPoint }
```

### 4.3 KpiCard (`@/components/KpiCard`)

**Props:**

- `tone?: 'neutral' | 'brand' | 'critical' | 'high' | 'medium' | 'low'`; the default is `'neutral'`.
- `memoryKey?: string`
- `enterDelayMs?: number`
- `trend?: 'risk' | 'neutral'`
- The existing `label`, `value`, `format`, `hint`, `icon`, `loading`, `to` and `className` are unchanged.

**Exports:**

- `useCountUp(target, durationMs = 800, delayMs = 0)`
- `useDelta(value): number | null`
- `<Delta delta trend showText?/>`

### 4.4 ConstraintChecklist (`@/components/ConstraintChecklist`)

New optional props: `verdict?: boolean`, `checking?: boolean`, `cascadeKey?: string`. The existing props
keep their meaning, and the region name stays 'Constraint checks'.

### 4.5 Shared bits

- **SectionCard:** new `tourId?: string`, rendered as `data-tour`.
- **Toast:** `toast({ …, actions?: { label, onClick }[] })`, max 2. `action` still works; the 'Dismiss' name
  is unchanged.
- **Skeleton:** `MapLoading({ height, label })` from `@/components/ui/skeleton`.
- **EntityName:**
  - `MedicineName` gains `full?: boolean`. Its text content still includes the full display name.
  - `VedBadge({ ved, variant? })`.
- **Format:** `unitLabel(unit, n, lang?)` from `@/lib/format`; `formatQty` uses it.
- **Auth store:** `demoRoleVerb(acc): string` (translated) from `@/stores/auth`. Use
  `useAuth.getState().switchDemoAccount(email)` for 'Continue as'.
- **Tour store:** `useTour` from `@/stores/tour`: `{ active, step, start(), stop(), next(), prev() }`.
- **Strings PKG-A adds to `en.ts`/`ta.ts`:** `kpi.deltaUp`, `kpi.deltaDown`, `kpi.sinceLast`, `checks.*`,
  `why.*`, `common.ved.*`, `topbar.enginesRunning`, `tour.*`, `map.*`.

### 4.6 Tour targets (each owner adds the `data-tour` attribute, or the `tourId` prop)

| Target | Owner | Element |
|---|---|---|
| `kpis` | B | KpiRow root |
| `network-pulse` | B | NetworkPulse SectionCard |
| `scenario0` | B | Scenario0Card |
| `forecast`, `why` | B | MedicineDetail SectionCards |
| `checks` | C | Studio checks SectionCard |
| `approve` | C | Approve button |
| `transfers-board` | C | Transfers board grid |
| `clock` | D | Scenario Lab clock card |
| `impact-headline` | D | ImpactHeadline section |

### 4.7 Query sharing

To share the cache, call hooks with identical filter objects:

- NetworkPulse's proposed arcs use the same `useProposals` filter as PendingProposals.
- Scenario0Card (B) and ChangeDigest (D) both use `useInventory({ facility_id })` for A, B and C.

### 4.8 Merge order

1. A1 first, as early as possible.
2. Then A2, A3, A5, A7 and A13, which the B and C items render with.
3. B, C and D merge after A.

Until A lands, B, C and D may see missing classes, which is fine. Type errors against new props mean A has
not merged yet: build against section 4 and re-run typecheck after A's merge.

### 4.9 E2E and test contract (must keep working)

- **Map:** the count of `path.mr-marker` equals the number of facilities (no other element may use
  `mr-marker`). Keep the `.leaflet-tile-pane .mr-map-tiles` class, with `grayscale` in the light filter and
  `invert` in the dark one.
- **Button names:**
  - 'Approve' (exact) and 'Reject' (exact); '+1 day' (exact); '+7 days'.
  - 'Dispatch', 'Receive' and 'Cancel transfer' inside a card; toast 'Dismiss'.
  - 'Dark mode' / 'Light mode'; 'தமிழ்' / 'English'.
  - The account button's name starts with 'Account menu'. Quick-switch rows start with 'Admin', 'Officer',
    'Pharmacist A', 'Pharmacist B', and so on.
  - Each login card's name contains the account name and the role ('Admin').
  - **No other visible button may have a name containing 'English', 'தமிழ்', 'Dark mode' or 'Light mode'**,
    because E2E uses non-exact role names.
- **Text:**
  - 'SIMULATED DATA'; 'AI briefing'; '(Facility A)' in the briefing; 'Stockout (P50)'; 'Why?'.
  - 'Transfer approved', 'Transfer dispatched', 'Receipt confirmed', 'Transfer cancelled'.
  - 'Simulated outcome on simulated data' (visible **while** Impact is running).
  - 'OUTBREAK' on Models; the Command Centre description starts with 'District view'; dates in the format
    '16 Dec 2026'.
- **Roles:**
  - A list named 'Drivers' with at least 3 `li`.
  - A region named 'Constraint checks'.
  - A list named 'Proposal list' whose button items contain the medicine name and both facility names.
  - Articles named '{from} → {to}'.
  - Regions named /Dispatched/ and /Received/.
  - A switch named /Fever outbreak/.
  - On the medicine detail, the h1 contains 'Medicine X'.
  - TopRisks rows contain the text 'Medicine X' and the facility name.
- **Behaviour:**
  - Quick-switch still lands on the Command Centre.
  - Approve downloads the PDF immediately.
  - The tour never auto-starts.
  - No raw i18n keys or '{{' in Tamil.

## 5. Out of scope (and why)

| Dropped or changed | Reason |
|---|---|
| driver.js tour package | Replaced by the in-house docked guide (A4): no dependency, no overlay fighting Leaflet panes and drawers, survives route changes, keyboard-friendly. |
| Optimistic Approve with a 5 s Undo | Changes commit timing and audit semantics, and needs a keepalive flush on page hide and role switch. E2E expects the PDF immediately. Too risky before the deadline. |
| Quick-switch keeps the current page | Breaks the E2E `quickSwitch` helper and needs per-route permission rules. Replaced by NextStepCard (B8) and RelayTrack's 'Continue as' (C2). |
| Session sparklines in RiskCounter (new store and component) | Overlaps the ChangeDigest (D3), which tells the before/after story more directly. |
| Looping login animation; breathing "online" dot; looping RelayTrack dot | Calm control room: one-shot or static. |
| Map pan or fly-to on focus | Leaflet `_leaflet_pos` race (see FitBounds). Focus is dim + ring instead. |
| Placeholder dots in the map skeleton | The positions would be fake. |
| Renaming the '+1 day' aria-label | Breaks label-in-name (WCAG 2.5.3) and the E2E exact name. A tooltip only. |
| Fade on `<main>` after a language change | Low value. |
| Mutating actions in the palette (advance a day, switch role) | Mutations stay behind their visible controls. The palette is for navigation and preferences. |
| A separate 3-step Transfers stepper (critique 2) | Merged into RelayTrack (C2). |
| Keeping the amber "simulated" badge (critique 3) | Risk colours only for risk (2.4). A neutral chip, still always visible. |
| Moving the simulation chip into the Impact headline | It must stay visible while the run is pending (E2E and honesty). |
| Expiry sub-line and reset button inside the Scenario 0 card | Keeps the card calm. Expiry Radar and Scenario Lab cover them. |
| NextStepCard for Admin and Officer | It would push the hero below the fold, and the KPI card and queue already serve them. |
| Removing the login disclaimer line | Honesty costs nothing. |
| Zebra tables, new fonts or palettes, a dark-mode redesign | Beyond the token fixes in 2.1, not needed for the judge story. |
| Any new npm package | Not needed. Everything uses CSS, rAF, react-leaflet, Recharts and the native View Transitions API. |
| View Transitions glide on the Transfers board | Kept only as a stretch at the end of C3. |
