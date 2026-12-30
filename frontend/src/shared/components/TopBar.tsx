import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Menu,
  ChevronRight,
  ChevronDown,
  Route,
  LogIn,
  LogOut,
  UserPlus,
  Loader2,
  Search,
  CornerDownLeft,
  ShieldAlert,
  ShieldCheck,
  OctagonX,
} from 'lucide-react';
import { useActionMenu } from '../hooks/useActionMenu';
import SimulatedBanner from './SimulatedBanner';
import AuthModeSwitch from '../../features/auth/AuthModeSwitch';
import { api } from '../../services/api';
import type { KillSwitchStatus } from '../../services/types';
import {
  CURRENT_USER,
  TENANT,
  formatRole,
  initialsFromName,
} from '../constants';
import { useAuth } from '../../features/auth/AuthProvider';
import type { View } from './Sidebar';

interface TopBarProps {
  activeView: View;
  onOpenMobileNav: () => void;
  onNavigate: (view: View) => void;
}

interface SearchTarget {
  view: View;
  label: string;
  description: string;
}

/**
 * Client-side jump list. This searches the destinations that actually exist —
 * it does not pretend to search workspace data.
 */
import { advanced } from '../../studio';
const ALL_TARGETS: SearchTarget[] = [
  { view: 'home', label: 'Home', description: 'Composer and quick actions' },
  { view: 'chat', label: 'PONDO Chat', description: 'Messages and conversation history' },
  { view: 'whatsapp-inbox', label: 'WhatsApp Inbox', description: 'Customer conversations and deals' },
  { view: 'analytics', label: 'Analytics', description: 'Pipeline and performance' },
  { view: 'leads', label: 'Leads', description: 'Buyer pipeline' },
  { view: 'agents', label: 'AI Agents', description: 'Build and manage agents' },
  { view: 'connectors', label: 'Connectors', description: 'WhatsApp and integrations' },
  { view: 'automations', label: 'Automations', description: 'Workflow engine' },
  { view: 'settings', label: 'Settings', description: 'Account and workspace' },
  { view: 'vision', label: 'Product Roadmap', description: 'Architecture blueprint' },
];

