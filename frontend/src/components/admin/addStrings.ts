// addStrings: registers page-specific UI strings (EN + Tamil) into the shared i18next "translation" namespace at
// import time, so the insight pages (Expiry, Scenario Lab, Impact, Models, Audit, Settings) do not have to edit the
// shared src/i18n/en.ts / ta.ts files. Deep-merges and never overwrites keys that already exist.
import i18n from '@/i18n'

type Tree = { [k: string]: string | Tree }

export function addStrings(en: Tree, ta: Tree) {
  i18n.addResourceBundle('en', 'translation', en, true, false)
  i18n.addResourceBundle('ta', 'translation', ta, true, false)
}
