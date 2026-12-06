import React, { useEffect, useRef, useState } from 'react';
import { Logo } from '../components/Logo';
import {
  Mail,
  Lock,
  User,
  ArrowRight,
  ShieldCheck,
  AlertCircle,
  Loader2,
  RotateCcw,
  KeyRound,
  ArrowLeft,
} from 'lucide-react';
import { api, getErrorMessage } from '../api/client';
import { AuthSessionResponse } from '../types';

interface AuthPageProps {
  initialMode?: 'login' | 'signup' | 'reset-password';
  onAuthenticated?: (session: AuthSessionResponse) => void;
  onModeChange?: (mode: 'login' | 'signup' | 'reset-password') => void;
}

const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export const AuthPage: React.FC<AuthPageProps> = ({
  initialMode = 'login',
  onAuthenticated,
  onModeChange,
}) => {
  const [mode, setMode] = useState<'login' | 'signup' | 'otp' | 'reset-password'>(initialMode);
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [fullName, setFullName] = useState('');

  // OTP state
  const [challengeToken, setChallengeToken] = useState('');
  const [otpDigits, setOtpDigits] = useState<string[]>(['', '', '', '', '', '']);
  const [resendCooldown, setResendCooldown] = useState(0);
  const [otpExpiresIn, setOtpExpiresIn] = useState(60);
  const [otpDeliveryMode, setOtpDeliveryMode] = useState<'email' | 'console' | 'authenticator'>('email');
  // UI feedback
  const [isLoading, setIsLoading] = useState(false);
  const [isGoogleLoading, setIsGoogleLoading] = useState(false);
  const [googleEnabled, setGoogleEnabled] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [infoMessage, setInfoMessage] = useState<string | null>(null);

  const otpInputRefs = useRef<Array<HTMLInputElement | null>>([]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const oauthErr = params.get('oauth_error');
    if (oauthErr) {
      setError(oauthErr);
      params.delete('oauth_error');
      const qs = params.toString();
      window.history.replaceState({}, '', qs ? `${window.location.pathname}?${qs}` : window.location.pathname);
    }

    api
      .getAuthProviders()
      .then((res) => setGoogleEnabled(res.google_enabled))
      .catch(() => {
        // leave default true so server returns descriptive config error if clicked
      });
  }, []);

  useEffect(() => {
    setMode((prev) => {
      if (prev === 'otp') return prev;
      return initialMode;
    });
    setError(null);
    setInfoMessage(null);
  }, [initialMode]);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = window.setInterval(() => {
      setResendCooldown((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [resendCooldown]);

  useEffect(() => {
    if (mode !== 'otp' || otpExpiresIn <= 0) return;
    const timer = window.setInterval(() => {
      setOtpExpiresIn((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [mode, otpExpiresIn]);

  const switchMode = (nextMode: 'login' | 'signup' | 'reset-password') => {
    setMode(nextMode);
    setError(null);
    setInfoMessage(null);
    if (onModeChange) {
      onModeChange(nextMode);
    }
  };

  const validateCredentials = (): string | null => {
    const trimmedEmail = email.trim();
    if (!EMAIL_RE.test(trimmedEmail)) {
      return 'Please enter a valid email address.';
    }
    if (mode === 'signup') {
      if (fullName.trim().length < 2) {
        return 'Full name must be at least 2 characters.';
      }
      if (password.length < 8) {
        return 'Password must be at least 8 characters long.';
      }
      if (password.length > 72) {
        return 'Password must not exceed 72 characters.';
      }
      if (!/[A-Za-z]/.test(password) || !/[0-9]/.test(password)) {
        return 'Password must include at least one letter and one number.';
      }
    } else if (mode === 'login') {
      if (!password) {
        return 'Please enter your password.';
      }
    }
    return null;
  };

  const handleCredentialsSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setInfoMessage(null);

    if (mode === 'reset-password') {
      setInfoMessage('Password reset is handled by your system administrator in this deployment.');
      return;
    }

    const validationError = validateCredentials();
    if (validationError) {
      setError(validationError);
      return;
    }

    setIsLoading(true);
    try {
      const res =
        mode === 'signup'
          ? await api.signup({
              full_name: fullName.trim(),
              email: email.trim(),
              password,
            })
          : await api.login({
              email: email.trim(),
              password,
            });

      if (!('challenge_token' in res)) {
        if (res.authenticated && onAuthenticated) {
          onAuthenticated(res);
        }
        return;
      }

      setChallengeToken(res.challenge_token);
      setOtpDigits(['', '', '', '', '', '']);
      setResendCooldown(res.resend_cooldown_seconds);
      setOtpExpiresIn(res.expires_in_seconds);
      setOtpDeliveryMode(res.delivery_mode || 'email');
      setInfoMessage(res.message || null);
      setMode('otp');
      window.setTimeout(() => otpInputRefs.current[0]?.focus(), 50);
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Authentication failed.'));
    } finally {
      setIsLoading(false);
    }
  };

  const submitOtpCode = async (code: string) => {
    if (!/^\d{6}$/.test(code)) {
      setError('Please enter all 6 digits of your verification code.');
      return;
    }
    setError(null);
    setIsLoading(true);
    try {
      const session = await api.verifyOtp({
        challenge_token: challengeToken,
        code,
      });
      if (onAuthenticated) {
        onAuthenticated(session);
      }
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Invalid verification code.'));
    } finally {
      setIsLoading(false);
    }
  };

  const handleOtpSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await submitOtpCode(otpDigits.join(''));
  };

  const handleOtpDigitChange = (index: number, value: string) => {
    const digitsOnly = value.replace(/\D/g, '');
    if (!digitsOnly) {
      const updated = [...otpDigits];
      updated[index] = '';
      setOtpDigits(updated);
      return;
    }

    // Handle multi-digit paste or autofill into a single box
    if (digitsOnly.length > 1) {
      const chars = digitsOnly.slice(0, 6).split('');
      const updated = ['', '', '', '', '', ''];
      chars.forEach((c, i) => {
        updated[i] = c;
      });
      setOtpDigits(updated);
      const nextFocus = Math.min(5, chars.length);
      otpInputRefs.current[nextFocus]?.focus();
      if (chars.length === 6) {
        void submitOtpCode(updated.join(''));
      }
      return;
    }

    const updated = [...otpDigits];
    updated[index] = digitsOnly;
    setOtpDigits(updated);
    if (index < 5) {
      otpInputRefs.current[index + 1]?.focus();
    }
  };

  const handleOtpKeyDown = (index: number, e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Backspace' && !otpDigits[index] && index > 0) {
      otpInputRefs.current[index - 1]?.focus();
    } else if (e.key === 'ArrowLeft' && index > 0) {
      otpInputRefs.current[index - 1]?.focus();
    } else if (e.key === 'ArrowRight' && index < 5) {
      otpInputRefs.current[index + 1]?.focus();
    }
  };

  const handleOtpPaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
    e.preventDefault();
    const pasted = e.clipboardData.getData('text').replace(/\D/g, '').slice(0, 6);
    if (!pasted) return;
    const updated = ['', '', '', '', '', ''];
    for (let i = 0; i < pasted.length; i++) {
      updated[i] = pasted[i];
    }
    setOtpDigits(updated);
    const focusIdx = Math.min(5, pasted.length);
    otpInputRefs.current[focusIdx]?.focus();
    if (pasted.length === 6) {
      void submitOtpCode(pasted);
    }
  };

  const handleResendOtp = async () => {
    if (resendCooldown > 0 || isLoading) return;
    setError(null);
    setInfoMessage(null);
    setIsLoading(true);
    try {
      const res = await api.resendOtp(challengeToken);
      setChallengeToken(res.challenge_token);
      setOtpDigits(['', '', '', '', '', '']);
      setResendCooldown(res.resend_cooldown_seconds);
      setOtpExpiresIn(res.expires_in_seconds);
      setInfoMessage('A new 6-digit verification code has been sent to your email.');
      otpInputRefs.current[0]?.focus();
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Could not resend verification code.'));
    } finally {
      setIsLoading(false);
    }
  };

  const formatCountdown = (seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins}:${secs.toString().padStart(2, '0')}`;
  };

  const handleGoogleLogin = async () => {
    setError(null);
    setInfoMessage(null);
    setIsGoogleLoading(true);
    try {
      const params = new URLSearchParams(window.location.search);
      const nextParam = params.get('next');
      const safeNext = nextParam && nextParam.startsWith('/') && !nextParam.startsWith('//') ? nextParam : '/';
      const res = await api.startGoogleLogin(safeNext);
      window.location.href = res.auth_url;
    } catch (err: unknown) {
      setError(getErrorMessage(err, 'Could not start Google Sign-In.'));
      setIsGoogleLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center p-4 sm:p-6 relative overflow-hidden">
      <div className="fixed top-0 left-1/2 -translate-x-1/2 w-[800px] h-[340px] bg-gradient-to-b from-violet-600/15 via-indigo-600/5 to-transparent blur-3xl pointer-events-none" />

      <div className="w-full max-w-md bg-slate-900/95 border border-slate-800/90 rounded-3xl p-8 sm:p-10 shadow-2xl backdrop-blur-xl relative z-10">
        <div className="flex justify-center mb-7">
          <Logo
            variant="primary"
            width={190}
            alt="Ferret-Unbury"
            className="hover:opacity-95 transition-opacity"
          />
        </div>

        <div className="text-center mb-6">
          <h2 className="text-lg font-bold text-slate-100 tracking-tight">
            {mode === 'login' && 'Sign in to Ferret-Unbury'}
            {mode === 'signup' && 'Create your Ferret-Unbury account'}
            {mode === 'otp' && 'Enter verification code'}
            {mode === 'reset-password' && 'Reset your password'}
          </h2>
          <p className="text-xs text-slate-400 mt-1 font-sans">
            {mode === 'login' && 'Two-step verification protects your workspace and connected Drive.'}
            {mode === 'signup' && 'Create an account to access your document intelligence workspace.'}
            {mode === 'otp' &&
              (otpDeliveryMode === 'authenticator' ? (
                <>Enter the 6-digit code from your authenticator app for <span className="text-slate-200 font-medium">{email}</span></>
              ) : (
                <>
                  We sent a 6-digit code to <span className="text-slate-200 font-medium">{email}</span>
                </>
              ))}
            {mode === 'reset-password' && 'Enter your email for account recovery assistance.'}
          </p>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-4 p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-start gap-2"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-rose-400" />
            <span>{error}</span>
          </div>
        )}

        {infoMessage && !error && (
          <div className="mb-4 p-3 rounded-xl border text-xs bg-emerald-500/10 border-emerald-500/30 text-emerald-300">
            {infoMessage}
          </div>
        )}

        {mode === 'otp' ? (
          <form onSubmit={handleOtpSubmit} className="space-y-5">
            <div>
              <div className="flex items-center justify-between text-[11px] text-slate-400 mb-2">
                <span className="flex items-center gap-1.5">
                  <KeyRound className="w-3.5 h-3.5 text-violet-400" />
                  <span>{otpDeliveryMode === 'authenticator' ? '6-digit authenticator code' : '6-digit email code'}</span>
                </span>
                <span className="font-mono">
                  {otpExpiresIn > 0 ? `Expires in ${formatCountdown(otpExpiresIn)}` : 'Code expired'}
                </span>
              </div>

              <div className="grid grid-cols-6 gap-2">
                {otpDigits.map((digit, idx) => (
                  <input
                    key={idx}
                    ref={(el) => {
                      otpInputRefs.current[idx] = el;
                    }}
                    type="text"
                    inputMode="numeric"
                    autoComplete={idx === 0 ? 'one-time-code' : 'off'}
                    maxLength={6}
                    value={digit}
                    onChange={(e) => handleOtpDigitChange(idx, e.target.value)}
                    onKeyDown={(e) => handleOtpKeyDown(idx, e)}
                    onPaste={handleOtpPaste}
                    aria-label={`OTP digit ${idx + 1}`}
                    className="w-full h-12 text-center text-lg font-mono font-bold bg-slate-950 border border-slate-700 rounded-xl text-slate-100 focus:outline-none focus:ring-2 focus:ring-violet-500 focus:border-violet-500"
                  />
                ))}
              </div>
              <p className="text-[11px] text-slate-500 mt-2 text-center">
                Tip: You can paste all 6 digits at once.
              </p>
            </div>

            <button
              type="submit"
              disabled={isLoading || otpDigits.join('').length !== 6}
              className="w-full py-2.5 px-4 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white font-semibold text-xs transition-all shadow-lg shadow-violet-600/30 flex items-center justify-center gap-2"
            >
              {isLoading ? <Loader2 className="w-4 h-4 animate-spin" /> : <ShieldCheck className="w-4 h-4" />}
              <span>{isLoading ? 'Verifying...' : 'Verify & Continue'}</span>
            </button>

            <div className="flex items-center justify-between pt-2 text-xs">
              <button
                type="button"
                onClick={() => {
                  setMode('login');
                  setError(null);
                  setInfoMessage(null);
                }}
                className="text-slate-400 hover:text-slate-200 flex items-center gap-1"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>Back to login</span>
              </button>

              {otpDeliveryMode !== 'authenticator' && (
                <button
                  type="button"
                  disabled={resendCooldown > 0 || isLoading}
                  onClick={handleResendOtp}
                  className="text-violet-400 hover:text-violet-300 disabled:text-slate-500 font-medium flex items-center gap-1.5"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>
                    {resendCooldown > 0 ? `Resend in ${resendCooldown}s` : 'Resend code'}
                  </span>
                </button>
              )}
            </div>
          </form>
        ) : (
          <div className="space-y-4">
            {(mode === 'login' || mode === 'signup') && (
              <>
                <button
                  type="button"
                  onClick={handleGoogleLogin}
                  disabled={isGoogleLoading || isLoading || !googleEnabled}
                  title={!googleEnabled ? 'Configure GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET to enable Google Login' : undefined}
                  className="w-full py-2.5 px-4 rounded-xl bg-slate-950 hover:bg-slate-800/90 disabled:opacity-50 border border-slate-700/90 text-slate-100 font-semibold text-xs transition-all flex items-center justify-center gap-2.5 shadow-sm"
                >
                  {isGoogleLoading ? (
                    <Loader2 className="w-4 h-4 animate-spin" />
                  ) : (
                    <svg className="w-4 h-4 shrink-0" viewBox="0 0 24 24" aria-hidden="true">
                      <path
                        fill="#4285F4"
                        d="M23.745 12.27c0-.7-.06-1.4-.19-2.07H12v4.51h6.6c-.29 1.52-1.14 2.82-2.4 3.68v3.05h3.88c2.27-2.09 3.665-5.17 3.665-9.17Z"
                      />
                      <path
                        fill="#34A853"
                        d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.88-3.05c-1.08.72-2.45 1.16-4.05 1.16-3.12 0-5.77-2.11-6.72-4.96H1.29v3.14C3.26 21.3 7.31 24 12 24Z"
                      />
                      <path
                        fill="#FBBC05"
                        d="M5.28 14.24c-.24-.72-.38-1.49-.38-2.24s.14-1.52.38-2.24V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.99-3.14Z"
                      />
                      <path
                        fill="#EA4335"
                        d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.99 3.14c.95-2.85 3.6-4.96 6.72-4.96Z"
                      />
                    </svg>
                  )}
                  <span>{isGoogleLoading ? 'Redirecting to Google...' : 'Continue with Google'}</span>
                </button>

                {!googleEnabled && (
                  <p className="text-[11px] text-amber-400/90 text-center">
                    Google Sign-In requires GOOGLE_CLIENT_ID &amp; GOOGLE_CLIENT_SECRET in backend .env
                  </p>
                )}

                <div className="relative flex items-center py-1">
                  <div className="flex-grow border-t border-slate-800" />
                  <span className="flex-shrink mx-3 text-[10px] uppercase tracking-wider font-mono text-slate-500">
                    or continue with email
                  </span>
                  <div className="flex-grow border-t border-slate-800" />
                </div>
              </>
            )}

            <form onSubmit={handleCredentialsSubmit} className="space-y-4">
            {mode === 'signup' && (
              <div>
                <label className="block text-xs font-medium text-slate-300 mb-1">Full Name</label>
                <div className="relative">
                  <User className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    type="text"
                    required
                    minLength={2}
                    maxLength={120}
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Jane Doe"
                    className="w-full bg-slate-950/80 border border-slate-800 rounded-xl pl-10 pr-4 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-violet-500"
                  />
                </div>
              </div>
            )}

            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1">Email Address</label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="name@example.com"
                  className="w-full bg-slate-950/80 border border-slate-800 rounded-xl pl-10 pr-4 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-violet-500"
                />
              </div>
            </div>

            {mode !== 'reset-password' && (
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-xs font-medium text-slate-300">Password</label>
                  {mode === 'login' && (
                    <button
                      type="button"
                      onClick={() => switchMode('reset-password')}
                      className="text-[11px] text-violet-400 hover:text-violet-300 transition-colors"
                    >
                      Forgot password?
                    </button>
                  )}
                </div>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-500 absolute left-3.5 top-1/2 -translate-y-1/2" />
                  <input
                    type="password"
                    required
                    minLength={mode === 'signup' ? 8 : 1}
                    maxLength={72}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="••••••••••••"
                    className="w-full bg-slate-950/80 border border-slate-800 rounded-xl pl-10 pr-4 py-2.5 text-xs text-slate-100 placeholder-slate-500 focus:outline-none focus:ring-2 focus:ring-violet-500"
                  />
                </div>
                {mode === 'signup' && (
                  <p className="text-[11px] text-slate-500 mt-1">
                    At least 8 characters, including a letter and a number.
                  </p>
                )}
              </div>
            )}

            <button
              type="submit"
              disabled={isLoading}
              className="w-full mt-2 py-2.5 px-4 rounded-xl bg-violet-600 hover:bg-violet-500 disabled:opacity-50 text-white font-semibold text-xs transition-all shadow-lg shadow-violet-600/30 flex items-center justify-center gap-2"
            >
              {isLoading ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <ArrowRight className="w-3.5 h-3.5" />
              )}
              <span>
                {isLoading
                  ? 'Please wait...'
                  : mode === 'login'
                  ? 'Continue with Email OTP'
                  : mode === 'signup'
                  ? 'Create Account'
                  : 'Request Recovery'}
              </span>
            </button>
          </form>
          </div>
        )}

        {mode !== 'otp' && (
          <div className="mt-6 pt-5 border-t border-slate-800/80 text-center text-xs text-slate-400">
            {mode === 'login' ? (
              <p>
                Don't have an account?{' '}
                <button
                  type="button"
                  onClick={() => switchMode('signup')}
                  className="text-violet-400 hover:text-violet-300 font-semibold"
                >
                  Sign up
                </button>
              </p>
            ) : (
              <p>
                Already registered?{' '}
                <button
                  type="button"
                  onClick={() => switchMode('login')}
                  className="text-violet-400 hover:text-violet-300 font-semibold"
                >
                  Sign in
                </button>
              </p>
            )}
          </div>
        )}

        <div className="mt-5 flex items-center justify-center gap-1.5 text-[10px] text-slate-500 font-mono">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
          <span>Session &amp; Email OTP Protected</span>
        </div>
      </div>
    </div>
  );
};

export default AuthPage;
