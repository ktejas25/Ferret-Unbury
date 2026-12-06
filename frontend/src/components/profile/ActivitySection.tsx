import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Activity,
  AlertTriangle,
  ChevronLeft,
  ChevronRight,
  KeyRound,
  Link2,
  LogIn,
  RefreshCw,
  Search,
  ShieldCheck,
  Sliders,
  User,
} from 'lucide-react';
import { api } from '../../api/client';
import { AccountActivityResponse, UserPreferences } from '../../types';
import { BrandEmptyState } from '../BrandEmptyState';
import { formatUserDateTime } from '../../utils/preferences';

interface ActivitySectionProps {
  preferences?: UserPreferences;
}

const CATEGORIES = [
  { id: 'all', label: 'All Events' },
  { id: 'auth', label: 'Sign-Ins & Auth' },
  { id: 'security', label: 'Security' },
  { id: 'profile', label: 'Profile Updates' },
  { id: 'oauth', label: 'Connected Accounts' },
  { id: 'preferences', label: 'Preferences' },
];

const EVENT_TYPE_FILTERS = [
  { id: 'all', label: 'All Event Types' },
  { id: 'login_success', label: 'Successful Logins' },
  { id: 'login_failed', label: 'Failed Logins' },
  { id: 'password_changed', label: 'Password Changes' },
  { id: 'email_changed', label: 'Email Changes' },
  { id: 'profile_updated', label: 'Profile Updates' },
  { id: 'google_connected', label: 'Google Connected' },
  { id: 'google_disconnected', label: 'Google Disconnected' },
  { id: 'logout_all', label: 'All Devices Logout' },
];

