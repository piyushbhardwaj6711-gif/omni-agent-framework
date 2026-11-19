import { useCallback, useEffect, useMemo, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  AlertTriangle,
  CalendarDays,
  Check,
  ChevronDown,
  ClipboardCopy,
  ExternalLink,
  KeyRound,
  Loader2,
  Mail,
  MessageCircle,
  Phone,
  Plug,
  RefreshCw,
  Send,
  ShieldCheck,
  Table2,
  Unplug,
  X,
} from 'lucide-react';
import {
  listConnectors,
  getWhatsAppStatus,
  connectWhatsApp,
  disconnectWhatsApp,
  sendWhatsAppTestMessage,
} from '../../services/connectors';
import type { Connector, WhatsAppStatus } from '../../services/connectorTypes';
import type { Agent } from '../../services/agentTypes';
import { ApiError, api } from '../../services/api';
import { useAuth } from '../auth/AuthProvider';

const CATEGORY_ICONS: Record<string, typeof Plug> = {
  Messaging: MessageCircle,
  Email: Mail,
  Scheduling: CalendarDays,
  Voice: Phone,
  Data: Table2,
};

const STATUS_STYLES: Record<string, string> = {
  not_available: 'border-bronze-light bg-canvas-raised text-ivory-muted',
  not_configured: 'border-warning-600/40 bg-warning-100/50 text-warning-400',
  connected: 'border-success-600/40 bg-success-100/50 text-success-400',
};

