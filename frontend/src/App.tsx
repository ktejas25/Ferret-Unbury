import React, { useState, useEffect, useCallback } from 'react';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { AppLayout } from './layouts/AppLayout';
import { OverviewPage } from './pages/OverviewPage';
import { SearchPage } from './pages/SearchPage';
import { RecentActivityPage } from './pages/RecentActivityPage';
import { DocumentsLibraryPage } from './pages/DocumentsLibraryPage';
import { FavoritesPage } from './pages/FavoritesPage';
import { CollectionsPage } from './pages/CollectionsPage';
import { DuplicatesPage } from './pages/DuplicatesPage';
import { AIAssistantPage } from './pages/AIAssistantPage';
import { KnowledgeGraphPage } from './pages/KnowledgeGraphPage';
import { ComparisonPage } from './pages/ComparisonPage';
import { TimelinePage } from './pages/TimelinePage';
import { StatusPage } from './pages/StatusPage';
import { CloudSyncPage } from './pages/CloudSyncPage';
import { ConnectedAccountsPage } from './pages/ConnectedAccountsPage';
import { ProfilePage } from './pages/ProfilePage';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { AuthPage } from './pages/AuthPage';
import { OnboardingPage } from './pages/OnboardingPage';
import { NotFoundPage } from './pages/NotFoundPage';
import { SettingsModal } from './components/SettingsModal';
import { DocumentPreviewModal } from './components/DocumentPreviewModal';
import { DocumentDetailsDrawer } from './components/DocumentDetailsDrawer';
import { CommandPalette } from './components/CommandPalette';
import { BrandLoading } from './components/BrandLoading';
import { api, setUnauthorizedHandler } from './api/client';
import { AuthSessionResponse, FullUserProfile, UserPreferences, UserProfile } from './types';
import { applyThemePreference, getInitialStoredTheme } from './utils/preferences';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      refetchOnWindowFocus: false,
      staleTime: 2000,
    },
  },
});

type TabId =
  | 'overview'
  | 'search'
  | 'activity'
  | 'documents'
  | 'favorites'
  | 'collections'
  | 'duplicates'
  | 'assistant'
  | 'graph'
  | 'compare'
  | 'timeline'
  | 'status'
  | 'sync'
  | 'connected-accounts'
  | 'profile'
  | 'analytics'
  | 'login'
  | 'signup'
  | 'reset-password'
  | 'onboarding'
  | '404';

const VALID_TABS: Record<string, TabId> = {
  overview: 'overview',
  search: 'search',
  activity: 'activity',
  history: 'activity',
  documents: 'documents',
  favorites: 'favorites',
  collections: 'collections',
  duplicates: 'duplicates',
  assistant: 'assistant',
  graph: 'graph',
  compare: 'compare',
  timeline: 'timeline',
  status: 'status',
  sync: 'sync',
  'connected-accounts': 'connected-accounts',
  profile: 'profile',
  analytics: 'analytics',
  login: 'login',
  signup: 'signup',
  'reset-password': 'reset-password',
  onboarding: 'onboarding',
  '404': '404',
};

const PUBLIC_AUTH_TABS = new Set<TabId>(['login', 'signup', 'reset-password']);

