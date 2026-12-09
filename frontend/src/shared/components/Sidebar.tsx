import { motion } from 'framer-motion';
import {
  Home,
  BarChart3,
  Users,
  Sparkles,
  Plug,
  Zap,
  LayoutGrid,
  Settings,
  ChevronRight,
  Crown,
  MessageCircle,
  MessageSquareText,
  X,
} from 'lucide-react';
import PondoMark from './PondoMark';
import {
  CURRENT_USER,
  formatRole,
  initialsFromName,
} from '../constants';
import { useAuth } from '../../features/auth/AuthProvider';

export type View =
  | 'home'
  | 'chat'
  | 'whatsapp-inbox'
  | 'analytics'
  | 'leads'
  | 'agents'
  | 'connectors'
  | 'automations'
  | 'templates'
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

const MAIN_NAV: NavItem[] = [
  { view: 'home', label: 'Home', icon: Home },
  { view: 'chat', label: 'PONDO Chat', icon: MessageSquareText },
  { view: 'whatsapp-inbox', label: 'WhatsApp Inbox', icon: MessageCircle, badge: 'Live' },
  { view: 'analytics', label: 'Analytics', icon: BarChart3 },
  { view: 'leads', label: 'Leads', icon: Users },
  { view: 'agents', label: 'AI Agents', icon: Sparkles },
  { view: 'connectors', label: 'Connectors', icon: Plug, badge: 'New' },
  { view: 'automations', label: 'Automations', icon: Zap, badge: 'Live' },
  { view: 'templates', label: 'Templates', icon: LayoutGrid },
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
  const { user, role } = useAuth();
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
          className={`group relative w-full flex items-center gap-3 rounded-xl px-3.5 py-2.5 text-[15px] font-medium transition-colors ${
            isActive
              ? 'bg-brand-100/80 text-ivory'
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
                ? 'text-brand-600'
                : 'text-ivory-faint group-hover:text-ivory-muted'
            }`}
          />
          <span className="truncate">{label}</span>
          {badge && (
            <span className="ml-auto rounded-full bg-brand-100 px-2 py-0.5 text-[10px] font-semibold text-brand-700">
              {badge}
            </span>
          )}
        </button>
      </li>
    );
  };

  return (
    <div className="flex flex-col h-full w-[272px] shrink-0 bg-canvas-soft border-r border-bronze-faint">
      {/* Brand */}
      <div className="flex items-center gap-2.5 px-6 pt-6 pb-7">
        <PondoMark size="sm" />
        <span className="text-[22px] font-extrabold tracking-[-0.02em] text-ivory">
          PONDO
        </span>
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

      {/* Navigation */}
      <nav
        className="flex-1 min-h-0 overflow-y-auto px-4 pb-2"
        aria-label="Primary"
      >
        <ul className="space-y-1.5">{MAIN_NAV.map(renderNavItem)}</ul>

        <div className="my-4 border-t border-bronze-faint" />

        <ul className="space-y-1.5">{SECONDARY_NAV.map(renderNavItem)}</ul>
      </nav>

      {/* Upgrade card */}
      <div className="px-4 pt-3 pb-2">
        <div className="rounded-2xl border border-[#EED9B5] bg-gradient-to-br from-[#FEF8ED] via-[#FBEBD2] to-[#F6DFBB] p-4 text-center shadow-[0_12px_30px_-22px_rgba(151,99,22,0.55)]">
          <Crown className="w-5 h-5 mx-auto text-brand-600" />
          <p className="mt-2 text-sm font-bold text-ivory">Upgrade to Pro</p>
          <p className="mt-1 text-[11px] leading-snug text-ivory-muted">
            Unlock advanced features and grow faster.
          </p>
          <button
            type="button"
            disabled
            title="Billing isn't connected yet"
            aria-label="Upgrade to Pro (billing not available yet)"
            className="mt-3 w-full rounded-full bg-gradient-to-r from-[#E5B55F] to-[#CE9638] px-3 py-2 text-xs font-semibold text-ink opacity-90 disabled:cursor-not-allowed disabled:opacity-80 transition-opacity"
          >
            Upgrade Now
          </button>
          <p className="mt-1.5 text-[10px] text-ivory-faint">
            Billing isn&apos;t connected yet
          </p>
        </div>
      </div>

      {/* Profile block */}
      <div className="px-4 pb-4 pt-2">
        <div className="border-t border-bronze-faint pt-3">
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
              <span className="block text-[11px] text-ivory-faint truncate">
                {displayRole}
              </span>
            </span>
            <ChevronRight className="w-4 h-4 text-ivory-faint shrink-0" />
          </button>
        </div>
      </div>
    </div>
  );
}
