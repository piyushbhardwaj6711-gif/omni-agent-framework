import type {
  AgentResponse,
  ChatSessionSummary,
  Conversation,
  DashboardData,
  KillSwitchStatus,
  Lead,
  LeadScoreBreakdown,
  NextBestAction,
  Property,
  WorkspaceSuggestionsResponse,
} from './types';
import type {
  Agent,
  AgentCatalog,
  AgentInput,
  AgentTestResult,
  AgentUpdateInput,
  AgentVersion,
  ValidationReport,
} from './agentTypes';
import type { Connector, ConnectorCatalog } from './connectorTypes';
import { clearAuthTokens, getAccessToken, refreshSession } from './auth';
import { notifyAuthExpired } from './events';

export class ApiError extends Error {
  status: number;
  code: string;

  constructor(message: string, status = 0, code = 'request_failed') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

async function parseApiError(response: Response): Promise<ApiError> {
  let code = 'request_failed';
  let message = `API Error ${response.status}: ${response.statusText}`;

  try {
    const body = await response.json();
    const detail = body?.detail;
    if (typeof detail === 'string') {
      message = detail;
    } else if (Array.isArray(detail) && detail.length > 0) {
      message = detail[0]?.msg ?? message;
    } else if (detail && typeof detail === 'object') {
      code = detail.code ?? code;
      message = detail.message ?? message;
    }
  } catch {
    // Non-JSON error body — keep the status-based message.
  }

  return new ApiError(message, response.status, code);
}

class ApiClient {
  private baseUrl: string;

  constructor() {
    this.baseUrl =
      (typeof import.meta !== 'undefined' && import.meta.env?.VITE_API_URL) ||
      '/api';
  }

  private async request<T>(
    endpoint: string,
    options: RequestInit = {},
    allowRetry = true,
  ): Promise<T> {
    const url = `${this.baseUrl}${endpoint}`;
    const headers = new Headers(options.headers);
    if (options.body && !(options.body instanceof FormData) && !(options.body instanceof Blob)) {
      headers.set('Content-Type', 'application/json');
    }

    const token = getAccessToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    let response: Response;
    const credMode: RequestCredentials = (() => {
      if (this.baseUrl.startsWith('http') && typeof window !== 'undefined') {
        try {
          if (new URL(this.baseUrl).origin !== window.location.origin) return 'include';
        } catch {
          // fallback
        }
      }
      return 'same-origin';
    })();
    try {
      response = await fetch(url, {
        ...options,
        headers,
        credentials: credMode,
      });
    } catch {
      throw new ApiError(
        options.signal?.aborted
          ? 'WhatsApp did not confirm the send in time. Check the chat before retrying.'
          : 'Unable to reach the PONDO server. Check your connection.',
        0,
        'network_error',
      );
    }

    if (!response.ok) {
      if (response.status === 401 && allowRetry) {
        try {
          // Rotate the refresh token, then retry once with the new access token.
          await refreshSession();
          return this.request<T>(endpoint, options, false);
        } catch {
          clearAuthTokens();
          notifyAuthExpired();
        }
      }
      throw await parseApiError(response);
    }

    if (response.headers.get('content-type')?.includes('text/csv')) {
      return response.blob() as Promise<T>;
    }
    if (response.status === 204) {
      return undefined as T;
    }
    return response.json() as Promise<T>;
  }

  knowledge<T>(path: string, options?: RequestInit) {
    return this.request<T>('/knowledge/' + path, options);
  }

  async listConversations(): Promise<{
    conversations: ChatSessionSummary[];
    total: number;
  }> {
    return this.request('/conversations');
  }

  async deleteConversation(conversationId: string): Promise<{ success: boolean }> {
    return this.request(`/conversations/${encodeURIComponent(conversationId)}`, {
      method: 'DELETE',
    });
  }

  async startConversation(): Promise<{
    conversation_id: string;
    welcome_message: string;
  }> {
    return this.request('/chat/start', { method: 'POST' });
  }

  async sendMessage(
    conversationId: string,
    content: string,
  ): Promise<AgentResponse> {
    const res = await this.request<any>(`/chat/${encodeURIComponent(conversationId)}/message`, {
      method: 'POST',
      body: JSON.stringify({ message: content, content }),
    });

    // Handle nested or top-level message format
    if (res.agent_response && !res.message) {
      return {
        message: res.agent_response.message,
        properties: res.agent_response.properties || [],
        actions_taken: res.agent_response.actions_taken || [],
        suggestions: res.agent_response.suggestions || [],
        lead_update: res.agent_response.lead_update,
        metadata: res.agent_response.metadata || {},
      };
    }

    return res as AgentResponse;
  }

