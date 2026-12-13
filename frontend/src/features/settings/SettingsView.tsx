import { passwordProblem, useFieldErrors } from '../auth/useFieldErrors';
import { useEffect, useState } from 'react';
import {
  AlertCircle,
  Building2,
  CheckCircle2,
  KeyRound,
  Loader2,
  LogIn,
  LogOut,
  MonitorSmartphone,
  Route,
  ShieldCheck,
  Sparkles,
  UserCircle2,
  UserPlus,
} from 'lucide-react';
import Card from '../../shared/components/Card';
import PondoMark from '../../shared/components/PondoMark';
import { useAuth } from '../auth/AuthProvider';
import TeamCard from './TeamCard';
import {
  changePassword,
  listSessions,
  revokeSession,
  type AuthSessionInfo,
} from '../../services/auth';
import {
  CURRENT_USER,
  TENANT,
  formatRole,
  initialsFromName,
} from '../../shared/constants';
import type { View } from '../../shared/components/Sidebar';

interface SettingsViewProps {
  onNavigate: (view: View) => void;
}

function asUtc(value: string): Date {
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value);
  return new Date(hasZone ? value : `${value}Z`);
}

function formatTimestamp(value: string | null | undefined): string {
  if (!value) return '—';
  const date = asUtc(value);
  if (Number.isNaN(date.getTime())) return '—';
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: 'medium',
    timeStyle: 'short',
  }).format(date);
}

