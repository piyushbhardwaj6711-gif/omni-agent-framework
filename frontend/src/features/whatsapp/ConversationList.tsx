import { Ban, Bot, Search, UserCheck, PauseCircle, MessageCircle } from 'lucide-react';
import type {
  CustomerIntelligenceReport,
  WhatsAppConversation,
} from '../../services/connectorTypes';
import { getConversationComplianceState } from './optOutHelpers';

export type InboxFilter = 'all' | 'active' | 'unread' | 'human' | 'ai' | 'paused';

interface ConversationListProps {
  conversations: WhatsAppConversation[];
  reportsByCustomerId?: Record<string, CustomerIntelligenceReport>;
  selectedId: string | null;
  onSelect: (conv: WhatsAppConversation) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  filter: InboxFilter;
  onFilterChange: (f: InboxFilter) => void;
  loading: boolean;
}

const FILTERS: { id: InboxFilter; label: string }[] = [
  { id: 'all', label: 'All' },
  { id: 'unread', label: 'Unread' },
  { id: 'active', label: 'Active' },
  { id: 'ai', label: 'AI' },
  { id: 'human', label: 'Human' },
  { id: 'paused', label: 'Paused / STOP' },
];

function formatTime(iso?: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  const isToday = d.toDateString() === now.toDateString();
  return isToday
    ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
    : d.toLocaleDateString([], { month: 'short', day: 'numeric' });
}

function HandlerBadge({
  conv,
  report,
}: {
  conv: WhatsAppConversation;
  report?: CustomerIntelligenceReport;
}) {
  const compliance = getConversationComplianceState(conv, report);
  if (conv.unknown_delivery && !compliance.isOptedOut) {
    return <span className="text-xs font-semibold text-danger-700">UNKNOWN delivery</span>;
  }
  if (conv.status === 'closed' && !compliance.isOptedOut) {
    return (
      <span className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 rounded-full border border-bronze bg-canvas-raised px-2.5 py-0.5 text-xs font-semibold text-ivory-muted">
        Closed
      </span>
    );
  }
  if (compliance.isOptedOut) {
    return (
      <span className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 rounded-full border border-danger-600/50 bg-danger-100 px-2.5 py-0.5 text-xs font-semibold text-danger-700">
        <Ban className="w-3.5 h-3.5" />
        Opted out
      </span>
    );
  }
  if (compliance.isServerPaused || conv.handler_type === 'paused') {
    return (
      <span className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 rounded-full border border-warning-600/45 bg-warning-100 px-2.5 py-0.5 text-xs font-semibold text-warning-700">
        <PauseCircle className="w-3.5 h-3.5" />
        Paused
      </span>
    );
  }
  if (conv.handler_type === 'human') {
    return (
      <span className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 rounded-full border border-warning-600/45 bg-warning-100 px-2.5 py-0.5 text-xs font-semibold text-warning-700">
        <UserCheck className="w-3.5 h-3.5" />
        Human
      </span>
    );
  }
  return (
    <span className="inline-flex shrink-0 whitespace-nowrap items-center gap-1 rounded-full border border-brand-500/45 bg-brand-100 px-2.5 py-0.5 text-xs font-semibold text-brand-800">
      <Bot className="w-3.5 h-3.5" />
      AI
    </span>
  );
}