function StatusBadge({ connector }: { connector: Connector }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider ${
        STATUS_STYLES[connector.status] ?? STATUS_STYLES.not_available
      }`}
    >
      <span className="w-1.5 h-1.5 rounded-full bg-current" />
      {connector.status_label}
    </span>
  );
}

// ---------------------------------------------------------------------------
// Clipboard helper
// ---------------------------------------------------------------------------

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Fallback: select the text so user can Ctrl+C
    }
  };

  return (
    <button
      type="button"
      onClick={copy}
      title="Copy to clipboard"
      className="inline-flex items-center gap-1 text-[10px] text-ivory-faint hover:text-ivory transition-colors"
    >
      {copied ? (
        <>
          <Check className="w-3 h-3 text-success-400" />
          <span className="text-success-400">Copied</span>
        </>
      ) : (
        <ClipboardCopy className="w-3 h-3" />
      )}
    </button>
  );
}

// ---------------------------------------------------------------------------
// WhatsApp Configuration Modal
// ---------------------------------------------------------------------------

function WhatsAppConfigModal({
  open,
  onClose,
  onConnected,
}: {
  open: boolean;
  onClose: () => void;
  onConnected: () => void;
}) {
  const [wabaId, setWabaId] = useState('');
  const [phoneNumberId, setPhoneNumberId] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [verifyToken, setVerifyToken] = useState('');
  const [appSecret, setAppSecret] = useState('');
  const [agentId, setAgentId] = useState('');
  const [agents, setAgents] = useState<Agent[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      api.listAgents().then(setAgents).catch(() => setAgents([]));
    }
  }, [open]);

  const handleConnect = async () => {
    if (!wabaId || !phoneNumberId || !accessToken) {
      setError('WABA ID, Phone Number ID, and Access Token are required.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await connectWhatsApp({
        waba_id: wabaId,
        phone_number_id: phoneNumberId,
        access_token: accessToken,
        verify_token: verifyToken || undefined,
        app_secret: appSecret || undefined,
        agent_id: agentId || undefined,
      });
      onConnected();
      onClose();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Failed to connect. Check your credentials and try again.',
      );
    } finally {
      setLoading(false);
    }
  };

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm">
      <motion.div
        initial={{ opacity: 0, scale: 0.95 }}
        animate={{ opacity: 1, scale: 1 }}
        exit={{ opacity: 0, scale: 0.95 }}
        className="w-full max-w-lg mx-4 rounded-2xl border border-bronze bg-canvas-overlay p-6 shadow-2xl"
      >
        <div className="flex items-center justify-between mb-5">
          <div className="flex items-center gap-2.5">
            <span className="w-9 h-9 rounded-xl border border-bronze bg-canvas-raised flex items-center justify-center">
              <MessageCircle className="w-4 h-4 text-success-400" />
            </span>
            <div>
              <h2 className="text-base font-semibold text-ivory">
                Connect WhatsApp Business
              </h2>
              <p className="text-[10px] text-ivory-faint">
                Meta Cloud API · Production
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-ivory-muted hover:text-ivory hover:bg-canvas-raised transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-3.5">
          <InputField
            label="WhatsApp Business Account ID *"
            placeholder="123456789012345"
            value={wabaId}
            onChange={setWabaId}
            hint="From Meta Business Suite → WhatsApp Manager → Account details"
          />
          <InputField
            label="Phone Number ID *"
            placeholder="109876543210123"
            value={phoneNumberId}
            onChange={setPhoneNumberId}
            hint="From Meta Business Suite → WhatsApp Manager → Phone numbers"
          />
          <InputField
            label="Permanent System User Access Token *"
            placeholder="EAAG..."
            value={accessToken}
            onChange={setAccessToken}
            type="password"
            hint="From Meta Business Suite → System Users → Generate token with whatsapp_business_messaging permission"
          />
          <InputField
            label="Webhook Verify Token"
            placeholder="auto-generated if empty"
            value={verifyToken}
            onChange={setVerifyToken}
            hint="Custom string for Meta to verify your webhook. Leave empty to auto-generate."
          />
          <InputField
            label="Meta App Secret"
            placeholder="Optional — for X-Hub-Signature-256 verification"
            value={appSecret}
            onChange={setAppSecret}
            type="password"
            hint="From Meta App Dashboard → Settings → Basic → App Secret"
          />

          {/* Agent selector */}
          <div>
            <label className="block text-[11px] font-medium text-ivory-muted mb-1">
              Bind PONDO AI Agent
            </label>
            <select
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-xs text-ivory outline-none focus:border-brand-500 transition-colors"
            >
              <option value="">— None (manual only) —</option>
              {agents.map((agent) => (
                <option key={agent.id} value={agent.id}>
                  {agent.name} ({agent.status})
                </option>
              ))}
            </select>
            <p className="mt-0.5 text-[10px] text-ivory-faint">
              Incoming WhatsApp messages will be routed to this agent for
              autonomous responses.
            </p>
          </div>
        </div>

        {error && (
          <div className="mt-4 flex items-start gap-2 rounded-lg border border-danger-600/40 bg-danger-100/40 px-3 py-2 text-xs text-danger-400">
            <AlertTriangle className="w-3.5 h-3.5 mt-0.5 shrink-0" />
            {error}
          </div>
        )}

        <div className="mt-5 flex items-center gap-3 justify-end">
          <button
            type="button"
            onClick={onClose}
            className="px-4 py-2 rounded-lg border border-bronze text-xs text-ivory-muted hover:text-ivory hover:border-bronze-light transition-colors"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={handleConnect}
            disabled={loading || !wabaId || !phoneNumberId || !accessToken}
            className="inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-brand-500 text-xs font-medium text-ivory hover:bg-brand-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            {loading ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                Verifying…
              </>
            ) : (
              <>
                <Plug className="w-3.5 h-3.5" />
                Connect
              </>
            )}
          </button>
        </div>
      </motion.div>
    </div>
  );
}

function InputField({
  label,
  placeholder,
  value,
  onChange,
  type = 'text',
  hint,
}: {
  label: string;
  placeholder: string;
  value: string;
  onChange: (v: string) => void;
  type?: string;
  hint?: string;
}) {
  return (
    <div>
      <label className="block text-[11px] font-medium text-ivory-muted mb-1">
        {label}
      </label>
      <input
        type={type}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-xs text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500 transition-colors"
      />
      {hint && (
        <p className="mt-0.5 text-[10px] text-ivory-faint">{hint}</p>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// WhatsApp Connected Panel (shows inside the connector card)
// ---------------------------------------------------------------------------

function WhatsAppConnectedPanel({
  waStatus,
  onDisconnect,
  onRefresh,
}: {
  waStatus: WhatsAppStatus;
  onDisconnect: () => void;
  onRefresh: () => void;
}) {
  const [testPhone, setTestPhone] = useState('');
  const [testMessage, setTestMessage] = useState(
    'Namaste! This is a test message from PONDO WhatsApp AI Connector.',
  );
  const [testLoading, setTestLoading] = useState(false);
  const [testResult, setTestResult] = useState<string | null>(null);
  const [disconnecting, setDisconnecting] = useState(false);

  const handleTest = async () => {
    if (!testPhone) return;
    setTestLoading(true);
    setTestResult(null);
    try {
      const res = await sendWhatsAppTestMessage({
        to_phone: testPhone,
        message: testMessage,
      });
      setTestResult(
        res.success
          ? `✅ Sent! Message ID: ${res.message_id}`
          : '❌ Failed to send test message.',
      );
    } catch (err) {
      setTestResult(
        `❌ ${err instanceof ApiError ? err.message : 'Failed to send test message.'}`,
      );
    } finally {
      setTestLoading(false);
    }
  };

  const handleDisconnect = async () => {
    if (!confirm('Disconnect WhatsApp? Inbound messages will stop being processed.'))
      return;
    setDisconnecting(true);
    try {
      await disconnectWhatsApp();
      onDisconnect();
    } catch {
      alert('Failed to disconnect.');
    } finally {
      setDisconnecting(false);
    }
  };

  return (
    <div className="mt-3 space-y-3 border-t border-bronze-faint pt-3">
      {/* Connection info */}
      <div className="space-y-2">
        <InfoRow label="Phone Number" value={waStatus.display_phone_number || '—'} />
        <InfoRow label="Verified Name" value={waStatus.verified_name || '—'} />
        <InfoRow label="WABA ID" value={waStatus.waba_id || '—'} />
        <InfoRow label="Phone Number ID" value={waStatus.phone_number_id || '—'} />
        {waStatus.agent_name && (
          <InfoRow label="Bound Agent" value={waStatus.agent_name} />
        )}
        {waStatus.last_webhook_at && (
          <InfoRow
            label="Last Webhook"
            value={new Date(waStatus.last_webhook_at).toLocaleString()}
          />
        )}
      </div>

      {/* Webhook URL */}
      <div className="rounded-lg border border-bronze-faint bg-canvas-deep p-2.5">
        <p className="text-[10px] uppercase tracking-wider text-ivory-faint mb-1">
          Webhook URL — Paste this in Meta App Dashboard
        </p>
        <div className="flex items-center gap-2">
          <code className="flex-1 text-[10px] text-peach-200 break-all">
            {waStatus.webhook_url}
          </code>
          <CopyButton text={waStatus.webhook_url} />
        </div>
      </div>

      {/* Verify Token */}
      {waStatus.verify_token && (
        <div className="rounded-lg border border-bronze-faint bg-canvas-deep p-2.5">
          <p className="text-[10px] uppercase tracking-wider text-ivory-faint mb-1">
            Verify Token
          </p>
          <div className="flex items-center gap-2">
            <code className="flex-1 text-[10px] text-peach-200 break-all">
              {waStatus.verify_token}
            </code>
            <CopyButton text={waStatus.verify_token} />
          </div>
        </div>
      )}

      {/* Test Message */}
      <div className="rounded-lg border border-bronze-faint bg-canvas-soft/50 p-2.5 space-y-2">
        <p className="text-[10px] uppercase tracking-wider text-ivory-faint">
          Send Test Message
        </p>
        <div className="flex gap-2">
          <input
            type="text"
            placeholder="+91XXXXXXXXXX"
            value={testPhone}
            onChange={(e) => setTestPhone(e.target.value)}
            className="flex-1 rounded-lg border border-bronze bg-canvas-deep px-2.5 py-1.5 text-[11px] text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500 transition-colors"
          />
          <button
            type="button"
            onClick={handleTest}
            disabled={testLoading || !testPhone}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-brand-500 text-[11px] font-medium text-ivory hover:bg-brand-600 disabled:opacity-40 transition-colors"
          >
            {testLoading ? (
              <Loader2 className="w-3 h-3 animate-spin" />
            ) : (
              <Send className="w-3 h-3" />
            )}
            Send
          </button>
        </div>
        <input
          type="text"
          placeholder="Custom message (optional)"
          value={testMessage}
          onChange={(e) => setTestMessage(e.target.value)}
          className="w-full rounded-lg border border-bronze bg-canvas-deep px-2.5 py-1.5 text-[11px] text-ivory placeholder:text-ivory-faint outline-none focus:border-brand-500 transition-colors"
        />
        {testResult && (
          <p className={`text-[11px] ${testResult.startsWith('✅') ? 'text-success-400' : 'text-danger-400'}`}>
            {testResult}
          </p>
        )}
      </div>

      {/* Actions */}
      <div className="flex items-center gap-2 pt-1">
        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-bronze text-[11px] text-ivory-muted hover:text-ivory hover:border-bronze-light transition-colors"
        >
          <RefreshCw className="w-3 h-3" />
          Refresh
        </button>
        <button
          type="button"
          onClick={handleDisconnect}
          disabled={disconnecting}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-danger-600/40 bg-danger-100/20 text-[11px] text-danger-400 hover:bg-danger-100/40 disabled:opacity-40 transition-colors"
        >
          {disconnecting ? (
            <Loader2 className="w-3 h-3 animate-spin" />
          ) : (
            <Unplug className="w-3 h-3" />
          )}
          Disconnect
        </button>
      </div>
    </div>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center gap-2 text-[11px]">
      <span className="text-ivory-faint w-28 shrink-0">{label}</span>
      <span className="text-ivory">{value}</span>
    </div>
  );
}

// ---------------------------------------------------------------------------
// Connector Card
// ---------------------------------------------------------------------------

function ConnectorCard({
  connector,
  expanded,
  onToggle,
  waStatus,
  onOpenConfig,
  onWhatsAppRefresh,
}: {
  connector: Connector;
  expanded: boolean;
  onToggle: () => void;
  waStatus: WhatsAppStatus | null;
  onOpenConfig: () => void;
  onWhatsAppRefresh: () => void;
}) {
  const Icon = CATEGORY_ICONS[connector.category] ?? Plug;
  const isWhatsApp = connector.id === 'whatsapp';
  const isConnected = isWhatsApp && waStatus?.connected;

  return (
    <article className="flex flex-col rounded-2xl border border-bronze bg-canvas-overlay p-4">
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="w-9 h-9 rounded-xl border border-bronze bg-canvas-raised flex items-center justify-center shrink-0">
            <Icon className="w-4 h-4 text-brand-400" />
          </span>
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-ivory truncate">
              {connector.name}
            </h2>
            <p className="text-[10px] text-ivory-faint">
              {connector.provider} · {connector.category}
            </p>
          </div>
        </div>
        <StatusBadge connector={connector} />
      </div>

      <p className="mt-3 text-xs leading-relaxed text-ivory-muted">
        {connector.description}
      </p>

      <p className="mt-2.5 flex items-start gap-1.5 text-[11px] text-ivory-faint">
        <KeyRound className="w-3 h-3 mt-0.5 shrink-0" />
        {connector.auth_type}
      </p>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {connector.capabilities.map((capability) => (
          <span
            key={capability}
            className="rounded-full border border-bronze px-2 py-0.5 text-[10px] text-ivory-muted"
          >
            {capability}
          </span>
        ))}
      </div>

      {!connector.available && connector.unavailable_reason && (
        <p className="mt-3 rounded-lg border border-bronze-faint bg-canvas-soft/50 px-2.5 py-2 text-[11px] leading-relaxed text-ivory-muted">
          {connector.unavailable_reason}
        </p>
      )}

      {/* WhatsApp: Configure / Connected panel */}
      {isWhatsApp && connector.available && (
        <div className="mt-3">
          {isConnected && waStatus ? (
            <WhatsAppConnectedPanel
              waStatus={waStatus}
              onDisconnect={onWhatsAppRefresh}
              onRefresh={onWhatsAppRefresh}
            />
          ) : (
            <button
              type="button"
              onClick={onOpenConfig}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-brand-500 text-xs font-medium text-ivory hover:bg-brand-600 transition-colors"
            >
              <Plug className="w-3.5 h-3.5" />
              Configure WhatsApp
            </button>
          )}
        </div>
      )}

      <div className="mt-auto border-t border-bronze-faint pt-2.5">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={expanded}
          className="inline-flex items-center gap-1.5 text-[11px] text-ivory-muted hover:text-ivory transition-colors"
        >
          Setup details
          <ChevronDown
            className={`w-3.5 h-3.5 transition-transform ${
              expanded ? 'rotate-180' : ''
            }`}
          />
        </button>

        {expanded && (
          <div className="mt-3 space-y-3">
            <div>
              <p className="text-[10px] uppercase tracking-wider text-ivory-faint">
                Required configuration
              </p>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {connector.required_configuration.map((name) => (
                  <code
                    key={name}
                    className="rounded border border-bronze-faint bg-canvas-deep px-1.5 py-0.5 text-[10px] text-peach-200"
                  >
                    {name}
                  </code>
                ))}
              </div>
              <p className="mt-1.5 text-[10px] text-ivory-faint">
                Names only. This page never reads, displays or stores values.
              </p>
            </div>

            {connector.scopes.length > 0 && (
              <div>
                <p className="text-[10px] uppercase tracking-wider text-ivory-faint">
                  Scopes
                </p>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {connector.scopes.map((scope) => (
                    <span
                      key={scope}
                      className="rounded-full border border-bronze px-2 py-0.5 text-[10px] text-ivory-muted"
                    >
                      {scope}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div>
              <p className="text-[10px] uppercase tracking-wider text-ivory-faint">
                Setup steps
              </p>
              <ol className="mt-1.5 list-decimal pl-4 space-y-1 text-[11px] leading-relaxed text-ivory-muted">
                {connector.setup_steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
            </div>

            <a
              href={connector.docs_url}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex items-center gap-1 text-[11px] text-peach-200 hover:text-peach-100 transition-colors"
            >
              Provider documentation
              <ExternalLink className="w-3 h-3" />
            </a>
          </div>
        )}
      </div>
    </article>
  );
}

// ---------------------------------------------------------------------------
// Main View
// ---------------------------------------------------------------------------

export default function ConnectorsView() {
  useAuth();
  const [connectors, setConnectors] = useState<Connector[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [activeCategory, setActiveCategory] = useState('All');

  // WhatsApp state
  const [waStatus, setWaStatus] = useState<WhatsAppStatus | null>(null);
  const [configModalOpen, setConfigModalOpen] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const catalog = await listConnectors();
      setConnectors(catalog.connectors);
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Could not load connectors. Check that the server is running.',
      );
    } finally {
      setLoading(false);
    }
  }, []);

  const loadWhatsAppStatus = useCallback(async () => {
    try {
      const status = await getWhatsAppStatus();
      setWaStatus(status);
    } catch {
      // WhatsApp status unavailable — ignore silently
      setWaStatus(null);
    }
  }, []);

  const refreshAll = useCallback(async () => {
    await Promise.all([load(), loadWhatsAppStatus()]);
  }, [load, loadWhatsAppStatus]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const categoryFilters = useMemo(
    () => ['All', ...Array.from(new Set((connectors ?? []).map((item) => item.category)))],
    [connectors],
  );

  const visibleConnectors = useMemo(
    () =>
      activeCategory === 'All'
        ? (connectors ?? [])
        : (connectors ?? []).filter((item) => item.category === activeCategory),
    [connectors, activeCategory],
  );

  const available = (connectors ?? []).filter((item) => item.available).length;
  const connected = (connectors ?? []).filter((item) => item.connected).length;
  const total = connectors?.length ?? 0;

  // Dynamic info banner
  const infoBanner = useMemo(() => {
    if (connected > 0) {
      return `${connected} integration${connected > 1 ? 's' : ''} connected. Webhook endpoints and credentials are secured.`;
    }
    if (available > 0) {
      return `${available} connector${available > 1 ? 's' : ''} available for configuration. Click "Configure" to connect your credentials.`;
    }
    return 'No integration is connected. Adapters, encrypted credential storage and webhook verification arrive with each provider\u2019s credentials — this page only shows the catalogue and setup requirements.';
  }, [connected, available]);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.2 }}
      className="max-w-5xl mx-auto pb-16"
    >
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-ivory tracking-tight">
            Connectors
          </h1>
          <p className="mt-1 text-sm text-ivory-muted">
            Manage integrations and connect PONDO to external channels.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refreshAll()}
          disabled={loading}
          aria-label="Refresh connectors"
          className="p-2 rounded-full border border-bronze text-ivory-muted hover:text-ivory hover:border-bronze-light disabled:opacity-40 transition-colors"
        >
          <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
        </button>
      </div>

      <div className="mt-4 flex items-start gap-2 rounded-xl border border-bronze bg-canvas-soft/60 px-3.5 py-2.5 text-[11px] leading-relaxed text-ivory-muted">
        <ShieldCheck className="w-3.5 h-3.5 mt-0.5 shrink-0 text-brand-400" />
        <p>{infoBanner}</p>
      </div>

      {connectors !== null && (
        <p className="mt-4 text-[11px] text-ivory-faint">
          {available} of {total} adapters available · {connected} connected
        </p>
      )}

      {loading && connectors === null && (
        <div className="mt-10 flex flex-col items-center gap-3 text-ivory-muted">
          <Loader2 className="w-6 h-6 animate-spin text-brand-500" />
          <p className="text-sm">Loading provider catalogue…</p>
        </div>
      )}

      {error && !loading && (
        <div className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger-600/40 bg-danger-100/40 px-3.5 py-3 text-xs text-danger-400">
          <span className="flex items-start gap-2">
            <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
            {error}
          </span>
          <button
            type="button"
            onClick={() => void refreshAll()}
            className="rounded-full border border-bronze px-3 py-1.5 text-ivory hover:border-bronze-light transition-colors"
          >
            Retry
          </button>
        </div>
      )}

      {connectors !== null && (
        <div
          role="group"
          aria-label="Filter connectors by category"
          className="mt-4 flex flex-wrap gap-1.5"
        >
          {categoryFilters.map((category) => {
            const active = category === activeCategory;
            return (
              <button
                key={category}
                type="button"
                onClick={() => setActiveCategory(category)}
                aria-pressed={active}
                className={`rounded-full border px-3 py-1 text-[11px] transition-colors ${
                  active
                    ? 'border-brand-500/60 bg-brand-500/15 text-ivory'
                    : 'border-bronze text-ivory-muted hover:border-bronze-light hover:text-ivory'
                }`}
              >
                {category}
              </button>
            );
          })}
        </div>
      )}

      {connectors !== null && (
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {visibleConnectors.map((connector) => (
            <ConnectorCard
              key={connector.id}
              connector={connector}
              expanded={expandedId === connector.id}
              onToggle={() =>
                setExpandedId((current) =>
                  current === connector.id ? null : connector.id,
                )
              }
              waStatus={connector.id === 'whatsapp' ? waStatus : null}
              onOpenConfig={() => setConfigModalOpen(true)}
              onWhatsAppRefresh={() => void refreshAll()}
            />
          ))}
        </div>
      )}

      <p className="mt-8 flex items-start gap-2 text-[11px] leading-relaxed text-ivory-faint">
        <Plug className="w-3.5 h-3.5 mt-0.5 shrink-0" />
        Agents can only use a connector once its adapter exists and the
        workspace has connected an account. Until then, connector-dependent
        capabilities stay unavailable and cannot be published.
      </p>

      {/* WhatsApp Config Modal */}
      <AnimatePresence>
        {configModalOpen && (
          <WhatsAppConfigModal
            open={configModalOpen}
            onClose={() => setConfigModalOpen(false)}
            onConnected={() => void refreshAll()}
          />
        )}
      </AnimatePresence>
    </motion.div>
  );
}
