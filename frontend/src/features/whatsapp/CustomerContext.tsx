import { useEffect, useState } from 'react';
import {
  Activity,
  ArrowLeft,
  Bot,
  Briefcase,
  CheckCircle2,
  Clock,
  Save,
  User,
  XCircle,
} from 'lucide-react';
import type { Agent } from '../../services/agentTypes';
import type {
  AgentExecutionRecord,
  WhatsAppConversation,
  WhatsAppCustomerDetail,
} from '../../services/connectorTypes';

interface CustomerContextProps {
  conversation: WhatsAppConversation | null;
  customer: WhatsAppCustomerDetail | null;
  executions: AgentExecutionRecord[];
  agents: Agent[];
  /** Returns to the active thread below lg. */
  onBack?: () => void;
  onAssignAgent: (agentId: string | null) => Promise<void>;
  onUpdateCustomer: (updates: {
    name?: string;
    email?: string;
    notes?: string;
  }) => Promise<void>;
}

export default function CustomerContext({
  conversation,
  customer,
  executions,
  agents,
  onBack,
  onAssignAgent,
  onUpdateCustomer,
}: CustomerContextProps) {
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);
  const [savedFlag, setSavedFlag] = useState(false);

  useEffect(() => {
    setName(customer?.name || '');
    setEmail(customer?.email || '');
    setNotes(customer?.notes || '');
    setSavedFlag(false);
  }, [customer?.id, customer?.name, customer?.email, customer?.notes]);

  if (!conversation) {
    return (
      <aside className="hidden xl:flex w-80 shrink-0 border-l border-bronze-faint bg-canvas-soft/40 p-6 items-center justify-center text-center">
        <p className="text-xs text-ivory-faint">
          Customer details, assigned AI agent, and task execution audit log will
          appear here.
        </p>
      </aside>
    );
  }

  const handleSave = async () => {
    setSaving(true);
    try {
      await onUpdateCustomer({ name, email, notes });
      setSavedFlag(true);
      setTimeout(() => setSavedFlag(false), 2000);
    } finally {
      setSaving(false);
    }
  };

  return (
    <aside className="flex w-full lg:w-80 shrink-0 flex-col h-full lg:border-l border-bronze-faint bg-canvas-soft/40 overflow-y-auto">
      {onBack && (
        <div className="lg:hidden px-4 py-2.5 border-b border-bronze-faint bg-canvas-soft/80 flex items-center gap-2">
          <button
            type="button"
            onClick={onBack}
            className="inline-flex items-center gap-1.5 min-h-[44px] px-2 -ml-2 text-xs font-medium text-ivory-muted hover:text-ivory"
          >
            <ArrowLeft className="w-4 h-4" />
            Back to conversation
          </button>
        </div>
      )}
      {/* Customer Profile */}
      <div className="p-4 border-b border-bronze-faint space-y-3">
        <div className="flex items-center gap-2">
          <User className="w-4 h-4 text-brand-500" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-ivory">
            Customer Profile
          </h3>
        </div>

        <div className="space-y-2.5">
          <div>
            <label className="block text-[10px] text-ivory-faint mb-0.5">
              Name
            </label>
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
            />
          </div>

          <div>
            <label className="block text-[10px] text-ivory-faint mb-0.5">
              WhatsApp Number
            </label>
            <p className="text-xs font-mono text-ivory-muted">
              +{conversation.customer_phone.replace(/^\+/, '')}
            </p>
          </div>

          <div>
            <label className="block text-[10px] text-ivory-faint mb-0.5">
              Email
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="customer@example.com"
              className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-xs text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500"
            />
          </div>

          <div>
            <label className="block text-[10px] text-ivory-faint mb-0.5">
              Internal Notes
            </label>
            <textarea
              rows={3}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Budget, property preference, follow-up notes..."
              className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-xs text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500"
            />
          </div>

          <button
            type="button"
            disabled={saving}
            onClick={() => void handleSave()}
            className="w-full inline-flex items-center justify-center gap-1.5 rounded-lg border border-bronze bg-canvas-raised py-1.5 text-[11px] font-medium text-ivory hover:border-bronze-light disabled:opacity-40 transition-colors"
          >
            <Save className="w-3 h-3" />
            {savedFlag ? 'Saved!' : saving ? 'Saving…' : 'Save Customer Details'}
          </button>
        </div>

        {customer && (
          <div className="pt-1 grid grid-cols-2 gap-2 text-[10px] text-ivory-faint">
            <div>
              Conversations:{' '}
              <span className="text-ivory font-medium">
                {customer.conversation_count ?? 1}
              </span>
            </div>
            <div>
              Messages:{' '}
              <span className="text-ivory font-medium">
                {customer.total_messages ?? conversation.message_count}
              </span>
            </div>
          </div>
        )}
      </div>

      {/* Active Deal Guardrails */}
      {conversation.active_deal && (
        <div className="p-4 border-b border-bronze-faint space-y-2">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2 min-w-0">
              <Briefcase className="w-4 h-4 text-brand-500 shrink-0" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-ivory truncate">
                Active Deal
              </h3>
            </div>
            <span className="rounded-full border border-brand-500/40 bg-brand-500/10 px-2 py-0.5 text-[10px] font-medium text-brand-400 capitalize">
              {conversation.active_deal.status}
            </span>
          </div>
          <p className="text-xs font-semibold text-ivory truncate">
            {conversation.active_deal.title}
          </p>
          <div className="grid grid-cols-2 gap-1.5 text-[11px] text-ivory-muted">
            <div>
              Asking:{' '}
              <span className="text-ivory font-medium">
                {conversation.active_deal.asking_price != null
                  ? `${conversation.active_deal.currency} ${conversation.active_deal.asking_price.toLocaleString()}`
                  : '—'}
              </span>
            </div>
            <div>
              Target:{' '}
              <span className="text-ivory font-medium">
                {conversation.active_deal.target_price != null
                  ? `${conversation.active_deal.currency} ${conversation.active_deal.target_price.toLocaleString()}`
                  : '—'}
              </span>
            </div>
            <div>
              Floor (secret):{' '}
              <span className="text-warning-400 font-medium">
                {conversation.active_deal.floor_price != null
                  ? `${conversation.active_deal.currency} ${conversation.active_deal.floor_price.toLocaleString()}`
                  : '—'}
              </span>
            </div>
            <div>
              Buyer offer:{' '}
              <span className="text-brand-400 font-medium">
                {conversation.active_deal.current_offer != null
                  ? `${conversation.active_deal.currency} ${conversation.active_deal.current_offer.toLocaleString()}`
                  : '—'}
              </span>
            </div>
          </div>
          {conversation.active_deal.last_note && (
            <p className="text-[11px] text-ivory-faint leading-relaxed">
              {conversation.active_deal.last_note}
            </p>
          )}
        </div>
      )}

      {/* Assigned Agent */}
      <div className="p-4 border-b border-bronze-faint space-y-2.5">
        <div className="flex items-center gap-2">
          <Bot className="w-4 h-4 text-brand-500" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-ivory">
            Assigned AI Agent
          </h3>
        </div>

        <select
          value={conversation.agent_id || ''}
          onChange={(e) =>
            void onAssignAgent(e.target.value ? e.target.value : null)
          }
          className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
        >
          <option value="">Default PONDO Sales Agent</option>
          {agents.map((ag) => (
            <option key={ag.id} value={ag.id}>
              {ag.name} ({ag.status})
            </option>
          ))}
        </select>

        <p className="text-[10px] leading-relaxed text-ivory-faint">
          Only active agents execute tools. Switching agents routes future
          messages on this thread to the selected agent.
        </p>
      </div>

      {/* Task Execution History */}
      <div className="p-4 space-y-3 flex-1">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-brand-500" />
          <h3 className="text-xs font-semibold uppercase tracking-wider text-ivory">
            Task Execution History
          </h3>
        </div>

        {executions.length === 0 ? (
          <p className="text-[11px] text-ivory-faint">
            No autonomous agent actions recorded on this thread yet.
          </p>
        ) : (
          <div className="space-y-2">
            {executions.map((ex) => (
              <div
                key={ex.id}
                className="rounded-xl border border-bronze-faint bg-canvas-overlay p-2.5 space-y-1"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-ivory">
                    {ex.success ? (
                      <CheckCircle2 className="w-3 h-3 text-success-400 shrink-0" />
                    ) : (
                      <XCircle className="w-3 h-3 text-danger-400 shrink-0" />
                    )}
                    {ex.tool_name || ex.intent}
                  </span>
                  {ex.duration_ms != null && (
                    <span className="inline-flex items-center gap-0.5 text-[10px] text-ivory-faint">
                      <Clock className="w-2.5 h-2.5" />
                      {ex.duration_ms}ms
                    </span>
                  )}
                </div>

                <p className="text-[10px] text-ivory-muted">
                  Intent: <code className="text-peach-200">{ex.intent}</code>
                </p>

                {ex.error_message && (
                  <p className="text-[10px] text-danger-400">
                    {ex.error_message}
                  </p>
                )}

                {ex.created_at && (
                  <p className="text-[9px] text-ivory-faint">
                    {new Date(ex.created_at).toLocaleString()}
                  </p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </aside>
  );
}
