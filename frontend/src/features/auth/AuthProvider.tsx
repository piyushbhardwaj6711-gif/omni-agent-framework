import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from 'react';
import {
  acceptInvitation as acceptInvitationRequest,
  clearAuthTokens,
  getAuthStatus,
  login as loginRequest,
  logout as logoutRequest,
  readCookie,
  refreshSession,
  resendVerification as resendVerificationRequest,
  setupWorkspace as setupRequest,
  signup as signupRequest,
  verifyEmail as verifyEmailRequest,
  CSRF_COOKIE,
  type AcceptInvitationPayload,
  type AuthMembership,
  type AuthSession,
  type AuthUser,
  type AuthWorkspace,
  type SetupPayload,
  type SignupChallenge,
  type SignupPayload,
  type VerificationPurpose,
} from '../../services/auth';
import { AUTH_EXPIRED_EVENT } from '../../services/events';

export type RequestedAuthMode = 'signin' | 'signup';

interface AuthContextValue {
  /** True while the initial status/refresh handshake is running. */
  booting: boolean;
  bootError: string | null;
  retryBootstrap: () => void;
  authRequired: boolean;
  setupRequired: boolean;
  isAuthenticated: boolean;
  requestedAuthMode: RequestedAuthMode | null;
  openAuth: (mode?: RequestedAuthMode) => void;
  closeAuth: () => void;
  user: AuthUser | null;
  workspace: AuthWorkspace | null;
  role: string | null;
  permissions: string[];
  memberships: AuthMembership[];
  login: (email: string, password: string) => Promise<void>;
  setup: (payload: SetupPayload) => Promise<void>;
  signup: (payload: SignupPayload) => Promise<SignupChallenge>;
  verifyEmail: (email: string, code: string) => Promise<void>;
  resendVerification: (
    email: string,
    purpose: VerificationPurpose,
  ) => Promise<SignupChallenge>;
  acceptInvitation: (payload: AcceptInvitationPayload) => Promise<void>;
  logout: () => Promise<void>;
  hasPermission: (permission: string) => boolean;
}

interface SessionState {
  user: AuthUser;
  workspace: AuthWorkspace;
  memberships: AuthMembership[];
  role: string;
  permissions: string[];
}

const AuthContext = createContext<AuthContextValue | null>(null);

function readAuthMode(): RequestedAuthMode | null {
  const param = new URLSearchParams(window.location.search).get('auth');
  return param === 'signin' || param === 'signup' ? param : null;
}

