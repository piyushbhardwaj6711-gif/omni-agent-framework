/**
 * PONDO Local WhatsApp Web Bridge (Baileys 7.x)
 *
 * Supports BOTH:
 *  - 8-digit "Link with phone number" pairing codes (zero API tokens needed)
 *  - QR code scanning via WhatsApp -> Linked Devices
 *
 * Designed strictly as an isolated local transport adapter alongside Meta Cloud API,
 * so workspaces can later upgrade seamlessly to Official Meta Embedded Signup
 * while preserving all conversations, customers, and deals.
 */

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import pino from 'pino';
import QRCode from 'qrcode';
import makeWASocket, {
  Browsers,
  DisconnectReason,
  fetchLatestBaileysVersion,
  useMultiFileAuthState,
} from '@whiskeysockets/baileys';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const HOST = process.env.WA_BRIDGE_HOST || '127.0.0.1';
const PORT = Number(process.env.WA_BRIDGE_PORT || 8787);
const BRIDGE_SECRET = (process.env.WA_BRIDGE_SECRET || '').trim();
const production = process.env.NODE_ENV === 'production' || /^(prod|production)$/i.test(process.env.ESTATEIQ_ENVIRONMENT || '');
if (!BRIDGE_SECRET && (production || !['localhost', '127.0.0.1', '::1'].includes(HOST))) {
  throw new Error('Set WA_BRIDGE_SECRET before running the bridge in production or outside loopback.');
}
const BACKEND_URL = (process.env.PONDO_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const SESSIONS_ROOT = path.join(__dirname, 'sessions');

fs.mkdirSync(SESSIONS_ROOT, { recursive: true });

const logger = pino({ level: process.env.WA_BRIDGE_LOG_LEVEL || 'warn' });

/** @type {Map<string, any>} */
const sessions = new Map();
/** @type {Set<string>} */
const recentMsgIds = new Set();
// Replay the original promise for retries, including an HTTP timeout after acceptance.
const pendingSends = new Map();

function sanitizeWorkspaceId(wsId) {
  return String(wsId || '').replace(/[^a-zA-Z0-9_-]/g, '');
}

function cleanPhoneDigits(phone) {
  return String(phone || '').replace(/\D/g, '');
}

function extractPhoneFromJid(jid) {
  if (!jid) return '';
  const left = String(jid).split('@')[0];
  return left.split(':')[0].replace(/\D/g, '');
}

function formatDisplayPhone(digits) {
  if (!digits) return null;
  return `+${digits}`;
}

function extractMessageText(msg) {
  const m = msg?.message;
  if (!m) return '';
  if (typeof m.conversation === 'string') return m.conversation;
  if (m.extendedTextMessage?.text) return m.extendedTextMessage.text;
  if (m.imageMessage?.caption) return m.imageMessage.caption;
  if (m.videoMessage?.caption) return m.videoMessage.caption;
  if (m.documentMessage?.caption) return m.documentMessage.caption;
  if (m.buttonsResponseMessage?.selectedDisplayText) return m.buttonsResponseMessage.selectedDisplayText;
  if (m.listResponseMessage?.title) return m.listResponseMessage.title;
  if (m.ephemeralMessage?.message) return extractMessageText({ message: m.ephemeralMessage.message });
  if (m.viewOnceMessage?.message) return extractMessageText({ message: m.viewOnceMessage.message });
  return '';
}

function snapshotSession(workspaceId) {
  const s = sessions.get(workspaceId);
  if (!s) {
    return {
      workspaceId,
      status: 'disconnected',
      pairingCode: null,
      qrDataUrl: null,
      displayPhoneNumber: null,
      jid: null,
      name: null,
      lastError: null,
    };
  }
  return {
    workspaceId,
    status: s.status,
    pairingCode: s.pairingCode || null,
    qrDataUrl: s.qrDataUrl || null,
    displayPhoneNumber: s.displayPhoneNumber || null,
    jid: s.jid || null,
    name: s.name || null,
    lastError: s.lastError || null,
  };
}

async function forwardBridgeEvent(endpoint, payload) {
  const headers = { 'Content-Type': 'application/json' };
  if (BRIDGE_SECRET) {
    headers['X-Bridge-Secret'] = BRIDGE_SECRET;
  }
  for (let attempt = 0; attempt < 3; attempt++) {
    try {
      const res = await fetch(`${BACKEND_URL}/api/connectors/whatsapp/bridge/${endpoint}`, {
        method: 'POST', headers, body: JSON.stringify(payload), signal: AbortSignal.timeout(60000),
      });
      if (res.ok) return true;
      logger.warn({ status: res.status, endpoint, attempt }, 'Backend bridge callback failed');
      if (res.status < 500 && res.status !== 429) break;
    } catch (err) {
      logger.warn({ cause: err.name, endpoint, attempt }, 'Backend bridge callback unavailable');
    }
    if (attempt < 2) await new Promise(resolve => setTimeout(resolve, 500 * 2 ** attempt));
  }
  return false;
}

async function teardownSocket(workspaceId, { wipeAuth = false } = {}) {
  const existing = sessions.get(workspaceId);
  if (existing) {
    existing.manualClose = true;
    try {
      if (wipeAuth && existing.status === 'connected') {
        await existing.sock?.logout?.().catch(() => {});
      }
      if (typeof existing.sock?.destroy === 'function') {
        await existing.sock.destroy().catch(() => {});
      } else {
        existing.sock?.end?.(undefined);
      }
    } catch {
      // Ignore socket close error
    }
    sessions.delete(workspaceId);
  }
  if (wipeAuth) {
    const dir = path.join(SESSIONS_ROOT, workspaceId);
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

async function startWorkspaceSession(
  workspaceId,
  { phoneNumber = '', mode = 'pairing', reset = false } = {},
) {
  const safeId = sanitizeWorkspaceId(workspaceId);
  if (!safeId) throw new Error('Invalid workspaceId');

  const digits = cleanPhoneDigits(phoneNumber);
  const effectiveMode = mode === 'pairing' && digits.length >= 10 ? 'pairing' : 'qr';

  const authDir = path.join(SESSIONS_ROOT, safeId);
  if (reset) {
    await teardownSocket(safeId, { wipeAuth: true });
  } else {
    await teardownSocket(safeId, { wipeAuth: false });
  }
  fs.mkdirSync(authDir, { recursive: true });

  const { state, saveCreds } = await useMultiFileAuthState(authDir);
  let saveChain = Promise.resolve();
  let version;
  try {
    const latest = await fetchLatestBaileysVersion();
    version = latest.version;
  } catch {
    version = undefined;
  }

  // autoConnect: false lets Baileys 7.x own 515 restartRequired & reconnects
  // cleanly on the same socket without losing in-memory pairing creds.
  const sock = makeWASocket({
    ...(version ? { version } : {}),
    auth: state,
    logger,
    browser: Browsers.ubuntu('Chrome'),
    autoConnect: false,
    printQRInTerminal: false,
    syncFullHistory: false,
    markOnlineOnConnect: false,
    connectTimeoutMs: 60000,
    defaultQueryTimeoutMs: 60000,
    qrTimeout: 45000,
  });

  const existingMeDigits = extractPhoneFromJid(state.creds?.me?.id);
  const entry = {
    workspaceId: safeId,
    sock,
    status: state.creds?.registered || state.creds?.me?.id ? 'connecting' : 'initializing',
    pairingCode: null,
    qrDataUrl: null,
    displayPhoneNumber: existingMeDigits
      ? formatDisplayPhone(existingMeDigits)
      : digits
        ? formatDisplayPhone(digits)
        : null,
    jid: null,
    name: null,
    lastError: null,
    phoneDigits: digits || existingMeDigits,
    mode: effectiveMode,
    pairingRequested: false,
    pairedSuccess: Boolean(state.creds?.registered),
    manualClose: false,
  };
  sessions.set(safeId, entry);

  sock.ev.on('creds.update', () => {
    saveChain = saveChain.then(() => saveCreds()).catch(() => {});
  });

  sock.ev.on('connection.update', async (update) => {
    const { connection, lastDisconnect, qr, isNewLogin } = update;

    if (isNewLogin) {
      entry.pairedSuccess = true;
      entry.status = 'connecting';
      entry.qrDataUrl = null;
      entry.pairingCode = null;
      entry.lastError = null;
    }

    if (qr && !entry.pairedSuccess && !state.creds?.registered) {
      if (effectiveMode === 'pairing' && !entry.pairingRequested && digits.length >= 10) {
        entry.pairingRequested = true;
        // Strictly separate 8-digit pairing from QR on the same socket:
        // requestPairingCode mutates creds.me & puts WhatsApp into phone-code mode.
        try {
          const code = await sock.requestPairingCode(digits);
          entry.pairingCode = code;
          entry.qrDataUrl = null;
          entry.status = 'pairing_ready';
          entry.lastError = null;
        } catch (err) {
          entry.lastError = `Pairing code failed (${err?.message || 'try QR scan mode'})`;
          entry.status = 'error';
        }
      } else if (effectiveMode === 'qr') {
        try {
          entry.qrDataUrl = await QRCode.toDataURL(qr, { width: 260, margin: 1 });
          entry.pairingCode = null;
          entry.status = 'qr_ready';
          entry.lastError = null;
        } catch {
          // Ignore QR image render error
        }
      }
    }

    if (connection === 'connecting' && entry.pairedSuccess) {
      entry.status = 'connecting';
      entry.qrDataUrl = null;
      entry.pairingCode = null;
      entry.lastError = null;
    }

    if (connection === 'open') {
      await saveChain;
      const userJid = sock.user?.id || state.creds?.me?.id || '';
      const resolvedDigits = extractPhoneFromJid(userJid) || entry.phoneDigits;
      entry.status = 'connected';
      entry.jid = userJid;
      entry.name = sock.user?.name || state.creds?.me?.name || 'Personal WhatsApp';
      entry.displayPhoneNumber = formatDisplayPhone(resolvedDigits);
      entry.qrDataUrl = null;
      entry.pairingCode = null;
      entry.lastError = null;
      entry.pairedSuccess = true;

      void forwardBridgeEvent('status-sync', {
        workspaceId: safeId,
        status: 'connected',
        displayPhoneNumber: entry.displayPhoneNumber,
        jid: entry.jid,
        name: entry.name,
      });
    }

    if (connection === 'close') {
      if (entry.manualClose) return;
      await saveChain;

      const statusCode = lastDisconnect?.error?.output?.statusCode;
      const errMsg = String(lastDisconnect?.error?.message || '');
      const isLoggedOut = statusCode === DisconnectReason.loggedOut || statusCode === 401;
      const isRestartRequired = statusCode === DisconnectReason.restartRequired || statusCode === 515;
      const isReplaced = statusCode === DisconnectReason.connectionReplaced || statusCode === 440;
      const isFatal =
        isLoggedOut ||
        statusCode === DisconnectReason.forbidden ||
        isReplaced ||
        statusCode === DisconnectReason.multideviceMismatch;

      // During 515 restartRequired or post-pairing reconnect, Baileys' internal
      // defaultReconnectPolicy automatically reconnects on the same socket.
      if (!isFatal && (isRestartRequired || entry.pairedSuccess || state.creds?.registered)) {
        entry.status = 'connecting';
        entry.qrDataUrl = null;
        entry.pairingCode = null;
        entry.lastError = null;
        return;
      }

      if (isFatal) {
        void forwardBridgeEvent('status-sync', { workspaceId: safeId, status: 'disconnected' });
      }
      if (isLoggedOut) {
        entry.status = 'disconnected';
        entry.qrDataUrl = null;
        entry.pairingCode = null;
        entry.lastError = 'WhatsApp logged out from phone. Please link again.';
        fs.rmSync(authDir, { recursive: true, force: true });
        return;
      }

      if (isReplaced) {
        entry.status = 'disconnected';
        entry.qrDataUrl = null;
        entry.pairingCode = null;
        entry.lastError = 'WhatsApp Web session was replaced elsewhere. Please link again.';
        return;
      }

      const isQrTimeout =
        statusCode === DisconnectReason.timedOut ||
        statusCode === 408 ||
        errMsg.toLowerCase().includes('qr refs attempts ended');

      entry.status = isQrTimeout ? 'expired' : 'error';
      entry.qrDataUrl = null;
      entry.pairingCode = null;
      entry.lastError = isQrTimeout
        ? 'QR / link code expired before confirmation. Click Refresh Code.'
        : errMsg || 'WhatsApp connection closed before linking completed.';
    }
  });

  sock.ev.on('messages.update', updates => {
    for (const { key, update } of updates) {
      const status = { 0: 'failed', 3: 'delivered', 4: 'read', 5: 'read' }[update.status];
      if (key?.fromMe && key.id && status) {
        void forwardBridgeEvent('receipt', {
          workspaceId: safeId, messageId: key.id, status,
          error: status === 'failed' ? 'WhatsApp Web could not deliver the message. Check the recipient and session.' : null,
        });
      }
    }
  });

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    if (type !== 'notify' || !Array.isArray(messages)) return;
    for (const msg of messages) {
      try {
        if (!msg?.key || msg.key.fromMe) continue;
        const remoteJid = msg.key.remoteJid || '';
        if (!remoteJid || remoteJid === 'status@broadcast' || remoteJid.endsWith('@g.us') || remoteJid.endsWith('@newsletter')) {
          continue;
        }
        const msgId = msg.key.id || `${Date.now()}-${Math.random()}`;
        if (recentMsgIds.has(msgId)) continue;
        recentMsgIds.add(msgId);
        if (recentMsgIds.size > 1000) {
          const first = recentMsgIds.values().next().value;
          recentMsgIds.delete(first);
        }

        // LIDs are not phone numbers. Only a phone-addressed JID is safe to reply to.
        const preferredJid = [remoteJid, msg.key.remoteJidAlt].find(jid => jid?.endsWith('@s.whatsapp.net'))
          || (remoteJid.endsWith('@lid') ? await sock.signalRepository?.lidMapping?.getPNForLID(remoteJid) : null);
        const fromDigits = extractPhoneFromJid(preferredJid);
        if (!fromDigits) continue;

        const text = extractMessageText(msg).trim();
        if (!text) continue;

        const forwarded = await forwardBridgeEvent('inbound', {
          quotedId: msg.message?.extendedTextMessage?.contextInfo?.stanzaId || null,
          workspaceId: safeId,
          messageId: msgId,
          fromPhone: fromDigits,
          remoteJid: preferredJid,
          contactName: msg.pushName || '',
          text,
          timestamp: String(msg.messageTimestamp || Math.floor(Date.now() / 1000)),
        });
        if (!forwarded) recentMsgIds.delete(msgId);
      } catch (err) {
        logger.warn({ err: String(err) }, 'Error handling inbound Baileys message');
      }
    }
  });

  // Start socket explicitly now that all listeners are attached
  sock.connect().catch((err) => {
    if (!entry.manualClose && entry.status !== 'connected') {
      entry.lastError = entry.lastError || err?.message || 'Failed to connect to WhatsApp Web.';
      if (entry.status === 'initializing') entry.status = 'error';
    }
  });

  // Wait up to 9s for initial pairing code, QR, open connection, or error
  const startedAt = Date.now();
  while (Date.now() - startedAt < 9000) {
    if (
      entry.status === 'connected' ||
      (effectiveMode === 'pairing' && entry.pairingCode) ||
      (effectiveMode === 'qr' && entry.qrDataUrl) ||
      entry.status === 'error' ||
      entry.status === 'expired'
    ) {
      break;
    }
    await new Promise((r) => setTimeout(r, 250));
  }

  return snapshotSession(safeId);
}

// Auto-restore already-registered or partially-paired workspace sessions on startup
for (const name of fs.readdirSync(SESSIONS_ROOT)) {
  const credsPath = path.join(SESSIONS_ROOT, name, 'creds.json');
  if (fs.existsSync(credsPath)) {
    try {
      const creds = JSON.parse(fs.readFileSync(credsPath, 'utf8'));
      if (creds?.registered || creds?.me?.id) {
        void startWorkspaceSession(name, { reset: false });
      }
    } catch {
      // Ignore corrupt session dir
    }
  }
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    let body = '';
    req.on('data', (chunk) => {
      body += chunk;
      if (body.length > 1024 * 1024) reject(new Error('Body too large'));
    });
    req.on('end', () => {
      if (!body.trim()) return resolve({});
      try {
        resolve(JSON.parse(body));
      } catch {
        reject(new Error('Invalid JSON body'));
      }
    });
    req.on('error', reject);
  });
}

