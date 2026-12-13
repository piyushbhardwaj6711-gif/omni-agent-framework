import { Bot, Search, UserCheck, PauseCircle, MessageCircle } from 'lucide-react';
import type { WhatsAppConversation } from '../../services/connectorTypes';

export type InboxFilter = 'all' | 'active' | 'unread' | 'human' | 'ai';

interface ConversationListProps {
  conversations: WhatsAppConversation[];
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

function HandlerBadge({ handler }: { handler: WhatsAppConversation['handler_type'] }) {
  if (handler === 'human') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-warning-600/40 bg-warning-100/60 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-warning-400">
        <UserCheck className="w-2.5 h-2.5" />
        Human
      </span>
    );
  }
  if (handler === 'paused') {
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-bronze bg-canvas-raised px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-ivory-faint">
        <PauseCircle className="w-2.5 h-2.5" />
        Paused
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-full border border-brand-500/40 bg-brand-100/60 px-1.5 py-0.5 text-[9px] font-semibold uppercase tracking-wider text-brand-600">
      <Bot className="w-2.5 h-2.5" />
      AI
    </span>
  );
}

export default function ConversationList({
  conversations,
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
      <div className="p-3 border-b border-bronze-faint space-y-2.5">
        <div className="relative">
          <Search className="w-3.5 h-3.5 text-ivory-faint absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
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
            placeholder="Search name, number, or message..."
            className="w-full rounded-xl border border-bronze bg-canvas-overlay pl-8 pr-3 py-2 text-base sm:text-xs text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500 transition-colors"
          />
        </div>

        <div className="flex flex-wrap gap-1">
          {FILTERS.map((item) => {
            const active = filter === item.id;
            return (
              <button
                key={item.id}
                type="button"
                aria-pressed={active}
                onClick={() => onFilterChange(item.id)}
                className={`rounded-full border px-2.5 py-1 text-[10px] font-medium transition-colors ${
                  active
                    ? 'border-brand-500/60 bg-brand-500/15 text-ivory'
                    : 'border-bronze text-ivory-muted hover:text-ivory hover:border-bronze-light'
                }`}
              >
                {item.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* List */}
      <div className="flex-1 min-h-0 overflow-y-auto divide-y divide-bronze-faint/60">
        {loading && conversations.length === 0 ? (
          <div className="p-6 text-center text-xs text-ivory-faint">
            Loading conversations…
          </div>
        ) : conversations.length === 0 ? (
          <div className="p-8 text-center space-y-2">
            <MessageCircle className="w-7 h-7 mx-auto text-ivory-faint" />
            <p className="text-xs font-medium text-ivory-muted">
              No matching conversations
            </p>
            <p className="text-[11px] text-ivory-faint">
              Inbound WhatsApp customer messages will appear here automatically.
            </p>
          </div>
        ) : (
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
                    ? 'bg-brand-100/60 border-l-2 border-l-brand-500'
                    : 'hover:bg-canvas-raised/70'
                }`}
              >
                <span className="w-9 h-9 rounded-full border border-bronze bg-gradient-to-br from-[#F7E6CC] to-[#EFC894] text-ink flex items-center justify-center text-[11px] font-bold shrink-0">
                  {initials}
                </span>

                <div className="flex-1 min-w-0">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-ivory truncate">
                      {displayName}
                    </span>
                    <span className="text-[10px] text-ivory-faint shrink-0">
                      {formatTime(conv.last_message_at || conv.created_at)}
                    </span>
                  </div>

                  <p className="mt-0.5 text-[11px] text-ivory-muted truncate">
                    {conv.last_message_preview || conv.customer_phone}
                  </p>

                  <div className="mt-1.5 flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <HandlerBadge handler={conv.handler_type} />
                      {conv.agent_name && (
                        <span className="text-[10px] text-ivory-faint truncate">
                          {conv.agent_name}
                        </span>
                      )}
                    </div>

                    {conv.unread_count > 0 && (
                      <span className="inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full bg-brand-500 text-[10px] font-bold text-white">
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
