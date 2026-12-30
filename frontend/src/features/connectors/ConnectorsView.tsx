import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import ModalSurface from '../../shared/components/ModalSurface';
import ViewSkeleton from '../../shared/components/ViewSkeleton';
import {
  AlertTriangle,
  Bot,
  CalendarDays,
  Check,
  ChevronDown,
  ClipboardCopy,
  ExternalLink,
  Inbox,
  KeyRound,
  Loader2,
  Mail,
  MessageCircle,
  PauseCircle,
  Phone,
  Plug,
  QrCode,
  RefreshCw,
  Send,
  ShieldCheck,
  Table2,
  Unplug,
  UserCheck,
  X,
} from 'lucide-react';
import {
  listConnectors,
  getWhatsAppStatus,
  connectWhatsApp,
  connectWhatsAppFromEnv,
  startWhatsAppBridge,
  getWhatsAppBridgeStatus,
  startWhatsAppEmbeddedSignup,
  completeWhatsAppEmbeddedSignup,
  updateWhatsAppSettings,
  disconnectWhatsApp,
  sendWhatsAppTestMessage,
} from '../../services/connectors';
import type {
  Connector,
  WhatsAppBridgeStatusResult,
  WhatsAppEmbeddedSignupStartResult,
  WhatsAppStatus,
} from '../../services/connectorTypes';
import type { Agent } from '../../services/agentTypes';
import { ApiError, api } from '../../services/api';
import { useAuth } from '../auth/AuthProvider';
import type { View } from '../../shared/components/Sidebar';
import SuccessCheck from '../../shared/components/SuccessCheck';
import Reveal from '../../shared/components/Reveal';

import { advanced } from '../../studio';
const CATEGORY_ICONS: Record<string, typeof Plug> = {
  Messaging: MessageCircle,
  Email: Mail,
  Scheduling: CalendarDays,
  Voice: Phone,
  Data: Table2,
};

const STATUS_STYLES: Record<string, string> = {
  not_available: 'border-bronze-light bg-canvas-raised text-ivory-muted',
  not_configured: 'border-warning-600/40 bg-warning-100/75 text-warning-700',
  connected: 'border-success-600/40 bg-success-100/75 text-success-700',
  reconnecting: 'border-warning-600/45 bg-warning-100/80 text-warning-700',
  error: 'border-danger-600/45 bg-danger-100/80 text-danger-700',
};

const COUNTRY_CODES = [
  { code: '+91', label: 'India (+91)' },
  { code: '+1', label: 'USA / Canada (+1)' },
  { code: '+44', label: 'UK (+44)' },
  { code: '+971', label: 'UAE (+971)' },
  { code: '+65', label: 'Singapore (+65)' },
  { code: '+61', label: 'Australia (+61)' },
];

declare global {
  interface Window {
    FB?: {
      init: (cfg: Record<string, unknown>) => void;
      login: (
        cb: (res: { authResponse?: { code?: string }; status?: string }) => void,
        opts: Record<string, unknown>,
      ) => void;
    };
  }
}

