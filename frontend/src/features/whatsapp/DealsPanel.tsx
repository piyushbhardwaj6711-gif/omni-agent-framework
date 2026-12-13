import { useState } from 'react';
import {
  AlertTriangle,
  Bot,
  Briefcase,
  CheckCircle2,
  Loader2,
  MessageCircle,
  Play,
  Plus,
  Send,
  Shield,
  Sparkles,
  Upload,
} from 'lucide-react';
import {
  bulkCreateWhatsAppDeals,
  createWhatsAppDeal,
  startAllWhatsAppDeals,
  startWhatsAppDeal,
} from '../../services/connectors';
import type { Agent } from '../../services/agentTypes';
import type {
  WhatsAppDeal,
  WhatsAppDealCreatePayload,
  WhatsAppTemplateItem,
} from '../../services/connectorTypes';
import { ApiError } from '../../services/api';

interface DealsPanelProps {
  deals: WhatsAppDeal[];
  agents: Agent[];
  templates: WhatsAppTemplateItem[];
  connected: boolean;
  onRefresh: () => Promise<void>;
  onOpenConversation: (conversationId: string) => void;
  onGoConnect?: () => void;
}

const STATUS_BADGES: Record<string, string> = {
  pending: 'border-bronze bg-canvas-raised text-ivory-muted',
  negotiating: 'border-brand-500/40 bg-brand-100/50 text-brand-700',
  agreed: 'border-success-600/40 bg-success-100/50 text-success-400',
  escalated: 'border-warning-600/40 bg-warning-100/50 text-warning-400',
  closed_won: 'border-success-600/50 bg-success-100 text-success-700',
  closed_lost: 'border-danger-600/40 bg-danger-100/40 text-danger-400',
};

function formatPrice(val?: number | null, currency = 'INR'): string {
  if (val == null) return '—';
  if (currency.toUpperCase() === 'INR') {
    if (val >= 10_000_000) return `₹${(val / 10_000_000).toFixed(2)} Cr`;
    if (val >= 100_000) return `₹${(val / 100_000).toFixed(2)} L`;
    return `₹${val.toLocaleString()}`;
  }
  return `${currency} ${val.toLocaleString()}`;
}

