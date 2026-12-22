/**
 * Authentication API client and in-memory token store.
 *
 * The access token deliberately lives only in memory (never localStorage), so
 * a page reload requires a refresh-token rotation. The refresh token itself is
 * an httpOnly cookie issued by the backend and is never readable from JS.
 */

import { notifyAuthExpired } from './events';

const API_BASE =
  (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_URL) || '/api';

export const CSRF_COOKIE = 'pondo_csrf';

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface AuthUser {
  id: string;
  name: string;
  email: string;
  email_verified: boolean;
  created_at: string;
}

export interface AuthWorkspace {
  id: string;
  name: string;
  slug: string;
  industry: string;
}

export interface AuthMembership {
  workspace_id: string;
  workspace_name: string;
  role: string;
}

export interface AuthSession {
  access_token: string;
  token_type: string;
  expires_in: number;
  csrf_token: string;
  user: AuthUser;
  workspace: AuthWorkspace;
  memberships: AuthMembership[];
  role: string;
  permissions: string[];
}

export interface AuthMe {
  user: AuthUser;
  workspace: AuthWorkspace;
  memberships: AuthMembership[];
  role: string;
  permissions: string[];
}

export interface AuthStatus {
  auth_required: boolean;
  database_ready: boolean;
  setup_required: boolean;
  users_exist: boolean;
}

export interface AuthSessionInfo {
  id: string;
  user_agent: string | null;
  ip_address: string | null;
  created_at: string;
  last_used_at: string | null;
  expires_at: string;
  current: boolean;
}

export interface SetupPayload {
  name: string;
  email: string;
  password: string;
  workspace_name?: string;
}

export type VerificationPurpose = 'signup' | 'invite';

export interface SignupPayload {
  name: string;
  email: string;
  password: string;
  workspace_name?: string;
}

export interface SignupChallenge {
  status: string;
  email: string;
  purpose: VerificationPurpose;
  expires_in: number;
}

export interface AcceptInvitationPayload {
  email: string;
  code: string;
  name?: string;
  password?: string;
}

// ---------------------------------------------------------------------------
// Error type
// ---------------------------------------------------------------------------

export class AuthError extends Error {
  status: number;
  code: string;

  constructor(message: string, status = 0, code = 'auth_error') {
    super(message);
    this.name = 'AuthError';
    this.status = status;
    this.code = code;
  }
}

// ---------------------------------------------------------------------------
// In-memory tokens + cookie helper
// ---------------------------------------------------------------------------

let accessToken: string | null = null;
let csrfToken: string | null = null;

export function setAccessToken(token: string | null): void {
  accessToken = token;
}

export function getAccessToken(): string | null {
  return accessToken;
}

export function readCookie(name: string): string | null {
  if (typeof document === 'undefined') return null;
  const match = document.cookie.match(
    new RegExp(`(?:^|;\\s*)${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}=([^;]*)`),
  );
  return match ? decodeURIComponent(match[1]) : null;
}

export function getCsrfToken(): string | null {
  return csrfToken ?? readCookie(CSRF_COOKIE);
}

export function clearAuthTokens(): void {
  accessToken = null;
  csrfToken = null;
}

function storeSession(session: AuthSession): void {
  accessToken = session.access_token;
  csrfToken = session.csrf_token;
}

// ---------------------------------------------------------------------------
// Fetch helpers
// ---------------------------------------------------------------------------

async function parseError(response: Response): Promise<AuthError> {
  let code = 'request_failed';
  let message = `Request failed (${response.status}).`;

  try {
    const body = await response.json();
    const detail = body?.detail;
    if (typeof detail === 'string') {
      message = detail;
    } else if (Array.isArray(detail) && detail.length > 0) {
      message = detail[0]?.msg ?? message;
    } else if (detail && typeof detail === 'object') {
      code = detail.code ?? code;
      message = detail.message ?? message;
    }
  } catch {
    // Non-JSON error body — keep the generic message.
  }

  return new AuthError(message, response.status, code);
}

interface RequestOptions {
  bearer?: boolean;
  csrf?: boolean;
  /** Internal: disable the one-shot refresh-and-retry. */
  retry?: boolean;
}