function StatusBadge({ connector }: { connector: Connector }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${
        STATUS_STYLES[connector.status] ?? STATUS_STYLES.not_available
      }`}
    >
      {connector.status === 'reconnecting' ? (
        <Loader2 className="w-3 h-3 animate-spin" aria-hidden="true" />
      ) : (
        <span
          className={`w-1.5 h-1.5 rounded-full bg-current ${
            connector.status === 'connected' ? 'status-dot-live' : ''
          }`}
        />
      )}
      {connector.status_label}
    </span>
  );
}

function CopyButton({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard fallback ignored
    }
  };

  return (
    <button
      type="button"
      onClick={copy}
      title="Copy to clipboard"
      className="inline-flex items-center gap-1 text-xs font-medium text-ivory-muted hover:text-ivory transition-colors"
    >
      {copied ? (
        <>
          <Check className="w-3.5 h-3.5 text-success-700" />
          <span className="text-success-700">Copied</span>
        </>
      ) : (
        <ClipboardCopy className="w-3.5 h-3.5" />
      )}
    </button>
  );
}

// ---------------------------------------------------------------------------
// Number-First WhatsApp Connection Modal (with Meta Embedded Signup)
// ---------------------------------------------------------------------------

function WhatsAppConfigModal({
  onClose,
  onConnected,
  allowPersonal = false,
  envCredentialsAvailable = false,
}: {
  onClose: () => void;
  onConnected: () => void;
  envCredentialsAvailable?: boolean;
  allowPersonal?: boolean;
}) {
  const [step, setStep] = useState<'phone' | 'bridge' | 'env' | 'oauth' | 'advanced'>('phone');
  const [countryCode, setCountryCode] = useState('+91');
  const [phoneNumber, setPhoneNumber] = useState('');
  const [agentId, setAgentId] = useState('');
  const [agents, setAgents] = useState<Agent[]>([]);
  const [startInfo, setStartInfo] = useState<WhatsAppEmbeddedSignupStartResult | null>(null);
  const [bridgeInfo, setBridgeInfo] = useState<WhatsAppBridgeStatusResult | null>(null);
  const [lastBridgeMode, setLastBridgeMode] = useState<'pairing' | 'qr'>('pairing');
  const [copiedCode, setCopiedCode] = useState(false);

  // Advanced / System User Token credentials (shown only if Embedded Signup is unconfigured or chosen explicitly)
  const [wabaId, setWabaId] = useState('');
  const [phoneNumberId, setPhoneNumberId] = useState('');
  const [accessToken, setAccessToken] = useState('');
  const [verifyToken, setVerifyToken] = useState('');
  const [appSecret, setAppSecret] = useState('');

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setStep('phone');
    setError(null);
    setStartInfo(null);
    setBridgeInfo(null);
    api.listAgents().then(setAgents).catch(() => setAgents([]));
  }, []);

  useEffect(() => {
    if (step !== 'bridge' || bridgeInfo?.connected) return;
    let active = true;
    let polling = false;
    const timer = setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const st = await getWhatsAppBridgeStatus();
        if (!active) return;
        setBridgeInfo(st);
        if (st.last_error && !st.pairing_code && !st.qr_data_url) {
          setError(st.last_error);
        } else if (st.status === 'connecting' || st.status === 'qr_ready' || st.status === 'pairing_ready') {
          setError(null);
        }
        if (st.connected) {
          onConnected();
          onClose();
        }
      } catch (err) {
        if (active) setError(err instanceof ApiError ? err.message : 'Checking WhatsApp connection…');
      } finally {
        polling = false;
      }
    }, 1500);
    return () => { active = false; clearInterval(timer); };
  }, [step, bridgeInfo?.connected, onConnected, onClose]);

  const handleModalEnvConnect = async () => {
    setLoading(true);
    setError(null);
    try {
      await connectWhatsAppFromEnv(agentId || undefined);
      onConnected();
      onClose();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Failed to connect using server .env credentials.',
      );
    } finally {
      setLoading(false);
    }
  };

  const handleStartPersonalBridge = async (mode: 'pairing' | 'qr' = 'pairing') => {
    setLastBridgeMode(mode);
    const clean = phoneNumber.replace(/\D/g, '');
    const cc = countryCode.replace(/\D/g, '');
    const international = phoneNumber.trim().startsWith('+') || (clean.length > 10 && clean.startsWith(cc));
    const fullNumber = international ? `+${clean}` : `+${cc}${clean}`;
    if (mode === 'pairing' && clean.length < 8) {
      setError('Enter your 10-digit WhatsApp number to get an 8-digit pairing code (or use QR mode).');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const res = await startWhatsAppBridge({
        phone_number: clean.length >= 8 ? fullNumber : '',
        mode,
        agent_id: agentId || undefined,
        reset: true,
      });
      setBridgeInfo(res);
      setStep('bridge');
      if (res.connected) {
        onConnected();
        onClose();
      }
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Could not start WhatsApp linking right now. Please try again.',
      );
    } finally {
      setLoading(false);
    }
  };

  const handleContinuePhone = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await startWhatsAppEmbeddedSignup({
        country_code: countryCode,
        phone_number: phoneNumber,
        agent_id: agentId || undefined,
      });
      setStartInfo(res);
      setStep('oauth');
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.message
          : 'Please enter a valid WhatsApp Business phone number.',
      );
    } finally {
      setLoading(false);
    }
  };

  const [sdkLoading, setSdkLoading] = useState(false);
  const handleLaunchMetaEmbeddedSignup = () => {
    if (loading || sdkLoading) return;
    if (!startInfo?.meta_app_id || !startInfo?.embedded_signup_config_id) {
      setError('Meta Embedded Signup is not configured on this server.');
      return;
    }

    const launchSdk = () => {
      if (!window.FB) {
        setError('Meta SDK failed to load. Check network or ad-blocker settings.');
        return;
      }
      window.FB.init({
        appId: startInfo.meta_app_id,
        autoLogAppEvents: true,
        xfbml: true,
        version: 'v21.0',
      });

      let capturedWabaId = '';
      let capturedPhoneId = '';

      const onMsg = (event: MessageEvent) => {
        if (event.origin !== 'https://www.facebook.com' && event.origin !== 'https://web.facebook.com') {
          return;
        }
        try {
          const parsed = typeof event.data === 'string' ? JSON.parse(event.data) : event.data;
          if (parsed?.type === 'WA_EMBEDDED_SIGNUP' && parsed?.event === 'FINISH') {
            capturedWabaId = parsed.data?.waba_id || '';
            capturedPhoneId = parsed.data?.phone_number_id || '';
          }
        } catch {
          // Ignore non-JSON postMessages
        }
      };
      window.addEventListener('message', onMsg);

      window.FB.login(
        async (response) => {
          window.removeEventListener('message', onMsg);
          const code = response?.authResponse?.code;
          if (!code) {
            setError('Meta authorization was cancelled or did not return an auth code.');
            return;
          }
          if (!capturedWabaId) {
            setError('Did not receive WhatsApp Business Account ID from Meta Embedded Signup.');
            return;
          }
          setLoading(true);
          setError(null);
          try {
            await completeWhatsAppEmbeddedSignup({
              state_nonce: startInfo.state_nonce,
              code,
              waba_id: capturedWabaId,
              phone_number_id: capturedPhoneId || undefined,
              agent_id: agentId || undefined,
            });
            onConnected();
            onClose();
          } catch (err) {
            setError(err instanceof ApiError ? err.message : 'Failed to complete Meta signup.');
          } finally {
            setLoading(false);
          }
        },
        {
          config_id: startInfo.embedded_signup_config_id,
          response_type: 'code',
          override_default_response_type: true,
          extras: { setup: {}, featureType: '', sessionInfoVersion: '2' },
        },
      );
    };

    if (window.FB) {
      launchSdk();
      return;
    }

    const existingScript = document.querySelector<HTMLScriptElement>('script[src="https://connect.facebook.net/en_US/sdk.js"]');
    if (existingScript) {
      setSdkLoading(true);
      existingScript.addEventListener('load', () => {
        setSdkLoading(false);
        launchSdk();
      }, { once: true });
      return;
    }

    setSdkLoading(true);
    const script = document.createElement('script');
    script.src = 'https://connect.facebook.net/en_US/sdk.js';
    script.async = true;
    script.defer = true;
    script.crossOrigin = 'anonymous';
    script.onload = () => {
      setSdkLoading(false);
      launchSdk();
    };
    script.onerror = () => {
      setSdkLoading(false);
      setError('Unable to load Meta SDK (connect.facebook.net).');
    };
    document.body.appendChild(script);
  };

  const handleAdvancedConnect = async () => {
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
          : 'Failed to verify credentials with Meta Cloud API.',
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.2, ease: 'easeOut' }}
      className="fixed inset-0 flex items-center justify-center bg-ink/35 p-3 sm:p-6"
    >
      <motion.div
        initial={{ opacity: 0, scale: 0.97, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        exit={{ opacity: 0, scale: 0.98, y: 6 }}
        transition={{ duration: 0.24, ease: [0.22, 1, 0.36, 1] }}
        className="w-full max-w-lg rounded-2xl border border-bronze bg-canvas-overlay p-4 sm:p-6 shadow-2xl max-h-[90vh] supports-[height:90dvh]:max-h-[90dvh] overflow-y-auto"
      >
        <div className="flex items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-2.5 min-w-0">
            <span className="w-9 h-9 shrink-0 rounded-xl border border-bronze bg-canvas-raised flex items-center justify-center">
              <MessageCircle className="w-4 h-4 text-success-700" />
            </span>
            <div className="min-w-0">
              <h2 className="text-base font-semibold leading-tight text-ivory">
                Connect your WhatsApp
              </h2>
              <p className="text-xs text-ivory-muted">
                {step === 'phone' || step === 'bridge'
                  ? 'Phone Number, 8-Digit Code, or QR Scan'
                  : step === 'env'
                    ? 'Server .env API Credentials'
                    : 'Official Meta WhatsApp Business Platform'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close WhatsApp setup"
            className="grid h-10 w-10 shrink-0 place-items-center rounded-xl border border-bronze text-ivory-muted transition-colors hover:bg-canvas-raised hover:text-ivory"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Always-accessible mode switcher */}
        <div role="group" aria-label="Connection method" className="mb-4 grid grid-cols-2 sm:flex gap-1.5 rounded-xl border border-bronze bg-canvas-soft p-1 text-xs">
          <button
            aria-pressed={step === 'phone' || step === 'bridge'}
            type="button"
            onClick={() => {
              setError(null);
              setStep('phone');
            }}
            className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 font-semibold transition-colors ${
              step === 'phone' || step === 'bridge'
                ? 'bg-brand-500 text-ink'
                : 'text-ivory-muted hover:text-ivory'
            }`}
          >
            <QrCode className="w-3.5 h-3.5" />
            {allowPersonal ? "Number / QR" : "Business number"}
          </button>
          {envCredentialsAvailable && (
            <button
              aria-pressed={step === 'env'}
              type="button"
              onClick={() => {
                setError(null);
                setStep('env');
              }}
              className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 font-semibold transition-colors ${
                step === 'env'
                  ? 'bg-brand-500 text-ink'
                  : 'text-ivory-muted hover:text-ivory'
              }`}
            >
              <KeyRound className="w-3.5 h-3.5" />
              .env Keys
            </button>
          )}
          <button
            aria-pressed={step === 'advanced' || step === 'oauth'}
            type="button"
            onClick={() => {
              setError(null);
              setStep('advanced');
            }}
            className={`flex-1 inline-flex items-center justify-center gap-1.5 rounded-lg px-2.5 py-1.5 font-semibold transition-colors ${
              step === 'advanced' || step === 'oauth'
                ? 'bg-brand-500 text-ink'
                : 'text-ivory-muted hover:text-ivory'
            }`}
          >
            <ShieldCheck className="w-3.5 h-3.5" />
            Meta Official
          </button>
        </div>

        {/* STEP 1: Number-first minimal screen */}
        {step === 'phone' && (
          <div className="space-y-4">
            <p className="text-xs leading-relaxed text-ivory-muted">
              Enter your WhatsApp Business number to get started. PONDO will
              guide you through the secure connection process.
            </p>

            <div className="flex flex-col gap-2 sm:flex-row">
              <div className="w-full sm:w-36 shrink-0">
                <label htmlFor="wa-country" className="mb-1.5 block text-xs font-medium text-ivory">
                  Country
                </label>
                <select
                  id="wa-country"
                  value={countryCode}
                  onChange={(e) => setCountryCode(e.target.value)}
                  className="form-control"
                >
                  {COUNTRY_CODES.map((c) => (
                    <option key={c.code} value={c.code}>
                      {c.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="flex-1 min-w-0">
                <label htmlFor="wa-number" className="mb-1.5 block text-xs font-medium text-ivory">
                  WhatsApp Business Number
                </label>
                <input
                  id="wa-number"
                  type="tel"
                  placeholder="9876543210"
                  value={phoneNumber}
                  onChange={(e) => setPhoneNumber(e.target.value)}
                  className="form-control"
                />
              </div>
            </div>

            <div>
              <label htmlFor="wa-agent" className="mb-1.5 block text-xs font-medium text-ivory">
                Assign AI Agent (optional)
              </label>
              <select
                id="wa-agent"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="form-control"
              >
                <option value="">Default PONDO Sales Agent</option>
                {agents.map((ag) => (
                  <option key={ag.id} value={ag.id}>
                    {ag.name} ({ag.status})
                  </option>
                ))}
              </select>
            </div>

            {error && (
              <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger-600/45 bg-danger-100 px-3 py-2 text-xs font-medium text-danger-700">
                <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                {error}
              </div>
            )}

            <div className="space-y-3 pt-2">
              <div className="flex flex-wrap items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="px-3.5 py-2 rounded-lg border border-bronze text-xs font-medium text-ivory-muted hover:text-ivory"
                >
                  Cancel
                </button>
{allowPersonal && <> <p role="alert" className="font-semibold text-danger-700">DEMO / DISPOSABLE SIM ONLY — NEVER CONNECT PRIMARY BUSINESS NUMBER</p>
                <button
                  type="button"
                  onClick={() => void handleStartPersonalBridge('qr')}
                  disabled={loading}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-brand-600/50 bg-brand-100 text-xs font-semibold text-brand-800 hover:bg-brand-200/70 disabled:opacity-40"
                >
                  <QrCode className="w-3.5 h-3.5" />
                  Scan QR Code
                </button>
                <button
                  type="button"
                  onClick={() => void handleStartPersonalBridge('pairing')}
                  disabled={loading || !phoneNumber.trim()}
                  className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-brand-500 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-40 ${
                    loading ? 'soft-pulse' : ''
                  }`}
                >
                  {loading ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <Phone className="w-3.5 h-3.5" />
                  )}
                  Get 8-Digit Code
                </button></>}
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => void handleContinuePhone()}
                  disabled={loading || !phoneNumber.trim()}
                  className="text-ivory-muted hover:text-ivory underline disabled:opacity-40"
                >
                  Continue with Meta
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setError(null);
                    setStep('advanced');
                  }}
                  className="text-ivory-muted hover:text-ivory underline"
                >
                  Use Meta System User Credentials
                </button>
              </div>
            </div>
          </div>
        )}

        {/* STEP 1B: Personal WhatsApp 8-Digit Pairing Code OR QR Scan (kept strictly separate so WA never rejects the socket) */}
        {step === 'bridge' && (
          <div className="space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="inline-flex rounded-lg border border-bronze bg-canvas-deep p-0.5 text-xs">
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => void handleStartPersonalBridge('qr')}
                  className={`rounded-md px-3 py-1 font-semibold transition-colors ${
                    lastBridgeMode === 'qr'
                      ? 'bg-brand-500 text-ink'
                      : 'text-ivory-muted hover:text-ivory'
                  }`}
                >
                  Scan QR Code
                </button>
                <button
                  type="button"
                  disabled={loading || phoneNumber.replace(/\D/g, '').length < 8}
                  onClick={() => void handleStartPersonalBridge('pairing')}
                  className={`rounded-md px-3 py-1 font-semibold transition-colors disabled:opacity-40 ${
                    lastBridgeMode === 'pairing'
                      ? 'bg-brand-500 text-ink'
                      : 'text-ivory-muted hover:text-ivory'
                  }`}
                >
                  8-Digit Link Code
                </button>
              </div>
              <span className="text-xs font-medium text-ivory-muted">Linked Devices</span>
            </div>

            <div className="rounded-xl border border-warning-600/45 bg-warning-100 px-3.5 py-2.5 text-xs font-medium text-warning-700 leading-relaxed">
              DEMO / DISPOSABLE SIM ONLY — NEVER CONNECT PRIMARY BUSINESS NUMBER
            </div>

            {bridgeInfo?.pairing_code && lastBridgeMode === 'pairing' && (
              <div className="rounded-xl border border-brand-500/40 bg-canvas-soft p-4 text-center space-y-2">
                <p className="text-xs font-semibold uppercase tracking-wider text-ivory-muted">
                  8-Digit WhatsApp Link Code
                </p>
                <div className="flex items-center justify-center gap-2">
                  <span className="font-mono text-2xl font-bold tracking-[0.22em] text-brand-800">
                    {bridgeInfo.pairing_code}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      void navigator.clipboard?.writeText(bridgeInfo.pairing_code || '');
                      setCopiedCode(true);
                      setTimeout(() => setCopiedCode(false), 1800);
                    }}
                    className="rounded-lg border border-bronze px-2.5 py-1 text-xs text-ivory-muted hover:text-ivory"
                    title="Copy code"
                  >
                    {copiedCode ? <Check className="w-3.5 h-3.5 text-success-700" /> : <ClipboardCopy className="w-3.5 h-3.5" />}
                  </button>
                </div>
                <p className="text-xs text-ivory-muted">
                  On your phone: Open <strong>WhatsApp -&gt; Linked Devices -&gt; Link a Device -&gt; Link with phone number instead</strong>, then enter this code.
                </p>
              </div>
            )}

            {bridgeInfo?.qr_data_url &&
              /^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(bridgeInfo.qr_data_url) &&
              lastBridgeMode === 'qr' && (
              <div className="rounded-xl border border-bronze bg-canvas-soft p-4 flex flex-col items-center gap-2 text-center">
                <p className="text-xs font-semibold text-ivory">
                  Scan this QR code in WhatsApp:
                </p>
                <img
                  src={bridgeInfo.qr_data_url}
                  alt="WhatsApp Link QR Code"
                  className="w-48 h-48 rounded-lg bg-white p-2 border border-bronze"
                />
                <p className="text-xs text-ivory-muted">
                  WhatsApp -&gt; Linked Devices -&gt; Link a Device -&gt; Point phone camera here.
                </p>
              </div>
            )}

            {(bridgeInfo?.status === 'connecting' || bridgeInfo?.status === 'reconnecting') && (
              <div className="rounded-xl border border-brand-500/45 bg-brand-100 p-5 flex items-center justify-center gap-2.5 text-xs font-semibold text-brand-800">
                <Loader2 className="w-4 h-4 animate-spin" />
                Connecting your WhatsApp account…
              </div>
            )}

            {!bridgeInfo?.pairing_code &&
              !bridgeInfo?.qr_data_url &&
              bridgeInfo?.status !== 'connecting' &&
              bridgeInfo?.status !== 'reconnecting' &&
              bridgeInfo?.status !== 'expired' &&
              bridgeInfo?.status !== 'error' && (
                <div className="rounded-xl border border-bronze bg-canvas-soft p-5 flex items-center justify-center gap-2 text-xs text-ivory-muted">
                  <Loader2 className="w-4 h-4 animate-spin text-brand-700" />
                  Waiting for WhatsApp pairing code / QR...
                </div>
              )}

            {error && (
              <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger-600/45 bg-danger-100 px-3 py-2 text-xs font-medium text-danger-700">
                <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                {error}
              </div>
            )}

            <div className="flex items-center justify-between pt-1">
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  setStep('phone');
                }}
                className="text-xs font-medium text-ivory-muted hover:text-ivory"
              >
                ← Back
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void handleStartPersonalBridge(lastBridgeMode)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-bronze px-3 py-1.5 text-xs font-medium text-ivory hover:border-brand-600"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
                Refresh Code
              </button>
            </div>
          </div>
        )}

        {/* STEP 1C: Server .env Quick Connect (switchable cleanly back to Number / QR anytime) */}
        {step === 'env' && (
          <div className="space-y-4">
            <div className="rounded-xl border border-bronze bg-canvas-soft p-3.5 space-y-1.5">
              <p className="text-xs font-semibold text-ivory">
                Connect with Server API Keys (.env)
              </p>
              <p className="text-xs leading-relaxed text-ivory-muted">
                Uses the Meta Cloud API token, Phone Number ID, and WABA ID already configured in your backend <code>.env</code> file. You can switch back to Number / QR anytime.
              </p>
            </div>

            <div>
              <label htmlFor="wa-env-agent" className="mb-1.5 block text-xs font-medium text-ivory">
                Bind AI Agent (optional)
              </label>
              <select
                id="wa-env-agent"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="form-control"
              >
                <option value="">Default PONDO Sales Agent</option>
                {agents.map((ag) => (
                  <option key={ag.id} value={ag.id}>
                    {ag.name} ({ag.status})
                  </option>
                ))}
              </select>
            </div>

            {error && (
              <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger-600/45 bg-danger-100 px-3 py-2 text-xs font-medium text-danger-700">
                <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                {error}
              </div>
            )}

            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  setStep('phone');
                }}
                className="text-xs font-medium text-ivory-muted hover:text-ivory"
              >
                ← Use Number / QR instead
              </button>
              <button
                type="button"
                disabled={loading}
                onClick={() => void handleModalEnvConnect()}
                className="inline-flex items-center gap-2 rounded-lg bg-brand-500 px-4 py-2 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-40"
              >
                {loading ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <KeyRound className="w-3.5 h-3.5" />}
                Connect Using .env Keys
              </button>
            </div>
          </div>
        )}

        {/* STEP 2: Meta Embedded Signup OAuth */}
        {step === 'oauth' && startInfo && (
          <div className="space-y-4">
            <div className="rounded-xl border border-bronze bg-canvas-soft p-3.5 space-y-1.5">
              <p className="text-xs font-semibold text-ivory">
                Number entered: <span className="font-mono">{startInfo.normalized_phone}</span>
              </p>
              <p className="text-xs text-ivory-muted leading-relaxed">
                {startInfo.message}
              </p>
            </div>

            {startInfo.embedded_signup_available ? (
              <button
                type="button"
                disabled={loading}
                onClick={handleLaunchMetaEmbeddedSignup}
                className={`w-full inline-flex items-center justify-center gap-2 rounded-xl bg-brand-500 px-4 py-2.5 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-40 ${
                  loading ? 'soft-pulse' : ''
                }`}
              >
                {loading ? (
                  <Loader2 className="w-4 h-4 animate-spin" />
                ) : (
                  <ExternalLink className="w-4 h-4" />
                )}
                Continue with Meta Business Login
              </button>
            ) : (
              <div className="space-y-3 rounded-xl border border-warning-600/45 bg-warning-100 p-3.5">
                <p className="text-xs font-medium text-warning-700 leading-relaxed">
                  Meta Embedded Signup OAuth requires your Meta App ID &amp;
                  Configuration ID on the backend. Until configured, authorized
                  administrators can connect directly with Meta System User
                  credentials.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    setError(null);
                    setStep('advanced');
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-bronze bg-canvas-overlay px-3 py-1.5 text-xs font-semibold text-ivory hover:border-bronze-light"
                >
                  <KeyRound className="w-3.5 h-3.5" />
                  Enter Meta Cloud API Credentials
                </button>
              </div>
            )}

            {error && (
              <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger-600/45 bg-danger-100 px-3 py-2 text-xs font-medium text-danger-700">
                <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                {error}
              </div>
            )}

            <div className="flex justify-between pt-1">
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  setStep('phone');
                }}
                className="text-xs font-medium text-ivory-muted hover:text-ivory"
              >
                ← Back
              </button>
            </div>
          </div>
        )}

        {/* STEP 3 (Admin/Developer Direct Meta Cloud API Fallback) */}
        {step === 'advanced' && (
          <div className="space-y-3">
            <InputField
              label="WhatsApp Business Account ID *"
              placeholder="123456789012345"
              value={wabaId}
              onChange={setWabaId}
            />
            <InputField
              label="Phone Number ID *"
              placeholder="109876543210123"
              value={phoneNumberId}
              onChange={setPhoneNumberId}
            />
            <InputField
              label="Permanent System User Access Token *"
              placeholder="EAAG..."
              value={accessToken}
              onChange={setAccessToken}
              type="password"
            />
            <InputField
              label="Webhook Verify Token (optional)"
              placeholder="auto-generated if empty"
              value={verifyToken}
              onChange={setVerifyToken}
            />
            <InputField
              label="Meta App Secret (required for production webhooks unless configured on the server)"
              placeholder="For X-Hub-Signature-256 verification"
              value={appSecret}
              onChange={setAppSecret}
              type="password"
            />
            <div>
              <label htmlFor="wa-meta-agent" className="mb-1.5 block text-xs font-medium text-ivory">
                Bind AI Agent
              </label>
              <select
                id="wa-meta-agent"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
                className="form-control"
              >
                <option value="">Default PONDO Sales Agent</option>
                {agents.map((agent) => (
                  <option key={agent.id} value={agent.id}>
                    {agent.name} ({agent.status})
                  </option>
                ))}
              </select>
            </div>

            {error && (
              <div role="alert" className="flex items-start gap-2 rounded-lg border border-danger-600/45 bg-danger-100 px-3 py-2 text-xs font-medium text-danger-700">
                <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                {error}
              </div>
            )}

            <div className="flex flex-col gap-3 pt-2 sm:flex-row sm:items-center sm:justify-between">
              <button
                type="button"
                onClick={() => {
                  setError(null);
                  setStep('phone');
                }}
                className="text-left text-xs font-medium text-ivory-muted hover:text-ivory"
              >
                ← Back
              </button>
              <div className="flex items-center justify-end gap-2">
                <button
                  type="button"
                  onClick={onClose}
                  className="px-4 py-2 rounded-lg border border-bronze text-xs font-medium text-ivory-muted hover:text-ivory"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void handleAdvancedConnect()}
                  disabled={loading || !wabaId || !phoneNumberId || !accessToken}
                  className={`inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-brand-500 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-40 ${
                    loading ? 'soft-pulse' : ''
                  }`}
                >
                  {loading ? (
                    <>
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      Verifying…
                    </>
                  ) : (
                    <>
                      <Plug className="w-3.5 h-3.5" />
                      Verify &amp; Connect
                    </>
                  )}
                </button>
              </div>
            </div>
          </div>
        )}
      </motion.div>
    </motion.div>
  );
}