  async getConversation(conversationId: string): Promise<Conversation> {
    return this.request(`/chat/${encodeURIComponent(conversationId)}`);
  }

  async getLeads(): Promise<Lead[]> {
    return this.request('/leads');
  }

  async getLead(
    leadId: string,
  ): Promise<{
    lead: Lead;
    score_breakdown: LeadScoreBreakdown;
    next_actions: NextBestAction[];
  }> {
    return this.request(`/leads/${encodeURIComponent(leadId)}`);
  }

  async executeLeadAction(
    leadId: string,
    action: string,
    notes = '',
  ): Promise<{ success: boolean; message: string; lead?: Lead | null }> {
    return this.request(`/leads/${encodeURIComponent(leadId)}/actions`, {
      method: 'POST',
      body: JSON.stringify({ action, notes }),
    });
  }

  async searchProperties(
    params: Record<string, string | number>,
  ): Promise<Property[]> {
    const searchParams = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      searchParams.append(key, String(value));
    });
    return this.request(`/properties?${searchParams.toString()}`);
  }

  sendBrochure(id:string,file:File) {
    return this.request('/connectors/whatsapp/conversations/'+encodeURIComponent(id)+'/brochure?filename='+encodeURIComponent(file.name),
      {method:'POST',body:file},false);
  }
  salesReport<T>() { return this.request<T>('/dashboard'); }
  recordOutcome(id:string, outcome:string) {
    return this.request('/leads/'+encodeURIComponent(id)+'/outcome',{method:'POST',body:JSON.stringify({outcome})});
  }
  eraseLead(id:string) { return this.request('/leads/'+encodeURIComponent(id)+'/erase',{method:'DELETE'}); }

  async getDashboard(): Promise<DashboardData> {
    return this.request('/dashboard');
  }

  // -------------------------------------------------------------------------
  // Agent Builder (Phase 3)
  // -------------------------------------------------------------------------

  async getAgentCatalog(): Promise<AgentCatalog> {
    return this.request('/agents/catalog');
  }

  async listAgents(): Promise<Agent[]> {
    const res = await this.request<{ agents: Agent[] }>('/agents');
    return res.agents;
  }

  async createAgent(input: AgentInput): Promise<Agent> {
    return this.request('/agents', {
      method: 'POST',
      body: JSON.stringify(input),
    });
  }

  async getAgent(agentId: string): Promise<Agent> {
    return this.request(`/agents/${encodeURIComponent(agentId)}`);
  }

  async updateAgent(agentId: string, changes: AgentUpdateInput): Promise<Agent> {
    return this.request(`/agents/${encodeURIComponent(agentId)}`, {
      method: 'PATCH',
      body: JSON.stringify(changes),
    });
  }

  async deleteAgent(agentId: string): Promise<void> {
    await this.request(`/agents/${encodeURIComponent(agentId)}`, {
      method: 'DELETE',
    });
  }

  async validateAgent(agentId: string): Promise<ValidationReport> {
    return this.request(`/agents/${encodeURIComponent(agentId)}/validate`, {
      method: 'POST',
    });
  }

  async publishAgent(agentId: string): Promise<Agent> {
    return this.request(`/agents/${encodeURIComponent(agentId)}/publish`, {
      method: 'POST',
    });
  }

  async pauseAgent(agentId: string): Promise<Agent> {
    return this.request(`/agents/${encodeURIComponent(agentId)}/pause`, {
      method: 'POST',
    });
  }

  async duplicateAgent(agentId: string): Promise<Agent> {
    return this.request(`/agents/${encodeURIComponent(agentId)}/duplicate`, {
      method: 'POST',
    });
  }

  async listAgentVersions(agentId: string): Promise<AgentVersion[]> {
    const res = await this.request<{ versions: AgentVersion[] }>(
      `/agents/${encodeURIComponent(agentId)}/versions`,
    );
    return res.versions;
  }

  async testAgent(agentId: string, message: string): Promise<AgentTestResult> {
    return this.request(`/agents/${encodeURIComponent(agentId)}/test`, {
      method: 'POST',
      body: JSON.stringify({ message }),
    });
  }

  // -------------------------------------------------------------------------
  // Connectors (Phase 4 — catalogue + WhatsApp connector)
  // -------------------------------------------------------------------------

  async getConnectors(): Promise<ConnectorCatalog> {
    return this.request('/connectors');
  }

  async getConnector(connectorId: string): Promise<Connector> {
    return this.request(`/connectors/${encodeURIComponent(connectorId)}`);
  }

  // -------------------------------------------------------------------------
  // WhatsApp Business Connector & Embedded Signup
  // -------------------------------------------------------------------------

  async getWhatsAppStatus(): Promise<any> {
    return this.request('/connectors/whatsapp/status');
  }

  async connectWhatsApp(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/connect', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async connectWhatsAppFromEnv(agentId?: string): Promise<any> {
    return this.request('/connectors/whatsapp/connect-env', {
      method: 'POST',
      body: JSON.stringify(agentId ? { agent_id: agentId } : {}),
    });
  }

  async startWhatsAppBridge(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/bridge/start', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getWhatsAppBridgeStatus(): Promise<any> {
    return this.request('/connectors/whatsapp/bridge/status');
  }

  async startWhatsAppEmbeddedSignup(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/embedded-signup/start', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async completeWhatsAppEmbeddedSignup(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/embedded-signup/complete', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async updateWhatsAppSettings(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/settings', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
  }

  async disconnectWhatsApp(): Promise<any> {
    return this.request('/connectors/whatsapp/disconnect', {
      method: 'POST',
    });
  }

  whatsappReview<T>(path: string, options: RequestInit = {}): Promise<T> {
    return this.request<T>('/connectors/whatsapp/reviews' + path, options);
  }

  whatsappBatch<T>(path: string, options: RequestInit = {}): Promise<T> {
    return this.request<T>('/connectors/whatsapp/batches' + path, options);
  }

  async sendWhatsAppTestMessage(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/test-message', {
      signal: AbortSignal.timeout(75000),
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getWhatsAppStats(): Promise<any> {
    return this.request('/connectors/whatsapp/stats');
  }

  async getWhatsAppTemplates(): Promise<any> {
    return this.request('/connectors/whatsapp/templates');
  }

  // -------------------------------------------------------------------------
  // WhatsApp Inbox & Human Handoff
  // -------------------------------------------------------------------------

  async listWhatsAppConversations(params?: {
    status?: string;
    handler?: string;
    unread_only?: boolean;
    q?: string;
    limit?: number;
    offset?: number;
  }): Promise<any> {
    const sp = new URLSearchParams();
    if (params?.status && params.status !== 'all') sp.set('status', params.status);
    if (params?.handler && params.handler !== 'all') sp.set('handler', params.handler);
    if (params?.unread_only) sp.set('unread_only', 'true');
    if (params?.q) sp.set('q', params.q);
    if (params?.limit) sp.set('limit', String(params.limit));
    if (params?.offset) sp.set('offset', String(params.offset));
    const qs = sp.toString();
    return this.request(`/connectors/whatsapp/conversations${qs ? `?${qs}` : ''}`);
  }

  async getWhatsAppConversation(conversationId: string): Promise<any> {
    return this.request(`/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}`);
  }

  async getWhatsAppConversationMessages(conversationId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/messages`,
    );
  }

  async sendWhatsAppConversationMessage(
    conversationId: string,
    message: string,
  ): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/messages`,
      {
        signal: AbortSignal.timeout(75000),
        method: 'POST',
        body: JSON.stringify({ message }),
      },
    );
  }

  async sendWhatsAppConversationTemplate(
    conversationId: string,
    template_name: string,
    language_code = 'en_US',
  ): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/template`,
      {
        signal: AbortSignal.timeout(75000),
        method: 'POST',
        body: JSON.stringify({ template_name, language_code }),
      },
    );
  }

  async markWhatsAppConversationRead(conversationId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/read`,
      { method: 'POST' },
    );
  }

  async handoffWhatsAppToHuman(conversationId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/handoff`,
      { method: 'POST' },
    );
  }

  async resumeWhatsAppAI(conversationId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/resume-ai`,
      { method: 'POST' },
    );
  }

  async pauseWhatsAppAI(conversationId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/pause-ai`,
      { method: 'POST' },
    );
  }

  async closeWhatsAppConversation(conversationId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/close`,
      { method: 'POST' },
    );
  }

  async assignWhatsAppConversationAgent(
    conversationId: string,
    agentId: string | null,
  ): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/agent`,
      {
        method: 'PATCH',
        body: JSON.stringify({ agent_id: agentId }),
      },
    );
  }

  async getWhatsAppConversationExecutions(conversationId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/conversations/${encodeURIComponent(conversationId)}/executions`,
    );
  }

  async getWhatsAppCustomer(customerId: string): Promise<any> {
    return this.request(`/connectors/whatsapp/customers/${encodeURIComponent(customerId)}`);
  }

  async updateWhatsAppCustomer(customerId: string, updates: any): Promise<any> {
    return this.request(`/connectors/whatsapp/customers/${encodeURIComponent(customerId)}`, {
      method: 'PATCH',
      body: JSON.stringify(updates),
    });
  }

  // -------------------------------------------------------------------------
  // WhatsApp Deals & AI Negotiation
  // -------------------------------------------------------------------------

  async listWhatsAppDeals(statusFilter?: string): Promise<any> {
    const qs = statusFilter && statusFilter !== 'all' ? `?status=${encodeURIComponent(statusFilter)}` : '';
    return this.request(`/connectors/whatsapp/deals${qs}`);
  }

  async createWhatsAppDeal(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/deals', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async bulkCreateWhatsAppDeals(deals: any[]): Promise<any> {
    return this.request('/connectors/whatsapp/deals/bulk', {
      method: 'POST',
      body: JSON.stringify({ deals }),
    });
  }

  async updateWhatsAppDeal(dealId: string, updates: any): Promise<any> {
    return this.request(`/connectors/whatsapp/deals/${encodeURIComponent(dealId)}`, {
      method: 'PATCH',
      body: JSON.stringify(updates),
    });
  }

  async startWhatsAppDeal(dealId: string, payload?: any): Promise<any> {
    return this.request(`/connectors/whatsapp/deals/${encodeURIComponent(dealId)}/start`, {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    });
  }

  async startAllWhatsAppDeals(payload?: any): Promise<any> {
    return this.request('/connectors/whatsapp/deals/start-all', {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    });
  }

  // -------------------------------------------------------------------------
  // Customer Reports & Scheduled Tasks
  // -------------------------------------------------------------------------

  async listWhatsAppCustomerReports(limit = 100): Promise<any> {
    return this.request(`/connectors/whatsapp/customers/reports?limit=${limit}`);
  }

  async refreshWhatsAppCustomerReport(customerId: string): Promise<any> {
    return this.request(
      `/connectors/whatsapp/customers/${encodeURIComponent(customerId)}/report/refresh`,
      { method: 'POST' },
    );
  }

  async listWhatsAppSchedules(statusFilter?: string, customerId?: string): Promise<any> {
    const q = new URLSearchParams();
    if (statusFilter && statusFilter !== 'all') q.set('status', statusFilter);
    if (customerId) q.set('customer_id', customerId);
    const qs = q.toString();
    return this.request(`/connectors/whatsapp/schedules${qs ? `?${qs}` : ''}`);
  }

  async createWhatsAppSchedule(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/schedules', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async pauseWhatsAppSchedule(taskId: string): Promise<any> {
    return this.request(`/connectors/whatsapp/schedules/${encodeURIComponent(taskId)}/pause`, {
      method: 'POST',
    });
  }

  async resumeWhatsAppSchedule(taskId: string): Promise<any> {
    return this.request(`/connectors/whatsapp/schedules/${encodeURIComponent(taskId)}/resume`, {
      method: 'POST',
    });
  }

  async cancelWhatsAppSchedule(taskId: string): Promise<any> {
    return this.request(`/connectors/whatsapp/schedules/${encodeURIComponent(taskId)}/cancel`, {
      method: 'POST',
    });
  }

  async getWorkspaceSuggestions(): Promise<WorkspaceSuggestionsResponse> {
    return this.request('/conversations/workspace-suggestions');
  }

  async getKillSwitchStatus(): Promise<KillSwitchStatus> {
    return this.request('/workspaces/kill-switch');
  }

  async activateKillSwitch(
    reason = 'Emergency AI Kill Switch pressed by user',
  ): Promise<KillSwitchStatus> {
    return this.request('/workspaces/kill-switch/activate', {
      method: 'POST',
      body: JSON.stringify({ reason }),
    });
  }

  async deactivateKillSwitch(): Promise<KillSwitchStatus> {
    return this.request('/workspaces/kill-switch/deactivate', {
      method: 'POST',
    });
  }

  async runNowWhatsAppSchedule(taskId: string): Promise<any> {
    return this.request(`/connectors/whatsapp/schedules/${encodeURIComponent(taskId)}/run-now`, {
      method: 'POST',
    });
  }
}

export const api = new ApiClient();
