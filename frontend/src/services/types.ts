export interface Property {
  id: string;
  project_id: string;
  name: string;
  developer: string;
  address: {
    area: string;
    city: string;
  };
  bhk: number;
  area_sqft: number;
  price_lakhs: number;
  price_per_sqft: number;
  floor: number;
  total_floors: number;
  amenities: string[];
  status: string;
  rera_id: string;
  description: string;
  possession_date: string;
}

export interface Lead {
  source?: string;
  summary?: {
    confirmed: Record<string,string|number>;
    stated_at: Record<string,string|null>;
    unknown: string[]; stale: string[]; conflicts: string[];
    restrictions: string[]; next_action: string; review_days: number;
  };
  id: string;
  customer_name: string;
  phone: string;
  email: string;
  status: string;
  temperature: string;
  requirements: string;
  budget_min: number;
  budget_max: number;
  preferred_locations: string[];
  bhk_preference: number;
  financing_needed: boolean;
  score: number;
  conversion_probability: number;
  notes: string;
  created_at: string;
  updated_at: string;
}

export interface LeadScoreBreakdown {
  budget_fit: number;
  location_match: number;
  urgency: number;
  engagement: number;
  financing_readiness: number;
  overall: number;
}

export interface NextBestAction {
  action: string;
  priority: string;
  reason: string;
  deadline: string | null;
}

export interface Message {
  id: string;
  role: 'user' | 'agent' | 'system';
  content: string;
  timestamp: string;
  metadata?: Record<string, unknown>;
}

export interface Conversation {
  id: string;
  messages: Message[];
  created_at: string;
  status: string;
}

export interface ChatSessionSummary {
  id: string;
  workspace_id: string;
  title: string;
  preview: string;
  message_count: number;
  status: string;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface AgentResponse {
  message: string;
  properties?: Property[];
  lead_update?: Partial<Lead>;
  actions_taken?: string[];
  suggestions?: string[];
  metadata?: Record<string, unknown>;
}

export interface DashboardData {
  mode?: string;
  metrics?: { pipeline_value_cr?: string };
  total_leads: number;
  hot_leads: number;
  warm_leads: number;
  cold_leads: number;
  recent_activities: ActivityItem[];
  top_leads: Lead[];
  next_actions: NextBestAction[];
}

export interface SiteVisit {
  id: string;
  lead_id: string;
  property_id: string;
  scheduled_date: string;
  scheduled_time: string;
  status: string;
}

export interface ActivityItem {
  id: string;
  timestamp: string;
  actor: string;
  action: string;
  details: string;
}

export interface KillSwitchStatus {
  workspace_id: string;
  active: boolean;
  activated_at?: string | null;
  activated_by?: string | null;
  reason?: string;
  active_agents: number;
  paused_agents: number;
  scheduled_tasks: number;
  active_deals: number;
  agents_killed?: number;
  tasks_killed?: number;
  conversations_paused?: number;
  deals_paused?: number;
  drafts_cleared?: number;
}

export interface WorkspaceSuggestionItem {
  id: string;
  title: string;
  subtitle: string;
  category: string;
  prompt: string;
  target_view: string;
  chat_id?: string | null;
}

export interface WorkspaceSuggestionsResponse {
  workspace_id: string;
  kill_switch_active: boolean;
  based_on_previous_tasks: boolean;
  greeting_context: string;
  suggestions: WorkspaceSuggestionItem[];
}
