import React, { useEffect, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Link2,
  ShieldCheck,
  Sliders,
  User,
  UserCircle2,
} from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import { FullUserProfile, GoogleConnectionStatus, UserPreferences } from '../types';
import { UserAvatar } from '../components/UserAvatar';
import { ProfileOverviewSection } from '../components/profile/ProfileOverviewSection';
import { PersonalInfoSection } from '../components/profile/PersonalInfoSection';
import { SecuritySection } from '../components/profile/SecuritySection';
import { ConnectedAccountsSection } from '../components/profile/ConnectedAccountsSection';
import { PreferencesSection } from '../components/profile/PreferencesSection';
import { ActivitySection } from '../components/profile/ActivitySection';
import { DEFAULT_USER_PREFERENCES, applyThemePreference } from '../utils/preferences';

export type ProfileSectionId =
  | 'overview'
  | 'personal'
  | 'security'
  | 'connected'
  | 'preferences'
  | 'activity';

const SECTION_ITEMS: Array<{
  id: ProfileSectionId;
  label: string;
  description: string;
  icon: React.FC<{ className?: string }>;
}> = [
  { id: 'overview', label: 'Profile Overview', description: 'Account identity & summary', icon: UserCircle2 },
  { id: 'personal', label: 'Personal Information', description: 'Name, username, photo & email', icon: User },
  { id: 'security', label: 'Account Security', description: 'Password, OTP, 2FA & sessions', icon: ShieldCheck },
  { id: 'connected', label: 'Connected Accounts', description: 'Google Drive & permissions', icon: Link2 },
  { id: 'preferences', label: 'Preferences', description: 'Theme, language & notifications', icon: Sliders },
  { id: 'activity', label: 'Account Activity', description: 'Logins & security audit log', icon: Activity },
];

const VALID_SECTIONS = new Set<ProfileSectionId>([
  'overview',
  'personal',
  'security',
  'connected',
  'preferences',
  'activity',
]);

function getInitialSectionFromUrl(): ProfileSectionId {
  const params = new URLSearchParams(window.location.search);
  const sec = params.get('section') as ProfileSectionId | null;
  if (sec && VALID_SECTIONS.has(sec)) return sec;
  return 'overview';
}

interface ProfilePageProps {
  initialSection?: ProfileSectionId;
  onUserProfileSynced?: (profile: FullUserProfile) => void;
  onPreferencesSynced?: (prefs: UserPreferences) => void;
  onSignedOut: () => void;
}

