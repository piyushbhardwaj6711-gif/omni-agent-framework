import { useRef, useState } from 'react';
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
import { formatDealPrice } from '../../domains/real-estate/utils';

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
  negotiating: 'border-brand-500/40 bg-brand-100 text-brand-800',
  agreed: 'border-success-600/40 bg-success-100 text-success-700',
  escalated: 'border-warning-600/40 bg-warning-100 text-warning-700',
  closed_won: 'border-success-600/50 bg-success-100 text-success-700',
  closed_lost: 'border-danger-600/40 bg-danger-100 text-danger-700',
};

const formatPrice = formatDealPrice;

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
  const [fieldErrors, setFieldErrors] = useState<{
    title?: string;
    phone?: string;
    asking?: string;
    target?: string;
    floor?: string;
  }>({});
  const [bulkRowErrors, setBulkRowErrors] = useState<
    { lineNumber: number; message: string }[]
  >([]);

  const titleRef = useRef<HTMLInputElement>(null);
  const phoneRef = useRef<HTMLInputElement>(null);
  const askingRef = useRef<HTMLInputElement>(null);
  const targetRef = useRef<HTMLInputElement>(null);
  const floorRef = useRef<HTMLInputElement>(null);
  const bulkTextareaRef = useRef<HTMLTextAreaElement>(null);

  const pendingCount = deals.filter((d) => d.status === 'pending').length;

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);

    const nextErrors: {
      title?: string;
      phone?: string;
      asking?: string;
      target?: string;
      floor?: string;
    } = {};

    const cleanTitle = title.trim();
    const cleanPhone = customerPhone.trim();
    const phoneDigits = cleanPhone.replace(/[^\d]/g, '');
    const asking = Number(askingPrice);
    const floor = Number(floorPrice);
    const hasTarget = targetPrice.trim().length > 0;
    const target = hasTarget ? Number(targetPrice) : asking;

    if (!cleanTitle) {
      nextErrors.title = 'Enter a deal or property title (for example: 3BHK Baner).';
    }
    if (!cleanPhone || cleanPhone === '+91' || phoneDigits.length < 8 || phoneDigits.length > 15) {
      nextErrors.phone =
        'Enter a valid WhatsApp number with country code (8–15 digits, e.g. +919822001122).';
    }
    if (!askingPrice.trim() || !Number.isFinite(asking) || asking <= 0) {
      nextErrors.asking = 'Enter an asking price above 0 using plain numbers (e.g. 9200000).';
    }
    if (!floorPrice.trim() || !Number.isFinite(floor) || floor <= 0) {
      nextErrors.floor = 'Enter a confidential minimum floor price above 0 (e.g. 8600000).';
    } else if (Number.isFinite(asking) && asking > 0 && floor > asking) {
      nextErrors.floor = 'Floor price cannot exceed the asking price.';
    }
    if (hasTarget) {
      if (!Number.isFinite(target) || target <= 0) {
        nextErrors.target = 'Target price must be a positive number.';
      } else if (Number.isFinite(asking) && asking > 0 && target > asking) {
        nextErrors.target = 'Target price cannot exceed the asking price.';
      } else if (Number.isFinite(floor) && floor > 0 && target < floor) {
        nextErrors.target = 'Target price must be at or above your floor price.';
      }
    }

    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors);
      setError('Please fix the highlighted deal fields before saving.');
      if (nextErrors.title) titleRef.current?.focus();
      else if (nextErrors.phone) phoneRef.current?.focus();
      else if (nextErrors.asking) askingRef.current?.focus();
      else if (nextErrors.target) targetRef.current?.focus();
      else if (nextErrors.floor) floorRef.current?.focus();
      return;
    }

    setFieldErrors({});
    setSaving(true);
    try {
      await createWhatsAppDeal({
        title: cleanTitle,
        customer_name: customerName.trim(),
        customer_phone: cleanPhone,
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
      setFieldErrors({});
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
    setBulkRowErrors([]);
    const rawLines = bulkText.split('\n');
    const nonEmptyLines = rawLines
      .map((raw, idx) => ({ raw: raw.trim(), lineNumber: idx + 1 }))
      .filter((entry) => entry.raw.length > 0);

    if (nonEmptyLines.length === 0) {
      const msg =
        'Line 1: Paste at least one CSV row — Name, +91Phone, Title, Asking, Floor[, Target, Terms].';
      setBulkRowErrors([{ lineNumber: 1, message: msg }]);
      setError(msg);
      bulkTextareaRef.current?.focus();
      return;
    }

    const rowErrors: { lineNumber: number; message: string }[] = [];
    const parsed: WhatsAppDealCreatePayload[] = [];

    for (const { raw, lineNumber } of nonEmptyLines) {
      const parts = raw.split(',').map((s) => s.trim());
      if (parts.length < 5) {
        rowErrors.push({
          lineNumber,
          message: `Line ${lineNumber}: Found ${parts.length} column(s); expected at least 5 (Name, +91Phone, Title, Asking, Floor).`,
        });
        continue;
      }

      const [cName, cPhone, dTitle, dAsk, dFloor, dTarget, ...restTerms] = parts;
      const phoneDigits = cPhone.replace(/[^\d]/g, '');
      const asking = Number(dAsk);
      const floor = Number(dFloor);
      const hasTarget = Boolean(dTarget);
      const target = hasTarget ? Number(dTarget) : asking;

      if (!cName) {
        rowErrors.push({ lineNumber, message: `Line ${lineNumber}: Customer Name is empty.` });
        continue;
      }
      if (!cPhone || phoneDigits.length < 8 || phoneDigits.length > 15) {
        rowErrors.push({
          lineNumber,
          message: `Line ${lineNumber}: Phone "${cPhone}" needs country code and 8–15 digits (e.g. +919822001122).`,
        });
        continue;
      }
      if (!dTitle) {
        rowErrors.push({ lineNumber, message: `Line ${lineNumber}: Deal Title is empty.` });
        continue;
      }
      if (!Number.isFinite(asking) || asking <= 0 || !Number.isFinite(floor) || floor <= 0) {
        rowErrors.push({
          lineNumber,
          message: `Line ${lineNumber}: Asking ("${dAsk}") and Floor ("${dFloor}") must be positive numbers without commas or ₹ symbols.`,
        });
        continue;
      }
      if (floor > asking) {
        rowErrors.push({
          lineNumber,
          message: `Line ${lineNumber}: Floor (${floor.toLocaleString()}) cannot exceed Asking (${asking.toLocaleString()}).`,
        });
        continue;
      }
      if (hasTarget && (!Number.isFinite(target) || target < floor || target > asking)) {
        rowErrors.push({
          lineNumber,
          message: `Line ${lineNumber}: Target ("${dTarget}") must sit between Floor (${floor.toLocaleString()}) and Asking (${asking.toLocaleString()}).`,
        });
        continue;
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

    if (rowErrors.length > 0) {
      setBulkRowErrors(rowErrors);
      setError(`${rowErrors.length} CSV row(s) need attention before importing.`);
      bulkTextareaRef.current?.focus();
      return;
    }

    setSaving(true);
    try {
      await bulkCreateWhatsAppDeals(parsed);
      setBulkText('');
      setBulkRowErrors([]);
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
      setNotice(res.review_id ? 'No message sent. Open Review messages to approve or reject this follow-up.' : 'Outreach sent from your connected WhatsApp number.');
      await onRefresh();
      if (!res.review_id && res.conversation_id) {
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
      const reviews = res.started.filter(item => item.review_id).length;
      setNotice(
        `Started ${res.started.length - reviews} negotiation(s) · ${reviews} awaiting approval in Review messages${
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
        <div className="rounded-xl border border-warning-600/45 bg-warning-100 px-3.5 py-3 flex flex-wrap items-center justify-between gap-2 text-xs font-medium text-warning-700">
          <span>
            Connect your WhatsApp Business number first so AI can initiate and
            negotiate deals from your number.
          </span>
          {onGoConnect && (
            <button
              type="button"
              onClick={onGoConnect}
              className="rounded-lg bg-brand-500 px-3.5 py-1.5 text-xs font-semibold text-ink hover:bg-brand-hover"
            >
              Connect WhatsApp
            </button>
          )}
        </div>
      )}

      {/* Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-semibold text-ivory flex items-center gap-2">
            <Briefcase className="w-4 h-4 text-brand-700" />
            Deals &amp; AI Negotiation Queue
          </h2>
          <p className="text-xs text-ivory-muted mt-0.5">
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
            className="inline-flex items-center gap-1.5 rounded-xl bg-brand-500 px-3.5 py-2 text-xs font-semibold text-ink hover:bg-brand-hover"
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
            className="inline-flex items-center gap-1.5 rounded-xl border border-bronze bg-canvas-overlay px-3 py-2 text-xs font-medium text-ivory hover:border-bronze-light"
          >
            <Upload className="w-3.5 h-3.5" />
            Bulk Import
          </button>

          {pendingCount > 0 && connected && (
            <button
              type="button"
              disabled={busyId === 'ALL'}
              onClick={() => void handleStartAll()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-success-600/45 bg-success-100/70 px-3 py-2 text-xs font-semibold text-success-700 hover:bg-success-100 disabled:opacity-40"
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
      <div className="rounded-xl border border-bronze-faint bg-canvas-soft/60 px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2 text-xs">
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
        <div role="alert" className="flex items-start gap-2 rounded-xl border border-danger-600/45 bg-danger-100/75 px-3.5 py-2.5 text-xs font-medium text-danger-700">
          <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {notice && (
        <div role="status" className="flex items-start gap-2 rounded-xl border border-success-600/45 bg-success-100/75 px-3.5 py-2.5 text-xs font-medium text-success-700">
          <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Add Single Deal Form */}
      {showForm && (
        <form
          noValidate
          onSubmit={(e) => void handleCreate(e)}
          className="rounded-2xl border border-bronze bg-canvas-soft/85 p-4 space-y-4 shadow-card"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-semibold text-ivory">New Deal for AI Negotiation</h3>
              <p className="text-xs text-ivory-muted">
                Fields marked with <span className="font-semibold text-ivory">*</span> are required. Plain INR digits without commas or currency symbols.
              </p>
            </div>
          </div>

          <div className="grid gap-3.5 sm:grid-cols-2">
            <div>
              <label htmlFor="deal-title" className="block text-xs font-semibold text-ivory mb-1">
                Deal / Property Title *
              </label>
              <input
                ref={titleRef}
                id="deal-title"
                type="text"
                name="pondo_deal_title"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                aria-invalid={Boolean(fieldErrors.title)}
                aria-describedby={fieldErrors.title ? 'deal-title-error' : 'deal-title-hint'}
                placeholder="e.g. 3BHK VTP Blue Waters Baner"
                value={title}
                onChange={(e) => {
                  setTitle(e.target.value);
                  if (fieldErrors.title) setFieldErrors((p) => ({ ...p, title: undefined }));
                }}
                className={`w-full rounded-lg border bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 ${
                  fieldErrors.title ? 'border-danger-600' : 'border-bronze'
                }`}
              />
              {fieldErrors.title ? (
                <p id="deal-title-error" role="alert" className="mt-1 text-xs font-medium text-danger-700">
                  {fieldErrors.title}
                </p>
              ) : (
                <p id="deal-title-hint" className="mt-1 text-xs text-ivory-muted">
                  Unit, project, or SKU the agent will quote.
                </p>
              )}
            </div>

            <div>
              <label htmlFor="deal-agent" className="block text-xs font-semibold text-ivory mb-1">
                Assign AI Agent
              </label>
              <select
                id="deal-agent"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory outline-none focus:border-brand-600"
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
              <label htmlFor="deal-customer" className="block text-xs font-semibold text-ivory mb-1">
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
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
              />
            </div>

            <div>
              <label htmlFor="deal-phone" className="block text-xs font-semibold text-ivory mb-1">
                Customer WhatsApp Number *
              </label>
              <input
                ref={phoneRef}
                id="deal-phone"
                type="tel"
                name="pondo_deal_customer_phone"
                autoComplete="off"
                data-lpignore="true"
                data-1p-ignore="true"
                data-form-type="other"
                aria-invalid={Boolean(fieldErrors.phone)}
                aria-describedby={fieldErrors.phone ? 'deal-phone-error' : 'deal-phone-hint'}
                placeholder="+919822001122"
                value={customerPhone}
                onChange={(e) => {
                  setCustomerPhone(e.target.value);
                  if (fieldErrors.phone) setFieldErrors((p) => ({ ...p, phone: undefined }));
                }}
                className={`w-full rounded-lg border bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 ${
                  fieldErrors.phone ? 'border-danger-600' : 'border-bronze'
                }`}
              />
              {fieldErrors.phone ? (
                <p id="deal-phone-error" role="alert" className="mt-1 text-xs font-medium text-danger-700">
                  {fieldErrors.phone}
                </p>
              ) : (
                <p id="deal-phone-hint" className="mt-1 text-xs text-ivory-muted">
                  Include country code (e.g. +919822001122).
                </p>
              )}
            </div>

            <div>
              <label htmlFor="deal-asking" className="block text-xs font-semibold text-ivory mb-1">
                Asking Price (INR) *
              </label>
              <input
                ref={askingRef}
                id="deal-asking"
                type="number"
                min={1}
                aria-invalid={Boolean(fieldErrors.asking)}
                aria-describedby={fieldErrors.asking ? 'deal-asking-error' : 'deal-asking-hint'}
                placeholder="9200000"
                value={askingPrice}
                onChange={(e) => {
                  setAskingPrice(e.target.value);
                  if (fieldErrors.asking) setFieldErrors((p) => ({ ...p, asking: undefined }));
                }}
                className={`w-full rounded-lg border bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 ${
                  fieldErrors.asking ? 'border-danger-600' : 'border-bronze'
                }`}
              />
              {fieldErrors.asking ? (
                <p id="deal-asking-error" role="alert" className="mt-1 text-xs font-medium text-danger-700">
                  {fieldErrors.asking}
                </p>
              ) : (
                <p id="deal-asking-hint" className="mt-1 text-xs text-ivory-muted">
                  Initial listed quote (digits only, e.g. 9200000 for ₹92L).
                </p>
              )}
            </div>

            <div>
              <label htmlFor="deal-target" className="block text-xs font-semibold text-ivory mb-1">
                Target Price (INR, optional)
              </label>
              <input
                ref={targetRef}
                id="deal-target"
                type="number"
                min={1}
                aria-invalid={Boolean(fieldErrors.target)}
                aria-describedby={fieldErrors.target ? 'deal-target-error' : 'deal-target-hint'}
                placeholder="8900000"
                value={targetPrice}
                onChange={(e) => {
                  setTargetPrice(e.target.value);
                  if (fieldErrors.target) setFieldErrors((p) => ({ ...p, target: undefined }));
                }}
                className={`w-full rounded-lg border bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 ${
                  fieldErrors.target ? 'border-danger-600' : 'border-bronze'
                }`}
              />
              {fieldErrors.target ? (
                <p id="deal-target-error" role="alert" className="mt-1 text-xs font-medium text-danger-700">
                  {fieldErrors.target}
                </p>
              ) : (
                <p id="deal-target-hint" className="mt-1 text-xs text-ivory-muted">
                  Preferred closing goal; defaults to asking price if left blank.
                </p>
              )}
            </div>

            <div>
              <label htmlFor="deal-floor" className="block text-xs font-semibold text-ivory mb-1">
                Confidential Floor / Min Price (INR) *
              </label>
              <input
                ref={floorRef}
                id="deal-floor"
                type="number"
                min={1}
                aria-invalid={Boolean(fieldErrors.floor)}
                aria-describedby={fieldErrors.floor ? 'deal-floor-error' : 'deal-floor-hint'}
                placeholder="8600000"
                value={floorPrice}
                onChange={(e) => {
                  setFloorPrice(e.target.value);
                  if (fieldErrors.floor) setFieldErrors((p) => ({ ...p, floor: undefined }));
                }}
                className={`w-full rounded-lg border bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 ${
                  fieldErrors.floor ? 'border-danger-600' : 'border-bronze'
                }`}
              />
              {fieldErrors.floor ? (
                <p id="deal-floor-error" role="alert" className="mt-1 text-xs font-medium text-danger-700">
                  {fieldErrors.floor}
                </p>
              ) : (
                <p id="deal-floor-hint" className="mt-1 text-xs text-ivory-muted">
                  Confidential guardrail: AI never concedes below or reveals this minimum price.
                </p>
              )}
            </div>

            <div>
              <label htmlFor="deal-terms" className="block text-xs font-semibold text-ivory mb-1">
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
                className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
              />
            </div>
          </div>

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={() => {
                setShowForm(false);
                setFieldErrors({});
                setError(null);
              }}
              className="rounded-lg border border-bronze px-3.5 py-2 text-xs font-medium text-ivory-muted hover:text-ivory"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={saving}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-4 py-2 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-40"
            >
              {saving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
              Save Deal
            </button>
          </div>
        </form>
      )}

      {/* Bulk Import Drawer */}
      {showBulk && (
        <div className="rounded-2xl border border-bronze bg-canvas-soft/85 p-4 space-y-3 shadow-card">
          <div>
            <h3 className="text-sm font-semibold text-ivory">
              Bulk Import Deals (CSV lines)
            </h3>
            <p className="text-xs text-ivory-muted mt-0.5">
              Paste one deal per line using plain numeric amounts (no commas inside numbers or ₹ symbols).
            </p>
          </div>

          <div
            id="deal-import-format"
            className="rounded-xl border border-bronze bg-canvas-overlay p-3 text-xs space-y-1.5"
          >
            <p className="font-semibold text-ivory">
              Column order (first 5 required, 6–7 optional):
            </p>
            <p className="font-mono text-brand-800 break-words">
              Name, +91Phone, Deal Title, Asking, Floor, Target, Terms
            </p>
            <p className="text-ivory-muted">
              Example:{' '}
              <code className="font-mono text-ivory break-all">
                Rohan Deshmukh, +919822001122, 3BHK Baner, 9200000, 8600000, 8900000, 20% booking token
              </code>
            </p>
          </div>

          <textarea
            ref={bulkTextareaRef}
            aria-label="Deals to import, one per line"
            aria-describedby="deal-import-format"
            aria-invalid={bulkRowErrors.length > 0}
            rows={5}
            value={bulkText}
            onChange={(e) => {
              setBulkText(e.target.value);
              if (bulkRowErrors.length > 0) setBulkRowErrors([]);
            }}
            placeholder="Rohan Deshmukh, +919822001122, 3BHK Baner, 9200000, 8600000, 8900000, 20% booking token"
            className={`w-full rounded-xl border bg-canvas-deep px-3 py-2.5 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600 ${
              bulkRowErrors.length > 0 ? 'border-danger-600' : 'border-bronze'
            }`}
          />

          {bulkRowErrors.length > 0 && (
            <div
              role="alert"
              className="rounded-xl border border-danger-500/45 bg-danger-100/75 p-3 space-y-1 text-xs text-danger-700"
            >
              <p className="font-semibold">Fix these CSV rows before importing:</p>
              <ul className="list-disc pl-4 space-y-0.5">
                {bulkRowErrors.slice(0, 6).map((item) => (
                  <li key={`${item.lineNumber}-${item.message}`}>{item.message}</li>
                ))}
              </ul>
              {bulkRowErrors.length > 6 && (
                <p className="font-medium">
                  +{bulkRowErrors.length - 6} additional row issue(s) below.
                </p>
              )}
            </div>
          )}

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => {
                setShowBulk(false);
                setBulkRowErrors([]);
                setError(null);
              }}
              className="rounded-lg border border-bronze px-3.5 py-2 text-xs font-medium text-ivory-muted hover:text-ivory"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleBulkImport()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-4 py-2 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-40"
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
                className="rounded-2xl border border-bronze bg-canvas-soft/80 p-4 flex flex-col justify-between gap-3"
              >
                <div className="space-y-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <h3 className="text-base font-semibold text-ivory truncate">
                        {d.title}
                      </h3>
                      <p className="text-xs text-ivory-muted truncate">
                        {d.customer_name || 'Customer'} · +{d.customer_phone.replace(/^\+/, '')}
                      </p>
                    </div>
                    <span
                      className={`shrink-0 rounded-full border px-2.5 py-0.5 text-xs font-semibold uppercase tracking-wide ${
                        STATUS_BADGES[d.status] ?? STATUS_BADGES.pending
                      }`}
                    >
                      {d.status}
                    </span>
                  </div>

                  <div className="grid grid-cols-3 gap-2 rounded-xl border border-bronze-faint bg-canvas-deep p-3 text-xs tabular-nums">
                    <div>
                      <span className="block text-xs font-medium uppercase text-ivory-muted">Asking</span>
                      <span className="font-semibold text-ivory">
                        {formatPrice(d.asking_price, d.currency)}
                      </span>
                    </div>
                    <div>
                      <span className="block text-xs font-medium uppercase text-ivory-muted">Target</span>
                      <span className="font-semibold text-brand-800">
                        {formatPrice(d.target_price, d.currency)}
                      </span>
                    </div>
                    <div>
                      <span className="text-xs font-medium uppercase text-ivory-muted flex items-center gap-1">
                        <Shield className="w-3 h-3" /> Floor
                      </span>
                      <span className="font-semibold text-warning-700">
                        {formatPrice(d.floor_price, d.currency)}
                      </span>
                    </div>
                  </div>

                  {(d.current_offer != null || d.counter_offer != null) && (
                    <div className="flex flex-wrap gap-3 text-xs tabular-nums">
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
                          <strong className="text-success-700">
                            {formatPrice(d.counter_offer, d.currency)}
                          </strong>
                        </span>
                      )}
                    </div>
                  )}

                  {d.terms && (
                    <p className="text-xs text-ivory-muted line-clamp-2">
                      Terms: {d.terms}
                    </p>
                  )}

                  {d.last_note && (
                    <p className="text-xs text-ivory-muted bg-canvas-overlay rounded-lg px-3 py-2 border border-bronze-faint">
                      {d.last_note}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-bronze-faint">
                  <span className="inline-flex items-center gap-1.5 text-xs text-ivory-muted">
                    <Bot className="w-3.5 h-3.5 text-brand-700" />
                    {d.agent_name || 'Default Agent'}
                  </span>

                  <div className="flex items-center gap-2">
                    {d.conversation_id && (
                      <button
                        type="button"
                        onClick={() => onOpenConversation(d.conversation_id!)}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-bronze bg-canvas-overlay px-3 py-1.5 text-xs font-medium text-ivory hover:border-bronze-light"
                      >
                        <MessageCircle className="w-3.5 h-3.5" />
                        Open Chat
                      </button>
                    )}

                    {d.status === 'pending' && (
                      <button
                        type="button"
                        disabled={!connected || busyId === d.id}
                        onClick={() => void handleStart(d.id)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-3 py-1.5 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-50"
                      >
                        {busyId === d.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Send className="w-3.5 h-3.5" />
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
