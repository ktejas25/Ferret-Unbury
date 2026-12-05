import React, { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  Link2,
  Unlink,
  HardDrive,
  CheckCircle2,
  AlertTriangle,
  RefreshCw,
  ShieldCheck,
  ExternalLink,
  Clock,
  FileUp,
  Loader2,
} from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import { DriveUploadAuditItem, GoogleConnectionStatus } from '../types';

export const ConnectedAccountsPage: React.FC = () => {
  const [oauthBanner, setOauthBanner] = useState<{ type: 'success' | 'error'; message: string } | null>(null);
  const [isConnecting, setIsConnecting] = useState(false);
  const [isDisconnecting, setIsDisconnecting] = useState(false);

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
    queryFn: () => api.getDriveUploadHistory(30),
  });

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const oauthResult = params.get('oauth');
    const reason = params.get('reason');
    if (oauthResult === 'connected') {
      setOauthBanner({
        type: 'success',
        message: 'Google Drive connected successfully. You can now save selected files directly to your Drive.',
      });
      refetchStatus();
      window.history.replaceState({}, '', window.location.pathname);
    } else if (oauthResult === 'error') {
      setOauthBanner({
        type: 'error',
        message: reason || 'Could not complete Google Drive connection.',
      });
      window.history.replaceState({}, '', window.location.pathname);
    }
  }, [refetchStatus]);

  const handleConnect = async () => {
    setIsConnecting(true);
    setOauthBanner(null);
    try {
      const res = await api.startGoogleOAuth('/connected-accounts');
      window.location.href = res.auth_url;
    } catch (err: unknown) {
      setOauthBanner({ type: 'error', message: getErrorMessage(err, 'Failed to start Google OAuth flow.') });
      setIsConnecting(false);
    }
  };

  const handleDisconnect = async () => {
    if (!window.confirm('Disconnect your Google account? Existing files already in Google Drive will remain untouched.')) {
      return;
    }
    setIsDisconnecting(true);
    setOauthBanner(null);
    try {
      const res = await api.disconnectGoogle();
      setOauthBanner({ type: 'success', message: res.message });
      await refetchStatus();
      await refetchUploads();
    } catch (err: unknown) {
      setOauthBanner({ type: 'error', message: getErrorMessage(err, 'Failed to disconnect Google account.') });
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
    <div className="p-6 lg:p-8 max-w-5xl mx-auto w-full space-y-6 animate-fade-in">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-100 tracking-tight flex items-center gap-2.5">
            <Link2 className="w-6 h-6 text-violet-400" />
            Connected Accounts
          </h1>
          <p className="text-xs text-slate-400 mt-1">
            Connect your own Google account to save explicitly selected documents straight into your Google Drive.
          </p>
        </div>

        <button
          onClick={() => {
            refetchStatus();
            refetchUploads();
          }}
          className="px-3 py-2 rounded-xl bg-slate-900 border border-slate-800 hover:bg-slate-800 text-xs text-slate-300 flex items-center gap-1.5 self-start"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Refresh</span>
        </button>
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
              <AlertTriangle className="w-4 h-4 shrink-0 text-rose-400" />
            )}
            <span>{oauthBanner.message}</span>
          </div>
          <button onClick={() => setOauthBanner(null)} className="text-slate-400 hover:text-slate-200">
            Dismiss
          </button>
        </div>
      )}

      {/* Google Drive Connection Card */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-800/70 pb-4">
          <div className="flex items-start gap-3.5">
            <div className="w-11 h-11 rounded-2xl bg-violet-950/70 border border-violet-800/50 flex items-center justify-center shrink-0">
              <HardDrive className="w-5 h-5 text-violet-400" />
            </div>
            <div>
              <div className="flex items-center gap-2.5">
                <h2 className="text-sm font-bold text-slate-100">Google Drive</h2>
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
                  : 'No Google account linked. Files stay local unless you manually upload selected documents.'}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            {(!status?.connected || status?.needs_reconnect) && (
              <button
                onClick={handleConnect}
                disabled={isConnecting}
                className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-2 shadow-lg shadow-violet-950/40 transition"
              >
                {isConnecting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Link2 className="w-3.5 h-3.5" />}
                <span>{status?.needs_reconnect ? 'Reconnect Google Drive' : 'Connect Google Drive'}</span>
              </button>
            )}

            {(status?.connected || status?.needs_reconnect) && (
              <button
                onClick={handleDisconnect}
                disabled={isDisconnecting}
                className="px-3.5 py-2 rounded-xl bg-rose-950/40 hover:bg-rose-600 text-rose-300 hover:text-white border border-rose-800/40 text-xs font-medium flex items-center gap-1.5 transition"
              >
                {isDisconnecting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Unlink className="w-3.5 h-3.5" />}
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

        {/* Scope & Encryption Note */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800/80 space-y-2">
            <div className="flex items-center gap-2 text-xs font-semibold text-slate-200">
              <ShieldCheck className="w-4 h-4 text-emerald-400" />
              <span>Minimal Permission Scope</span>
            </div>
            <p className="text-[11px] text-slate-400 leading-relaxed">
              Ferret-Unbury requests only{' '}
              <code className="text-violet-300 font-mono bg-slate-900 px-1.5 py-0.5 rounded">
                drive.file
              </code>
              , meaning it can only access files and folders created or explicitly opened by this application. Tokens are encrypted at rest with AES-256-GCM.
            </p>
            {status?.scopes && status.scopes.length > 0 && (
              <div className="text-[10px] font-mono text-slate-500 truncate pt-1">
                Granted: {status.scopes.join(', ')}
              </div>
            )}
          </div>

          {/* Drive Storage Quota */}
          <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800/80 space-y-2.5">
            <div className="flex items-center justify-between text-xs">
              <span className="font-semibold text-slate-200">Google Drive Storage</span>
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
                    <span className="text-slate-500 block text-[10px]">Free</span>
                    <span className="text-emerald-400">{formatBytes(quota.free_bytes)}</span>
                  </div>
                  <div>
                    <span className="text-slate-500 block text-[10px]">Limit</span>
                    <span className="text-slate-300">{formatBytes(quota.limit_bytes)}</span>
                  </div>
                </div>
              </>
            ) : (
              <p className="text-[11px] text-slate-500">
                Connect your Google account to inspect available Drive quota.
              </p>
            )}
          </div>
        </div>
      </div>

      {/* Drive Upload Audit Log */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-300 font-mono flex items-center gap-2">
              <FileUp className="w-4 h-4 text-violet-400" />
              <span>Google Drive Save History</span>
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              Audit log of files explicitly saved to your Google Drive (metadata only, no file contents stored).
            </p>
          </div>
        </div>

        {uploadHistory.length === 0 ? (
          <div className="py-8 text-center text-xs text-slate-500 border border-dashed border-slate-800 rounded-xl">
            No files have been saved to Google Drive yet. Select documents in{' '}
            <span className="text-slate-300 font-medium">All Documents</span> to upload them.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs text-slate-300">
              <thead className="bg-slate-950/80 text-slate-400 uppercase text-[10px] tracking-wider border-b border-slate-800">
                <tr>
                  <th className="py-2.5 px-3">File</th>
                  <th className="py-2.5 px-3">Destination Folder</th>
                  <th className="py-2.5 px-3">Size</th>
                  <th className="py-2.5 px-3">Status</th>
                  <th className="py-2.5 px-3">Timestamp</th>
                  <th className="py-2.5 px-3 text-right">Drive ID</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/50">
                {uploadHistory.map((item) => (
                  <tr key={item.id} className="hover:bg-slate-800/30">
                    <td className="py-2.5 px-3 font-medium text-slate-200 max-w-[200px] truncate">
                      {item.filename}
                    </td>
                    <td className="py-2.5 px-3 text-slate-400">{item.drive_folder_name || '-'}</td>
                    <td className="py-2.5 px-3 font-mono text-slate-400">{formatBytes(item.size_bytes)}</td>
                    <td className="py-2.5 px-3">
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-mono uppercase ${
                          item.status === 'succeeded'
                            ? 'bg-emerald-500/10 text-emerald-300 border border-emerald-500/30'
                            : 'bg-rose-500/10 text-rose-300 border border-rose-500/30'
                        }`}
                        title={item.error_message || undefined}
                      >
                        {item.status}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-slate-500 font-mono text-[11px] whitespace-nowrap">
                      <span className="inline-flex items-center gap-1">
                        <Clock className="w-3 h-3" />
                        {new Date(item.created_at).toLocaleString()}
                      </span>
                    </td>
                    <td className="py-2.5 px-3 text-right font-mono text-[11px] text-slate-400">
                      {item.drive_file_id ? (
                        <a
                          href={`https://drive.google.com/file/d/${encodeURIComponent(item.drive_file_id)}/view`}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-violet-400 hover:text-violet-300"
                        >
                          <span className="truncate max-w-[110px]">{item.drive_file_id}</span>
                          <ExternalLink className="w-3 h-3" />
                        </a>
                      ) : (
                        <span>-</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
};