function clearAuthQueryParam() {
  if (typeof window === 'undefined') return;
  const url = new URL(window.location.href);
  if (!url.searchParams.has('auth')) return;
  url.searchParams.delete('auth');
  window.history.replaceState({}, '', `${url.pathname}${url.search}${url.hash}`);
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [booting, setBooting] = useState(true);
  const [bootError, setBootError] = useState<string | null>(null);
  const [bootNonce, setBootNonce] = useState(0);
  const [authRequired, setAuthRequired] = useState(false);
  const [setupRequired, setSetupRequired] = useState(false);
  const [session, setSession] = useState<SessionState | null>(null);
  const [requestedAuthMode, setRequestedAuthMode] =
    useState<RequestedAuthMode | null>(readAuthMode);

  useEffect(() => {
    const syncLocation = () => setRequestedAuthMode(readAuthMode());
    window.addEventListener('popstate', syncLocation);
    return () => window.removeEventListener('popstate', syncLocation);
  }, []);

  const applySession = useCallback((next: AuthSession) => {
    setSession({
      user: next.user,
      workspace: next.workspace,
      memberships: next.memberships,
      role: next.role,
      permissions: next.permissions,
    });
    setRequestedAuthMode(null);
    clearAuthQueryParam();
  }, []);

  const openAuth = useCallback((mode: RequestedAuthMode = 'signin') => {
    if (readAuthMode() !== mode) {
      const url = new URL(window.location.href);
      url.searchParams.set('auth', mode);
      window.history.pushState(window.history.state, '', url);
    }
    setRequestedAuthMode(mode);
  }, []);

  const closeAuth = useCallback(() => {
    setRequestedAuthMode(null);
    clearAuthQueryParam();
  }, []);

  useEffect(() => {
    let cancelled = false;

    async function bootstrap() {
      setBooting(true);
      setBootError(null);
      try {
        const status = await getAuthStatus();
        if (cancelled) return;

        setAuthRequired(status.auth_required);
        setSetupRequired(status.setup_required);

        // A CSRF cookie means a refresh cookie was issued previously; try to
        // restore the session. Never call refresh when no session ever existed.
        if (!status.setup_required && readCookie(CSRF_COOKIE)) {
          try {
            const restored = await refreshSession();
            if (!cancelled) applySession(restored);
          } catch {
            clearAuthTokens();
          }
        }

        if (!cancelled) setBooting(false);
      } catch (error) {
        if (cancelled) return;
        setBootError(
          error instanceof Error
            ? error.message
            : 'Unable to reach the PONDO server.',
        );
        setBooting(false);
      }
    }

    bootstrap();
    return () => {
      cancelled = true;
    };
  }, [bootNonce, applySession]);

  // The API client emits this when a token refresh fails mid-session.
  useEffect(() => {
    const handleExpired = () => setSession(null);
    window.addEventListener(AUTH_EXPIRED_EVENT, handleExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, handleExpired);
  }, []);

  const retryBootstrap = useCallback(() => setBootNonce((n) => n + 1), []);

  const login = useCallback(
    async (email: string, password: string) => {
      const next = await loginRequest(email, password);
      applySession(next);
      setSetupRequired(false);
      setBootError(null);
    },
    [applySession],
  );

  const setup = useCallback(
    async (payload: SetupPayload) => {
      const next = await setupRequest(payload);
      applySession(next);
      setSetupRequired(false);
      setBootError(null);
    },
    [applySession],
  );

  const signup = useCallback(
    async (payload: SignupPayload) => signupRequest(payload),
    [],
  );

  const verifyEmail = useCallback(
    async (email: string, code: string) => {
      const next = await verifyEmailRequest(email, code);
      applySession(next);
      setSetupRequired(false);
      setBootError(null);
    },
    [applySession],
  );

  const resendVerification = useCallback(
    async (email: string, purpose: VerificationPurpose) =>
      resendVerificationRequest(email, purpose),
    [],
  );

  const acceptInvitation = useCallback(
    async (payload: AcceptInvitationPayload) => {
      const next = await acceptInvitationRequest(payload);
      applySession(next);
      setSetupRequired(false);
      setBootError(null);
    },
    [applySession],
  );

  const logout = useCallback(async () => {
    try {
      await logoutRequest();
    } finally {
      clearAuthTokens();
      setSession(null);
    }
  }, []);

  const hasPermission = useCallback(
    (permission: string) => {
      if (!session) {
        // Demo mode (auth disabled) has no session; the API remains the source
        // of truth for what is allowed.
        return !authRequired;
      }
      return session.permissions.includes(permission);
    },
    [session, authRequired],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      booting,
      bootError,
      retryBootstrap,
      authRequired,
      setupRequired,
      isAuthenticated: session !== null,
      requestedAuthMode,
      openAuth,
      closeAuth,
      user: session?.user ?? null,
      workspace: session?.workspace ?? null,
      role: session?.role ?? null,
      permissions: session?.permissions ?? [],
      memberships: session?.memberships ?? [],
      login,
      setup,
      signup,
      verifyEmail,
      resendVerification,
      acceptInvitation,
      logout,
      hasPermission,
    }),
    [
      booting,
      bootError,
      retryBootstrap,
      authRequired,
      setupRequired,
      session,
      requestedAuthMode,
      openAuth,
      closeAuth,
      login,
      setup,
      signup,
      verifyEmail,
      resendVerification,
      acceptInvitation,
      logout,
      hasPermission,
    ],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error('useAuth must be used inside <AuthProvider>.');
  }
  return context;
}