async function request<T>(
  path: string,
  init: RequestInit = {},
  options: RequestOptions = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  if (options.bearer) {
    const token = getAccessToken();
    if (token) headers.set('Authorization', `Bearer ${token}`);
  }
  if (options.csrf) {
    const token = getCsrfToken();
    if (token) headers.set('X-CSRF-Token', token);
  }

  const credMode: RequestCredentials = (() => {
    if (API_BASE.startsWith('http') && typeof window !== 'undefined') {
      try {
        if (new URL(API_BASE).origin !== window.location.origin) return 'include';
      } catch {
        // fallback
      }
    }
    return 'same-origin';
  })();

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers,
      credentials: credMode,
    });
  } catch {
    throw new AuthError(
      'Unable to reach the PONDO server. Check your connection.',
      0,
      'network_error',
    );
  }

  if (!response.ok) {
    if (response.status === 401 && options.bearer && options.retry !== false) {
      try {
        await refreshSession();
        return request<T>(path, init, { ...options, retry: false });
      } catch {
        clearAuthTokens();
        notifyAuthExpired();
      }
    }
    throw await parseError(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return response.json() as Promise<T>;
}

// ---------------------------------------------------------------------------
// Endpoints
// ---------------------------------------------------------------------------

export function getAuthStatus(): Promise<AuthStatus> {
  return request<AuthStatus>('/auth/status');
}

export async function setupWorkspace(payload: SetupPayload): Promise<AuthSession> {
  const session = await request<AuthSession>('/auth/setup', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  storeSession(session);
  return session;
}

export async function login(
  email: string,
  password: string,
): Promise<AuthSession> {
  const session = await request<AuthSession>('/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password }),
  });
  storeSession(session);
  return session;
}

export function signup(payload: SignupPayload): Promise<SignupChallenge> {
  return request<SignupChallenge>('/auth/signup', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function verifyEmail(
  email: string,
  code: string,
): Promise<AuthSession> {
  const session = await request<AuthSession>('/auth/verify-email', {
    method: 'POST',
    body: JSON.stringify({ email, code }),
  });
  storeSession(session);
  return session;
}

export function resendVerification(
  email: string,
  purpose: VerificationPurpose,
): Promise<SignupChallenge> {
  return request<SignupChallenge>('/auth/resend-verification', {
    method: 'POST',
    body: JSON.stringify({ email, purpose }),
  });
}

export async function acceptInvitation(
  payload: AcceptInvitationPayload,
): Promise<AuthSession> {
  const session = await request<AuthSession>('/auth/accept-invitation', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
  storeSession(session);
  return session;
}

let refreshPromise: Promise<AuthSession> | null = null;

/**
 * Rotate the refresh token. Single-flight so concurrent 401s produce one call.
 */
export function refreshSession(): Promise<AuthSession> {
  if (!refreshPromise) {
    if (!getCsrfToken()) {
      return Promise.reject(
        new AuthError('No active session.', 401, 'no_refresh'),
      );
    }
    refreshPromise = request<AuthSession>(
      '/auth/refresh',
      { method: 'POST' },
      { csrf: true, retry: false },
    )
      .then((session) => {
        storeSession(session);
        return session;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

export async function logout(): Promise<void> {
  try {
    await request<{ success: boolean }>(
      '/auth/logout',
      { method: 'POST' },
      { csrf: true },
    );
  } finally {
    clearAuthTokens();
  }
}

export function getMe(): Promise<AuthMe> {
  return request<AuthMe>('/auth/me', {}, { bearer: true });
}

export async function listSessions(): Promise<AuthSessionInfo[]> {
  const response = await request<{ sessions?: AuthSessionInfo[] }>(
    '/auth/sessions',
    {},
    { bearer: true },
  );
  return Array.isArray(response?.sessions) ? response.sessions : [];
}

export function revokeSession(sessionId: string): Promise<{ success: boolean }> {
  return request<{ success: boolean }>(
    `/auth/sessions/${encodeURIComponent(sessionId)}`,
    { method: 'DELETE' },
    { bearer: true },
  );
}

export function changePassword(
  currentPassword: string,
  newPassword: string,
): Promise<{ success: boolean; revoked_sessions: number }> {
  return request<{ success: boolean; revoked_sessions: number }>(
    '/auth/change-password',
    {
      method: 'POST',
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
    },
    { bearer: true },
  );
}

// ---------------------------------------------------------------------------
// Workspace members and invitations
// ---------------------------------------------------------------------------

export interface WorkspaceMember {
  user_id: string;
  name: string;
  email: string;
  role: string;
  status: string;
  email_verified: boolean;
  joined_at: string;
}

export interface WorkspaceInvitation {
  id: string;
  email: string;
  role: string;
  status: string;
  expires_at: string;
  created_at: string;
}

export type InvitableRole = 'admin' | 'manager' | 'employee' | 'viewer';

export async function listWorkspaceMembers(): Promise<WorkspaceMember[]> {
  const response = await request<{ members?: WorkspaceMember[] }>(
    '/workspaces/current/members',
    {},
    { bearer: true },
  );
  return Array.isArray(response?.members) ? response.members : [];
}

export async function listWorkspaceInvitations(): Promise<
  WorkspaceInvitation[]
> {
  const response = await request<{ invitations?: WorkspaceInvitation[] }>(
    '/workspaces/current/invitations',
    {},
    { bearer: true },
  );
  return Array.isArray(response?.invitations) ? response.invitations : [];
}

export function createWorkspaceInvitation(
  email: string,
  role: InvitableRole,
): Promise<{
  status: string;
  invitation: WorkspaceInvitation;
  expires_in: number;
}> {
  return request<{
    status: string;
    invitation: WorkspaceInvitation;
    expires_in: number;
  }>(
    '/workspaces/current/invitations',
    {
      method: 'POST',
      body: JSON.stringify({ email, role }),
    },
    { bearer: true },
  );
}