export const ActivitySection: React.FC<ActivitySectionProps> = ({ preferences }) => {
  const [page, setPage] = useState(1);
  const [category, setCategory] = useState('all');
  const [eventType, setEventType] = useState('all');
  const [search, setSearch] = useState('');

  const { data, isLoading, isFetching, refetch } = useQuery<AccountActivityResponse>({
    queryKey: ['accountActivity', page, category, eventType, search],
    queryFn: () =>
      api.getAccountActivity({
        page,
        page_size: 12,
        category,
        event_type: eventType,
        search: search.trim() || undefined,
      }),
  });

  const getEventBadge = (evType: string, cat: string) => {
    if (evType === 'login_failed') {
      return {
        Icon: AlertTriangle,
        badgeClass: 'bg-rose-500/10 text-rose-300 border-rose-500/30',
        iconClass: 'text-rose-400',
      };
    }
    if (cat === 'auth' || evType === 'login_success') {
      return {
        Icon: LogIn,
        badgeClass: 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30',
        iconClass: 'text-emerald-400',
      };
    }
    if (cat === 'oauth') {
      return {
        Icon: Link2,
        badgeClass: 'bg-indigo-500/10 text-indigo-300 border-indigo-500/30',
        iconClass: 'text-indigo-400',
      };
    }
    if (cat === 'profile') {
      return {
        Icon: User,
        badgeClass: 'bg-violet-500/10 text-violet-300 border-violet-500/30',
        iconClass: 'text-violet-400',
      };
    }
    if (cat === 'preferences') {
      return {
        Icon: Sliders,
        badgeClass: 'bg-cyan-500/10 text-cyan-300 border-cyan-500/30',
        iconClass: 'text-cyan-400',
      };
    }
    if (evType.includes('password') || evType.includes('two_factor')) {
      return {
        Icon: KeyRound,
        badgeClass: 'bg-amber-500/10 text-amber-300 border-amber-500/30',
        iconClass: 'text-amber-400',
      };
    }
    return {
      Icon: ShieldCheck,
      badgeClass: 'bg-slate-800 text-slate-300 border-slate-700',
      iconClass: 'text-slate-400',
    };
  };

  return (
    <div className="space-y-5 animate-fade-in">
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800/70 pb-4">
          <div>
            <h3 className="text-sm font-bold text-slate-100 flex items-center gap-2">
              <Activity className="w-4 h-4 text-violet-400" />
              <span>Account Security &amp; Profile Activity</span>
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Audit trail of logins, failed sign-in attempts, password/email updates, and Google account links.
            </p>
          </div>
          <button
            type="button"
            onClick={() => refetch()}
            className="px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 hover:bg-slate-800 text-xs text-slate-300 flex items-center gap-1.5 self-start"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isFetching ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
        </div>

        {/* Category Filter Pills */}
        <div className="flex flex-wrap items-center gap-2">
          {CATEGORIES.map((cat) => (
            <button
              key={cat.id}
              type="button"
              onClick={() => {
                setCategory(cat.id);
                setPage(1);
              }}
              className={`px-3 py-1.5 rounded-xl text-xs font-medium transition ${
                category === cat.id
                  ? 'bg-violet-600 text-white shadow'
                  : 'bg-slate-950/70 border border-slate-800 text-slate-400 hover:text-slate-200'
              }`}
            >
              {cat.label}
            </button>
          ))}
        </div>

        {/* Search & Event Type Filters */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder="Search description or IP address..."
              className="w-full pl-9 pr-3.5 py-2 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
          </div>

          <select
            value={eventType}
            onChange={(e) => {
              setEventType(e.target.value);
              setPage(1);
            }}
            aria-label="Filter by event type"
            className="w-full px-3.5 py-2 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
          >
            {EVENT_TYPE_FILTERS.map((ev) => (
              <option key={ev.id} value={ev.id}>
                {ev.label}
              </option>
            ))}
          </select>
        </div>

        {/* Activity Timeline */}
        {isLoading ? (
          <div className="space-y-3">
            {[1, 2, 3, 4].map((i) => (
              <div key={i} className="h-16 rounded-xl bg-slate-800/40 animate-pulse" />
            ))}
          </div>
        ) : !data || data.items.length === 0 ? (
          <BrandEmptyState
            title="No matching account activity"
            message="Try adjusting your category or search filter to see older account events."
          />
        ) : (
          <div className="divide-y divide-slate-800/60 border border-slate-800/80 rounded-xl overflow-hidden bg-slate-950/50">
            {data.items.map((item) => {
              const { Icon, badgeClass, iconClass } = getEventBadge(item.event_type, item.category);
              return (
                <div
                  key={item.id}
                  className="p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:bg-slate-900/50 transition-colors"
                >
                  <div className="flex items-start gap-3 min-w-0">
                    <div className="p-2 rounded-xl bg-slate-900 border border-slate-800 shrink-0 mt-0.5">
                      <Icon className={`w-4 h-4 ${iconClass}`} />
                    </div>
                    <div className="min-w-0 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-semibold text-slate-100">{item.description}</span>
                        <span className={`px-2 py-0.5 rounded-full text-[10px] font-mono border ${badgeClass}`}>
                          {item.event_type.replace(/_/g, ' ')}
                        </span>
                      </div>
                      <div className="text-[11px] font-mono text-slate-400 flex flex-wrap items-center gap-x-3 gap-y-0.5">
                        <span>{item.device_summary}</span>
                        {item.ip_address && <span>IP: {item.ip_address}</span>}
                      </div>
                    </div>
                  </div>

                  <div className="text-[11px] font-mono text-slate-400 shrink-0 whitespace-nowrap pl-11 sm:pl-0">
                    {formatUserDateTime(item.created_at, preferences)}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* Pagination */}
        {data && data.total > 0 && (
          <div className="flex flex-col sm:flex-row items-center justify-between gap-3 pt-2 text-xs text-slate-400">
            <span className="font-mono">
              Showing page {data.page} of {data.total_pages} ({data.total} total event{data.total === 1 ? '' : 's'})
            </span>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 hover:bg-slate-800 disabled:opacity-40 flex items-center gap-1"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Previous</span>
              </button>
              <button
                type="button"
                disabled={page >= data.total_pages}
                onClick={() => setPage((p) => p + 1)}
                className="px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 hover:bg-slate-800 disabled:opacity-40 flex items-center gap-1"
              >
                <span>Next</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