export default function ConversationList({
  conversations,
  reportsByCustomerId,
  selectedId,
  onSelect,
  searchQuery,
  onSearchChange,
  filter,
  onFilterChange,
  loading,
}: ConversationListProps) {
  return (
    <aside className="flex flex-col h-full w-full md:border-r border-bronze-faint bg-canvas-soft/60">
      {/* Search + Filters */}
      <div className="p-3 border-b border-bronze-faint space-y-2">
        <div className="relative">
          <Search className="w-4 h-4 text-ivory-muted absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
          <input
            type="search"
            name="pondo_whatsapp_search"
            aria-label="Search WhatsApp conversations"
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
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search chats or numbers..."
            className="w-full rounded-xl border border-bronze bg-canvas-overlay pl-9 pr-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 transition-colors"
          />
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          {FILTERS.map((item) => {
            const active = filter === item.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-pressed={active}
                onClick={() => onFilterChange(item.id)}
                className={`shrink-0 whitespace-nowrap rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
                  active
                    ? 'border-brand-700 bg-brand-100 text-brand-900 font-semibold'
                    : 'border-bronze bg-canvas-overlay text-ivory-muted hover:text-ivory hover:border-bronze-light'
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* List */}
      <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-bronze-faint/70">
        {loading && conversations.length > 0 && (
          <div role="status" className="px-3.5 py-2 bg-canvas-raised/80 text-xs font-medium text-ivory-muted">
            Updating conversations…
          </div>
        )}
        {loading && conversations.length === 0 ? (
          <div role="status" className="p-6 text-center text-sm text-ivory-muted">
            Loading conversations…
          </div>
        ) : conversations.length === 0 ? (() => {
          const trimmedSearch = searchQuery.trim();
          const hasSearch = trimmedSearch.length > 0;
          const hasFilter = filter !== 'all';
          const filterLabel = FILTERS.find((f) => f.id === filter)?.label ?? filter;

          const title = hasSearch
            ? `No conversations match “${trimmedSearch}”`
            : filter === 'unread'
              ? 'No unread conversations'
              : hasFilter
                ? `No ${filterLabel} conversations`
                : 'No conversations yet';

          const subtitle = hasSearch && hasFilter
            ? `No threads match your search under the ${filterLabel} filter.`
            : hasSearch
              ? 'No customer names, phone numbers, or message previews matched your search.'
              : filter === 'unread'
                ? 'All conversations in this inbox are marked read.'
                : filter === 'paused'
                  ? 'No conversations are currently paused or opted out (STOP).'
                  : hasFilter
                    ? `No conversations match the ${filterLabel} filter right now.`
                    : 'Inbound WhatsApp customer messages will appear here automatically.';

          return (
            <div className="p-6 sm:p-8 text-center space-y-2.5">
              <MessageCircle className="w-7 h-7 mx-auto text-ivory-muted" />
              <p className="text-sm font-semibold text-ivory break-words">
                {title}
              </p>
              <p className="text-xs leading-relaxed text-ivory-muted">
                {subtitle}
              </p>
              {(hasSearch || hasFilter) && (
                <div className="pt-1 flex flex-wrap items-center justify-center gap-2">
                  {hasSearch && (
                    <button
                      type="button"
                      onClick={() => onSearchChange('')}
                      className="inline-flex items-center justify-center rounded-xl border border-bronze bg-canvas-overlay px-3.5 py-2 text-xs font-semibold text-ivory hover:border-brand-600 transition-colors"
                    >
                      Clear search
                    </button>
                  )}
                  {hasFilter && (
                    <button
                      type="button"
                      onClick={() => onFilterChange('all')}
                      className="inline-flex items-center justify-center rounded-xl bg-brand-500 px-3.5 py-2 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors"
                    >
                      Show all conversations
                    </button>
                  )}
                </div>
              )}
            </div>
          );
        })() : (
          conversations.map((conv) => {
            const isSelected = conv.id === selectedId;
            const displayName = conv.customer_name || conv.customer_phone;
            const initials = displayName
              .split(/\s+/)
              .slice(0, 2)
              .map((w) => w[0]?.toUpperCase() || '')
              .join('') || 'WA';

            return (
              <button
                key={conv.id}
                type="button"
                onClick={() => onSelect(conv)}
                className={`w-full text-left px-3.5 py-3 flex items-start gap-3 transition-colors ${
                  isSelected
                    ? 'bg-brand-100/75 border-l-2 border-l-brand-600'
                    : 'hover:bg-canvas-raised/70'
                }`}
              >
                <span className="w-9 h-9 rounded-full border border-bronze bg-gradient-to-br from-[#F7E6CC] to-[#EFC894] text-ink flex items-center justify-center text-xs font-bold shrink-0">
                  {initials}
                </span>

                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-ivory truncate">
                      {displayName}
                    </span>
                    <span className="text-xs text-ivory-muted shrink-0 tabular-nums">
                      {formatTime(conv.last_message_at || conv.created_at)}
                    </span>
                  </div>

                  <p className="mt-0.5 text-[13px] text-ivory-muted line-clamp-1 leading-snug">
                    {conv.last_message_preview || conv.customer_phone}
                  </p>

                  <div className="mt-1.5 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <HandlerBadge conv={conv} report={reportsByCustomerId?.[conv.customer_id]} />
                      {conv.agent_name && (
                        <span className="text-xs text-ivory-muted truncate">
                          {conv.agent_name}
                        </span>
                      )}
                    </div>

                    {conv.unread_count > 0 && (
                      <span className="inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full bg-brand-500 text-xs font-bold text-ink">
                        {conv.unread_count}
                      </span>
                    )}
                  </div>
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}
