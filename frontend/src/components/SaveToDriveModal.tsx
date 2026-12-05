import React, { useEffect, useState } from 'react';
import {
  X,
  HardDrive,
  FolderPlus,
  Folder,
  CheckCircle2,
  AlertTriangle,
  Loader2,
  UploadCloud,
  ExternalLink,
  Link2,
} from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import {
  DocumentItem,
  DriveClientConfig,
  DriveFolderItem,
  GoogleConnectionStatus,
} from '../types';

interface SaveToDriveModalProps {
  isOpen: boolean;
  onClose: () => void;
  selectedDocuments: DocumentItem[];
  onNavigateToConnectedAccounts?: () => void;
}

interface FileUploadProgress {
  fileId: number;
  filename: string;
  sizeBytes: number;
  status: 'ready' | 'uploading' | 'succeeded' | 'failed';
  progressPct: number;
  driveFileId?: string | null;
  webViewLink?: string | null;
  errorMessage?: string | null;
}

export const SaveToDriveModal: React.FC<SaveToDriveModalProps> = ({
  isOpen,
  onClose,
  selectedDocuments,
  onNavigateToConnectedAccounts,
}) => {
  const [status, setStatus] = useState<GoogleConnectionStatus | null>(null);
  const [config, setConfig] = useState<DriveClientConfig | null>(null);
  const [folders, setFolders] = useState<DriveFolderItem[]>([]);
  const [selectedFolderId, setSelectedFolderId] = useState<string>('');
  const [newFolderName, setNewFolderName] = useState('');
  const [isCreatingFolder, setIsCreatingFolder] = useState(false);

  const [isLoadingMeta, setIsLoadingMeta] = useState(false);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [fileStates, setFileStates] = useState<FileUploadProgress[]>([]);

  useEffect(() => {
    if (!isOpen) return;

    setMetaError(null);
    setFileStates(
      selectedDocuments.map((doc) => ({
        fileId: doc.id,
        filename: doc.filename,
        sizeBytes: doc.size_bytes,
        status: 'ready',
        progressPct: 0,
      }))
    );

    const loadInitialData = async () => {
      setIsLoadingMeta(true);
      try {
        const [connStatus, driveCfg] = await Promise.all([
          api.getGoogleStatus(),
          api.getDriveConfig(),
        ]);
        setStatus(connStatus);
        setConfig(driveCfg);

        if (connStatus.connected) {
          const folderList = await api.listDriveFolders();
          setFolders(folderList);
          const defaultFolder = folderList.find((f) => f.is_default);
          setSelectedFolderId(defaultFolder ? defaultFolder.id : '');
        }
      } catch (err: unknown) {
        setMetaError(getErrorMessage(err, 'Failed to load Google Drive details.'));
      } finally {
        setIsLoadingMeta(false);
      }
    };

    void loadInitialData();
  }, [isOpen, selectedDocuments]);

  if (!isOpen) return null;

  const formatBytes = (bytes: number) => {
    if (!bytes || bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.min(sizes.length - 1, Math.floor(Math.log(bytes) / Math.log(k)));
    return `${parseFloat((bytes / Math.pow(k, i)).toFixed(2))} ${sizes[i]}`;
  };

  const totalBytes = selectedDocuments.reduce((acc, d) => acc + (d.size_bytes || 0), 0);
  const quotaFree = status?.quota?.free_bytes;
  const quotaUnlimited = status?.quota?.unlimited ?? true;
  const insufficientQuota =
    status?.connected && !quotaUnlimited && quotaFree !== null && quotaFree !== undefined && totalBytes > quotaFree;

  const blockedExts = new Set((config?.blocked_extensions || []).map((e) => e.toLowerCase()));
  const maxFileBytes = config?.max_file_size_bytes || 52428800;

  const getLocalValidationError = (doc: DocumentItem): string | null => {
    if (!doc.size_bytes || doc.size_bytes <= 0) return 'Empty file (0 bytes) cannot be uploaded';
    if (doc.size_bytes > maxFileBytes) {
      return `Exceeds max file size (${formatBytes(maxFileBytes)})`;
    }
    const ext = (doc.extension || '').toLowerCase();
    const normalizedExt = ext ? (ext.startsWith('.') ? ext : `.${ext}`) : '';
    if (normalizedExt && blockedExts.has(normalizedExt)) {
      return `File type ${normalizedExt} is blocked`;
    }
    return null;
  };

  const handleCreateFolder = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newFolderName.trim()) return;
    setIsCreatingFolder(true);
    setMetaError(null);
    try {
      const created = await api.createDriveFolder(newFolderName.trim());
      setFolders((prev) => [...prev, created]);
      setSelectedFolderId(created.id);
      setNewFolderName('');
    } catch (err: unknown) {
      setMetaError(getErrorMessage(err, 'Could not create Drive folder.'));
    } finally {
      setIsCreatingFolder(false);
    }
  };

  const handleConnectGoogle = async () => {
    try {
      const res = await api.startGoogleOAuth('/documents');
      window.location.href = res.auth_url;
    } catch (err: unknown) {
      setMetaError(getErrorMessage(err, 'Could not start Google connection.'));
    }
  };

  const handleStartUpload = async () => {
    if (!status?.connected || insufficientQuota || isUploading) return;
    setIsUploading(true);
    setMetaError(null);

    const targetFolderName =
      folders.find((f) => f.id === selectedFolderId)?.name ||
      config?.default_folder_name ||
      'Ferret-Unbury Uploads';

    for (let i = 0; i < selectedDocuments.length; i++) {
      const doc = selectedDocuments[i];
      const localErr = getLocalValidationError(doc);
      if (localErr) {
        setFileStates((prev) =>
          prev.map((item) =>
            item.fileId === doc.id
              ? { ...item, status: 'failed', progressPct: 0, errorMessage: localErr }
              : item
          )
        );
        continue;
      }

      setFileStates((prev) =>
        prev.map((item) =>
          item.fileId === doc.id
            ? { ...item, status: 'uploading', progressPct: 45, errorMessage: null }
            : item
        )
      );

      try {
        const res = await api.uploadToDrive({
          file_ids: [doc.id],
          folder_id: selectedFolderId || undefined,
          folder_name: selectedFolderId ? undefined : targetFolderName,
        });

        const firstResult = res.results[0];
        if (firstResult && firstResult.status === 'succeeded') {
          if (!selectedFolderId && firstResult.drive_folder_id) {
            setSelectedFolderId(firstResult.drive_folder_id);
          }
          setFileStates((prev) =>
            prev.map((item) =>
              item.fileId === doc.id
                ? {
                    ...item,
                    status: 'succeeded',
                    progressPct: 100,
                    driveFileId: firstResult.drive_file_id,
                    webViewLink: firstResult.web_view_link,
                  }
                : item
            )
          );
        } else {
          setFileStates((prev) =>
            prev.map((item) =>
              item.fileId === doc.id
                ? {
                    ...item,
                    status: 'failed',
                    progressPct: 0,
                    errorMessage: firstResult?.error_message || 'Upload failed',
                  }
                : item
            )
          );
        }
      } catch (err: unknown) {
        setFileStates((prev) =>
          prev.map((item) =>
            item.fileId === doc.id
              ? {
                  ...item,
                  status: 'failed',
                  progressPct: 0,
                  errorMessage: getErrorMessage(err, 'Upload failed'),
                }
              : item
          )
        );
      }
    }

    setIsUploading(false);
  };

  return (
    <div className="fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-md flex items-center justify-center p-4 animate-fade-in">
      <div className="bg-slate-900 border border-slate-800 rounded-3xl max-w-2xl w-full p-6 shadow-2xl max-h-[90vh] overflow-y-auto space-y-5">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-slate-800 pb-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-2xl bg-violet-500/10 text-violet-400 border border-violet-500/20">
              <UploadCloud className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-slate-100">Save Selected Files to Google Drive</h3>
              <p className="text-xs text-slate-400">
                {selectedDocuments.length} file(s) selected &bull; {formatBytes(totalBytes)} total
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            disabled={isUploading}
            className="p-2 rounded-xl text-slate-400 hover:text-slate-100 hover:bg-slate-800 disabled:opacity-40"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {metaError && (
          <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0 text-rose-400" />
            <span>{metaError}</span>
          </div>
        )}

        {isLoadingMeta ? (
          <div className="py-10 flex flex-col items-center justify-center gap-2 text-xs text-slate-400">
            <Loader2 className="w-6 h-6 animate-spin text-violet-400" />
            <span>Checking Google Drive connection and available storage...</span>
          </div>
        ) : !status?.connected ? (
          <div className="p-5 rounded-2xl bg-slate-950/80 border border-slate-800 text-center space-y-3">
            <HardDrive className="w-8 h-8 text-violet-400 mx-auto" />
            <h4 className="text-sm font-semibold text-slate-100">
              {status?.needs_reconnect ? 'Reconnect Your Google Account' : 'Connect Your Google Account'}
            </h4>
            <p className="text-xs text-slate-400 max-w-md mx-auto">
              {status?.error_message ||
                'Link your personal Google Drive so selected files are saved directly to your own Drive storage.'}
            </p>
            <div className="flex items-center justify-center gap-2 pt-2">
              <button
                onClick={handleConnectGoogle}
                className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold flex items-center gap-1.5"
              >
                <Link2 className="w-3.5 h-3.5" />
                <span>{status?.needs_reconnect ? 'Reconnect Google Drive' : 'Connect Google Drive'}</span>
              </button>
              {onNavigateToConnectedAccounts && (
                <button
                  onClick={() => {
                    onClose();
                    onNavigateToConnectedAccounts();
                  }}
                  className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs"
                >
                  Open Connected Accounts
                </button>
              )}
            </div>
          </div>
        ) : (
          <>
            {/* Quota & Destination Folder */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="p-4 rounded-2xl bg-slate-950/70 border border-slate-800 space-y-2">
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-400">Account</span>
                  <span className="font-mono text-slate-200 truncate max-w-[180px]">
                    {status.google_account_email}
                  </span>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-slate-400">Free Quota</span>
                  <span className={`font-mono ${insufficientQuota ? 'text-rose-400 font-semibold' : 'text-emerald-400'}`}>
                    {quotaUnlimited ? 'Unlimited' : formatBytes(quotaFree || 0)}
                  </span>
                </div>
                {insufficientQuota && (
                  <p className="text-[11px] text-rose-400 pt-1">
                    Insufficient Google Drive space for {formatBytes(totalBytes)}. Deselect some files or free up Drive storage.
                  </p>
                )}
              </div>

              <div className="p-4 rounded-2xl bg-slate-950/70 border border-slate-800 space-y-2.5">
                <label className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                  <Folder className="w-3.5 h-3.5 text-violet-400" />
                  <span>Destination Drive Folder</span>
                </label>
                <select
                  value={selectedFolderId}
                  onChange={(e) => setSelectedFolderId(e.target.value)}
                  disabled={isUploading}
                  className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-slate-200 focus:outline-none focus:border-violet-500"
                >
                  <option value="">
                    {config?.default_folder_name || 'Ferret-Unbury Uploads'} (Default)
                  </option>
                  {folders.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.name}
                    </option>
                  ))}
                </select>

                <form onSubmit={handleCreateFolder} className="flex gap-1.5">
                  <input
                    type="text"
                    value={newFolderName}
                    onChange={(e) => setNewFolderName(e.target.value)}
                    placeholder="Or create new folder..."
                    disabled={isUploading || isCreatingFolder}
                    className="flex-1 bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-[11px] text-slate-200 placeholder-slate-500 focus:outline-none focus:border-violet-500"
                  />
                  <button
                    type="submit"
                    disabled={!newFolderName.trim() || isCreatingFolder || isUploading}
                    className="px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-slate-200 text-[11px] flex items-center gap-1"
                  >
                    <FolderPlus className="w-3.5 h-3.5" />
                    <span>Create</span>
                  </button>
                </form>
              </div>
            </div>

            {/* Per-file list & progress */}
            <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
              {fileStates.map((item) => {
                const doc = selectedDocuments.find((d) => d.id === item.fileId);
                const preErr = doc && item.status === 'ready' ? getLocalValidationError(doc) : null;
                return (
                  <div
                    key={item.fileId}
                    className="p-3 rounded-xl bg-slate-950/70 border border-slate-800/80 space-y-2 text-xs"
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="truncate">
                        <span className="font-medium text-slate-200 truncate block">{item.filename}</span>
                        <span className="text-[11px] font-mono text-slate-500">
                          {formatBytes(item.sizeBytes)}
                          {item.sizeBytes > 5 * 1024 * 1024 ? ' • Resumable upload (>5 MB)' : ''}
                        </span>
                      </div>

                      <div className="shrink-0 flex items-center gap-2">
                        {item.status === 'ready' && !preErr && (
                          <span className="text-[11px] text-slate-400 font-mono">Ready</span>
                        )}
                        {item.status === 'ready' && preErr && (
                          <span className="text-[11px] text-amber-400">{preErr}</span>
                        )}
                        {item.status === 'uploading' && (
                          <span className="text-[11px] text-violet-300 flex items-center gap-1">
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            Uploading...
                          </span>
                        )}
                        {item.status === 'succeeded' && (
                          <div className="flex items-center gap-2">
                            <span className="text-[11px] text-emerald-400 flex items-center gap-1">
                              <CheckCircle2 className="w-3.5 h-3.5" />
                              Saved
                            </span>
                            {item.webViewLink && (
                              <a
                                href={item.webViewLink}
                                target="_blank"
                                rel="noreferrer"
                                className="text-[11px] text-violet-400 hover:text-violet-300 inline-flex items-center gap-1"
                              >
                                <span>Open</span>
                                <ExternalLink className="w-3 h-3" />
                              </a>
                            )}
                          </div>
                        )}
                        {item.status === 'failed' && (
                          <span className="text-[11px] text-rose-400 max-w-[220px] truncate" title={item.errorMessage || ''}>
                            {item.errorMessage || 'Failed'}
                          </span>
                        )}
                      </div>
                    </div>

                    {(item.status === 'uploading' || item.status === 'succeeded') && (
                      <div className="w-full h-1.5 bg-slate-800 rounded-full overflow-hidden">
                        <div
                          className={`h-full transition-all duration-300 ${
                            item.status === 'succeeded' ? 'bg-emerald-500' : 'bg-violet-500 animate-pulse'
                          }`}
                          style={{ width: `${item.progressPct}%` }}
                        />
                      </div>
                    )}
                  </div>
                );
              })}
            </div>

            {/* Footer actions */}
            <div className="flex items-center justify-end gap-2.5 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={onClose}
                disabled={isUploading}
                className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-40 text-xs text-slate-300"
              >
                Close
              </button>
              <button
                type="button"
                onClick={handleStartUpload}
                disabled={isUploading || insufficientQuota || selectedDocuments.length === 0}
                className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-40 text-white text-xs font-semibold flex items-center gap-2 shadow-lg shadow-violet-950/40"
              >
                {isUploading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <UploadCloud className="w-3.5 h-3.5" />}
                <span>{isUploading ? 'Uploading to Drive...' : 'Upload Selected Files'}</span>
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
};
