import { useState } from 'react';
import {
  AlertCircle,
  Building2,
  Eye,
  EyeOff,
  Loader2,
  Lock,
  Mail,
  User,
} from 'lucide-react';
import { useAuth } from './AuthProvider';
import { emailProblem, passwordProblem, useFieldErrors } from './useFieldErrors';
import AuthLayout from './AuthLayout';
import AuthModeSwitch from './AuthModeSwitch';

export default function SetupView() {
  const { setup, openAuth } = useAuth();
  const [name, setName] = useState('');
  const [workspaceName, setWorkspaceName] = useState('Kohinoor Realtors');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const fields = useFieldErrors({
    'setup-name': name.trim() ? null : 'Enter your name.',
    'setup-email': emailProblem(email),
    'setup-password': passwordProblem(password),
    'setup-confirm': confirmPassword && password === confirmPassword ? null : 'Repeat the same password.',
  });

  const handleSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (submitting) return;
    setError(null);

    if (!fields.validate()) return;

    setSubmitting(true);
    try {
      await setup({
        name: name.trim(),
        email: email.trim(),
        password,
        workspace_name: workspaceName.trim() || undefined,
      });
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Unable to finish setup. Try again.',
      );
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout footerNote="This creates the first owner account. Owners and admins can invite teammates from Settings.">
      <AuthModeSwitch onChoose={openAuth} disabled={submitting} />
      <div className="mt-6">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-brand-500/15 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-brand-800">
          First-run setup
        </span>
        <h1 className="mt-3 text-2xl font-bold text-ivory tracking-tight">
          Set up your workspace
        </h1>
        <p className="mt-1.5 text-sm text-ivory-muted leading-relaxed">
          Create the workspace owner account. You can invite your team from
          Settings once email delivery is configured.
        </p>
      </div>

      <form onSubmit={handleSubmit} onBlur={fields.onBlur} className="mt-6 space-y-4" noValidate>
        {error && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-xl border border-danger-700/50 bg-danger-100/60 px-3.5 py-3 text-xs leading-relaxed text-danger-400"
          >
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <div>
          <label
            htmlFor="setup-name"
            className="block text-[11px] uppercase tracking-wider text-ivory-faint font-semibold mb-1.5"
          >
            Your name
          </label>
          <div className="relative">
            <User className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-ivory-faint pointer-events-none" />
            <input
              {...fields.attributes('setup-name')}
              type="text"
              autoComplete="name"
              value={name}
              onChange={(event) => setName(event.target.value)}
              placeholder="Full name"
              className="w-full rounded-xl border border-bronze bg-canvas-deep/70 pl-10 pr-3.5 py-3 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
            />
          </div>
          {fields.message('setup-name')}
        </div>

        <div>
          <label
            htmlFor="setup-workspace"
            className="block text-[11px] uppercase tracking-wider text-ivory-faint font-semibold mb-1.5"
          >
            Workspace name
          </label>
          <div className="relative">
            <Building2 className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-ivory-faint pointer-events-none" />
            <input
              id="setup-workspace"
              type="text"
              autoComplete="organization"
              value={workspaceName}
              onChange={(event) => setWorkspaceName(event.target.value)}
              placeholder="Company or workspace"
              className="w-full rounded-xl border border-bronze bg-canvas-deep/70 pl-10 pr-3.5 py-3 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
            />
          </div>
        </div>

        <div>
          <label
            htmlFor="setup-email"
            className="block text-[11px] uppercase tracking-wider text-ivory-faint font-semibold mb-1.5"
          >
            Email
          </label>
          <div className="relative">
            <Mail className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-ivory-faint pointer-events-none" />
            <input
              {...fields.attributes('setup-email')}
              type="email"
              autoComplete="email"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
              placeholder="you@company.com"
              className="w-full rounded-xl border border-bronze bg-canvas-deep/70 pl-10 pr-3.5 py-3 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
            />
          </div>
          {fields.message('setup-email')}
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label
              htmlFor="setup-password"
              className="block text-[11px] uppercase tracking-wider text-ivory-faint font-semibold mb-1.5"
            >
              Password
            </label>
            <div className="relative">
              <Lock className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-ivory-faint pointer-events-none" />
              <input
                {...fields.attributes('setup-password')}
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="At least 10 characters"
                className="w-full rounded-xl border border-bronze bg-canvas-deep/70 pl-10 pr-12 py-3 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
              />
              <button
                type="button"
                onClick={() => setShowPassword((visible) => !visible)}
                aria-label={showPassword ? 'Hide password' : 'Show password'}
                className="absolute right-0.5 top-1/2 -translate-y-1/2 flex items-center justify-center p-1.5 rounded-lg text-ivory-faint hover:text-ivory hover:bg-canvas-raised transition-colors"
              >
                {showPassword ? (
                  <EyeOff className="w-4 h-4" />
                ) : (
                  <Eye className="w-4 h-4" />
                )}
              </button>
            </div>
            {fields.message('setup-password')}
          </div>

          <div>
            <label
              htmlFor="setup-confirm"
              className="block text-[11px] uppercase tracking-wider text-ivory-faint font-semibold mb-1.5"
            >
              Confirm
            </label>
            <div className="relative">
              <Lock className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-ivory-faint pointer-events-none" />
              <input
                {...fields.attributes('setup-confirm')}
                type={showPassword ? 'text' : 'password'}
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                placeholder="Repeat password"
                className="w-full rounded-xl border border-bronze bg-canvas-deep/70 pl-10 pr-3.5 py-3 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
              />
            </div>
            {fields.message('setup-confirm')}
          </div>
        </div>

        <p className="text-[11px] leading-relaxed text-ivory-faint">
          Use at least 10 characters with one letter and one number. Passwords
          are hashed with a memory-hard KDF before storage.
        </p>

        <button
          type="submit"
          disabled={submitting}
          className="w-full h-11 rounded-xl bg-brand-500 text-ink text-sm font-semibold hover:bg-brand-400 active:scale-[0.99] disabled:opacity-50 disabled:cursor-not-allowed transition-transform inline-flex items-center justify-center gap-2"
        >
          {submitting ? (
            <>
              <Loader2 className="w-4 h-4 animate-spin" />
              Creating workspace…
            </>
          ) : (
            'Create workspace'
          )}
        </button>

      </form>
    </AuthLayout>
  );
}