function InputField({
  label,
  placeholder,
  value,
  onChange,
  type = 'text',
}: {
  label: string;
  placeholder: string;
  value: string;
  onChange: (v: string) => void;
  type?: string;
}) {
  const fieldId = useId();
  return (
    <div>
      <label htmlFor={fieldId} className="mb-1.5 block text-xs font-medium text-ivory">
        {label}
      </label>
      <input
        id={fieldId}
        type={type}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="form-control"
      />
    </div>
  );
}

// ---------------------------------------------------------------------------
// WhatsApp Connected Management Panel
// ---------------------------------------------------------------------------

function WhatsAppConnectedPanel({
  waStatus,
  agents,
  onDisconnect,
  onRefresh,
  onOpenInbox,
  onSwitchMethod,
}: {
  waStatus: WhatsAppStatus;
  agents: Agent[];
  onDisconnect: () => void;
  onRefresh: () => void;
  onOpenInbox?: () => void;
  onSwitchMethod?: () => void;
}) {
  const [testPhone, setTestPhone] = useState('');
  const [testMessage, setTestMessage] = useState(
    'Namaste! This is a test message from PONDO WhatsApp AI Connector.',
  );
  const testInFlight = useRef(false);
  const [testLoading, setTestLoading] = useState(false);
  const [testFailed, setTestFailed] = useState(false);
  const [testResult, setTestResult] = useState<string | null>(null);
  const [disconnecting, setDisconnecting] = useState(false);
  const [savingSettings, setSavingSettings] = useState(false);
  const [panelError, setPanelError] = useState<string | null>(null);

  const handleSettingsChange = async (patch: {
    agent_id?: string | null;
    automation_paused?: boolean;
    handoff_enabled?: boolean;
  }) => {
    setSavingSettings(true);
    setPanelError(null);
    try {
      await updateWhatsAppSettings(patch);
      onRefresh();
    } catch (err) {
      setPanelError(
        err instanceof ApiError ? err.message : 'Failed to update WhatsApp settings.',
      );
    } finally {
      setSavingSettings(false);
    }
  };

  const handleTest = async () => {
    if (waStatus.emergency_stop || waStatus.tenant_restricted || waStatus.automation_paused || testInFlight.current || !testPhone.trim() || !testMessage.trim()) return;
    testInFlight.current = true;
    setTestFailed(false);
    setTestLoading(true);
    setTestResult(null);
    try {
      const res = await sendWhatsAppTestMessage({
        to_phone: testPhone.trim(),
        message: testMessage.trim(),
      });
      setTestFailed(!res.success);
      setTestResult(
        res.success && waStatus.integration_mode === 'synthetic' ? 'Simulated send. No live delivery.' : res.success
          ? `Sent to ${res.to_phone}. Check the inbox for delivery updates.`
          : 'Failed to send test message.',
      );
    } catch (err) {
      setTestFailed(true);
      setTestResult(
        err instanceof ApiError ? err.message : 'Check WhatsApp in Connectors and try again.',
      );
    } finally {
      testInFlight.current = false;
      setTestLoading(false);
    }
  };

  const handleDisconnect = async () => {
    if (
      !confirm(
        'Disconnect WhatsApp? AI agents will stop responding to customer WhatsApp messages.',
      )
    ) {
      return;
    }
    setDisconnecting(true);
    setPanelError(null);
    try {
      await disconnectWhatsApp();
      onDisconnect();
    } catch (err) {
      setPanelError(
        err instanceof ApiError ? err.message : 'Failed to disconnect WhatsApp.',
      );
    } finally {
      setDisconnecting(false);
    }
  };

  return (
    <div className="mt-3 space-y-3 border-t border-bronze-faint pt-3">
      {panelError && (
        <p role="alert" className="rounded-lg border border-danger-600/45 bg-danger-100 px-3 py-2 text-xs font-medium text-danger-700">
          {panelError}
        </p>
      )}
      {/* Success banner */}
      <div className="success-pop rounded-xl border border-success-600/45 bg-success-100/75 p-3 flex flex-wrap items-start justify-between gap-3">
        <div className="flex items-start gap-2 min-w-0">
          <span className="ring-pulse mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full border border-success-600/45 bg-success-100 text-success-700">
            <SuccessCheck className="h-3 w-3" />
          </span>
          <div className="min-w-0">
            <p className="text-xs font-semibold text-ivory">
              {waStatus.integration_mode === 'synthetic' ? 'Simulated connection' : 'WhatsApp connected'}
            </p>
            <p className="text-xs text-ivory-muted break-words mt-0.5">
              {waStatus.integration_mode === 'synthetic' ? 'Test data only. Live delivery is not verified.' : waStatus.transport === 'wa_web_bridge'
                ? 'DEMO / DISPOSABLE SIM ONLY — NEVER CONNECT PRIMARY BUSINESS NUMBER'
                : 'Meta Cloud API configured.'}
            </p>
          </div>
        </div>
        {onOpenInbox && (
          <button
            type="button"
            onClick={onOpenInbox}
            className="inline-flex items-center gap-1.5 rounded-lg bg-brand-500 px-3 py-1.5 text-xs font-semibold text-ink hover:bg-brand-hover shrink-0"
          >
            <Inbox className="w-3.5 h-3.5" />
            Open Inbox
          </button>
        )}
      </div>

      {/* Status details */}
      <div className="grid grid-cols-2 gap-2.5 rounded-xl border border-bronze-faint bg-canvas-soft/75 p-3 text-xs">
        <div>
          <span className="text-ivory-muted block text-xs">Connected Number</span>
          <span className="text-ivory font-semibold tabular-nums">
            {waStatus.display_phone_number || '—'}
          </span>
        </div>
        <div>
          <span className="text-ivory-muted block text-xs">Business / Profile</span>
          <span className="text-ivory font-semibold">
            {waStatus.verified_name || '—'}
          </span>
        </div>
        <div>
          <span className="text-ivory-muted block text-xs">Account Status</span>
          <span className="text-success-700 font-semibold">
            {waStatus.business_account_status || 'Unknown'}
          </span>
        </div>
        <div>
          <span className="text-ivory-muted block text-xs">Messaging Capability</span>
          <span className="text-success-700 font-semibold">
            {waStatus.messaging_capability_status || 'Unknown'}
          </span>
        </div>
        {waStatus.connected_at && (
          <div className="col-span-2">
            <span className="text-ivory-muted text-xs">Connected On: </span>
            <span className="text-ivory text-xs">
              {new Date(waStatus.connected_at).toLocaleString()}
            </span>
          </div>
        )}
      </div>

      {/* Agent Assignment & Automation Controls */}
      <div className="rounded-xl border border-bronze-faint bg-canvas-soft/75 p-3 space-y-2.5">
        <div>
          <label htmlFor="wa-default-agent" className="flex items-center gap-1.5 text-xs font-semibold text-ivory mb-1">
            <Bot className="w-3.5 h-3.5 text-brand-700" />
            Assigned Default AI Agent
          </label>
          <select
            id="wa-default-agent"
            disabled={savingSettings}
            value={waStatus.agent_id || ''}
            onChange={(e) =>
              void handleSettingsChange({
                agent_id: e.target.value ? e.target.value : null,
              })
            }
            className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory outline-none focus:border-brand-600"
          >
            <option value="">Default PONDO Sales Agent</option>
            {agents.map((ag) => (
              <option key={ag.id} value={ag.id}>
                {ag.name} ({ag.status})
              </option>
            ))}
          </select>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
          <button
            type="button"
            disabled={savingSettings}
            onClick={() =>
              void handleSettingsChange({
                automation_paused: !waStatus.automation_paused,
              })
            }
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
              waStatus.automation_paused
                ? 'border-warning-600/45 bg-warning-100 text-warning-700'
                : 'border-bronze text-ivory hover:border-brand-600'
            }`}
          >
            <PauseCircle className="w-3.5 h-3.5" />
            {waStatus.automation_paused ? 'Resume manually paused automation' : 'Pause AI automation'}
          </button>

          <button
            type="button"
            disabled={savingSettings}
            onClick={() =>
              void handleSettingsChange({
                handoff_enabled: !(waStatus.handoff_enabled ?? true),
              })
            }
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors ${
              waStatus.handoff_enabled ?? true
                ? 'border-success-600/45 bg-success-100 text-success-700'
                : 'border-bronze text-ivory-muted'
            }`}
          >
            <UserCheck className="w-3.5 h-3.5" />
            Human Handoff: {(waStatus.handoff_enabled ?? true) ? 'On' : 'Off'}
          </button>
        </div>
      </div>

      {/* Live Usage Stats */}
      {waStatus.stats && (
        <div className="grid grid-cols-3 gap-2 text-center rounded-xl border border-bronze-faint bg-canvas-deep p-2.5">
          <div>
            <p className="text-sm font-bold text-ivory tabular-nums">
              {waStatus.stats.total_conversations}
            </p>
            <p className="text-xs text-ivory-muted">Threads</p>
          </div>
          <div>
            <p className="text-sm font-bold text-ivory tabular-nums">
              {waStatus.stats.total_messages}
            </p>
            <p className="text-xs text-ivory-muted">Messages</p>
          </div>
          <div>
            <p className="text-sm font-bold text-warning-700 tabular-nums">
              {waStatus.stats.human_handling}
            </p>
            <p className="text-xs text-ivory-muted">Human Handoff</p>
          </div>
        </div>
      )}

      {/* Technical Webhook Details (collapsed look) */}
      <details className="rounded-lg border border-bronze-faint bg-canvas-deep p-3 text-xs">
        <summary className="cursor-pointer text-ivory hover:text-brand-800 font-semibold">
          Webhook &amp; Technical Info
        </summary>
        <div className="mt-2 space-y-2">
          <div>
            <span className="text-xs font-medium text-ivory-muted block">Webhook URL</span>
            <div className="flex items-center gap-2">
              <code className="flex-1 break-all text-xs text-peach-800">
                {waStatus.webhook_url}
              </code>
              <CopyButton text={waStatus.webhook_url} />
            </div>
          </div>
          {waStatus.verify_token && (
            <div>
              <span className="text-xs font-medium text-ivory-muted block">Verify Token</span>
              <div className="flex items-center gap-2">
                <code className="flex-1 break-all text-xs text-peach-800">
                  {waStatus.verify_token}
                </code>
                <CopyButton text={waStatus.verify_token} />
              </div>
            </div>
          )}
        </div>
      </details>

      {/* Send Test Message */}
      <div className="rounded-lg border border-bronze-faint bg-canvas-soft/80 p-3 space-y-2">
        <p className="text-xs font-semibold uppercase tracking-wider text-ivory-muted">
          Send Test Message
        </p>
        <p className="text-xs text-ivory-muted">Include the country code. Local 10-digit mobile numbers use +91.</p>
        <div className="flex gap-2">
          <input
            type="tel"
            placeholder="+91XXXXXXXXXX"
            aria-label="Test recipient phone number"
            value={testPhone}
            disabled={testLoading}
            onChange={(e) => { setTestPhone(e.target.value); setTestResult(null); }}
            className="min-w-0 flex-1 rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
          />
          <button
            type="button"
            onClick={() => void handleTest()}
            aria-busy={testLoading}
            disabled={waStatus.emergency_stop || waStatus.tenant_restricted || waStatus.automation_paused || testLoading || !testPhone.trim() || !testMessage.trim()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-brand-500 text-xs font-semibold text-ink hover:bg-brand-hover disabled:opacity-40"
          >
            {testLoading ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Send className="w-3.5 h-3.5" />
            )}
            {testLoading ? 'Sending…' : 'Send'}
          </button>
        </div>
        <input
          type="text"
          placeholder="Test message"
          aria-label="Test message"
          maxLength={4096}
          disabled={testLoading}
          value={testMessage}
          onChange={(e) => { setTestMessage(e.target.value); setTestResult(null); }}
          className="w-full rounded-lg border border-bronze bg-canvas-deep px-3 py-2 text-base sm:text-sm text-ivory placeholder:text-ivory-muted outline-none focus:border-brand-600"
        />
        {testResult && (
          <p role={testFailed ? 'alert' : 'status'} className={`break-words text-xs font-medium ${testFailed ? 'text-danger-700' : 'text-success-700'}`}>{testResult}</p>
        )}
      </div>

      {/* Actions */}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        {onSwitchMethod && (
          <button
            type="button"
            onClick={onSwitchMethod}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-brand-600/45 bg-brand-100 text-xs font-semibold text-brand-800 hover:bg-brand-200/70"
          >
            <QrCode className="w-3.5 h-3.5" />
            Switch Number / Mode
          </button>
        )}
        <button
          type="button"
          onClick={onRefresh}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-bronze text-xs font-medium text-ivory hover:bg-canvas-raised"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          Refresh
        </button>
        <button
          type="button"
          onClick={() => void handleDisconnect()}
          disabled={disconnecting}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-danger-600/45 bg-danger-100 text-xs font-semibold text-danger-700 hover:bg-danger-200/70 disabled:opacity-40"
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

