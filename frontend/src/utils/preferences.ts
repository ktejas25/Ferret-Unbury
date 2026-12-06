import { UserPreferences } from '../types';

export const DEFAULT_USER_PREFERENCES: Omit<UserPreferences, 'updated_at'> = {
  language: 'en',
  theme: 'dark',
  date_format: 'YYYY-MM-DD',
  time_format: '24h',
  timezone: 'UTC',
  email_notifications: true,
  security_alerts: true,
  product_updates: false,
  default_dashboard_view: 'overview',
  compact_mode: false,
  items_per_page: 24,
};

const THEME_STORAGE_KEY = 'ferret_theme_preference';

export function resolveEffectiveTheme(theme: 'light' | 'dark' | 'system'): 'light' | 'dark' {
  if (theme === 'light' || theme === 'dark') return theme;
  if (typeof window !== 'undefined' && window.matchMedia) {
    return window.matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark';
  }
  return 'dark';
}

export function applyThemePreference(theme: 'light' | 'dark' | 'system', compactMode?: boolean): void {
  if (typeof document === 'undefined') return;
  const effective = resolveEffectiveTheme(theme);
  const root = document.documentElement;
  root.classList.remove('light', 'dark');
  root.classList.add(effective);
  root.dataset.theme = effective;
  if (compactMode !== undefined) {
    root.classList.toggle('compact-ui', compactMode);
  }
  try {
    localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // ignore storage quota errors
  }
}

export function getInitialStoredTheme(): 'light' | 'dark' | 'system' {
  try {
    const val = localStorage.getItem(THEME_STORAGE_KEY);
    if (val === 'light' || val === 'dark' || val === 'system') return val;
  } catch {
    // ignore
  }
  return 'dark';
}

export function formatUserDateTime(
  value: string | null | undefined,
  prefs?: Partial<UserPreferences>,
  includeTime: boolean = true
): string {
  if (!value) return 'Never';
  const normalized = value.endsWith('Z') || value.includes('+') ? value : `${value}Z`;
  const dt = new Date(normalized);
  if (Number.isNaN(dt.getTime())) return String(value);

  const tz = prefs?.timezone || 'UTC';
  const dateFmt = prefs?.date_format || 'YYYY-MM-DD';
  const hour12 = prefs?.time_format === '12h';

  const parts: Record<string, string> = {};
  try {
    const formatter = new Intl.DateTimeFormat('en-US', {
      timeZone: tz,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12,
    });
    for (const p of formatter.formatToParts(dt)) {
      parts[p.type] = p.value;
    }
  } catch {
    const formatter = new Intl.DateTimeFormat('en-US', {
      timeZone: 'UTC',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12,
    });
    for (const p of formatter.formatToParts(dt)) {
      parts[p.type] = p.value;
    }
  }

  const yyyy = parts.year || String(dt.getUTCFullYear());
  const mm = parts.month || String(dt.getUTCMonth() + 1).padStart(2, '0');
  const dd = parts.day || String(dt.getUTCDate()).padStart(2, '0');

  let datePart = `${yyyy}-${mm}-${dd}`;
  if (dateFmt === 'MM/DD/YYYY') {
    datePart = `${mm}/${dd}/${yyyy}`;
  } else if (dateFmt === 'DD/MM/YYYY') {
    datePart = `${dd}/${mm}/${yyyy}`;
  } else if (dateFmt === 'MMM D, YYYY') {
    try {
      datePart = new Intl.DateTimeFormat('en-US', {
        timeZone: tz,
        month: 'short',
        day: 'numeric',
        year: 'numeric',
      }).format(dt);
    } catch {
      datePart = `${yyyy}-${mm}-${dd}`;
    }
  }

  if (!includeTime) return datePart;

  const hh = parts.hour || '00';
  const min = parts.minute || '00';
  const dayPeriod = hour12 && parts.dayPeriod ? ` ${parts.dayPeriod}` : '';
  return `${datePart} ${hh}:${min}${dayPeriod}`;
}

export const COMMON_TIMEZONES = [
  'UTC',
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Los_Angeles',
  'America/Toronto',
  'America/Sao_Paulo',
  'Europe/London',
  'Europe/Paris',
  'Europe/Berlin',
  'Europe/Amsterdam',
  'Asia/Dubai',
  'Asia/Kolkata',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Asia/Seoul',
  'Australia/Sydney',
  'Pacific/Auckland',
];

export const COMMON_COUNTRIES = [
  'United States',
  'Canada',
  'United Kingdom',
  'Germany',
  'France',
  'India',
  'Singapore',
  'Australia',
  'Japan',
  'Netherlands',
  'Brazil',
  'Other',
];

export const LANGUAGE_OPTIONS = [
  { code: 'en', label: 'English (US)' },
  { code: 'en-GB', label: 'English (UK)' },
  { code: 'es', label: 'Español' },
  { code: 'fr', label: 'Français' },
  { code: 'de', label: 'Deutsch' },
  { code: 'ja', label: '日本語' },
  { code: 'hi', label: 'हिन्दी' },
];
