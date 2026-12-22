import type { RequestedAuthMode } from './AuthProvider';

interface AuthModeSwitchProps {
  active?: RequestedAuthMode;
  onChoose: (mode: RequestedAuthMode) => void;
  compact?: boolean;
  disabled?: boolean;
}

export default function AuthModeSwitch({ active, onChoose, compact, disabled }: AuthModeSwitchProps) {
  if (compact && !active) {
    return (
      <div role="group" aria-label="Account access" className="inline-flex shrink-0 items-center gap-1.5">
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChoose('signin')}
          className="rounded-xl border border-bronze bg-canvas-overlay px-3 text-xs font-semibold text-ivory hover:border-brand-500/60 hover:bg-canvas-raised transition-colors disabled:cursor-wait"
        >
          Sign in
        </button>
        <button
          type="button"
          disabled={disabled}
          onClick={() => onChoose('signup')}
          className="hidden sm:inline-flex items-center rounded-xl bg-brand-500 px-3 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors disabled:cursor-wait"
        >
          Sign up
        </button>
      </div>
    );
  }

  return (
    <div
      role={active ? 'tablist' : 'group'}
      aria-label="Account access"
      className={`grid shrink-0 grid-cols-2 gap-1 rounded-xl border border-bronze bg-canvas-raised ${compact ? 'p-0.5' : 'p-1'}`}
    >
      {(['signin', 'signup'] as const).map((mode) => (
        <button
          key={mode}
          type="button"
          role={active ? 'tab' : undefined}
          id={active ? `auth-tab-${mode}` : undefined}
          aria-selected={active ? active === mode : undefined}
          aria-controls={active === mode ? 'auth-panel' : undefined}
          tabIndex={active && active !== mode ? -1 : 0}
          disabled={disabled}
          onClick={() => onChoose(mode)}
          onKeyDown={(event) => {
            if (!active || !['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
            event.preventDefault();
            const next = event.key === 'Home' ? 'signin' : event.key === 'End' ? 'signup' : mode === 'signin' ? 'signup' : 'signin';
            onChoose(next);
            document.getElementById(`auth-tab-${next}`)?.focus();
          }}
          className={`rounded-lg font-semibold transition-colors disabled:cursor-wait ${
            compact ? 'px-1.5 text-xs sm:px-2.5' : 'px-3 text-sm'
          } ${active === mode ? 'bg-brand-500 text-ink shadow-pill' : 'text-ivory-muted hover:bg-canvas-soft hover:text-ivory'}`}
        >
          {mode === 'signin' ? 'Sign in' : 'Sign up'}
        </button>
      ))}
    </div>
  );
}
