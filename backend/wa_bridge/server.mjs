/**
 * PONDO Local WhatsApp Web Bridge (Baileys 7.x)
 *
 * Supports BOTH:
 *  - 8-digit "Link with phone number" pairing codes (zero API tokens needed)
 *  - QR code scanning via WhatsApp -> Linked Devices
 *
 * Hardened transport adapter alongside Meta Cloud API:
 *  - Strict workspaceId allowlist & resolved-path containment
 *  - Constant-time X-Bridge-Secret verification, Host/Origin/Content-Type checks
 *  - 0700 session dirs, 0600 atomic random-temp JSON persistence, unified full wipe
 *  - Per-session dedupe & start mutex, startup initializing placeholder (503 vs 409)
 *  - creds.registered-gated auto-restore & lid-mapping.update contact backfilling
 *  - Bounded send timeout & sanitized client errors
 */

import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import pino from 'pino';
import QRCode from 'qrcode';
import makeWASocket, {
  Browsers, downloadMediaMessage,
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
const LOOPBACK_HOSTS = new Set(['localhost', '127.0.0.1', '::1', '[::1]']);
if (!BRIDGE_SECRET && (production || !LOOPBACK_HOSTS.has(HOST.toLowerCase()))) {
  throw new Error('Set WA_BRIDGE_SECRET before running the bridge in production or outside loopback.');
}
const BACKEND_URL = (process.env.PONDO_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');
const SESSIONS_ROOT = path.resolve(__dirname, 'sessions');

const WORKSPACE_ID_RE = /^[A-Za-z0-9_-]{1,64}$/;
const REQUEST_ID_RE = /^[A-Za-z0-9_-]{8,64}$/;
const MAX_PENDING_SENDS = 500;
const MAX_PENDING_LID_CONTACTS = 2000;
const MAX_RECENT_MSG_IDS = 2000;
const SEND_TIMEOUT_MS = 14000;

function ensurePrivateDir(dirPath) {
  fs.mkdirSync(dirPath, { recursive: true, mode: 0o700 });
  try {
    fs.chmodSync(dirPath, 0o700);
  } catch {
    // chmod may be a no-op on Windows filesystems
  }
}

function writePrivateJsonAtomic(targetPath, dataObj) {
  const randomSuffix = crypto.randomBytes(6).toString('hex');
  const tmpPath = `${targetPath}.${process.pid}.${randomSuffix}.tmp`;
  const payload = JSON.stringify(dataObj);
  fs.writeFileSync(tmpPath, payload, { encoding: 'utf8', mode: 0o600 });
  try {
    fs.chmodSync(tmpPath, 0o600);
  } catch {
    // ignore on Windows
  }
  fs.renameSync(tmpPath, targetPath);
}

ensurePrivateDir(SESSIONS_ROOT);

const logger = pino({ level: process.env.WA_BRIDGE_LOG_LEVEL || 'warn' });

/** @type {Map<string, any>} */
const sessions = new Map();
/** @type {Map<string, Promise<any>>} */
const startingLocks = new Map();
/** @type {Set<string>} */
const recentMsgIds = new Set();
// Replay the original promise for retries, including an HTTP timeout after acceptance.
const pendingSends = new Map();
const agentMessageIds = new Set();

function isPairedCreds(creds) {
  if (!creds) return false;
  if (creds.registered === true) return true;
  // Baileys 7.x QR-linked sessions keep registered=false even after linking completes,
  // whereas unpaired requestPairingCode() leaves me.name === '~' and no signed account object.
  return Boolean(creds.me?.id && creds.account && creds.me?.name !== '~');
}

function isValidWorkspaceId(wsId) {
  return typeof wsId === 'string' && WORKSPACE_ID_RE.test(wsId);
}

function resolveSessionDir(wsId) {
  if (!isValidWorkspaceId(wsId)) {
    throw new Error('Invalid workspaceId');
  }
  const resolved = path.resolve(SESSIONS_ROOT, wsId);
  const rootPrefix = SESSIONS_ROOT.endsWith(path.sep) ? SESSIONS_ROOT : `${SESSIONS_ROOT}${path.sep}`;
  if (!resolved.startsWith(rootPrefix)) {
    throw new Error('Invalid workspaceId path');
  }
  return resolved;
}

function timingSafeEqualStr(a, b) {
  const ha = crypto.createHash('sha256').update(String(a || ''), 'utf8').digest();
  const hb = crypto.createHash('sha256').update(String(b || ''), 'utf8').digest();
  return crypto.timingSafeEqual(ha, hb);
}

function isAllowedHostHeader(hostHeader) {
  if (!hostHeader) return !production;
  const raw = String(hostHeader).trim().toLowerCase();
  let hostname = raw;
  if (raw.startsWith('[')) {
    const end = raw.indexOf(']');
    if (end === -1) return false;
    hostname = raw.slice(0, end + 1);
  } else {
    hostname = raw.split(':')[0];
  }
  const configured = HOST.toLowerCase();
  if (LOOPBACK_HOSTS.has(configured)) {
    return LOOPBACK_HOSTS.has(hostname);
  }
  return hostname === configured;
}

function isAllowedOriginHeader(originHeader) {
  if (!originHeader) return true;
  try {
    const parsed = new URL(String(originHeader));
    const host = parsed.hostname.toLowerCase();
    const configured = HOST.toLowerCase().replace(/^\[|\]$/g, '');
    if (LOOPBACK_HOSTS.has(configured)) {
      return LOOPBACK_HOSTS.has(host);
    }
    return host === configured;
  } catch {
    return false;
  }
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

function purgePrefixed(mapOrSet, prefix) {
  if (mapOrSet instanceof Map) {
    for (const key of Array.from(mapOrSet.keys())) {
      if (key.startsWith(prefix)) mapOrSet.delete(key);
    }
  } else {
    for (const key of Array.from(mapOrSet.values())) {
      if (key.startsWith(prefix)) mapOrSet.delete(key);
    }
  }
}

function wipeSessionMemory(entry, wsId) {
  if (entry) {
    if (entry.saveContactsTimer) {
      clearTimeout(entry.saveContactsTimer);
      entry.saveContactsTimer = null;
    }
    if (entry.saveHistoryTimer) {
      clearTimeout(entry.saveHistoryTimer);
      entry.saveHistoryTimer = null;
    }
    entry.contactsDirty = false;
    entry.historyDirty = false;
    entry.contacts?.clear?.();
    entry.recentMessages?.clear?.();
    entry.pendingLidContacts?.clear?.();
  }
  if (wsId) {
    const prefix = `${wsId}:`;
    purgePrefixed(pendingSends, prefix);
    purgePrefixed(recentMsgIds, prefix);
  }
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
      contactsCount: 0,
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
    contactsCount: s.contacts ? s.contacts.size : 0,
    lastError: s.lastError || null,
  };
}

function loadSavedContacts(authDir) {
  const map = new Map();
  try {
    const p = path.join(authDir, 'contacts.json');
    if (fs.existsSync(p)) {
      const list = JSON.parse(fs.readFileSync(p, 'utf8'));
      if (Array.isArray(list)) {
        for (const c of list) {
          const digits = cleanPhoneDigits(c?.digits || c?.phone);
          if (digits.length >= 8 && digits.length <= 15) {
            map.set(digits, {
              digits,
              phone: `+${digits}`,
              name: String(c?.name || '').trim(),
              notify: String(c?.notify || '').trim(),
              verifiedName: String(c?.verifiedName || '').trim(),
              updatedAt: Number(c?.updatedAt || Date.now()),
            });
          }
        }
      }
    }
  } catch {
    // Ignore corrupt contacts cache
  }
  return map;
}

function flushContactsSync(entry, authDir) {
  if (!entry?.contacts || !entry.contactsDirty) return;
  try {
    ensurePrivateDir(authDir);
    const target = path.join(authDir, 'contacts.json');
    writePrivateJsonAtomic(target, Array.from(entry.contacts.values()).slice(0, 5000));
    entry.contactsDirty = false;
  } catch {
    // Ignore write error if session directory was wiped
  }
}

function scheduleSaveContacts(entry, authDir) {
  if (!entry || entry.manualClose || sessions.get(entry.workspaceId) !== entry) return;
  entry.contactsDirty = true;
  if (entry.saveContactsTimer) return;
  entry.saveContactsTimer = setTimeout(() => {
    entry.saveContactsTimer = null;
    if (entry.manualClose || sessions.get(entry.workspaceId) !== entry) return;
    flushContactsSync(entry, authDir);
  }, 500);
  entry.saveContactsTimer.unref?.();
}

function loadSavedHistory(authDir) {
  const map = new Map();
  try {
    const p = path.join(authDir, 'recent_messages.json');
    if (fs.existsSync(p)) {
      const obj = JSON.parse(fs.readFileSync(p, 'utf8'));
      if (obj && typeof obj === 'object') {
        for (const [digits, list] of Object.entries(obj)) {
          if (Array.isArray(list) && /^\d{8,15}$/.test(digits)) {
            map.set(digits, list.slice(-20));
          }
        }
      }
    }
  } catch {
    // Ignore corrupt history cache
  }
  return map;
}

function flushHistorySync(entry, authDir) {
  if (!entry?.recentMessages || !entry.historyDirty) return;
  try {
    ensurePrivateDir(authDir);
    const target = path.join(authDir, 'recent_messages.json');
    const obj = {};
    const entries = Array.from(entry.recentMessages.entries()).slice(-300);
    for (const [digits, list] of entries) {
      obj[digits] = list.slice(-20);
    }
    writePrivateJsonAtomic(target, obj);
    entry.historyDirty = false;
  } catch {
    // Ignore write error if session dir wiped
  }
}

function scheduleSaveHistory(entry, authDir) {
  if (!entry || entry.manualClose || sessions.get(entry.workspaceId) !== entry) return;
  entry.historyDirty = true;
  if (entry.saveHistoryTimer) return;
  entry.saveHistoryTimer = setTimeout(() => {
    entry.saveHistoryTimer = null;
    if (entry.manualClose || sessions.get(entry.workspaceId) !== entry) return;
    flushHistorySync(entry, authDir);
  }, 700);
  entry.saveHistoryTimer.unref?.();
}

function recordRecentMessage(entry, authDir, digits, msgObj) {
  if (!entry || entry.manualClose || sessions.get(entry.workspaceId) !== entry) return;
  if (!digits || !/^\d{8,15}$/.test(digits) || !msgObj?.body) return;
  const list = entry.recentMessages.get(digits) || [];
  if (msgObj.id && list.some((x) => x.id === msgObj.id)) return;
  list.push({
    id: String(msgObj.id || ''),
    direction: msgObj.direction === 'outbound' ? 'outbound' : 'inbound',
    body: String(msgObj.body).slice(0, 1200),
    timestamp: Number(msgObj.timestamp || Math.floor(Date.now() / 1000)),
  });
  list.sort((a, b) => a.timestamp - b.timestamp);
  entry.recentMessages.set(digits, list.slice(-20));
  scheduleSaveHistory(entry, authDir);
}

async function resolveContactDigits(sock, raw) {
  const candidates = [raw?.phoneNumber, raw?.pnJid, raw?.jid, raw?.id].filter(Boolean);
  for (const c of candidates) {
    const s = String(c);
    if (s === 'status@broadcast' || s.endsWith('@g.us') || s.endsWith('@newsletter')) return '';
    if (s.endsWith('@s.whatsapp.net')) {
      const d = extractPhoneFromJid(s);
      if (d.length >= 8 && d.length <= 15) return d;
    }
    if (/^\+?\d{8,15}$/.test(s.replace(/\s+/g, ''))) {
      return cleanPhoneDigits(s);
    }
  }
  const lidCandidates = [raw?.lid, raw?.lidJid, raw?.jid, raw?.id].filter(Boolean);
  for (const c of lidCandidates) {
    const s = String(c);
    if (s.endsWith('@lid')) {
      try {
        const pn = await sock?.signalRepository?.lidMapping?.getPNForLID(s);
        if (typeof pn === 'string' && (pn.endsWith('@s.whatsapp.net') || /^\+?\d{8,15}$/.test(pn))) {
          const d = extractPhoneFromJid(pn);
          if (d.length >= 8 && d.length <= 15) return d;
        }
      } catch {
        // Ignore unmapped LID
      }
    }
  }
  return '';
}

function storePendingLidContact(entry, lidRaw, item) {
  const lid = String(lidRaw || '').trim();
  if (!lid.endsWith('@lid') || !entry?.pendingLidContacts) return;
  const nextName = String(item?.name || '').trim();
  const nextNotify = String(item?.notify || item?.pushName || '').trim();
  const nextVerified = String(item?.verifiedName || '').trim();
  if (!nextName && !nextNotify && !nextVerified) return;
  const prev = entry.pendingLidContacts.get(lid) || { name: '', notify: '', verifiedName: '', updatedAt: 0 };
  if (!entry.pendingLidContacts.has(lid) && entry.pendingLidContacts.size >= MAX_PENDING_LID_CONTACTS) {
    const oldest = entry.pendingLidContacts.keys().next().value;
    entry.pendingLidContacts.delete(oldest);
  }
  entry.pendingLidContacts.set(lid, {
    name: nextName || prev.name,
    notify: nextNotify || prev.notify,
    verifiedName: nextVerified || prev.verifiedName,
    updatedAt: Date.now(),
  });
}

function applyResolvedContact(entry, digits, c) {
  const prev = entry.contacts.get(digits) || {
    digits,
    phone: `+${digits}`,
    name: '',
    notify: '',
    verifiedName: '',
    updatedAt: Date.now(),
  };
  const nextName = String(c?.name || '').trim() || prev.name;
  const nextNotify = String(c?.notify || c?.pushName || '').trim() || prev.notify;
  const nextVerified = String(c?.verifiedName || '').trim() || prev.verifiedName;
  if (!nextName && !nextNotify && !nextVerified) return false;
  if (
    nextName !== prev.name ||
    nextNotify !== prev.notify ||
    nextVerified !== prev.verifiedName ||
    !entry.contacts.has(digits)
  ) {
    entry.contacts.set(digits, {
      digits,
      phone: `+${digits}`,
      name: nextName,
      notify: nextNotify,
      verifiedName: nextVerified,
      updatedAt: Date.now(),
    });
    return true;
  }
  return false;
}

async function upsertContactList(entry, authDir, items) {
  if (!Array.isArray(items) || !items.length) return;
  if (!entry || entry.manualClose || sessions.get(entry.workspaceId) !== entry) return;
  let changed = false;
  for (const c of items) {
    const digits = await resolveContactDigits(entry.sock, c);
    if (entry.manualClose || sessions.get(entry.workspaceId) !== entry) return;
    if (!digits) {
      const lid = [c?.lid, c?.lidJid, c?.jid, c?.id].find((v) => typeof v === 'string' && v.endsWith('@lid'));
      if (lid) storePendingLidContact(entry, lid, c);
      continue;
    }
    if (applyResolvedContact(entry, digits, c)) {
      changed = true;
    }
  }
  if (changed) scheduleSaveContacts(entry, authDir);
}

function handleLidMappingUpdate(entry, authDir, payload) {
  if (!entry || entry.manualClose || sessions.get(entry.workspaceId) !== entry || !payload) return;
  const pairs = [];
  if (Array.isArray(payload)) {
    for (const item of payload) {
      if (item?.lid && item?.pn) pairs.push({ lid: String(item.lid), pn: String(item.pn) });
    }
  } else if (payload.lid && payload.pn) {
    pairs.push({ lid: String(payload.lid), pn: String(payload.pn) });
  } else if (typeof payload === 'object') {
    for (const [lid, pn] of Object.entries(payload)) {
      if (lid.endsWith('@lid') && typeof pn === 'string') pairs.push({ lid, pn });
    }
  }
  let changed = false;
  for (const { lid, pn } of pairs) {
    const pending = entry.pendingLidContacts?.get(lid);
    if (!pending) continue;
    if (!pn.endsWith('@s.whatsapp.net') && !/^\+?\d{8,15}$/.test(pn)) continue;
    const digits = extractPhoneFromJid(pn);
    if (digits.length < 8 || digits.length > 15) continue;
    if (applyResolvedContact(entry, digits, pending)) {
      changed = true;
    }
    entry.pendingLidContacts.delete(lid);
  }
  if (changed) scheduleSaveContacts(entry, authDir);
}

function searchEntryContacts(entry, query = '', limit = 50) {
  if (!entry?.contacts) return [];
  const q = String(query || '').trim().toLowerCase();
  const qDigits = cleanPhoneDigits(q);
  const all = Array.from(entry.contacts.values());
  if (!q) {
    return all
      .sort((a, b) => (a.name || a.notify || a.verifiedName || a.phone).localeCompare(b.name || b.notify || b.verifiedName || b.phone))
      .slice(0, limit);
  }
  const scored = [];
  for (const c of all) {
    const labels = [c.name, c.verifiedName, c.notify].filter(Boolean).map((x) => x.toLowerCase());
    let score = 99;
    if (qDigits && qDigits.length >= 4 && c.digits.includes(qDigits)) {
      score = c.digits === qDigits ? 0 : 2;
    }
    for (const lbl of labels) {
      if (lbl === q) score = Math.min(score, 0);
      else if (lbl.split(/\s+/).includes(q)) score = Math.min(score, 1);
      else if (lbl.startsWith(q)) score = Math.min(score, 2);
      else if (lbl.includes(q)) score = Math.min(score, 3);
    }
    if (score < 99) scored.push({ score, c });
  }
  scored.sort((a, b) => a.score - b.score || (a.c.name || a.c.notify).localeCompare(b.c.name || b.c.notify));
  return scored.slice(0, limit).map((x) => x.c);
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
      logger.warn({ errName: err?.name || 'Error', endpoint, attempt }, 'Backend bridge callback unavailable');
    }
    if (attempt < 2) await new Promise((resolve) => setTimeout(resolve, 500 * 2 ** attempt));
  }
  return false;
}

