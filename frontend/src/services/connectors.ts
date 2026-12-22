/** Connector catalogue, WhatsApp Embedded Signup, and Inbox data access. */

import { api } from './api';
import type {
  AgentExecutionRecord,
  Connector,
  ConnectorCatalog,
  CustomerIntelligenceReport,
  WhatsAppBridgeStartPayload,
  WhatsAppBridgeStatusResult,
  WhatsAppConnectPayload,
  WhatsAppConversation,
  WhatsAppCustomerDetail,
  WhatsAppDeal,
  WhatsAppDealCreatePayload,
  WhatsAppDealStartPayload,
  WhatsAppEmbeddedSignupCompletePayload,
  WhatsAppEmbeddedSignupStartPayload,
  WhatsAppEmbeddedSignupStartResult,
  WhatsAppInboxStats,
  WhatsAppMessageItem,
  WhatsAppScheduledTask,
  WhatsAppScheduledTaskCreatePayload,
  WhatsAppSettingsUpdatePayload,
  WhatsAppStatus,
  WhatsAppTemplateItem,
  WhatsAppTestMessagePayload,
  WhatsAppTestMessageResult,
} from './connectorTypes';

export * from './connectorTypes';

export function listConnectors(): Promise<ConnectorCatalog> {
  return api.getConnectors();
}

export function getConnector(connectorId: string): Promise<Connector> {
  return api.getConnector(connectorId);
}

// ---------------------------------------------------------------------------
// WhatsApp Business Connector
// ---------------------------------------------------------------------------

export function getWhatsAppStatus(): Promise<WhatsAppStatus> {
  return api.getWhatsAppStatus();
}

export function connectWhatsApp(payload: WhatsAppConnectPayload): Promise<WhatsAppStatus> {
  return api.connectWhatsApp(payload);
}

export function connectWhatsAppFromEnv(agentId?: string): Promise<WhatsAppStatus> {
  return api.connectWhatsAppFromEnv(agentId);
}

export function startWhatsAppBridge(
  payload: WhatsAppBridgeStartPayload,
): Promise<WhatsAppBridgeStatusResult> {
  return api.startWhatsAppBridge(payload);
}

export function getWhatsAppBridgeStatus(): Promise<WhatsAppBridgeStatusResult> {
  return api.getWhatsAppBridgeStatus();
}

export function startWhatsAppEmbeddedSignup(
  payload: WhatsAppEmbeddedSignupStartPayload,
): Promise<WhatsAppEmbeddedSignupStartResult> {
  return api.startWhatsAppEmbeddedSignup(payload);
}

export function completeWhatsAppEmbeddedSignup(
  payload: WhatsAppEmbeddedSignupCompletePayload,
): Promise<WhatsAppStatus> {
  return api.completeWhatsAppEmbeddedSignup(payload);
}

export function updateWhatsAppSettings(
  payload: WhatsAppSettingsUpdatePayload,
): Promise<WhatsAppStatus> {
  return api.updateWhatsAppSettings(payload);
}

export function disconnectWhatsApp(): Promise<{ success: boolean }> {
  return api.disconnectWhatsApp();
}

export function sendWhatsAppTestMessage(
  payload: WhatsAppTestMessagePayload,
): Promise<WhatsAppTestMessageResult> {
  return api.sendWhatsAppTestMessage(payload);
}

export function getWhatsAppStats(): Promise<WhatsAppInboxStats> {
  return api.getWhatsAppStats();
}

export async function getWhatsAppTemplates(): Promise<WhatsAppTemplateItem[]> {
  const res = await api.getWhatsAppTemplates();
  return res.templates ?? [];
}

// ---------------------------------------------------------------------------
// WhatsApp Inbox & Human Handoff
// ---------------------------------------------------------------------------

export function listWhatsAppConversations(params?: {
  status?: string;
  handler?: string;
  unread_only?: boolean;
  q?: string;
  limit?: number;
  offset?: number;
}): Promise<{ conversations: WhatsAppConversation[]; total: number }> {
  return api.listWhatsAppConversations(params);
}

export function getWhatsAppConversation(conversationId: string): Promise<WhatsAppConversation> {
  return api.getWhatsAppConversation(conversationId);
}

export function getWhatsAppConversationMessages(
  conversationId: string,
): Promise<{ messages: WhatsAppMessageItem[]; count: number }> {
  return api.getWhatsAppConversationMessages(conversationId);
}

export function sendWhatsAppConversationMessage(
  conversationId: string,
  message: string,
): Promise<{ message: WhatsAppMessageItem }> {
  return api.sendWhatsAppConversationMessage(conversationId, message);
}

export function sendWhatsAppConversationTemplate(
  conversationId: string,
  templateName: string,
  languageCode = 'en_US',
): Promise<{ message: WhatsAppMessageItem }> {
  return api.sendWhatsAppConversationTemplate(conversationId, templateName, languageCode);
}

export function markWhatsAppConversationRead(conversationId: string): Promise<{ success: boolean }> {
  return api.markWhatsAppConversationRead(conversationId);
}

