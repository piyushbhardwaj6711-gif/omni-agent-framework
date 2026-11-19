import { useEffect, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Loader2,
  Mail,
  RefreshCw,
  Send,
  ShieldCheck,
  Users,
} from 'lucide-react';
import Card from '../../shared/components/Card';
import { useAuth } from '../auth/AuthProvider';
import {
  createWorkspaceInvitation,
  listWorkspaceInvitations,
  listWorkspaceMembers,
  type InvitableRole,
  type WorkspaceInvitation,
  type WorkspaceMember,
} from '../../services/auth';

function asUtc(value: string): Date {
  const hasZone = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value);
  return new Date(hasZone ? value : `${value}Z`);
}

function formatDate(value: string): string {
  const date = asUtc(value);
  if (Number.isNaN(date.getTime())) return 'soon';
  return new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
    date,
  );
}

function roleLabel(role: string): string {
  return role.charAt(0).toUpperCase() + role.slice(1);
}

export default function TeamCard() {
  const { role, user, hasPermission } = useAuth();
  const canManage = hasPermission('members:manage');

  const [members, setMembers] = useState<WorkspaceMember[]>([]);
  const [invitations, setInvitations] = useState<WorkspaceInvitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [inviteEmail, setInviteEmail] = useState('');
  const [inviteRole, setInviteRole] = useState<InvitableRole>('employee');
  const [inviting, setInviting] = useState(false);
  const [inviteError, setInviteError] = useState<string | null>(null);
  const [inviteSuccess, setInviteSuccess] = useState<string | null>(null);

  const inviteRoles: InvitableRole[] =
    role === 'owner'
      ? ['admin', 'manager', 'employee', 'viewer']
      : ['manager', 'employee', 'viewer'];

  useEffect(() => {
    let active = true;
    setLoading(true);
    setLoadError(null);

    (async () => {
      try {
        const memberList = await listWorkspaceMembers();
        if (!active) return;
        setMembers(memberList);

        if (canManage) {
          const pending = await listWorkspaceInvitations();
          if (!active) return;
          setInvitations(pending);
        } else if (active) {
          setInvitations([]);
        }
      } catch (error) {
        if (active) {
          setLoadError(
            error instanceof Error
              ? error.message
              : 'Unable to load the team.',
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    })();

    return () => {
      active = false;
    };
  }, [canManage, reloadKey]);

  useEffect(() => {
    if (!inviteRoles.includes(inviteRole)) {
      setInviteRole(inviteRoles[0] ?? 'viewer');
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [role]);

  const handleInvite = async (event: React.FormEvent) => {
    event.preventDefault();
    if (inviting) return;
    setInviteError(null);
    setInviteSuccess(null);

    const address = inviteEmail.trim();
    if (!address) {
      setInviteError('Enter the email address to invite.');
      return;
    }

    setInviting(true);
    try {
      const result = await createWorkspaceInvitation(address, inviteRole);
      setInviteSuccess(
        `Invitation sent to ${result.invitation.email}. It expires ${formatDate(
          result.invitation.expires_at,
        )}.`,
      );
      setInviteEmail('');
      setReloadKey((key) => key + 1);
    } catch (error) {
      setInviteError(
        error instanceof Error
          ? error.message
          : 'Unable to send the invitation.',
      );
    } finally {
      setInviting(false);
    }
  };

  return (
    <Card className="p-6">
      <div className="flex items-center justify-between gap-3 mb-1">
        <div className="flex items-center gap-2 text-sm font-semibold text-ivory">
          <Users className="w-4 h-4 text-brand-400" />
          Team
        </div>
        <button
          onClick={() => setReloadKey((key) => key + 1)}
          disabled={loading}
          className="inline-flex items-center gap-1.5 text-[11px] font-medium text-brand-400 hover:text-brand-300 disabled:opacity-50 transition-colors"
        >
          <RefreshCw
            className={`w-3 h-3 ${loading ? 'animate-spin' : ''}`}
          />
          Refresh
        </button>
      </div>
      <p className="text-xs text-ivory-muted leading-relaxed">
        People with access to this workspace. Invitations are tied to one email
        address and confirmed with a 6-digit code.
      </p>

      {loadError && (
        <div
          role="alert"
          className="mt-4 flex items-start gap-2 rounded-xl border border-danger-700/50 bg-danger-100/60 px-3 py-2.5 text-xs text-danger-400"
        >
          <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
          <span>{loadError}</span>
        </div>
      )}

      {loading ? (
        <div className="flex items-center gap-2 py-6 text-xs text-ivory-faint">
          <Loader2 className="w-4 h-4 animate-spin text-brand-500" />
          Loading team…
        </div>
      ) : members.length === 0 ? (
        <p className="py-6 text-xs text-ivory-faint">
          No members recorded for this workspace yet.
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-bronze-faint">
          {members.map((member) => (
            <li
              key={member.user_id}
              className="py-3 flex items-start justify-between gap-3"
            >
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-sm text-ivory truncate">
                    {member.name}
                    {member.user_id === user?.id && (
                      <span className="ml-1.5 text-[11px] font-normal text-ivory-faint">
                        (you)
                      </span>
                    )}
                  </span>
                  <span className="rounded-full bg-brand-500/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-brand-400">
                    {roleLabel(member.role)}
                  </span>
                  {member.status !== 'active' && (
                    <span className="inline-flex items-center gap-1 rounded-full bg-warning-100 px-2 py-0.5 text-[10px] font-semibold text-warning-400">
                      <AlertCircle className="w-3 h-3" />
                      {member.status === 'pending'
                        ? 'Awaiting verification'
                        : roleLabel(member.status)}
                    </span>
                  )}
                  {member.status === 'active' && member.email_verified && (
                    <span className="inline-flex items-center gap-1 text-[10px] font-medium text-success-400">
                      <CheckCircle2 className="w-3 h-3" />
                      Verified
                    </span>
                  )}
                </div>
                <div className="text-[11px] text-ivory-faint mt-0.5 truncate">
                  {member.email}
                </div>
                <div className="text-[11px] text-ivory-faint mt-0.5">
                  {member.status === 'pending' ? 'Invited' : 'Joined'}{' '}
                  {formatDate(member.joined_at)}
                </div>
              </div>
            </li>
          ))}
        </ul>
      )}

      {canManage && (
        <div className="mt-6 pt-5 border-t border-bronze-faint">
          <div className="flex items-center gap-2 text-xs font-semibold text-ivory-muted uppercase tracking-wider">
            <Mail className="w-3.5 h-3.5 text-ivory-faint" />
            Pending invitations
          </div>

          {loading ? null : invitations.length === 0 ? (
            <p className="mt-3 text-xs text-ivory-faint">
              No pending invitations.
            </p>
          ) : (
            <ul className="mt-3 divide-y divide-bronze-faint">
              {invitations.map((invitation) => (
                <li
                  key={invitation.id}
                  className="py-2.5 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-sm text-ivory truncate">
                      {invitation.email}
                    </div>
                    <div className="text-[11px] text-ivory-faint">
                      {roleLabel(invitation.role)} · Expires{' '}
                      {formatDate(invitation.expires_at)}
                    </div>
                  </div>
                  <span className="shrink-0 rounded-full bg-warning-100 px-2 py-0.5 text-[10px] font-semibold text-warning-400">
                    Pending
                  </span>
                </li>
              ))}
            </ul>
          )}

          <form onSubmit={handleInvite} className="mt-4 space-y-3" noValidate>
            {inviteError && (
              <div
                role="alert"
                className="flex items-start gap-2 rounded-xl border border-danger-700/50 bg-danger-100/60 px-3 py-2.5 text-xs text-danger-400"
              >
                <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span>{inviteError}</span>
              </div>
            )}
            {inviteSuccess && (
              <div className="flex items-start gap-2 rounded-xl border border-success-700/40 bg-success-100 px-3 py-2.5 text-xs text-success-400">
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span>{inviteSuccess}</span>
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto] gap-2.5">
              <input
                type="email"
                value={inviteEmail}
                onChange={(event) => setInviteEmail(event.target.value)}
                placeholder="teammate@company.com"
                aria-label="Invite email address"
                autoComplete="email"
                className="w-full rounded-xl border border-bronze bg-canvas-deep/70 px-3.5 py-2.5 text-sm text-ivory placeholder-ivory-faint focus:outline-none focus:border-brand-500/60 transition-colors"
              />
              <select
                value={inviteRole}
                onChange={(event) =>
                  setInviteRole(event.target.value as InvitableRole)
                }
                aria-label="Invite role"
                className="rounded-xl border border-bronze bg-canvas-deep/70 px-3 py-2.5 text-sm text-ivory focus:outline-none focus:border-brand-500/60 transition-colors"
              >
                {inviteRoles.map((inviteOption) => (
                  <option key={inviteOption} value={inviteOption}>
                    {roleLabel(inviteOption)}
                  </option>
                ))}
              </select>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <p className="text-[11px] text-ivory-faint inline-flex items-center gap-1.5">
                <ShieldCheck className="w-3.5 h-3.5 shrink-0" />
                Only owners and admins can invite. Email delivery must be
                configured on the server.
              </p>
              <button
                type="submit"
                disabled={inviting}
                className="inline-flex items-center gap-2 rounded-xl bg-brand-500 px-4 py-2.5 text-sm font-semibold text-[#171411] hover:bg-brand-400 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
              >
                {inviting ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <Send className="w-4 h-4" />
                )}
                {inviting ? 'Sending…' : 'Send invitation'}
              </button>
            </div>
          </form>
        </div>
      )}

      {!canManage && (
        <p className="mt-5 pt-4 border-t border-bronze-faint text-[11px] text-ivory-faint">
          Your role can view the team but cannot send invitations. Ask an owner
          or admin to add someone.
        </p>
      )}
    </Card>
  );
}
