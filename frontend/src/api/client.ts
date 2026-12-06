import {
  SearchResponse, FolderItem, IndexStatus, HistoryResponse,
  HealthStatus, AppSettings, GenericResponse,
  SyncStats, SyncSettings, SyncItem, SyncHistoryEntry,
  DocumentListResponse, DocumentDetailResponse, DocumentPreviewResponse,
  TagItem, CollectionItem, ChatResponse, ConversationItem,
  ConversationDetailResponse, SummarizeResponse, DuplicateListResponse,
  KnowledgeGraphResponse, CompareDocumentsResponse, DocumentTimelineResponse,
  OrganizeProposalResponse, SavedSearchItem, DashboardOverviewResponse,
  AnalyticsTelemetryResponse,
  OtpChallengeResponse,
  AuthSessionResponse,
  SessionStatusResponse,
  GoogleConnectionStatus,
  DriveFolderItem,
  DriveUploadResponse,
  DriveUploadAuditItem,
  DriveClientConfig,
  FullUserProfile,
  UsernameAvailabilityResponse,
  TwoFactorSetupResponse,
  SessionListResponse,
  UserPreferences,
  AccountActivityResponse,
} from '../types';

const BASE_URL = '/api';

let memoryCsrfToken: string | null = null;
let unauthorizedHandler: (() => void) | null = null;

export function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) {
    return err.message;
  }
  if (typeof err === 'string' && err) {
    return err;
  }
  return fallback;
}

export function setCsrfToken(token: string | null) {
  memoryCsrfToken = token;
}

export function setUnauthorizedHandler(handler: (() => void) | null) {
  unauthorizedHandler = handler;
}

function getCookie(name: string): string | null {
  if (typeof document === 'undefined') return null;
  const prefix = `${encodeURIComponent(name)}=`;
  const parts = document.cookie.split(';');
  for (const part of parts) {
    const trimmed = part.trim();
    if (trimmed.startsWith(prefix)) {
      return decodeURIComponent(trimmed.slice(prefix.length));
    }
  }
  return null;
}

function getCsrfToken(): string | null {
  return memoryCsrfToken || getCookie('ferret_csrf');
}

async function fetchJson<T>(url: string, options?: RequestInit): Promise<T> {
  const method = (options?.method || 'GET').toUpperCase();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(options?.headers as Record<string, string> | undefined),
  };

  if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    const csrf = getCsrfToken();
    if (csrf) {
      headers['X-CSRF-Token'] = csrf;
    }
  }

  const res = await fetch(`${BASE_URL}${url}`, {
    ...options,
    credentials: 'include',
    headers,
  });

  if (!res.ok) {
    if (res.status === 401 && !url.startsWith('/auth/') && unauthorizedHandler) {
      unauthorizedHandler();
    }
    let errorMsg = `HTTP Error ${res.status}`;
    try {
      const contentType = res.headers.get('content-type') || '';
      if (contentType.includes('application/json')) {
        const errorData = await res.json();
        if (errorData.detail) {
          errorMsg = typeof errorData.detail === 'string' ? errorData.detail : JSON.stringify(errorData.detail);
        }
      }
    } catch {
      // ignore
    }
    const err = new Error(errorMsg) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }

  const contentType = res.headers.get('content-type') || '';
  if (!contentType.includes('application/json')) {
    throw new Error(`Unexpected non-JSON response from ${BASE_URL}${url} (HTTP ${res.status}). Ensure the backend server is restarted and up to date.`);
  }

  return res.json();
}

async function fetchMultipart<T>(url: string, formData: FormData): Promise<T> {
  const headers: Record<string, string> = {};
  const csrf = getCsrfToken();
  if (csrf) {
    headers['X-CSRF-Token'] = csrf;
  }

  const res = await fetch(`${BASE_URL}${url}`, {
    method: 'POST',
    credentials: 'include',
    headers,
    body: formData,
  });

  if (!res.ok) {
    if (res.status === 401 && unauthorizedHandler) {
      unauthorizedHandler();
    }
    let errorMsg = `HTTP Error ${res.status}`;
    try {
      const contentType = res.headers.get('content-type') || '';
      if (contentType.includes('application/json')) {
        const errorData = await res.json();
        if (errorData.detail) {
          errorMsg = typeof errorData.detail === 'string' ? errorData.detail : JSON.stringify(errorData.detail);
        }
      }
    } catch {
      // ignore
    }
    const err = new Error(errorMsg) as Error & { status?: number };
    err.status = res.status;
    throw err;
  }

  return res.json();
}

