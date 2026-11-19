import type {
  AgentResponse,
  Conversation,
  DashboardData,
  Lead,
  LeadScoreBreakdown,
  NextBestAction,
  Property,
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
    if (options.body && !(options.body instanceof FormData)) {
      headers.set('Content-Type', 'application/json');
    }

    const token = getAccessToken();
    if (token) {
      headers.set('Authorization', `Bearer ${token}`);
    }

    let response: Response;
    try {
      response = await fetch(url, {
        ...options,
        headers,
        credentials: 'same-origin',
      });
    } catch {
      throw new ApiError(
        'Unable to reach the PONDO server. Check your connection.',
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

    if (response.status === 204) {
      return undefined as T;
    }
    return response.json() as Promise<T>;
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
    const res = await this.request<any>(`/chat/${conversationId}/message`, {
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
    return this.request(`/chat/${conversationId}`);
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
    return this.request(`/leads/${leadId}`);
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
  // WhatsApp Business Connector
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

  async disconnectWhatsApp(): Promise<any> {
    return this.request('/connectors/whatsapp/disconnect', {
      method: 'POST',
    });
  }

  async sendWhatsAppTestMessage(payload: any): Promise<any> {
    return this.request('/connectors/whatsapp/test-message', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }
}

export const api = new ApiClient();
