// mapFocus: which facility the Command Centre map should spotlight while a briefing item is hovered or focused
// (UI-POLISH B6). Not persisted. NetworkPulse passes `focusId = hoverFacilityId ?? openId` to NetworkMap, which
// dims the other markers and rings this one (it never pans).
import { create } from 'zustand'

type MapFocusState = { hoverFacilityId: number | null; setHover: (id: number | null) => void }

export const useMapFocus = create<MapFocusState>()((set) => ({
  hoverFacilityId: null,
  setHover: (id) => set({ hoverFacilityId: id }),
}))
