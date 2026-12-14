import tw from '@shared/locales/zh-TW/ui.json';
import us from '@shared/locales/en-US/ui.json';
import humor from '@shared/humor.json';
import demo from '@shared/demo.json';

export const languages = { 'zh-TW': '繁體中文', 'en-US': 'English' } as const;
export type Locale = keyof typeof languages;
type Messages = Record<keyof typeof tw, string>;
const catalogs: Record<Locale, Messages> = {'zh-TW': tw, 'en-US': us};
const preference = 'talk-human:locale';

export function resolveLocale(value?: string | null): Locale | undefined {
  const base = value?.toLowerCase().split(/[-_]/)[0];
  return base === 'en' ? 'en-US' : base === 'zh' ? 'zh-TW' : undefined;
}

function initialLocale(): Locale {
  if (typeof window === 'undefined') return 'zh-TW';
  const link = resolveLocale(new URLSearchParams(location.search).get('lang'));
  if (link) return link;
  try {
    const saved = resolveLocale(localStorage.getItem(preference));
    if (saved) return saved;
  } catch { /* Storage may be disabled. */ }
  return resolveLocale(navigator.language) ?? 'zh-TW';
}

export let locale = initialLocale();

export function setLocale(next: Locale) {
  locale = next;
  if (typeof document === 'undefined') return;
  document.documentElement.lang = next;
  try { localStorage.setItem(preference, next); } catch { /* In-memory only. */ }
  const url = new URL(location.href);
  url.searchParams.set('lang', next);
  history.replaceState(null, '', url);
}

export function t(key: keyof Messages, values: Record<string, string | number> = {}): string {
  return (catalogs[locale][key] ?? tw[key]).replace(/\{(\w+)\}/g, (token, id) =>
    Object.hasOwn(values, id) ? String(values[id]) : token
  );
}

export function inputLocale(value: string, fallback = locale): Locale {
  if (/\p{Script=Han}/u.test(value)) return 'zh-TW';
  return /[a-z]/i.test(value) ? 'en-US' : fallback;
}

export function roast(message: string, voice = locale): string {
  if (new RegExp(demo.boundary, 'i').test(message)) return humor.boundary[voice];
  const topic = humor.topics.find(item => new RegExp(item.pattern, 'i').test(message));
  return (topic ?? humor.fallback)[voice];
}