function sendJson(res, statusCode, data) {
  const payload = JSON.stringify(data);
  res.writeHead(statusCode, {
    'Content-Type': 'application/json',
    'Content-Length': Buffer.byteLength(payload),
  });
  res.end(payload);
}

const server = http.createServer(async (req, res) => {
  try {
    if (BRIDGE_SECRET && req.url !== '/health') {
      const provided = req.headers['x-bridge-secret'];
      if (provided !== BRIDGE_SECRET) {
        return sendJson(res, 401, { error: 'Unauthorized bridge caller' });
      }
    }

    const url = new URL(req.url || '/', `http://${HOST}:${PORT}`);
    const parts = url.pathname.split('/').filter(Boolean);

    if (req.method === 'GET' && url.pathname === '/health') {
      return sendJson(res, 200, { ok: true, sessions: sessions.size });
    }

    // /sessions/:workspaceId/:action
    if (parts[0] === 'sessions' && parts.length >= 3) {
      const wsId = sanitizeWorkspaceId(parts[1]);
      const action = parts[2];

      if (req.method === 'POST' && action === 'start') {
        const body = await readJsonBody(req);
        const result = await startWorkspaceSession(wsId, {
          phoneNumber: body.phoneNumber || '',
          mode: body.mode || 'pairing',
          reset: body.reset !== false,
        });
        return sendJson(res, 200, result);
      }

      if (req.method === 'GET' && action === 'status') {
        return sendJson(res, 200, snapshotSession(wsId));
      }

      if (req.method === 'POST' && action === 'send') {
        const body = await readJsonBody(req);
        const s = sessions.get(wsId);
        if (s && ['connecting', 'initializing', 'reconnecting'].includes(s.status)) {
          return sendJson(res, 503, { error: 'WhatsApp Web is reconnecting.' });
        }
        if (!s || s.status !== 'connected' || !s.sock) {
          return sendJson(res, 409, { error: 'WhatsApp personal session is not connected.' });
        }
        const rawTo = String(body.toPhone || '').trim();
        const text = String(body.message || '').trim();
        if (!rawTo || !text) {
          return sendJson(res, 400, { error: 'toPhone and message are required.' });
        }
        if (!/^\+?[1-9][0-9]{7,14}$/.test(rawTo) || text.length > 4096) {
          return sendJson(res, 400, { error: 'Use an international number and a message of 1 to 4096 characters.' });
        }
        const targetJid = `${cleanPhoneDigits(rawTo)}@s.whatsapp.net`;
        const key = body.requestId && `${wsId}:${body.requestId}`;
        let operation = key && pendingSends.get(key);
        if (!operation) {
          operation = s.sock.sendMessage(targetJid, { text });
          if (key) {
            pendingSends.set(key, operation);
            setTimeout(() => pendingSends.delete(key), 180000).unref();
            operation.catch(err => {
              const code = err?.output?.statusCode;
              if ([429, 503].includes(code)) pendingSends.delete(key);
            });
          }
        }
        const sent = await operation;
        if (!sent?.key?.id) return sendJson(res, 502, { error: 'Send was not acknowledged.' });
        return sendJson(res, 200, {
          ok: true,
          messageId: sent.key.id,
          status: 'sent',
        });
      }

      if (req.method === 'POST' && action === 'disconnect') {
        await teardownSocket(wsId, { wipeAuth: true });
        return sendJson(res, 200, { ok: true, status: 'disconnected' });
      }
    }

    return sendJson(res, 404, { error: 'Not found' });
  } catch (err) {
    return sendJson(res, 500, { error: err?.message || 'Bridge internal error' });
  }
});

server.listen(PORT, HOST, () => {
  console.log(`[PONDO-WA-BRIDGE] Listening on http://${HOST}:${PORT} (backend=${BACKEND_URL})`);
});