export const api = {
  // Search
  searchFiles: (params: {
    query: string;
    top_k?: number;
    file_types?: string[];
    date_from?: string;
    date_to?: string;
  }): Promise<SearchResponse> => {
    return fetchJson<SearchResponse>('/search', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  openFile: (params: {
    file_id?: number;
    path?: string;
    open_containing_folder?: boolean;
  }): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/search/open', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  getSuggestions: (q: string): Promise<{ query: string; suggestions: string[] }> => {
    return fetchJson<{ query: string; suggestions: string[] }>(`/search/suggest?q=${encodeURIComponent(q)}`);
  },

  // Index
  getIndexStatus: (): Promise<IndexStatus> => {
    return fetchJson<IndexStatus>('/index/status');
  },

  getFolders: (): Promise<FolderItem[]> => {
    return fetchJson<FolderItem[]>('/index/folders');
  },

  addFolder: (path: string): Promise<FolderItem> => {
    return fetchJson<FolderItem>('/index/folders', {
      method: 'POST',
      body: JSON.stringify({ path }),
    });
  },

  removeFolder: (id: number): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/index/folders/${id}`, {
      method: 'DELETE',
    });
  },

  rebuildIndex: (confirm: boolean = true): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/index/rebuild', {
      method: 'POST',
      body: JSON.stringify({ confirm }),
    });
  },

  pauseWorker: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/index/pause', {
      method: 'POST',
    });
  },

  resumeWorker: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/index/resume', {
      method: 'POST',
    });
  },

  // History
  getHistory: (limit: number = 50): Promise<HistoryResponse> => {
    return fetchJson<HistoryResponse>(`/history?limit=${limit}`);
  },

  clearHistory: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/history', {
      method: 'DELETE',
    });
  },

  getZeroResultQueries: (limit: number = 50): Promise<HistoryResponse> => {
    return fetchJson<HistoryResponse>(`/history/failed?limit=${limit}`);
  },

  // System
  getHealth: (): Promise<HealthStatus> => {
    return fetchJson<HealthStatus>('/health');
  },

  getSettings: (): Promise<{ settings: AppSettings }> => {
    return fetchJson<{ settings: AppSettings }>('/settings');
  },

  updateSettings: (settings: AppSettings): Promise<{ settings: AppSettings }> => {
    return fetchJson<{ settings: AppSettings }>('/settings', {
      method: 'PUT',
      body: JSON.stringify({ settings }),
    });
  },

  // Desktop-to-Cloud Sync Subsystem
  getSyncStatus: (): Promise<SyncStats> => {
    return fetchJson<SyncStats>('/sync/status');
  },

  getSyncSettings: (): Promise<SyncSettings> => {
    return fetchJson<SyncSettings>('/sync/settings');
  },

  updateSyncSettings: (update: {
    excluded_folders?: string[];
    excluded_extensions?: string[];
    max_file_size_bytes?: number;
    retry_limit?: number;
  }): Promise<SyncSettings> => {
    return fetchJson<SyncSettings>('/sync/settings', {
      method: 'POST',
      body: JSON.stringify(update),
    });
  },

  connectCloud: (params: { cloud_url: string; api_key?: string; workspace_id?: string }): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/sync/connect', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  disconnectCloud: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/sync/disconnect', {
      method: 'POST',
    });
  },

  pauseSync: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/sync/pause', {
      method: 'POST',
    });
  },

  resumeSync: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/sync/resume', {
      method: 'POST',
    });
  },

  triggerSync: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/sync/trigger', {
      method: 'POST',
    });
  },

  addSyncFolder: (folder_path: string): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/sync/folders', {
      method: 'POST',
      body: JSON.stringify({ folder_path }),
    });
  },

  removeSyncFolder: (folder_path: string): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/sync/folders?folder_path=${encodeURIComponent(folder_path)}`, {
      method: 'DELETE',
    });
  },

  retryFailedSync: (): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/sync/retry', {
      method: 'POST',
    });
  },

  getSyncItems: (limit: number = 100, status?: string): Promise<SyncItem[]> => {
    const q = status ? `?limit=${limit}&status=${encodeURIComponent(status)}` : `?limit=${limit}`;
    return fetchJson<SyncItem[]>(`/sync/items${q}`);
  },

  getSyncHistory: (limit: number = 50): Promise<SyncHistoryEntry[]> => {
    return fetchJson<SyncHistoryEntry[]>(`/sync/history?limit=${limit}`);
  },

  removeCloudCopy: (local_path: string): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/sync/cloud-copy?local_path=${encodeURIComponent(local_path)}`, {
      method: 'DELETE',
    });
  },

  // Document Library
  getDocuments: (params?: {
    page?: number;
    page_size?: number;
    sort_by?: string;
    sort_order?: string;
    category?: string;
    extension?: string;
    folder_id?: number;
    is_favorite?: boolean;
    status?: string;
    tag_id?: number;
    collection_id?: number;
    search?: string;
  }): Promise<DocumentListResponse> => {
    const queryParts: string[] = [];
    if (params) {
      Object.entries(params).forEach(([key, val]) => {
        if (val !== undefined && val !== null && val !== '') {
          queryParts.push(`${encodeURIComponent(key)}=${encodeURIComponent(String(val))}`);
        }
      });
    }
    const q = queryParts.length > 0 ? `?${queryParts.join('&')}` : '';
    return fetchJson<DocumentListResponse>(`/documents${q}`);
  },

  getDocumentDetails: (file_id: number): Promise<DocumentDetailResponse> => {
    return fetchJson<DocumentDetailResponse>(`/documents/${file_id}`);
  },

  getDocumentPreview: (file_id: number): Promise<DocumentPreviewResponse> => {
    return fetchJson<DocumentPreviewResponse>(`/documents/${file_id}/preview`);
  },

  toggleFavorite: (file_id: number, is_favorite: boolean): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/documents/${file_id}/favorite`, {
      method: 'POST',
      body: JSON.stringify({ is_favorite }),
    });
  },

  classifyDocument: (file_id: number, category: string): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/documents/${file_id}/classify`, {
      method: 'POST',
      body: JSON.stringify({ category }),
    });
  },

  assignTags: (file_id: number, tag_ids: number[]): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/documents/${file_id}/tags`, {
      method: 'POST',
      body: JSON.stringify({ tag_ids }),
    });
  },

  // Tags & Collections
  getTags: (): Promise<TagItem[]> => {
    return fetchJson<TagItem[]>('/tags');
  },

  createTag: (name: string, color: string = '#8b5cf6'): Promise<TagItem> => {
    return fetchJson<TagItem>('/tags', {
      method: 'POST',
      body: JSON.stringify({ name, color }),
    });
  },

  deleteTag: (tag_id: number): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/tags/${tag_id}`, {
      method: 'DELETE',
    });
  },

  getCollections: (): Promise<CollectionItem[]> => {
    return fetchJson<CollectionItem[]>('/collections');
  },

  createCollection: (data: {
    name: string;
    description?: string;
    is_smart?: boolean;
    rules_json?: Record<string, unknown>;
    color?: string;
  }): Promise<CollectionItem> => {
    return fetchJson<CollectionItem>('/collections', {
      method: 'POST',
      body: JSON.stringify(data),
    });
  },

  updateCollection: (id: number, data: {
    name?: string;
    description?: string;
    is_smart?: boolean;
    rules_json?: Record<string, unknown>;
    color?: string;
  }): Promise<CollectionItem> => {
    return fetchJson<CollectionItem>(`/collections/${id}`, {
      method: 'PUT',
      body: JSON.stringify(data),
    });
  },

  deleteCollection: (id: number): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/collections/${id}`, {
      method: 'DELETE',
    });
  },

  addFilesToCollection: (collection_id: number, file_ids: number[]): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/collections/${collection_id}/add`, {
      method: 'POST',
      body: JSON.stringify({ file_ids }),
    });
  },

  removeFilesFromCollection: (collection_id: number, file_ids: number[]): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/collections/${collection_id}/remove`, {
      method: 'POST',
      body: JSON.stringify({ file_ids }),
    });
  },

  // AI Assistant
  assistantChat: (params: {
    message: string;
    conversation_id?: string;
    scope_type?: string;
    scope_id?: string;
    document_ids?: number[];
  }): Promise<ChatResponse> => {
    return fetchJson<ChatResponse>('/assistant/chat', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  summarizeDocument: (file_id: number, mode: string = 'executive'): Promise<SummarizeResponse> => {
    return fetchJson<SummarizeResponse>('/assistant/summarize', {
      method: 'POST',
      body: JSON.stringify({ file_id, mode }),
    });
  },

  getConversations: (): Promise<ConversationItem[]> => {
    return fetchJson<ConversationItem[]>('/assistant/conversations');
  },

  getConversationDetails: (conv_id: string): Promise<ConversationDetailResponse> => {
    return fetchJson<ConversationDetailResponse>(`/assistant/conversations/${encodeURIComponent(conv_id)}`);
  },

  deleteConversation: (conv_id: string): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/assistant/conversations/${encodeURIComponent(conv_id)}`, {
      method: 'DELETE',
    });
  },

  // Discovery
  getDuplicates: (): Promise<DuplicateListResponse> => {
    return fetchJson<DuplicateListResponse>('/discovery/duplicates');
  },

  deleteDuplicate: (file_id: number, confirm: boolean = true): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/discovery/duplicates/delete?file_id=${file_id}&confirm=${confirm}`, {
      method: 'POST',
    });
  },

  getKnowledgeGraph: (filter_group?: string): Promise<KnowledgeGraphResponse> => {
    const q = filter_group ? `?filter_group=${encodeURIComponent(filter_group)}` : '';
    return fetchJson<KnowledgeGraphResponse>(`/discovery/graph${q}`);
  },

  compareDocuments: (file_id_a: number, file_id_b: number): Promise<CompareDocumentsResponse> => {
    return fetchJson<CompareDocumentsResponse>('/discovery/compare', {
      method: 'POST',
      body: JSON.stringify({ file_id_a, file_id_b }),
    });
  },

  getTimeline: (limit: number = 100): Promise<DocumentTimelineResponse> => {
    return fetchJson<DocumentTimelineResponse>(`/discovery/timeline?limit=${limit}`);
  },

  proposeOrganization: (folder_id: number): Promise<OrganizeProposalResponse> => {
    return fetchJson<OrganizeProposalResponse>(`/discovery/organize/propose?folder_id=${folder_id}`);
  },

  executeOrganization: (approved_moves: Array<{ current_path: string; proposed_path: string }>): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>('/discovery/organize/execute', {
      method: 'POST',
      body: JSON.stringify({ approved_moves }),
    });
  },

  // Advanced Search & Analytics
  advancedSearch: (params: {
    query: string;
    search_mode?: string;
    top_k?: number;
    file_types?: string[];
    categories?: string[];
    folder_id?: number;
    date_from?: string;
    date_to?: string;
    min_size_bytes?: number;
    max_size_bytes?: number;
    min_score?: number;
    similar_file_id?: number;
  }): Promise<SearchResponse> => {
    return fetchJson<SearchResponse>('/search/advanced', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  getSavedSearches: (): Promise<SavedSearchItem[]> => {
    return fetchJson<SavedSearchItem[]>('/search/saved');
  },

  createSavedSearch: (name: string, query_text: string, filters_json?: Record<string, unknown>): Promise<SavedSearchItem> => {
    return fetchJson<SavedSearchItem>('/search/saved', {
      method: 'POST',
      body: JSON.stringify({ name, query_text, filters_json }),
    });
  },

  deleteSavedSearch: (search_id: number): Promise<GenericResponse> => {
    return fetchJson<GenericResponse>(`/search/saved/${search_id}`, {
      method: 'DELETE',
    });
  },

  getDashboardOverview: (): Promise<DashboardOverviewResponse> => {
    return fetchJson<DashboardOverviewResponse>('/analytics/dashboard');
  },

  getTelemetry: (): Promise<AnalyticsTelemetryResponse> => {
    return fetchJson<AnalyticsTelemetryResponse>('/analytics/telemetry');
  },

  // Authentication & Email OTP
  signup: (params: { full_name: string; email: string; password: string }): Promise<OtpChallengeResponse> => {
    return fetchJson<OtpChallengeResponse>('/auth/signup', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  login: async (params: { email: string; password: string }): Promise<OtpChallengeResponse | AuthSessionResponse> => {
    const res = await fetchJson<OtpChallengeResponse | AuthSessionResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify(params),
    });
    if ('authenticated' in res && res.authenticated && res.csrf_token) {
      setCsrfToken(res.csrf_token);
    }
    return res;
  },

  verifyOtp: async (params: { challenge_token: string; code: string }): Promise<AuthSessionResponse> => {
    const res = await fetchJson<AuthSessionResponse>('/auth/otp/verify', {
      method: 'POST',
      body: JSON.stringify(params),
    });
    if (res.csrf_token) {
      setCsrfToken(res.csrf_token);
    }
    return res;
  },

  resendOtp: (challenge_token: string): Promise<OtpChallengeResponse> => {
    return fetchJson<OtpChallengeResponse>('/auth/otp/resend', {
      method: 'POST',
      body: JSON.stringify({ challenge_token }),
    });
  },

  logout: async (): Promise<{ ok: boolean; message: string }> => {
    const res = await fetchJson<{ ok: boolean; message: string }>('/auth/logout', {
      method: 'POST',
    });
    setCsrfToken(null);
    return res;
  },

  getMe: async (): Promise<AuthSessionResponse> => {
    const res = await fetchJson<AuthSessionResponse>('/auth/me');
    if (res.csrf_token) {
      setCsrfToken(res.csrf_token);
    }
    return res;
  },

  getSession: async (): Promise<SessionStatusResponse> => {
    const res = await fetchJson<SessionStatusResponse>('/auth/session');
    if (res.authenticated && res.csrf_token) {
      setCsrfToken(res.csrf_token);
    } else {
      setCsrfToken(null);
    }
    return res;
  },

  getAuthProviders: (): Promise<{ google_enabled: boolean }> => {
    return fetchJson<{ google_enabled: boolean }>('/auth/providers');
  },

  startGoogleLogin: (nextPath: string = '/'): Promise<{ auth_url: string }> => {
    return fetchJson<{ auth_url: string }>(
      `/auth/google/start?next=${encodeURIComponent(nextPath)}`
    );
  },

  // Google OAuth & Connected Accounts
  startGoogleOAuth: (redirect_after: string = '/connected-accounts'): Promise<{ auth_url: string }> => {
    return fetchJson<{ auth_url: string }>(
      `/oauth/google/start?redirect_after=${encodeURIComponent(redirect_after)}`
    );
  },

  getGoogleStatus: (): Promise<GoogleConnectionStatus> => {
    return fetchJson<GoogleConnectionStatus>('/oauth/google/status');
  },

  disconnectGoogle: (): Promise<{ ok: boolean; disconnected: boolean; message: string }> => {
    return fetchJson<{ ok: boolean; disconnected: boolean; message: string }>('/oauth/google/disconnect', {
      method: 'POST',
    });
  },

  // Google Drive Folders & Uploads
  getDriveConfig: (): Promise<DriveClientConfig> => {
    return fetchJson<DriveClientConfig>('/drive/config');
  },

  listDriveFolders: (): Promise<DriveFolderItem[]> => {
    return fetchJson<DriveFolderItem[]>('/drive/folders');
  },

  createDriveFolder: (name: string, parent_id?: string): Promise<DriveFolderItem> => {
    return fetchJson<DriveFolderItem>('/drive/folders', {
      method: 'POST',
      body: JSON.stringify({ name, parent_id }),
    });
  },

  uploadToDrive: (params: {
    file_ids: number[];
    folder_id?: string;
    folder_name?: string;
  }): Promise<DriveUploadResponse> => {
    return fetchJson<DriveUploadResponse>('/drive/upload', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  getDriveUploadHistory: (limit: number = 50): Promise<DriveUploadAuditItem[]> => {
    return fetchJson<DriveUploadAuditItem[]>(`/drive/uploads?limit=${limit}`);
  },

  // User Profile & Account Management
  getProfile: (): Promise<FullUserProfile> => {
    return fetchJson<FullUserProfile>('/profile');
  },

  updatePersonalInfo: (params: {
    full_name: string;
    username?: string | null;
    phone_number?: string | null;
    date_of_birth?: string | null;
    country?: string | null;
    timezone: string;
    bio?: string | null;
  }): Promise<FullUserProfile> => {
    return fetchJson<FullUserProfile>('/profile/personal', {
      method: 'PUT',
      body: JSON.stringify(params),
    });
  },

  checkUsernameAvailable: (username: string): Promise<UsernameAvailabilityResponse> => {
    return fetchJson<UsernameAvailabilityResponse>(
      `/profile/username-available?username=${encodeURIComponent(username)}`
    );
  },

  uploadAvatar: (file: File): Promise<FullUserProfile> => {
    const fd = new FormData();
    fd.append('file', file);
    return fetchMultipart<FullUserProfile>('/profile/avatar', fd);
  },

  removeAvatar: (): Promise<FullUserProfile> => {
    return fetchJson<FullUserProfile>('/profile/avatar', {
      method: 'DELETE',
    });
  },

  requestEmailChange: (params: { new_email: string; current_password?: string }): Promise<OtpChallengeResponse> => {
    return fetchJson<OtpChallengeResponse>('/profile/email/request-change', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  resendEmailChangeOtp: (challenge_token: string): Promise<OtpChallengeResponse> => {
    return fetchJson<OtpChallengeResponse>('/profile/email/resend-otp', {
      method: 'POST',
      body: JSON.stringify({ challenge_token }),
    });
  },

  confirmEmailChange: (params: { challenge_token: string; code: string }): Promise<FullUserProfile> => {
    return fetchJson<FullUserProfile>('/profile/email/confirm-change', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  changePassword: (params: {
    current_password?: string;
    new_password: string;
    confirm_password: string;
    revoke_other_sessions?: boolean;
  }): Promise<{ ok: boolean; revoked_other_sessions: number; message: string }> => {
    return fetchJson<{ ok: boolean; revoked_other_sessions: number; message: string }>('/profile/password/change', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  updateOtpSettings: (params: {
    otp_login_enabled: boolean;
    current_password?: string;
  }): Promise<FullUserProfile> => {
    return fetchJson<FullUserProfile>('/profile/security/otp-settings', {
      method: 'PATCH',
      body: JSON.stringify(params),
    });
  },

  setupTwoFactor: (): Promise<TwoFactorSetupResponse> => {
    return fetchJson<TwoFactorSetupResponse>('/profile/security/2fa/setup', {
      method: 'POST',
    });
  },

  verifyTwoFactor: (code: string): Promise<FullUserProfile> => {
    return fetchJson<FullUserProfile>('/profile/security/2fa/verify', {
      method: 'POST',
      body: JSON.stringify({ code }),
    });
  },

  disableTwoFactor: (params: { current_password?: string; code?: string }): Promise<FullUserProfile> => {
    return fetchJson<FullUserProfile>('/profile/security/2fa/disable', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },

  getSessions: (): Promise<SessionListResponse> => {
    return fetchJson<SessionListResponse>('/profile/sessions');
  },

  revokeSession: (sessionId: number): Promise<{ ok: boolean; revoked_current: boolean; message: string }> => {
    return fetchJson<{ ok: boolean; revoked_current: boolean; message: string }>(`/profile/sessions/${sessionId}`, {
      method: 'DELETE',
    });
  },

  logoutAllSessions: (include_current: boolean = true): Promise<{ ok: boolean; revoked_count: number; logged_out_current: boolean; message: string }> => {
    return fetchJson<{ ok: boolean; revoked_count: number; logged_out_current: boolean; message: string }>('/profile/sessions/logout-all', {
      method: 'POST',
      body: JSON.stringify({ include_current }),
    });
  },

  getUserPreferences: (): Promise<UserPreferences> => {
    return fetchJson<UserPreferences>('/profile/preferences');
  },

  updateUserPreferences: (prefs: Omit<UserPreferences, 'updated_at'>): Promise<UserPreferences> => {
    return fetchJson<UserPreferences>('/profile/preferences', {
      method: 'PUT',
      body: JSON.stringify(prefs),
    });
  },

  getAccountActivity: (params?: {
    page?: number;
    page_size?: number;
    category?: string;
    event_type?: string;
    search?: string;
  }): Promise<AccountActivityResponse> => {
    const q = new URLSearchParams();
    if (params?.page) q.set('page', String(params.page));
    if (params?.page_size) q.set('page_size', String(params.page_size));
    if (params?.category && params.category !== 'all') q.set('category', params.category);
    if (params?.event_type && params.event_type !== 'all') q.set('event_type', params.event_type);
    if (params?.search) q.set('search', params.search);
    const qs = q.toString();
    return fetchJson<AccountActivityResponse>(`/profile/activity${qs ? `?${qs}` : ''}`);
  },

  deleteAccount: (params: { confirmation_text: string; current_password?: string }): Promise<{ ok: boolean; message: string }> => {
    return fetchJson<{ ok: boolean; message: string }>('/profile/delete-account', {
      method: 'POST',
      body: JSON.stringify(params),
    });
  },
};
