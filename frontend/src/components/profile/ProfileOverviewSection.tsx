import React from 'react';
import {
  CheckCircle2,
  Clock,
  Globe,
  HardDrive,
  KeyRound,
  Mail,
  ShieldCheck,
  ShieldAlert,
  User,
  Calendar,
  Edit3,
  Link2,
  Sliders,
} from 'lucide-react';
import { FullUserProfile, GoogleConnectionStatus, UserPreferences } from '../../types';
import { UserAvatar } from '../UserAvatar';
import { formatUserDateTime } from '../../utils/preferences';

interface ProfileOverviewSectionProps {
  profile: FullUserProfile;
  preferences?: UserPreferences;
  googleStatus?: GoogleConnectionStatus;
  onNavigateSection: (section: 'personal' | 'security' | 'connected' | 'preferences' | 'activity') => void;
}

export const ProfileOverviewSection: React.FC<ProfileOverviewSectionProps> = ({
  profile,
  preferences,
  googleStatus,
  onNavigateSection,
}) => {
  const formatProviderLabel = (provider: string) => {
    const parts = (provider || 'local').split(',').map((p) => p.trim()).filter(Boolean);
    const labels: string[] = [];
    if (parts.includes('local')) labels.push('Email & Password');
    if (parts.includes('google')) labels.push('Google OIDC');
    return labels.length ? labels.join(' + ') : 'Standard';
  };

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Hero Profile Summary Card */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-6">
          <div className="flex items-start sm:items-center gap-4">
            <UserAvatar
              fullName={profile.full_name}
              email={profile.email}
              avatarUrl={profile.avatar_url}
              size="xl"
              className="ring-2 ring-violet-500/30 shadow-lg"
            />
            <div className="space-y-1.5 min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-xl font-bold text-slate-100 tracking-tight truncate">
                  {profile.full_name}
                </h2>
                <span className="px-2.5 py-0.5 rounded-full text-[10px] font-mono uppercase tracking-wider bg-violet-500/15 text-violet-300 border border-violet-500/30">
                  {profile.role}
                </span>
                <span
                  className={`px-2.5 py-0.5 rounded-full text-[10px] font-mono uppercase tracking-wider border ${
                    profile.is_active
                      ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                      : 'bg-rose-500/10 text-rose-300 border-rose-500/30'
                  }`}
                >
                  {profile.is_active ? 'Active' : 'Inactive'}
                </span>
              </div>

              <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400">
                <span className="font-mono text-slate-300">
                  {profile.username ? `@${profile.username}` : 'No username set'}
                </span>
                <span className="flex items-center gap-1.5">
                  <Mail className="w-3.5 h-3.5 text-slate-500" />
                  <span>{profile.email}</span>
                  {profile.email_verified ? (
                    <span className="inline-flex items-center gap-1 text-[10px] font-mono text-emerald-400 bg-emerald-500/10 px-1.5 py-0.5 rounded border border-emerald-500/25">
                      <CheckCircle2 className="w-3 h-3" />
                      Verified
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-[10px] font-mono text-amber-400 bg-amber-500/10 px-1.5 py-0.5 rounded border border-amber-500/25">
                      Unverified
                    </span>
                  )}
                </span>
              </div>

              {profile.bio && (
                <p className="text-xs text-slate-300/90 max-w-2xl leading-relaxed pt-1">
                  {profile.bio}
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => onNavigateSection('personal')}
              className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold flex items-center gap-1.5 shadow-lg shadow-violet-950/40 transition"
            >
              <Edit3 className="w-3.5 h-3.5" />
              <span>Edit Profile</span>
            </button>
            <button
              type="button"
              onClick={() => onNavigateSection('security')}
              className="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium flex items-center gap-1.5 border border-slate-700/70 transition"
            >
              <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
              <span>Security</span>
            </button>
          </div>
        </div>
      </div>

      {/* Account Identity & Audit Metadata Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        <div className="p-4 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-1.5">
          <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-slate-400">
            <User className="w-3.5 h-3.5 text-violet-400" />
            <span>Authentication Method</span>
          </div>
          <p className="text-sm font-semibold text-slate-100">{formatProviderLabel(profile.auth_provider)}</p>
          <p className="text-[11px] text-slate-400">
            Account Type: <span className="text-slate-200 capitalize">{profile.role}</span>
          </p>
        </div>

        <div className="p-4 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-1.5">
          <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-slate-400">
            <Calendar className="w-3.5 h-3.5 text-indigo-400" />
            <span>Account Created</span>
          </div>
          <p className="text-sm font-semibold text-slate-100 font-mono">
            {formatUserDateTime(profile.created_at, preferences)}
          </p>
          <p className="text-[11px] text-slate-400">
            Last profile update: <span className="font-mono text-slate-300">{formatUserDateTime(profile.last_profile_update_at || profile.updated_at, preferences)}</span>
          </p>
        </div>

        <div className="p-4 rounded-2xl bg-slate-900/70 border border-slate-800/80 space-y-1.5">
          <div className="flex items-center gap-2 text-[11px] font-mono uppercase tracking-wider text-slate-400">
            <Clock className="w-3.5 h-3.5 text-emerald-400" />
            <span>Last Login</span>
          </div>
          <p className="text-sm font-semibold text-slate-100 font-mono">
            {formatUserDateTime(profile.last_login_at, preferences)}
          </p>
          <p className="text-[11px] text-slate-400">
            IP: <span className="font-mono text-slate-300">{profile.last_login_ip || 'Current session'}</span>
          </p>
        </div>
      </div>

      {/* Security & Integrations Quick Status */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80 flex flex-col justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-200 flex items-center gap-2">
                <KeyRound className="w-4 h-4 text-violet-400" />
                <span>Login Protection</span>
              </span>
              {profile.two_factor_enabled || profile.otp_login_enabled ? (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                  Protected
                </span>
              ) : (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/10 text-amber-300 border border-amber-500/30">
                  Basic
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400 leading-relaxed">
              Email OTP: <span className="text-slate-200">{profile.otp_login_enabled ? 'Enabled' : 'Disabled'}</span>
              {' • '}
              Authenticator 2FA: <span className="text-slate-200">{profile.two_factor_enabled ? 'Enabled' : 'Off'}</span>
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigateSection('security')}
            className="text-xs text-violet-400 hover:text-violet-300 font-medium text-left"
          >
            Manage security settings &rarr;
          </button>
        </div>

        <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80 flex flex-col justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-200 flex items-center gap-2">
                <HardDrive className="w-4 h-4 text-indigo-400" />
                <span>Google Drive</span>
              </span>
              {googleStatus?.connected ? (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                  Connected
                </span>
              ) : googleStatus?.needs_reconnect ? (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/10 text-amber-300 border border-amber-500/30">
                  Reconnect
                </span>
              ) : (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-slate-800 text-slate-400 border border-slate-700">
                  Not Linked
                </span>
              )}
            </div>
            <p className="text-xs text-slate-400 truncate">
              {googleStatus?.google_account_email || 'Link Google Drive to save documents directly.'}
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigateSection('connected')}
            className="text-xs text-violet-400 hover:text-violet-300 font-medium text-left flex items-center gap-1"
          >
            <Link2 className="w-3.5 h-3.5" />
            <span>Manage connected accounts &rarr;</span>
          </button>
        </div>

        <div className="p-5 rounded-2xl bg-slate-900/70 border border-slate-800/80 flex flex-col justify-between gap-4">
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-200 flex items-center gap-2">
                <Globe className="w-4 h-4 text-cyan-400" />
                <span>Locale &amp; Preferences</span>
              </span>
              <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-slate-800 text-slate-300 border border-slate-700 capitalize">
                {preferences?.theme || 'dark'}
              </span>
            </div>
            <p className="text-xs text-slate-400">
              Timezone: <span className="text-slate-200 font-mono">{profile.timezone || 'UTC'}</span>
              {profile.country ? ` • ${profile.country}` : ''}
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigateSection('preferences')}
            className="text-xs text-violet-400 hover:text-violet-300 font-medium text-left flex items-center gap-1"
          >
            <Sliders className="w-3.5 h-3.5" />
            <span>Customize preferences &rarr;</span>
          </button>
        </div>
      </div>

      {!profile.has_password && (
        <div className="p-4 rounded-2xl bg-amber-500/10 border border-amber-500/30 flex items-start gap-3 text-xs text-amber-200">
          <ShieldAlert className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
          <div className="flex-1">
            <p className="font-semibold">Signed in via Google without a local password</p>
            <p className="text-amber-200/80 mt-0.5">
              You can set a local password in Account Security if you also want to sign in with email &amp; OTP.
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigateSection('security')}
            className="px-3 py-1.5 rounded-lg bg-amber-500/20 hover:bg-amber-500/30 text-amber-200 font-semibold shrink-0"
          >
            Set Password
          </button>
        </div>
      )}
    </div>
  );
};