// ---------------------------------------------------------------------------
// Connector Card
// ---------------------------------------------------------------------------

function ConnectorCard({
  connector,
  expanded,
  onToggle,
  waStatus,
  agents,
  onOpenConfig,
  onWhatsAppRefresh,
  onOpenInbox,
}: {
  connector: Connector;
  expanded: boolean;
  onToggle: () => void;
  waStatus: WhatsAppStatus | null;
  agents: Agent[];
  onOpenConfig: () => void;
  onWhatsAppRefresh: () => void;
  onOpenInbox?: () => void;
}) {
  const Icon = CATEGORY_ICONS[connector.category] ?? Plug;
  const isWhatsApp = connector.id === 'whatsapp';
  const isConnected = isWhatsApp && waStatus?.connected;
  const isReconnecting = isWhatsApp && !isConnected && waStatus?.status === 'reconnecting';
  const effectiveConnector: Connector =
    isReconnecting && connector.status !== 'reconnecting'
      ? { ...connector, status: 'reconnecting', status_label: 'Reconnecting…' }
      : connector;
  const demo = waStatus?.integration_mode === 'synthetic';
  const setupHelp = {
    not_started: 'Connect a Meta account to start.',
    in_progress: 'Finish in the Meta window. If you closed it, restart setup here.',
    incomplete: 'Setup incomplete. Restart to get a new authorization window.',
    connected: demo ? 'Simulated connection.' : waStatus?.status_details || 'Configured',
    failed: 'Setup failed. Check permissions and restart setup.',
    expired_auth: 'Meta access expired. Reconnect to resume messaging.',
    disconnected: 'Disconnected. Reconnect when you’re ready.',
  };
  const activeModeTitle = demo ? 'WhatsApp · Synthetic test' : isConnected
    ? waStatus?.transport === 'wa_web_bridge'
      ? 'Personal WhatsApp (Linked Device)'
      : 'Official Meta Cloud API'
    : connector.provider;
  const activeAuthSummary = demo ? "Simulated connection · Not live" : isConnected
    ? waStatus?.transport === 'wa_web_bridge'
      ? 'Connected via your phone (WhatsApp Linked Device)'
      : 'Connected via Official Meta WhatsApp'
    : connector.auth_type;
  const [envConnecting, setEnvConnecting] = useState(false);
  const [envError, setEnvError] = useState<string | null>(null);

  const handleConnectFromEnv = async () => {
    setEnvConnecting(true);
    setEnvError(null);
    try {
      await connectWhatsAppFromEnv();
      onWhatsAppRefresh();
    } catch (e: unknown) {
      setEnvError(e instanceof Error ? e.message : 'Failed to connect from server .env keys');
    } finally {
      setEnvConnecting(false);
    }
  };

  return (
    <article className="catalog-card flex h-full flex-col">
      {isWhatsApp && waStatus?.setup_state && <div role="status" className="mb-3 rounded-xl border border-bronze bg-canvas-soft p-3 text-sm text-ivory">
        {demo && <strong>Test mode · No live verification. </strong>}
        {waStatus.integration_mode === 'personal_demo' && <strong>Personal demo only. </strong>}
        {setupHelp[waStatus.setup_state]}
        {waStatus.automation_paused && <p className="font-semibold">Automation manually paused.</p>}
        {waStatus.emergency_stop && <p className="text-danger-700">Emergency stop active. All sends blocked until an administrator releases it.</p>}
        {waStatus.tenant_restricted && <p className="text-danger-700">Workspace restricted. Contact an administrator.</p>}
        {['incomplete','failed','expired_auth','in_progress'].includes(waStatus.setup_state) &&
          <button type="button" className="ml-2 font-semibold underline" onClick={onOpenConfig}>Restart setup</button>}
      </div>}
      <div className="flex items-start justify-between gap-3">
        <div className="flex items-center gap-2.5 min-w-0">
          <span className="w-9 h-9 rounded-xl border border-bronze bg-canvas-raised flex items-center justify-center shrink-0">
            <Icon className="w-4 h-4 text-brand-700" />
          </span>
          <div className="min-w-0">
            <h2 className="break-words text-base font-semibold leading-tight text-ivory">
              {connector.name}
            </h2>
            <p className="mt-0.5 text-xs text-ivory-muted">
              <span className={isConnected ? 'font-semibold text-ivory' : ''}>
                {activeModeTitle}
              </span>{' '}
              · {connector.category}
            </p>
          </div>
        </div>
        {isWhatsApp && demo ? <span className="text-xs rounded-full border border-bronze px-2 py-1">Simulation</span>
          : isWhatsApp && !waStatus ? <span className="text-xs">Status unavailable</span>
          : <StatusBadge connector={effectiveConnector} />}
      </div>

      <p className="mt-3 text-sm leading-relaxed text-ivory-muted">
        {isWhatsApp
          ? isConnected
            ? demo ? 'Practice with synthetic contacts only.' : 'Review inbox access and automation below.'
            : isReconnecting
              ? 'Your WhatsApp link is temporarily reconnecting. Messages and settings stay saved.'
              : 'Connect your business account with Meta Cloud API.'
          : connector.description}
      </p>

      <p className="mt-2.5 flex items-start gap-1.5 text-xs text-ivory-muted">
        <KeyRound className="w-3.5 h-3.5 mt-0.5 shrink-0" />
        <span>{activeAuthSummary}</span>
      </p>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {connector.capabilities.map((capability) => (
          <span
            key={capability}
            className="rounded-full border border-bronze px-2.5 py-0.5 text-xs text-ivory-muted"
          >
            {capability}
          </span>
        ))}
      </div>

      {!connector.available && connector.unavailable_reason && (
        <p className="mt-3 rounded-lg border border-bronze-faint bg-canvas-soft/80 px-3 py-2 text-xs leading-relaxed text-ivory-muted">
          {connector.unavailable_reason}
        </p>
      )}

      {isWhatsApp && connector.available && (
        <div className="mt-3">
          {isConnected && waStatus ? (
            <WhatsAppConnectedPanel
              waStatus={waStatus}
              agents={agents}
              onDisconnect={onWhatsAppRefresh}
              onRefresh={onWhatsAppRefresh}
              onOpenInbox={onOpenInbox}
              onSwitchMethod={onOpenConfig}
            />
          ) : (
            <div className="space-y-2.5">
              {isReconnecting && (
                <div
                  role="status"
                  className="flex items-start gap-2.5 rounded-xl border border-warning-600/45 bg-warning-100/80 px-3.5 py-2.5 text-xs font-medium text-warning-700"
                >
                  <Loader2 className="w-4 h-4 mt-0.5 shrink-0 animate-spin" aria-hidden="true" />
                  <div className="min-w-0">
                    <p className="font-semibold">
                      Reconnecting to your WhatsApp… This usually takes a few seconds.
                    </p>
                    <p className="mt-0.5 font-normal opacity-90">
                      This page updates automatically once connected.
                    </p>
                  </div>
                </div>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={onOpenConfig}
                  className={
                    isReconnecting
                      ? 'inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-bronze bg-canvas-soft text-xs font-semibold text-ivory hover:border-brand-600 transition-colors'
                      : 'inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-brand-500 text-xs font-semibold text-ink hover:bg-brand-hover transition-colors'
                  }
                >
                  <MessageCircle className="w-3.5 h-3.5" />
                  {isReconnecting ? 'Relink or switch number' : 'Connect WhatsApp'}
                </button>
                {waStatus?.env_credentials_available && (
                  <button
                    type="button"
                    disabled={envConnecting}
                    onClick={() => void handleConnectFromEnv()}
                    className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-brand-500/40 bg-brand-500/10 text-xs font-semibold text-brand-800 hover:bg-brand-500/20 disabled:opacity-50 transition-colors"
                  >
                    <KeyRound className="w-3.5 h-3.5" />
                    {envConnecting ? 'Connecting…' : 'Quick Connect (.env Keys)'}
                  </button>
                )}
              </div>
              {envError && (
                <p className="text-xs text-danger-700 font-medium">{envError}</p>
              )}
            </div>
          )}
        </div>
      )}

      <div className="mt-4 border-t border-bronze-faint pt-3">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={expanded}
          className="inline-flex items-center gap-1.5 text-xs font-medium text-ivory-muted hover:text-ivory transition-colors"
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
              <p className="text-xs font-medium uppercase tracking-wider text-ivory-muted">
                Required configuration
              </p>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {connector.required_configuration.map((name) => (
                  <code
                    key={name}
                    className="break-all rounded border border-bronze-faint bg-canvas-deep px-2 py-0.5 text-xs text-peach-800"
                  >
                    {name}
                  </code>
                ))}
              </div>
            </div>

            {connector.scopes.length > 0 && (
              <div>
                <p className="text-xs font-medium uppercase tracking-wider text-ivory-muted">
                  Scopes
                </p>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {connector.scopes.map((scope) => (
                    <span
                      key={scope}
                      className="rounded-full border border-bronze px-2.5 py-0.5 text-xs text-ivory-muted"
                    >
                      {scope}
                    </span>
                  ))}
                </div>
              </div>
            )}

            <div>
              <p className="text-xs font-medium uppercase tracking-wider text-ivory-muted">
                Setup steps
              </p>
              <ol className="mt-1.5 list-decimal pl-4 space-y-1 text-xs leading-relaxed text-ivory-muted">
                {connector.setup_steps.map((step) => (
                  <li key={step}>{step}</li>
                ))}
              </ol>
            </div>

            <a
              href={connector.docs_url}
              target="_blank"
              rel="noreferrer noopener"
              className="inline-flex items-center gap-1 text-xs text-brand-800 underline decoration-brand-200 underline-offset-2 hover:decoration-brand-700"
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

export default function ConnectorsView({
  onNavigate,
}: {
  onNavigate?: (view: View) => void;
}) {
  useAuth();
  const [connectors, setConnectors] = useState<Connector[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [activeCategory, setActiveCategory] = useState('All');

  const [waStatus, setWaStatus] = useState<WhatsAppStatus | null>(null);
  const [agents, setAgents] = useState<Agent[]>([]);
  const [configModalOpen, setConfigModalOpen] = useState(false);

  const load = useCallback(async (opts?: { silent?: boolean }) => {
    const silent = opts?.silent === true;
    if (!silent) {
      setLoading(true);
      setError(null);
    }
    try {
      const catalog = await listConnectors();
      setConnectors(catalog.connectors.filter(item=>advanced || item.id==='whatsapp'));
      setError(null);
    } catch (err) {
      if (!silent) {
        setError(
          err instanceof ApiError
            ? err.message
            : 'Could not load connectors. Check that the server is running.',
        );
      }
    } finally {
      if (!silent) setLoading(false);
    }
  }, []);

  const loadWhatsAppStatus = useCallback(async (opts?: { silent?: boolean }) => {
    const silent = opts?.silent === true;
    try {
      const status = await getWhatsAppStatus();
      setWaStatus(status);
    } catch {
      if (!silent) setWaStatus(null);
    }
  }, []);

  const refreshAll = useCallback(async () => {
    await Promise.all([
      load(),
      loadWhatsAppStatus(),
      api.listAgents().then(setAgents).catch(() => setAgents([])),
    ]);
  }, [load, loadWhatsAppStatus]);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  // Quietly auto-refresh status every 15s (when tab is visible) and on tab return
  useEffect(() => {
    const pollQuietly = () => {
      if (document.hidden) return;
      void Promise.all([
        load({ silent: true }),
        loadWhatsAppStatus({ silent: true }),
      ]);
    };
    const timer = window.setInterval(pollQuietly, 15000);
    const handleVisibilityChange = () => {
      if (!document.hidden) pollQuietly();
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => {
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
    };
  }, [load, loadWhatsAppStatus]);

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

  const availableConnectors = useMemo(
    () => visibleConnectors.filter((item) => item.available),
    [visibleConnectors],
  );
  const comingLaterConnectors = useMemo(
    () => visibleConnectors.filter((item) => !item.available),
    [visibleConnectors],
  );

  const available = (connectors ?? []).filter((item) => item.available).length;
  const connected = (connectors ?? []).filter((item) => item.connected).length;
  const total = connectors?.length ?? 0;

  const infoBanner = useMemo(() => {
    if (waStatus?.integration_mode === 'synthetic') return 'Simulated workspace. No live WhatsApp delivery or webhook verification.';
    if (connected > 0) {
      return `${connected} integration${connected > 1 ? 's' : ''} configured. Verify delivery and webhook receipts before outreach.`;
    }
    if (waStatus?.status === 'reconnecting') {
      return 'Reconnecting to your WhatsApp… This usually takes a few seconds.';
    }
    if (available > 0) {
      return `${available} connector${available > 1 ? 's' : ''} ready to connect. Click "Connect WhatsApp" to link your Business account and bind an AI agent.`;
    }
    return 'No integration is connected yet.';
  }, [connected, available, waStatus?.status, waStatus?.integration_mode]);

  if (loading && connectors === null) return <ViewSkeleton view="connectors" />;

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
            Manage integrations and connect PONDO AI agents to external channels.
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

      <div className="mt-4 flex items-start gap-2 rounded-xl border border-bronze bg-canvas-soft/80 px-3.5 py-2.5 text-xs leading-relaxed text-ivory-muted">
        <ShieldCheck className="w-4 h-4 mt-0.5 shrink-0 text-brand-700" />
        <p>{infoBanner}</p>
      </div>

      {connectors !== null && (
        <p className="mt-4 text-xs text-ivory-muted">
          {available} available now · {connected} {waStatus?.integration_mode === 'synthetic' ? 'simulated' : 'configured'} · {Math.max(0, total - available)} coming later
        </p>
      )}

      {error && !loading && (
        <div role="alert" className="mt-6 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger-600/45 bg-danger-100 px-3.5 py-3 text-xs font-medium text-danger-700">
          <span className="flex items-start gap-2">
            <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
            {error}
          </span>
          <button
            type="button"
            onClick={() => void refreshAll()}
            className="rounded-full border border-bronze bg-canvas-soft px-3 py-1.5 text-ivory hover:border-bronze-light transition-colors"
          >
            Retry
          </button>
        </div>
      )}

      {connectors !== null && (
        <div
          role="group"
          aria-label="Filter connectors by category"
          className="mt-4 flex flex-wrap gap-2"
        >
          {categoryFilters.map((category) => {
            const active = category === activeCategory;
            return (
              <button
                key={category}
                type="button"
                onClick={() => setActiveCategory(category)}
                aria-pressed={active}
                className={`rounded-full border px-3 py-1.5 text-xs font-medium transition-colors ${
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
        <div className="mt-4 space-y-8">
          {availableConnectors.length > 0 && (
            <section aria-labelledby="connectors-available-heading">
              <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
                <h2 id="connectors-available-heading" className="text-sm font-semibold text-ivory">
                  Available now
                </h2>
                <span className="text-xs text-ivory-muted">
                  {availableConnectors.length} available adapter{availableConnectors.length === 1 ? '' : 's'}
                </span>
              </div>
              <div className={`grid gap-3 ${availableConnectors.length > 1 ? 'sm:grid-cols-2' : ''}`}>
                {availableConnectors.map((connector, index) => (
                  <Reveal key={connector.id} delay={Math.min(index, 3) * 40}>
                    <ConnectorCard
                      connector={connector}
                      expanded={expandedId === connector.id}
                      onToggle={() =>
                        setExpandedId((current) =>
                          current === connector.id ? null : connector.id,
                        )
                      }
                      waStatus={connector.id === 'whatsapp' ? waStatus : null}
                      agents={agents}
                      onOpenConfig={() => setConfigModalOpen(true)}
                      onWhatsAppRefresh={() => void refreshAll()}
                      onOpenInbox={onNavigate ? () => onNavigate('whatsapp-inbox') : undefined}
                    />
                  </Reveal>
                ))}
              </div>
            </section>
          )}

          {comingLaterConnectors.length > 0 && (
            <section
              aria-labelledby="connectors-coming-later-heading"
              className={availableConnectors.length > 0 ? 'pt-6 border-t border-bronze/70' : undefined}
            >
              <div className="flex flex-wrap items-baseline justify-between gap-2 mb-3">
                <div>
                  <h2 id="connectors-coming-later-heading" className="text-sm font-semibold text-ivory">
                    Coming later
                  </h2>
                  <p className="text-xs text-ivory-muted mt-0.5">
                    Planned integrations not yet enabled for automated outreach or syncing.
                  </p>
                </div>
                <span className="rounded-full border border-bronze bg-canvas-soft px-2.5 py-0.5 text-xs font-medium text-ivory-muted">
                  {comingLaterConnectors.length} planned
                </span>
              </div>
              <div className="grid gap-3 sm:grid-cols-2">
                {comingLaterConnectors.map((connector, index) => (
                  <Reveal key={connector.id} delay={Math.min(index, 3) * 40}>
                    <ConnectorCard
                      connector={connector}
                      expanded={expandedId === connector.id}
                      onToggle={() =>
                        setExpandedId((current) =>
                          current === connector.id ? null : connector.id,
                        )
                      }
                      waStatus={null}
                      agents={agents}
                      onOpenConfig={() => setConfigModalOpen(true)}
                      onWhatsAppRefresh={() => void refreshAll()}
                      onOpenInbox={onNavigate ? () => onNavigate('whatsapp-inbox') : undefined}
                    />
                  </Reveal>
                ))}
              </div>
            </section>
          )}
        </div>
      )}

      <p className="mt-8 flex items-start gap-2 text-xs leading-relaxed text-ivory-muted">
        <Plug className="w-3.5 h-3.5 mt-0.5 shrink-0" />
        Agents can only use a connector once its adapter exists and the
        workspace has connected an account.
      </p>

      <AnimatePresence>
        {configModalOpen && (
          <ModalSurface label="Connect your WhatsApp" onClose={() => {setConfigModalOpen(false); void refreshAll()}}>
            <WhatsAppConfigModal
              onClose={() => {setConfigModalOpen(false); void refreshAll()}}
              onConnected={() => void refreshAll()}
              allowPersonal={advanced && Boolean(waStatus?.bridge_available)}
              envCredentialsAvailable={Boolean(waStatus?.env_credentials_available)}
            />
          </ModalSurface>
        )}
      </AnimatePresence>
    </motion.div>
  );
}