export function handoffWhatsAppToHuman(conversationId: string): Promise<WhatsAppConversation> {
  return api.handoffWhatsAppToHuman(conversationId);
}

export function resumeWhatsAppAI(conversationId: string): Promise<WhatsAppConversation> {
  return api.resumeWhatsAppAI(conversationId);
}

export function pauseWhatsAppAI(conversationId: string): Promise<WhatsAppConversation> {
  return api.pauseWhatsAppAI(conversationId);
}

export function closeWhatsAppConversation(conversationId: string): Promise<WhatsAppConversation> {
  return api.closeWhatsAppConversation(conversationId);
}

export function assignWhatsAppConversationAgent(
  conversationId: string,
  agentId: string | null,
): Promise<WhatsAppConversation> {
  return api.assignWhatsAppConversationAgent(conversationId, agentId);
}

export async function getWhatsAppConversationExecutions(
  conversationId: string,
): Promise<AgentExecutionRecord[]> {
  const res = await api.getWhatsAppConversationExecutions(conversationId);
  return res.executions ?? [];
}

export function getWhatsAppCustomer(customerId: string): Promise<WhatsAppCustomerDetail> {
  return api.getWhatsAppCustomer(customerId);
}

export function updateWhatsAppCustomer(
  customerId: string,
  updates: Partial<Pick<WhatsAppCustomerDetail, 'name' | 'email' | 'notes' | 'tags'>>,
): Promise<WhatsAppCustomerDetail> {
  return api.updateWhatsAppCustomer(customerId, updates);
}

// ---------------------------------------------------------------------------
// WhatsApp Deals & AI Negotiation
// ---------------------------------------------------------------------------

export async function listWhatsAppDeals(statusFilter?: string): Promise<WhatsAppDeal[]> {
  const res = await api.listWhatsAppDeals(statusFilter);
  return res.deals ?? [];
}

export async function createWhatsAppDeal(payload: WhatsAppDealCreatePayload): Promise<WhatsAppDeal> {
  const res = await api.createWhatsAppDeal(payload);
  return res.deal;
}

export async function bulkCreateWhatsAppDeals(
  deals: WhatsAppDealCreatePayload[],
): Promise<WhatsAppDeal[]> {
  const res = await api.bulkCreateWhatsAppDeals(deals);
  return res.deals ?? [];
}

export async function updateWhatsAppDeal(
  dealId: string,
  updates: Partial<WhatsAppDealCreatePayload & { status: string }>,
): Promise<WhatsAppDeal> {
  const res = await api.updateWhatsAppDeal(dealId, updates);
  return res.deal;
}

export function startWhatsAppDeal(
  dealId: string,
  payload?: WhatsAppDealStartPayload,
): Promise<{ deal: WhatsAppDeal; conversation_id: string; message_id: string | null; review_id?: string }> {
  return api.startWhatsAppDeal(dealId, payload);
}

export function startAllWhatsAppDeals(
  payload?: WhatsAppDealStartPayload,
): Promise<{ started: Array<{ deal: WhatsAppDeal; conversation_id: string; review_id?: string }>; failed: Array<{ deal_id: string; error: string }> }> {
  return api.startAllWhatsAppDeals(payload);
}

// ---------------------------------------------------------------------------
// Customer Reports & Scheduled Tasks
// ---------------------------------------------------------------------------

export async function listWhatsAppCustomerReports(
  limit = 100,
): Promise<CustomerIntelligenceReport[]> {
  const res = await api.listWhatsAppCustomerReports(limit);
  return res.reports ?? [];
}

export async function refreshWhatsAppCustomerReport(
  customerId: string,
): Promise<CustomerIntelligenceReport> {
  const res = await api.refreshWhatsAppCustomerReport(customerId);
  return res.report;
}

export async function listWhatsAppSchedules(
  statusFilter?: string,
  customerId?: string,
): Promise<WhatsAppScheduledTask[]> {
  const res = await api.listWhatsAppSchedules(statusFilter, customerId);
  return res.schedules ?? [];
}

export async function createWhatsAppSchedule(
  payload: WhatsAppScheduledTaskCreatePayload,
): Promise<WhatsAppScheduledTask> {
  const res = await api.createWhatsAppSchedule(payload);
  return res.schedule;
}

export async function pauseWhatsAppSchedule(taskId: string): Promise<WhatsAppScheduledTask> {
  const res = await api.pauseWhatsAppSchedule(taskId);
  return res.schedule;
}

export async function resumeWhatsAppSchedule(taskId: string): Promise<WhatsAppScheduledTask> {
  const res = await api.resumeWhatsAppSchedule(taskId);
  return res.schedule;
}

export async function cancelWhatsAppSchedule(taskId: string): Promise<WhatsAppScheduledTask> {
  const res = await api.cancelWhatsAppSchedule(taskId);
  return res.schedule;
}

export async function runNowWhatsAppSchedule(taskId: string): Promise<WhatsAppScheduledTask> {
  const res = await api.runNowWhatsAppSchedule(taskId);
  return res.schedule;
}
