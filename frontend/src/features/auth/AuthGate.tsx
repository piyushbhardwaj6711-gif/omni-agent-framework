import type { ReactNode } from 'react';
import { RotateCcw } from 'lucide-react';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import PondoMark from '../../shared/components/PondoMark';
import { useAuth } from './AuthProvider';
import LoginView from './LoginView';
import SetupView from './SetupView';

function FullScreenStatus({
  title,
  message,
  action,
}: {
  title: string;
  message: string;
  action?: ReactNode;
}) {
  return (
    <div className="min-h-screen bg-canvas font-sans flex flex-col items-center justify-center px-6 relative overflow-hidden">
      <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
        <div className="absolute -top-48 -right-32 w-[620px] h-[620px] rounded-full bg-[radial-gradient(circle,rgba(217,162,74,0.18),transparent_65%)] blur-3xl" />
        <div className="absolute -bottom-64 -left-32 w-[620px] h-[620px] rounded-full bg-[radial-gradient(circle,rgba(234,190,140,0.14),transparent_65%)] blur-3xl" />
      </div>

      <div className="relative z-10 flex flex-col items-center text-center max-w-sm">
        <PondoMark size="lg" />
        <span className="mt-4 text-xl font-bold tracking-tight text-ivory">
          PONDO
        </span>
        <h1 className="mt-7 text-lg font-semibold text-ivory">{title}</h1>
        <p className="mt-2 text-sm text-ivory-muted leading-relaxed">{message}</p>
        {action && <div className="mt-6">{action}</div>}
      </div>
    </div>
  );
}

/**
 * Blocks the application shell until the session handshake completes.
 * - First run → setup.
 * - Auth required and signed out → login.
 * - Auth disabled (demo mode) → straight to the app.
 */
export default function AuthGate({ children }: { children: ReactNode }) {
  const {
    booting,
    bootError,
    retryBootstrap,
    setupRequired,
    authRequired,
    isAuthenticated,
    requestedAuthMode,
    closeAuth,
  } = useAuth();

  if (booting) {
    return (
      <div className="flex min-h-screen flex-col bg-canvas">
        <div className="flex h-16 items-center gap-3 border-b border-bronze bg-canvas-soft px-5">
          <PondoMark size="sm" /><span className="text-xl font-bold">PONDO</span>
        </div>
        <main className={requestedAuthMode ? 'my-auto px-4 py-10' : 'p-4 sm:p-8'}>
          <ViewSkeleton view={requestedAuthMode ? 'auth' : 'home'} />
        </main>
      </div>
    );
  }

  if (bootError) {
    return (
      <FullScreenStatus
        title="PONDO is unreachable"
        message={bootError}
        action={
          <button
            onClick={retryBootstrap}
            className="inline-flex items-center gap-2 rounded-xl bg-brand-500 px-4 py-2.5 text-sm font-semibold text-ink hover:bg-brand-hover transition-colors"
          >
            <RotateCcw className="w-4 h-4" />
            Try again
          </button>
        }
      />
    );
  }

  if (requestedAuthMode && !isAuthenticated) {
    return (
      <LoginView
        initialMode={requestedAuthMode}
        canDismiss={!authRequired || setupRequired}
        onDismiss={closeAuth}
      />
    );
  }

  if (authRequired && setupRequired) {
    return <SetupView />;
  }

  if (authRequired && !isAuthenticated) {
    return <LoginView />;
  }

  return <>{children}</>;
}

export { FullScreenStatus };
