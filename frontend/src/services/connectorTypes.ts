/** Types mirroring the connectors, Embedded Signup, and WhatsApp Inbox APIs. */

export type ConnectorStatus =
  | 'not_available'
  | 'not_configured'
  | 'connected'
  | 'reconnecting'
  | 'error';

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

export interface WhatsAppEmbeddedSignupStartPayload {
  country_code: string;
  phone_number: string;
  agent_id?: string;
}

export interface WhatsAppEmbeddedSignupStartResult {
  valid: boolean;
  normalized_phone: string;
  embedded_signup_available: boolean;
  meta_app_id?: string | null;
  embedded_signup_config_id?: string | null;
  state_nonce: string;
  message: string;
}

export interface WhatsAppEmbeddedSignupCompletePayload {
  state_nonce: string;
  code: string;
  waba_id: string;
  phone_number_id?: string;
  agent_id?: string;
}

export interface WhatsAppSettingsUpdatePayload {
  agent_id?: string | null;
  automation_paused?: boolean;
  handoff_enabled?: boolean;
}

export interface WhatsAppInboxStats {
  total_conversations: number;
  active_conversations: number;
  human_handling: number;
  total_unread: number;
  total_customers: number;
  total_messages: number;
}

export interface WhatsAppStatus {
  tenant_restricted?: boolean;
  emergency_stop?: boolean;
  setup_state?: 'not_started' | 'in_progress' | 'incomplete' | 'connected' | 'failed' | 'expired_auth' | 'disconnected';
  integration_mode?: 'synthetic' | 'personal_demo' | 'meta';
  live_connected?: boolean;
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
  business_account_status?: string | null;
  messaging_capability_status?: string | null;
  automation_paused?: boolean;
  handoff_enabled?: boolean;
  connected_at?: string | null;
  last_webhook_at?: string | null;
  status_details?: string | null;
  embedded_signup_available?: boolean;
  env_credentials_available?: boolean;
  bridge_available?: boolean;
  transport?: 'meta_cloud' | 'wa_web_bridge';
  meta_app_id?: string | null;
  embedded_signup_config_id?: string | null;
  stats?: WhatsAppInboxStats | null;
}

export interface WhatsAppBridgeStartPayload {
  phone_number?: string;
  mode?: 'pairing' | 'qr';
  agent_id?: string;
  reset?: boolean;
}

