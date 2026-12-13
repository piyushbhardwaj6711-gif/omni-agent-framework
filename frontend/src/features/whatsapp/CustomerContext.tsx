import { useEffect, useState } from 'react';
import {
  Activity,
  ArrowLeft,
  Bot,
  Brain,
  Briefcase,
  CalendarClock,
  CheckCircle2,
  Clock,
  Save,
  Sparkles,
  User,
  XCircle,
} from 'lucide-react';
import { refreshWhatsAppCustomerReport } from '../../services/connectors';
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
  const [refreshingRep, setRefreshingRep] = useState(false);

  useEffect(() => {
    setName(customer?.name || '');
    setEmail(customer?.email || '');
    setNotes(customer?.notes || '');
    setSavedFlag(false);
  }, [customer?.id, customer?.name, customer?.email, customer?.notes]);

  if (!conversation) {
    return (
      <aside className="hidden w-full items-center justify-center border-l border-bronze-faint bg-canvas-soft p-5 text-center xl:flex">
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
    <aside className="flex h-full w-full flex-col overflow-y-auto border-bronze-faint bg-canvas-soft xl:border-l">
      {onBack && (
        <div className="flex items-center gap-2 border-b border-bronze-faint px-4 py-2.5 xl:hidden">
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
            <label htmlFor="customer-name" className="block text-[10px] text-ivory-faint mb-0.5">
              Name
            </label>
            <input
              id="customer-name"
              type="text"
              name="pondo_customer_name"
              autoComplete="off"
              data-lpignore="true"
              data-1p-ignore="true"
              data-form-type="other"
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
            <label htmlFor="customer-email" className="block text-[10px] text-ivory-faint mb-0.5">
              Email
            </label>
            <input
              id="customer-email"
              type="email"
              name="pondo_customer_email"
              autoComplete="off"
              data-lpignore="true"
              data-1p-ignore="true"
              data-form-type="other"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="customer@example.com"
              className="w-full rounded-lg border border-bronze bg-canvas-overlay px-2.5 py-1.5 text-base sm:text-xs text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500"
            />
          </div>

          <div>
            <label htmlFor="customer-notes" className="block text-[10px] text-ivory-faint mb-0.5">
              Internal Notes
            </label>
            <textarea
              id="customer-notes"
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

      {/* AI Customer Report & Communication Adaptation */}
      {customer?.report && (
        <div className="p-4 border-b border-bronze-faint space-y-2.5 bg-canvas-overlay/40">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 min-w-0">
              <Brain className="w-4 h-4 text-brand-500 shrink-0" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-ivory truncate">
                AI Customer Report
              </h3>
            </div>
            <button
              type="button"
              disabled={refreshingRep}
              onClick={async () => {
                if (!customer) return;
                setRefreshingRep(true);
                try {
                  await refreshWhatsAppCustomerReport(customer.id);
                  await onUpdateCustomer({});
                } finally {
                  setRefreshingRep(false);
                }
              }}
              className="inline-flex items-center gap-1 rounded-md border border-bronze px-2 py-0.5 text-[10px] font-medium text-ivory hover:border-brand-500 disabled:opacity-50"
            >
              <Sparkles className={`w-2.5 h-2.5 text-brand-500 ${refreshingRep ? 'animate-pulse' : ''}`} />
              {refreshingRep ? 'Updating…' : 'Refresh'}
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
            <span className="rounded-full border border-brand-500/40 bg-brand-100/60 px-2 py-0.5 font-semibold text-brand-700 capitalize">
              {customer.report.interest_level.replace('_', ' ')}
            </span>
            <span className="rounded-full border border-bronze-faint bg-canvas-soft px-2 py-0.5 text-ivory-muted capitalize">
              {customer.report.sentiment}
            </span>
            <span className="rounded-full border border-bronze-faint bg-canvas-soft px-2 py-0.5 text-ivory-muted">
              {customer.report.communication_profile.language}
            </span>
          </div>

          <p className="text-[11px] leading-relaxed text-ivory">
            {customer.report.summary}
          </p>

          <p className="text-[10px] text-ivory-muted">
            <strong className="text-ivory">Intent:</strong> {customer.report.detected_intent}
          </p>
          <div className="space-y-1.5 pt-1">
            {customer.report.owner_suggestion && (
              <div className="rounded-lg border border-bronze-faint bg-canvas-soft/75 p-2 text-[10px]">
                <span className="font-semibold text-ivory block">What You Should Do:</span>
                <span className="text-ivory-muted leading-snug">
                  {customer.report.owner_suggestion}
                </span>
              </div>
            )}
            <div className="rounded-lg border border-brand-500/30 bg-brand-100/35 p-2 text-[10px]">
              <span className="font-semibold text-brand-700 block">What PONDO Should Do:</span>
              <span className="text-ivory leading-snug">
                {customer.report.pondo_suggestion || customer.report.next_recommended_action}
              </span>
            </div>
          </div>

          {customer.schedules && customer.schedules.filter((s) => s.status === 'scheduled').length > 0 && (
            <div className="pt-1.5 border-t border-bronze-faint space-y-1">
              <p className="text-[10px] font-semibold text-ivory flex items-center gap-1">
                <CalendarClock className="w-3 h-3 text-brand-500" />
                Upcoming Schedules
              </p>
              {customer.schedules
                .filter((s) => s.status === 'scheduled')
                .slice(0, 3)
                .map((s) => (
                  <p key={s.id} className="text-[10px] text-ivory-muted truncate">
                    • {s.title} ({s.schedule_mode})
                  </p>
                ))}
            </div>
          )}
        </div>
      )}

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
          aria-label="Assigned agent"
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
                  Intent: <code className="break-all text-peach-800">{ex.intent}</code>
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
