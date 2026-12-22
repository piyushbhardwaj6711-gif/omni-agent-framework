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
import { emailProblem, passwordProblem, useFieldErrors } from './useFieldErrors';
import AuthLayout from './AuthLayout';
import AuthModeSwitch from './AuthModeSwitch';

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
  validation?: ReturnType<typeof useFieldErrors>;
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
  validation,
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
        <span className="absolute left-3.5 top-1/2 -translate-y-1/2 text-ivory-muted pointer-events-none">
          {icon}
        </span>
        <input
          {...(validation?.attributes(id, hint ? id + '-hint' : undefined) ?? { id })}
          name={id}
          type={type}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          placeholder={placeholder}
          autoComplete={autoComplete}
          inputMode={inputMode}
          maxLength={maxLength}
          autoFocus={autoFocus}
          className={`form-control py-3 pl-10 ${
            trailing ? 'pr-11' : 'pr-3.5'
          }`}
        />
        {trailing && (
          <div className="absolute right-0.5 top-1/2 -translate-y-1/2">
            {trailing}
          </div>
        )}
      </div>
      {validation?.message(id)}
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
      className="flex items-center justify-center p-1.5 rounded-lg text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
    >
      {visible ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
    </button>
  );
}

function ErrorBanner({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2.5 rounded-xl border border-danger-700/50 bg-danger-100 px-3.5 py-3 text-xs font-medium leading-relaxed text-danger-700"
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
      className="w-full h-11 rounded-xl bg-brand-500 text-ink text-sm font-semibold hover:bg-brand-hover active:scale-[0.99] disabled:opacity-50 disabled:cursor-not-allowed transition-transform inline-flex items-center justify-center gap-2"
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
  const { login, signup, verifyEmail, resendVerification, acceptInvitation, openAuth } =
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

  const signupFields = useFieldErrors({
    'signup-name': name.trim() ? null : 'Enter your name.',
    'signup-workspace': workspaceName.trim() ? null : 'Enter a workspace name.',
    'signup-email': emailProblem(signupEmail),
    'signup-password': passwordProblem(signupPassword),
    'signup-confirm': confirmPassword && signupPassword === confirmPassword ? null : 'Repeat the same password.',
  });
  const inviteFields = useFieldErrors({
    'invite-email': emailProblem(inviteEmail),
    'invite-code': inviteCode.length === 6 ? null : 'Enter all 6 digits from your invitation.',
    'invite-password': invitePassword || inviteConfirm ? passwordProblem(invitePassword) : null,
    'invite-confirm': invitePassword === inviteConfirm ? null : 'Repeat the same password.',
  });

  const [showPassword, setShowPassword] = useState(false);
  const [showSignupPassword, setShowSignupPassword] = useState(false);
  const [showInvitePassword, setShowInvitePassword] = useState(false);

  const resetSignup = signupFields.reset;
  const resetInvite = inviteFields.reset;
  useEffect(() => {
    setMode(initialMode);
    resetSignup();
    resetInvite();
    setError(null);
    setNotice(null);
  }, [initialMode, resetSignup, resetInvite]);

  useEffect(() => {
    if (resendCooldown <= 0) return;
    const timer = window.setTimeout(
      () => setResendCooldown((seconds) => seconds - 1),
      1000,
    );
    return () => window.clearTimeout(timer);
  }, [resendCooldown]);

  const goTo = (next: Mode) => {
    if (busy) return;
    if (next === 'signin' || next === 'signup') openAuth(next);
    if (mode === 'invite' || next === 'invite') resetInvite();
    setMode(next);
    setError(null);
    setNotice(null);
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

    if (!signupFields.validate()) return;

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

    if (!inviteFields.validate()) return;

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
      <div className="relative flex items-center justify-center min-h-11">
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
        <ShieldCheck className="w-5 h-5 text-brand-700" />
      </div>

      <div className="mt-4">
        <AuthModeSwitch active={mode === 'signup' ? 'signup' : mode === 'signin' ? 'signin' : undefined} onChoose={goTo} disabled={busy} />
      </div>
      <section role="tabpanel" id="auth-panel" aria-labelledby={`auth-tab-${mode === 'signup' || mode === 'verify' ? 'signup' : 'signin'}`}>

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
            className="w-full text-center text-xs font-medium text-brand-800 hover:text-brand-900 transition-colors"
          >
            Have an invitation code? Join a workspace
          </button>
        </form>
      )}

      {mode === 'signup' && (
        <form onSubmit={handleSignUp} onBlur={signupFields.onBlur} className="mt-6 space-y-4" noValidate>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Field
              id="signup-name"
              validation={signupFields}
              label="Your name"
              value={name}
              onChange={setName}
              icon={<User className="w-4 h-4" />}
              placeholder="Aarav Mehta"
              autoComplete="name"
            />
            <Field
              id="signup-workspace"
              validation={signupFields}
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
            validation={signupFields}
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
              validation={signupFields}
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
              validation={signupFields}
              label="Confirm"
              value={confirmPassword}
              onChange={setConfirmPassword}
              icon={<Lock className="w-4 h-4" />}
              type={showSignupPassword ? 'text' : 'password'}
              placeholder="Repeat password"
              autoComplete="new-password"
            />
          </div>
          <p className="text-xs leading-relaxed text-ivory-muted">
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
              className="inline-flex items-center gap-1.5 text-xs font-medium text-ivory-muted hover:text-ivory transition-colors"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              Change email
            </button>
            <button
              type="button"
              onClick={handleResend}
              disabled={busy || resendCooldown > 0}
              className="text-xs font-medium text-brand-800 hover:text-brand-900 disabled:text-ivory-muted disabled:opacity-60 disabled:cursor-not-allowed transition-colors"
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
          onBlur={inviteFields.onBlur}
          className="mt-6 space-y-4"
          noValidate
        >
          <Field
            id="invite-email"
            validation={inviteFields}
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
            validation={inviteFields}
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
          <div className="rounded-xl border border-bronze bg-canvas-deep/50 p-3.5 space-y-3">
            <p className="text-xs leading-relaxed text-ivory-muted">
              New to PONDO? Add your name and a password. Already have an
              account? Leave both blank — your existing password stays the
              same.
            </p>
            <Field
              id="invite-name"
              validation={inviteFields}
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
                validation={inviteFields}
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
                validation={inviteFields}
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
            className="w-full text-center text-xs font-medium text-ivory-muted hover:text-ivory transition-colors"
          >
            Back to sign in
          </button>
        </form>
      )}

      <p className="mt-6 pt-5 border-t border-bronze-faint text-xs leading-relaxed text-ivory-muted">
        PONDO never stores your password in the browser. Workspace access is
        scoped and enforced by the server.
      </p>
      </section>
    </AuthLayout>
  );
}
