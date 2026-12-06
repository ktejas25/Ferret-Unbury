import React, { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  KeyRound,
  Laptop,
  Loader2,
  Lock,
  LogOut,
  Mail,
  Shield,
  ShieldCheck,
  Smartphone,
  Trash2,
} from 'lucide-react';
import { api, getErrorMessage } from '../../api/client';
import {
  FullUserProfile,
  SessionListResponse,
  TwoFactorSetupResponse,
  UserPreferences,
} from '../../types';
import { ConfirmDialog } from '../ConfirmDialog';
import { formatUserDateTime } from '../../utils/preferences';

interface SecuritySectionProps {
  profile: FullUserProfile;
  preferences?: UserPreferences;
  onProfileUpdated: (updated: FullUserProfile) => void;
  onSignedOut: () => void;
}

function evaluatePasswordStrength(pw: string) {
  let score = 0;
  const hasMinLen = pw.length >= 8;
  const hasLongLen = pw.length >= 12;
  const hasLetter = /[A-Za-z]/.test(pw);
  const hasMixedCase = /[a-z]/.test(pw) && /[A-Z]/.test(pw);
  const hasNumber = /[0-9]/.test(pw);
  const hasSymbol = /[^A-Za-z0-9]/.test(pw);

  if (hasMinLen) score += 1;
  if (hasLetter && hasNumber) score += 1;
  if (hasMixedCase) score += 1;
  if (hasSymbol) score += 1;
  if (hasLongLen) score += 1;

  if (!pw) return { score: 0, label: 'Empty', color: 'bg-slate-800', textColor: 'text-slate-400', checks: { hasMinLen, hasLetter, hasNumber, hasMixedCase, hasSymbol } };
  if (score <= 2) return { score, label: 'Weak', color: 'bg-rose-500', textColor: 'text-rose-400', checks: { hasMinLen, hasLetter, hasNumber, hasMixedCase, hasSymbol } };
  if (score === 3) return { score, label: 'Fair', color: 'bg-amber-500', textColor: 'text-amber-400', checks: { hasMinLen, hasLetter, hasNumber, hasMixedCase, hasSymbol } };
  if (score === 4) return { score, label: 'Good', color: 'bg-indigo-500', textColor: 'text-indigo-400', checks: { hasMinLen, hasLetter, hasNumber, hasMixedCase, hasSymbol } };
  return { score, label: 'Strong', color: 'bg-emerald-500', textColor: 'text-emerald-400', checks: { hasMinLen, hasLetter, hasNumber, hasMixedCase, hasSymbol } };
}