export const ProfilePage: React.FC<ProfilePageProps> = ({
  initialSection,
  onUserProfileSynced,
  onPreferencesSynced,
  onSignedOut,
}) => {
  const queryClient = useQueryClient();
  const [activeSection, setActiveSection] = useState<ProfileSectionId>(
    initialSection || getInitialSectionFromUrl()
  );
  const [oauthBanner, setOauthBanner] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  useEffect(() => {
    if (initialSection && VALID_SECTIONS.has(initialSection)) {
      setActiveSection(initialSection);
    }
  }, [initialSection]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const sec = params.get('section') as ProfileSectionId | null;
    if (sec && VALID_SECTIONS.has(sec)) {
      setActiveSection(sec);
    }
    const oauthResult = params.get('oauth');
    const reason = params.get('reason');
    if (oauthResult === 'connected') {
      setActiveSection('connected');
      setOauthBanner({
        type: 'success',
        message: 'Google Drive connected successfully.',
      });
      params.delete('oauth');
      params.delete('reason');
      const qs = params.toString();
      window.history.replaceState({}, '', qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
    } else if (oauthResult === 'error') {
      setActiveSection('connected');
      setOauthBanner({
        type: 'error',
        message: reason || 'Could not complete Google Drive connection.',
      });
      params.delete('oauth');
      params.delete('reason');
      const qs = params.toString();
      window.history.replaceState({}, '', qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
    }
  }, []);

  const {
    data: profile,
    isLoading: isProfileLoading,
    error: profileError,
    refetch: refetchProfile,
  } = useQuery<FullUserProfile>({
    queryKey: ['userProfileFull'],
    queryFn: () => api.getProfile(),
  });

  const { data: preferences } = useQuery<UserPreferences>({
    queryKey: ['userPreferences'],
    queryFn: () => api.getUserPreferences(),
  });

  const { data: googleStatus } = useQuery<GoogleConnectionStatus>({
    queryKey: ['googleConnectionStatus'],
    queryFn: () => api.getGoogleStatus(),
  });

  const selectSection = (section: ProfileSectionId) => {
    setActiveSection(section);
    const params = new URLSearchParams(window.location.search);
    if (section === 'overview') {
      params.delete('section');
    } else {
      params.set('section', section);
    }
    const qs = params.toString();
    const target = qs ? `/profile?${qs}` : '/profile';
    if (window.location.pathname + window.location.search !== target) {
      window.history.replaceState({}, '', target);
    }
  };

  const handleProfileUpdated = (updated: FullUserProfile) => {
    queryClient.setQueryData(['userProfileFull'], updated);
    queryClient.invalidateQueries({ queryKey: ['accountActivity'] });
    if (onUserProfileSynced) {
      onUserProfileSynced(updated);
    }
  };

  const handlePreferencesUpdated = (updated: UserPreferences) => {
    queryClient.setQueryData(['userPreferences'], updated);
    queryClient.invalidateQueries({ queryKey: ['accountActivity'] });
    applyThemePreference(updated.theme, updated.compact_mode);
    if (onPreferencesSynced) {
      onPreferencesSynced(updated);
    }
  };

  const effectivePrefs: UserPreferences = preferences || {
    ...DEFAULT_USER_PREFERENCES,
  };

  if (isProfileLoading) {
    return (
      <div className="p-6 lg:p-8 max-w-6xl mx-auto w-full space-y-6">
        <div className="h-24 rounded-2xl bg-slate-900/70 border border-slate-800/80 animate-pulse" />
        <div className="flex flex-col lg:flex-row gap-6">
          <div className="lg:w-64 h-72 rounded-2xl bg-slate-900/70 border border-slate-800/80 animate-pulse shrink-0" />
          <div className="flex-1 space-y-4">
            <div className="h-44 rounded-2xl bg-slate-900/70 border border-slate-800/80 animate-pulse" />
            <div className="h-56 rounded-2xl bg-slate-900/70 border border-slate-800/80 animate-pulse" />
          </div>
        </div>
      </div>
    );
  }

  if (profileError || !profile) {
    return (
      <div className="p-6 lg:p-8 max-w-4xl mx-auto w-full">
        <div className="p-6 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-rose-200 space-y-3">
          <div className="flex items-center gap-2 font-semibold text-sm">
            <AlertCircle className="w-5 h-5 text-rose-400" />
            <span>Failed to load your account profile</span>
          </div>
          <p className="text-xs text-rose-200/80">
            {getErrorMessage(profileError, 'Unable to fetch authenticated profile details.')}
          </p>
          <button
            type="button"
            onClick={() => refetchProfile()}
            className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold"
          >
            Retry
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="p-4 sm:p-6 lg:p-8 max-w-6xl mx-auto w-full space-y-6 animate-fade-in">
      {/* Top Account Banner */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-5 sm:p-6 shadow-xl flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="flex items-center gap-4 min-w-0">
          <UserAvatar
            fullName={profile.full_name}
            email={profile.email}
            avatarUrl={profile.avatar_url}
            size="md"
            className="ring-2 ring-violet-500/30"
          />
          <div className="min-w-0">
            <h1 className="text-lg sm:text-xl font-bold text-slate-100 tracking-tight truncate">
              {profile.full_name}
            </h1>
            <p className="text-xs text-slate-400 truncate">
              {profile.username ? `@${profile.username} • ` : ''}
              {profile.email}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono">
          <span className="px-2.5 py-1 rounded-full bg-violet-500/10 text-violet-300 border border-violet-500/30 capitalize">
            {profile.role}
          </span>
          {profile.two_factor_enabled && (
            <span className="px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
              2FA Active
            </span>
          )}
          {googleStatus?.connected && (
            <span className="px-2.5 py-1 rounded-full bg-indigo-500/10 text-indigo-300 border border-indigo-500/30">
              Drive Linked
            </span>
          )}
        </div>
      </div>

      {oauthBanner && (
        <div
          className={`p-4 rounded-2xl border text-xs flex items-center justify-between gap-3 ${
            oauthBanner.type === 'success'
              ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
              : 'bg-rose-500/10 border-rose-500/30 text-rose-300'
          }`}
        >
          <div className="flex items-center gap-2.5">
            {oauthBanner.type === 'success' ? (
              <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-400" />
            ) : (
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-400" />
            )}
            <span>{oauthBanner.message}</span>
          </div>
          <button type="button" onClick={() => setOauthBanner(null)} className="text-slate-400 hover:text-slate-200">
            Dismiss
          </button>
        </div>
      )}

      {/* Responsive Settings Layout: Sticky Left Nav + Section Content */}
      <div className="flex flex-col lg:flex-row gap-6 items-start">
        <nav
          aria-label="Profile Settings Navigation"
          className="w-full lg:w-64 shrink-0 lg:sticky lg:top-6 bg-slate-900/70 border border-slate-800/80 rounded-2xl p-2 flex lg:flex-col gap-1 overflow-x-auto custom-scrollbar"
        >
          {SECTION_ITEMS.map((item) => {
            const Icon = item.icon;
            const isActive = activeSection === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => selectSection(item.id)}
                aria-current={isActive ? 'page' : undefined}
                className={`flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-left transition whitespace-nowrap lg:whitespace-normal shrink-0 ${
                  isActive
                    ? 'bg-gradient-to-r from-violet-600/20 to-indigo-600/10 text-violet-100 border border-violet-500/30 font-semibold shadow-sm'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/60 border border-transparent'
                }`}
              >
                <Icon className={`w-4 h-4 shrink-0 ${isActive ? 'text-violet-400' : 'text-slate-500'}`} />
                <div className="min-w-0">
                  <div className="text-xs leading-tight">{item.label}</div>
                  <div className="hidden lg:block text-[10px] text-slate-500 truncate mt-0.5">
                    {item.description}
                  </div>
                </div>
              </button>
            );
          })}
        </nav>

        <div className="flex-1 min-w-0 w-full">
          {activeSection === 'overview' && (
            <ProfileOverviewSection
              profile={profile}
              preferences={effectivePrefs}
              googleStatus={googleStatus}
              onNavigateSection={(sec) => selectSection(sec)}
            />
          )}

          {activeSection === 'personal' && (
            <PersonalInfoSection profile={profile} onProfileUpdated={handleProfileUpdated} />
          )}

          {activeSection === 'security' && (
            <SecuritySection
              profile={profile}
              preferences={effectivePrefs}
              onProfileUpdated={handleProfileUpdated}
              onSignedOut={onSignedOut}
            />
          )}

          {activeSection === 'connected' && (
            <ConnectedAccountsSection
              preferences={effectivePrefs}
              redirectAfterPath="/profile?section=connected"
            />
          )}

          {activeSection === 'preferences' && (
            <PreferencesSection
              preferences={effectivePrefs}
              onPreferencesUpdated={handlePreferencesUpdated}
            />
          )}

          {activeSection === 'activity' && <ActivitySection preferences={effectivePrefs} />}
        </div>
      </div>
    </div>
  );
};

export default ProfilePage;
