import { useEffect, useState, type ReactNode } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  Lock,
  Mail,
  ShieldCheck,
  User,
} from 'lucide-react';
import { AuthError } from '../../services/auth';
import { useAuth } from './AuthProvider';
import { authErrorMessage } from './authErrorMessage';
import AuthLayout from './AuthLayout';

type Mode = 'signin' | 'signup' | 'verify' | 'invite';

const RESEND_COOLDOWN_SECONDS = 30;

const FOOTER_NOTES: Record<Mode, string> = {
  signin:
    'Your access token stays in memory. The refresh token lives in a secure, httpOnly cookie.',
  signup:
    'PONDO emails a 6-digit code to confirm the address. We never ask for it by phone or chat.',
  verify:
    'Codes are single-use and expire shortly. Request a new one if it stops working.',
  invite:
    'Invitations are tied to one email address and expire. Ask the workspace owner for a new one if needed.',
};

interface FieldProps {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  icon: ReactNode;
  type?: string;
  placeholder?: string;
  autoComplete?: string;
  inputMode?: 'text' | 'email' | 'numeric';
  maxLength?: number;
  autoFocus?: boolean;
  hint?: string;
  trailing?: ReactNode;
}

function Field({
  id,
  label,
  value,
  onChange,
  icon,
  type = 'text',
  placeholder,
  autoComplete,
  inputMode,
  maxLength,
  autoFocus,
  hint,
  trailing,
}: FieldProps) {
  return (
    <div>
      <label
        htmlFor={id}
        className="mb-1.5 block text-sm font-medium text-ivory"
      >
        {label}
      </label>
      <div className="relative">
        <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-ivory-faint pointer-events-none">
          {icon}
        </span>
        <input
          id={id}
          name={id}
          type={type}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={placeholder}
          autoComplete={autoComplete}
          inputMode={inputMode}
          maxLength={maxLength}
          autoFocus={autoFocus}
          aria-describedby={hint ? `${id}-hint` : undefined}
          className={`form-control py-3 pl-10 ${
            trailing ? 'pr-11' : 'pr-3.5'
          }`}
        />
        {trailing && (
          <div className="absolute right-2 top-1/2 -translate-y-1/2">
            {trailing}
          </div>
        )}
      </div>
      {hint && (
        <p id={`${id}-hint`} className="mt-1.5 text-xs leading-relaxed text-ivory-muted">
          {hint}
        </p>
      )}
    </div>
  );
}

function PasswordToggle({
  visible,
  onToggle,
}: {
  visible: boolean;
  onToggle: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onToggle}
      aria-label={visible ? 'Hide password' : 'Show password'}
      className="min-w-[44px] min-h-[44px] sm:min-w-0 sm:min-h-0 flex items-center justify-center p-1.5 rounded-lg text-ivory-faint hover:text-ivory hover:bg-canvas-raised transition-colors"
    >
      {visible ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
    </button>
  );
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-xl border border-danger-700/50 bg-danger-100/60 px-3.5 py-3 text-xs leading-relaxed text-danger-400"
    >
      <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
      <span>{message}</span>
    </div>
  );
}

function NoticeBanner({ message }: { message: string }) {
  return (
    <div role="status" className="flex items-start gap-2.5 rounded-xl border border-success-200 bg-success-100 px-3.5 py-3 text-sm leading-relaxed text-success-700">
      <CheckCircle2 className="w-4 h-4 shrink-0 mt-0.5" />
      <span>{message}</span>
    </div>
  );
}

function SubmitButton({
  busy,
  idleLabel,
  busyLabel,
}: {
  busy: boolean;
  idleLabel: string;
  busyLabel: string;
}) {
  return (
    <button
      type="submit"
      disabled={busy}
      className="w-full h-11 rounded-xl bg-brand-500 text-ink text-sm font-semibold hover:bg-brand-400 active:scale-[0.99] disabled:opacity-50 disabled:cursor-not-allowed transition-[background-color,transform] inline-flex items-center justify-center gap-2"
    >
      {busy ? (
        <>
          <Loader2 className="w-4 h-4 animate-spin" />
          {busyLabel}
        </>
      ) : (
        idleLabel
      )}
    </button>
  );
}

