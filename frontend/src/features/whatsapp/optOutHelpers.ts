import type {
  AgentExecutionRecord,
  CustomerIntelligenceReport,
  WhatsAppConversation,
  WhatsAppMessageItem,
} from '../../services/connectorTypes';

export interface ConversationComplianceState {
  /** True when the server holds conversation.status === 'paused' (e.g. STOP hold). */
  isServerPaused: boolean;
  /** True when server metadata or inbound messages indicate STOP / opt-out. */
  isOptedOut: boolean;
  /** Exact server status & handler string for transparent display. */
  rawStateLabel: string;
}

const STOP_RE =
  /\b(stop(?:\s+(?:messaging|texting|calling|contacting|bothering))?|unsubscribe|opt(?:ed)?[\s-]?out|do\s+not\s+(?:contact|message|text)|don'?t\s+(?:contact|message|text)|no\s+more\s+messages|remove\s+me|leave\s+me\s+alone|not\s+interested|band\s+karo?|mat\s+bhejo)\b/i;

export function normalizePhoneDigits(phone?: string | null): string {
  return (phone || '').replace(/\D+/g, '');
}

export function phonesMatch(a?: string | null, b?: string | null): boolean {
  const da = normalizePhoneDigits(a);
  const db = normalizePhoneDigits(b);
  return da.length >= 8 && da === db;
}

export function isReportOptedOut(
  report?: Pick<CustomerIntelligenceReport, 'detected_intent' | 'interest_level' | 'summary'> | null,
): boolean {
  if (!report) return false;
  const intentLower = (report.detected_intent || '').toLowerCase();
  const summaryLower = (report.summary || '').toLowerCase();
  return (
    report.interest_level === 'paused' ||
    intentLower.includes('opt-out') ||
    intentLower.includes('opt out') ||
    intentLower.includes('opted out') ||
    intentLower.includes('opted_out') ||
    intentLower.includes('de-escalated') ||
    summaryLower.includes('sent stop') ||
    summaryLower.includes('opted out')
  );
}

export function getConversationComplianceState(
  conversation:
    | Pick<WhatsAppConversation, 'status' | 'handler_type' | 'last_message_preview' | 'opted_out'>
    | null
    | undefined,
  report?: Pick<CustomerIntelligenceReport, 'detected_intent' | 'interest_level' | 'summary'> | null,
  messages?: Pick<WhatsAppMessageItem, 'direction' | 'body'>[],
  executions?: Pick<AgentExecutionRecord, 'intent'>[],
): ConversationComplianceState {
  if (!conversation) {
    return { isServerPaused: false, isOptedOut: false, rawStateLabel: '' };
  }

  const isServerPaused = conversation.status === 'paused';
  // Backend webhook/inbound STOP handler uniquely sets status='paused' + handler_type='human'
  // (manual Take Over sets status='human_handling'; manual Pause AI sets handler_type='paused').
  const serverOptOutHold = isServerPaused && conversation.handler_type === 'human';
  const reportIndicatesOptOut = isReportOptedOut(report);
  const executionOptOut = Boolean(
    executions?.some((ex) => ex.intent === 'CUSTOMER_DEESCALATED'),
  );
  const inboundStopMessage = Boolean(
    messages?.some(
      (m) => m.direction === 'inbound' && STOP_RE.test((m.body || '').trim()),
    ),
  );
  const previewIndicatesStop = Boolean(
    (isServerPaused || conversation.status === 'human_handling') &&
      conversation.last_message_preview &&
      STOP_RE.test(conversation.last_message_preview.trim()),
  );

  return {
    isServerPaused,
    isOptedOut: conversation.opted_out ?? (
      serverOptOutHold ||
      reportIndicatesOptOut ||
      executionOptOut ||
      inboundStopMessage ||
      previewIndicatesStop),
    rawStateLabel: `status: ${conversation.status}, handler: ${conversation.handler_type}`,
  };
}
