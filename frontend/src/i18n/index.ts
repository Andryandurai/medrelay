// i18n: EN + Tamil UI strings (Hindi UI strings are cut, plan 0.4; explanations still accept lang=hi).
// Language is persisted in localStorage 'medrelay-lang' and mirrored to <html lang>.
// Add strings to BOTH en and ta below; pages may add their own namespaced keys (e.g. 'expiry.*').
import i18n from 'i18next'
import { initReactI18next } from 'react-i18next'
import { en } from './en'
import { ta } from './ta'

export const LANGS = [
  { code: 'en', label: 'English', short: 'EN' },
  { code: 'ta', label: 'தமிழ்', short: 'தமிழ்' },
] as const
export type UiLang = (typeof LANGS)[number]['code']

const LANG_KEY = 'medrelay-lang'

function savedLang(): UiLang {
  try {
    const v = localStorage.getItem(LANG_KEY)
    return v === 'ta' ? 'ta' : 'en'
  } catch {
    return 'en'
  }
}

void i18n.use(initReactI18next).init({
  resources: { en: { translation: en }, ta: { translation: ta } },
  lng: savedLang(),
  fallbackLng: 'en',
  supportedLngs: ['en', 'ta'],
  interpolation: { escapeValue: false },
  returnNull: false,
  showSupportNotice: false,
})

i18n.on('languageChanged', (lng) => {
  try {
    localStorage.setItem(LANG_KEY, lng)
  } catch {
    /* ignore */
  }
  if (typeof document !== 'undefined') document.documentElement.lang = lng
})
if (typeof document !== 'undefined') document.documentElement.lang = i18n.language

export function setLanguage(lng: UiLang) {
  return i18n.changeLanguage(lng)
}

export default i18n