const getTabFromPath = (): TabId => {
  const segment = window.location.pathname.replace(/^\//, '').toLowerCase();
  if (!segment) return 'overview';
  return VALID_TABS[segment] || '404';
};

const getSafeNextPath = (): string | null => {
  const params = new URLSearchParams(window.location.search);
  const next = params.get('next');
  if (!next || !next.startsWith('/') || next.startsWith('//')) {
    return null;
  }
  return next;
};

const MainApplication: React.FC = () => {
  const [activeTab, setActiveTabState] = useState<TabId>(getTabFromPath);
  const [authStatus, setAuthStatus] = useState<'checking' | 'authenticated' | 'unauthenticated'>('checking');
  const [currentUser, setCurrentUser] = useState<UserProfile | null>(null);
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isCommandPaletteOpen, setIsCommandPaletteOpen] = useState(false);
  const [previewFileId, setPreviewFileId] = useState<number | null>(null);
  const [detailsFileId, setDetailsFileId] = useState<number | null>(null);
  const [pendingQuery, setPendingQuery] = useState<string | undefined>(undefined);

  const setActiveTab = useCallback((tab: string, searchParams?: string) => {
    const valid = VALID_TABS[tab] || 'overview';
    setActiveTabState(valid);
    const basePath = valid === 'overview' ? '/' : `/${valid}`;
    const targetPath = searchParams ? `${basePath}${searchParams}` : basePath;
    if (window.location.pathname + window.location.search !== targetPath) {
      window.history.pushState({ tab: valid }, '', targetPath);
    }
  }, []);

  const redirectToLogin = useCallback(() => {
    const currentPath = window.location.pathname + window.location.search;
    const currentTab = getTabFromPath();
    if (!PUBLIC_AUTH_TABS.has(currentTab)) {
      const nextParam = currentPath && currentPath !== '/' ? `?next=${encodeURIComponent(currentPath)}` : '';
      setActiveTab('login', nextParam);
    }
  }, [setActiveTab]);

  // Verify existing session on boot without triggering a noisy 401 console error
  useEffect(() => {
    let mounted = true;
    const checkSession = async () => {
      try {
        const session = await api.getSession();
        if (!mounted) return;
        if (session.authenticated && session.user) {
          setCurrentUser(session.user);
          setAuthStatus('authenticated');
          if (PUBLIC_AUTH_TABS.has(getTabFromPath())) {
            const nextPath = getSafeNextPath();
            if (nextPath) {
              window.history.replaceState({}, '', nextPath);
              setActiveTabState(getTabFromPath());
            } else {
              setActiveTab('overview');
            }
          }
        } else {
          setCurrentUser(null);
          setAuthStatus('unauthenticated');
          redirectToLogin();
        }
      } catch {
        if (!mounted) return;
        setCurrentUser(null);
        setAuthStatus('unauthenticated');
        redirectToLogin();
      }
    };

    void checkSession();
    return () => {
      mounted = false;
    };
  }, [redirectToLogin, setActiveTab]);

  // Global 401 handler
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setCurrentUser(null);
      setAuthStatus('unauthenticated');
      queryClient.clear();
      redirectToLogin();
    });
    return () => setUnauthorizedHandler(null);
  }, [redirectToLogin]);

  useEffect(() => {
    const handlePopState = () => {
      const tab = getTabFromPath();
      if (authStatus === 'unauthenticated' && !PUBLIC_AUTH_TABS.has(tab)) {
        redirectToLogin();
        return;
      }
      setActiveTabState(tab);
    };
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, [authStatus, redirectToLogin]);

  // Dismiss brand splash screen once application mounts
  useEffect(() => {
    const win = window as Window & { dismissBrandSplash?: () => void };
    if (typeof win.dismissBrandSplash === 'function') {
      win.dismissBrandSplash();
    }
  }, []);

  // Global keyboard shortcut: Ctrl+K or Cmd+K (only when authenticated)
  useEffect(() => {
    if (authStatus !== 'authenticated') return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
        e.preventDefault();
        setIsCommandPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [authStatus]);

  const isAuthenticated = authStatus === 'authenticated';

  // Health and background status polling (only active when authenticated)
  const { data: health } = useQuery({
    queryKey: ['systemHealth'],
    queryFn: () => api.getHealth(),
    refetchInterval: 5000,
    enabled: isAuthenticated,
  });

  const { data: indexStatus, refetch: refetchStatus } = useQuery({
    queryKey: ['indexStatus'],
    queryFn: () => api.getIndexStatus(),
    refetchInterval: 3000,
    enabled: isAuthenticated,
  });

  const { data: folders = [], refetch: refetchFolders } = useQuery({
    queryKey: ['foldersList'],
    queryFn: () => api.getFolders(),
    refetchInterval: 5000,
    enabled: isAuthenticated,
  });

  const { data: syncStats } = useQuery({
    queryKey: ['syncStatsGlobal'],
    queryFn: () => api.getSyncStatus(),
    refetchInterval: 10000,
    enabled: isAuthenticated,
  });

  const { data: userPreferences } = useQuery<UserPreferences>({
    queryKey: ['userPreferences'],
    queryFn: () => api.getUserPreferences(),
    enabled: isAuthenticated,
  });

  // Apply initial theme immediately and sync whenever DB preferences load/change
  useEffect(() => {
    if (userPreferences) {
      applyThemePreference(userPreferences.theme, userPreferences.compact_mode);
    } else {
      applyThemePreference(getInitialStoredTheme());
    }
  }, [userPreferences]);

  const handleAuthenticated = async (session: AuthSessionResponse) => {
    setCurrentUser(session.user);
    setAuthStatus('authenticated');
    queryClient.invalidateQueries();
    let defaultView: string = 'overview';
    try {
      const prefs = await api.getUserPreferences();
      queryClient.setQueryData(['userPreferences'], prefs);
      applyThemePreference(prefs.theme, prefs.compact_mode);
      defaultView = prefs.default_dashboard_view || 'overview';
    } catch {
      // fallback to overview
    }
    const nextPath = getSafeNextPath();
    if (nextPath) {
      window.history.pushState({}, '', nextPath);
      setActiveTabState(getTabFromPath());
    } else {
      setActiveTab(defaultView);
    }
  };

  const handleUserProfileSynced = (full: FullUserProfile) => {
    setCurrentUser({
      id: full.id,
      email: full.email,
      full_name: full.full_name,
      username: full.username,
      role: full.role,
      email_verified: full.email_verified,
      avatar_url: full.avatar_url,
      timezone: full.timezone,
      created_at: full.created_at,
    });
  };

  const handleSignedOutLocally = () => {
    setCurrentUser(null);
    setAuthStatus('unauthenticated');
    queryClient.clear();
    setActiveTab('login');
  };

  const handleLogout = async () => {
    try {
      await api.logout();
    } catch {
      // ignore
    }
    setCurrentUser(null);
    setAuthStatus('unauthenticated');
    queryClient.clear();
    setActiveTab('login');
  };

  const handleRepeatSearch = (queryText: string) => {
    setPendingQuery(queryText);
    setActiveTab('search');
  };

  const handleOpenPreview = (fileId: number) => {
    setPreviewFileId(fileId);
  };

  const handleOpenDetails = (fileId: number) => {
    setDetailsFileId(fileId);
  };

  if (authStatus === 'checking') {
    return (
      <div className="min-h-screen bg-slate-950 flex items-center justify-center">
        <BrandLoading
          message="Verifying session..."
          submessage="Checking authentication status"
          size={56}
        />
      </div>
    );
  }

  // Unauthenticated gate: render only Login / Signup / Reset Password
  if (!isAuthenticated) {
    const authMode: 'login' | 'signup' | 'reset-password' =
      activeTab === 'signup'
        ? 'signup'
        : activeTab === 'reset-password'
        ? 'reset-password'
        : 'login';

    return (
      <AuthPage
        initialMode={authMode}
        onAuthenticated={handleAuthenticated}
        onModeChange={(newMode) => setActiveTab(newMode, window.location.search)}
      />
    );
  }

  return (
    <>
      <AppLayout
        currentTab={activeTab}
        onSelectTab={setActiveTab}
        onOpenSettings={() => setIsSettingsOpen(true)}
        onOpenCommandPalette={() => setIsCommandPaletteOpen(true)}
        onLogout={handleLogout}
        user={currentUser}
        health={health}
        syncStats={syncStats}
        totalDocuments={indexStatus?.total_files ?? 0}
      >
        {activeTab === 'overview' && (
          <OverviewPage
            onNavigate={setActiveTab}
            onOpenPreview={handleOpenPreview}
            onRepeatSearch={handleRepeatSearch}
          />
        )}

        {activeTab === 'search' && (
          <SearchPage
            initialQuery={pendingQuery}
            onClearInitialQuery={() => setPendingQuery(undefined)}
            onNavigateToStatus={() => setActiveTab('status')}
            foldersCount={folders.length}
            totalIndexedFiles={indexStatus?.total_files ?? 0}
            onPreviewFile={handleOpenPreview}
            onOpenDetails={handleOpenDetails}
          />
        )}

        {activeTab === 'activity' && (
          <RecentActivityPage
            onOpenPreview={handleOpenPreview}
            onRepeatSearch={handleRepeatSearch}
          />
        )}

        {activeTab === 'documents' && (
          <DocumentsLibraryPage
            onOpenPreview={handleOpenPreview}
            onOpenDetails={handleOpenDetails}
            onNavigateToConnectedAccounts={() => setActiveTab('connected-accounts')}
          />
        )}

        {activeTab === 'favorites' && (
          <FavoritesPage
            onOpenPreview={handleOpenPreview}
            onOpenDetails={handleOpenDetails}
          />
        )}

        {activeTab === 'collections' && (
          <CollectionsPage
            onOpenPreview={handleOpenPreview}
            onOpenDetails={handleOpenDetails}
          />
        )}

        {activeTab === 'duplicates' && (
          <DuplicatesPage
            onOpenPreview={handleOpenPreview}
            onOpenDetails={handleOpenDetails}
          />
        )}

        {activeTab === 'assistant' && (
          <AIAssistantPage
            onOpenPreview={handleOpenPreview}
          />
        )}

        {activeTab === 'graph' && (
          <KnowledgeGraphPage
            onOpenPreview={handleOpenPreview}
            onOpenDetails={handleOpenDetails}
          />
        )}

        {activeTab === 'compare' && (
          <ComparisonPage
            onOpenPreview={handleOpenPreview}
          />
        )}

        {activeTab === 'timeline' && (
          <TimelinePage
            onOpenPreview={handleOpenPreview}
          />
        )}

        {activeTab === 'status' && (
          <StatusPage
            status={indexStatus}
            folders={folders}
            refetchStatus={refetchStatus}
            refetchFolders={refetchFolders}
          />
        )}

        {activeTab === 'sync' && (
          <CloudSyncPage />
        )}

        {activeTab === 'connected-accounts' && (
          <ConnectedAccountsPage />
        )}

        {activeTab === 'profile' && (
          <ProfilePage
            onUserProfileSynced={handleUserProfileSynced}
            onSignedOut={handleSignedOutLocally}
          />
        )}

        {activeTab === 'analytics' && (
          <AnalyticsPage />
        )}

        {activeTab === 'onboarding' && (
          <OnboardingPage onComplete={() => setActiveTab('overview')} />
        )}

        {activeTab === '404' && (
          <NotFoundPage onNavigateHome={() => setActiveTab('overview')} />
        )}
      </AppLayout>

      {/* Global Interactive Modals & Drawers */}
      <CommandPalette
        isOpen={isCommandPaletteOpen}
        onClose={() => setIsCommandPaletteOpen(false)}
        onNavigate={setActiveTab}
        onOpenFilePreview={handleOpenPreview}
      />

      <DocumentPreviewModal
        fileId={previewFileId}
        onClose={() => setPreviewFileId(null)}
      />

      <DocumentDetailsDrawer
        fileId={detailsFileId}
        onClose={() => setDetailsFileId(null)}
        onOpenPreview={handleOpenPreview}
        onFavoriteToggled={() => {
          queryClient.invalidateQueries({ queryKey: ['documentsList'] });
          queryClient.invalidateQueries({ queryKey: ['favoritesList'] });
        }}
      />

      <SettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        health={health}
      />
    </>
  );
};

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <MainApplication />
    </QueryClientProvider>
  );
}
