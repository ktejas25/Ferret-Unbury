import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Bell,
  CheckCircle2,
  LayoutDashboard,
  Loader2,
  Monitor,
  Moon,
  Save,
  Sun,
  Globe,
} from 'lucide-react';
import { api, getErrorMessage } from '../../api/client';
import { UserPreferences } from '../../types';
import {
  applyThemePreference,
  COMMON_TIMEZONES,
  DEFAULT_USER_PREFERENCES,
  LANGUAGE_OPTIONS,
} from '../../utils/preferences';

interface PreferencesSectionProps {
  preferences: UserPreferences;
  onPreferencesUpdated: (updated: UserPreferences) => void;
}

export const PreferencesSection: React.FC<PreferencesSectionProps> = ({
  preferences,
  onPreferencesUpdated,
}) => {
  const [form, setForm] = useState<Omit<UserPreferences, 'updated_at'>>({
    ...DEFAULT_USER_PREFERENCES,
    ...preferences,
  });
  const [isSaving, setIsSaving] = useState(false);
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  useEffect(() => {
    setForm({
      language: preferences.language,
      theme: preferences.theme,
      date_format: preferences.date_format,
      time_format: preferences.time_format,
      timezone: preferences.timezone,
      email_notifications: preferences.email_notifications,
      security_alerts: preferences.security_alerts,
      product_updates: preferences.product_updates,
      default_dashboard_view: preferences.default_dashboard_view,
      compact_mode: preferences.compact_mode,
      items_per_page: preferences.items_per_page,
    });
  }, [preferences]);

  const handleThemeSelect = (theme: 'light' | 'dark' | 'system') => {
    setForm((prev) => ({ ...prev, theme }));
    applyThemePreference(theme, form.compact_mode);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);
    setIsSaving(true);
    try {
      const updated = await api.updateUserPreferences(form);
      applyThemePreference(updated.theme, updated.compact_mode);
      onPreferencesUpdated(updated);
      setBanner({ type: 'success', message: 'Application preferences saved and applied.' });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to save preferences.') });
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <form onSubmit={handleSave} className="space-y-6 animate-fade-in">
      {banner && (
        <div
          className={`p-4 rounded-2xl border text-xs flex items-center justify-between gap-3 ${
            banner.type === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
              : 'bg-rose-500/10 border-rose-500/30 text-rose-300'
          }`}
        >
          <div className="flex items-center gap-2.5">
            {banner.type === 'success' ? (
              <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-400" />
            ) : (
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-400" />
            )}
            <span>{banner.message}</span>
          </div>
          <button type="button" onClick={() => setBanner(null)} className="text-slate-400 hover:text-slate-200">
            Dismiss
          </button>
        </div>
      )}

      {/* Theme Selector */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
        <div>
          <h3 className="text-sm font-bold text-slate-100">Appearance &amp; Theme</h3>
          <p className="text-xs text-slate-400 mt-0.5">
            Choose how Ferret-Unbury looks across your desktop and web sessions.
          </p>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
          {[
            { id: 'dark' as const, label: 'Dark Mode', desc: 'Deep slate workspace', icon: Moon },
            { id: 'light' as const, label: 'Light Mode', desc: 'High-clarity daylight UI', icon: Sun },
            { id: 'system' as const, label: 'System Default', desc: 'Sync with OS preference', icon: Monitor },
          ].map((opt) => {
            const Icon = opt.icon;
            const selected = form.theme === opt.id;
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => handleThemeSelect(opt.id)}
                className={`p-4 rounded-xl border text-left transition flex items-start gap-3 ${
                  selected
                    ? 'bg-violet-600/15 border-violet-500/60 text-slate-100 shadow-sm'
                    : 'bg-slate-950/60 border-slate-800 text-slate-400 hover:border-slate-700 hover:text-slate-200'
                }`}
              >
                <Icon className={`w-4 h-4 mt-0.5 shrink-0 ${selected ? 'text-violet-400' : 'text-slate-500'}`} />
                <div>
                  <div className="font-semibold">{opt.label}</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">{opt.desc}</div>
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* Language & Date/Time Formatting */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
        <div className="flex items-center gap-2">
          <Globe className="w-4 h-4 text-violet-400" />
          <h3 className="text-sm font-bold text-slate-100">Language, Date &amp; Time</h3>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label htmlFor="pref-language" className="block font-semibold text-slate-200 mb-1.5">
              Application Language
            </label>
            <select
              id="pref-language"
              value={form.language}
              onChange={(e) => setForm({ ...form, language: e.target.value })}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              {LANGUAGE_OPTIONS.map((lang) => (
                <option key={lang.code} value={lang.code}>
                  {lang.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="pref-timezone" className="block font-semibold text-slate-200 mb-1.5">
              Display Time Zone
            </label>
            <select
              id="pref-timezone"
              value={form.timezone}
              onChange={(e) => setForm({ ...form, timezone: e.target.value })}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              {COMMON_TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="pref-date-format" className="block font-semibold text-slate-200 mb-1.5">
              Date Format
            </label>
            <select
              id="pref-date-format"
              value={form.date_format}
              onChange={(e) => setForm({ ...form, date_format: e.target.value as UserPreferences['date_format'] })}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              <option value="YYYY-MM-DD">YYYY-MM-DD (2026-12-06)</option>
              <option value="MM/DD/YYYY">MM/DD/YYYY (12/06/2026)</option>
              <option value="DD/MM/YYYY">DD/MM/YYYY (06/12/2026)</option>
              <option value="MMM D, YYYY">MMM D, YYYY (Dec 6, 2026)</option>
            </select>
          </div>

          <div>
            <label htmlFor="pref-time-format" className="block font-semibold text-slate-200 mb-1.5">
              Time Format
            </label>
            <select
              id="pref-time-format"
              value={form.time_format}
              onChange={(e) => setForm({ ...form, time_format: e.target.value as '12h' | '24h' })}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              <option value="24h">24-hour (16:30)</option>
              <option value="12h">12-hour (4:30 PM)</option>
            </select>
          </div>
        </div>
      </div>

      {/* Notification Preferences */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
        <div className="flex items-center gap-2">
          <Bell className="w-4 h-4 text-violet-400" />
          <h3 className="text-sm font-bold text-slate-100">Notifications &amp; Security Alerts</h3>
        </div>

        <div className="space-y-3 text-xs">
          {[
            {
              key: 'email_notifications' as const,
              title: 'Email Notifications',
              desc: 'Receive workspace summaries, Drive upload status digests, and account updates.',
            },
            {
              key: 'security_alerts' as const,
              title: 'Security Alerts',
              desc: 'Send email alerts when a new sign-in or sensitive security change occurs.',
            },
            {
              key: 'product_updates' as const,
              title: 'Product Updates & Tips',
              desc: 'Occasional release notes for Ferret-Unbury intelligence features.',
            },
          ].map((item) => {
            const enabled = form[item.key];
            return (
              <div
                key={item.key}
                className="p-4 rounded-xl bg-slate-950/60 border border-slate-800/80 flex items-center justify-between gap-4"
              >
                <div>
                  <div className="font-semibold text-slate-200">{item.title}</div>
                  <div className="text-[11px] text-slate-400 mt-0.5">{item.desc}</div>
                </div>
                <button
                  type="button"
                  role="switch"
                  aria-checked={enabled}
                  onClick={() => setForm({ ...form, [item.key]: !enabled })}
                  className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors ${
                    enabled ? 'bg-violet-600' : 'bg-slate-800'
                  }`}
                >
                  <span
                    className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow transition ${
                      enabled ? 'translate-x-5' : 'translate-x-0'
                    }`}
                  />
                </button>
              </div>
            );
          })}
        </div>
      </div>

      {/* Default Dashboard Preferences */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
        <div className="flex items-center gap-2">
          <LayoutDashboard className="w-4 h-4 text-indigo-400" />
          <h3 className="text-sm font-bold text-slate-100">Default Dashboard Preferences</h3>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label htmlFor="pref-default-view" className="block font-semibold text-slate-200 mb-1.5">
              Default Landing Page
            </label>
            <select
              id="pref-default-view"
              value={form.default_dashboard_view}
              onChange={(e) =>
                setForm({
                  ...form,
                  default_dashboard_view: e.target.value as UserPreferences['default_dashboard_view'],
                })
              }
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              <option value="overview">Overview Dashboard</option>
              <option value="search">Smart Search</option>
              <option value="documents">All Documents Library</option>
              <option value="assistant">AI Assistant</option>
              <option value="analytics">Analytics &amp; Diagnostics</option>
            </select>
          </div>

          <div>
            <label htmlFor="pref-items-per-page" className="block font-semibold text-slate-200 mb-1.5">
              Default Items Per Page
            </label>
            <select
              id="pref-items-per-page"
              value={form.items_per_page}
              onChange={(e) => setForm({ ...form, items_per_page: Number(e.target.value) })}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              <option value={12}>12 items</option>
              <option value={24}>24 items</option>
              <option value={48}>48 items</option>
              <option value={96}>96 items</option>
            </select>
          </div>
        </div>

        <div className="p-4 rounded-xl bg-slate-950/60 border border-slate-800/80 flex items-center justify-between gap-4 text-xs">
          <div>
            <div className="font-semibold text-slate-200">Compact Layout Density</div>
            <div className="text-[11px] text-slate-400 mt-0.5">
              Reduce vertical spacing for higher information density in tables and lists.
            </div>
          </div>
          <button
            type="button"
            role="switch"
            aria-checked={form.compact_mode}
            onClick={() => setForm({ ...form, compact_mode: !form.compact_mode })}
            className={`relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full border-2 border-transparent transition-colors ${
              form.compact_mode ? 'bg-violet-600' : 'bg-slate-800'
            }`}
          >
            <span
              className={`pointer-events-none inline-block h-5 w-5 transform rounded-full bg-white shadow transition ${
                form.compact_mode ? 'translate-x-5' : 'translate-x-0'
              }`}
            />
          </button>
        </div>

        <div className="flex justify-end pt-3 border-t border-slate-800/70">
          <button
            type="submit"
            disabled={isSaving}
            className="px-5 py-2.5 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-2 shadow-lg transition"
          >
            {isSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
            <span>Save Preferences</span>
          </button>
        </div>
      </div>
    </form>
  );
};