export default function DealsPanel({
  deals,
  agents,
  templates,
  connected,
  onRefresh,
  onOpenConversation,
  onGoConnect,
}: DealsPanelProps) {
  const [showForm, setShowForm] = useState(false);
  const [showBulk, setShowBulk] = useState(false);

  const [title, setTitle] = useState('');
  const [customerName, setCustomerName] = useState('');
  const [customerPhone, setCustomerPhone] = useState('+91');
  const [askingPrice, setAskingPrice] = useState('');
  const [targetPrice, setTargetPrice] = useState('');
  const [floorPrice, setFloorPrice] = useState('');
  const [terms, setTerms] = useState('');
  const [agentId, setAgentId] = useState('');

  const [bulkText, setBulkText] = useState('');
  const [useTemplate, setUseTemplate] = useState(false);
  const [templateName, setTemplateName] = useState('hello_world');

  const [busyId, setBusyId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const pendingCount = deals.filter((d) => d.status === 'pending').length;

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    const asking = Number(askingPrice);
    const floor = Number(floorPrice);
    const target = targetPrice ? Number(targetPrice) : asking;
    if (!title.trim() || !customerPhone.trim() || !asking || !floor) {
      setError('Title, customer WhatsApp number, asking price, and floor price are required.');
      return;
    }
    setSaving(true);
    try {
      await createWhatsAppDeal({
        title: title.trim(),
        customer_name: customerName.trim(),
        customer_phone: customerPhone.trim(),
        asking_price: asking,
        target_price: target,
        floor_price: floor,
        terms: terms.trim(),
        agent_id: agentId || undefined,
      });
      setTitle('');
      setCustomerName('');
      setCustomerPhone('+91');
      setAskingPrice('');
      setTargetPrice('');
      setFloorPrice('');
      setTerms('');
      setShowForm(false);
      setNotice('Deal added. Click "Start Negotiation" to message from your WhatsApp number.');
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to create deal.');
    } finally {
      setSaving(false);
    }
  };

  const handleBulkImport = async () => {
    setError(null);
    setNotice(null);
    const lines = bulkText
      .split('\n')
      .map((l) => l.trim())
      .filter(Boolean);
    if (lines.length === 0) {
      setError('Paste at least one line: Name, Phone, Deal Title, Asking, Target, Floor, Terms');
      return;
    }
    const parsed: WhatsAppDealCreatePayload[] = [];
    for (const line of lines) {
      const parts = line.split(',').map((s) => s.trim());
      if (parts.length < 5) {
        setError(`Invalid line "${line}". Expected: Name, Phone, Title, Asking, Floor[, Target, Terms]`);
        return;
      }
      const [cName, cPhone, dTitle, dAsk, dFloor, dTarget, ...restTerms] = parts;
      const asking = Number(dAsk);
      const floor = Number(dFloor);
      const target = dTarget ? Number(dTarget) : asking;
      if (!asking || !floor) {
        setError(`Invalid price numbers in line "${line}".`);
        return;
      }
      parsed.push({
        customer_name: cName,
        customer_phone: cPhone,
        title: dTitle,
        asking_price: asking,
        floor_price: floor,
        target_price: target,
        terms: restTerms.join(', '),
        agent_id: agentId || undefined,
      });
    }
    setSaving(true);
    try {
      await bulkCreateWhatsAppDeals(parsed);
      setBulkText('');
      setShowBulk(false);
      setNotice(`${parsed.length} deal(s) imported cleanly.`);
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Bulk import failed.');
    } finally {
      setSaving(false);
    }
  };

  const handleStart = async (dealId: string) => {
    setBusyId(dealId);
    setError(null);
    setNotice(null);
    try {
      const res = await startWhatsAppDeal(dealId, {
        use_template: useTemplate,
        template_name: templateName || 'hello_world',
      });
      setNotice(`Outreach sent from your connected WhatsApp number!`);
      await onRefresh();
      if (res.conversation_id) {
        onOpenConversation(res.conversation_id);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to start negotiation.');
    } finally {
      setBusyId(null);
    }
  };

  const handleStartAll = async () => {
    setBusyId('ALL');
    setError(null);
    setNotice(null);
    try {
      const res = await startAllWhatsAppDeals({
        use_template: useTemplate,
        template_name: templateName || 'hello_world',
      });
      setNotice(
        `Started ${res.started.length} negotiation(s)${
          res.failed.length ? ` (${res.failed.length} failed)` : ''
        }.`,
      );
      await onRefresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Failed to launch pending deals.');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="flex-1 min-h-0 overflow-y-auto p-3 sm:p-5 space-y-4">
      {!connected && (
        <div className="rounded-xl border border-warning-600/40 bg-warning-100/30 px-3.5 py-3 flex flex-wrap items-center justify-between gap-2 text-xs text-warning-400">
          <span>
            Connect your WhatsApp Business number first so AI can initiate and
            negotiate deals from your number.
          </span>
          {onGoConnect && (
            <button
              type="button"
              onClick={onGoConnect}
              className="rounded-lg bg-brand-500 px-3 py-1.5 text-[11px] font-semibold text-ivory hover:bg-brand-600"
            >
              Connect WhatsApp
            </button>
          )}
        </div>
      )}

      {/* Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-semibold text-ivory flex items-center gap-2">
            <Briefcase className="w-4 h-4 text-brand-500" />
            Deals &amp; AI Negotiation Queue
          </h2>
          <p className="text-[11px] text-ivory-muted">
            Add deals with asking, target, and confidential floor price. Your AI
            agent negotiates on WhatsApp inside your limits.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            aria-expanded={showForm}
            onClick={() => {
              setShowForm((v) => !v);
              setShowBulk(false);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-3.5 py-2 text-xs font-semibold text-ivory hover:bg-brand-600"
          >
            <Plus className="w-3.5 h-3.5" />
            Add Deal
          </button>

          <button
            type="button"
            aria-expanded={showBulk}
            onClick={() => {
              setShowBulk((v) => !v);
              setShowForm(false);
            }}
            className="inline-flex items-center gap-1.5 rounded-xl border border-bronze px-3 py-2 text-xs text-ivory-muted hover:text-ivory"
          >
            <Upload className="w-3.5 h-3.5" />
            Bulk Import
          </button>

          {pendingCount > 0 && connected && (
            <button
              type="button"
              disabled={busyId === 'ALL'}
              onClick={() => void handleStartAll()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-success-600/40 bg-success-100/30 px-3 py-2 text-xs font-semibold text-success-400 hover:bg-success-100/50 disabled:opacity-40"
            >
              {busyId === 'ALL' ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Play className="w-3.5 h-3.5" />
              )}
              Start All ({pendingCount})
            </button>
          )}
        </div>
      </div>

      {/* Outreach Mode Selector (Template vs Direct Text) */}
      <div className="rounded-xl border border-bronze-faint bg-canvas-soft/60 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <label className="inline-flex items-center gap-2 text-ivory-muted cursor-pointer">
          <input
            type="checkbox"
            checked={useTemplate}
            onChange={(e) => setUseTemplate(e.target.checked)}
            className="rounded border-bronze"
          />
          <span>
            Send Meta Approved Template for cold first outreach (required outside 24h WhatsApp window)
          </span>
        </label>

        {useTemplate && (
          <div className="flex items-center gap-2">
            {templates.length > 0 ? (
              <select
                aria-label="Approved template"
                value={templateName}
                onChange={(e) => setTemplateName(e.target.value)}
                className="rounded-lg border border-bronze bg-canvas-deep px-2.5 py-1 text-base sm:text-xs text-ivory"
              >
                {templates.map((t) => (
                  <option key={`${t.name}-${t.language}`} value={t.name}>
                    {t.name} ({t.language})
                  </option>
                ))}
              </select>
            ) : (
              <input
                type="text"
                aria-label="Approved template name"
                name="pondo_deal_template"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                value={templateName}
                onChange={(e) => setTemplateName(e.target.value)}
                placeholder="hello_world"
                className="rounded-lg border border-bronze bg-canvas-deep px-2.5 py-1 text-base sm:text-xs text-ivory"
              />
            )}
          </div>
        )}
      </div>

      {error && (
        <div className="flex items-start gap-2 rounded-xl border border-danger-600/40 bg-danger-100/40 px-3.5 py-2.5 text-xs text-danger-400">
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div className="flex items-start gap-2 rounded-xl border border-success-600/40 bg-success-100/30 px-3.5 py-2.5 text-xs text-success-400">
          <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Add Single Deal Form */}
      {showForm && (
        <form
          onSubmit={(e) => void handleCreate(e)}
          className="rounded-2xl border border-bronze bg-canvas-soft/60 p-4 space-y-3"
        >
          <h3 className="text-xs font-semibold text-ivory">New Deal for AI Negotiation</h3>
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label htmlFor="deal-title" className="block text-[11px] text-ivory-muted mb-1">
                Deal / Property Title *
              </label>
              <input
                id="deal-title"
                type="text"
                name="pondo_deal_title"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                required
                placeholder="e.g. 3BHK VTP Blue Waters Baner"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>

            <div>
              <label htmlFor="deal-agent" className="block text-[11px] text-ivory-muted mb-1">
                Assign AI Agent
              </label>
              <select
                id="deal-agent"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              >
                <option value="">Default WhatsApp Agent</option>
                {agents.map((ag) => (
                  <option key={ag.id} value={ag.id}>
                    {ag.name} ({ag.status})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label htmlFor="deal-customer" className="block text-[11px] text-ivory-muted mb-1">
                Customer Name
              </label>
              <input
                id="deal-customer"
                type="text"
                name="pondo_deal_customer_name"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                placeholder="e.g. Rohan Deshmukh"
                value={customerName}
                onChange={(e) => setCustomerName(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>

            <div>
              <label htmlFor="deal-phone" className="block text-[11px] text-ivory-muted mb-1">
                Customer WhatsApp Number (with country code) *
              </label>
              <input
                id="deal-phone"
                type="tel"
                name="pondo_deal_customer_phone"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                required
                placeholder="+919822001122"
                value={customerPhone}
                onChange={(e) => setCustomerPhone(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>

            <div>
              <label htmlFor="deal-asking" className="block text-[11px] text-ivory-muted mb-1">
                Asking Price (INR) *
              </label>
              <input
                id="deal-asking"
                type="number"
                required
                min={1}
                placeholder="9200000"
                value={askingPrice}
                onChange={(e) => setAskingPrice(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>

            <div>
              <label htmlFor="deal-target" className="block text-[11px] text-ivory-muted mb-1">
                Target Price (INR)
              </label>
              <input
                id="deal-target"
                type="number"
                min={1}
                placeholder="8900000"
                value={targetPrice}
                onChange={(e) => setTargetPrice(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>

            <div>
              <label htmlFor="deal-floor" className="block text-[11px] text-ivory-muted mb-1">
                Confidential Floor / Min Price (INR) *
              </label>
              <input
                id="deal-floor"
                type="number"
                required
                min={1}
                placeholder="8600000"
                value={floorPrice}
                onChange={(e) => setFloorPrice(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
              <p className="mt-0.5 text-[10px] text-ivory-faint">
                AI never concedes below or reveals this minimum price.
              </p>
            </div>

            <div>
              <label htmlFor="deal-terms" className="block text-[11px] text-ivory-muted mb-1">
                Negotiation Terms / Playbook
              </label>
              <input
                id="deal-terms"
                type="text"
                name="pondo_deal_terms"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                placeholder="e.g. Max discount only with 20% booking token this week"
                value={terms}
                onChange={(e) => setTerms(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
              />
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => setShowForm(false)}
              className="rounded-lg border border-bronze px-3.5 py-2 text-xs text-ivory-muted hover:text-ivory"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-4 py-2 text-xs font-semibold text-ivory hover:bg-brand-600 disabled:opacity-40"
            >
              {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              Save Deal
            </button>
          </div>
        </form>
      )}

      {/* Bulk Import Drawer */}
      {showBulk && (
        <div className="rounded-2xl border border-bronze bg-canvas-soft/60 p-4 space-y-3">
          <h3 className="text-xs font-semibold text-ivory">
            Bulk Import Deals (CSV lines)
          </h3>
          <p id="deal-import-format" className="text-xs text-ivory-muted">
            Format per line:{' '}
            <code className="text-brand-800">
              Name, +91Phone, Deal Title, Asking, Floor, Target, Terms
            </code>
          </p>
          <textarea
            aria-label="Deals to import, one per line"
            aria-describedby="deal-import-format"
            rows={4}
            value={bulkText}
            onChange={(e) => setBulkText(e.target.value)}
            placeholder="Rohan, +919822001122, 3BHK Baner, 9200000, 8600000, 8900000, 20% booking token"
            className="w-full rounded-xl border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-xs text-ivory outline-none focus:border-brand-500"
          />
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setShowBulk(false)}
              className="rounded-lg border border-bronze px-3.5 py-2 text-xs text-ivory-muted hover:text-ivory"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleBulkImport()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-4 py-2 text-xs font-semibold text-ivory hover:bg-brand-600 disabled:opacity-40"
            >
              {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              Import Deals
            </button>
          </div>
        </div>
      )}

      {/* Deals List */}
      {deals.length === 0 ? (
        <div className="rounded-2xl border border-bronze-faint bg-canvas-soft/40 p-10 text-center space-y-2">
          <Sparkles className="w-7 h-7 mx-auto text-brand-500" />
          <p className="text-sm font-semibold text-ivory">No deals queued yet</p>
          <p className="text-xs text-ivory-muted max-w-md mx-auto">
            Add your buyer/client deals above with asking, target, and floor prices.
            PONDO AI will message them from your connected WhatsApp number and negotiate automatically.
          </p>
        </div>
      ) : (
        <div className="grid gap-3 md:grid-cols-2">
          {deals.map((d) => (
            <article
              key={d.id}
              className="rounded-2xl border border-bronze bg-canvas-soft/60 p-4 flex flex-col justify-between gap-3"
            >
              <div className="space-y-2">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="text-sm font-semibold text-ivory truncate">
                      {d.title}
                    </h3>
                    <p className="text-[11px] text-ivory-muted truncate">
                      {d.customer_name || 'Customer'} · +{d.customer_phone.replace(/^\+/, '')}
                    </p>
                  </div>
                  <span
                    className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${
                      STATUS_BADGES[d.status] ?? STATUS_BADGES.pending
                    }`}
                  >
                    {d.status}
                  </span>
                </div>

                <div className="grid grid-cols-3 gap-2 rounded-xl border border-bronze-faint bg-canvas-deep p-2.5 text-[11px]">
                  <div>
                    <span className="block text-[9px] uppercase text-ivory-faint">Asking</span>
                    <span className="font-semibold text-ivory">
                      {formatPrice(d.asking_price, d.currency)}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[9px] uppercase text-ivory-faint">Target</span>
                    <span className="font-semibold text-brand-600">
                      {formatPrice(d.target_price, d.currency)}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[9px] uppercase text-ivory-faint flex items-center gap-0.5">
                      <Shield className="w-2.5 h-2.5" /> Floor
                    </span>
                    <span className="font-semibold text-warning-400">
                      {formatPrice(d.floor_price, d.currency)}
                    </span>
                  </div>
                </div>

                {(d.current_offer != null || d.counter_offer != null) && (
                  <div className="flex flex-wrap gap-3 text-[11px]">
                    {d.current_offer != null && (
                      <span className="text-ivory-muted">
                        Buyer Offer:{' '}
                        <strong className="text-ivory">
                          {formatPrice(d.current_offer, d.currency)}
                        </strong>
                      </span>
                    )}
                    {d.counter_offer != null && (
                      <span className="text-ivory-muted">
                        AI Quote:{' '}
                        <strong className="text-success-400">
                          {formatPrice(d.counter_offer, d.currency)}
                        </strong>
                      </span>
                    )}
                  </div>
                )}

                {d.terms && (
                  <p className="text-[11px] text-ivory-faint line-clamp-2">
                    Terms: {d.terms}
                  </p>
                )}

                {d.last_note && (
                  <p className="text-[11px] text-ivory-muted bg-canvas-overlay rounded-lg px-2.5 py-1.5 border border-bronze-faint">
                    {d.last_note}
                  </p>
                )}
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-bronze-faint">
                <span className="inline-flex items-center gap-1 text-[10px] text-ivory-faint">
                  <Bot className="w-3 h-3 text-brand-500" />
                  {d.agent_name || 'Default Agent'}
                </span>

                <div className="flex items-center gap-2">
                  {d.conversation_id && (
                    <button
                      type="button"
                      onClick={() => onOpenConversation(d.conversation_id!)}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-bronze px-3 py-1.5 text-[11px] font-medium text-ivory hover:border-bronze-light"
                    >
                      <MessageCircle className="w-3 h-3" />
                      Open Chat
                    </button>
                  )}

                  {d.status === 'pending' && (
                    <button
                      type="button"
                      disabled={!connected || busyId === d.id}
                      onClick={() => void handleStart(d.id)}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-3 py-1.5 text-[11px] font-semibold text-ivory hover:bg-brand-600 disabled:opacity-40"
                    >
                      {busyId === d.id ? (
                        <Loader2 className="w-3 h-3 animate-spin" />
                      ) : (
                        <Send className="w-3 h-3" />
                      )}
                      Start Negotiation
                    </button>
                  )}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
