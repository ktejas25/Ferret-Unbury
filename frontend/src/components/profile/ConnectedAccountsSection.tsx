import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileUp,
  HardDrive,
  Link2,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Unlink,
} from 'lucide-react';
import { api, getErrorMessage } from '../../api/client';
import { DriveUploadAuditItem, GoogleConnectionStatus, UserPreferences } from '../../types';
import { ConfirmDialog } from '../ConfirmDialog';
import { formatUserDateTime } from '../../utils/preferences';

interface ConnectedAccountsSectionProps {
  preferences?: UserPreferences;
  redirectAfterPath?: string;
}

export const ConnectedAccountsSection: React.FC<ConnectedAccountsSectionProps> = ({
  preferences,
  redirectAfterPath = '/profile?section=connected',
}) => {
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; message: string } | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [isDisconnecting, setIsDisconnecting] = useState(false);
  const [disconnectConfirmOpen, setDisconnectConfirmOpen] = useState(false);

  const {
    data: status,
    isLoading,
    refetch: refetchStatus,
  } = useQuery<GoogleConnectionStatus>({
    queryKey: ['googleConnectionStatus'],
    queryFn: () => api.getGoogleStatus(),
  });

  const {
    data: uploadHistory = [],
    refetch: refetchUploads,
  } = useQuery<DriveUploadAuditItem[]>({
    queryKey: ['driveUploadHistory'],
    queryFn: () => api.getDriveUploadHistory(20),
  });

  const handleConnect = async () => {
    setIsConnecting(true);
    setBanner(null);
    try {
      const res = await api.startGoogleOAuth(redirectAfterPath);
      window.location.href = res.auth_url;
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to start Google OAuth flow.') });
      setIsConnecting(false);
    }
  };

  const handleDisconnect = async () => {
    setIsDisconnecting(true);
    setBanner(null);
    try {
      const res = await api.disconnectGoogle();
      setDisconnectConfirmOpen(false);
      setBanner({ type: 'success', message: res.message });
      await refetchStatus();
      await refetchUploads();
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to disconnect Google account.') });
    } finally {
      setIsDisconnecting(false);
    }
  };

  const formatBytes = (bytes?: number | null) => {
    if (bytes === undefined || bytes === null) return 'Unlimited';
    if (bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
    const i = Math.min(sizes.length - 1, Math.floor(Math.log(bytes) / Math.log(k)));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
  };

  const quota = status?.quota;
  const usagePct =
    quota && quota.limit_bytes && quota.limit_bytes > 0
      ? Math.min(100, Math.round((quota.usage_bytes / quota.limit_bytes) * 100))
      : 0;

  return (
    <div className="space-y-6 animate-fade-in">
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
              <AlertTriangle className="w-4 h-4 shrink-0 text-rose-400" />
            )}
            <span>{banner.message}</span>
          </div>
          <button type="button" onClick={() => setBanner(null)} className="text-slate-400 hover:text-slate-200">
            Dismiss
          </button>
        </div>
      )}

      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-800/70 pb-4">
          <div className="flex items-start gap-3.5">
            <div className="w-11 h-11 rounded-2xl bg-violet-950/70 border border-violet-800/50 flex items-center justify-center shrink-0">
              <HardDrive className="w-5 h-5 text-violet-400" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h3 className="text-sm font-bold text-slate-100">Google Drive</h3>
                {isLoading ? (
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-slate-800 text-slate-400">
                    Checking...
                  </span>
                ) : status?.connected ? (
                  <span className="px-2.5 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                    Connected
                  </span>
                ) : status?.needs_reconnect ? (
                  <span className="px-2.5 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/10 text-amber-300 border border-amber-500/30">
                    Reconnect Required
                  </span>
                ) : (
                  <span className="px-2.5 py-0.5 rounded-full text-[10px] font-mono bg-slate-800 text-slate-400 border border-slate-700">
                    Not Connected
                  </span>
                )}
              </div>
              <p className="text-xs text-slate-400 mt-1">
                {status?.google_account_email
                  ? `Connected account: ${status.google_account_email}`
                  : 'No Google account linked. Selected documents can be uploaded directly to your Google Drive once connected.'}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => {
                refetchStatus();
                refetchUploads();
              }}
              className="p-2 rounded-xl bg-slate-900 border border-slate-800 hover:bg-slate-800 text-slate-300"
              title="Refresh connection status"
            >
              <RefreshCw className="w-3.5 h-3.5" />
            </button>

            {(!status?.connected || status?.needs_reconnect) && (
              <button
                type="button"
                onClick={handleConnect}
                disabled={isConnecting}
                className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-2 shadow-lg transition"
              >
                {isConnecting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Link2 className="w-3.5 h-3.5" />}
                <span>{status?.needs_reconnect ? 'Reauthorize Google Drive' : 'Connect Google Account'}</span>
              </button>
            )}

            {(status?.connected || status?.needs_reconnect) && (
              <button
                type="button"
                onClick={() => setDisconnectConfirmOpen(true)}
                disabled={isDisconnecting}
                className="px-3.5 py-2 rounded-xl bg-rose-950/40 hover:bg-rose-600 text-rose-300 hover:text-white border border-rose-800/40 text-xs font-medium flex items-center gap-1.5 transition"
              >
                <Unlink className="w-3.5 h-3.5" />
                <span>Disconnect</span>
              </button>
            )}
          </div>
        </div>

        {status?.error_message && (
          <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-200 text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0 text-amber-400" />
            <span>{status.error_message}</span>
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800/80 space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <span>Authorized Permissions &amp; Token Security</span>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              Ferret-Unbury requests least-privilege{' '}
              <code className="text-violet-300 font-mono bg-slate-900 px-1.5 py-0.5 rounded">drive.file</code> access to manage only files and folders created or selected by you. OAuth refresh &amp; access tokens are encrypted at rest with AES-256-GCM and never exposed to the browser.
            </p>
            {status?.scopes && status.scopes.length > 0 && (
              <div className="flex flex-wrap gap-1.5 pt-1">
                {status.scopes.map((sc) => (
                  <span key={sc} className="text-[10px] font-mono text-violet-300 bg-violet-500/10 border border-violet-500/25 px-2 py-0.5 rounded">
                    {sc}
                  </span>
                ))}
              </div>
            )}
          </div>

          <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800/80 space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-slate-200">Google Drive Storage Quota</span>
              {quota && (
                <span className="font-mono text-[11px] text-slate-400">
                  {quota.unlimited ? 'Unlimited' : `${usagePct}% used`}
                </span>
              )}
            </div>

            {quota ? (
              <>
                {!quota.unlimited && (
                  <div className="w-full h-2 rounded-full bg-slate-800 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all ${
                        usagePct > 90 ? 'bg-rose-500' : usagePct > 75 ? 'bg-amber-500' : 'bg-violet-500'
                      }`}
                      style={{ width: `${usagePct}%` }}
                    />
                  </div>
                )}
                <div className="grid grid-cols-3 gap-2 pt-1 text-[11px] font-mono">
                  <div>
                    <span className="text-slate-500 block text-[10px]">Used</span>
                    <span className="text-slate-200">{formatBytes(quota.usage_bytes)}</span>
                  </div>
                  <div>
                    <span className="text-slate-500 block text-[10px]">Available</span>
                    <span className="text-emerald-400">{formatBytes(quota.free_bytes)}</span>
                  </div>
                  <div>
                    <span className="text-slate-500 block text-[10px]">Total Limit</span>
                    <span className="text-slate-300">{formatBytes(quota.limit_bytes)}</span>
                  </div>
                </div>
              </>
            ) : (
              <p className="text-[11px] text-slate-500">
                Connect your Google account to view live Google Drive storage capacity.
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Recent Drive Uploads */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
        <div>
          <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300 font-mono flex items-center gap-2">
            <FileUp className="w-4 h-4 text-violet-400" />
            <span>Recent Google Drive Saves</span>
          </h3>
          <p className="text-xs text-slate-500 mt-0.5">
            User-initiated saves to your personal Google Drive storage.
          </p>
        </div>

        {uploadHistory.length === 0 ? (
          <div className="py-8 text-center text-xs text-slate-500 border border-dashed border-slate-800 rounded-xl">
            No files saved to Google Drive yet.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-300">
              <thead className="bg-slate-950/80 text-slate-400 uppercase text-[10px] tracking-wider border-b border-slate-800">
                <tr>
                  <th className="py-2.5 px-3">File</th>
                  <th className="py-2.5 px-3">Folder</th>
                  <th className="py-2.5 px-3">Size</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3">Timestamp</th>
                  <th className="py-2.5 px-3 text-right">Drive Link</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/50">
                {uploadHistory.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-800/30">
                    <td className="py-2.5 px-3 font-medium text-slate-200 max-w-[180px] truncate">{item.filename}</td>
                    <td className="py-2.5 px-3 text-slate-400">{item.drive_folder_name || '-'}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-400">{formatBytes(item.size_bytes)}</td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-mono uppercase ${
                          item.status === 'succeeded'
                            ? 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/30'
                            : 'bg-rose-500/10 text-rose-300 border border-rose-500/30'
                        }`}
                      >
                        {item.status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-slate-500 font-mono text-[11px] whitespace-nowrap">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        {formatUserDateTime(item.created_at, preferences)}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono text-[11px]">
                      {item.drive_file_id ? (
                        <a
                          href={`https://drive.google.com/file/d/${encodeURIComponent(item.drive_file_id)}/view`}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-violet-400 hover:text-violet-300"
                        >
                          <span>Open</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      ) : (
                        <span className="text-slate-500">-</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <ConfirmDialog
        isOpen={disconnectConfirmOpen}
        title="Disconnect Google Drive?"
        description="This revokes Ferret-Unbury's OAuth tokens and removes the connection from your account. Files already uploaded to your Google Drive will remain untouched."
        confirmLabel="Disconnect Google Account"
        variant="warning"
        isLoading={isDisconnecting}
        onConfirm={handleDisconnect}
        onCancel={() => setDisconnectConfirmOpen(false)}
      />
    </div>
  );
};
