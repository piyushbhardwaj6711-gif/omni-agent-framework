/** Types mirroring the connectors API (`backend/connectors/schemas.py`). */

export type ConnectorStatus = 'not_available' | 'not_configured' | 'connected';

export interface Connector {
  id: string;
  name: string;
  provider: string;
  category: string;
  description: string;
  auth_type: string;
  required_configuration: string[];
  scopes: string[];
  capabilities: string[];
  setup_steps: string[];
  docs_url: string;
  available: boolean;
  connected: boolean;
  status: ConnectorStatus;
  status_label: string;
  unavailable_reason?: string | null;
}

export interface ConnectorCatalog {
  generated_by: string;
  connectors: Connector[];
}

// ---------------------------------------------------------------------------
// WhatsApp Business Connector
// ---------------------------------------------------------------------------

export interface WhatsAppConnectPayload {
  waba_id: string;
  phone_number_id: string;
  access_token: string;
  verify_token?: string;
  app_secret?: string;
  agent_id?: string;
}

export interface WhatsAppStatus {
  connected: boolean;
  status: string;
  waba_id?: string | null;
  phone_number_id?: string | null;
  display_phone_number?: string | null;
  verified_name?: string | null;
  verify_token?: string | null;
  webhook_url: string;
  agent_id?: string | null;
  agent_name?: string | null;
  last_webhook_at?: string | null;
  status_details?: string | null;
}

export interface WhatsAppTestMessagePayload {
  to_phone: string;
  message?: string;
}

export interface WhatsAppTestMessageResult {
  success: boolean;
  message_id: string;
  to_phone: string;
}
