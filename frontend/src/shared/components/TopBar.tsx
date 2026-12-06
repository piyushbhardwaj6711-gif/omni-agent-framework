import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'framer-motion';
import {
  Menu,
  Bell,
  ChevronDown,
  Route,
  LogOut,
  Loader2,
  Search,
  CornerDownLeft,
} from 'lucide-react';
import SimulatedBanner from './SimulatedBanner';
import {
  CURRENT_USER,
  TENANT,
  formatRole,
  initialsFromName,
} from '../constants';
import { useAuth } from '../../features/auth/AuthProvider';
import type { View } from './Sidebar';

interface TopBarProps {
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
const SEARCH_TARGETS: SearchTarget[] = [
  { view: 'home', label: 'Home', description: 'Composer and quick actions' },
  { view: 'analytics', label: 'Analytics', description: 'Pipeline and performance' },
  { view: 'leads', label: 'Leads', description: 'Buyer pipeline' },
  { view: 'agents', label: 'AI Agents', description: 'Build and manage agents' },
  { view: 'connectors', label: 'Connectors', description: 'WhatsApp and integrations' },
  { view: 'automations', label: 'Automations', description: 'Workflow engine' },
  { view: 'templates', label: 'Templates', description: 'Playbooks and presets' },
  { view: 'settings', label: 'Settings', description: 'Account and workspace' },
  { view: 'vision', label: 'Product Roadmap', description: 'Architecture blueprint' },
];

export default function TopBar({ onOpenMobileNav, onNavigate }: TopBarProps) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(0);
  const searchRef = useRef<HTMLDivElement>(null);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const { user, workspace, role, logout } = useAuth();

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
    const onKeyDown = (event: KeyboardEvent) => {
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
    const onPointerDown = (event: MouseEvent) => {
      if (!searchRef.current?.contains(event.target as Node)) {
        setSearchOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => document.removeEventListener('mousedown', onPointerDown);
  }, [searchOpen]);

  const handleSearchKeyDown = (event: React.KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setSearchOpen(true);
      setActiveIndex((index) => Math.min(index + 1, results.length - 1));
      return;
    }
    if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((index) => Math.max(index - 1, 0));
      return;
    }
    if (event.key === 'Enter') {
      const target = results[activeIndex] ?? results[0];
      if (!target) return;
      event.preventDefault();
      goTo(target.view);
      return;
    }
    if (event.key === 'Escape') {
      setSearchOpen(false);
      searchInputRef.current?.blur();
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
    <div className="relative z-30 flex items-center gap-3 h-16 sm:h-20 px-4 sm:px-8 lg:px-10">
      {/* Mobile: hamburger */}
      <button
        onClick={onOpenMobileNav}
        aria-label="Open navigation"
        className="lg:hidden min-w-[44px] min-h-[44px] flex items-center justify-center p-2 -ml-2 rounded-xl text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
      >
        <Menu className="w-5 h-5" />
      </button>

      {/* Left spacer keeps the search centred on desktop */}
      <div className="hidden lg:block flex-1" />

      {/* Search */}
      <div ref={searchRef} className="relative hidden md:block w-full max-w-[720px]">
        <div
          className={`flex items-center gap-2.5 rounded-full border bg-canvas-overlay px-4 py-2.5 transition-colors ${
            searchOpen
              ? 'border-brand-400 shadow-pill'
              : 'border-bronze hover:border-bronze-light'
          }`}
        >
          <Search className="w-[18px] h-[18px] text-ivory-faint shrink-0" />
          <input
            ref={searchInputRef}
            type="text"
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
            aria-controls="topbar-search-results"
            className="flex-1 min-w-0 bg-transparent text-sm text-ivory placeholder-ivory-faint focus:outline-none"
          />
          <kbd className="hidden sm:inline-flex items-center rounded-lg border border-bronze bg-canvas-raised px-2 py-1 text-[10px] font-semibold text-ivory-faint">
            Ctrl + K
          </kbd>
        </div>

        <AnimatePresence>
          {searchOpen && (
            <motion.div
              id="topbar-search-results"
              initial={{ opacity: 0, y: -4, scale: 0.99 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -4, scale: 0.99 }}
              transition={{ duration: 0.13, ease: 'easeOut' }}
              className="absolute left-0 right-0 top-full mt-2 z-50 overflow-hidden rounded-2xl border border-bronze bg-canvas-overlay shadow-card"
            >
              <div className="px-4 pt-3 pb-1.5 text-[10px] font-semibold uppercase tracking-wider text-ivory-faint">
                {query ? 'Matching pages' : 'Jump to'}
              </div>
              {results.length === 0 ? (
                <p className="px-4 py-6 text-center text-sm text-ivory-muted">
                  No pages match &ldquo;{searchQuery.trim()}&rdquo;
                </p>
              ) : (
                <ul className="pb-1.5">
                  {results.map((target, index) => (
                    <li key={target.view}>
                      <button
                        type="button"
                        onMouseEnter={() => setActiveIndex(index)}
                        onClick={() => goTo(target.view)}
                        className={`w-full flex items-center gap-3 px-3 py-2.5 text-left transition-colors ${
                          index === activeIndex ? 'bg-canvas-raised' : ''
                        }`}
                      >
                        <span className="w-8 h-8 rounded-lg bg-brand-100/70 border border-brand-200/60 flex items-center justify-center shrink-0">
                          <Route className="w-3.5 h-3.5 text-brand-600" />
                        </span>
                        <span className="min-w-0 flex-1">
                          <span className="block text-sm font-medium text-ivory">
                            {target.label}
                          </span>
                          <span className="block text-[11px] text-ivory-faint truncate">
                            {target.description}
                          </span>
                        </span>
                        {index === activeIndex && (
                          <CornerDownLeft className="w-3.5 h-3.5 text-ivory-faint shrink-0" />
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </motion.div>
          )}
        </AnimatePresence>
      </div>

      {/* Right cluster */}
      <div className="flex flex-1 items-center justify-end gap-2.5 sm:gap-3">
        {/* Demo-mode disclosure */}
        <span className="hidden xl:block">
          <SimulatedBanner />
        </span>

        {/* Notifications — no notification service exists yet; control is
            intentionally disabled rather than faked. */}
        <button
          disabled
          title="Notifications coming soon"
          aria-label="Notifications (unavailable)"
          className="relative p-2.5 rounded-full bg-canvas-overlay border border-bronze text-ivory-muted opacity-60 cursor-not-allowed"
        >
          <Bell className="w-[18px] h-[18px]" />
        </button>

        <span aria-hidden className="hidden sm:block h-8 w-px bg-bronze" />

        {/* Account menu */}
        <div className="relative">
          <button
            onClick={() => setMenuOpen((open) => !open)}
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
              className={`w-4 h-4 text-ivory-faint transition-transform ${
                menuOpen ? 'rotate-180' : ''
              }`}
            />
          </button>

          <AnimatePresence>
            {menuOpen && (
              <>
                {/* Click-away layer */}
                <button
                  aria-label="Close menu"
                  className="fixed inset-0 z-40 cursor-default"
                  onClick={() => setMenuOpen(false)}
                />
                <motion.div
                  initial={{ opacity: 0, y: -6, scale: 0.98 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: -6, scale: 0.98 }}
                  transition={{ duration: 0.15 }}
                  role="menu"
                  className="absolute right-0 top-full mt-2 z-50 w-64 bg-canvas-overlay border border-bronze rounded-2xl shadow-card overflow-hidden"
                >
                  <div className="px-4 py-3.5 border-b border-bronze-faint">
                    <div className="text-sm font-semibold text-ivory">
                      {displayName}
                    </div>
                    <div className="text-xs text-ivory-faint mt-0.5 truncate">
                      {user?.email ?? 'Demo workspace'}
                    </div>
                    <span className="inline-flex mt-2 rounded-full bg-brand-100 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-brand-700">
                      {displayRole}
                    </span>
                  </div>
                  <div className="px-4 py-3 border-b border-bronze-faint">
                    <div className="text-xs text-ivory-faint">Workspace</div>
                    <div className="flex items-center gap-2 mt-1">
                      <span className="text-sm font-medium text-ivory truncate">
                        {workspaceName}
                      </span>
                      <span className="inline-flex items-center gap-1 text-[10px] text-success-400 font-medium shrink-0">
                        <span className="w-1.5 h-1.5 rounded-full bg-success-500" />
                        {workspaceStatus}
                      </span>
                    </div>
                    <div className="text-[10px] text-ivory-faint mt-0.5 truncate">
                      Workspace {workspaceId}
                    </div>
                  </div>
                  <button
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      onNavigate('vision');
                    }}
                    className="w-full flex items-center gap-2.5 px-4 py-3 text-sm text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors text-left"
                  >
                    <Route className="w-4 h-4 text-ivory-faint" />
                    Product Roadmap
                  </button>
                  {user && (
                    <button
                      role="menuitem"
                      onClick={handleSignOut}
                      disabled={signingOut}
                      className="w-full flex items-center gap-2.5 px-4 py-3 text-sm text-danger-400 hover:text-danger-400 hover:bg-danger-100/60 border-t border-bronze-faint transition-colors text-left disabled:opacity-60"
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
              </>
            )}
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
}