export const SecuritySection: React.FC<SecuritySectionProps> = ({
  profile,
  preferences,
  onProfileUpdated,
  onSignedOut,
}) => {
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  // Change Password
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [revokeOthersOnPwChange, setRevokeOthersOnPwChange] = useState(true);
  const [isChangingPw, setIsChangingPw] = useState(false);

  // OTP Login Settings
  const [otpTogglePassword, setOtpTogglePassword] = useState('');
  const [isUpdatingOtp, setIsUpdatingOtp] = useState(false);

  // TOTP 2FA
  const [twoFaSetup, setTwoFaSetup] = useState<TwoFactorSetupResponse | null>(null);
  const [twoFaVerifyCode, setTwoFaVerifyCode] = useState('');
  const [isTwoFaLoading, setIsTwoFaLoading] = useState(false);
  const [copiedSecret, setCopiedSecret] = useState(false);
  const [disable2FaOpen, setDisable2FaOpen] = useState(false);
  const [disable2FaPassword, setDisable2FaPassword] = useState('');
  const [disable2FaCode, setDisable2FaCode] = useState('');

  // Active Sessions
  const {
    data: sessionData,
    isLoading: sessionsLoading,
    refetch: refetchSessions,
  } = useQuery<SessionListResponse>({
    queryKey: ['userActiveSessions'],
    queryFn: () => api.getSessions(),
  });
  const [revokingSessionId, setRevokingSessionId] = useState<number | null>(null);
  const [logoutAllConfirmOpen, setLogoutAllConfirmOpen] = useState(false);
  const [isLoggingOutAll, setIsLoggingOutAll] = useState(false);

  // Account Deletion
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false);
  const [deleteConfirmText, setDeleteConfirmText] = useState('');
  const [deletePassword, setDeletePassword] = useState('');
  const [isDeletingAccount, setIsDeletingAccount] = useState(false);

  const strength = evaluatePasswordStrength(newPassword);

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);

    if (profile.has_password && !currentPassword) {
      setBanner({ type: 'error', message: 'Please enter your current password.' });
      return;
    }
    if (newPassword.length < 8 || !/[A-Za-z]/.test(newPassword) || !/[0-9]/.test(newPassword)) {
      setBanner({ type: 'error', message: 'New password must be at least 8 characters and include a letter and a number.' });
      return;
    }
    if (newPassword !== confirmPassword) {
      setBanner({ type: 'error', message: 'New password and confirmation do not match.' });
      return;
    }

    setIsChangingPw(true);
    try {
      const res = await api.changePassword({
        current_password: profile.has_password ? currentPassword : undefined,
        new_password: newPassword,
        confirm_password: confirmPassword,
        revoke_other_sessions: revokeOthersOnPwChange,
      });
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      const refreshed = await api.getProfile();
      onProfileUpdated(refreshed);
      await refetchSessions();
      setBanner({
        type: 'success',
        message:
          res.revoked_other_sessions > 0
            ? `${res.message} Signed out ${res.revoked_other_sessions} other session(s).`
            : res.message,
      });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to update password.') });
    } finally {
      setIsChangingPw(false);
    }
  };

  const handleToggleOtpLogin = async () => {
    setBanner(null);
    if (profile.has_password && !otpTogglePassword) {
      setBanner({ type: 'error', message: 'Enter your current password below to update Email OTP settings.' });
      return;
    }
    setIsUpdatingOtp(true);
    try {
      const updated = await api.updateOtpSettings({
        otp_login_enabled: !profile.otp_login_enabled,
        current_password: profile.has_password ? otpTogglePassword : undefined,
      });
      onProfileUpdated(updated);
      setOtpTogglePassword('');
      setBanner({
        type: 'success',
        message: updated.otp_login_enabled
          ? 'Email OTP verification on login is now enabled.'
          : 'Email OTP verification on login has been disabled.',
      });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to update OTP settings.') });
    } finally {
      setIsUpdatingOtp(false);
    }
  };

  const handleStart2FaSetup = async () => {
    setBanner(null);
    setIsTwoFaLoading(true);
    try {
      const res = await api.setupTwoFactor();
      setTwoFaSetup(res);
      setTwoFaVerifyCode('');
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Could not start 2FA setup.') });
    } finally {
      setIsTwoFaLoading(false);
    }
  };

  const handleVerify2Fa = async (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);
    setIsTwoFaLoading(true);
    try {
      const updated = await api.verifyTwoFactor(twoFaVerifyCode.trim());
      onProfileUpdated(updated);
      setTwoFaSetup(null);
      setTwoFaVerifyCode('');
      setBanner({ type: 'success', message: 'Two-factor authentication (TOTP) is now enabled.' });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Invalid authenticator verification code.') });
    } finally {
      setIsTwoFaLoading(false);
    }
  };

  const handleDisable2Fa = async () => {
    setBanner(null);
    setIsTwoFaLoading(true);
    try {
      const updated = await api.disableTwoFactor({
        current_password: disable2FaPassword || undefined,
        code: disable2FaCode.trim() || undefined,
      });
      onProfileUpdated(updated);
      setDisable2FaOpen(false);
      setDisable2FaPassword('');
      setDisable2FaCode('');
      setBanner({ type: 'success', message: 'Two-factor authentication has been disabled.' });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to disable 2FA.') });
    } finally {
      setIsTwoFaLoading(false);
    }
  };

  const handleRevokeSession = async (sessionId: number) => {
    setBanner(null);
    setRevokingSessionId(sessionId);
    try {
      const res = await api.revokeSession(sessionId);
      if (res.revoked_current) {
        onSignedOut();
        return;
      }
      await refetchSessions();
      setBanner({ type: 'success', message: 'Session revoked successfully.' });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to revoke session.') });
    } finally {
      setRevokingSessionId(null);
    }
  };

  const handleLogoutAll = async () => {
    setBanner(null);
    setIsLoggingOutAll(true);
    try {
      const res = await api.logoutAllSessions(true);
      setLogoutAllConfirmOpen(false);
      if (res.logged_out_current) {
        onSignedOut();
      }
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to sign out all devices.') });
      setIsLoggingOutAll(false);
    }
  };

  const handleDeleteAccount = async () => {
    setBanner(null);
    setIsDeletingAccount(true);
    try {
      await api.deleteAccount({
        confirmation_text: deleteConfirmText.trim(),
        current_password: profile.has_password ? deletePassword : undefined,
      });
      setDeleteDialogOpen(false);
      onSignedOut();
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to delete account.') });
      setIsDeletingAccount(false);
    }
  };

  return (
    <div className="space-y-6 animate-fade-in">
      {banner && (
        <div
          role={banner.type === 'error' ? 'alert' : 'status'}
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

      {/* Password Management Card */}
      <form onSubmit={handleChangePassword} className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-5">
        <div className="flex items-start justify-between gap-4 border-b border-slate-800/70 pb-4">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-2xl bg-violet-500/10 border border-violet-500/20 text-violet-400">
              <Lock className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-100">
                {profile.has_password ? 'Change Password' : 'Set Local Password'}
              </h3>
              <p className="text-xs text-slate-400 mt-0.5">
                {profile.has_password
                  ? 'Verify your current password and choose a strong new password.'
                  : 'Add a password to enable Email & OTP login alongside Google Sign-In.'}
              </p>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          {profile.has_password && (
            <div className="md:col-span-2">
              <label htmlFor="sec-current-pw" className="block font-semibold text-slate-200 mb-1.5">
                Current Password
              </label>
              <input
                id="sec-current-pw"
                type="password"
                required
                value={currentPassword}
                onChange={(e) => setCurrentPassword(e.target.value)}
                placeholder="Enter current password"
                className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
              />
            </div>
          )}

          <div>
            <label htmlFor="sec-new-pw" className="block font-semibold text-slate-200 mb-1.5">
              New Password
            </label>
            <input
              id="sec-new-pw"
              type="password"
              required
              minLength={8}
              maxLength={72}
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              placeholder="Minimum 8 characters"
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
          </div>

          <div>
            <label htmlFor="sec-confirm-pw" className="block font-semibold text-slate-200 mb-1.5">
              Confirm New Password
            </label>
            <input
              id="sec-confirm-pw"
              type="password"
              required
              minLength={8}
              maxLength={72}
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              placeholder="Re-enter new password"
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
          </div>
        </div>

        {/* Password Strength Indicator */}
        {newPassword && (
          <div className="p-4 rounded-xl bg-slate-950/70 border border-slate-800/80 space-y-2.5 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-slate-400">Password Strength</span>
              <span className={`font-semibold font-mono ${strength.textColor}`}>{strength.label}</span>
            </div>
            <div className="grid grid-cols-5 gap-1.5">
              {[1, 2, 3, 4, 5].map((idx) => (
                <div
                  key={idx}
                  className={`h-1.5 rounded-full transition-colors ${
                    strength.score >= idx ? strength.color : 'bg-slate-800'
                  }`}
                />
              ))}
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 text-[11px]">
              <span className={strength.checks.hasMinLen ? 'text-emerald-400' : 'text-slate-500'}>
                {strength.checks.hasMinLen ? '✓' : '○'} 8+ chars
              </span>
              <span className={strength.checks.hasLetter && strength.checks.hasNumber ? 'text-emerald-400' : 'text-slate-500'}>
                {strength.checks.hasLetter && strength.checks.hasNumber ? '✓' : '○'} Letter &amp; number
              </span>
              <span className={strength.checks.hasMixedCase ? 'text-emerald-400' : 'text-slate-500'}>
                {strength.checks.hasMixedCase ? '✓' : '○'} Upper &amp; lower
              </span>
              <span className={strength.checks.hasSymbol ? 'text-emerald-400' : 'text-slate-500'}>
                {strength.checks.hasSymbol ? '✓' : '○'} Symbol
              </span>
            </div>
          </div>
        )}

        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2 border-t border-slate-800/70 text-xs">
          <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={revokeOthersOnPwChange}
              onChange={(e) => setRevokeOthersOnPwChange(e.target.checked)}
              className="rounded border-slate-700 bg-slate-950 text-violet-600 focus:ring-violet-500"
            />
            <span>Sign out all other active devices after changing password</span>
          </label>

          <button
            type="submit"
            disabled={isChangingPw}
            className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white font-semibold flex items-center gap-1.5 self-start sm:self-auto transition"
          >
            {isChangingPw ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <KeyRound className="w-3.5 h-3.5" />}
            <span>{profile.has_password ? 'Update Password' : 'Set Password'}</span>
          </button>
        </div>
      </form>

      {/* Email Verification, OTP & TOTP Two-Factor Authentication */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Email Verification & OTP Settings */}
        <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <Mail className="w-4 h-4 text-violet-400" />
              <h3 className="text-sm font-bold text-slate-100">Email OTP Authentication</h3>
            </div>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[10px] font-mono border ${
                profile.email_verified
                  ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                  : 'bg-amber-500/10 text-amber-300 border-amber-500/30'
              }`}
            >
              {profile.email_verified ? 'Email Verified' : 'Pending Verification'}
            </span>
          </div>

          <p className="text-xs text-slate-400 leading-relaxed">
            When enabled, password sign-ins require a 6-digit one-time verification code sent to{' '}
            <span className="text-slate-200 font-medium">{profile.email}</span>.
          </p>

          <div className="p-3.5 rounded-xl bg-slate-950/70 border border-slate-800 flex items-center justify-between text-xs">
            <span className="font-medium text-slate-200">Require Email OTP on Login</span>
            <span
              className={`font-mono text-[11px] ${
                profile.otp_login_enabled ? 'text-emerald-400' : 'text-slate-400'
              }`}
            >
              {profile.otp_login_enabled ? 'Enabled' : 'Disabled'}
            </span>
          </div>

          {profile.has_password && (
            <div className="text-xs">
              <label className="block text-[11px] text-slate-400 mb-1">
                Confirm current password to change OTP requirement
              </label>
              <input
                type="password"
                value={otpTogglePassword}
                onChange={(e) => setOtpTogglePassword(e.target.value)}
                placeholder="Current password"
                className="w-full px-3 py-2 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 text-xs focus:outline-none focus:ring-2 focus:ring-violet-500/50"
              />
            </div>
          )}

          <button
            type="button"
            disabled={isUpdatingOtp}
            onClick={handleToggleOtpLogin}
            className="w-full py-2 px-4 rounded-xl bg-slate-800 hover:bg-slate-700 disabled:opacity-50 text-slate-200 text-xs font-semibold flex items-center justify-center gap-2 border border-slate-700/70 transition"
          >
            {isUpdatingOtp && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
            <span>{profile.otp_login_enabled ? 'Disable Email OTP Login' : 'Enable Email OTP Login'}</span>
          </button>
        </div>

        {/* TOTP Two-Factor Authentication */}
        <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2.5">
              <Smartphone className="w-4 h-4 text-indigo-400" />
              <h3 className="text-sm font-bold text-slate-100">Authenticator App (2FA)</h3>
            </div>
            <span
              className={`px-2.5 py-0.5 rounded-full text-[10px] font-mono border ${
                profile.two_factor_enabled
                  ? 'bg-emerald-500/10 text-emerald-300 border-emerald-500/30'
                  : 'bg-slate-800 text-slate-400 border-slate-700'
              }`}
            >
              {profile.two_factor_enabled ? 'Enabled' : 'Not Configured'}
            </span>
          </div>

          <p className="text-xs text-slate-400 leading-relaxed">
            Use an RFC 6238 TOTP authenticator app (Google Authenticator, 1Password, Authy) for time-based 6-digit verification codes.
          </p>

          {!profile.two_factor_enabled && !twoFaSetup && (
            <button
              type="button"
              disabled={isTwoFaLoading}
              onClick={handleStart2FaSetup}
              className="w-full py-2 px-4 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center justify-center gap-2 transition"
            >
              {isTwoFaLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <ShieldCheck className="w-3.5 h-3.5" />}
              <span>Set Up Authenticator 2FA</span>
            </button>
          )}

          {!profile.two_factor_enabled && twoFaSetup && (
            <form onSubmit={handleVerify2Fa} className="space-y-3 p-4 rounded-xl bg-slate-950/80 border border-slate-800 text-xs">
              <div className="space-y-1">
                <span className="text-[11px] text-slate-400 block">
                  1. Add this setup key to your authenticator app:
                </span>
                <div className="flex items-center justify-between gap-2 p-2.5 rounded-lg bg-slate-900 border border-slate-800 font-mono text-[11px] text-violet-300">
                  <span className="truncate select-all">{twoFaSetup.secret}</span>
                  <button
                    type="button"
                    onClick={() => {
                      navigator.clipboard?.writeText(twoFaSetup.secret);
                      setCopiedSecret(true);
                      window.setTimeout(() => setCopiedSecret(false), 2000);
                    }}
                    className="text-slate-400 hover:text-slate-100 shrink-0 flex items-center gap-1"
                  >
                    {copiedSecret ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                    <span>{copiedSecret ? 'Copied' : 'Copy'}</span>
                  </button>
                </div>
              </div>

              <div>
                <label className="text-[11px] text-slate-400 block mb-1">
                  2. Enter the 6-digit code from your authenticator app:
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    required
                    value={twoFaVerifyCode}
                    onChange={(e) => setTwoFaVerifyCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    placeholder="000000"
                    className="flex-1 px-3 py-2 bg-slate-900 border border-slate-700 rounded-xl text-slate-100 font-mono text-center tracking-widest focus:outline-none focus:ring-2 focus:ring-violet-500"
                  />
                  <button
                    type="submit"
                    disabled={isTwoFaLoading || twoFaVerifyCode.length !== 6}
                    className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-semibold"
                  >
                    Activate
                  </button>
                  <button
                    type="button"
                    onClick={() => setTwoFaSetup(null)}
                    className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            </form>
          )}

          {profile.two_factor_enabled && (
            <button
              type="button"
              onClick={() => setDisable2FaOpen(true)}
              className="w-full py-2 px-4 rounded-xl bg-rose-950/40 hover:bg-rose-600 text-rose-300 hover:text-white border border-rose-800/40 text-xs font-semibold transition"
            >
              Disable Authenticator 2FA
            </button>
          )}
        </div>
      </div>

      {/* Active Sessions Management */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800/70 pb-4">
          <div>
            <h3 className="text-sm font-bold text-slate-100 flex items-center gap-2">
              <Laptop className="w-4 h-4 text-violet-400" />
              <span>Active Sessions &amp; Devices</span>
            </h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Last sign-in: <span className="font-mono text-slate-300">{formatUserDateTime(profile.last_login_at, preferences)}</span>
              {profile.last_login_ip ? ` from ${profile.last_login_ip}` : ''}
            </p>
          </div>

          <button
            type="button"
            onClick={() => setLogoutAllConfirmOpen(true)}
            className="px-3.5 py-2 rounded-xl bg-rose-950/40 hover:bg-rose-600 text-rose-300 hover:text-white border border-rose-800/40 text-xs font-semibold flex items-center gap-1.5 self-start transition"
          >
            <LogOut className="w-3.5 h-3.5" />
            <span>Logout From All Devices</span>
          </button>
        </div>

        {sessionsLoading ? (
          <div className="space-y-2.5">
            {[1, 2].map((i) => (
              <div key={i} className="h-16 rounded-xl bg-slate-800/50 animate-pulse" />
            ))}
          </div>
        ) : !sessionData || sessionData.sessions.length === 0 ? (
          <div className="py-8 text-center text-xs text-slate-500 border border-dashed border-slate-800 rounded-xl">
            No active sessions found.
          </div>
        ) : (
          <div className="space-y-2.5">
            {sessionData.sessions.map((s) => (
              <div
                key={s.id}
                className="p-4 rounded-xl bg-slate-950/70 border border-slate-800/80 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
              >
                <div className="flex items-start gap-3 min-w-0">
                  <div className="p-2 rounded-xl bg-slate-900 border border-slate-800 text-violet-400 shrink-0">
                    <Shield className="w-4 h-4" />
                  </div>
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-xs font-semibold text-slate-100">{s.device_summary}</span>
                      {s.is_current && (
                        <span className="px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/10 text-emerald-300 border border-emerald-500/30">
                          Current Session
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] font-mono text-slate-400">
                      IP: {s.ip_address || 'unknown'} • Last active: {formatUserDateTime(s.last_active_at || s.created_at, preferences)}
                    </p>
                    <p className="text-[10px] font-mono text-slate-500">
                      Signed in: {formatUserDateTime(s.created_at, preferences)} • Expires: {formatUserDateTime(s.expires_at, preferences)}
                    </p>
                  </div>
                </div>

                <button
                  type="button"
                  disabled={revokingSessionId === s.id}
                  onClick={() => handleRevokeSession(s.id)}
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-rose-600 text-slate-300 hover:text-white text-xs font-medium shrink-0 self-start sm:self-center transition"
                >
                  {revokingSessionId === s.id ? 'Revoking...' : s.is_current ? 'Sign Out' : 'Revoke'}
                </button>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Danger Zone: Account Deletion */}
      <div className="bg-rose-950/15 border border-rose-800/40 rounded-2xl p-6 shadow-xl flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div className="space-y-1">
          <h3 className="text-sm font-bold text-rose-300 flex items-center gap-2">
            <Trash2 className="w-4 h-4" />
            <span>Delete Account</span>
          </h3>
          <p className="text-xs text-slate-400 max-w-2xl leading-relaxed">
            Permanently delete your Ferret-Unbury account, indexed workspace metadata, preferences, and active sessions. Connected Google OAuth tokens are safely revoked without deleting files inside your Google Drive.
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            setDeleteConfirmText('');
            setDeletePassword('');
            setDeleteDialogOpen(true);
          }}
          className="px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-semibold shrink-0 shadow-lg shadow-rose-950/40 transition"
        >
          Delete Account
        </button>
      </div>

      {/* Confirmation Dialogs */}
      <ConfirmDialog
        isOpen={logoutAllConfirmOpen}
        title="Logout From All Devices?"
        description="This will immediately invalidate every active session including this browser. You will need to sign in again."
        confirmLabel="Logout All Devices"
        variant="warning"
        isLoading={isLoggingOutAll}
        onConfirm={handleLogoutAll}
        onCancel={() => setLogoutAllConfirmOpen(false)}
      />

      <ConfirmDialog
        isOpen={disable2FaOpen}
        title="Disable Two-Factor Authentication?"
        description="Provide your current password or a valid 6-digit authenticator code to disable TOTP 2FA."
        confirmLabel="Disable 2FA"
        variant="warning"
        isLoading={isTwoFaLoading}
        confirmDisabled={!disable2FaPassword && disable2FaCode.length !== 6}
        onConfirm={handleDisable2Fa}
        onCancel={() => setDisable2FaOpen(false)}
      >
        <div className="space-y-3 text-xs">
          {profile.has_password && (
            <div>
              <label className="block font-medium text-slate-300 mb-1">Current Password</label>
              <input
                type="password"
                value={disable2FaPassword}
                onChange={(e) => setDisable2FaPassword(e.target.value)}
                placeholder="Current password"
                className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-xl text-slate-100"
              />
            </div>
          )}
          <div>
            <label className="block font-medium text-slate-300 mb-1">
              {profile.has_password ? 'Or 6-digit Authenticator Code' : '6-digit Authenticator Code'}
            </label>
            <input
              type="text"
              inputMode="numeric"
              maxLength={6}
              value={disable2FaCode}
              onChange={(e) => setDisable2FaCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
              placeholder="000000"
              className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-xl text-slate-100 font-mono"
            />
          </div>
        </div>
      </ConfirmDialog>

      <ConfirmDialog
        isOpen={deleteDialogOpen}
        title="Permanently Delete Account?"
        description="This action cannot be undone. All your workspace metadata, collections, preferences, and sessions will be permanently deleted."
        confirmLabel="Permanently Delete"
        variant="danger"
        isLoading={isDeletingAccount}
        confirmDisabled={
          deleteConfirmText.trim().toUpperCase() !== 'DELETE' || (profile.has_password && !deletePassword)
        }
        onConfirm={handleDeleteAccount}
        onCancel={() => setDeleteDialogOpen(false)}
      >
        <div className="space-y-3 text-xs">
          <div>
            <label className="block font-medium text-slate-300 mb-1">
              Type <span className="font-mono text-rose-400 font-bold">DELETE</span> to confirm
            </label>
            <input
              type="text"
              value={deleteConfirmText}
              onChange={(e) => setDeleteConfirmText(e.target.value)}
              placeholder="DELETE"
              className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-xl text-slate-100 font-mono"
            />
          </div>
          {profile.has_password && (
            <div>
              <label className="block font-medium text-slate-300 mb-1">Current Password</label>
              <input
                type="password"
                value={deletePassword}
                onChange={(e) => setDeletePassword(e.target.value)}
                placeholder="Enter your password"
                className="w-full px-3 py-2 bg-slate-950 border border-slate-800 rounded-xl text-slate-100"
              />
            </div>
          )}
        </div>
      </ConfirmDialog>
    </div>
  );
};
