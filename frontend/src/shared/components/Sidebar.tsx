import { motion } from 'framer-motion';
import {
  Home,
  BarChart3,
  Users,
  Sparkles,
  Plug,
  Zap,
  Settings,
  ChevronRight,
  MessageCircle,
  MessageSquareText,
  X,
  LogIn,
  UserPlus,
} from 'lucide-react';
import PondoMark from './PondoMark';
import {
  CURRENT_USER,
  formatRole,
  initialsFromName,
} from '../constants';
import { useAuth } from '../../features/auth/AuthProvider';

import { advanced } from '../../studio';
export type View =
  | 'home'
  | 'chat'
  | 'whatsapp-inbox'
  | 'analytics'
  | 'leads'
  | 'agents'
  | 'connectors'
  | 'automations'
  | 'settings'
  | 'vision';

interface SidebarProps {
  activeView: View;
  onNavigate: (view: View) => void;
  /** Rendered as an overlay drawer on small screens when true. */
  mobile?: boolean;
  onClose?: () => void;
}

interface NavItem {
  view: View;
  label: string;
  icon: typeof Home;
  badge?: string;
}

const WORKSPACE_NAV: NavItem[] = [
  { view: 'home', label: 'Home', icon: Home },
  { view: 'chat', label: 'PONDO Chat', icon: MessageSquareText },
  { view: 'whatsapp-inbox', label: 'WhatsApp Inbox', icon: MessageCircle },
  { view: 'analytics', label: 'Analytics', icon: BarChart3 },
  { view: 'leads', label: 'Leads', icon: Users },
];

const BUILDER_NAV: NavItem[] = [
  { view: 'agents', label: 'AI Agents', icon: Sparkles },
  { view: 'connectors', label: 'Connectors', icon: Plug },
  { view: 'automations', label: 'Automations', icon: Zap },
];

const SECONDARY_NAV: NavItem[] = [
  { view: 'settings', label: 'Settings', icon: Settings },
];

export default function Sidebar({
  activeView,
  onNavigate,
  mobile = false,
  onClose,
}: SidebarProps) {
  const { user, role, openAuth } = useAuth();
  const displayName = user?.name ?? CURRENT_USER.name;
  const displayRole = user ? formatRole(role) : CURRENT_USER.role;
  const initials = user ? initialsFromName(user.name) : CURRENT_USER.initials;

  const renderNavItem = ({ view, label, icon: Icon, badge }: NavItem) => {
    const isActive = activeView === view;
    return (
      <li key={view}>
        <button
          onClick={() => onNavigate(view)}
          aria-current={isActive ? 'page' : undefined}
          className={`group relative w-full flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors ${
            isActive
              ? 'bg-brand-100 text-brand-900 ring-1 ring-inset ring-brand-200'
              : 'text-ivory-muted hover:bg-canvas-raised hover:text-ivory'
          }`}
        >
          {isActive && (
            <span
              aria-hidden
              className="pointer-events-none absolute left-0 top-1/2 -translate-y-1/2"
            >
              <motion.span
                layoutId="sidebar-active-indicator"
                className="block h-6 w-[3px] rounded-r-full bg-brand-500"
                transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
              />
            </span>
          )}
          <Icon
            className={`w-[18px] h-[18px] shrink-0 transition-colors ${
              isActive
                ? 'text-brand-700'
                : 'text-ivory-muted group-hover:text-ivory'
            }`}
          />
          <span className="truncate">{label}</span>
          {badge && (
            <span className="ml-auto rounded-full bg-brand-100 px-2 py-0.5 text-xs font-semibold text-brand-800">
              {badge}
            </span>
          )}
        </button>
      </li>
    );
  };

  return (
    <div className="flex h-full w-64 max-w-[90vw] shrink-0 flex-col border-r border-bronze bg-canvas-soft">
      {/* Brand */}
      <div className="flex h-16 shrink-0 items-center gap-3 border-b border-bronze px-5">
        <button
          type="button"
          onClick={() => onNavigate('home')}
          aria-label="PONDO home"
          className="flex items-center gap-3 rounded-lg text-[22px] font-extrabold tracking-[-0.02em] text-ivory"
        >
          <PondoMark size="sm" />
          PONDO
        </button>
        {mobile && (
          <button
            onClick={onClose}
            aria-label="Close navigation"
            className="ml-auto min-w-[44px] min-h-[44px] flex items-center justify-center p-2 rounded-lg text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      <div className="flex min-h-0 flex-1 flex-col justify-between overflow-y-auto">
        <nav className="px-3 py-2.5" aria-label="Primary">
          <p id={mobile ? 'mobile-workspace' : 'desktop-workspace'} className="nav-group-title">Workspace</p>
          <ul aria-labelledby={mobile ? 'mobile-workspace' : 'desktop-workspace'} className="space-y-0.5">{WORKSPACE_NAV.filter(x=>advanced || ['whatsapp-inbox','analytics','leads'].includes(x.view)).map(renderNavItem)}</ul>
          {advanced && <><p id={mobile ? 'mobile-builder' : 'desktop-builder'} className="nav-group-title mt-3">Builder</p>
          <ul aria-labelledby={mobile ? 'mobile-builder' : 'desktop-builder'} className="space-y-0.5">{BUILDER_NAV.map(renderNavItem)}</ul></>}
          <ul className="mt-2 border-t border-bronze-faint pt-2">{SECONDARY_NAV.map(renderNavItem)}</ul>
        </nav>
      </div>

      {/* Profile block */}
      <div className="px-3.5 pb-3.5 pt-2 shrink-0">
        <div className="border-t border-bronze-faint pt-2.5">
          <button
            onClick={() => onNavigate('settings')}
            title="Open settings"
            className="w-full flex items-center gap-3 rounded-xl px-2 py-2 hover:bg-canvas-raised transition-colors text-left"
          >
            <span className="w-10 h-10 rounded-full bg-gradient-to-br from-[#F7E6CC] to-[#EFC894] border border-bronze text-ink flex items-center justify-center text-xs font-bold shrink-0">
              {initials}
            </span>
            <span className="flex-1 min-w-0">
              <span className="block text-sm font-semibold text-ivory truncate">
                {displayName}
              </span>
              <span className="block text-xs text-ivory-muted truncate">
                {displayRole}
              </span>
            </span>
            <ChevronRight className="w-4 h-4 text-ivory-muted shrink-0" />
          </button>

          {mobile && !user && (
            <div className="mt-2 grid grid-cols-2 gap-2 px-1">
              <button
                type="button"
                onClick={() => {
                  onClose?.();
                  openAuth('signin');
                }}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-bronze bg-canvas-overlay px-3 py-2 text-xs font-semibold text-ivory hover:bg-canvas-raised transition-colors"
              >
                <LogIn className="w-3.5 h-3.5 text-brand-700" />
                Sign in
              </button>
              <button
                type="button"
                onClick={() => {
                  onClose?.();
                  openAuth('signup');
                }}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-gradient-to-r from-[#E5B55F] to-[#CE9638] px-3 py-2 text-xs font-semibold text-ink hover:brightness-105 transition-all"
              >
                <UserPlus className="w-3.5 h-3.5" />
                Sign up
              </button>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