function describeDevice(userAgent: string | null): string {
  if (!userAgent) return 'Unknown device';
  if (/Edg\//.test(userAgent)) return 'Microsoft Edge';
  if (/OPR\//.test(userAgent)) return 'Opera';
  if (/Chrome\//.test(userAgent)) return 'Chrome';
  if (/Firefox\//.test(userAgent)) return 'Firefox';
  if (/Safari\//.test(userAgent)) return 'Safari';
  return 'Browser session';
}

export default function SettingsView({ onNavigate }: SettingsViewProps) {
  const {
    user,
    workspace,
    role,
    isAuthenticated,
    logout,
    hasPermission,
    openAuth,
  } = useAuth();

  const displayName = user?.name ?? CURRENT_USER.name;
  const displayRole = user ? formatRole(role) : CURRENT_USER.role;
  const displayEmail = user?.email ?? 'Demo identity — authentication disabled';
  const workspaceName = workspace?.name ?? TENANT.name;
  const workspaceId = workspace?.id ?? TENANT.id;
  const initials = user ? initialsFromName(user.name) : CURRENT_USER.initials;

  // ---------------------------------------------------------------- password
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [passwordBusy, setPasswordBusy] = useState(false);
  const [passwordError, setPasswordError] = useState<string | null>(null);
  const [passwordSuccess, setPasswordSuccess] = useState<string | null>(null);

  // ---------------------------------------------------------------- sessions
  const [sessions, setSessions] = useState<AuthSessionInfo[]>([]);
  const [sessionsLoading, setSessionsLoading] = useState(false);
  const [sessionsError, setSessionsError] = useState<string | null>(null);
  const [revokingId, setRevokingId] = useState<string | null>(null);
  const [signingOut, setSigningOut] = useState(false);

  const loadSessions = async () => {
    setSessionsLoading(true);
    setSessionsError(null);
    try {
      setSessions(await listSessions());
    } catch (error) {
      setSessionsError(
        error instanceof Error ? error.message : 'Unable to load sessions.',
      );
    } finally {
      setSessionsLoading(false);
    }
  };

  useEffect(() => {
    if (!user) {
      setSessions([]);
      return;
    }
    let active = true;
    setSessionsLoading(true);
    setSessionsError(null);
    listSessions()
      .then((list) => {
        if (active) setSessions(list);
      })
      .catch((error) => {
        if (active) {
          setSessionsError(
            error instanceof Error ? error.message : 'Unable to load sessions.',
          );
        }
      })
      .finally(() => {
        if (active) setSessionsLoading(false);
      });
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  const passwordFields = useFieldErrors({
    'security-current': currentPassword ? null : 'Enter your current password.',
    'security-new': passwordProblem(newPassword),
    'security-confirm': confirmPassword && newPassword === confirmPassword ? null : 'Repeat the same password.',
  });

  const handlePasswordSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    if (passwordBusy) return;
    setPasswordError(null);
    setPasswordSuccess(null);

    if (!passwordFields.validate()) return;

    setPasswordBusy(true);
    try {
      const result = await changePassword(currentPassword, newPassword);
      passwordFields.reset();
      setCurrentPassword('');
      setNewPassword('');
      setConfirmPassword('');
      setPasswordSuccess(
        result.revoked_sessions > 0
          ? `Password updated. ${result.revoked_sessions} other session${
              result.revoked_sessions === 1 ? '' : 's'
            } signed out.`
          : 'Password updated.',
      );
      await loadSessions();
    } catch (error) {
      setPasswordError(
        error instanceof Error ? error.message : 'Unable to update password.',
      );
    } finally {
      setPasswordBusy(false);
    }
  };

  const handleRevoke = async (sessionId: string) => {
    if (revokingId) return;
    setRevokingId(sessionId);
    setSessionsError(null);
    try {
      await revokeSession(sessionId);
      await loadSessions();
    } catch (error) {
      setSessionsError(
        error instanceof Error ? error.message : 'Unable to revoke session.',
      );
    } finally {
      setRevokingId(null);
    }
  };

  const handleSignOut = async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await logout();
    } finally {
      setSigningOut(false);
    }
  };

  return (
    <div className="max-w-3xl space-y-6 pb-16">
      {/* Header */}
      <div>
        <h1 className="text-2xl font-bold text-ivory tracking-tight">Settings</h1>
        <p className="text-sm text-ivory-muted mt-1">
          Workspace and account preferences
        </p>
      </div>

      {/* Account */}
      <Card className="p-6">
        <div className="flex items-center gap-2 text-sm font-semibold text-ivory mb-5">
          <UserCircle2 className="w-4 h-4 text-brand-400" />
          Account
        </div>
        <div className="flex items-start gap-4">
          <span className="w-14 h-14 rounded-full bg-peach-300 text-ink flex items-center justify-center text-base font-bold shrink-0">
            {initials}
          </span>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-base font-semibold text-ivory">
                {displayName}
              </span>
              <span className="inline-flex rounded-full bg-brand-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-brand-800">
                {displayRole}
              </span>
              {user && (
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    user.email_verified
                      ? 'bg-success-100 text-success-700'
                      : 'bg-warning-100 text-warning-400'
                  }`}
                >
                  {user.email_verified ? (
                    <CheckCircle2 className="w-3 h-3" />
                  ) : (
                    <AlertCircle className="w-3 h-3" />
                  )}
                  {user.email_verified ? 'Verified' : 'Verification pending'}
                </span>
              )}
            </div>
            <div className="mt-1 break-words text-sm text-ivory-muted">
              {displayEmail}
            </div>
            {user && (
              <p className="text-[11px] text-ivory-faint mt-1.5">
                Member since {formatTimestamp(user.created_at)}
              </p>
            )}
            {!user && (
              <div className="mt-2 space-y-2.5">
                <p className="text-[11px] text-ivory-faint">
                  This is the built-in demo identity. Sign in or create an account to save workspace sessions.
                </p>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => openAuth('signin')}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-bronze bg-canvas-overlay px-3.5 py-2 text-xs font-semibold text-ivory hover:bg-canvas-raised transition-colors"
                  >
                    <LogIn className="w-3.5 h-3.5 text-brand-500" />
                    Sign in
                  </button>
                  <button
                    type="button"
                    onClick={() => openAuth('signup')}
                    className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-3.5 py-2 text-xs font-semibold text-ink hover:bg-brand-400 transition-colors"
                  >
                    <UserPlus className="w-3.5 h-3.5" />
                    Sign up
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </Card>

      {/* Workspace */}
      <Card className="p-6">
        <div className="flex items-center gap-2 text-sm font-semibold text-ivory mb-5">
          <Building2 className="w-4 h-4 text-brand-400" />
          Workspace
        </div>
        <dl className="grid grid-cols-1 sm:grid-cols-3 gap-4">
          <div>
            <dt className="text-[11px] uppercase tracking-wider text-ivory-faint font-semibold">
              Workspace
            </dt>
            <dd className="text-sm text-ivory mt-1">{workspaceName}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wider text-ivory-faint font-semibold">
              Workspace ID
            </dt>
            <dd className="text-sm text-ivory mt-1 break-all">{workspaceId}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wider text-ivory-faint font-semibold">
              Status
            </dt>
            <dd className="text-sm mt-1 flex items-center gap-1.5 text-success-400">
              <span className="w-1.5 h-1.5 rounded-full bg-success-500" />
              {isAuthenticated ? 'Active' : 'Demo mode'}
            </dd>
          </div>
        </dl>
        <div className="mt-5 pt-4 border-t border-bronze-faint flex items-center gap-2 text-xs text-ivory-faint">
          <ShieldCheck className="w-3.5 h-3.5 text-success-500 shrink-0" />
          {isAuthenticated
            ? 'Workspace isolation is enforced by the server from your signed-in session. Client-supplied tenant IDs are ignored.'
            : 'Demo mode uses a single seeded workspace. Enable authentication to enforce workspace isolation.'}
        </div>
      </Card>

      {/* Security */}
      {isAuthenticated ? (
        <Card className="p-6">
          <div className="flex items-center gap-2 text-sm font-semibold text-ivory mb-5">
            <ShieldCheck className="w-4 h-4 text-brand-400" />
            Security
          </div>

          {/* Password */}
          <div>
            <div className="flex items-center gap-2 text-xs font-semibold text-ivory-muted uppercase tracking-wider">
              <KeyRound className="w-3.5 h-3.5 text-ivory-faint" />
              Change password
            </div>

            {passwordError && (
              <div
                role="alert"
                className="mt-3 flex items-start gap-2 rounded-xl border border-danger-700/50 bg-danger-100/60 px-3 py-2.5 text-xs text-danger-400"
              >
                <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span>{passwordError}</span>
              </div>
            )}
            {passwordSuccess && (
              <div className="mt-3 flex items-start gap-2 rounded-xl border border-success-700/40 bg-success-100 px-3 py-2.5 text-xs text-success-700">
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span>{passwordSuccess}</span>
              </div>
            )}

            <form onSubmit={handlePasswordSubmit} onBlur={passwordFields.onBlur} className="mt-3 space-y-3">
              <div>
                <label htmlFor="security-current" className="mb-1.5 block text-xs font-medium text-ivory">Current password</label>
                <input
                  {...passwordFields.attributes('security-current')}
                  type="password"
                  autoComplete="current-password"
                  value={currentPassword}
                  onChange={(event) => setCurrentPassword(event.target.value)}
                  placeholder="Current password"
                  className="w-full rounded-xl border border-bronze bg-canvas-deep/70 px-3.5 py-2.5 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
                />
                {passwordFields.message('security-current')}
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label htmlFor="security-new" className="mb-1.5 block text-xs font-medium text-ivory">New password</label>
                  <input
                    {...passwordFields.attributes('security-new')}
                    type="password"
                    autoComplete="new-password"
                    value={newPassword}
                    onChange={(event) => setNewPassword(event.target.value)}
                    placeholder="New password (10+ characters)"
                    className="w-full rounded-xl border border-bronze bg-canvas-deep/70 px-3.5 py-2.5 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
                  />
                  {passwordFields.message('security-new')}
                </div>
                <div>
                  <label htmlFor="security-confirm" className="mb-1.5 block text-xs font-medium text-ivory">Confirm new password</label>
                  <input
                    {...passwordFields.attributes('security-confirm')}
                    type="password"
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(event) => setConfirmPassword(event.target.value)}
                    placeholder="Confirm new password"
                    className="w-full rounded-xl border border-bronze bg-canvas-deep/70 px-3.5 py-2.5 text-base sm:text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
                  />
                  {passwordFields.message('security-confirm')}
                </div>
              </div>
              <button
                type="submit"
                disabled={passwordBusy}
                className="inline-flex items-center gap-2 rounded-xl bg-brand-500 px-4 py-2.5 text-sm font-semibold text-ink hover:bg-brand-400 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {passwordBusy && <Loader2 className="w-4 h-4 animate-spin" />}
                {passwordBusy ? 'Updating…' : 'Update password'}
              </button>
            </form>
          </div>

          {/* Sessions */}
          <div className="mt-7 pt-6 border-t border-bronze-faint">
            <div className="flex items-center justify-between gap-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-ivory-muted uppercase tracking-wider">
                <MonitorSmartphone className="w-3.5 h-3.5 text-ivory-faint" />
                Active sessions
              </div>
              <button
                onClick={loadSessions}
                disabled={sessionsLoading}
                className="text-[11px] font-medium text-brand-800 hover:text-brand-900 disabled:opacity-50 transition-colors"
              >
                Refresh
              </button>
            </div>

            {sessionsError && (
              <div className="mt-3 flex items-start gap-2 rounded-xl border border-danger-700/50 bg-danger-100/60 px-3 py-2.5 text-xs text-danger-400">
                <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span>{sessionsError}</span>
              </div>
            )}

            {sessionsLoading ? (
              <div className="flex items-center gap-2 py-5 text-xs text-ivory-faint">
                <Loader2 className="w-4 h-4 animate-spin text-brand-500" />
                Loading sessions…
              </div>
            ) : sessions.length === 0 ? (
              <p className="py-5 text-xs text-ivory-faint">
                No active sessions recorded.
              </p>
            ) : (
              <ul className="mt-3 divide-y divide-bronze-faint">
                {sessions.map((session) => (
                  <li
                    key={session.id}
                    className="py-3.5 flex items-start justify-between gap-3"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm text-ivory">
                          {describeDevice(session.user_agent)}
                        </span>
                        {session.current && (
                          <span className="rounded-full bg-success-100 px-2 py-0.5 text-[10px] font-semibold text-success-400">
                            This device
                          </span>
                        )}
                      </div>
                      <div className="text-[11px] text-ivory-faint mt-1">
                        Signed in {formatTimestamp(session.created_at)}
                        {session.last_used_at
                          ? ` · Last used ${formatTimestamp(session.last_used_at)}`
                          : ''}
                      </div>
                      <div className="text-[11px] text-ivory-faint">
                        Expires {formatTimestamp(session.expires_at)}
                        {session.ip_address ? ` · ${session.ip_address}` : ''}
                      </div>
                    </div>
                    {!session.current && (
                      <button
                        onClick={() => handleRevoke(session.id)}
                        disabled={revokingId === session.id}
                        className="shrink-0 rounded-lg border border-bronze px-2.5 py-1.5 text-[11px] font-medium text-ivory-muted hover:text-danger-400 hover:border-danger-700/60 disabled:opacity-50 transition-colors"
                      >
                        {revokingId === session.id ? 'Revoking…' : 'Revoke'}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>

          {/* Sign out */}
          <div className="mt-6 pt-5 border-t border-bronze-faint">
            <button
              onClick={handleSignOut}
              disabled={signingOut}
              className="inline-flex items-center gap-2 rounded-xl border border-bronze px-4 py-2.5 text-sm font-medium text-ivory-muted hover:text-danger-400 hover:border-danger-700/60 disabled:opacity-50 transition-colors"
            >
              {signingOut ? (
                <Loader2 className="w-4 h-4 animate-spin" />
              ) : (
                <LogOut className="w-4 h-4" />
              )}
              {signingOut ? 'Signing out…' : 'Sign out of this device'}
            </button>
          </div>
        </Card>
      ) : (
        <Card className="p-6">
          <div className="flex items-center gap-2 text-sm font-semibold text-ivory mb-2">
            <ShieldCheck className="w-4 h-4 text-brand-400" />
            Security
          </div>
          <p className="text-sm text-ivory-muted leading-relaxed">
            Password management and active-session controls appear here once
            authentication is enabled for this installation.
          </p>
        </Card>
      )}

      {/* Team */}
      {isAuthenticated && hasPermission('members:read') && <TeamCard />}

      {/* Product Roadmap */}
      <Card className="p-6">
        <div className="flex items-center gap-2 text-sm font-semibold text-ivory mb-2">
          <Sparkles className="w-4 h-4 text-brand-400" />
          Product Roadmap
        </div>
        <p className="text-sm text-ivory-muted leading-relaxed">
          Explore the planned evolution of PONDO — from the current vertical demo
          to the full multi-industry AI operating layer.
        </p>
        <button
          onClick={() => onNavigate('vision')}
          className="mt-4 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-brand-500 text-ink text-sm font-semibold hover:bg-brand-400 transition-colors"
        >
          <Route className="w-4 h-4" />
          View Roadmap
        </button>
      </Card>

      {/* About */}
      <Card className="p-6">
        <div className="flex items-center gap-3">
          <PondoMark size="sm" />
          <div>
            <div className="text-sm font-semibold text-ivory">PONDO</div>
            <div className="text-xs text-ivory-faint">
              AI Business Operating Platform • V0
            </div>
          </div>
        </div>
      </Card>
    </div>
  );
}
