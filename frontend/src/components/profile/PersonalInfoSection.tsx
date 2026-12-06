import React, { useEffect, useRef, useState } from 'react';
import {
  Camera,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Mail,
  Save,
  Trash2,
  X,
  Edit3,
  KeyRound,
  RotateCcw,
} from 'lucide-react';
import { api, getErrorMessage } from '../../api/client';
import { FullUserProfile } from '../../types';
import { UserAvatar } from '../UserAvatar';
import { COMMON_COUNTRIES, COMMON_TIMEZONES } from '../../utils/preferences';

interface PersonalInfoSectionProps {
  profile: FullUserProfile;
  onProfileUpdated: (updated: FullUserProfile) => void;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;
const USERNAME_RE = /^[a-z0-9](?:[a-z0-9._-]{1,30}[a-z0-9])?$/;

export const PersonalInfoSection: React.FC<PersonalInfoSectionProps> = ({
  profile,
  onProfileUpdated,
}) => {
  const [isEditing, setIsEditing] = useState(false);

  // Form fields
  const [fullName, setFullName] = useState(profile.full_name || '');
  const [username, setUsername] = useState(profile.username || '');
  const [phoneNumber, setPhoneNumber] = useState(profile.phone_number || '');
  const [dateOfBirth, setDateOfBirth] = useState(profile.date_of_birth || '');
  const [country, setCountry] = useState(profile.country || '');
  const [timezone, setTimezone] = useState(profile.timezone || 'UTC');
  const [bio, setBio] = useState(profile.bio || '');

  // Username check
  const [usernameStatus, setUsernameStatus] = useState<{
    checking: boolean;
    available: boolean | null;
    message: string;
  }>({ checking: false, available: null, message: '' });

  // Avatar upload state
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const [avatarPreview, setAvatarPreview] = useState<string | null>(null);
  const [pendingAvatarFile, setPendingAvatarFile] = useState<File | null>(null);
  const [isAvatarLoading, setIsAvatarLoading] = useState(false);

  // Personal info save state
  const [isSaving, setIsSaving] = useState(false);
  const [banner, setBanner] = useState<{ type: 'success' | 'error'; message: string } | null>(null);

  // Email change OTP workflow state
  const [isEmailModalOpen, setIsEmailModalOpen] = useState(false);
  const [emailStep, setEmailStep] = useState<'input' | 'otp'>('input');
  const [newEmail, setNewEmail] = useState('');
  const [emailCurrentPassword, setEmailCurrentPassword] = useState('');
  const [emailChallengeToken, setEmailChallengeToken] = useState('');
  const [emailOtpCode, setEmailOtpCode] = useState('');
  const [emailResendCooldown, setEmailResendCooldown] = useState(0);
  const [isEmailLoading, setIsEmailLoading] = useState(false);
  const [emailError, setEmailError] = useState<string | null>(null);
  const [emailInfo, setEmailInfo] = useState<string | null>(null);

  const resetFormToProfile = () => {
    setFullName(profile.full_name || '');
    setUsername(profile.username || '');
    setPhoneNumber(profile.phone_number || '');
    setDateOfBirth(profile.date_of_birth || '');
    setCountry(profile.country || '');
    setTimezone(profile.timezone || 'UTC');
    setBio(profile.bio || '');
    setUsernameStatus({ checking: false, available: null, message: '' });
  };

  useEffect(() => {
    if (!isEditing) {
      resetFormToProfile();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile, isEditing]);

  useEffect(() => {
    if (emailResendCooldown <= 0) return;
    const t = window.setInterval(() => {
      setEmailResendCooldown((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(t);
  }, [emailResendCooldown]);

  // Debounced username uniqueness check
  useEffect(() => {
    if (!isEditing) return;
    const cleaned = username.trim().toLowerCase();
    if (!cleaned || cleaned === (profile.username || '').toLowerCase()) {
      setUsernameStatus({ checking: false, available: null, message: '' });
      return;
    }
    if (!USERNAME_RE.test(cleaned)) {
      setUsernameStatus({
        checking: false,
        available: false,
        message: '3-32 chars: lowercase letters, numbers, dots, underscores, or hyphens.',
      });
      return;
    }
    let active = true;
    setUsernameStatus({ checking: true, available: null, message: 'Checking availability...' });
    const timer = window.setTimeout(async () => {
      try {
        const res = await api.checkUsernameAvailable(cleaned);
        if (!active) return;
        setUsernameStatus({ checking: false, available: res.available, message: res.message });
      } catch {
        if (!active) return;
        setUsernameStatus({ checking: false, available: null, message: '' });
      }
    }, 350);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [username, isEditing, profile.username]);

  const handleAvatarFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBanner(null);

    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
      setBanner({ type: 'error', message: 'Please select a PNG, JPEG, or WEBP image.' });
      return;
    }
    if (file.size > 5 * 1024 * 1024) {
      setBanner({ type: 'error', message: 'Profile picture must be 5 MB or smaller.' });
      return;
    }

    const reader = new FileReader();
    reader.onload = () => {
      setAvatarPreview(typeof reader.result === 'string' ? reader.result : null);
      setPendingAvatarFile(file);
    };
    reader.readAsDataURL(file);
  };

  const handleUploadAvatar = async () => {
    if (!pendingAvatarFile) return;
    setIsAvatarLoading(true);
    setBanner(null);
    try {
      const updated = await api.uploadAvatar(pendingAvatarFile);
      onProfileUpdated(updated);
      setPendingAvatarFile(null);
      setAvatarPreview(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      setBanner({ type: 'success', message: 'Profile picture updated successfully.' });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to upload profile picture.') });
    } finally {
      setIsAvatarLoading(false);
    }
  };

  const handleCancelAvatarPreview = () => {
    setPendingAvatarFile(null);
    setAvatarPreview(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleRemoveAvatar = async () => {
    setIsAvatarLoading(true);
    setBanner(null);
    try {
      const updated = await api.removeAvatar();
      onProfileUpdated(updated);
      setPendingAvatarFile(null);
      setAvatarPreview(null);
      setBanner({ type: 'success', message: 'Profile picture removed.' });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to remove profile picture.') });
    } finally {
      setIsAvatarLoading(false);
    }
  };

  const handleSavePersonal = async (e: React.FormEvent) => {
    e.preventDefault();
    setBanner(null);

    if (fullName.trim().length < 2 || fullName.trim().length > 120) {
      setBanner({ type: 'error', message: 'Full name must be between 2 and 120 characters.' });
      return;
    }
    if (username.trim() && usernameStatus.available === false) {
      setBanner({ type: 'error', message: usernameStatus.message || 'Please choose an available username.' });
      return;
    }

    setIsSaving(true);
    try {
      const updated = await api.updatePersonalInfo({
        full_name: fullName.trim(),
        username: username.trim() || null,
        phone_number: phoneNumber.trim() || null,
        date_of_birth: dateOfBirth || null,
        country: country.trim() || null,
        timezone: timezone || 'UTC',
        bio: bio.trim() || null,
      });
      onProfileUpdated(updated);
      setIsEditing(false);
      setBanner({ type: 'success', message: 'Personal information saved successfully.' });
    } catch (err: unknown) {
      setBanner({ type: 'error', message: getErrorMessage(err, 'Failed to save personal information.') });
    } finally {
      setIsSaving(false);
    }
  };

  const openEmailChangeModal = () => {
    setNewEmail('');
    setEmailCurrentPassword('');
    setEmailChallengeToken('');
    setEmailOtpCode('');
    setEmailError(null);
    setEmailInfo(null);
    setEmailStep('input');
    setIsEmailModalOpen(true);
  };

  const handleRequestEmailChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setEmailError(null);
    setEmailInfo(null);

    const trimmed = newEmail.trim().toLowerCase();
    if (!EMAIL_RE.test(trimmed)) {
      setEmailError('Please enter a valid email address.');
      return;
    }
    if (trimmed === profile.email.toLowerCase()) {
      setEmailError('New email must be different from your current email.');
      return;
    }
    if (profile.has_password && !emailCurrentPassword) {
      setEmailError('Please enter your current password to authorize this change.');
      return;
    }

    setIsEmailLoading(true);
    try {
      const res = await api.requestEmailChange({
        new_email: trimmed,
        current_password: profile.has_password ? emailCurrentPassword : undefined,
      });
      setEmailChallengeToken(res.challenge_token);
      setEmailResendCooldown(res.resend_cooldown_seconds);
      setEmailInfo(res.message);
      setEmailStep('otp');
    } catch (err: unknown) {
      setEmailError(getErrorMessage(err, 'Failed to send verification code.'));
    } finally {
      setIsEmailLoading(false);
    }
  };

  const handleConfirmEmailChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setEmailError(null);
    if (!/^\d{6}$/.test(emailOtpCode.trim())) {
      setEmailError('Please enter the 6-digit verification code sent to your new email.');
      return;
    }
    setIsEmailLoading(true);
    try {
      const updated = await api.confirmEmailChange({
        challenge_token: emailChallengeToken,
        code: emailOtpCode.trim(),
      });
      onProfileUpdated(updated);
      setIsEmailModalOpen(false);
      setBanner({ type: 'success', message: `Email address updated and verified to ${updated.email}.` });
    } catch (err: unknown) {
      setEmailError(getErrorMessage(err, 'Failed to verify OTP code.'));
    } finally {
      setIsEmailLoading(false);
    }
  };

  const handleResendEmailOtp = async () => {
    if (emailResendCooldown > 0 || isEmailLoading) return;
    setEmailError(null);
    setIsEmailLoading(true);
    try {
      const res = await api.resendEmailChangeOtp(emailChallengeToken);
      setEmailChallengeToken(res.challenge_token);
      setEmailResendCooldown(res.resend_cooldown_seconds);
      setEmailInfo('A new 6-digit verification code has been sent.');
    } catch (err: unknown) {
      setEmailError(getErrorMessage(err, 'Failed to resend code.'));
    } finally {
      setIsEmailLoading(false);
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

      {/* Profile Picture Card */}
      <div className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-5">
          <div className="flex items-center gap-4">
            <UserAvatar
              fullName={profile.full_name}
              email={profile.email}
              avatarUrl={avatarPreview || profile.avatar_url}
              size="lg"
              className="ring-2 ring-violet-500/30"
            />
            <div>
              <h3 className="text-sm font-bold text-slate-100">Profile Picture</h3>
              <p className="text-xs text-slate-400 mt-0.5">
                PNG, JPEG, or WEBP up to 5 MB. Automatically cropped and metadata-stripped.
              </p>
              {avatarPreview && (
                <p className="text-[11px] text-violet-300 font-medium mt-1">
                  Preview ready — click Upload Photo to save.
                </p>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <input
              ref={fileInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp"
              onChange={handleAvatarFileSelect}
              className="hidden"
              id="profile-avatar-input"
            />

            {!pendingAvatarFile ? (
              <>
                <label
                  htmlFor="profile-avatar-input"
                  className="cursor-pointer px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium flex items-center gap-1.5 border border-slate-700/80 transition"
                >
                  <Camera className="w-3.5 h-3.5 text-violet-400" />
                  <span>Change Photo</span>
                </label>

                {profile.avatar_url && (
                  <button
                    type="button"
                    disabled={isAvatarLoading}
                    onClick={handleRemoveAvatar}
                    className="px-3.5 py-2 rounded-xl bg-rose-950/40 hover:bg-rose-600 text-rose-300 hover:text-white border border-rose-800/40 text-xs font-medium flex items-center gap-1.5 transition"
                  >
                    {isAvatarLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Trash2 className="w-3.5 h-3.5" />}
                    <span>Remove</span>
                  </button>
                )}
              </>
            ) : (
              <>
                <button
                  type="button"
                  disabled={isAvatarLoading}
                  onClick={handleUploadAvatar}
                  className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 shadow-lg transition"
                >
                  {isAvatarLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                  <span>Upload Photo</span>
                </button>
                <button
                  type="button"
                  disabled={isAvatarLoading}
                  onClick={handleCancelAvatarPreview}
                  className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-medium"
                >
                  Cancel
                </button>
              </>
            )}
          </div>
        </div>
      </div>

      {/* Personal Information Form Card */}
      <form onSubmit={handleSavePersonal} className="bg-slate-900/70 border border-slate-800/80 rounded-2xl p-6 shadow-xl space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-800/70 pb-4">
          <div>
            <h3 className="text-sm font-bold text-slate-100">Personal Information</h3>
            <p className="text-xs text-slate-400 mt-0.5">
              Manage your identity details, contact information, and regional defaults.
            </p>
          </div>
          {!isEditing && (
            <button
              type="button"
              onClick={() => {
                setBanner(null);
                setIsEditing(true);
              }}
              className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 text-white text-xs font-semibold flex items-center gap-1.5 self-start transition"
            >
              <Edit3 className="w-3.5 h-3.5" />
              <span>Edit Profile</span>
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          {/* Full Name */}
          <div>
            <label htmlFor="profile-full-name" className="block font-semibold text-slate-200 mb-1.5">
              Full Name <span className="text-rose-400">*</span>
            </label>
            <input
              id="profile-full-name"
              type="text"
              required
              minLength={2}
              maxLength={120}
              disabled={!isEditing}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
          </div>

          {/* Username */}
          <div>
            <label htmlFor="profile-username" className="block font-semibold text-slate-200 mb-1.5">
              Username
            </label>
            <input
              id="profile-username"
              type="text"
              maxLength={32}
              disabled={!isEditing}
              value={username}
              onChange={(e) => setUsername(e.target.value.toLowerCase())}
              placeholder="e.g. jane.doe"
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl font-mono text-slate-100 disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
            {isEditing && usernameStatus.message && (
              <p
                className={`mt-1 text-[11px] ${
                  usernameStatus.checking
                    ? 'text-slate-400'
                    : usernameStatus.available
                    ? 'text-emerald-400'
                    : 'text-rose-400'
                }`}
              >
                {usernameStatus.message}
              </p>
            )}
          </div>

          {/* Registered Email (OTP-gated) */}
          <div className="md:col-span-2">
            <label className="block font-semibold text-slate-200 mb-1.5">Registered Email Address</label>
            <div className="flex flex-col sm:flex-row sm:items-center gap-2.5">
              <div className="flex-1 flex items-center justify-between px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-200">
                <span className="flex items-center gap-2 truncate">
                  <Mail className="w-3.5 h-3.5 text-slate-500 shrink-0" />
                  <span className="truncate">{profile.email}</span>
                </span>
                <span className="text-[10px] font-mono text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded border border-emerald-500/25 shrink-0 ml-2">
                  Verified
                </span>
              </div>
              <button
                type="button"
                onClick={openEmailChangeModal}
                className="px-3.5 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 font-medium border border-slate-700/80 shrink-0 transition"
              >
                Change Email (OTP)
              </button>
            </div>
          </div>

          {/* Phone Number */}
          <div>
            <label htmlFor="profile-phone" className="block font-semibold text-slate-200 mb-1.5">
              Phone Number
            </label>
            <input
              id="profile-phone"
              type="tel"
              maxLength={32}
              disabled={!isEditing}
              value={phoneNumber}
              onChange={(e) => setPhoneNumber(e.target.value)}
              placeholder="+1 555 010 9988"
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
          </div>

          {/* Date of Birth (Optional) */}
          <div>
            <label htmlFor="profile-dob" className="block font-semibold text-slate-200 mb-1.5">
              Date of Birth <span className="text-slate-500 font-normal">(optional)</span>
            </label>
            <input
              id="profile-dob"
              type="date"
              disabled={!isEditing}
              value={dateOfBirth}
              onChange={(e) => setDateOfBirth(e.target.value)}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            />
          </div>

          {/* Country */}
          <div>
            <label htmlFor="profile-country" className="block font-semibold text-slate-200 mb-1.5">
              Country
            </label>
            <select
              id="profile-country"
              disabled={!isEditing}
              value={country}
              onChange={(e) => setCountry(e.target.value)}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              <option value="">Select country...</option>
              {COMMON_COUNTRIES.map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
              {country && !COMMON_COUNTRIES.includes(country) && (
                <option value={country}>{country}</option>
              )}
            </select>
          </div>

          {/* Time Zone */}
          <div>
            <label htmlFor="profile-timezone" className="block font-semibold text-slate-200 mb-1.5">
              Time Zone
            </label>
            <select
              id="profile-timezone"
              disabled={!isEditing}
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-violet-500/50"
            >
              {COMMON_TIMEZONES.map((tz) => (
                <option key={tz} value={tz}>
                  {tz}
                </option>
              ))}
              {timezone && !COMMON_TIMEZONES.includes(timezone) && (
                <option value={timezone}>{timezone}</option>
              )}
            </select>
          </div>

          {/* About Me / Bio */}
          <div className="md:col-span-2">
            <div className="flex items-center justify-between mb-1.5">
              <label htmlFor="profile-bio" className="font-semibold text-slate-200">
                About Me / Bio
              </label>
              <span className="text-[11px] font-mono text-slate-500">{bio.length}/1000</span>
            </div>
            <textarea
              id="profile-bio"
              rows={3}
              maxLength={1000}
              disabled={!isEditing}
              value={bio}
              onChange={(e) => setBio(e.target.value)}
              placeholder="Tell your workspace a bit about your role or research focus..."
              className="w-full px-3.5 py-2.5 bg-slate-950/70 border border-slate-800 rounded-xl text-slate-100 disabled:opacity-60 focus:outline-none focus:ring-2 focus:ring-violet-500/50 resize-y"
            />
          </div>
        </div>

        {isEditing && (
          <div className="flex items-center justify-end gap-2.5 pt-4 border-t border-slate-800/70">
            <button
              type="button"
              disabled={isSaving}
              onClick={() => {
                resetFormToProfile();
                setIsEditing(false);
                setBanner(null);
              }}
              className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-medium"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSaving || (Boolean(username.trim()) && usernameStatus.available === false)}
              className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center gap-1.5 shadow-lg transition"
            >
              {isSaving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
              <span>Save Changes</span>
            </button>
          </div>
        )}
      </form>

      {/* Email Change OTP Modal */}
      {isEmailModalOpen && (
        <div
          className="fixed inset-0 z-50 bg-slate-950/80 backdrop-blur-sm flex items-center justify-center p-4 animate-fade-in"
          role="dialog"
          aria-modal="true"
          aria-labelledby="change-email-title"
        >
          <div className="w-full max-w-md bg-slate-900 border border-slate-800 rounded-2xl p-6 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-slate-800 pb-3">
              <div className="flex items-center gap-2.5">
                <div className="p-2 rounded-xl bg-violet-500/10 border border-violet-500/25 text-violet-400">
                  <Mail className="w-4 h-4" />
                </div>
                <div>
                  <h3 id="change-email-title" className="text-sm font-bold text-slate-100">
                    Change Registered Email
                  </h3>
                  <p className="text-[11px] text-slate-400">
                    OTP verification is required on your new email address.
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setIsEmailModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-100 hover:bg-slate-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {emailError && (
              <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-start gap-2">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
                <span>{emailError}</span>
              </div>
            )}
            {emailInfo && !emailError && (
              <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs">
                {emailInfo}
              </div>
            )}

            {emailStep === 'input' ? (
              <form onSubmit={handleRequestEmailChange} className="space-y-4 text-xs">
                <div>
                  <label className="block font-semibold text-slate-200 mb-1">New Email Address</label>
                  <input
                    type="email"
                    required
                    value={newEmail}
                    onChange={(e) => setNewEmail(e.target.value)}
                    placeholder="new-email@example.com"
                    className="w-full px-3.5 py-2.5 bg-slate-950/80 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500"
                  />
                </div>

                {profile.has_password && (
                  <div>
                    <label className="block font-semibold text-slate-200 mb-1">Current Password</label>
                    <input
                      type="password"
                      required
                      value={emailCurrentPassword}
                      onChange={(e) => setEmailCurrentPassword(e.target.value)}
                      placeholder="Verify your identity"
                      className="w-full px-3.5 py-2.5 bg-slate-950/80 border border-slate-800 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500"
                    />
                  </div>
                )}

                <div className="flex justify-end gap-2 pt-2">
                  <button
                    type="button"
                    onClick={() => setIsEmailModalOpen(false)}
                    className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={isEmailLoading}
                    className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white font-semibold flex items-center gap-1.5"
                  >
                    {isEmailLoading && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                    <span>Send Verification Code</span>
                  </button>
                </div>
              </form>
            ) : (
              <form onSubmit={handleConfirmEmailChange} className="space-y-4 text-xs">
                <div>
                  <label className="block font-semibold text-slate-200 mb-1">
                    6-Digit Code sent to <span className="text-violet-300">{newEmail}</span>
                  </label>
                  <input
                    type="text"
                    inputMode="numeric"
                    maxLength={6}
                    required
                    value={emailOtpCode}
                    onChange={(e) => setEmailOtpCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    placeholder="123456"
                    className="w-full px-4 py-3 text-center text-lg font-mono tracking-[0.4em] bg-slate-950 border border-slate-700 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500"
                  />
                </div>

                <div className="flex items-center justify-between pt-1">
                  <button
                    type="button"
                    disabled={emailResendCooldown > 0 || isEmailLoading}
                    onClick={handleResendEmailOtp}
                    className="text-violet-400 hover:text-violet-300 disabled:text-slate-500 flex items-center gap-1"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    <span>{emailResendCooldown > 0 ? `Resend in ${emailResendCooldown}s` : 'Resend code'}</span>
                  </button>

                  <div className="flex gap-2">
                    <button
                      type="button"
                      onClick={() => setEmailStep('input')}
                      className="px-3 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300"
                    >
                      Back
                    </button>
                    <button
                      type="submit"
                      disabled={isEmailLoading || emailOtpCode.length !== 6}
                      className="px-4 py-2 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white font-semibold flex items-center gap-1.5"
                    >
                      {isEmailLoading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <KeyRound className="w-3.5 h-3.5" />}
                      <span>Verify &amp; Update Email</span>
                    </button>
                  </div>
                </div>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