export interface WhatsAppBridgeStatusResult {
  workspace_id: string;
  status: string;
  transport: 'wa_web_bridge';
  pairing_code?: string | null;
  qr_data_url?: string | null;
  display_phone_number?: string | null;
  name?: string | null;
  last_error?: string | null;
  connected: boolean;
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

// ---------------------------------------------------------------------------
// WhatsApp Inbox & Human Handoff
// ---------------------------------------------------------------------------

export type ConversationStatusType = 'active' | 'human_handling' | 'paused' | 'closed';
export type HandlerType = 'ai' | 'human' | 'paused';

export interface WhatsAppConversation {
  opted_out?: boolean | null;
  unknown_delivery?: boolean;
  id: string;
  workspace_id: string;
  customer_id: string;
  customer_name: string;
  customer_phone: string;
  agent_id?: string | null;
  agent_name?: string | null;
  status: ConversationStatusType;
  handler_type: HandlerType;
  handled_by_user_id?: string | null;
  subject: string;
  unread_count: number;
  message_count: number;
  last_message_preview: string;
  last_message_at?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  active_deal?: WhatsAppDeal | null;
}

export type DealStatus =
  | 'pending'
  | 'negotiating'
  | 'agreed'
  | 'escalated'
  | 'closed_won'
  | 'closed_lost';

export interface WhatsAppDeal {
  id: string;
  workspace_id: string;
  connection_id?: string | null;
  customer_id?: string | null;
  conversation_id?: string | null;
  agent_id?: string | null;
  agent_name?: string | null;
  title: string;
  customer_name: string;
  customer_phone: string;
  currency: string;
  asking_price: number;
  target_price: number;
  floor_price: number;
  current_offer?: number | null;
  counter_offer?: number | null;
  status: DealStatus;
  terms: string;
  last_note: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface WhatsAppDealCreatePayload {
  title: string;
  customer_name: string;
  customer_phone: string;
  currency?: string;
  asking_price: number;
  target_price?: number;
  floor_price: number;
  terms?: string;
  agent_id?: string;
}

export interface WhatsAppDealStartPayload {
  use_template?: boolean;
  template_name?: string;
  language_code?: string;
  custom_opening?: string;
}

export interface WhatsAppMessageItem {
  id: string;
  direction: 'inbound' | 'outbound';
  from_phone: string;
  to_phone: string;
  message_type: string;
  body: string;
  status: string;
  error_code?: string | null;
  error_message?: string | null;
  sender_type?: 'customer' | 'ai' | 'human';
  agent_name?: string | null;
  conversation_id?: string | null;
  created_at?: string | null;
}

export interface CustomerCommunicationProfile {
  language: string;
  language_code: string;
  tone: string;
  verbosity: string;
  adaptation_guidance: string;
}

export interface ConversationHighlightItem {
  sender: string;
  direction: 'inbound' | 'outbound' | string;
  text: string;
  created_at?: string | null;
}

export interface CustomerIntelligenceReport {
  customer_id: string;
  customer_name: string;
  customer_phone: string;
  summary: string;
  detected_intent: string;
  interest_level: 'hot' | 'warm' | 'cold' | 'paused' | 'closed_won' | string;
  sentiment: 'positive' | 'neutral' | 'hesitant' | 'frustrated' | string;
  communication_profile: CustomerCommunicationProfile;
  key_facts: string[];
  owner_suggestion?: string;
  pondo_suggestion?: string;
  next_recommended_action: string;
  conversation_highlights?: ConversationHighlightItem[];
  last_customer_reply?: string | null;
  last_ai_message?: string | null;
  outbound_messages?: number;
  conversation_id?: string | null;
  conversation_status?: string | null;
  handler_type?: string | null;
  active_task?: string | null;
  active_deal?: {
    id: string;
    title: string;
    status: string;
    asking_price: number;
    target_price: number;
    current_offer?: number | null;
    currency: string;
  } | null;
  pending_schedules_count: number;
  total_messages: number;
  inbound_messages: number;
  last_message_preview?: string;
  last_customer_message_at?: string | null;
  updated_at?: string | null;
}

export interface WhatsAppScheduledTask {
  id: string;
  workspace_id: string;
  connection_id?: string | null;
  customer_id?: string | null;
  conversation_id?: string | null;
  deal_id?: string | null;
  agent_id?: string | null;
  task_type: 'NEGOTIATE_DEAL' | 'CUSTOM_TASK' | 'FOLLOW_UP' | 'SELF_REMINDER' | string;
  created_by: 'owner' | 'ai_self_reminder' | string;
  title: string;
  instructions: string;
  customer_phone: string;
  customer_name: string;
  schedule_mode: 'once' | 'daily' | 'weekly' | 'interval' | string;
  interval_minutes?: number | null;
  timezone: string;
  run_at_time_str?: string | null;
  next_run_at: string;
  run_count: number;
  max_runs?: number | null;
  stop_on_customer_reply: boolean;
  status: 'scheduled' | 'completed' | 'paused' | 'cancelled' | 'failed' | string;
  last_run_at?: string | null;
  last_message_id?: string | null;
  last_result: string;
  last_error?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface WhatsAppScheduledTaskCreatePayload {
  customer_phone: string;
  customer_name?: string;
  title: string;
  instructions?: string;
  task_type?: string;
  schedule_text?: string;
  next_run_at_iso?: string;
  schedule_mode?: string;
  interval_minutes?: number;
  max_runs?: number;
  stop_on_customer_reply?: boolean;
  deal_payload?: Record<string, unknown>;
}

export interface WhatsAppCustomerDetail {
  id: string;
  phone: string;
  name: string;
  profile_name?: string | null;
  email?: string | null;
  notes: string;
  tags: string[];
  first_seen_at?: string | null;
  last_seen_at?: string | null;
  conversation_count?: number;
  total_messages?: number;
  report?: CustomerIntelligenceReport | null;
  schedules?: WhatsAppScheduledTask[];
}

export interface AgentExecutionRecord {
  id: string;
  agent_id?: string | null;
  tool_name?: string | null;
  intent: string;
  success: boolean;
  error_message?: string | null;
  duration_ms?: number | null;
  response_text: string;
  created_at?: string | null;
}

export interface WhatsAppTemplateItem {
  name: string;
  language: string;
  status: string;
  category: string;
}