function makePlaceholderEntry(safeId, authDir) {
  return {
    workspaceId: safeId,
    sock: null,
    status: 'initializing',
    pairingCode: null,
    qrDataUrl: null,
    displayPhoneNumber: null,
    jid: null,
    name: null,
    lastError: null,
    phoneDigits: '',
    mode: 'qr',
    pairingRequested: false,
    pairedSuccess: false,
    hasRegisteredCreds: false,
    manualClose: false,
    contacts: loadSavedContacts(authDir),
    contactsDirty: false,
    saveContactsTimer: null,
    recentMessages: loadSavedHistory(authDir),
    historyDirty: false,
    saveHistoryTimer: null,
    pendingLidContacts: new Map(),
  };
}

async function teardownSocket(workspaceId, { wipeAuth = false } = {}) {
  const authDir = resolveSessionDir(workspaceId);
  const existing = sessions.get(workspaceId);
  if (existing) {
    existing.manualClose = true;
    if (!wipeAuth) {
      flushContactsSync(existing, authDir);
      flushHistorySync(existing, authDir);
    }
    if (existing.saveContactsTimer) {
      clearTimeout(existing.saveContactsTimer);
      existing.saveContactsTimer = null;
    }
    if (existing.saveHistoryTimer) {
      clearTimeout(existing.saveHistoryTimer);
      existing.saveHistoryTimer = null;
    }
    try {
      if (wipeAuth && existing.sock && (existing.status === 'connected' || existing.pairedSuccess || existing.hasRegisteredCreds)) {
        await existing.sock.logout?.().catch(() => {});
      }
      if (typeof existing.sock?.destroy === 'function') {
        await existing.sock.destroy().catch(() => {});
      } else {
        existing.sock?.end?.(undefined);
      }
    } catch {
      // Ignore socket close error
    }
    if (wipeAuth) {
      wipeSessionMemory(existing, workspaceId);
    }
    if (sessions.get(workspaceId) === existing) {
      sessions.delete(workspaceId);
    }
  } else if (wipeAuth) {
    wipeSessionMemory(null, workspaceId);
  }
  if (wipeAuth) {
    fs.rmSync(authDir, { recursive: true, force: true });
  }
}