const SEARCH_TARGETS = ALL_TARGETS.filter(t=>advanced || ['whatsapp-inbox','analytics','leads','settings'].includes(t.view));
export default function TopBar({ activeView, onOpenMobileNav, onNavigate }: TopBarProps) {
  const account = useActionMenu();
  const { open: menuOpen, setOpen: setMenuOpen } = account;
  const killTrigger = useRef<HTMLButtonElement>(null);
  const [signingOut, setSigningOut] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const [killSwitch, setKillSwitch] = useState<KillSwitchStatus | null>(null);
  const [confirmKillOpen, setConfirmKillOpen] = useState(false);
  const [killBusy, setKillBusy] = useState(false);
  const [killSummaryToast, setKillSummaryToast] = useState<{ error?: boolean; text: string } | null>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const { user, workspace, role, logout, openAuth } = useAuth();

  const displayName = user?.name ?? CURRENT_USER.name;
  const displayRole = user ? formatRole(role) : CURRENT_USER.role;
  const initials = user ? initialsFromName(user.name) : CURRENT_USER.initials;
  const workspaceName = workspace?.name ?? TENANT.name;
  const workspaceId = workspace?.id ?? TENANT.id;
  const workspaceStatus = user ? 'Active' : 'Demo mode';

  const query = searchQuery.trim().toLowerCase();
  const results = query
    ? SEARCH_TARGETS.filter((target) =>
        `${target.label} ${target.description}`.toLowerCase().includes(query),
      )
    : SEARCH_TARGETS;

  const closeSearch = () => {
    setSearchOpen(false);
    setSearchQuery('');
    setActiveIndex(0);
  };

  const goTo = (view: View) => {
    closeSearch();
    searchInputRef.current?.blur();
    onNavigate(view);
  };

  useEffect(() => {
    const syncKill = () => {
      api.getKillSwitchStatus().then(setKillSwitch).catch(() => {});
    };
    syncKill();
    const onChanged = (e: Event) => {
      const detail = (e as CustomEvent<KillSwitchStatus>).detail;
      if (detail) setKillSwitch(detail);
      else syncKill();
    };
    window.addEventListener('pondo-kill-switch-changed', onChanged);
    return () => window.removeEventListener('pondo-kill-switch-changed', onChanged);
  }, []);

  const handleActivateKillSwitch = async () => {
    setKillBusy(true);
    try {
      const res = await api.activateKillSwitch();
      setKillSwitch(res);
      setConfirmKillOpen(false);
      window.dispatchEvent(new CustomEvent('pondo-kill-switch-changed', { detail: res }));
      setKillSummaryToast({
        text: `AI Kill Switch ON — halted ${res.agents_killed ?? 0} agents, ${res.tasks_killed ?? 0} tasks, ${res.deals_paused ?? 0} deals.`,
      });
      setTimeout(() => setKillSummaryToast(null), 5000);
    } catch (err) {
      setKillSummaryToast({
        error: true,
        text: err instanceof Error ? err.message : 'Failed to activate AI Kill Switch — agents may still be active.',
      });
      setTimeout(() => setKillSummaryToast(null), 6000);
    } finally {
      setKillBusy(false);
    }
  };

  const handleDeactivateKillSwitch = async () => {
    setKillBusy(true);
    try {
      const res = await api.deactivateKillSwitch();
      setKillSwitch(res);
      window.dispatchEvent(new CustomEvent('pondo-kill-switch-changed', { detail: res }));
      setKillSummaryToast({ text: 'AI Kill Switch OFF — workspace ready for new tasks.' });
      setTimeout(() => setKillSummaryToast(null), 3500);
    } catch (err) {
      setKillSummaryToast({
        error: true,
        text: err instanceof Error ? err.message : 'Failed to deactivate AI Kill Switch.',
      });
      setTimeout(() => setKillSummaryToast(null), 5000);
    } finally {
      setKillBusy(false);
    }
  };

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (!searchInputRef.current?.offsetWidth || document.querySelector('dialog[open]')) return;
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
        setSearchOpen(true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    if (!searchOpen) return;
    document.getElementById('page-option-' + activeIndex)?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex, searchOpen, query]);

  const handleSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setSearchOpen(true);
      setActiveIndex((index) => searchOpen && results.length ? Math.min(index + 1, results.length - 1) : 0);
      return;
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      setSearchOpen(true);
      setActiveIndex((index) => Math.max(index - 1, 0));
      return;
    }
    if (event.key === 'Enter' && searchOpen) {
      const target = results[activeIndex] ?? results[0];
      if (!target) return;
      event.preventDefault();
      goTo(target.view);
      return;
    }
    if (event.key === 'Escape') {
      event.preventDefault();
      closeSearch();
    }
  };

  const handleSignOut = async () => {
    if (signingOut) return;
    setSigningOut(true);
    try {
      await logout();
      setMenuOpen(false);
    } finally {
      setSigningOut(false);
    }
  };

  return (
    <header className={`relative z-30 flex h-16 shrink-0 items-center gap-1 border-b border-bronze bg-canvas-soft px-3 min-[400px]:gap-2 min-[400px]:px-4 sm:gap-4 sm:px-6 xl:px-10 ${
      user ? '' : 'max-[359px]:grid max-[359px]:h-auto max-[359px]:grid-cols-[auto_1fr] max-[359px]:gap-y-0 max-[359px]:py-1'
    }`}>
      {/* Mobile: hamburger */}
      <button
        onClick={onOpenMobileNav}
        aria-label="Open navigation"
        className="lg:hidden min-w-[44px] min-h-[44px] flex items-center justify-center p-2 -ml-2 rounded-xl text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
      >
        <Menu className="w-5 h-5" />
      </button>

      <div className={`mr-auto flex min-w-0 items-center gap-2 text-sm ${user ? '' : 'max-[359px]:col-span-full max-[359px]:row-start-2 max-[359px]:pb-1'}`}>
        <span className="hidden max-w-40 truncate text-ivory-muted 2xl:inline">{workspaceName}</span>
        <ChevronRight aria-hidden className="hidden h-3.5 w-3.5 shrink-0 text-ivory-faint 2xl:block" />
        <span className="truncate whitespace-nowrap font-semibold text-sm sm:text-base text-ivory">{SEARCH_TARGETS.find((target) => target.view === activeView)?.label}</span>
      </div>

      {/* Search */}
      <div className="relative hidden w-[clamp(10.75rem,18vw,22rem)] min-w-[10.75rem] xl:w-[clamp(16rem,20vw,23rem)] md:block">
        <div
          className={`page-search flex items-center gap-2 rounded-xl border bg-canvas-soft px-3 transition-colors ${
            searchOpen
              ? 'border-brand-400 shadow-pill'
              : 'border-bronze hover:border-bronze-light'
          }`}
        >
          <Search className="w-[18px] h-[18px] text-ivory-faint shrink-0" />
          <input
            ref={searchInputRef}
            type="search"
            role="combobox"
            aria-autocomplete="list"
            aria-activedescendant={searchOpen && results.length ? 'page-option-' + activeIndex : undefined}
            onBlur={closeSearch}
            onClick={() => setSearchOpen(true)}
            name="pondo_page_search"
            inputMode="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            data-lpignore="true"
            data-1p-ignore="true"
            data-bwignore="true"
            data-form-type="other"
            value={searchQuery}
            onChange={(event) => {
              setSearchQuery(event.target.value);
              setActiveIndex(0);
              setSearchOpen(true);
            }}
            onFocus={() => setSearchOpen(true)}
            onKeyDown={handleSearchKeyDown}
            placeholder="Search pages..."
            aria-label="Search pages"
            aria-expanded={searchOpen}
            aria-controls={searchOpen ? 'topbar-search-results' : undefined}
          className="flex-1 min-w-0 rounded-lg bg-transparent text-sm text-ivory placeholder:text-ivory-muted focus:outline-none"
          />
          <kbd className="hidden xl:inline-flex items-center rounded-lg border border-bronze bg-canvas-raised px-2 py-1 text-xs font-semibold text-ivory-muted">
            Ctrl + K
          </kbd>
        </div>

        <AnimatePresence>
          {searchOpen && (
            <motion.div
              initial={{ opacity: 0, y: -4, scale: 0.99 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -4, scale: 0.99 }}
              transition={{ duration: 0.16, ease: 'easeOut' }}
              className="absolute right-0 top-full mt-2 z-50 w-full min-w-64 overflow-hidden rounded-2xl border border-bronze bg-canvas-overlay shadow-card"
            >
              <div className="px-4 pt-3 pb-1.5 text-xs font-semibold uppercase tracking-wider text-ivory-muted">
                {query ? 'Matching pages' : 'Jump to'}
              </div>
              <ul
                id="topbar-search-results"
                role="listbox"
                aria-label="Pages"
                onMouseDown={(event) => event.preventDefault()}
                className="max-h-[calc(100dvh-8rem)] overflow-y-auto pb-1.5"
              >
                {results.map((target, index) => (
                  <li
                    key={target.view}
                    role="option"
                    id={'page-option-' + index}
                    aria-selected={index === activeIndex}
                    onMouseMove={() => setActiveIndex(index)}
                    onClick={() => goTo(target.view)}
                    className={`flex min-h-11 cursor-pointer items-center gap-3 px-3 py-2.5 text-left ${
                      index === activeIndex ? 'bg-canvas-raised' : ''
                    }`}
                  >
                    <span className="w-8 h-8 rounded-lg bg-brand-100 border border-brand-200 flex items-center justify-center shrink-0">
                      <Route className="w-3.5 h-3.5 text-brand-700" />
                    </span>
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm font-medium text-ivory">
                        {target.label}
                      </span>
                      <span className="block text-xs text-ivory-muted truncate">
                        {target.description}
                      </span>
                    </span>
                    {index === activeIndex && (
                      <CornerDownLeft className="w-3.5 h-3.5 text-ivory-muted shrink-0" />
                    )}
                  </li>
                ))}
              </ul>
              {results.length === 0 && (
                <p role="status" className="px-4 py-5 text-center text-sm text-ivory-muted">
                  No pages match &ldquo;{searchQuery.trim()}&rdquo;
                </p>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Right cluster */}
      <div className="col-start-2 row-start-1 flex shrink-0 items-center justify-end gap-1 whitespace-nowrap min-[400px]:gap-1.5 sm:gap-2.5">
        {/* Global Emergency AI Kill Switch */}
        <div
          className="sm:relative"
          onBlur={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget)) setConfirmKillOpen(false);
          }}
          onKeyDown={(event) => {
            if (event.key === 'Escape' && confirmKillOpen) {
              setConfirmKillOpen(false);
              killTrigger.current?.focus();
            }
          }}
        >
          {killSwitch?.active ? (
            <motion.button
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.97 }}
              type="button"
              disabled={killBusy}
              onClick={() => void handleDeactivateKillSwitch()}
              title="AI Kill Switch is ACTIVE (all AI agents & tasks stopped). Click to deactivate."
              className="inline-flex items-center justify-center gap-1.5 rounded-full border border-danger-500/60 bg-danger-100/90 px-3 py-1.5 text-xs font-bold text-danger-700 shadow-sm hover:bg-danger-100 transition-colors"
            >
              <ShieldAlert className="w-3.5 h-3.5 shrink-0 animate-pulse" />
              <span className="sm:hidden">Kill ON</span>
              <span className="hidden sm:inline">Kill Switch ON</span>
              <span className="text-xs underline ml-0.5">Resume</span>
            </motion.button>
          ) : (
            <motion.button
              whileHover={{ scale: 1.02 }}
              whileTap={{ scale: 0.97 }}
              type="button"
              ref={killTrigger}
              aria-expanded={confirmKillOpen}
              aria-haspopup="dialog"
              aria-label="Emergency AI Kill Switch"
              onClick={() => setConfirmKillOpen((o) => !o)}
              title="Emergency AI Kill Switch — stop EVERY AI agent & task immediately"
              className="inline-flex items-center justify-center gap-1 rounded-full border border-danger-500/35 bg-canvas-overlay px-2.5 sm:px-3 py-1.5 text-xs font-semibold text-danger-700 hover:bg-danger-100/40 hover:border-danger-500/60 transition-colors"
            >
              <OctagonX className="w-3.5 h-3.5 shrink-0" />
              <span className="sm:hidden">Kill</span>
              <span className="hidden sm:inline">Kill AI</span>
            </motion.button>
          )}

          <AnimatePresence>
            {confirmKillOpen && !killSwitch?.active && (
              <>
                <button
                  type="button"
                  aria-label="Cancel kill switch confirmation"
                  tabIndex={-1}
                  className="fixed inset-0 z-40 cursor-default"
                  onClick={() => setConfirmKillOpen(false)}
                />
                <motion.div
                  initial={{ opacity: 0, y: -6, scale: 0.97 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: -6, scale: 0.97 }}
                  transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
                  role="dialog"
                  aria-labelledby="stop-ai-title"
                  aria-describedby="stop-ai-description"
                  className="absolute right-3 top-full z-50 mt-2 max-h-[calc(100dvh-6rem)] w-72 overflow-y-auto max-w-[calc(100vw-1.5rem)] space-y-3 whitespace-normal rounded-2xl border border-danger-500/40 bg-canvas-overlay p-4 shadow-card sm:right-0"
                >
                  <div className="flex items-start gap-2.5">
                    <OctagonX className="w-5 h-5 text-danger-700 shrink-0 mt-0.5" />
                    <div>
                      <h3 id="stop-ai-title" className="text-sm font-bold text-ivory">
                        Activate Emergency AI Kill Switch?
                      </h3>
                      <p id="stop-ai-description" className="text-xs text-ivory-muted mt-1 leading-relaxed">
                        Stops every AI agent, cancels all scheduled follow-ups &amp; self-reminders, pauses active deals, and blocks all auto-replies across every condition.
                      </p>
                    </div>
                  </div>
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      autoFocus
                      onClick={() => {
                        setConfirmKillOpen(false);
                        killTrigger.current?.focus();
                      }}
                      className="rounded-lg border border-bronze px-3 py-1.5 text-xs font-medium text-ivory hover:bg-canvas-raised"
                    >
                      Cancel
                    </button>
                    <button
                      type="button"
                      disabled={killBusy}
                      onClick={() => void handleActivateKillSwitch()}
                      className="rounded-lg bg-danger-700 px-3 py-1.5 text-xs font-bold text-white hover:opacity-90 disabled:opacity-50"
                    >
                      {killBusy ? 'Stopping All…' : 'Kill All AI & Tasks'}
                    </button>
                  </div>
                </motion.div>
              </>
            )}
          </AnimatePresence>
        </div>

        {/* Demo-mode disclosure */}
        <span className="hidden xl:block">
          <SimulatedBanner />
        </span>

        <span aria-hidden className="hidden sm:block h-8 w-px bg-bronze" />

        {!user && (
          <AuthModeSwitch compact onChoose={openAuth} />
        )}

        {/* Account menu */}
        <div ref={account.container} onKeyDown={account.onKeyDown} className="relative">
          <button
            ref={account.trigger}
            onClick={account.toggle}
            aria-haspopup="menu"
            aria-expanded={menuOpen}
            aria-label={`Account menu for ${displayName}`}
            title={displayName}
            className="flex items-center gap-1.5 p-1 pr-1.5 rounded-full hover:bg-canvas-raised transition-colors"
          >
            <span className="w-9 h-9 rounded-full bg-gradient-to-br from-[#F7E6CC] to-[#EFC894] border border-bronze text-ink flex items-center justify-center text-xs font-bold">
              {initials}
            </span>
            <ChevronDown
              className={`hidden h-4 w-4 text-ivory-faint transition-transform min-[400px]:block ${
                menuOpen ? 'rotate-180' : ''
              }`}
            />
          </button>

          <AnimatePresence>
            {menuOpen && (
                <motion.div
                  initial={{ opacity: 0, y: -6, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: -6, scale: 0.98 }}
                  transition={{ duration: 0.15, ease: 'easeOut' }}
                  role="menu"
                  aria-label="Account"
                  className="absolute right-0 top-full mt-2 z-50 max-h-[calc(100dvh-5rem)] w-64 overflow-y-auto rounded-2xl border border-bronze bg-canvas-overlay shadow-card"
                >
                  <div className="px-4 py-3.5 border-b border-bronze-faint">
                    <div className="text-sm font-semibold text-ivory">
                      {displayName}
                    </div>
                    <div className="text-xs text-ivory-muted mt-0.5 truncate">
                      {user?.email ?? 'Demo workspace'}
                    </div>
                    <span className="inline-flex mt-2 rounded-full bg-brand-100 px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wider text-brand-800">
                      {displayRole}
                    </span>
                  </div>
                  <div className="px-4 py-3 border-b border-bronze-faint">
                    <div className="text-xs font-medium text-ivory-muted">Workspace</div>
                    <div className="flex items-center gap-2 mt-1">
                      <span className="text-sm font-medium text-ivory truncate">
                        {workspaceName}
                      </span>
                      <span className="inline-flex items-center gap-1 text-xs text-success-700 font-semibold shrink-0">
                        <span className="w-1.5 h-1.5 rounded-full bg-success-600" />
                        {workspaceStatus}
                      </span>
                    </div>
                    <div className="text-xs text-ivory-muted mt-0.5 truncate">
                      Workspace {workspaceId}
                    </div>
                  </div>
{advanced && (                  <button
                    role="menuitem"
                    tabIndex={-1}
                    onClick={() => {
                      setMenuOpen(false);
                      onNavigate('vision');
                    }}
                    className="w-full flex items-center gap-2.5 px-4 py-3 text-sm text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors text-left"
                  >
                    <Route className="w-4 h-4 text-ivory-muted" />
                    Product Roadmap
                  </button>)}
                  {!user && (
                    <>
                      <button
                        role="menuitem"
                        tabIndex={-1}
                        onClick={() => {
                          setMenuOpen(false);
                          openAuth('signin');
                        }}
                        className="w-full flex items-center gap-2.5 px-4 py-3 text-sm font-medium text-brand-800 hover:text-ivory hover:bg-canvas-raised border-t border-bronze-faint transition-colors text-left"
                      >
                        <LogIn className="w-4 h-4 text-brand-700" />
                        Sign in
                      </button>
                      <button
                        role="menuitem"
                        tabIndex={-1}
                        onClick={() => {
                          setMenuOpen(false);
                          openAuth('signup');
                        }}
                        className="w-full flex items-center gap-2.5 px-4 py-3 text-sm font-medium text-ivory hover:bg-canvas-raised border-t border-bronze-faint transition-colors text-left"
                      >
                        <UserPlus className="w-4 h-4 text-brand-700" />
                        Sign up
                      </button>
                    </>
                  )}
                  {user && (
                    <button
                      role="menuitem"
                      tabIndex={-1}
                      onClick={handleSignOut}
                      disabled={signingOut}
                      className="w-full flex items-center gap-2.5 px-4 py-3 text-sm font-medium text-danger-700 hover:bg-danger-100/70 border-t border-bronze-faint transition-colors text-left disabled:opacity-60"
                    >
                      {signingOut ? (
                        <Loader2 className="w-4 h-4 animate-spin" />
                      ) : (
                        <LogOut className="w-4 h-4" />
                      )}
                      {signingOut ? 'Signing out…' : 'Sign out'}
                    </button>
                  )}
                </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      {/* Global Kill Switch Feedback Toast */}
      <div className="pointer-events-none fixed inset-x-0 top-20 z-50 flex justify-center px-4">
        <AnimatePresence>
          {killSummaryToast && (
            <motion.div
              role={killSummaryToast.error ? 'alert' : 'status'}
              initial={{ opacity: 0, y: -12, scale: 0.97 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -10, scale: 0.97 }}
              transition={{ duration: 0.18 }}
              className={`pointer-events-auto max-w-md rounded-xl border px-4 py-2.5 shadow-card flex items-center gap-2 text-xs font-semibold ${
                killSummaryToast.error
                  ? 'border-danger-600/45 bg-danger-100 text-danger-700'
                  : 'border-danger-500/40 bg-canvas-overlay text-ivory'
              }`}
            >
              {killSummaryToast.error || killSwitch?.active ? (
                <ShieldAlert className="w-4 h-4 text-danger-700 shrink-0" />
              ) : (
                <ShieldCheck className="w-4 h-4 text-success-700 shrink-0" />
              )}
              <span>{killSummaryToast.text}</span>
            </motion.div>
          )}
        </AnimatePresence>
      </div>
    </header>
  );
}