function isEmailUnverified(error: unknown): boolean {
  return error instanceof AuthError && error.code === 'email_not_verified';
}

function validateNewPassword(password: string): string | null {
  if (password.length < 10) {
    return 'Password must be at least 10 characters.';
  }
  if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
    return 'Password must contain at least one letter and one number.';
  }
  return null;
}

interface LoginViewProps {
  initialMode?: Mode;
  canDismiss?: boolean;
  onDismiss?: () => void;
}

export default function LoginView({
  initialMode = 'signin',
  canDismiss = false,
  onDismiss,
}: LoginViewProps) {
  const { login, signup, verifyEmail, resendVerification, acceptInvitation } =
    useAuth();

  const [mode, setMode] = useState<Mode>(initialMode);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Sign in
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  // Sign up
  const [name, setName] = useState('');
  const [workspaceName, setWorkspaceName] = useState('');
  const [signupEmail, setSignupEmail] = useState('');
  const [signupPassword, setSignupPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');

  // Verify code
  const [pendingEmail, setPendingEmail] = useState('');
  const [code, setCode] = useState('');
  const [resendCooldown, setResendCooldown] = useState(0);

  // Invitation acceptance
  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteCode, setInviteCode] = useState('');
  const [inviteName, setInviteName] = useState('');
  const [invitePassword, setInvitePassword] = useState('');
  const [inviteConfirm, setInviteConfirm] = useState('');

  const [showPassword, setShowPassword] = useState(false);
  const [showSignupPassword, setShowSignupPassword] = useState(false);
  const [showInvitePassword, setShowInvitePassword] = useState(false);

  useEffect(() => {
    setMode(initialMode);
    setError(null);
    setNotice(null);
  }, [initialMode]);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = window.setTimeout(
      () => setResendCooldown((seconds) => seconds - 1),
      1000,
    );
    return () => window.clearTimeout(timer);
  }, [resendCooldown]);

  const goTo = (next: Mode) => {
    setMode(next);
    setError(null);
    setNotice(null);
    setBusy(false);
  };

  const startVerification = (address: string, message: string) => {
    setPendingEmail(address);
    setCode('');
    setResendCooldown(RESEND_COOLDOWN_SECONDS);
    setNotice(message);
    setError(null);
    setMode('verify');
  };

  const handleSignIn = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);

    if (!email.trim() || !password) {
      setError('Enter your email and password.');
      return;
    }

    setBusy(true);
    try {
      await login(email.trim(), password);
    } catch (err) {
      if (isEmailUnverified(err)) {
        startVerification(
          email.trim(),
          'Your email is not verified yet. Enter the 6-digit code from the verification email, or request a new one below.',
        );
      } else {
        setError(authErrorMessage(err, 'Unable to sign in. Try again.'));
      }
    } finally {
      setBusy(false);
    }
  };

  const handleSignUp = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);

    if (!name.trim() || !signupEmail.trim() || !workspaceName.trim()) {
      setError('Enter your name, work email, and workspace name.');
      return;
    }
    const passwordProblem = validateNewPassword(signupPassword);
    if (passwordProblem) {
      setError(passwordProblem);
      return;
    }
    if (signupPassword !== confirmPassword) {
      setError('Passwords do not match.');
      return;
    }

    setBusy(true);
    try {
      const challenge = await signup({
        name: name.trim(),
        email: signupEmail.trim(),
        password: signupPassword,
        workspace_name: workspaceName.trim(),
      });
      startVerification(
        challenge.email,
        `We sent a 6-digit code to ${challenge.email}. Enter it below to create your workspace.`,
      );
    } catch (err) {
      setError(
        authErrorMessage(err, 'Unable to create the account. Try again.'),
      );
    } finally {
      setBusy(false);
    }
  };

  const handleVerify = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError(null);

    if (!/^\d{6}$/.test(code)) {
      setError('Enter the 6-digit code from the email.');
      return;
    }

    setBusy(true);
    try {
      await verifyEmail(pendingEmail, code);
    } catch (err) {
      setError(authErrorMessage(err, 'Unable to verify that code. Try again.'));
    } finally {
      setBusy(false);
    }
  };

  const handleResend = async () => {
    if (busy || resendCooldown > 0) return;
    setError(null);
    setNotice(null);
    setBusy(true);
    try {
      await resendVerification(pendingEmail, 'signup');
      setResendCooldown(RESEND_COOLDOWN_SECONDS);
      setNotice(`A new code is on its way to ${pendingEmail}.`);
    } catch (err) {
      setError(authErrorMessage(err, 'Unable to resend the code. Try again.'));
    } finally {
      setBusy(false);
    }
  };

  const handleAcceptInvitation = async (event: React.FormEvent) => {
    event.preventDefault();
    if (busy) return;
    setError(null);
    setNotice(null);

    if (!inviteEmail.trim() || !/^\d{6}$/.test(inviteCode)) {
      setError('Enter your email and the 6-digit code from the invitation.');
      return;
    }
    if (invitePassword || inviteConfirm) {
      const passwordProblem = validateNewPassword(invitePassword);
      if (passwordProblem) {
        setError(passwordProblem);
        return;
      }
      if (invitePassword !== inviteConfirm) {
        setError('Passwords do not match.');
        return;
      }
    }

    setBusy(true);
    try {
      await acceptInvitation({
        email: inviteEmail.trim(),
        code: inviteCode,
        name: inviteName.trim() || undefined,
        password: invitePassword || undefined,
      });
    } catch (err) {
      setError(
        authErrorMessage(err, 'Unable to accept the invitation. Try again.'),
      );
    } finally {
      setBusy(false);
    }
  };

  const codeField = (
    <Field
      id="auth-code"
      label="6-digit code"
      value={code}
      onChange={(value) => setCode(value.replace(/\D/g, '').slice(0, 6))}
      icon={<KeyRound className="w-4 h-4" />}
      placeholder="000000"
      autoComplete="one-time-code"
      inputMode="numeric"
      maxLength={6}
      autoFocus
    />
  );

  return (
    <AuthLayout footerNote={FOOTER_NOTES[mode]}>
      <div className="relative flex items-center justify-center min-h-[28px]">
        {canDismiss && onDismiss && (
          <button
            type="button"
            onClick={onDismiss}
            className="absolute left-0 inline-flex items-center gap-1 text-xs font-medium text-ivory-muted hover:text-ivory transition-colors py-1"
          >
            <ArrowLeft className="w-3.5 h-3.5" />
            Back
          </button>
        )}
        <ShieldCheck className="w-5 h-5 text-brand-500" />
      </div>

      <div
        role="tablist"
        aria-label="Account access"
        className="mt-4 grid grid-cols-2 gap-1 rounded-xl border border-bronze bg-canvas-deep/60 p-1"
      >
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'signin' || mode === 'invite'}
          onClick={() => goTo('signin')}
          className={`min-h-[44px] sm:min-h-0 sm:h-9 rounded-lg text-sm font-semibold transition-colors ${
            mode === 'signin' || mode === 'invite'
              ? 'bg-brand-500 text-ink'
              : 'text-ivory-muted hover:text-ivory'
          }`}
        >
          Sign in
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'signup' || mode === 'verify'}
          onClick={() => goTo('signup')}
          className={`min-h-[44px] sm:min-h-0 sm:h-9 rounded-lg text-sm font-semibold transition-colors ${
            mode === 'signup' || mode === 'verify'
              ? 'bg-brand-500 text-ink'
              : 'text-ivory-muted hover:text-ivory'
          }`}
        >
          Sign up
        </button>
      </div>

      <div className="mt-6">
        {mode === 'signin' && (
          <>
            <h1 className="text-2xl font-bold text-ivory tracking-tight">
              Welcome back
            </h1>
            <p className="mt-1.5 text-sm text-ivory-muted">
              Sign in to continue to your workspace.
            </p>
          </>
        )}
        {mode === 'signup' && (
          <>
            <h1 className="text-2xl font-bold text-ivory tracking-tight">
              Create your workspace
            </h1>
            <p className="mt-1.5 text-sm text-ivory-muted">
              Start with a 6-digit code sent to your email. You will be the
              workspace owner.
            </p>
          </>
        )}
        {mode === 'verify' && (
          <>
            <h1 className="text-2xl font-bold text-ivory tracking-tight">
              Check your email
            </h1>
            <p className="mt-1.5 text-sm text-ivory-muted">
              Enter the code sent to{' '}
              <span className="text-ivory">{pendingEmail}</span> to activate
              your account.
            </p>
          </>
        )}
        {mode === 'invite' && (
          <>
            <h1 className="text-2xl font-bold text-ivory tracking-tight">
              Join a workspace
            </h1>
            <p className="mt-1.5 text-sm text-ivory-muted">
              Use the 6-digit code from your invitation email to join your
              team.
            </p>
          </>
        )}
      </div>

      {(error || notice) && (
        <div className="mt-5 space-y-3">
          {error && <ErrorBanner message={error} />}
          {notice && <NoticeBanner message={notice} />}
        </div>
      )}

      {mode === 'signin' && (
        <form onSubmit={handleSignIn} className="mt-6 space-y-4" noValidate>
          <Field
            id="login-email"
            label="Email"
            value={email}
            onChange={setEmail}
            icon={<Mail className="w-4 h-4" />}
            type="email"
            placeholder="you@company.com"
            autoComplete="email"
            inputMode="email"
          />
          <Field
            id="login-password"
            label="Password"
            value={password}
            onChange={setPassword}
            icon={<Lock className="w-4 h-4" />}
            type={showPassword ? 'text' : 'password'}
            placeholder="Your password"
            autoComplete="current-password"
            trailing={
              <PasswordToggle
                visible={showPassword}
                onToggle={() => setShowPassword((visible) => !visible)}
              />
            }
          />
          <SubmitButton
            busy={busy}
            idleLabel="Sign in"
            busyLabel="Signing in…"
          />
          <button
            type="button"
            onClick={() => goTo('invite')}
            className="w-full text-center text-[11px] font-medium text-brand-400 hover:text-brand-300 transition-colors"
          >
            Have an invitation code? Join a workspace
          </button>
        </form>
      )}

      {mode === 'signup' && (
        <form onSubmit={handleSignUp} className="mt-6 space-y-4" noValidate>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Field
              id="signup-name"
              label="Your name"
              value={name}
              onChange={setName}
              icon={<User className="w-4 h-4" />}
              placeholder="Aarav Mehta"
              autoComplete="name"
            />
            <Field
              id="signup-workspace"
              label="Workspace"
              value={workspaceName}
              onChange={setWorkspaceName}
              icon={<ShieldCheck className="w-4 h-4" />}
              placeholder="Kohinoor Realtors"
              autoComplete="organization"
            />
          </div>
          <Field
            id="signup-email"
            label="Work email"
            value={signupEmail}
            onChange={setSignupEmail}
            icon={<Mail className="w-4 h-4" />}
            type="email"
            placeholder="you@company.com"
            autoComplete="email"
            inputMode="email"
            hint="We send a 6-digit code here before the account is activated."
          />
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Field
              id="signup-password"
              label="Password"
              value={signupPassword}
              onChange={setSignupPassword}
              icon={<Lock className="w-4 h-4" />}
              type={showSignupPassword ? 'text' : 'password'}
              placeholder="10+ characters"
              autoComplete="new-password"
              trailing={
                <PasswordToggle
                  visible={showSignupPassword}
                  onToggle={() =>
                    setShowSignupPassword((visible) => !visible)
                  }
                />
              }
            />
            <Field
              id="signup-confirm"
              label="Confirm"
              value={confirmPassword}
              onChange={setConfirmPassword}
              icon={<Lock className="w-4 h-4" />}
              type={showSignupPassword ? 'text' : 'password'}
              placeholder="Repeat password"
              autoComplete="new-password"
            />
          </div>
          <p className="text-[11px] leading-relaxed text-ivory-faint">
            Use at least 10 characters with one letter and one number.
          </p>
          <SubmitButton
            busy={busy}
            idleLabel="Create account"
            busyLabel="Creating account…"
          />
        </form>
      )}

      {mode === 'verify' && (
        <form onSubmit={handleVerify} className="mt-6 space-y-4" noValidate>
          {codeField}
          <SubmitButton
            busy={busy}
            idleLabel="Verify and continue"
            busyLabel="Verifying…"
          />
          <div className="flex items-center justify-between gap-3 pt-1">
            <button
              type="button"
              onClick={() => goTo('signup')}
              className="inline-flex items-center gap-1.5 text-[11px] font-medium text-ivory-muted hover:text-ivory transition-colors"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              Change email
            </button>
            <button
              type="button"
              onClick={handleResend}
              disabled={busy || resendCooldown > 0}
              className="text-[11px] font-medium text-brand-400 hover:text-brand-300 disabled:text-ivory-faint disabled:cursor-not-allowed transition-colors"
            >
              {resendCooldown > 0
                ? `Resend code in ${resendCooldown}s`
                : 'Resend code'}
            </button>
          </div>
        </form>
      )}

      {mode === 'invite' && (
        <form
          onSubmit={handleAcceptInvitation}
          className="mt-6 space-y-4"
          noValidate
        >
          <Field
            id="invite-email"
            label="Email"
            value={inviteEmail}
            onChange={setInviteEmail}
            icon={<Mail className="w-4 h-4" />}
            type="email"
            placeholder="you@company.com"
            autoComplete="email"
            inputMode="email"
            hint="Use the address the invitation was sent to."
          />
          <Field
            id="invite-code"
            label="Invitation code"
            value={inviteCode}
            onChange={(value) =>
              setInviteCode(value.replace(/\D/g, '').slice(0, 6))
            }
            icon={<KeyRound className="w-4 h-4" />}
            placeholder="000000"
            autoComplete="one-time-code"
            inputMode="numeric"
            maxLength={6}
          />
          <div className="rounded-xl border border-bronze-faint bg-canvas-deep/40 p-3.5 space-y-3">
            <p className="text-[11px] leading-relaxed text-ivory-faint">
              New to PONDO? Add your name and a password. Already have an
              account? Leave both blank — your existing password stays the
              same.
            </p>
            <Field
              id="invite-name"
              label="Your name (optional)"
              value={inviteName}
              onChange={setInviteName}
              icon={<User className="w-4 h-4" />}
              placeholder="Aarav Mehta"
              autoComplete="name"
            />
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <Field
                id="invite-password"
                label="Password (optional)"
                value={invitePassword}
                onChange={setInvitePassword}
                icon={<Lock className="w-4 h-4" />}
                type={showInvitePassword ? 'text' : 'password'}
                placeholder="10+ characters"
                autoComplete="new-password"
                trailing={
                  <PasswordToggle
                    visible={showInvitePassword}
                    onToggle={() =>
                      setShowInvitePassword((visible) => !visible)
                    }
                  />
                }
              />
              <Field
                id="invite-confirm"
                label="Confirm"
                value={inviteConfirm}
                onChange={setInviteConfirm}
                icon={<Lock className="w-4 h-4" />}
                type={showInvitePassword ? 'text' : 'password'}
                placeholder="Repeat password"
                autoComplete="new-password"
              />
            </div>
          </div>
          <SubmitButton
            busy={busy}
            idleLabel="Join workspace"
            busyLabel="Joining…"
          />
          <button
            type="button"
            onClick={() => goTo('signin')}
            className="w-full text-center text-[11px] font-medium text-ivory-muted hover:text-ivory transition-colors"
          >
            Back to sign in
          </button>
        </form>
      )}

      <p className="mt-6 pt-5 border-t border-bronze-faint text-[11px] leading-relaxed text-ivory-faint">
        PONDO never stores your password in the browser. Workspace access is
        scoped and enforced by the server.
      </p>
    </AuthLayout>
  );
}