async function _startWorkspaceSessionInner(
  safeId,
  { phoneNumber = '', mode = 'pairing', reset = false } = {},
) {
  const authDir = resolveSessionDir(safeId);
  const digits = cleanPhoneDigits(phoneNumber);
  const effectiveMode = mode === 'pairing' && digits.length >= 10 ? 'pairing' : 'qr';

  // Ensure a placeholder is visible immediately BEFORE the first await so /send returns 503 (retryable) not 409.
  const prev = sessions.get(safeId);
  if (!prev) {
    sessions.set(safeId, makePlaceholderEntry(safeId, authDir));
  }

  if (reset) {
    await teardownSocket(safeId, { wipeAuth: true });
  } else if (prev && prev.sock) {
    await teardownSocket(safeId, { wipeAuth: false });
  }

  ensurePrivateDir(authDir);
  // Keep placeholder registered while loading Baileys state/version
  const placeholder = makePlaceholderEntry(safeId, authDir);
  sessions.set(safeId, placeholder);

  const { state, saveCreds } = await useMultiFileAuthState(authDir);
  if (placeholder.manualClose || sessions.get(safeId) !== placeholder) {
    return snapshotSession(safeId);
  }

  let saveChain = Promise.resolve();
  let version;
  try {
    const latest = await fetchLatestBaileysVersion();
    version = latest.version;
  } catch {
    version = undefined;
  }
  if (placeholder.manualClose || sessions.get(safeId) !== placeholder) {
    return snapshotSession(safeId);
  }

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

  const isRegistered = isPairedCreds(state.creds);
  const existingMeDigits = isRegistered ? extractPhoneFromJid(state.creds?.me?.id) : '';
  const entry = {
    workspaceId: safeId,
    sock,
    status: isRegistered ? 'connecting' : 'initializing',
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
    pairedSuccess: isRegistered,
    hasRegisteredCreds: isRegistered,
    manualClose: false,
    contacts: placeholder.contacts,
    contactsDirty: false,
    saveContactsTimer: null,
    recentMessages: placeholder.recentMessages,
    historyDirty: false,
    saveHistoryTimer: null,
    pendingLidContacts: new Map(),
  };
  sessions.set(safeId, entry);

  const isActive = () => !entry.manualClose && sessions.get(safeId) === entry;

  sock.ev.on('contacts.upsert', (contacts) => {
    if (!isActive()) return;
    void upsertContactList(entry, authDir, contacts);
  });

  sock.ev.on('contacts.update', (updates) => {
    if (!isActive()) return;
    void upsertContactList(entry, authDir, updates);
  });

  sock.ev.on('lid-mapping.update', (mapping) => {
    if (!isActive()) return;
    handleLidMappingUpdate(entry, authDir, mapping);
  });

  sock.ev.on('chats.upsert', (chats) => {
    if (!isActive() || !Array.isArray(chats)) return;
    void upsertContactList(
      entry,
      authDir,
      chats.map((ch) => ({
        id: ch?.id,
        phoneNumber: ch?.pnJid,
        lid: ch?.lidJid,
        name: String(ch?.displayName || ch?.name || '').trim(),
      })),
    );
  });

  sock.ev.on('messaging-history.set', async ({ contacts, chats, messages }) => {
    if (!isActive()) return;
    if (Array.isArray(contacts) && contacts.length) {
      void upsertContactList(entry, authDir, contacts);
    }
    if (Array.isArray(chats) && chats.length) {
      void upsertContactList(
        entry,
        authDir,
        chats.map((ch) => ({
          id: ch?.id,
          phoneNumber: ch?.pnJid,
          lid: ch?.lidJid,
          name: String(ch?.displayName || ch?.name || '').trim(),
        })),
      );
    }
    // Cache recent messages read-only for tone/style analysis (NEVER trigger AI auto-replies on history sync)
    if (Array.isArray(messages) && messages.length) {
      for (const hm of messages.slice(-600)) {
        if (!isActive()) return;
        try {
          const rjid = hm?.key?.remoteJid || '';
          if (!rjid || rjid === 'status@broadcast' || rjid.endsWith('@g.us') || rjid.endsWith('@newsletter')) continue;
          const hdigits = await resolveContactDigits(sock, { jid: rjid, phoneNumber: hm?.key?.remoteJidAlt });
          if (!isActive()) return;
          const htext = extractMessageText(hm).trim();
          if (hdigits && htext) {
            recordRecentMessage(entry, authDir, hdigits, {
              id: hm?.key?.id,
              direction: hm?.key?.fromMe ? 'outbound' : 'inbound',
              body: htext,
              timestamp: Number(hm?.messageTimestamp || 0),
            });
          }
        } catch {
          // Skip malformed historical item
        }
      }
    }
  });

  sock.ev.on('creds.update', () => {
    if (!isActive()) return;
    if (isPairedCreds(state.creds)) entry.hasRegisteredCreds = true;
    saveChain = saveChain.then(() => saveCreds()).catch(() => {});
  });

  sock.ev.on('connection.update', async (update) => {
    if (!isActive()) return;
    const { connection, lastDisconnect, qr, isNewLogin } = update;

    if (isNewLogin) {
      entry.pairedSuccess = true;
      entry.hasRegisteredCreds = true;
      entry.status = 'connecting';
      entry.qrDataUrl = null;
      entry.pairingCode = null;
      entry.lastError = null;
    }

    if (qr && !entry.pairedSuccess && !isPairedCreds(state.creds)) {
      if (effectiveMode === 'pairing' && !entry.pairingRequested && digits.length >= 10) {
        entry.pairingRequested = true;
        try {
          const code = await sock.requestPairingCode(digits);
          if (!isActive()) return;
          entry.pairingCode = code;
          entry.qrDataUrl = null;
          entry.status = 'pairing_ready';
          entry.lastError = null;
        } catch {
          if (!isActive()) return;
          entry.lastError = 'Pairing code could not be generated. Try QR scan mode.';
          entry.status = 'error';
        }
      } else if (effectiveMode === 'qr') {
        try {
          const dataUrl = await QRCode.toDataURL(qr, { width: 260, margin: 1 });
          if (!isActive()) return;
          entry.qrDataUrl = dataUrl;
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
      if (!isActive()) return;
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
      entry.hasRegisteredCreds = true;

      void forwardBridgeEvent('status-sync', {
        workspaceId: safeId,
        status: 'connected',
        displayPhoneNumber: entry.displayPhoneNumber,
        jid: entry.jid,
        name: entry.name,
      });
    }

    if (connection === 'close') {
      await saveChain;
      if (!isActive()) return;

      const statusCode = lastDisconnect?.error?.output?.statusCode;
      const errMsg = String(lastDisconnect?.error?.message || '').toLowerCase();
      const initiatedLocally = lastDisconnect?.initiatedBy === 'local';
      const isLoggedOut = statusCode === DisconnectReason.loggedOut || statusCode === 401;
      const isRestartRequired = statusCode === DisconnectReason.restartRequired || statusCode === 515;
      const isReplaced = statusCode === DisconnectReason.connectionReplaced || statusCode === 440;
      const isForbidden = statusCode === DisconnectReason.forbidden || statusCode === 403;
      const isMismatch = statusCode === DisconnectReason.multideviceMismatch || statusCode === 411;
      const isFatal = isLoggedOut || isForbidden || isReplaced || isMismatch;

      // Only stay in 'connecting' when Baileys will actually auto-reconnect on this socket.
      if (
        !isFatal &&
        !initiatedLocally &&
        (isRestartRequired || ((entry.pairedSuccess || isPairedCreds(state.creds)) && Boolean(state.creds?.me?.id)))
      ) {
        entry.status = 'connecting';
        entry.qrDataUrl = null;
        entry.pairingCode = null;
        entry.lastError = null;
        return;
      }

      if (isFatal) {
        entry.manualClose = true;
        entry.status = 'disconnected';
        entry.qrDataUrl = null;
        entry.pairingCode = null;
        entry.lastError = isLoggedOut
          ? 'WhatsApp logged out from phone. Please link again.'
          : isReplaced
            ? 'WhatsApp Web session was replaced elsewhere. Please link again.'
            : 'WhatsApp rejected this linked session. Please link again.';
        wipeSessionMemory(entry, safeId);
        if (sessions.get(safeId) === entry) sessions.delete(safeId);
        // Keep session files until an explicit disconnect or re-pair request.
        void forwardBridgeEvent('status-sync', { workspaceId: safeId, status: 'disconnected' });
        return;
      }

      const isQrTimeout =
        statusCode === DisconnectReason.timedOut ||
        statusCode === 408 ||
        errMsg.includes('qr refs attempts ended');

      entry.status = isQrTimeout ? 'expired' : initiatedLocally ? 'disconnected' : 'error';
      entry.qrDataUrl = null;
      entry.pairingCode = null;
      entry.lastError = isQrTimeout
        ? 'QR / link code expired before confirmation. Click Refresh Code.'
        : initiatedLocally
          ? 'WhatsApp session disconnected.'
          : `WhatsApp connection closed${statusCode ? ` (code ${statusCode})` : ''}. Please reconnect.`;
    }
  });

  sock.ev.on('messages.update', (updates) => {
    if (!isActive() || !Array.isArray(updates)) return;
    for (const { key, update } of updates) {
      const status = { 0: 'failed', 3: 'delivered', 4: 'read', 5: 'read' }[update?.status];
      if (key?.fromMe && key.id && status) {
        void forwardBridgeEvent('receipt', {
          workspaceId: safeId,
          messageId: key.id,
          status,
          error: status === 'failed' ? 'WhatsApp Web could not deliver the message. Check the recipient and session.' : null,
        });
      }
    }
  });

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    if (!isActive() || type !== 'notify' || !Array.isArray(messages)) return;
    for (const msg of messages) {
      if (!isActive()) return;
      try {
        if (!msg?.key) continue;
        const remoteJid = msg.key.remoteJid || '';
        if (!remoteJid || remoteJid === 'status@broadcast' || remoteJid.endsWith('@g.us') || remoteJid.endsWith('@newsletter')) {
          continue;
        }
        const fromDigits = await resolveContactDigits(sock, { jid: remoteJid, phoneNumber: msg.key.remoteJidAlt });
        if (!isActive()) return;
        if (!fromDigits) continue;
        const preferredJid = `${fromDigits}@s.whatsapp.net`;
        const text = extractMessageText(msg).trim();
        if (msg.pushName && !msg.key.fromMe) {
          void upsertContactList(entry, authDir, [{ id: preferredJid, notify: msg.pushName }]);
        }
        if (text) {
          recordRecentMessage(entry, authDir, fromDigits, {
            id: msg.key.id,
            direction: msg.key.fromMe ? 'outbound' : 'inbound',
            body: text,
            timestamp: Number(msg.messageTimestamp || Math.floor(Date.now() / 1000)),
          });
        }
        if (msg.key.fromMe && agentMessageIds.has(safeId + ':' + msg.key.id)) continue;
        const msgId = msg.key.id || `${Date.now()}-${crypto.randomBytes(4).toString('hex')}`;
        const dedupeKey = `${safeId}:${msgId}`;
        if (recentMsgIds.has(dedupeKey)) continue;
        recentMsgIds.add(dedupeKey);
        if (recentMsgIds.size > MAX_RECENT_MSG_IDS) {
          const first = recentMsgIds.values().next().value;
          recentMsgIds.delete(first);
        }
        const content = msg.message;
        const asset = content?.audioMessage || content?.imageMessage;
        const mediaType = content?.audioMessage ? 'audio' : content?.imageMessage ? 'image' : undefined;
        if (!text && !asset && !msg.key.fromMe) continue;
        let inline;
        if (asset && !msg.key.fromMe && Number(asset.fileLength || 0) <= 5242880 && Number(asset.seconds || 0) <= 60) {
          try {
            const stream = await downloadMediaMessage(msg, 'stream', {});
            const parts = [];
            let size = 0;
            for await (const part of stream) {
              size += part.length;
              if (size > 5242880) throw new Error('Media too large');
              parts.push(part);
            }
            inline = { mimeType: asset.mimetype || '', data: Buffer.concat(parts).toString('base64') };
          } catch { logger.warn('Media unavailable, requesting human review'); }
        }

        const forwarded = await forwardBridgeEvent('inbound', {
          fromMe: !!msg.key.fromMe, mediaType, inline,
          quotedId: msg.message?.extendedTextMessage?.contextInfo?.stanzaId || null,
          workspaceId: safeId,
          messageId: msgId,
          fromPhone: fromDigits,
          remoteJid: preferredJid,
          contactName: msg.pushName || '',
          text,
          timestamp: String(msg.messageTimestamp || Math.floor(Date.now() / 1000)),
        });
        if (!forwarded) recentMsgIds.delete(dedupeKey);
      } catch (err) {
        logger.warn({ errName: err?.name || 'Error' }, 'Error handling inbound Baileys message');
      }
    }
  });

  sock.connect().catch((err) => {
    if (!isActive() || entry.status === 'connected') return;
    entry.lastError = entry.lastError || 'Failed to connect to WhatsApp Web.';
    if (entry.status === 'initializing') entry.status = 'error';
    logger.warn({ errName: err?.name || 'Error' }, 'Baileys connect error');
  });

  const startedAt = Date.now();
  while (Date.now() - startedAt < 9000) {
    if (!isActive()) break;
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

async function startWorkspaceSession(workspaceId, options = {}) {
  if (!isValidWorkspaceId(workspaceId)) {
    throw new Error('Invalid workspaceId');
  }
  const safeId = workspaceId;
  const authDir = resolveSessionDir(safeId);
  if (!sessions.has(safeId)) {
    sessions.set(safeId, makePlaceholderEntry(safeId, authDir));
  }
  const prevLock = startingLocks.get(safeId) || Promise.resolve();
  const run = prevLock
    .catch(() => {})
    .then(() => _startWorkspaceSessionInner(safeId, options));
  startingLocks.set(safeId, run);
  try {
    return await run;
  } finally {
    if (startingLocks.get(safeId) === run) {
      startingLocks.delete(safeId);
    }
  }
}

// Auto-restore ONLY registered workspace sessions on startup, inserting placeholders synchronously first.
const toRestore = [];
for (const name of fs.readdirSync(SESSIONS_ROOT)) {
  if (!isValidWorkspaceId(name)) continue;
  let fullPath;
  try {
    fullPath = resolveSessionDir(name);
    if (!fs.statSync(fullPath).isDirectory()) continue;
  } catch {
    continue;
  }
  const credsPath = path.join(fullPath, 'creds.json');
  if (fs.existsSync(credsPath)) {
    try {
      const creds = JSON.parse(fs.readFileSync(credsPath, 'utf8'));
      if (isPairedCreds(creds)) {
        sessions.set(name, makePlaceholderEntry(name, fullPath));
        toRestore.push(name);
      }
    } catch {
      // Ignore corrupt session dir
    }
  }
}
for (const name of toRestore) {
  void startWorkspaceSession(name, { reset: false });
}

function readJsonBody(req) {
  return new Promise((resolve, reject) => {
    let body = '';
    let aborted = false;
    req.on('data', (chunk) => {
      if (aborted) return;
      body += chunk;
      if (body.length > 1024 * 1024) {
        aborted = true;
        const err = new Error('Body too large');
        err.statusCode = 413;
        reject(err);
        req.destroy();
      }
    });
    req.on('end', () => {
      if (aborted) return;
      if (!body.trim()) return resolve({});
      try {
        resolve(JSON.parse(body));
      } catch {
        const err = new Error('Invalid JSON body');
        err.statusCode = 400;
        reject(err);
      }
    });
    req.on('error', (err) => {
      if (!aborted) reject(err);
    });
  });
}

function sendJson(res, statusCode, data) {
  const payload = JSON.stringify(data);
  res.writeHead(statusCode, {
    'Content-Type': 'application/json',
    'X-Content-Type-Options': 'nosniff',
    'Cache-Control': 'no-store',
    'Content-Length': Buffer.byteLength(payload),
  });
  res.end(payload);
}

const server = http.createServer(async (req, res) => {
  try {
    if (!isAllowedHostHeader(req.headers.host)) {
      return sendJson(res, 403, { error: 'Forbidden host header' });
    }
    if (!isAllowedOriginHeader(req.headers.origin)) {
      return sendJson(res, 403, { error: 'Forbidden origin header' });
    }

    const url = new URL(req.url || '/', `http://${HOST}:${PORT}`);
    const parts = url.pathname.split('/').filter(Boolean);

    if (req.method === 'GET' && url.pathname === '/health') {
      return sendJson(res, 200, { ok: true });
    }

    if (BRIDGE_SECRET) {
      const provided = String(req.headers['x-bridge-secret'] || '');
      if (!provided || !timingSafeEqualStr(provided, BRIDGE_SECRET)) {
        return sendJson(res, 401, { error: 'Unauthorized bridge caller' });
      }
    }

    if (req.method === 'POST') {
      const ctype = String(req.headers['content-type'] || '').trim().toLowerCase();
      if (!ctype.startsWith('application/json')) {
        return sendJson(res, 415, { error: 'Content-Type must be application/json' });
      }
    }

    // /sessions/:workspaceId/:action
    if (parts[0] === 'sessions' && parts.length >= 3) {
      const rawWsId = parts[1];
      if (!isValidWorkspaceId(rawWsId)) {
        return sendJson(res, 400, { error: 'Invalid workspaceId' });
      }
      const wsId = rawWsId;
      const action = parts[2];

      if (req.method === 'POST' && action === 'start') {
        const body = await readJsonBody(req);
        const result = await startWorkspaceSession(wsId, {
          phoneNumber: body.phoneNumber || '',
          mode: body.mode || 'pairing',
          reset: body.reset === true,
        });
        return sendJson(res, 200, result);
      }

      if (req.method === 'GET' && action === 'status') {
        return sendJson(res, 200, snapshotSession(wsId));
      }

      if (req.method === 'GET' && action === 'contacts') {
        const s = sessions.get(wsId);
        const query = url.searchParams.get('q') || '';
        const rawLimit = Number(url.searchParams.get('limit') || 50);
        const limit = Number.isFinite(rawLimit) ? Math.max(1, Math.min(500, rawLimit)) : 50;
        const contacts = s ? searchEntryContacts(s, query, limit) : [];
        return sendJson(res, 200, {
          workspaceId: wsId,
          connected: Boolean(s && s.status === 'connected'),
          total: s?.contacts ? s.contacts.size : 0,
          contacts,
        });
      }

      if (req.method === 'GET' && action === 'history') {
        const s = sessions.get(wsId);
        const digits = cleanPhoneDigits(url.searchParams.get('phone') || '');
        const rawLimit = Number(url.searchParams.get('limit') || 13);
        const limit = Number.isFinite(rawLimit) ? Math.max(1, Math.min(30, rawLimit)) : 13;
        const list = (s?.recentMessages && digits) ? (s.recentMessages.get(digits) || []).slice(-limit) : [];
        return sendJson(res, 200, {
          workspaceId: wsId,
          phone: digits ? `+${digits}` : '',
          messages: list,
        });
      }

      if (req.method === 'POST' && action === 'send') {
        const body = await readJsonBody(req);
        const s = sessions.get(wsId);
        if (s && ['connecting', 'initializing', 'reconnecting'].includes(s.status)) {
          return sendJson(res, 503, { error: 'WhatsApp Web is reconnecting.', retryable: true, sent: false });
        }
        if (!s || s.status !== 'connected' || !s.sock) {
          return sendJson(res, 409, { error: 'WhatsApp personal session is not connected.', sent: false });
        }
        const rawTo = String(body.toPhone || '').trim();
        const text = String(body.message || '').trim();
        if (!rawTo || !text) {
          return sendJson(res, 400, { error: 'toPhone and message are required.', sent: false });
        }
        if (!/^\+?[1-9][0-9]{7,14}$/.test(rawTo) || text.length > 4096) {
          return sendJson(res, 400, { error: 'Use an international number and a message of 1 to 4096 characters.', sent: false });
        }
        const reqId = body.requestId === undefined || body.requestId === null || body.requestId === ''
          ? ''
          : String(body.requestId).trim();
        if (reqId && !REQUEST_ID_RE.test(reqId)) {
          return sendJson(res, 400, { error: 'Invalid requestId format.', sent: false });
        }
        const key = reqId ? `${wsId}:${reqId}` : '';
        let operation = key ? pendingSends.get(key) : null;
        if (!operation) {
          if (pendingSends.size >= MAX_PENDING_SENDS) {
            return sendJson(res, 503, { error: 'Bridge send queue is busy. Retry shortly.', retryable: true, sent: false });
          }
          const targetJid = `${cleanPhoneDigits(rawTo)}@s.whatsapp.net`;
          const messageId = '3EB0' + crypto.randomBytes(16).toString('hex').toUpperCase();
          const pendingId = wsId + ':' + messageId;
          agentMessageIds.add(pendingId);
          setTimeout(() => agentMessageIds.delete(pendingId), 180000).unref?.();
          const sendPromise = s.sock.sendMessage(targetJid, { text }, { messageId });
          let timeoutId;
          operation = Promise.race([
            sendPromise,
            new Promise((_, reject) => {
              timeoutId = setTimeout(() => {
                const err = new Error('Send timed out');
                err.isTimeout = true;
                reject(err);
              }, SEND_TIMEOUT_MS);
              timeoutId.unref?.();
            }),
          ]).finally(() => {
            if (timeoutId) clearTimeout(timeoutId);
          });
          if (key) {
            pendingSends.set(key, operation);
            setTimeout(() => {
              if (pendingSends.get(key) === operation) pendingSends.delete(key);
            }, 180000).unref?.();
            operation.catch((err) => {
              const code = err?.output?.statusCode;
              const msg = String(err?.message || '').toLowerCase();
              const isPreSend = !err?.isTimeout && (
                [429, 503].includes(code) ||
                /connection closed|not open|socket closed|stream errored/.test(msg)
              );
              if (isPreSend && pendingSends.get(key) === operation) {
                pendingSends.delete(key);
              }
            });
          }
        }
        let sent;
        try {
          sent = await operation;
        } catch (sendErr) {
          const code = sendErr?.output?.statusCode;
          const msg = String(sendErr?.message || '').toLowerCase();
          if (sendErr?.isTimeout) {
            return sendJson(res, 504, { error: 'Send confirmation timed out. Check chat before retrying.' });
          }
          const isPreSend = [429, 503].includes(code) || /connection closed|not open|socket closed|stream errored/.test(msg);
          if (isPreSend) {
            return sendJson(res, 503, { error: 'WhatsApp Web is reconnecting.', retryable: true, sent: false });
          }
          return sendJson(res, 502, { error: 'Send could not be confirmed by WhatsApp.' });
        }
        if (!sent?.key?.id) return sendJson(res, 502, { error: 'Send was not acknowledged.' });
        if (!s.manualClose && sessions.get(wsId) === s) {
          recordRecentMessage(s, resolveSessionDir(wsId), cleanPhoneDigits(rawTo), {
            id: sent.key.id,
            direction: 'outbound',
            body: text,
            timestamp: Math.floor(Date.now() / 1000),
          });
        }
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
    const code = Number(err?.statusCode);
    if (code === 400 || code === 413) {
      return sendJson(res, code, { error: code === 413 ? 'Request body too large' : 'Invalid JSON body' });
    }
    logger.warn({ errName: err?.name || 'Error' }, 'Bridge request error');
    return sendJson(res, 500, { error: 'Bridge internal error' });
  }
});

server.listen(PORT, HOST, () => {
  console.log(`[PONDO-WA-BRIDGE] Listening on http://${HOST}:${PORT}`);
});
