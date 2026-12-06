import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Bot,
  ChevronRight,
  Loader2,
  Paperclip,
  Plug,
  Plus,
  Sparkles,
} from 'lucide-react';
import type { View } from './Sidebar';
import { listAgents } from '../../services/agents';

interface ComposerActionsProps {
  onNavigate: (view: View) => void;
  /** Disabled while the conversation is streaming a reply. */
  disabled?: boolean;
  /** Round icon for chat, labelled pill for the home composer. */
  variant?: 'icon' | 'pill';
}

interface MenuEntry {
  key: string;
  label: string;
  description: string;
  icon: typeof Sparkles;
  available: boolean;
  onSelect?: () => void;
}

/**
 * Composer action menu: Build Agent / Attach Files / Connectors / Existing Agent.
 *
 * Only destinations that exist are actionable. Uploads and connectors have no
 * backend yet, so they are shown as disabled with an honest reason rather than
 * pretending to work.
 */
export default function ComposerActions({
  onNavigate,
  disabled = false,
  variant = 'icon',
}: ComposerActionsProps) {
  const [open, setOpen] = useState(false);
  const [agentsLoading, setAgentsLoading] = useState(false);
  const [agentCount, setAgentCount] = useState<number | null>(null);
  const [agentsError, setAgentsError] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  // Load the real agent count the first time the menu opens. Re-running the
  // effect (e.g. React StrictMode) starts a fresh request instead of bailing
  // out on the loading flag, which could otherwise stick forever.
  useEffect(() => {
    if (!open || agentCount !== null) return;
    let active = true;
    setAgentsLoading(true);
    listAgents()
      .then((agents) => {
        if (active) setAgentCount(agents.length);
      })
      .catch(() => {
        if (active) setAgentsError(true);
      })
      .finally(() => {
        if (active) setAgentsLoading(false);
      });
    return () => {
      active = false;
    };
  }, [open, agentCount]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: MouseEvent) => {
      if (!containerRef.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const close = () => setOpen(false);

  const existingAgentDescription = agentsLoading
    ? 'Checking your agents…'
    : agentsError
      ? 'Could not load agents'
      : agentCount === 0
        ? 'No agents yet — build your first'
        : agentCount === null
          ? 'Open AI Agents'
          : `${agentCount} agent${agentCount === 1 ? '' : 's'} in this workspace`;

  const entries: MenuEntry[] = [
    {
      key: 'build-agent',
      label: 'Build an agent',
      description: 'Create an AI agent for your business',
      icon: Sparkles,
      available: true,
      onSelect: () => {
        close();
        onNavigate('agents');
      },
    },
    {
      key: 'attach',
      label: 'Attach files',
      description: 'Not available yet — secure uploads come later',
      icon: Paperclip,
      available: false,
    },
    {
      key: 'connectors',
      label: 'Connectors',
      description: 'See integration readiness and setup requirements',
      icon: Plug,
      available: true,
      onSelect: () => {
        close();
        onNavigate('connectors');
      },
    },
    {
      key: 'existing-agent',
      label: 'Existing agent',
      description: existingAgentDescription,
      icon: Bot,
      available: true,
      onSelect: () => {
        close();
        onNavigate('agents');
      },
    },
  ];

  return (
    <div ref={containerRef} className="relative shrink-0">
      <button
        type="button"
        onClick={() => setOpen((value) => !value)}
        disabled={disabled}
        aria-label={variant === 'pill' ? 'Composer tools' : 'Composer actions'}
        aria-haspopup="menu"
        aria-expanded={open}
        className={
          variant === 'pill'
            ? `inline-flex items-center gap-1.5 sm:gap-2 rounded-full border px-3 py-2 sm:px-4 sm:py-2.5 text-xs sm:text-sm font-medium transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                open
                  ? 'border-brand-400 bg-brand-50 text-ivory'
                  : 'border-bronze bg-canvas-overlay text-ivory hover:bg-canvas-raised'
              }`
            : `p-2.5 rounded-full transition-colors disabled:opacity-40 disabled:cursor-not-allowed ${
                open
                  ? 'text-ivory bg-canvas-raised'
                  : 'text-ivory-faint hover:text-ivory hover:bg-canvas-raised'
              }`
        }
      >
        {variant === 'pill' ? (
          <>
            <Paperclip className="w-4 h-4" />
            <span>Attach &amp; tools</span>
            <ChevronRight
              className={`w-3.5 h-3.5 text-ivory-faint transition-transform duration-150 ${
                open ? 'rotate-90' : ''
              }`}
            />
          </>
        ) : (
          <Plus
            className={`w-5 h-5 transition-transform duration-150 ${open ? 'rotate-45' : ''}`}
          />
        )}
      </button>

      <AnimatePresence>
        {open && (
          <motion.div
            role="menu"
            aria-label="Composer actions"
            initial={{ opacity: 0, y: 6, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 6, scale: 0.98 }}
            transition={{ duration: 0.13, ease: 'easeOut' }}
            className={`absolute left-0 w-[300px] max-w-[calc(100vw-2rem)] rounded-2xl border border-bronze bg-canvas-soft shadow-card overflow-hidden z-40 ${
              variant === 'pill' ? 'top-full mt-2' : 'bottom-full mb-2'
            }`}
          >
            <div className="px-3 pt-2.5 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-ivory-faint">
              Add to this conversation
            </div>
            <ul className="pb-1.5">
              {entries.map((entry) => {
                const Icon = entry.icon;
                return (
                  <li key={entry.key}>
                    <button
                      type="button"
                      role="menuitem"
                      disabled={!entry.available}
                      title={entry.available ? undefined : entry.description}
                      onClick={entry.onSelect}
                      className={`w-full flex items-start gap-3 px-3 py-2.5 text-left transition-colors ${
                        entry.available
                          ? 'hover:bg-canvas-raised focus-visible:bg-canvas-raised focus-visible:outline-none'
                          : 'opacity-45 cursor-not-allowed'
                      }`}
                    >
                      <span className="mt-0.5 w-7 h-7 rounded-lg bg-canvas-raised border border-bronze-faint flex items-center justify-center shrink-0">
                        <Icon className="w-3.5 h-3.5 text-brand-400" />
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="block text-sm font-medium text-ivory">
                          {entry.label}
                        </span>
                        <span className="block text-[11px] leading-snug text-ivory-faint mt-0.5">
                          {entry.description}
                        </span>
                      </span>
                      {entry.available && (
                        <ChevronRight className="w-3.5 h-3.5 text-ivory-faint mt-2 shrink-0" />
                      )}
                      {entry.key === 'existing-agent' && agentsLoading && (
                        <Loader2 className="w-3.5 h-3.5 text-ivory-faint mt-2 shrink-0 animate-spin" />
                      )}
                    </button>
                  </li>
                );
              })}
            </ul>
            <div className="border-t border-bronze-faint px-3 py-2 text-[10px] leading-relaxed text-ivory-faint">
              Unavailable actions stay disabled until their backend exists.
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
